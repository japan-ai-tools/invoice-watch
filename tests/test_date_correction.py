"""0.3.17: 公表の日付の訂正を届ける。
国税庁の更新は過去に遡ることがある(差分データの訂正区分)。状態は同じままでも登録日・取消日・失効日が動くと、
その間の日の取引の扱い(登録のある相手か・経過措置の割合)が変わる。前の版は状態だけを比べたので、
失効のままで失効の日が早まった取引先は何も届かなかった。"""
import csv
import io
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
from invoicewatch.watch import changes_to_csv  # noqa: E402
from test_invoicewatch import dl_row  # noqa: E402

IND = "T3000000000002"  # 個人事業者
REG = "T9234567890123"  # 法人
PARTNERS = f"名前,登録番号\n佐藤見本(電気工事),{IND}\n見本商事株式会社,{REG}\n"


def rec_text(ind_reg="2023-10-01", ind_exp="", reg_reg="2023-10-01", reg_dis=""):
    return "\n".join([dl_row(1, IND, "03" if ind_exp else "01", kind="1", name="", reg=ind_reg, exp=ind_exp),
                      dl_row(2, REG, "04" if reg_dis else "01", reg=reg_reg, dis=reg_dis)]) + "\n"


def run(on="2026-12-13", partners=PARTNERS, **kw):
    return check_partners(load_partners_csv(partners), load_public_records(rec_text(**kw).encode("utf-8")), on=on)


class TestDiff(unittest.TestCase):
    def test_expiry_moved_earlier_while_expired(self):
        ch = diff_results(run(ind_exp="2026-10-01"), run(ind_exp="2026-07-01"))
        self.assertEqual(len(ch), 1, ch)
        c = ch[0]
        self.assertEqual((c["kind"], c["field"], c["before"], c["now"]), ("date", "失効年月日", "2026-10-01", "2026-07-01"))
        self.assertEqual((c["from"], c["until"]), ("2026-07-01", "2026-09-30"))
        self.assertEqual(c["number"], IND)

    def test_disposal_moved_later_while_revoked(self):
        ch = diff_results(run(reg_dis="2026-04-01"), run(reg_dis="2026-06-01"))
        self.assertEqual([(c["field"], c["from"], c["until"]) for c in ch], [("取消年月日", "2026-04-01", "2026-05-31")])

    def test_registration_date_corrected_while_registered(self):
        ch = diff_results(run(reg_reg="2023-10-01"), run(reg_reg="2024-01-01"))
        self.assertEqual([(c["field"], c["before"], c["now"], c["until"]) for c in ch],
                         [("登録年月日", "2023-10-01", "2024-01-01", "2023-12-31")])

    def test_same_dates_are_silent(self):
        self.assertEqual(diff_results(run(ind_exp="2026-07-01"), run(ind_exp="2026-07-01", on="2026-12-14")), [])

    def test_status_change_is_not_doubled(self):
        # 状態が変わった日は、今までどおり状態の1行だけ(日付の行を足さない)
        ch = diff_results(run(), run(ind_exp="2026-12-01"))
        self.assertEqual([c["kind"] for c in ch], ["status"])

    def test_future_end_date_moves_as_ending_only(self):
        # 登録中のまま失効の予定の日が動いたときは ending の1行(0.3.9)。日付の行にしない
        ch = diff_results(run(ind_exp="2027-04-01"), run(ind_exp="2027-01-01"))
        self.assertEqual([c["kind"] for c in ch], ["ending"])

    def test_empty_date_is_not_a_correction(self):
        # 古い版の結果・データの取り方の違いで日付が空の行は比べない(版を上げた日に余計に届かない)
        old = run(ind_exp="2026-10-01")
        for r in old["results"]:
            r["expire_date"] = ""
            r["registration_date"] = ""
        self.assertEqual(diff_results(old, run(ind_exp="2026-07-01")), [])

    def test_date_format_difference_is_not_a_correction(self):
        old = run(ind_exp="2026-07-01")
        for r in old["results"]:
            if r["expire_date"]:
                r["expire_date"] = "2026/07/01"
        self.assertEqual(diff_results(old, run(ind_exp="2026-07-01")), [])

    def test_with_transaction_date_status_flip_wins(self):
        # 取引日のある行で、訂正で取引日の時点の状態が変わったら状態の1行(経過措置の割合は状態の判定のほうに出る)
        p = f"名前,登録番号,取引日\n佐藤見本(電気工事),{IND},2026-08-15\n"
        ch = diff_results(run(partners=p, ind_exp="2026-10-01"), run(partners=p, ind_exp="2026-07-01"))
        self.assertEqual([(c["kind"], c["before"], c["now"]) for c in ch], [("status", "登録中", "失効")])

    def test_report_and_csv(self):
        after = run(ind_exp="2026-07-01")
        res = dict(after, changes=diff_results(run(ind_exp="2026-10-01"), after))
        txt = format_text(res)
        self.assertIn("公表の失効年月日 2026-10-01 → 2026-07-01", txt)
        self.assertIn("2026-07-01 から 2026-09-30 までの取引の請求書を確かめてください", txt)
        self.assertIn("(個人事業者)", txt)
        rows = list(csv.reader(io.StringIO(changes_to_csv(res))))
        self.assertEqual(rows[1][3], "公表の失効年月日")
        self.assertEqual((rows[1][4], rows[1][5], rows[1][6]), ("2026-10-01", "2026-07-01", "2026-07-01"))
        self.assertIn("2026-07-01 から 2026-09-30 までの取引の請求書", rows[1][7])

    def test_registration_correction_csv_has_no_end_date(self):
        after = run(reg_reg="2024-01-01")
        res = dict(after, changes=diff_results(run(), after))
        rows = list(csv.reader(io.StringIO(changes_to_csv(res))))
        self.assertEqual((rows[1][3], rows[1][6]), ("公表の登録年月日", ""))


NODE = r'''
const IW = require(process.argv[1]);
const fs = require('fs');
const p = IW.loadPartnersCsv(fs.readFileSync(process.argv[2], 'utf8'));
const a = IW.checkPartners(p, IW.loadPublicRecords(fs.readFileSync(process.argv[3], 'utf8')), "2026-12-13", null);
const b = IW.checkPartners(p, IW.loadPublicRecords(fs.readFileSync(process.argv[4], 'utf8')), "2026-12-13", null);
process.stdout.write(JSON.stringify({ab: IW.diffResults(a, b), ba: IW.diffResults(b, a)}));
'''


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestWebSame(unittest.TestCase):
    def test_same_as_python(self):
        k1 = dict(ind_exp="2026-10-01", reg_reg="2023-10-01", reg_dis="2026-04-01")
        k2 = dict(ind_exp="2026-07-01", reg_reg="2024-01-01", reg_dis="2026-06-01")
        with tempfile.TemporaryDirectory() as d:
            pf, r1, r2 = Path(d) / "p.csv", Path(d) / "r1.csv", Path(d) / "r2.csv"
            pf.write_text(PARTNERS, encoding="utf-8")
            r1.write_text(rec_text(**k1), encoding="utf-8")
            r2.write_text(rec_text(**k2), encoding="utf-8")
            out = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), str(pf), str(r1), str(r2)],
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(out.returncode, 0, out.stderr)
            js = json.loads(out.stdout)
        pa, pb = run(**k1), run(**k2)
        self.assertEqual(js["ab"], diff_results(pa, pb))
        self.assertEqual(js["ba"], diff_results(pb, pa))
        self.assertEqual(sorted(c["field"] for c in js["ab"]), ["取消年月日", "失効年月日", "登録年月日"])


if __name__ == "__main__":
    unittest.main()
