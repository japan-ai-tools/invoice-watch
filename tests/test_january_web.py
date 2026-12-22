"""0.3.26: 画面(web/)の「1月の朝の見本」。Python の --demo 1月 と同じ材料・同じ答え。

0.3.25 で `python -m invoicewatch --demo 1月` を足したが、Python を使わない経理の人は
画面で「1月1日に個人事業者の取引先が失効した朝」を見られなかった。画面のボタン1つで
11/12 の記録を前回にして 2027-01-05 に確かめ、一覧の取引先の失効だけが届く所を見せる。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import check_partners, diff_results, load_partners_csv, load_public_records, merge_records  # noqa: E402

WEB = ROOT / "web"
DEMO = ROOT / "examples" / "demo"
NAMES = ["取引先.csv", "公表データ_全件_20261110.csv", "公表データ_差分_20261112.csv", "公表データ_差分_20270105.csv"]

NODE = r'''
const IW = require(process.argv[1]);
const d = IW.januaryDemo();
const partners = IW.loadPartnersCsv(d.partnersText);
const res = IW.checkPartners(partners, IW.loadPublicRecords(d.recordsText), d.on, IW.FREE_LIMIT, null);
const changes = IW.diffResults(d.prev, res);
process.stdout.write(JSON.stringify({ files: IW.DEMO_FILES, on: d.on, prevOn: d.prevOn, names: d.names,
  prev: d.prev.results.map(function (r) { return [r.number, r.status]; }),
  rows: res.results.map(function (r) { return [r.name, r.number, r.status, r.ends_on || ""]; }),
  changes: changes, ending: IW.endingCount(res) }));
'''


def python_january():
    p = load_partners_csv((DEMO / "取引先.csv").read_text(encoding="utf-8"))
    full = load_public_records((DEMO / NAMES[1]).read_bytes())
    nov = merge_records(full, load_public_records((DEMO / NAMES[2]).read_bytes()))
    jan = merge_records(nov, load_public_records((DEMO / NAMES[3]).read_bytes()))
    prev = check_partners(p, nov, on="2026-11-12")
    cur = check_partners(p, jan, on="2027-01-05")
    return prev, cur, diff_results(prev, cur)


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestJanuaryDemoWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        out = subprocess.run(["node", "-e", NODE, str(WEB / "watch.js")], capture_output=True, text=True,
                             encoding="utf-8", timeout=60)
        if out.returncode:
            raise AssertionError(out.stderr)
        cls.js = json.loads(out.stdout)
        cls.prev, cls.cur, cls.changes = python_january()

    def test_embedded_files_are_the_examples(self):
        # 画面の見本は examples/demo/ のファイルと1文字まで同じ(片方だけ直して食い違わない)
        for n in NAMES:
            self.assertEqual(self.js["files"][n], (DEMO / n).read_text(encoding="utf-8"), n)

    def test_days_are_the_same_as_python(self):
        self.assertEqual((self.js["prevOn"], self.js["on"]), ("2026-11-12", "2027-01-05"))
        self.assertEqual(self.js["names"], NAMES[1:])
        self.assertEqual(self.js["prev"], [[r["number"], r["status"]] for r in self.prev["results"]])

    def test_results_same_as_python(self):
        self.assertEqual(self.js["rows"], [[r["name"], r["number"], r["status"], r.get("ends_on") or ""]
                                           for r in self.cur["results"]])

    def test_only_the_lapsed_partner_is_delivered(self):
        self.assertEqual(self.js["changes"], json.loads(json.dumps(self.changes, ensure_ascii=False)))
        self.assertEqual(len(self.js["changes"]), 1)
        c = self.js["changes"][0]
        self.assertEqual((c["kind"], c["number"], c["before"], c["now"], c["since"]),
                         ("status", "T2000000000001", "登録中", "失効", "2027-01-01"))

    def test_non_partners_are_not_in_the_result(self):
        # 1/5 の差分にある取引先でない事業者の失効2件は、結果にも変化にも出ない
        text = json.dumps(self.js["rows"]) + json.dumps(self.js["changes"])
        self.assertIn("T5000000000004", self.js["files"][NAMES[3]])
        self.assertNotIn("T5000000000004", text)
        self.assertNotIn("T6000000000005", text)

    def test_ending_soon_is_gone_after_the_day(self):
        # 失効の日を過ぎたら、カレンダーのボタン(これから登録が終わる)は出ない
        self.assertEqual(self.js["ending"], 0)


class TestJanuaryButton(unittest.TestCase):
    def setUp(self):
        self.html = (WEB / "index.html").read_text(encoding="utf-8")
        self.app = (WEB / "app.js").read_text(encoding="utf-8")

    def test_button_exists_and_runs_at_once(self):
        self.assertIn('id="januaryBtn"', self.html)
        i = self.app.index('$("januaryBtn")')
        body = self.app[i:i + 1500]
        self.assertIn("IW.januaryDemo()", body)
        self.assertIn('$("runBtn").click()', body)
        self.assertIn("prev = null", body)   # 見本の前回が、次の本当の確かめに混ざらない

    def test_sample_results_are_not_stored(self):
        # 見本の結果を残すと、本当の一覧を確かめる日に見本が「前回」になる
        self.assertIn("if (!isSample() && !diffOnly) { store(res)", self.app)  # 0.3.31: 差分だけの結果も残さない
        self.assertIn('IW.DEMO_FILES["取引先.csv"]', self.app)

    def test_status_change_shows_the_day(self):
        # 失効の日を、Python の報告と同じ言い方で出す
        self.assertIn('c.since ? "(" + c.since + " から。この日以後の取引の請求書を確かめてください)"', self.app)

    def test_no_network(self):
        self.assertNotIn("fetch(", self.app)
        self.assertNotIn("XMLHttpRequest", self.app)


if __name__ == "__main__":
    unittest.main()
