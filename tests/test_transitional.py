"""0.3.7: 取引日の時点で登録が無かった取引先(取消・失効・登録日より前)に、その取引日の経過措置の割合(80/70/50/30%・控除不可)を添える。
区切りは国税庁のお知らせ(令和8年9月)とインボイスQ&A 問113-3。割合は課税仕入れの時期で決まる(請求書の日付・支払日ではない)。"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from invoicewatch import check_partners, load_partners_csv, load_public_records  # noqa: E402
from invoicewatch.watch import transitional_rate  # noqa: E402
from test_invoicewatch import dl_row  # noqa: E402

REV = "T3000000000002"   # 個人事業者・2026-11-11 に取消
REG = "T9234567890123"   # 法人・登録中
LATE = "T9111111111111"  # 法人・2026-12-01 に登録
RECORDS = "\n".join([
    dl_row(1, REV, "04", kind="1", reg="2023-10-01", dis="2026-11-11", name=""),
    dl_row(2, REG, "01", reg="2023-10-01", name="見本商事株式会社"),
    dl_row(3, LATE, "01", reg="2026-12-01", name="株式会社見本工業"),
]) + "\n"


def run(csv_text, on="2026-12-07"):
    return check_partners(load_partners_csv(csv_text), load_public_records(RECORDS.encode("utf-8")), on=on)


class TestRate(unittest.TestCase):
    def test_boundaries(self):
        cases = {"2023-09-30": None, "2023-10-01": 80, "2026-09-30": 80, "2026-10-01": 70, "2028-09-30": 70,
                 "2028-10-01": 50, "2030-09-30": 50, "2030-10-01": 30, "2031-09-30": 30, "2031-10-01": 0}
        for d, want in cases.items():
            dr = transitional_rate(date.fromisoformat(d))
            self.assertEqual(None if dr is None else dr["rate"], want, d)


class TestCheck(unittest.TestCase):
    def test_revoked_after_sept_is_70(self):
        r = run(f"名前,登録番号,取引日\n佐藤見本(電気工事),{REV},2026-11-20\n")["results"][0]
        self.assertEqual(r["status"], "revoked")
        self.assertEqual(r["deduction_rate"], 70)
        self.assertTrue(any("経過措置で 70%" in n and "問113-3" in n for n in r["notes"]))

    def test_same_partner_before_revocation_has_no_rate(self):
        r = run(f"名前,登録番号,取引日\n佐藤見本(電気工事),{REV},2026-11-10\n")["results"][0]
        self.assertEqual(r["status"], "registered")
        self.assertIsNone(r["deduction_rate"])
        self.assertFalse(any("経過措置" in n for n in r["notes"]))

    def test_not_yet_in_september_is_80(self):
        r = run(f"名前,登録番号,取引日\n株式会社見本工業,{LATE},2026-09-25\n")["results"][0]
        self.assertEqual(r["status"], "not_yet")
        self.assertEqual(r["deduction_rate"], 80)

    def test_no_date_no_rate(self):
        # 取引日が無い行は今日の時点の判定なので、課税仕入れの時期が分からず割合は出さない
        r = run(f"名前,登録番号\n佐藤見本(電気工事),{REV}\n")["results"][0]
        self.assertEqual(r["status"], "revoked")
        self.assertIsNone(r["deduction_rate"])

    def test_not_found_has_no_rate(self):
        # 見つからないのは番号の写し間違いの恐れもあるので、登録が無いと決めつけない
        r = run("名前,登録番号,取引日\n載っていない株式会社,T1234567890123,2026-11-20\n")["results"][0]
        self.assertEqual(r["status"], "not_found")
        self.assertIsNone(r["deduction_rate"])

    def test_after_end_cannot_deduct(self):
        r = run(f"名前,登録番号,取引日\n佐藤見本(電気工事),{REV},2031-10-01\n", on="2031-10-02")["results"][0]
        self.assertEqual(r["deduction_rate"], 0)
        self.assertTrue(any("控除できません" in n for n in r["notes"]))

    def test_registered_never_has_rate(self):
        r = run(f"名前,登録番号,取引日\n見本商事株式会社,{REG},2027-01-05\n")["results"][0]
        self.assertEqual(r["status"], "registered")
        self.assertIsNone(r["deduction_rate"])


NODE = r'''
const IW = require(process.argv[1]);
const fs = require('fs');
const p = IW.loadPartnersCsv(fs.readFileSync(process.argv[2], 'utf8'));
const r = IW.loadPublicRecords(fs.readFileSync(process.argv[3], 'utf8'));
process.stdout.write(JSON.stringify(IW.checkPartners(p, r, process.argv[4], null)));
'''


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestWebSame(unittest.TestCase):
    def test_same_as_python(self):
        csv_text = ("名前,登録番号,取引日\n"
                    f"佐藤見本(電気工事),{REV},2026-11-20\n佐藤見本(電気工事),{REV},2026-09-30\n"
                    f"佐藤見本(電気工事),{REV},2031-12-01\n株式会社見本工業,{LATE},2026-10-15\n"
                    f"見本商事株式会社,{REG},2027-01-05\n佐藤見本(電気工事),{REV},\n")
        with tempfile.TemporaryDirectory() as d:
            pf, rf = Path(d) / "p.csv", Path(d) / "r.csv"
            pf.write_text(csv_text, encoding="utf-8")
            rf.write_text(RECORDS, encoding="utf-8")
            out = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), str(pf), str(rf), "2026-12-07"],
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(out.returncode, 0, out.stderr)
            js = json.loads(out.stdout)["results"]
        py = run(csv_text)["results"]
        self.assertEqual([r["deduction_rate"] for r in js], [r["deduction_rate"] for r in py])
        self.assertEqual([r["notes"] for r in js], [r["notes"] for r in py])
        self.assertEqual([r["deduction_rate"] for r in py], [70, None, 0, 70, None, None])


if __name__ == "__main__":
    unittest.main()
