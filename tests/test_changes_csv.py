"""0.3.1: 前回から変わった取引先だけを CSV に書く(--changes-csv)・取消/失効の日付を変化に付ける"""
import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import (changes_to_csv, check_partners, diff_results, load_partners_csv,  # noqa: E402
                          load_public_records, merge_records)
from invoicewatch.__main__ import main  # noqa: E402

DEMO = ROOT / "examples" / "demo"


def demo_days():
    p = load_partners_csv((DEMO / "取引先.csv").read_text(encoding="utf-8"))
    full = load_public_records((DEMO / "公表データ_全件_20261110.csv").read_bytes())
    diff = load_public_records((DEMO / "公表データ_差分_20261112.csv").read_bytes())
    d1 = check_partners(p, full, on="2026-11-10")
    d2 = check_partners(p, merge_records(full, diff), on="2026-11-12")
    return d1, d2


def run(*args, cwd=None):
    """コマンドを同じプロセスで動かす(Windows でも環境変数に左右されない)。引数の誤りは終了コード 2"""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(list(args))
        except SystemExit as e:
            code = e.code
    return SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr=err.getvalue())


class TestSince(unittest.TestCase):
    def test_revoked_change_carries_date(self):
        d1, d2 = demo_days()
        ch = [c for c in diff_results(d1, d2) if c["kind"] == "status"]
        self.assertEqual(len(ch), 1)
        self.assertEqual(ch[0]["number"], "T3000000000002")
        self.assertEqual(ch[0]["since"], "2026-11-11")

    def test_no_since_when_registered(self):
        d1, d2 = demo_days()
        back = diff_results(d2, d1)  # 取消 → 登録中 の向き: 日付は付けない
        st = [c for c in back if c["kind"] == "status"]
        self.assertEqual(len(st), 1)
        self.assertNotIn("since", st[0])


class TestChangesCsv(unittest.TestCase):
    def rows(self, text):
        return list(csv.reader(io.StringIO(text)))

    def test_only_changed_partners(self):
        d1, d2 = demo_days()
        d2["changes"] = diff_results(d1, d2)
        rows = self.rows(changes_to_csv(d2))
        self.assertEqual(rows[0][:4], ["名前", "登録番号", "区分", "変わったこと"])
        body = [r for r in rows[1:] if r and r[0] and not r[0].startswith("出典")]
        self.assertEqual(sorted(r[1] for r in body), ["T2000000000001", "T3000000000002", "T9111111111111"])  # 0.3.9: 失効の予定も
        rev = next(r for r in body if r[1] == "T3000000000002")
        self.assertEqual(rev[2], "個人")
        self.assertEqual(rev[6], "2026-11-11")
        self.assertIn("2026-11-11 以後", rev[7])
        self.assertTrue(rows[-1][0].startswith("出典"))

    def test_quiet_day_is_header_only(self):
        _, d2 = demo_days()
        d2["changes"] = []
        rows = [r for r in self.rows(changes_to_csv(d2)) if r]
        self.assertEqual(len(rows), 2)  # 見出し + 出典

    def test_formula_guard(self):
        res = {"results": [], "changes": [{"kind": "new", "name": "=HYPERLINK(\"x\")", "number": "T1", "now": "登録中"}]}
        rows = self.rows(changes_to_csv(res))
        self.assertTrue(rows[1][0].startswith("'="))


class TestCli(unittest.TestCase):
    def test_state_and_changes_csv(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            st, out = t / "見張り.json", t / "変わった取引先.csv"
            full = str(DEMO / "公表データ_全件_20261110.csv")
            diff = str(DEMO / "公表データ_差分_20261112.csv")
            r1 = run(str(DEMO / "取引先.csv"), full, "--state", str(st), "--date", "2026-11-10",
                     "--changes-csv", str(out), cwd=t)
            self.assertIn(r1.returncode, (0, 1), r1.stderr)
            first = out.read_bytes()
            self.assertTrue(first.startswith(b"\xef\xbb\xbf"))  # Excel 用の BOM
            self.assertEqual(len([r for r in csv.reader(io.StringIO(first.decode("utf-8-sig"))) if r]), 2)
            r2 = run(str(DEMO / "取引先.csv"), full, diff, "--state", str(st), "--date", "2026-11-12",
                     "--changes-csv", str(out), cwd=t)
            self.assertEqual(r2.returncode, 1, r2.stderr)
            text = out.read_text(encoding="utf-8-sig")
            self.assertIn("T3000000000002", text)
            self.assertIn("T9111111111111", text)
            self.assertNotIn("T9234567890123", text)  # 変わっていない取引先は入らない
            self.assertEqual(json.loads(st.read_text(encoding="utf-8"))["on"], "2026-11-12")

    def test_changes_csv_needs_prev_or_state(self):
        with tempfile.TemporaryDirectory() as t:
            r = run(str(DEMO / "取引先.csv"), str(DEMO / "公表データ_全件_20261110.csv"), "--changes-csv", str(Path(t) / "x.csv"))
            self.assertEqual(r.returncode, 2)
            self.assertIn("--changes-csv", r.stderr)


NODE_DEMO = r"""
const IW = require(process.argv[1]);
const fs = require('fs');
const p = IW.loadPartnersCsv(fs.readFileSync(process.argv[2], 'utf8'));
const full = IW.loadPublicRecords(fs.readFileSync(process.argv[3], 'utf8'));
const diff = IW.loadPublicRecords(fs.readFileSync(process.argv[4], 'utf8'));
const d1 = IW.checkPartners(p, full, '2026-11-10', null);
const d2 = IW.checkPartners(p, IW.mergeRecords(full, diff), '2026-11-12', null);
process.stdout.write(JSON.stringify(IW.diffResults(d1, d2)));
"""


@unittest.skipUnless(__import__("shutil").which("node"), "node が無い")
class TestWebSameSince(unittest.TestCase):
    def test_js_diff_has_same_since(self):
        r = subprocess.run(["node", "-e", NODE_DEMO, str(ROOT / "web" / "watch.js"), str(DEMO / "取引先.csv"),
                            str(DEMO / "公表データ_全件_20261110.csv"), str(DEMO / "公表データ_差分_20261112.csv")],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        d1, d2 = demo_days()
        self.assertEqual(json.loads(r.stdout), diff_results(d1, d2))


class TestFolderInput(unittest.TestCase):
    """Windows のコマンドプロンプトは * を広げないので、公表データはフォルダでも * でも渡せる(0.3.1)"""
    def test_folder_and_glob(self):
        import shutil
        from invoicewatch.__main__ import expand_records
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "公表データ"
            d.mkdir()
            shutil.copy(DEMO / "公表データ_全件_20261110.csv", d / "h_all.csv")
            shutil.copy(DEMO / "公表データ_差分_20261112.csv", d / "diff_20261112.csv")
            (d / "diff_20261112.zip.asc").write_text("署名", encoding="utf-8")  # 署名は読まない
            self.assertEqual([Path(f).name for f in expand_records([str(d)])], ["diff_20261112.csv", "h_all.csv"])
            self.assertEqual([Path(f).name for f in expand_records([str(d / "diff_*.csv")])], ["diff_20261112.csv"])
            st = Path(t) / "見張り.json"
            run(str(DEMO / "取引先.csv"), str(DEMO / "公表データ_全件_20261110.csv"), "--state", str(st), "--date", "2026-11-10")
            r = run(str(DEMO / "取引先.csv"), str(d), "--state", str(st), "--date", "2026-11-12", "--text")
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn("登録中 → 取消(2026-11-11 から", r.stdout)
            self.assertIn("ファイル 2つ", r.stderr)

    def test_empty_folder_stops(self):
        with tempfile.TemporaryDirectory() as t:
            r = run(str(DEMO / "取引先.csv"), t)
            self.assertEqual(r.returncode, 2)
            self.assertIn("公表データ", r.stderr)


if __name__ == "__main__":
    unittest.main()
