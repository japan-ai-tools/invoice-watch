"""0.3.12: 敬称つきの名前・屋号と氏名を並べた名前でも、名前の食い違い(要確認)にしない。
会計ソフトの取引先の名前は「見本商事株式会社 御中」「山田太郎様」のように敬称つきで入っていたり、個人事業者を
「山田工務店(山田太郎)」「山田工務店 山田太郎」のように屋号と氏名を並べて入れていたりする。前の版はこれを毎回
「名前と違います」の要確認にし、同じ番号で「山田太郎」と「山田工務店」の2行があれば写し間違いの印も付けていた。
一覧の名前を氏名から屋号に書き直した日も「外れた」「追加」の2行で届いていた(芯「変わった所だけ届く」「個人事業者も見る」)。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import check_partners, diff_results, load_partners_csv, load_public_records  # noqa: E402

REG = "T9234567890123"   # 法人
IND = "T3000000000002"   # 個人事業者
IND2 = "T3000000000010"  # 個人事業者(ダウンロードデータで氏名が空)


def api(trade="山田工務店", name="山田太郎", name2=""):
    return json.dumps({"announcement": [
        {"registratedNumber": REG, "process": "01", "kind": "2", "latest": "1", "registrationDate": "2023-10-01",
         "updateDate": "2023-10-01", "disposalDate": "", "expireDate": "", "name": "見本商事株式会社",
         "tradeName": "", "popularName_previousName": ""},
        {"registratedNumber": IND, "process": "01", "kind": "1", "latest": "1", "registrationDate": "2023-10-01",
         "updateDate": "2023-10-01", "disposalDate": "", "expireDate": "", "name": name,
         "tradeName": trade, "popularName_previousName": ""},
        {"registratedNumber": IND2, "process": "01", "kind": "1", "latest": "1", "registrationDate": "2023-10-01",
         "updateDate": "2023-10-01", "disposalDate": "", "expireDate": "", "name": name2,
         "tradeName": "佐藤塗装", "popularName_previousName": ""},
    ]}, ensure_ascii=False)


def run(partners, records=None, on="2026-12-10"):
    return check_partners(load_partners_csv(partners), load_public_records(records or api()), on=on)


def one(name, number=IND, records=None):
    return run(f"名前,登録番号\n{name},{number}\n", records)["results"][0]


class TestHonorific(unittest.TestCase):
    def test_onchu_and_sama(self):
        # 前の版: 「見本商事株式会社 御中」は公表の名称と違うので毎回 要確認だった
        for nm, num in (("見本商事株式会社 御中", REG), ("見本商事 御中", REG), ("山田太郎様", IND), ("山田工務店 様", IND)):
            r = one(nm, num)
            self.assertIs(r["name_match"], True, nm)
            self.assertFalse(r["alert"], nm)
            self.assertTrue(any(n.startswith("敬称(様・御中など)を除くと公表の") for n in r["notes"]), nm)

    def test_name_ending_with_honorific_like_char_is_kept(self):
        # 公表の名称そのものが「殿」で終わるなら、敬称を除かずにそのまま一致(注意なし)
        r = one("焼肉御殿", IND, api(trade="焼肉御殿"))
        self.assertIs(r["name_match"], True)
        self.assertFalse(any("敬称" in n for n in r["notes"]))

    def test_honorific_does_not_hide_a_different_name(self):
        r = one("見本物産 御中", REG)
        self.assertIs(r["name_match"], False)
        self.assertTrue(r["alert"])


class TestCombined(unittest.TestCase):
    def test_trade_and_person_side_by_side(self):
        # 前の版: 屋号と氏名を並べた名前は、名称とも屋号とも合わないので毎回 要確認だった
        for nm in ("山田工務店 山田太郎", "山田工務店(山田太郎)", "山田太郎(山田工務店)", "山田工務店/山田太郎",
                   "山田工務店・山田太郎", "【山田工務店】山田太郎", "山田工務店(山田太郎)様"):
            r = one(nm)
            self.assertIs(r["name_match"], True, nm)
            self.assertFalse(r["alert"], nm)
        r = one("山田工務店 山田太郎")
        self.assertIn("公表の屋号「山田工務店」と名称「山田太郎」を並べた名前と一致しました", r["notes"])

    def test_wrong_person_with_right_trade_still_alerts(self):
        r = one("山田工務店(鈴木一郎)")
        self.assertIs(r["name_match"], False)
        self.assertTrue(r["alert"])

    def test_same_value_twice_is_not_a_pair(self):
        r = one("山田太郎山田太郎")
        self.assertIs(r["name_match"], False)

    def test_download_data_without_person_name(self):
        # ダウンロードデータで氏名が空の個人事業者: かっこの外か中が屋号と合えば一致(氏名の部分は確かめていないと書く)
        r = one("佐藤塗装(佐藤次郎)", IND2)
        self.assertIs(r["name_match"], True)
        self.assertFalse(r["alert"])
        self.assertTrue(any("氏名が無いため確かめていません" in n for n in r["notes"]))
        # 合わなければ前の版どおり注意だけ(要確認にしない)
        r = one("田中電気(田中三郎)", IND2)
        self.assertIsNone(r["name_match"])
        self.assertFalse(r["alert"])


class TestSameNumber(unittest.TestCase):
    def test_person_and_trade_rows_are_not_flagged(self):
        # 同じ番号で「山田太郎」と「山田工務店」の2行: どちらも公表の名称・屋号で確かめられたので写し間違いの印を付けない
        res = run(f"名前,登録番号\n山田太郎,{IND}\n山田工務店,{IND}\n")
        self.assertEqual(res["alerts"], 0)
        self.assertFalse(any(r.get("same_number_as") for r in res["results"]))

    def test_unconfirmed_name_is_still_flagged(self):
        res = run(f"名前,登録番号\n山田太郎,{IND}\n鈴木一郎,{IND}\n")
        self.assertTrue(all(r.get("same_number_as") for r in res["results"]))
        # 確かめられた行にも、確かめられない名前が同じ番号にあることを知らせる
        res = run(f"名前,登録番号\n山田太郎,{IND}\n山田工務店,{IND}\n鈴木一郎,{IND}\n")
        flagged = {r["name"]: r.get("same_number_as") for r in res["results"]}
        self.assertEqual(flagged["山田太郎"], ["鈴木一郎"])
        self.assertEqual(flagged["山田工務店"], ["鈴木一郎"])
        self.assertEqual(flagged["鈴木一郎"], ["山田太郎", "山田工務店"])


class TestDiff(unittest.TestCase):
    def test_rename_person_to_trade_is_one_partner(self):
        # 一覧の名前を氏名「山田太郎」→屋号「山田工務店」に書き直した日に「外れた」「追加」の2行で届かない
        prev = run(f"名前,登録番号\n山田太郎,{IND}\n", on="2026-12-09")
        cur = run(f"名前,登録番号\n山田工務店(山田太郎),{IND}\n")
        self.assertEqual(diff_results(prev, cur), [])

    def test_rename_to_unconfirmed_name_still_reported(self):
        prev = run(f"名前,登録番号\n山田太郎,{IND}\n", on="2026-12-09")
        cur = run(f"名前,登録番号\n鈴木一郎,{IND}\n")
        self.assertEqual(sorted(c["kind"] for c in diff_results(prev, cur)), ["new", "removed"])

    def test_status_change_still_arrives_after_rename(self):
        prev = run(f"名前,登録番号\n山田太郎,{IND}\n", on="2026-12-09")
        recs = json.loads(api())
        recs["announcement"][1]["expireDate"] = "2026-12-10"
        cur = run(f"名前,登録番号\n山田工務店,{IND}\n", json.dumps(recs, ensure_ascii=False))
        kinds = [c["kind"] for c in diff_results(prev, cur)]
        self.assertTrue(kinds, kinds)
        self.assertNotIn("removed", kinds)
        self.assertNotIn("new", kinds)


NODE = r'''
const IW = require(process.argv[1]);
const cases = JSON.parse(process.argv[2]);
const out = cases.map(function (c) {
  const res = IW.checkPartners(IW.loadPartnersCsv(c.partners), IW.loadPublicRecords(c.records), "2026-12-10", null);
  const prev = c.prev ? IW.checkPartners(IW.loadPartnersCsv(c.prev), IW.loadPublicRecords(c.records), "2026-12-09", null) : null;
  return { res: res, diff: prev ? IW.diffResults(prev, res) : null };
});
process.stdout.write(JSON.stringify(out));
'''

KEYS = ("name", "number", "status", "public_name", "trade_name", "name_match", "alert", "notes", "same_number_as")


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestSameAsPython(unittest.TestCase):
    def test_js_same_answers(self):
        cases = [
            {"partners": f"名前,登録番号\n見本商事株式会社 御中,{REG}\n見本商事 御中,{REG}\n山田太郎様,{IND}\n"
                         f"山田工務店(山田太郎),{IND}\n山田太郎(山田工務店),{IND}\n山田工務店(鈴木一郎),{IND}\n"
                         f"佐藤塗装(佐藤次郎),{IND2}\n田中電気(田中三郎),{IND2}\n見本物産 御中,{REG}\n山田太郎山田太郎,{IND}\n",
             "records": api()},
            {"partners": f"名前,登録番号\n焼肉御殿,{IND}\n", "records": api(trade="焼肉御殿")},
            {"partners": f"名前,登録番号\n山田太郎,{IND}\n山田工務店,{IND}\n鈴木一郎,{IND}\n", "records": api()},
            {"partners": f"名前,登録番号\n山田工務店(山田太郎),{IND}\n", "records": api(),
             "prev": f"名前,登録番号\n山田太郎,{IND}\n"},
        ]
        r = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), json.dumps(cases, ensure_ascii=False)],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        js = json.loads(r.stdout)
        for c, j in zip(cases, js):
            py = check_partners(load_partners_csv(c["partners"]), load_public_records(c["records"]), on="2026-12-10")
            self.assertEqual(j["res"]["alerts"], py["alerts"])
            for a, b in zip(j["res"]["results"], py["results"]):
                self.assertEqual({k: a.get(k) for k in KEYS}, {k: b.get(k) for k in KEYS})
            if c.get("prev"):
                prev = check_partners(load_partners_csv(c["prev"]), load_public_records(c["records"]), on="2026-12-09")
                self.assertEqual(j["diff"], diff_results(prev, py))


if __name__ == "__main__":
    unittest.main()
