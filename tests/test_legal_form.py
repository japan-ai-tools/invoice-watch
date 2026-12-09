"""0.3.11: 法人の種類の書き方の違いだけなら同じ相手として扱う。
会計ソフトの取引先の名前は「見本商事」「(株)見本商事」「見本商事(株)」のように法人の種類を省いたり前後を入れ替えたりして
入っていることが多い。前の版は公表の名称「見本商事株式会社」とだけ比べたので、正しい番号でも毎回「名前と違います」の
要確認になり、見張りの知らせが雑音になっていた(芯「あなたの取引先の一覧のうち変わった所だけ届く」)。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import check_partners, diff_results, load_partners_csv, load_public_records  # noqa: E402
from invoicewatch.watch import _core_name  # noqa: E402

REG = "T9234567890123"   # 法人
REG2 = "T1234567890128"  # 法人(別)
IND = "T3000000000002"   # 個人事業者


def api(name="見本商事株式会社", name2="一般社団法人見本協会", trade=""):
    return json.dumps({"announcement": [
        {"registratedNumber": REG, "process": "01", "kind": "2", "latest": "1", "registrationDate": "2023-10-01",
         "updateDate": "2023-10-01", "disposalDate": "", "expireDate": "", "name": name,
         "tradeName": "", "popularName_previousName": ""},
        {"registratedNumber": REG2, "process": "01", "kind": "2", "latest": "1", "registrationDate": "2023-10-01",
         "updateDate": "2023-10-01", "disposalDate": "", "expireDate": "", "name": name2,
         "tradeName": "", "popularName_previousName": ""},
        {"registratedNumber": IND, "process": "01", "kind": "1", "latest": "1", "registrationDate": "2023-10-01",
         "updateDate": "2023-10-01", "disposalDate": "", "expireDate": "", "name": "山田太郎",
         "tradeName": trade, "popularName_previousName": ""},
    ]}, ensure_ascii=False)


def run(partners, records=None, on="2026-12-09"):
    return check_partners(load_partners_csv(partners), load_public_records(records or api()), on=on)


def one(name, number=REG, records=None):
    return run(f"名前,登録番号\n{name},{number}\n", records)["results"][0]


class TestCore(unittest.TestCase):
    def test_core_strips_head_and_tail_only(self):
        self.assertEqual(_core_name("見本商事株式会社"), "見本商事")
        self.assertEqual(_core_name("株式会社 見本商事"), "見本商事")
        self.assertEqual(_core_name("(株)見本商事"), "見本商事")
        self.assertEqual(_core_name("見本商事㈱"), "見本商事")
        self.assertEqual(_core_name("医療法人社団見本会"), "見本会")
        self.assertEqual(_core_name("(一社)見本協会"), "見本協会")
        # 名前の途中の語は除かない
        self.assertEqual(_core_name("見本株式会社大阪"), "見本株式会社大阪")
        # 法人の種類しか無い名前は芯なし
        self.assertEqual(_core_name("株式会社"), "")
        self.assertEqual(_core_name("ＡＢＣ商事株式会社"), "abc商事")


class TestMatch(unittest.TestCase):
    def test_omitted_legal_form_is_not_an_alert(self):
        # 前の版: 「見本商事」は公表の名称「見本商事株式会社」と違うので毎回 要確認だった
        r = one("見本商事")
        self.assertIs(r["name_match"], True)
        self.assertFalse(r["alert"])
        self.assertIn("公表の名称「見本商事株式会社」と、法人の種類(株式会社など)の書き方だけが違います。同じ相手として扱いました", r["notes"])

    def test_abbreviation_and_position(self):
        for nm in ("(株)見本商事", "株式会社見本商事", "見本商事(株)", "見本商事 ㈱", "見本商事 株式会社"):
            r = one(nm)
            self.assertIs(r["name_match"], True, nm)
            self.assertFalse(r["alert"], nm)

    def test_exact_match_has_no_extra_note(self):
        r = one("見本商事株式会社")
        self.assertIs(r["name_match"], True)
        self.assertFalse(any("法人の種類" in n for n in r["notes"]))
        # (株) を株式会社に読み替えて同じなら、前の版どおり注意なし
        r = one("見本商事(株)")
        self.assertFalse(any("法人の種類" in n for n in r["notes"]))

    def test_other_legal_kinds(self):
        r = one("見本協会", REG2)
        self.assertIs(r["name_match"], True)
        r = one("(一社)見本協会", REG2)
        self.assertIs(r["name_match"], True)

    def test_different_core_still_alerts(self):
        r = one("見本物産")
        self.assertIs(r["name_match"], False)
        self.assertTrue(r["alert"])
        self.assertIn("公表の名称は「見本商事株式会社」です。取引先の名前と違います(番号の取り違えか名称の変更)", r["notes"])

    def test_legal_form_only_name_still_alerts(self):
        r = one("株式会社")
        self.assertIs(r["name_match"], False)
        self.assertTrue(r["alert"])

    def test_middle_word_is_not_removed(self):
        r = one("見本商事株式会社大阪")
        self.assertIs(r["name_match"], False)

    def test_trade_name_with_legal_form(self):
        r = one("山田工務店", IND, api(trade="(有)山田工務店"))
        self.assertIs(r["name_match"], True)
        self.assertTrue(any("公表の屋号「(有)山田工務店」と、法人の種類" in n for n in r["notes"]))


class TestSameNumber(unittest.TestCase):
    def test_same_partner_written_two_ways_is_not_flagged(self):
        # 一覧の中に「見本商事」と「(株)見本商事」が同じ番号で並んでいても、写し間違いの印は付けない
        res = run(f"名前,登録番号\n見本商事,{REG}\n(株)見本商事,{REG}\n")
        self.assertEqual(res["alerts"], 0)
        self.assertFalse(any(r.get("same_number_as") for r in res["results"]))

    def test_really_different_partners_still_flagged(self):
        res = run(f"名前,登録番号\n見本商事,{REG}\n見本物産,{REG}\n")
        self.assertTrue(all(r.get("same_number_as") for r in res["results"]))


class TestDiff(unittest.TestCase):
    def test_renaming_in_list_is_one_partner(self):
        # 一覧の名前を「見本商事」→「株式会社見本商事」に書き直した日に、「外れた」「追加」の2行で届かない
        prev = run(f"名前,登録番号\n見本商事,{REG}\n")
        cur = run(f"名前,登録番号\n株式会社見本商事,{REG}\n")
        self.assertEqual(diff_results(prev, cur), [])

    def test_malformed_number_rows_are_not_paired_by_legal_form(self):
        # 形の誤った番号の行は、法人の種類の違いだけでも同じ取引先にしない(番号で確かめられないため。0.3.5 のまま)
        prev = run("名前,登録番号\nA工務店,T123\n")
        cur = run("名前,登録番号\nA工務店(株),T123\n")
        self.assertEqual(sorted(c["kind"] for c in diff_results(prev, cur)), ["new", "removed"])

    def test_upgrade_day_no_extra_changes(self):
        # 前の版の結果(要確認だった)と比べても、名前の判定が変わっただけでは何も届かない
        prev = run(f"名前,登録番号\n見本商事,{REG}\n")
        for r in prev["results"]:
            r["name_match"], r["alert"] = False, True
        cur = run(f"名前,登録番号\n見本商事,{REG}\n")
        self.assertEqual(diff_results(prev, cur), [])


NODE = r'''
const IW = require(process.argv[1]);
const cases = JSON.parse(process.argv[2]);
const out = cases.map(function (c) {
  const res = IW.checkPartners(IW.loadPartnersCsv(c.partners), IW.loadPublicRecords(c.records), "2026-12-09", null);
  const prev = c.prev ? IW.checkPartners(IW.loadPartnersCsv(c.prev), IW.loadPublicRecords(c.records), "2026-12-08", null) : null;
  return { res: res, diff: prev ? IW.diffResults(prev, res) : null };
});
process.stdout.write(JSON.stringify(out));
'''

KEYS = ("name", "number", "status", "public_name", "trade_name", "name_match", "alert", "notes")


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestSameAsPython(unittest.TestCase):
    def test_js_same_answers(self):
        cases = [
            {"partners": f"名前,登録番号\n見本商事,{REG}\n(株)見本商事,{REG}\n見本商事 株式会社,{REG}\n見本物産,{REG2}\n"
                         f"株式会社,{REG}\n見本協会,{REG2}\n見本商事株式会社大阪,{REG}\n山田工務店,{IND}\n", "records": api(trade="(有)山田工務店")},
            {"partners": f"名前,登録番号\n見本商事,{REG}\n見本物産,{REG}\n", "records": api()},
            {"partners": f"名前,登録番号\n株式会社見本商事,{REG}\n見本協会,{REG2}\n", "records": api(),
             "prev": f"名前,登録番号\n見本商事,{REG}\n見本協会,\n"},
        ]
        r = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), json.dumps(cases, ensure_ascii=False)],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        js = json.loads(r.stdout)
        for c, j in zip(cases, js):
            py = check_partners(load_partners_csv(c["partners"]), load_public_records(c["records"]), on="2026-12-09")
            self.assertEqual(j["res"]["alerts"], py["alerts"])
            for a, b in zip(j["res"]["results"], py["results"]):
                self.assertEqual({k: a.get(k) for k in KEYS}, {k: b.get(k) for k in KEYS})
                self.assertEqual(a.get("same_number_as"), b.get("same_number_as"))
            if c.get("prev"):
                prev = check_partners(load_partners_csv(c["prev"]), load_public_records(c["records"]), on="2026-12-08")
                self.assertEqual(j["diff"], diff_results(prev, py))


if __name__ == "__main__":
    unittest.main()
