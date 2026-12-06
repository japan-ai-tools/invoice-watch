"""0.3.6: 確認の記録(--log)。毎回、取引先ごとに いつ・どの時点の公表データで・どう判定したかを書き足す"""
import csv
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import (LOG_CSV_HEAD, check_log_header, check_partners, freshness, load_partners_csv,  # noqa: E402
                          load_public_records, log_rows_csv, merge_records)
from invoicewatch.__main__ import main  # noqa: E402

DEMO = ROOT / "examples" / "demo"
FULL = DEMO / "公表データ_全件_20261110.csv"
DIFF = DEMO / "公表データ_差分_20261112.csv"
PARTNERS = DEMO / "取引先.csv"


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main([str(a) for a in args])
        except SystemExit as e:
            code = e.code
    return SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr=err.getvalue())


def read_log(path):
    return list(csv.reader(io.StringIO(Path(path).read_bytes().decode("utf-8-sig"))))


class TestLogRows(unittest.TestCase):
    def test_one_row_per_partner_copied_from_result(self):
        p = load_partners_csv(PARTNERS.read_text(encoding="utf-8"))
        recs = merge_records(load_public_records(FULL.read_bytes()), load_public_records(DIFF.read_bytes()))
        res = check_partners(p, recs, on="2026-11-12")
        res["freshness"] = freshness(recs, on="2026-11-12", max_age=7)
        rows = list(csv.reader(io.StringIO(log_rows_csv(res, "2026-11-12T08:00:00", header=True))))
        self.assertEqual(rows[0], LOG_CSV_HEAD)
        self.assertEqual(len(rows) - 1, len(res["results"]))
        by_num = {r[4]: r for r in rows[1:]}
        revoked = by_num["T3000000000002"]
        self.assertEqual(revoked[0], "2026-11-12T08:00:00")
        self.assertEqual(revoked[1], "2026-11-12")
        self.assertEqual(revoked[2], res["freshness"]["data_as_of"])
        self.assertEqual(revoked[5], "個人")
        self.assertEqual(revoked[8], "要確認")
        for r, row in zip(res["results"], rows[1:]):
            self.assertEqual(row[7], r["status_ja"])  # 判定は結果をそのまま写す(作らない)
            self.assertEqual(row[8], "要確認" if r["alert"] else "")
            self.assertIn("国税庁", row[10])

    def test_formula_like_name_is_neutralized(self):
        res = {"on": "2026-11-12", "results": [{"name": "=HYPERLINK(\"x\")", "number": "T1", "status_ja": "見つからない", "alert": True}]}
        row = list(csv.reader(io.StringIO(log_rows_csv(res, "t"))))[0]
        self.assertTrue(row[3].startswith("'="))

    def test_api_source_label(self):
        res = {"on": "2026-11-12", "results": [{"name": "a", "number": "T1", "status_ja": "登録中"}]}
        row = list(csv.reader(io.StringIO(log_rows_csv(res, "t", source="api"))))[0]
        self.assertIn("Web-API", row[10])


class TestLogHeaderCheck(unittest.TestCase):
    def test_empty_means_write_header(self):
        self.assertTrue(check_log_header(b""))

    def test_own_log_is_appendable(self):
        data = ("﻿" + ",".join(LOG_CSV_HEAD) + "\r\n").encode("utf-8")
        self.assertFalse(check_log_header(data))

    def test_other_file_refused(self):
        with self.assertRaises(ValueError):
            check_log_header("名前,登録番号\r\n見本,T1\r\n".encode("utf-8"))

    def test_shift_jis_refused(self):
        with self.assertRaises(ValueError):
            check_log_header(",".join(LOG_CSV_HEAD).encode("cp932"))


class TestLogCli(unittest.TestCase):
    def test_two_runs_append_and_keep_old_rows(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "確認の記録.csv"
            st = Path(d) / "見張り.json"
            r1 = run(PARTNERS, FULL, "--state", st, "--date", "2026-11-10", "--log", log)
            self.assertEqual(r1.returncode, 0)  # 見本の 11/10 は要確認なし(終了コードは --log で変わらない)
            first = read_log(log)
            self.assertTrue(log.read_bytes().startswith(b"\xef\xbb\xbf"))  # Excel で開けるよう BOM
            r2 = run(PARTNERS, FULL, DIFF, "--state", st, "--date", "2026-11-12", "--log", log)
            self.assertEqual(r2.returncode, 1)
            rows = read_log(log)
            self.assertEqual(rows[0], LOG_CSV_HEAD)
            self.assertEqual(rows.count(LOG_CSV_HEAD), 1)  # 見出しは1回だけ
            self.assertEqual(rows[:len(first)], first)  # 前の行は消えない
            n = len(first) - 1
            self.assertEqual(len(rows) - 1, 2 * n)
            self.assertEqual({r[1] for r in rows[1:]}, {"2026-11-10", "2026-11-12"})
            day2 = {r[4]: r[7] for r in rows[1:] if r[1] == "2026-11-12"}
            self.assertEqual(day2["T3000000000002"], "取消")
            self.assertEqual(log.read_bytes().count(b"\xef\xbb\xbf"), 1)

    def test_refuses_foreign_file_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "大事な表.csv"
            st = Path(d) / "見張り.json"
            before = "名前,登録番号\r\n見本,T1\r\n".encode("utf-8")
            log.write_bytes(before)
            r = run(PARTNERS, FULL, "--state", st, "--log", log)
            self.assertEqual(r.returncode, 2)
            self.assertEqual(log.read_bytes(), before)
            self.assertFalse(st.exists())  # 止まった回は見張りの記録も書かない

    def test_missing_final_newline_does_not_glue_rows(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "確認の記録.csv"
            log.write_bytes(("﻿" + ",".join(LOG_CSV_HEAD)).encode("utf-8"))  # 最後の改行なし
            r = run(PARTNERS, FULL, "--date", "2026-11-10", "--log", log)
            self.assertIn(r.returncode, (0, 1))
            rows = read_log(log)
            self.assertEqual(rows[0], LOG_CSV_HEAD)
            self.assertTrue(all(len(x) == len(LOG_CSV_HEAD) for x in rows[1:]))
            self.assertGreater(len(rows), 1)

    def test_unreadable_records_write_no_log(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "確認の記録.csv"
            bad = Path(d) / "壊れた.zip"
            bad.write_bytes(b"not a zip")
            r = run(PARTNERS, bad, "--log", log)
            self.assertEqual(r.returncode, 2)
            self.assertFalse(log.exists())


if __name__ == "__main__":
    unittest.main()
