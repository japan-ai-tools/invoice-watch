"""0.3.13: Excel で崩れた登録番号。
T の無い13桁の番号を Excel で開くと数値として扱われ、CSV に保存し直すと「9.23457E+12」(指数の形・下の桁が失われる)・
「9234567890123.0」(小数の形)・「9,234,567,890,123」(桁区切り)になる。前の版はどれも「T+13桁の数字です」の形の誤りとだけ
出し、なぜ崩れたか・どう直すかが分からなかった(芯「あなたの取引先の一覧をそのまま入れられる」)。
戻せる形は番号に戻し、桁が失われた形は理由と直し方を出す(番号を推し量って埋めない)。"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import check_partners, diff_results, load_partners_csv, load_public_records, normalize_regno  # noqa: E402
from invoicewatch.report import format_text  # noqa: E402
from invoicewatch.watch import EXCEL_EXP_NOTE, is_excel_damaged  # noqa: E402

REG = "T9234567890123"


def api():
    return json.dumps({"announcement": [
        {"registratedNumber": REG, "process": "01", "kind": "2", "latest": "1", "registrationDate": "2023-10-01",
         "updateDate": "2023-10-01", "disposalDate": "", "expireDate": "", "name": "見本商事株式会社",
         "tradeName": "", "popularName_previousName": ""},
    ]}, ensure_ascii=False)


def run(partners, on="2026-12-10"):
    return check_partners(load_partners_csv(partners), load_public_records(api()), on=on)


class TestNormalize(unittest.TestCase):
    def test_decimal_form_is_restored(self):
        n, notes = normalize_regno("9234567890123.0")
        self.assertEqual(n, REG)
        self.assertTrue(any("小数の形" in x for x in notes), notes)
        self.assertEqual(normalize_regno("9234567890123.00")[0], REG)

    def test_thousands_separator_is_restored(self):
        n, notes = normalize_regno("9,234,567,890,123")
        self.assertEqual(n, REG)
        self.assertTrue(any("桁区切り" in x for x in notes), notes)

    def test_full_exponent_is_restored(self):
        for v in ("9.234567890123E+12", "9.234567890123e12", "9.2345678901230E+12"):
            n, notes = normalize_regno(v)
            self.assertEqual(n, REG, v)
            self.assertTrue(any("指数の形" in x and "確かめて" in x for x in notes), notes)

    def test_lost_digits_are_not_guessed(self):
        for v in ("9.23457E+12", "9.23457E+012", "1.23E+5", "９．２３４５７Ｅ＋１２", "9.2E+12"):
            n, notes = normalize_regno(v)
            self.assertIsNone(n, v)
            self.assertTrue(notes[0].startswith(EXCEL_EXP_NOTE), notes)
            self.assertTrue(is_excel_damaged(v), v)

    def test_plain_values_unchanged(self):
        self.assertEqual(normalize_regno(REG), (REG, []))
        self.assertEqual(normalize_regno("9234567890123"), (REG, ["先頭の T を補いました"]))
        n, notes = normalize_regno("12345")
        self.assertIsNone(n)
        self.assertIn("T+13桁", notes[0])
        self.assertFalse(is_excel_damaged("12345"))
        self.assertFalse(is_excel_damaged(REG))
        self.assertFalse(is_excel_damaged(None))
        # 12桁しか無い桁区切りは戻さない
        self.assertIsNone(normalize_regno("923,456,789,012")[0])


class TestCheck(unittest.TestCase):
    def test_restored_number_is_checked(self):
        res = run('名前,登録番号\n見本商事株式会社,9234567890123.0\n見本商事株式会社,"9,234,567,890,123"\n')
        for r in res["results"]:
            self.assertEqual(r["status"], "registered")
            self.assertEqual(r["number"], REG)
            self.assertFalse(r["alert"])
            self.assertNotIn("excel_damaged", r)

    def test_damaged_row_is_flagged_once_per_row(self):
        res = run("名前,登録番号\n見本商事株式会社,9.23457E+12\n見本物産,9.23457E+12\n")
        for r in res["results"]:
            self.assertEqual(r["status"], "bad_number")
            self.assertTrue(r["excel_damaged"])
            self.assertTrue(r["alert"])
            # 崩れた同じ値の2行を「同じ番号の写し間違い」とは言わない(番号が分からないため)
            self.assertFalse(r.get("same_number_as"))

    def test_report_banner(self):
        res = run("名前,登録番号\n見本商事株式会社,9.23457E+12\n見本商事株式会社,T9234567890123\n")
        txt = format_text(res)
        self.assertIn("■ 登録番号が Excel で崩れています: 1件", txt)
        self.assertLess(txt.index("Excel で崩れています"), txt.index("■ 要確認"))
        self.assertNotIn("Excel で崩れています", format_text(run("名前,登録番号\n見本商事株式会社,T9234567890123\n")))

    def test_watch_after_fix_is_one_change(self):
        prev = run("名前,登録番号\n見本商事株式会社,9.23457E+12\n", on="2026-12-09")
        cur = run("名前,登録番号\n見本商事株式会社,T9234567890123\n")
        self.assertTrue(diff_results(prev, cur))

    def test_cli_exit_code_and_banner(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "取引先.csv"
            p.write_text("名前,登録番号\n見本商事株式会社,9.23457E+12\n", encoding="utf-8")
            r = Path(d) / "公表.json"
            r.write_text(api(), encoding="utf-8")
            out = subprocess.run([sys.executable, "-m", "invoicewatch", str(p), str(r), "--date", "2026-12-10", "--text"],
                                 cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(out.returncode, 1, out.stderr)
            self.assertIn("Excel で崩れています: 1件", out.stdout)


NODE = r'''
const IW = require(process.argv[1]);
const cases = JSON.parse(process.argv[2]);
const out = cases.map(function (c) {
  return IW.checkPartners(IW.loadPartnersCsv(c.partners), IW.loadPublicRecords(c.records), "2026-12-10", null);
});
process.stdout.write(JSON.stringify(out));
'''

KEYS = ("name", "number", "status", "alert", "notes", "excel_damaged", "same_number_as")


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestSameAsPython(unittest.TestCase):
    def test_js_same_answers(self):
        cases = [{"partners": "名前,登録番号\n見本商事株式会社,9234567890123.0\n見本商事株式会社,\"9,234,567,890,123\"\n"
                              "見本商事株式会社,9.234567890123E+12\n見本商事株式会社,9.23457E+12\n見本物産,9.23457E+12\n"
                              "見本,１．２３Ｅ＋５\n見本,12345\n見本商事株式会社,T9234567890123\n",
                  "records": api()}]
        r = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), json.dumps(cases, ensure_ascii=False)],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        js = json.loads(r.stdout)
        for c, j in zip(cases, js):
            py = check_partners(load_partners_csv(c["partners"]), load_public_records(c["records"]), on="2026-12-10")
            self.assertEqual(j["alerts"], py["alerts"])
            self.assertEqual(len(j["results"]), len(py["results"]))
            for a, b in zip(j["results"], py["results"]):
                self.assertEqual({k: a.get(k) for k in KEYS}, {k: b.get(k) for k in KEYS})


if __name__ == "__main__":
    unittest.main()
