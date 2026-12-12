"""0.3.15: 取引先の一覧の「法人番号」の列を使う。法人の登録番号は T+法人番号。
会計ソフト・販売管理の取引先マスタには法人番号の列だけがあり、登録番号の欄が空の法人が多い。その行を
「登録のない相手」として経過措置の割合で扱わないよう、T+法人番号 を作って公表データと照らす。
登録番号と法人番号が両方ある法人の行で2つが違えば、写し間違いの恐れとして印を付ける。"""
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
from invoicewatch import (check_partners, corporate_number, describe_columns, diff_results, load_public_records,  # noqa: E402
                          read_partners_csv)
from invoicewatch.report import format_text  # noqa: E402
from test_invoicewatch import dl_row  # noqa: E402

REG = "T9234567890123"   # 法人・登録中
REG2 = "T3987654321098"  # 法人・登録中(別の会社)
IND = "T3000000000002"   # 個人事業者・登録中
NOT_REG_CORP = "6100000000001"  # 検査用数字の合う法人番号・公表データに無い
RECORDS = "\n".join([
    dl_row(1, REG, "01", reg="2023-10-01", name="見本商事株式会社"),
    dl_row(2, REG2, "01", reg="2024-04-01", name="見本物流株式会社"),
    dl_row(3, IND, "01", kind="1", reg="2023-10-01", name=""),
]) + "\n"


def recs():
    return load_public_records(RECORDS.encode("utf-8"))


def run(csv_text, on="2026-12-12"):
    return check_partners(read_partners_csv(csv_text)["partners"], recs(), on=on)


class TestCorporateNumber(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(corporate_number("9234567890123"), ("9234567890123", ""))
        self.assertEqual(corporate_number("９２３４-５６７８-９０１２３")[0], "9234567890123")
        self.assertEqual(corporate_number("9234567890123.0")[0], "9234567890123")  # Excel の小数の形
        self.assertEqual(corporate_number(""), (None, ""))
        bad, note = corporate_number("1234567890123")  # 検査用数字が合わない
        self.assertIsNone(bad)
        self.assertIn("使っていません", note)
        self.assertIsNone(corporate_number("12345")[0])


class TestCheck(unittest.TestCase):
    def test_blank_number_found_by_corporate(self):
        res = run("名前,登録番号,法人番号,取引日\n見本商事株式会社,,9234567890123,2026-11-20\n")
        r = res["results"][0]
        self.assertEqual(r["status"], "registered")
        self.assertEqual(r["number"], REG)
        self.assertTrue(r["number_from_corporate"])
        self.assertIsNone(r["deduction_rate"])  # 登録のある相手なので経過措置の割合は出さない
        self.assertTrue(r["alert"])  # 一覧の欄を直してほしいので要確認
        self.assertTrue(any("T+法人番号" in n for n in r["notes"]))
        self.assertFalse(any("登録のない相手" in n for n in r["notes"]))
        self.assertTrue(r["name_match"])

    def test_blank_number_corporate_not_found(self):
        res = run(f"名前,登録番号,法人番号,取引日\n見本未登録株式会社,,{NOT_REG_CORP},2026-11-20\n")
        r = res["results"][0]
        self.assertEqual(r["status"], "no_number")
        self.assertEqual(r["deduction_rate"], 70)
        self.assertTrue(r.get("corp_checked"))
        self.assertFalse(r["alert"])
        self.assertTrue(any(f"T{NOT_REG_CORP} は公表データにありません" in n for n in r["notes"]))

    def test_same_number_is_quiet(self):
        r = run(f"名前,登録番号,法人番号\n見本商事株式会社,{REG},9234567890123\n")["results"][0]
        self.assertNotIn("corp_mismatch", r)
        self.assertFalse(r["alert"])

    def test_mismatch_is_alert(self):
        # 登録番号は別の会社(見本物流)の番号を写してしまった。法人番号とは合わない
        r = run(f"名前,登録番号,法人番号\n見本商事株式会社,{REG2},9234567890123\n")["results"][0]
        self.assertEqual(r["corp_mismatch"], "9234567890123")
        self.assertTrue(r["alert"])
        self.assertTrue(any("法人番号 9234567890123 と違います" in n for n in r["notes"]))

    def test_individual_is_not_compared(self):
        # 個人事業者の登録番号は法人番号ではない(法人番号の欄に何か入っていても比べない)
        r = run(f"名前,登録番号,法人番号\n佐藤見本,{IND},9234567890123\n")["results"][0]
        self.assertEqual(r["kind"], "個人")
        self.assertNotIn("corp_mismatch", r)
        self.assertFalse(r["alert"])

    def test_bad_corporate_number_is_noted_not_used(self):
        r = run("名前,登録番号,法人番号\n見本商事株式会社,,1234567890123\n")["results"][0]
        self.assertEqual(r["status"], "no_number")
        self.assertNotIn("number_from_corporate", r)
        self.assertTrue(any("使っていません" in n for n in r["notes"]))

    def test_no_registration_column(self):
        # 取引先マスタに登録番号の列が無く、法人番号の列だけがある
        info = read_partners_csv("取引先コード,得意先名,法人番号,住所\n001,見本商事株式会社,9234567890123,東京\n002,田中見本(大工),,大阪\n")
        self.assertEqual(info["columns"], {"name": "得意先名", "corp": "法人番号"})
        msg = describe_columns(info)
        self.assertIn("法人番号=法人番号", msg)
        self.assertIn("T+法人番号 で確かめます", msg)
        res = check_partners(info["partners"], recs(), on="2026-12-12")
        self.assertEqual([r["status"] for r in res["results"]], ["registered", "no_number"])

    def test_columns_with_both(self):
        info = read_partners_csv("得意先名,インボイス登録番号,法人番号,登録の有無\n見本商事株式会社,,9234567890123,有\n")
        self.assertEqual(info["columns"], {"name": "得意先名", "number": "インボイス登録番号", "corp": "法人番号"})
        self.assertIn("印を付けます", describe_columns(info))
        # 決まった見出し(名前,登録番号)でも、法人番号の列を使うときは知らせる
        self.assertTrue(describe_columns(read_partners_csv("名前,登録番号,法人番号\nA,,\n")))

    def test_without_corporate_column_unchanged(self):
        info = read_partners_csv(f"名前,登録番号\n見本商事株式会社,{REG}\n")
        self.assertNotIn("corporate_number", info["partners"][0])
        self.assertEqual(describe_columns(info), "")


class TestWatch(unittest.TestCase):
    def test_upgrade_day_one_change_then_quiet(self):
        # 前の版(法人番号を使わない)では「登録番号なし」。法人番号で見つかった日に1行だけ届き、欄に番号を入れた日は届かない
        old = run("名前,登録番号\n見本商事株式会社,\n")
        now = run("名前,登録番号,法人番号\n見本商事株式会社,,9234567890123\n")
        ch = diff_results(old, now)
        self.assertEqual(len(ch), 1)
        self.assertEqual((ch[0]["kind"], ch[0]["before"], ch[0]["now"]), ("status", "登録番号なし(登録のない相手として扱う)", "登録中"))
        filled = run(f"名前,登録番号,法人番号\n見本商事株式会社,{REG},9234567890123\n")
        self.assertEqual(diff_results(now, filled), [])
        self.assertEqual(diff_results(now, now), [])

    def test_report_section(self):
        res = run(f"名前,登録番号,法人番号\n見本商事株式会社,,9234567890123\n見本未登録株式会社,,{NOT_REG_CORP}\n")
        text = format_text(res)
        self.assertIn("■ 登録番号の欄が空でも、法人番号で見ると登録中の取引先: 1件", text)
        self.assertIn("T+法人番号 も公表データになし", text)


class TestCli(unittest.TestCase):
    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            pf, rf = Path(d) / "取引先.csv", Path(d) / "公表.csv"
            pf.write_text("得意先名,法人番号\n見本商事株式会社,9234567890123\n", encoding="utf-8-sig")
            rf.write_text(RECORDS, encoding="utf-8")
            out = subprocess.run([sys.executable, "-m", "invoicewatch", str(pf), str(rf), "--date", "2026-12-12", "--text",
                                  "--max-age", "0"],
                                 cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 1, out.stderr)
        self.assertIn("法人番号で見ると登録中", out.stdout)
        self.assertIn("法人番号", out.stderr)


NODE = r'''
const IW = require(process.argv[1]);
const fs = require('fs');
const rec = IW.loadPublicRecords(fs.readFileSync(process.argv[4], 'utf8'));
const ia = IW.readPartnersCsv(fs.readFileSync(process.argv[2], 'utf8'));
const ib = IW.readPartnersCsv(fs.readFileSync(process.argv[3], 'utf8'));
const a = IW.checkPartners(ia.partners, rec, "2026-12-12", null);
const b = IW.checkPartners(ib.partners, rec, "2026-12-12", null);
process.stdout.write(JSON.stringify({a: a, b: b, ca: IW.describeColumns(ia), cb: IW.describeColumns(ib),
  pa: ia.partners, changes: IW.diffResults(a, b)}));
'''


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestWebSame(unittest.TestCase):
    def test_same_as_python(self):
        a_csv = ("取引先コード,得意先名,法人番号,取引年月日\n001,見本商事株式会社,9234567890123,2026-11-20\n"
                 f"002,見本未登録株式会社,{NOT_REG_CORP},2026-11-20\n003,田中見本(大工),,2026-09-30\n004,見本物流,１２３４,\n")
        b_csv = (f"得意先名,インボイス登録番号,法人番号\n見本商事株式会社,{REG2},9234567890123\n見本商事株式会社,,9234567890123.0\n"
                 f"見本物流株式会社,{REG2},3987654321098\n佐藤見本,{IND},9234567890123\n見本未登録株式会社,,{NOT_REG_CORP}\n")
        with tempfile.TemporaryDirectory() as d:
            af, bf, rf = Path(d) / "a.csv", Path(d) / "b.csv", Path(d) / "r.csv"
            af.write_text(a_csv, encoding="utf-8")
            bf.write_text(b_csv, encoding="utf-8")
            rf.write_text(RECORDS, encoding="utf-8")
            out = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), str(af), str(bf), str(rf)],
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(out.returncode, 0, out.stderr)
            js = json.loads(out.stdout)
        ia, ib = read_partners_csv(a_csv), read_partners_csv(b_csv)
        pa = check_partners(ia["partners"], recs(), on="2026-12-12")
        pb = check_partners(ib["partners"], recs(), on="2026-12-12")
        self.assertEqual(js["pa"], ia["partners"])
        self.assertEqual(js["ca"], describe_columns(ia))
        self.assertEqual(js["cb"], describe_columns(ib))
        for got, want in ((js["a"], pa), (js["b"], pb)):
            for key in ("status", "number", "deduction_rate", "notes", "alert", "name_match", "kind"):
                self.assertEqual([r[key] for r in got["results"]], [r[key] for r in want["results"]], key)
            for key in ("number_from_corporate", "corp_mismatch", "corp_checked"):
                self.assertEqual([r.get(key) for r in got["results"]], [r.get(key) for r in want["results"]], key)
            self.assertEqual(got["alerts"], want["alerts"])
        self.assertEqual(js["changes"], diff_results(pa, pb))
        self.assertEqual([r.get("corp_mismatch") for r in pb["results"]], ["9234567890123", None, None, None, None])


if __name__ == "__main__":
    unittest.main()
