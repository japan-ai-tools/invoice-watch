"""0.3.30: 全件データを取る前に、最近の差分だけで「あなたの取引先のうち変わった所だけ」を見る

国税庁の全件データは数百万行。差分(過去40日分)だけを渡すと、前の版は差分に出てこない取引先を全部
「公表データに見つからない」(要確認)にしていた。差分だけのときは「この期間に変更なし」にまとめ、
差分に出てきた取引先だけを出す。前回との比べ(--state・--prev)・期間(--period)は全件が要るので混ぜない。
"""
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import check_partners, diff_span, is_diff_name, load_public_file, merge_records  # noqa: E402
from invoicewatch.__main__ import main  # noqa: E402

DEMO = ROOT / "examples" / "demo"
PARTNERS = DEMO / "取引先.csv"
DIFFS = [DEMO / "公表データ_差分_20261112.csv", DEMO / "公表データ_差分_20270105.csv"]
FULL = DEMO / "公表データ_全件_20261110.csv"


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main([str(a) for a in args])
        except SystemExit as e:  # argparse の止まり方
            code = e.code
    return code, out.getvalue(), err.getvalue()


class TestNames(unittest.TestCase):
    def test_diff_names(self):
        for n in ("diff_20261112.zip", "diff_20261112_csv.zip", "公表データ/diff_20261113.zip", r"C:\データ\diff_20270105.zip",
                  "公表データ_差分_20261112.csv"):
            self.assertTrue(is_diff_name(n), n)

    def test_not_diff_names(self):
        for n in ("h_all_20261101_csv_005.zip", "c_all_20261101.zip", "public_records.json", "公表データ_全件_20261110.csv",
                  r"C:\差分\h_all_20261101.zip"):
            self.assertFalse(is_diff_name(n), n)

    def test_span(self):
        self.assertEqual(diff_span([d.name for d in DIFFS]), {"from": "2026-11-12", "until": "2027-01-05", "files": 2})


class TestCheck(unittest.TestCase):
    def setUp(self):
        from invoicewatch import read_partners_file
        self.partners = read_partners_file(PARTNERS.read_bytes())["partners"]
        self.records = merge_records(*(load_public_file(str(d)) for d in DIFFS))

    def test_not_in_diff_is_not_alert(self):
        res = check_partners(self.partners, self.records, on="2027-01-05", diff_only=diff_span([d.name for d in DIFFS]))
        r = {x["number"]: x for x in res["results"]}
        self.assertEqual(r["T9234567890123"]["status"], "not_in_diff")
        self.assertFalse(r["T9234567890123"]["alert"])
        self.assertIn("変更", r["T9234567890123"]["status_ja"])
        self.assertEqual(res["summary"]["not_in_diff"], 1)
        self.assertEqual(res["diff_only"]["files"], 2)
        # 差分に出てきた取引先は今までどおりの判定
        self.assertEqual(r["T2000000000001"]["status"], "expired")
        self.assertEqual(r["T3000000000002"]["status"], "revoked")

    def test_without_flag_unchanged(self):
        res = check_partners(self.partners, self.records, on="2027-01-05")
        r = {x["number"]: x for x in res["results"]}
        self.assertEqual(r["T9234567890123"]["status"], "not_found")
        self.assertTrue(r["T9234567890123"]["alert"])
        self.assertNotIn("not_in_diff", res["summary"])
        self.assertNotIn("diff_only", res)

    def test_period_needs_full(self):
        with self.assertRaises(ValueError):
            check_partners(self.partners, self.records, on="2027-01-05", diff_only=True, period="2026")

    def test_bad_number_stays_alert(self):
        res = check_partners([{"name": "形の誤り", "registration_number": "T123"}], self.records, on="2027-01-05", diff_only=True)
        self.assertEqual(res["results"][0]["status"], "bad_number")
        self.assertTrue(res["results"][0]["alert"])

    def test_corporate_only_row(self):
        res = check_partners([{"name": "株式会社見本", "registration_number": "", "corporate_number": "9234567890123"}],
                             self.records, on="2027-01-05", diff_only=True)
        r = res["results"][0]
        self.assertEqual(r["status"], "no_number")
        self.assertFalse(r.get("corp_checked"))
        self.assertTrue(any("差分に出てきません" in n for n in r["notes"]))


class TestCli(unittest.TestCase):
    def test_auto_and_readme_block(self):
        code, out, err = run(PARTNERS, *DIFFS, "--date", "2027-01-05", "--text")
        self.assertEqual(code, 1)  # 取消・失効があるので要確認
        self.assertIn("差分だけで見ます", err)
        lines = out.splitlines()
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        m = re.search(r"\*\*全件データを取る前に、最近の差分だけで見る.*?```\n.*?```\n```\n(.*?)```", readme, re.S)
        self.assertIsNotNone(m)
        block = m.group(1).strip("\n").splitlines()
        i = lines.index(block[0])
        self.assertEqual(lines[i:i + len(block)], block)
        self.assertNotIn("公表データに見つからない", out)

    def test_full_data_is_not_diff_only(self):
        code, out, _ = run(PARTNERS, FULL, *DIFFS, "--date", "2027-01-05", "--text")
        self.assertNotIn("差分だけで見ました", out)

    def test_state_keeps_old_behaviour(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = run(PARTNERS, *DIFFS, "--date", "2027-01-05", "--text", "--state", Path(d) / "s.json")
            self.assertNotIn("差分だけで見ました", out)
            self.assertNotIn("差分だけで見ます", err)

    def test_flag_with_state_stops(self):
        with tempfile.TemporaryDirectory() as d:
            st = Path(d) / "s.json"
            code, out, err = run(PARTNERS, *DIFFS, "--diff-only", "--state", st)
            self.assertEqual(code, 2)
            self.assertIn("--diff-only", err)
            self.assertFalse(st.exists())

    def test_out_json(self):
        with tempfile.TemporaryDirectory() as d:
            o = Path(d) / "o.json"
            run(PARTNERS, "--diff-only", *DIFFS, "--date", "2027-01-05", "--out", o)
            res = json.loads(o.read_text(encoding="utf-8"))
            self.assertEqual(res["diff_only"], {"from": "2026-11-12", "until": "2027-01-05", "files": 2})
            self.assertEqual(res["summary"]["not_in_diff"], 1)

    def test_folder_of_diffs(self):
        with tempfile.TemporaryDirectory() as d:
            for f in DIFFS:
                (Path(d) / f.name).write_bytes(f.read_bytes())
            code, out, _ = run(PARTNERS, d, "--date", "2027-01-05", "--text")
            self.assertIn("■ 差分だけで見ました(全件データなし): 2026-11-12〜2027-01-05 の差分 2つ", out)
            self.assertIn("■ この期間の差分に出てきた取引先: 3件", out)

    def test_nothing_changed(self):
        code, out, _ = run(PARTNERS, DIFFS[1], "--date", "2027-01-05", "--text")
        self.assertEqual(code, 0)
        self.assertIn("(この期間に変わった取引先はありません)", out)
        self.assertIn("差分に出てこない取引先 4件", out)

    def test_module_runs(self):
        p = subprocess.run([sys.executable, "-m", "invoicewatch", str(PARTNERS), *map(str, DIFFS), "--date", "2027-01-05", "--text"],
                           cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 1)
        self.assertIn("山田見本(内装)(個人事業者) T2000000000001: 失効(2027-01-01 から", p.stdout)


if __name__ == "__main__":
    unittest.main()
