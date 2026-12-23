"""0.3.32: 2回目からは、全件データなしで差分だけを渡せば見張れる

全件データと照らした日に、--state の記録へ取引先の番号の公表の記録だけを残す。次の回は差分だけを渡せば、
残した記録の上に差分を重ねて、全件データで照らしたのと同じ答えを出す。前の版は --state と差分だけを渡すと、
差分に出てこない取引先を全部「公表データに見つからない」(変わった)として届けてしまった。
"""
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch.__main__ import main, public_records_for_state, state_records  # noqa: E402

DEMO = ROOT / "examples" / "demo"
PARTNERS = DEMO / "取引先.csv"
FULL = DEMO / "公表データ_全件_20261110.csv"
NOV = DEMO / "公表データ_差分_20261112.csv"
JAN = DEMO / "公表データ_差分_20270105.csv"


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main([str(a) for a in args])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def results_of(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))["results"]


class TestStateDiff(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.st = self.d / "s.json"

    def tearDown(self):
        shutil.rmtree(self.d)

    def first(self):
        code, _, _ = run(PARTNERS, FULL, NOV, "--state", self.st, "--date", "2026-11-12")
        self.assertEqual(code, 1)  # 初回で要確認あり
        return json.loads(self.st.read_text(encoding="utf-8"))

    def test_first_full_run_saves_partner_records_only(self):
        st = self.first()
        pr = st["public_records"]
        self.assertEqual(pr["version"], 1)
        self.assertEqual(pr["as_of"], "2026-11-12")
        self.assertEqual(sorted(pr["numbers"]), sorted(["T9234567890123", "T9111111111111", "T2000000000001", "T3000000000002"]))
        self.assertTrue(set(pr["records"]) <= set(pr["numbers"]))
        self.assertNotIn("T5000000000004", json.dumps(st))  # 取引先でない事業者の記録は残さない

    def test_diff_only_next_day_same_answer_as_full(self):
        self.first()
        code, out, err = run(PARTNERS, JAN, "--state", self.st, "--date", "2027-01-05", "--text")
        self.assertEqual(code, 1)
        self.assertIn("全件データは要りません", err)
        self.assertIn("差分 1つを重ねて照らしました", out)
        self.assertIn("山田見本(内装)(個人事業者) T2000000000001: 登録中 → 失効(2027-01-01 から", out)
        self.assertNotIn("公表データに見つからない", out)
        self.assertNotIn("差分だけで見ました", out)
        got = results_of(self.st)
        o = self.d / "full.json"
        run(PARTNERS, FULL, NOV, JAN, "--date", "2027-01-05", "--out", o)
        self.assertEqual(got, results_of(o))

    def test_only_partner_change_is_delivered(self):
        self.first()
        run(PARTNERS, JAN, "--state", self.st, "--date", "2027-01-05")
        ch = json.loads(self.st.read_text(encoding="utf-8"))["changes"]
        self.assertEqual([c["number"] for c in ch], ["T2000000000001"])

    def test_no_change_day_exit_0(self):
        self.first()
        run(PARTNERS, JAN, "--state", self.st, "--date", "2027-01-05")
        code, out, _ = run(PARTNERS, JAN, "--state", self.st, "--date", "2027-01-06", "--text")
        self.assertEqual(code, 0)
        self.assertIn("■ 前回から変わった取引先: 0件(変化なし)", out)

    def test_same_diff_twice_does_not_grow(self):
        self.first()
        run(PARTNERS, JAN, "--state", self.st, "--date", "2027-01-05")
        a = json.loads(self.st.read_text(encoding="utf-8"))["public_records"]["records"]
        run(PARTNERS, JAN, NOV, "--state", self.st, "--date", "2027-01-05")
        b = json.loads(self.st.read_text(encoding="utf-8"))["public_records"]["records"]
        self.assertEqual(a, b)

    def test_old_state_without_records_stops(self):
        self.first()
        st = json.loads(self.st.read_text(encoding="utf-8"))
        del st["public_records"]
        self.st.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        before = self.st.read_bytes()
        code, out, err = run(PARTNERS, JAN, "--state", self.st, "--date", "2027-01-05", "--text")
        self.assertEqual(code, 2)
        self.assertIn("全件データも一緒に渡してください", err)
        self.assertEqual(self.st.read_bytes(), before)

    def test_added_partner_stops(self):
        self.first()
        p2 = self.d / "p.csv"
        p2.write_text(PARTNERS.read_text(encoding="utf-8").rstrip("\n") + "\n新しい見本,T8888888888888,\n", encoding="utf-8")
        before = self.st.read_bytes()
        code, _, err = run(p2, JAN, "--state", self.st, "--date", "2027-01-05")
        self.assertEqual(code, 2)
        self.assertIn("1件", err)
        self.assertIn("T8888888888888", err)
        self.assertEqual(self.st.read_bytes(), before)
        # 全件データも渡せば続けられ、次からは差分だけでよい
        self.assertEqual(run(p2, FULL, NOV, JAN, "--state", self.st, "--date", "2027-01-05")[0], 1)
        self.assertIn("T8888888888888", json.loads(self.st.read_text(encoding="utf-8"))["public_records"]["numbers"])
        self.assertNotEqual(run(p2, JAN, "--state", self.st, "--date", "2027-01-06")[0], 2)

    def test_removed_partner_is_fine(self):
        self.first()
        p2 = self.d / "p.csv"
        lines = PARTNERS.read_text(encoding="utf-8").splitlines()
        p2.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
        code, _, _ = run(p2, JAN, "--state", self.st, "--date", "2027-01-05")
        self.assertNotEqual(code, 2)

    def test_first_run_with_diffs_only_saves_no_base(self):
        run(PARTNERS, NOV, "--state", self.st, "--date", "2026-11-12")
        self.assertNotIn("public_records", json.loads(self.st.read_text(encoding="utf-8")))
        code, _, err = run(PARTNERS, JAN, "--state", self.st, "--date", "2027-01-05")
        self.assertEqual(code, 2)
        self.assertIn("差分だけで始めた記録", err)

    def test_not_found_stays_not_found(self):
        p2 = self.d / "p.csv"
        p2.write_text("名前,登録番号\n見本商事株式会社,T9234567890123\n載っていない見本,T7777777777777\n", encoding="utf-8")
        run(p2, FULL, NOV, "--state", self.st, "--date", "2026-11-12")
        code, out, _ = run(p2, JAN, "--state", self.st, "--date", "2027-01-05")
        self.assertEqual(code, 0)  # 変わっていない
        rows = {r["number"]: r["status"] for r in results_of(self.st)}
        self.assertEqual(rows["T7777777777777"], "not_found")

    def test_out_json_has_no_saved_records(self):
        self.first()
        o = self.d / "o.json"
        run(PARTNERS, JAN, "--state", self.st, "--date", "2027-01-05", "--out", o)
        res = json.loads(o.read_text(encoding="utf-8"))
        self.assertNotIn("public_records", res)
        self.assertEqual(res["state_records"]["diff_files"], 1)

    def test_readme_block_is_real_output(self):
        self.first()
        _, out, _ = run(PARTNERS, JAN, "--state", self.st, "--date", "2027-01-05", "--text")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        m = re.search(r"\*\*2回目からは、全件データなしで差分だけを渡せば見張れます.*?```\n.*?```\n```\n(.*?)```", readme, re.S)
        self.assertIsNotNone(m)
        block = m.group(1).strip("\n").splitlines()
        lines = out.splitlines()
        i = lines.index(block[0])
        self.assertEqual(lines[i:i + len(block)], block)


class TestHelpers(unittest.TestCase):
    def test_dedupe_keeps_first_order(self):
        a = {"number": "T1", "updateDate": "2026-01-01"}
        b = {"number": "T1", "updateDate": "2026-02-01"}
        pr = public_records_for_state({"T1": [a, b, dict(a)]}, {"T1"}, "2026-02-01", "x")
        self.assertEqual(pr["records"]["T1"], [a, b])

    def test_bad_version_stops(self):
        with self.assertRaises(ValueError):
            state_records({"public_records": {"version": 99, "numbers": [], "records": {}}}, set())


if __name__ == "__main__":
    unittest.main()
