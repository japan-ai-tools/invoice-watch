"""0.3.8: 登録番号の欄が空の取引先は「形の誤り」ではなく「登録番号なし(登録のない相手として扱う)」。
会計ソフトの書き出しでは免税事業者(一人親方など)の行が空のまま並ぶ。毎回 要確認で騒がず、取引日があれば
その日の経過措置の割合を添える。欄に番号を入れた日は、名前が同じなら「登録番号なし → 登録中」の1行で届ける。"""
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
from invoicewatch import check_partners, diff_results, load_partners_csv, load_public_records  # noqa: E402
from invoicewatch.report import format_text  # noqa: E402
from test_invoicewatch import dl_row  # noqa: E402

IND = "T3000000000002"  # 個人事業者・登録中
REG = "T9234567890123"  # 法人・登録中
RECORDS = "\n".join([
    dl_row(1, IND, "01", kind="1", reg="2023-10-01", name=""),
    dl_row(2, REG, "01", reg="2023-10-01", name="見本商事株式会社"),
]) + "\n"


def run(csv_text, on="2026-12-07"):
    return check_partners(load_partners_csv(csv_text), load_public_records(RECORDS.encode("utf-8")), on=on)


class TestCheck(unittest.TestCase):
    def test_blank_is_no_number_not_alert(self):
        res = run(f"名前,登録番号\n田中見本(大工),\n見本商事株式会社,{REG}\n")
        r = res["results"][0]
        self.assertEqual(r["status"], "no_number")
        self.assertFalse(r["alert"])
        self.assertEqual(res["alerts"], 0)
        self.assertEqual(res["summary"]["no_number"], 1)
        self.assertEqual(res["summary"]["bad_number"], 0)
        self.assertFalse(any(n == "登録番号がありません" for n in r["notes"]))
        self.assertTrue(any("登録のない相手" in n for n in r["notes"]))

    def test_spaces_only_is_blank(self):
        r = run("名前,登録番号\n田中見本(大工), 　\n")["results"][0]
        self.assertEqual(r["status"], "no_number")

    def test_bad_form_is_still_alert(self):
        # 欄に何か書いてあって形が違うのは、今までどおり 形の誤り・要確認(写し間違いの恐れ)
        r = run("名前,登録番号\n田中見本(大工),T12345\n")["results"][0]
        self.assertEqual(r["status"], "bad_number")
        self.assertTrue(r["alert"])

    def test_rate_on_transaction_date(self):
        res = run("名前,登録番号,取引日\n田中見本(大工),,2026-09-30\n田中見本(大工),,2026-10-01\n田中見本(大工),,2031-10-01\n")
        self.assertEqual([r["deduction_rate"] for r in res["results"]], [80, 70, 0])
        self.assertTrue(any("経過措置で 70%" in n for n in res["results"][1]["notes"]))

    def test_unreadable_date_is_alert(self):
        r = run("名前,登録番号,取引日\n田中見本(大工),,来月\n")["results"][0]
        self.assertEqual(r["status"], "no_number")
        self.assertTrue(r["alert"])
        self.assertIsNone(r["deduction_rate"])

    def test_report_section(self):
        txt = format_text(run(f"名前,登録番号,取引日\n田中見本(大工),,2026-11-20\n見本商事株式会社,{REG},2026-11-20\n"))
        self.assertIn("■ 登録番号なし(登録のない相手として扱った): 1件", txt)
        self.assertIn("田中見本(大工): 取引日 2026-11-20 の経過措置 70%", txt)
        self.assertIn("■ 要確認: 0件", txt)
        self.assertIn("■ 問題なし: 1件", txt)


class TestDiff(unittest.TestCase):
    def test_number_filled_in_is_one_status_change(self):
        before = run("名前,登録番号\n田中見本(大工),\n")
        after = run(f"名前,登録番号\n田中見本(大工),{IND}\n")
        ch = diff_results(before, after)
        self.assertEqual(len(ch), 1, ch)
        self.assertEqual(ch[0]["kind"], "status")
        self.assertEqual(ch[0]["before"], "登録番号なし(登録のない相手として扱う)")
        self.assertEqual(ch[0]["now"], "登録中")

    def test_number_removed_is_one_status_change(self):
        ch = diff_results(run(f"名前,登録番号\n(株)見本商事,{REG}\n"), run("名前,登録番号\n株式会社見本商事,\n"))
        self.assertEqual([c["kind"] for c in ch], ["status"])

    def test_unchanged_blank_is_silent(self):
        csv_text = "名前,登録番号,取引日\n田中見本(大工),,2026-11-20\n"
        self.assertEqual(diff_results(run(csv_text), run(csv_text)), [])

    def test_old_version_bad_number_is_same(self):
        # 0.3.7 までの記録では空の欄は bad_number。版を上げた日に「形の誤り → 登録番号なし」と届かない
        old = run("名前,登録番号\n田中見本(大工),\n")
        for r in old["results"]:
            r["status"], r["status_ja"] = "bad_number", "登録番号の形の誤り"
        self.assertEqual(diff_results(old, run("名前,登録番号\n田中見本(大工),\n")), [])

    def test_different_names_not_paired(self):
        ch = diff_results(run("名前,登録番号\n田中見本(大工),\n"), run(f"名前,登録番号\n鈴木見本,{IND}\n"))
        self.assertEqual(sorted(c["kind"] for c in ch), ["new", "removed"])


NODE = r'''
const IW = require(process.argv[1]);
const fs = require('fs');
const rec = IW.loadPublicRecords(fs.readFileSync(process.argv[4], 'utf8'));
const a = IW.checkPartners(IW.loadPartnersCsv(fs.readFileSync(process.argv[2], 'utf8')), rec, "2026-12-07", null);
const b = IW.checkPartners(IW.loadPartnersCsv(fs.readFileSync(process.argv[3], 'utf8')), rec, "2026-12-07", null);
process.stdout.write(JSON.stringify({a: a, changes: IW.diffResults(a, b)}));
'''


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestWebSame(unittest.TestCase):
    def test_same_as_python(self):
        a_csv = ("名前,登録番号,取引日\n田中見本(大工),,2026-09-30\n田中見本(大工),,2026-10-01\n"
                 f"見本商事株式会社,{REG},2026-11-20\n鈴木見本,,来月\n山田見本,,\n")
        b_csv = (f"名前,登録番号,取引日\n田中見本(大工),{IND},2026-09-30\n田中見本(大工),,2026-10-01\n"
                 f"見本商事株式会社,,2026-11-20\n鈴木見本,,来月\n山田見本,,\n")
        with tempfile.TemporaryDirectory() as d:
            af, bf, rf = Path(d) / "a.csv", Path(d) / "b.csv", Path(d) / "r.csv"
            af.write_text(a_csv, encoding="utf-8")
            bf.write_text(b_csv, encoding="utf-8")
            rf.write_text(RECORDS, encoding="utf-8")
            out = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), str(af), str(bf), str(rf)],
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(out.returncode, 0, out.stderr)
            js = json.loads(out.stdout)
        pa, pb = run(a_csv), run(b_csv)
        for key in ("status", "deduction_rate", "notes", "alert"):
            self.assertEqual([r[key] for r in js["a"]["results"]], [r[key] for r in pa["results"]], key)
        py_ch = diff_results(pa, pb)
        self.assertEqual(js["changes"], py_ch)
        self.assertEqual([c["kind"] for c in py_ch], ["status", "status"])


if __name__ == "__main__":
    unittest.main()
