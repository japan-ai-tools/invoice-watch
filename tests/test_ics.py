"""0.3.24: これから登録が終わる取引先を、終わる日の予定にしたカレンダー(.ics)に書く(--ics・画面のボタン)。

届出で登録をやめる事業者は、原則 翌課税期間の初日(個人事業者は多くが 1月1日)に失効する。公表データにその日が載ってから
当日まで間があるので、その日を経理の人のカレンダーに入れ、7日前に知らせる。同じ取引先・同じ日は同じ UID なので、
毎日読み込み直しても予定は増えない。Python の ending_to_ics と web/watch.js の endingToIcs は1文字まで同じ。"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from invoicewatch import check_partners, ending_to_ics, load_partners_csv, load_public_records  # noqa: E402
from test_changes_csv import DEMO, demo_days, run  # noqa: E402

WEB = ROOT / "web"

# 個人事業者 2人(1人は取消の予定・1人は失効の予定)と法人 1つ(予定なし)。番号は架空
PUBLIC = (
    "1,T2000000000001,03,0,1,1,1,2023-10-01,2026-11-11,,2027-01-01,,,,,,,,,,,,,\n"
    "2,T4000000000003,04,0,1,1,1,2023-10-01,2026-11-20,2026-12-20,,,,,,,,,,,,,,\n"
    "3,T9234567890123,01,0,2,1,1,2023-10-01,2023-10-01,,,東京都千代田区見本町1-1,13,101,,,,,見本商事株式会社,,,,,\n"
)
PARTNERS = (
    "名前,登録番号,取引日\n"
    "山田見本(内装),T2000000000001,2026-11-01\n"
    "山田見本(内装),T2000000000001,2026-11-15\n"   # 同じ取引先の別の取引の行(予定は1つ)
    "\"見本, 設備;工事\\店\",T4000000000003,\n"       # カンマ・セミコロン・バックスラッシュは .ics の決まりで逃がす
    "見本商事株式会社,T9234567890123,\n"
)


def unfold(text):
    return text.replace("\r\n ", "")


def events(text):
    out, cur = [], None
    for line in unfold(text).split("\r\n"):
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT":
            out.append(cur)
            cur = None
        elif cur is not None and ":" in line and "ALARM" not in line:
            k, v = line.split(":", 1)
            cur.setdefault(k, v)  # VALARM の DESCRIPTION で上書きしない
    return out


def sample():
    p = load_partners_csv(PARTNERS)
    return check_partners(p, load_public_records(PUBLIC.encode("utf-8")), on="2026-11-25")


class TestIcs(unittest.TestCase):
    def test_demo_one_event_on_end_day(self):
        _, d2 = demo_days()
        ics = ending_to_ics(d2)
        ev = events(ics)
        self.assertEqual(len(ev), 1)
        e = ev[0]
        self.assertEqual(e["UID"], "invoice-watch-T2000000000001-20270101.invoice-watch.japan-ai-tools.github.io")
        self.assertEqual(e["DTSTART;VALUE=DATE"], "20270101")
        self.assertEqual(e["DTEND;VALUE=DATE"], "20270102")
        self.assertEqual(e["DTSTAMP"], "20261112T000000Z")
        self.assertEqual(e["SUMMARY"], "インボイスの登録が終わる日(失効): 山田見本(内装)(個人事業者) T2000000000001")
        self.assertIn("この日の経過措置は 70%", e["DESCRIPTION"])
        self.assertIn("国税庁の公式の物ではなく", e["DESCRIPTION"])
        self.assertIn("出典：国税庁適格請求書発行事業者公表サイト", e["DESCRIPTION"])
        self.assertIn("TRIGGER:-P7D", ics)
        self.assertTrue(ics.startswith("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"))
        self.assertTrue(ics.endswith("END:VCALENDAR\r\n"))

    def test_lines_are_folded_at_75_octets_without_breaking_characters(self):
        ics = ending_to_ics(sample())
        raw = ics.encode("utf-8")
        for line in raw.split(b"\r\n"):
            self.assertLessEqual(len(line), 75)
            line.decode("utf-8")  # 文字の途中で切っていれば ここで落ちる
        self.assertNotIn("\n", ics.replace("\r\n", ""))

    def test_one_event_per_partner_and_day_sorted(self):
        ev = events(ending_to_ics(sample()))
        self.assertEqual([e["DTSTART;VALUE=DATE"] for e in ev], ["20261220", "20270101"])
        self.assertTrue(ev[0]["SUMMARY"].startswith("インボイスの登録が終わる日(取消): "))
        self.assertTrue(ev[1]["SUMMARY"].startswith("インボイスの登録が終わる日(失効): 山田見本"))

    def test_escapes_text(self):
        ev = events(ending_to_ics(sample()))
        self.assertIn("見本\\, 設備\\;工事\\\\店(個人事業者) T4000000000003", ev[0]["SUMMARY"])
        self.assertIn("\\n", ev[0]["DESCRIPTION"])

    def test_no_ending_gives_empty_calendar(self):
        d1, _ = demo_days()
        ics = ending_to_ics(d1)
        self.assertNotIn("BEGIN:VEVENT", ics)
        self.assertIn("BEGIN:VCALENDAR", ics)
        self.assertIn("END:VCALENDAR", ics)

    def test_same_input_same_text_and_uid_is_stable_across_days(self):
        a = ending_to_ics(sample())
        self.assertEqual(a, ending_to_ics(sample()))
        p = load_partners_csv(PARTNERS)
        later = check_partners(p, load_public_records(PUBLIC.encode("utf-8")), on="2026-12-01")
        self.assertEqual([e["UID"] for e in events(a)], [e["UID"] for e in events(ending_to_ics(later))])

    def test_cli_writes_ics(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "終わる日.ics"
            r = run(str(DEMO / "取引先.csv"), str(DEMO / "公表データ_全件_20261110.csv"), str(DEMO / "公表データ_差分_20261112.csv"),
                    "--date", "2026-11-12", "--ics", str(out), "--text")
            self.assertEqual(r.returncode, 1, r.stderr)  # 要確認あり(前と同じ)
            self.assertIn("これから登録が終わる取引先 1件の予定を", r.stderr)
            data = out.read_bytes()
            self.assertFalse(data.startswith(b"\xef\xbb\xbf"))  # カレンダーは BOM なし
            self.assertIn(b"\r\nDTSTART;VALUE=DATE:20270101\r\n", data)
            _, d2 = demo_days()
            d2["attribution"] = json.loads(run(str(DEMO / "取引先.csv"), str(DEMO / "公表データ_全件_20261110.csv"),
                                               "--date", "2026-11-10").stdout)["attribution"]
            self.assertEqual(data.decode("utf-8"), ending_to_ics(d2, d2["attribution"]))

    def test_cli_without_ics_is_unchanged(self):
        r = run("--demo")
        self.assertNotIn(".ics", r.stdout + r.stderr)


NODE = r'''
const IW = require(process.argv[1]);
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(cases.map(function (c) { return [IW.endingToIcs(c.res, c.attribution), IW.endingCount(c.res)]; })));
'''


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestIcsWeb(unittest.TestCase):
    def test_same_as_python(self):
        d1, d2 = demo_days()
        s = sample()
        # 名前なし・4バイトの文字(𠮷)・長い名前で折り返しの境目も比べる
        odd = {"on": "2026-12-01", "results": [
            {"name": "", "number": "T2000000000001", "status": "registered", "ends_on": "2027-01-01", "ends_as": "expired", "kind": "個人"},
            {"name": "𠮷野見本" * 12, "number": "T5000000000004", "status": "registered", "ends_on": "2026-12-31", "ends_as": "revoked",
             "kind": "個人", "update_date": "2026-11-30"},
            {"name": "外れた", "number": "T6000000000005", "status": "expired", "ends_on": "2027-01-01"},
        ]}
        cases = [{"res": d1}, {"res": d2}, {"res": s}, {"res": s, "attribution": "出典: テスト\n2行目"}, {"res": odd}]
        out = subprocess.run(["node", "-e", NODE, str(WEB / "watch.js")], input=json.dumps(cases, ensure_ascii=False),
                             capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = json.loads(out.stdout)
        for c, (text, n) in zip(cases, got):
            self.assertEqual(text, ending_to_ics(c["res"], c.get("attribution")))
            self.assertEqual(n, text.count("BEGIN:VEVENT"))
        self.assertEqual([g[1] for g in got], [0, 1, 2, 2, 2])

    def test_page_has_button(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="icsBtn"', html)
        self.assertIn("IW.endingToIcs(last)", app)
        self.assertIn('"text/calendar"', app)


if __name__ == "__main__":
    unittest.main()
