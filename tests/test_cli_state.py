"""0.3.0: コマンド1つの毎日の見張り(--state)・人が読む報告(--text)・見本(--demo)・個人事業者の取引先。"""
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import check_partners, load_partners_csv, load_public_records  # noqa: E402
from invoicewatch.__main__ import demo, main  # noqa: E402
from invoicewatch.report import format_text  # noqa: E402

DEMO = ROOT / "examples" / "demo"


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class TestState(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.state = self.tmp / "見張り.json"
        self.p = str(DEMO / "取引先.csv")
        self.full = str(DEMO / "公表データ_全件_20261110.csv")
        self.diff = str(DEMO / "公表データ_差分_20261112.csv")

    def test_first_run_records_and_says_so(self):
        code, out, _ = run([self.p, self.full, "--date", "2026-11-10", "--state", str(self.state), "--text"])
        self.assertEqual(code, 0)  # 初回: 要確認なし
        self.assertTrue(self.state.exists())
        self.assertIn("初回です", out)
        self.assertTrue(json.loads(self.state.read_text(encoding="utf-8"))["first_run"])

    def test_second_run_only_changes_and_exit_code(self):
        run([self.p, self.full, "--date", "2026-11-10", "--state", str(self.state)])
        code, out, _ = run([self.p, self.full, self.diff, "--date", "2026-11-12", "--state", str(self.state)])
        self.assertEqual(code, 1)  # 変わった取引先がある
        res = json.loads(out)
        kinds = sorted((c["number"], c["kind"]) for c in res["changes"])
        self.assertEqual(kinds, [("T2000000000001", "ending"), ("T3000000000002", "status"), ("T9111111111111", "name")])
        # 同じデータでもう一度: 変化なし → 0(要確認が残っていても毎日は鳴らない)
        code, out, _ = run([self.p, self.full, self.diff, "--date", "2026-11-12", "--state", str(self.state), "--text"])
        self.assertEqual(code, 0)
        self.assertIn("前回から変わった取引先: 0件(変化なし)", out)
        self.assertIn("要確認: 2件", out)

    def test_broken_input_keeps_previous_state(self):
        run([self.p, self.full, "--date", "2026-11-10", "--state", str(self.state)])
        before = self.state.read_text(encoding="utf-8")
        bad = self.tmp / "bad.csv"
        bad.write_text("これは公表データではない\n", encoding="utf-8")
        code, _, err = run([self.p, str(bad), "--state", str(self.state)])
        self.assertEqual(code, 2)
        self.assertIn("動かせませんでした", err)
        self.assertEqual(self.state.read_text(encoding="utf-8"), before)  # 壊れた日に記録を上書きしない
        self.assertFalse((self.tmp / "見張り.json.tmp").exists())

    def test_prev_and_state_together_is_an_error(self):
        with self.assertRaises(SystemExit):
            run([self.p, self.full, "--prev", "a.json", "--state", "b.json"])

    def test_missing_args_points_to_demo(self):
        with self.assertRaises(SystemExit):
            run([])


class TestDemo(unittest.TestCase):
    def test_demo_shows_changes_first(self):
        buf = io.StringIO()
        self.assertEqual(demo(out=buf), 0)
        t = buf.getvalue()
        self.assertIn("前回から変わった取引先: 3件", t)
        self.assertIn("2027-01-01 に失効になると公表されました", t)  # 0.3.9
        self.assertIn("佐藤見本(電気工事)(個人事業者) T3000000000002: 登録中 → 取消", t)
        self.assertIn("「株式会社見本工業」 → 「株式会社見本テック」", t)
        self.assertIn("出典：国税庁適格請求書発行事業者公表サイト", t)
        self.assertLess(t.index("前回から変わった"), t.index("要確認"))

    def test_demo_via_main(self):
        code, out, _ = run(["--demo"])
        self.assertEqual(code, 0)
        self.assertIn("うち個人事業者 2件", out)


class TestIndividualPartners(unittest.TestCase):
    def setUp(self):
        self.partners = load_partners_csv((DEMO / "取引先.csv").read_text(encoding="utf-8"))
        self.records = load_public_records((DEMO / "公表データ_全件_20261110.csv").read_bytes())

    def test_kind_is_reported(self):
        res = check_partners(self.partners, self.records, on="2026-11-10")
        self.assertEqual([r["kind"] for r in res["results"]], ["法人", "法人", "個人", "個人"])

    def test_no_corporate_check_digit_note_for_individuals(self):
        # T2000000000001 は法人番号の検査用数字に合わないが、個人事業者の番号なので注意を出さない
        res = check_partners(self.partners, self.records, on="2026-11-10")
        yamada = res["results"][2]
        self.assertFalse(any(n.startswith("法人番号の検査用数字") for n in yamada["notes"]))
        self.assertEqual(yamada["status"], "registered")
        self.assertFalse(yamada["alert"])

    def test_unknown_number_keeps_check_digit_note(self):
        # 公表データに無い番号は個人か法人か分からないので、注意は残す
        res = check_partners([{"name": "x", "registration_number": "T2000000000009"}], self.records, on="2026-11-10")
        self.assertEqual(res["results"][0]["kind"], "")
        self.assertTrue(any(n.startswith("法人番号の検査用数字") for n in res["results"][0]["notes"]))

    def test_text_marks_individuals(self):
        res = check_partners(self.partners, self.records, on="2026-11-10")
        self.assertIn("(うち個人事業者 2件)", format_text(res))


if __name__ == "__main__":
    unittest.main()
