"""--demo 1月(0.3.25): 1月1日に個人事業者の取引先の登録が終わった後の朝の見本"""
import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from invoicewatch import load_partners_csv, load_public_records  # noqa: E402
from invoicewatch.__main__ import DEMO_DIR, demo, main  # noqa: E402
from invoicewatch.watch import decode_text  # noqa: E402


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class TestJanuaryDemo(unittest.TestCase):
    def setUp(self):
        buf = io.StringIO()
        self.code = demo(out=buf, month="1月")
        self.t = buf.getvalue()

    def test_runs(self):
        self.assertEqual(self.code, 0)
        self.assertIn("2027-01-05 の時点", self.t)

    def test_only_the_lapsed_partner_is_delivered(self):
        self.assertIn("前回から変わった取引先: 1件", self.t)
        self.assertIn("山田見本(内装)(個人事業者) T2000000000001: 登録中 → 失効(2027-01-01 から", self.t)
        self.assertLess(self.t.index("前回から変わった"), self.t.index("要確認"))

    def test_lapses_of_non_partners_are_not_delivered(self):
        # 1/5 の差分には取引先でない事業者の失効が2件ある。届くのは一覧の取引先だけ
        rows = load_public_records((DEMO_DIR / "公表データ_差分_20270105.csv").read_bytes())
        partners = load_partners_csv(decode_text((DEMO_DIR / "取引先.csv").read_bytes()))
        mine = {p["registration_number"] for p in partners}
        self.assertIn("T5000000000004", str(rows))
        self.assertIn("T6000000000005", str(rows))
        self.assertNotIn("T5000000000004", mine)
        self.assertNotIn("T5000000000004", self.t)
        self.assertNotIn("T6000000000005", self.t)

    def test_ending_soon_is_gone_after_the_day(self):
        # 失効の日を過ぎたら「これから登録が終わる」には出さない(同じ取引先を2回知らせない)
        self.assertNotIn("これから登録が終わる取引先", self.t)
        self.assertNotIn("予定", self.t.split("■ 要確認")[0].split("■ 前回から変わった")[1])

    def test_data_is_fresh_and_has_attribution(self):
        self.assertNotIn("古い", self.t.split("■")[0])
        self.assertIn("出典：国税庁適格請求書発行事業者公表サイト", self.t)
        self.assertIn("国税庁 D1-70", self.t)

    def test_via_main(self):
        code, out, _ = run(["--demo", "1月"])
        self.assertEqual(code, 0)
        self.assertEqual(out, self.t)

    def test_unknown_month_is_an_error(self):
        code, _, err = run(["--demo", "2月"])
        self.assertEqual(code, 2)
        self.assertIn("1月", err)


class TestNovemberDemoUnchanged(unittest.TestCase):
    def test_default_is_november_and_points_to_january(self):
        a, b = io.StringIO(), io.StringIO()
        self.assertEqual(demo(out=a), 0)
        self.assertEqual(demo(out=b, month="11月"), 0)
        self.assertEqual(a.getvalue(), b.getvalue())
        self.assertIn("前回から変わった取引先: 3件", a.getvalue())
        self.assertTrue(a.getvalue().rstrip().endswith("python -m invoicewatch --demo 1月"))

    def test_bare_flag_still_works(self):
        code, out, _ = run(["--demo"])
        self.assertEqual(code, 0)
        self.assertIn("11/10 に記録 → 11/12", out)


if __name__ == "__main__":
    unittest.main()
