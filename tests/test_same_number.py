"""0.3.3: 一覧の中で同じ登録番号が別の名前の取引先にも使われていれば、要確認にする(番号の写し間違い)。
個人事業者は公表データの氏名が空で名称の食い違いに気づけないので、一覧の中の重なりが手がかりになる。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from invoicewatch import check_partners, load_partners_csv, load_public_records  # noqa: E402
from invoicewatch.report import format_text  # noqa: E402
from test_invoicewatch import dl_row  # noqa: E402

IND = "T3000000000002"   # 個人事業者(人格区分=1・氏名は空)
CORP = "T9234567890123"  # 法人

RECORDS = "\n".join([
    dl_row(1, IND, "01", kind="1", reg="2023-10-01", upd="2026-10-01", name=""),
    dl_row(2, CORP, "01", reg="2023-10-01", upd="2026-10-01", name="見本商事株式会社"),
]) + "\n"


def run(csv_text, on="2026-11-11"):
    return check_partners(load_partners_csv(csv_text), load_public_records(RECORDS.encode("utf-8")), on=on)


class TestSameNumber(unittest.TestCase):
    def test_records_fixture_individual(self):
        res = run(f"名前,登録番号\n佐藤見本,{IND}\n")
        self.assertEqual(res["results"][0]["kind"], "個人")
        self.assertFalse(res["results"][0]["alert"])

    def test_individual_number_used_twice_is_alert(self):
        res = run(f"名前,登録番号\n佐藤見本(電気工事),{IND}\n鈴木見本(左官),{IND}\n")
        a, b = res["results"]
        self.assertEqual(a["status"], "registered")
        self.assertTrue(a["alert"] and b["alert"])
        self.assertEqual(a["same_number_as"], ["鈴木見本(左官)"])
        self.assertEqual(b["same_number_as"], ["佐藤見本(電気工事)"])
        self.assertTrue(any("写し間違い" in n for n in a["notes"]))
        self.assertEqual(res["alerts"], 2)

    def test_same_partner_different_dates_not_flagged(self):
        res = run(f"名前,登録番号,取引日\n佐藤見本,{IND},2026-10-01\n佐藤見本,{IND},2026-11-01\n")
        for r in res["results"]:
            self.assertNotIn("same_number_as", r)
            self.assertFalse(r["alert"])

    def test_name_variants_are_same_partner(self):
        res = run(f"名前,登録番号\n見本商事株式会社,{CORP}\n見本商事(株),{CORP}\n見本商事 株式会社,{CORP}\n")
        for r in res["results"]:
            self.assertNotIn("same_number_as", r)
        self.assertEqual(res["alerts"], 0)

    def test_three_names_lists_all_others(self):
        res = run(f"名前,登録番号\nA工務店,{IND}\nB電気,{IND}\nC塗装,{IND}\n")
        self.assertEqual(res["results"][0]["same_number_as"], ["B電気", "C塗装"])
        self.assertEqual(res["results"][2]["same_number_as"], ["A工務店", "B電気"])

    def test_bad_and_blank_numbers_ignored(self):
        res = run("名前,登録番号\nA工務店,T123\nB電気,T123\nC塗装,\nD建設,\n")
        for r in res["results"]:
            self.assertNotIn("same_number_as", r)

    def test_number_written_differently_still_matches(self):
        # 全角・ハイフン・T なしで書いても同じ番号として重なりを見つける
        res = run(f"名前,登録番号\nA工務店,{IND}\nB電気,３-0000-0000-0002\n")
        self.assertEqual(res["results"][1]["number"], IND)
        self.assertEqual(res["results"][1]["same_number_as"], ["A工務店"])

    def test_text_report_shows_note(self):
        res = run(f"名前,登録番号\n佐藤見本,{IND}\n鈴木見本,{IND}\n")
        t = format_text(res)
        self.assertIn("■ 要確認: 2件", t)
        self.assertIn("「鈴木見本」にも使われています", t)


NODE = r'''
const IW = require(process.argv[1]);
const p = IW.loadPartnersCsv(process.argv[2]);
const r = IW.loadPublicRecords(process.argv[3]);
process.stdout.write(JSON.stringify(IW.checkPartners(p, r, "2026-11-11", null)));
'''


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestSameNumberJs(unittest.TestCase):
    def test_same_as_python(self):
        for csv_text in (f"名前,登録番号\n佐藤見本,{IND}\n鈴木見本,{IND}\n見本商事株式会社,{CORP}\n見本商事(株),{CORP}\n",
                         f"名前,登録番号\nA工務店,{IND}\nB電気,{IND}\nC塗装,{IND}\nA工務店,{IND}\n"):
            r = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), csv_text, RECORDS],
                               capture_output=True, text=True, encoding="utf-8", timeout=60)
            if r.returncode != 0:
                raise AssertionError(r.stderr)
            js = json.loads(r.stdout)
            py = run(csv_text)
            self.assertEqual(js["alerts"], py["alerts"])
            for a, b in zip(js["results"], py["results"]):
                self.assertEqual(a.get("same_number_as"), b.get("same_number_as"))
                self.assertEqual(a["notes"], b["notes"])
                self.assertEqual(a["alert"], b["alert"])


if __name__ == "__main__":
    unittest.main()
