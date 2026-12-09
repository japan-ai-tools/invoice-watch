"""0.3.10: 個人事業者の屋号・通称でも名前を確かめる。
一覧に屋号(「山田工務店」)で入っている個人事業者は、公表の名称(氏名)とだけ比べると、正しい番号でも毎回「名前と違います」の
要確認になっていた。公表データの主たる屋号(tradeName)・通称・旧姓(popularName_previousName)のどれかと合えば一致とする。
ダウンロードデータで氏名が空の個人事業者でも、屋号が載っていれば その屋号と比べる。屋号が変わった日は1行で届ける。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import check_partners, diff_results, load_partners_csv, load_public_records  # noqa: E402
from invoicewatch.report import format_text  # noqa: E402
from invoicewatch.watch import changes_to_csv  # noqa: E402

IND = "T3000000000002"   # 個人事業者
IND2 = "T4000000000003"  # 個人事業者(屋号だけ載っている)
REG = "T9234567890123"   # 法人


def api(trade="山田工務店", popular="", name="山田太郎"):
    """Web-API の JSON の形(個人事業者は氏名が返る)"""
    return json.dumps({"announcement": [
        {"registratedNumber": IND, "process": "01", "kind": "1", "latest": "1", "registrationDate": "2023-10-01",
         "updateDate": "2023-10-01", "disposalDate": "", "expireDate": "", "name": name,
         "tradeName": trade, "popularName_previousName": popular},
        {"registratedNumber": REG, "process": "01", "kind": "2", "latest": "1", "registrationDate": "2023-10-01",
         "updateDate": "2023-10-01", "disposalDate": "", "expireDate": "", "name": "見本商事株式会社",
         "tradeName": "", "popularName_previousName": ""},
    ]}, ensure_ascii=False)


def dl(seq, num, kind="1", name="", trade="", popular=""):
    """ダウンロードの CSV の1行(見出しなし・24列)。23列目=主たる屋号、24列目=通称・旧姓"""
    cols = [str(seq), num, "01", "0", kind, "1", "1", "2023-10-01", "2023-10-01", "", "", "", "", "",
            "", "", "", "", name, "", "", "", trade, popular]
    return ",".join(f'"{c}"' if i in (1, 18, 22, 23) else c for i, c in enumerate(cols))


def download(trade="佐藤電気", popular=""):
    return ("\n".join([dl(1, IND2, trade=trade, popular=popular), dl(2, REG, kind="2", name="見本商事株式会社")]) + "\n").encode("utf-8")


def run(records, partners, on="2026-12-09"):
    return check_partners(load_partners_csv(partners), records, on=on)


class TestRead(unittest.TestCase):
    def test_download_columns_read(self):
        r = load_public_records(download(trade="佐藤電気", popular="鈴木"))
        self.assertEqual(r[IND2][0]["tradeName"], "佐藤電気")
        self.assertEqual(r[IND2][0]["popularName"], "鈴木")
        self.assertEqual(r[IND2][0]["name"], "")

    def test_api_columns_read(self):
        r = load_public_records(api())
        self.assertEqual(r[IND][0]["tradeName"], "山田工務店")


class TestMatch(unittest.TestCase):
    def test_trade_name_in_list_is_not_an_alert(self):
        # 前の版: 公表の名称「山田太郎」と違うので毎回 要確認だった
        r = run(load_public_records(api()), f"名前,登録番号\n山田工務店,{IND}\n")["results"][0]
        self.assertIs(r["name_match"], True)
        self.assertFalse(r["alert"])
        self.assertEqual(r["trade_name"], "山田工務店")
        self.assertIn("公表の屋号「山田工務店」と一致しました", r["notes"])

    def test_personal_name_still_matches(self):
        r = run(load_public_records(api()), f"名前,登録番号\n山田 太郎,{IND}\n")["results"][0]
        self.assertIs(r["name_match"], True)
        self.assertFalse(any("屋号" in n for n in r["notes"]))

    def test_popular_name_matches(self):
        r = run(load_public_records(api(trade="", popular="山田花子")), f"名前,登録番号\n山田花子,{IND}\n")["results"][0]
        self.assertIs(r["name_match"], True)
        self.assertIn("公表の通称・旧姓「山田花子」と一致しました", r["notes"])

    def test_mismatch_shows_trade_name_and_alerts(self):
        r = run(load_public_records(api()), f"名前,登録番号\n別の人,{IND}\n")["results"][0]
        self.assertIs(r["name_match"], False)
        self.assertTrue(r["alert"])
        self.assertTrue(any("「山田太郎」・屋号「山田工務店」です" in n for n in r["notes"]))

    def test_download_individual_matched_by_trade_name(self):
        # ダウンロードデータは個人の氏名が空。屋号が載っていれば、それと比べられる
        r = run(load_public_records(download()), f"名前,登録番号\n佐藤電気,{IND2}\n")["results"][0]
        self.assertIs(r["name_match"], True)
        self.assertFalse(r["alert"])
        self.assertFalse(any("名称がありません" in n for n in r["notes"]))

    def test_download_individual_other_name_is_soft_note(self):
        # 氏名で入れている人もいるので、屋号と違っても要確認にはしない(毎日鳴らさない)。屋号を見せて一度だけ確かめてもらう
        r = run(load_public_records(download()), f"名前,登録番号\n佐藤一郎,{IND2}\n")["results"][0]
        self.assertIsNone(r["name_match"])
        self.assertFalse(r["alert"])
        self.assertTrue(any("屋号「佐藤電気」が載っています" in n for n in r["notes"]))

    def test_download_individual_without_trade_name_unchanged(self):
        r = run(load_public_records(download(trade="")), f"名前,登録番号\n佐藤一郎,{IND2}\n")["results"][0]
        self.assertIsNone(r["name_match"])
        self.assertIn("公表データに名称がありません(個人事業者はダウンロードデータで氏名が空)。名称は目で確かめてください", r["notes"])

    def test_corporate_mismatch_message_unchanged(self):
        r = run(load_public_records(download()), f"名前,登録番号\n見本物産,{REG}\n")["results"][0]
        self.assertIs(r["name_match"], False)
        self.assertIn("公表の名称は「見本商事株式会社」です。取引先の名前と違います(番号の取り違えか名称の変更)", r["notes"])


class TestDiff(unittest.TestCase):
    P = f"名前,登録番号\n佐藤電気,{IND2}\n"

    def test_trade_name_change_is_reported_once(self):
        prev = run(load_public_records(download(trade="佐藤電気")), self.P)
        cur = run(load_public_records(download(trade="佐藤電設")), self.P)
        ch = diff_results(prev, cur)
        self.assertEqual([c["kind"] for c in ch], ["trade_name"])
        self.assertEqual((ch[0]["before"], ch[0]["now"]), ("佐藤電気", "佐藤電設"))
        self.assertEqual(diff_results(cur, cur), [])
        cur["changes"] = ch
        self.assertIn("公表の屋号 「佐藤電気」 → 「佐藤電設」", format_text(cur))
        self.assertIn("公表の屋号", changes_to_csv(cur))

    def test_old_results_without_trade_name_do_not_report(self):
        prev = run(load_public_records(download()), self.P)
        for r in prev["results"]:
            r.pop("trade_name")
            r.pop("popular_name")
        cur = run(load_public_records(download()), self.P)
        self.assertEqual(diff_results(prev, cur), [])

    def test_trade_name_disappearing_is_not_a_change(self):
        prev = run(load_public_records(download(trade="佐藤電気")), self.P)
        cur = run(load_public_records(download(trade="")), self.P)
        self.assertEqual(diff_results(prev, cur), [])


NODE = r'''
const IW = require(process.argv[1]);
const cases = JSON.parse(process.argv[2]);
const out = cases.map(function (c) {
  const p = IW.loadPartnersCsv(c.partners);
  const r = IW.loadPublicRecords(c.records);
  const res = IW.checkPartners(p, r, "2026-12-09", null);
  const prev = c.prev ? IW.checkPartners(p, IW.loadPublicRecords(c.prev), "2026-12-08", null) : null;
  return { res: res, diff: prev ? IW.diffResults(prev, res) : null };
});
process.stdout.write(JSON.stringify(out));
'''

KEYS = ("name", "number", "status", "public_name", "trade_name", "popular_name", "name_match", "alert", "notes")


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestSameAsPython(unittest.TestCase):
    def test_js_same_answers(self):
        cases = [
            {"partners": f"名前,登録番号\n山田工務店,{IND}\n山田太郎,{IND}\n別の人,{IND}\n見本物産,{REG}\n", "records": api()},
            {"partners": f"名前,登録番号\n山田花子,{IND}\n", "records": api(trade="", popular="山田花子")},
            {"partners": f"名前,登録番号\n佐藤電気,{IND2}\n佐藤一郎,{IND2}\n,{IND2}\n", "records": download().decode("utf-8"),
             "prev": download(trade="佐藤電設").decode("utf-8")},
            {"partners": f"名前,登録番号\n佐藤一郎,{IND2}\n", "records": download(trade="").decode("utf-8")},
        ]
        r = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), json.dumps(cases, ensure_ascii=False)],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        js = json.loads(r.stdout)
        for c, j in zip(cases, js):
            py = check_partners(load_partners_csv(c["partners"]), load_public_records(c["records"]), on="2026-12-09")
            self.assertEqual(j["res"]["alerts"], py["alerts"])
            for a, b in zip(j["res"]["results"], py["results"]):
                self.assertEqual({k: a[k] for k in KEYS}, {k: b[k] for k in KEYS})
            if c.get("prev"):
                prev = check_partners(load_partners_csv(c["partners"]), load_public_records(c["prev"]), on="2026-12-08")
                self.assertEqual(j["diff"], diff_results(prev, py))


if __name__ == "__main__":
    unittest.main()
