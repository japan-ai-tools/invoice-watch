"""0.3.2: 公表データの新しさ。差分の取得が止まると見張りは「変化なし」と言い続けるので、古いデータを知らせる。"""
import csv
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
from invoicewatch import changes_to_csv, data_as_of, format_text, freshness, load_public_records, merge_records  # noqa: E402
from invoicewatch.__main__ import main  # noqa: E402

DEMO = ROOT / "examples" / "demo"
FULL = DEMO / "公表データ_全件_20261110.csv"
DIFF = DEMO / "公表データ_差分_20261112.csv"
PARTNERS = DEMO / "取引先.csv"


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main([str(x) for x in argv])
    return code, out.getvalue(), err.getvalue()


class TestDataAsOf(unittest.TestCase):
    def test_newest_update_date(self):
        full = load_public_records(FULL.read_bytes())
        self.assertEqual(data_as_of(full), "2024-01-01")
        self.assertEqual(data_as_of(merge_records(full, load_public_records(DIFF.read_bytes()))), "2026-11-11")

    def test_falls_back_to_other_dates_and_empty(self):
        recs = {"T1": [{"number": "T1", "updateDate": "", "registrationDate": "2025-02-03", "expireDate": "2025-03-04"}]}
        self.assertEqual(data_as_of(recs), "2025-03-04")
        self.assertEqual(data_as_of({}), "")

    def test_date_in_file_name_counts(self):
        full = load_public_records(FULL.read_bytes())
        f = freshness(full, on="2026-11-12", names=["h_all_20261101_csv_005.zip", "diff_20261110.zip", "メモ.csv"])
        self.assertEqual(f["data_as_of"], "2026-11-10")  # 記録の更新日(2024-01-01)より新しいファイル名の日付
        self.assertFalse(f["stale"])
        self.assertEqual(freshness(full, on="2026-11-12", names=["x_20261399.zip"])["data_as_of"], "2024-01-01")  # 日付でない数字は無視

    def test_freshness_rules(self):
        recs = merge_records(load_public_records(FULL.read_bytes()), load_public_records(DIFF.read_bytes()))
        self.assertFalse(freshness(recs, on="2026-11-18", max_age=7)["stale"])   # 7日目までは古くない
        f = freshness(recs, on="2026-11-19", max_age=7)
        self.assertTrue(f["stale"])
        self.assertEqual(f["age_days"], 8)
        self.assertFalse(freshness(recs, on="2027-01-01", max_age=0)["stale"])  # 0 は確かめない
        self.assertFalse(freshness({"T1": [{"number": "T1"}]}, on="2027-01-01")["stale"])  # 日付が無ければ決めつけない


class TestCliFreshness(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.state = self.tmp / "見張り.json"

    def test_state_with_stale_data_exits_2_and_says_so(self):
        run([PARTNERS, FULL, DIFF, "--date", "2026-11-12", "--state", self.state])
        code, out, err = run([PARTNERS, FULL, DIFF, "--date", "2026-11-30", "--state", self.state, "--text"])
        self.assertEqual(code, 2)                        # 変化なしの 0 と分ける
        self.assertIn("公表データが古いまま", out)
        self.assertIn("18日前", out)  # ファイル名の日付 11/12 から
        self.assertIn("差分の取得が止まっていないか", err)
        st = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertTrue(st["freshness"]["stale"])

    def test_state_with_fresh_data_keeps_old_codes(self):
        run([PARTNERS, FULL, "--date", "2026-11-10", "--state", self.state])
        code, out, _ = run([PARTNERS, FULL, DIFF, "--date", "2026-11-12", "--state", self.state, "--text"])
        self.assertEqual(code, 1)
        self.assertIn("(公表データの一番新しい更新: 2026-11-12)", out)
        self.assertNotIn("古いまま", out)

    def test_max_age_option(self):
        run([PARTNERS, FULL, DIFF, "--date", "2026-11-12", "--state", self.state])
        code, _, _ = run([PARTNERS, FULL, DIFF, "--date", "2026-11-30", "--state", self.state, "--max-age", "0"])
        self.assertEqual(code, 0)                         # 止めれば今までどおり
        code, _, _ = run([PARTNERS, FULL, DIFF, "--date", "2026-11-15", "--max-age", "2"])
        self.assertEqual(code, 2)                         # --state なしでも指定すれば確かめる

    def test_without_state_default_is_off(self):
        code, out, _ = run([PARTNERS, FULL, DIFF, "--date", "2026-12-31"])
        self.assertEqual(code, 1)                         # 1回きりの確かめは今までどおり(要確認あり)
        self.assertFalse(json.loads(out)["freshness"]["stale"])

    def test_changes_csv_carries_the_warning(self):
        run([PARTNERS, FULL, DIFF, "--date", "2026-11-12", "--state", self.state])
        out_csv = self.tmp / "変わった取引先.csv"
        run([PARTNERS, FULL, DIFF, "--date", "2026-11-30", "--state", self.state, "--changes-csv", out_csv])
        rows = list(csv.reader(io.StringIO(out_csv.read_text(encoding="utf-8-sig"))))
        self.assertEqual(len([r for r in rows[1:] if len(r) > 1]), 0)  # 変わった取引先は0件
        self.assertTrue(any(r and r[0].startswith("注意: 公表データが古いまま") for r in rows))

    def test_report_and_csv_without_freshness_are_unchanged(self):
        res = {"on": "2026-11-12", "results": [], "changes": []}
        self.assertNotIn("公表データの一番新しい更新", format_text(res))
        self.assertNotIn("注意", changes_to_csv(res))


if __name__ == "__main__":
    unittest.main()
