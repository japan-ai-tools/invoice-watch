"""0.3.18: 期間の確かめ(--period)と、全件データ+差分で取消・失効になった取引先の取引日の判定。

1) 年末・確定申告の前に「この1年のうち登録が無かった日がある取引先」を、日付と経過措置の割合つきで出す。
2) 前の版は、全件データ(登録中)の上に差分(取消)を重ねると、古い版の記録も「登録の期間」として見たので、
   取消の日より後の取引日を「登録中」と答えていた(同じ登録年月日の記録は同じ期間の古い版・新しい版)。"""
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
from invoicewatch import check_partners, load_partners_csv, load_public_records, merge_records, parse_period  # noqa: E402
from invoicewatch.__main__ import main  # noqa: E402
from invoicewatch.report import format_text  # noqa: E402
from test_invoicewatch import dl_row  # noqa: E402

IND = "T3000000000002"  # 個人事業者
REG = "T9234567890123"  # 法人
NEW = "T9111111111111"  # 法人(期間の途中から登録)
PARTNERS = f"名前,登録番号\n佐藤見本(電気工事),{IND}\n見本商事株式会社,{REG}\n株式会社見本工業,{NEW}\n"


def records(full, diff=""):
    parts = [load_public_records(full.encode("utf-8"))]
    if diff:
        parts.append(load_public_records(diff.encode("utf-8")))
    return merge_records(*parts)


FULL = "\n".join([dl_row(1, IND, "01", kind="1", name="", reg="2024-01-01", upd="2026-06-01"),
                  dl_row(2, REG, "01", reg="2023-10-01", upd="2026-06-01"),
                  dl_row(3, NEW, "01", reg="2026-04-01", upd="2026-06-01")]) + "\n"
# 差分: 個人事業者が 2026-07-01 に失効(全件データの記録は「登録中」のまま残る)
DIFF = dl_row(1, IND, "03", kind="1", name="", reg="2024-01-01", upd="2026-07-02", exp="2026-07-01") + "\n"


def run(partners=PARTNERS, full=FULL, diff=DIFF, on="2026-12-14", period="2026"):
    return check_partners(load_partners_csv(partners), records(full, diff), on=on, period=period)


def row(res, num):
    return next(r for r in res["results"] if r["number"] == num)


class TestParsePeriod(unittest.TestCase):
    def test_year_and_range(self):
        self.assertEqual([d.isoformat() for d in parse_period("2026")], ["2026-01-01", "2026-12-31"])
        self.assertEqual([d.isoformat() for d in parse_period("2026-04-01:2027-03-31")], ["2026-04-01", "2027-03-31"])
        self.assertEqual([d.isoformat() for d in parse_period("令和8年4月1日〜令和9年3月31日")], ["2026-04-01", "2027-03-31"])
        self.assertEqual([d.isoformat() for d in parse_period("２０２６")], ["2026-01-01", "2026-12-31"])

    def test_before_invoice_start_is_clipped(self):
        self.assertEqual(parse_period("2023")[0].isoformat(), "2023-10-01")

    def test_bad(self):
        for t in ("去年", "2026-13-01:2026-12-31", "2026-12-31:2026-01-01", "2022"):
            with self.assertRaises(ValueError, msg=t):
                parse_period(t)


class TestGaps(unittest.TestCase):
    def test_expired_in_the_middle_split_by_rate(self):
        r = row(run(), IND)
        self.assertTrue(r["alert"])
        self.assertEqual(len(r["gaps"]), 1)
        g = r["gaps"][0]
        self.assertEqual((g["from"], g["until"], g["status"]), ("2026-07-01", "2026-12-31", "expired"))
        # 経過措置の割合は 2026-10-01 で 80% → 70% に変わる
        self.assertEqual([(x["from"], x["until"], x["rate"]) for x in g["rates"]],
                         [("2026-07-01", "2026-09-30", 80), ("2026-10-01", "2026-12-31", 70)])
        self.assertTrue(any("2026-07-01〜2026-12-31 は登録がありません(失効)" in n and "80%" in n and "70%" in n for n in r["notes"]))

    def test_registered_mid_period_is_not_yet_before(self):
        g = row(run(), NEW)["gaps"]
        self.assertEqual([(x["from"], x["until"], x["status"]) for x in g], [("2026-01-01", "2026-03-31", "not_yet")])
        self.assertEqual(g[0]["rates"][0]["rate"], 80)

    def test_registered_all_period_has_no_gaps(self):
        r = row(run(), REG)
        self.assertNotIn("gaps", r)
        self.assertFalse(r["alert"])

    def test_summary(self):
        res = run()
        self.assertEqual(res["period"], {"from": "2026-01-01", "until": "2026-12-31", "gaps": 2})

    def test_re_registration_gap_in_between(self):
        # Web-API の履歴: 2024-01-01 登録 → 2025-04-01 取消 → 2025-10-01 再登録
        recs = {"announcement": [
            {"registratedNumber": IND, "process": "04", "kind": "1", "registrationDate": "2024-01-01", "disposalDate": "2025-04-01",
             "updateDate": "2025-04-01", "latest": "0"},
            {"registratedNumber": IND, "process": "01", "kind": "1", "registrationDate": "2025-10-01", "updateDate": "2025-10-01", "latest": "1"}]}
        res = check_partners(load_partners_csv(f"名前,登録番号\n佐藤見本,{IND}\n"), load_public_records(recs), on="2026-12-14",
                             period="2025-01-01:2025-12-31")
        g = res["results"][0]["gaps"]
        self.assertEqual([(x["from"], x["until"], x["status"]) for x in g], [("2025-04-01", "2025-09-30", "revoked")])

    def test_no_period_keeps_old_output(self):
        res = run(period=None)
        self.assertNotIn("period", res)
        self.assertTrue(all("gaps" not in r for r in res["results"]))

    def test_no_number_and_not_found_have_no_gaps(self):
        p = "名前,登録番号\n一人親方見本,\n見本不明,T1234567890123\n"
        res = run(partners=p)
        self.assertTrue(all("gaps" not in r for r in res["results"]))

    def test_report(self):
        txt = format_text(run())
        self.assertIn("■ 期間 2026-01-01〜2026-12-31 に登録の無い日があった取引先: 2件", txt)
        self.assertIn("佐藤見本(電気工事)(個人事業者) T3000000000002: 2026-07-01〜2026-12-31(失効)", txt)
        self.assertIn("株式会社見本工業 T9111111111111: 2026-01-01〜2026-03-31(登録日より前)", txt)


class TestMergedDiffWithDate(unittest.TestCase):
    """全件データ(登録中)+差分(失効)で、失効の日より後の取引日を「登録中」と言わない(前の版の誤り)"""

    def test_after_expiry_is_expired(self):
        p = f"名前,登録番号,取引日\n佐藤見本(電気工事),{IND},2026-08-15\n佐藤見本(電気工事),{IND},2026-05-15\n"
        res = check_partners(load_partners_csv(p), records(FULL, DIFF), on="2026-12-14")
        by_date = {r["date"]: r for r in res["results"]}
        self.assertEqual(by_date["2026-08-15"]["status"], "expired")
        self.assertEqual(by_date["2026-08-15"]["deduction_rate"], 80)
        self.assertEqual(by_date["2026-05-15"]["status"], "registered")

    def test_same_when_diff_given_first(self):
        # 渡す順が逆でも、更新年月日の新しい記録を使う
        p = f"名前,登録番号,取引日\n佐藤見本(電気工事),{IND},2026-08-15\n"
        recs = merge_records(load_public_records(DIFF.encode("utf-8")), load_public_records(FULL.encode("utf-8")))
        self.assertEqual(check_partners(load_partners_csv(p), recs, on="2026-12-14")["results"][0]["status"], "expired")


class TestCli(unittest.TestCase):
    def test_period_option_and_error(self):
        with tempfile.TemporaryDirectory() as d:
            pf, f1, f2 = Path(d) / "p.csv", Path(d) / "full.csv", Path(d) / "diff.csv"
            pf.write_text(PARTNERS, encoding="utf-8")
            f1.write_text(FULL, encoding="utf-8")
            f2.write_text(DIFF, encoding="utf-8")
            out = Path(d) / "out.json"
            code = main([str(pf), str(f1), str(f2), "--date", "2026-12-14", "--period", "2026", "--out", str(out)])
            self.assertEqual(code, 1)
            res = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(res["period"]["gaps"], 2)
            self.assertEqual(main([str(pf), str(f1), "--period", "去年"]), 2)


NODE = r'''
const IW = require(process.argv[1]);
const fs = require('fs');
const p = IW.loadPartnersCsv(fs.readFileSync(process.argv[2], 'utf8'));
const recs = IW.mergeRecords(IW.loadPublicRecords(fs.readFileSync(process.argv[3], 'utf8')), IW.loadPublicRecords(fs.readFileSync(process.argv[4], 'utf8')));
const res = IW.checkPartners(p, recs, "2026-12-14", null, process.argv[5]);
process.stdout.write(JSON.stringify(res));
'''


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestWebSame(unittest.TestCase):
    def _js(self, partners, period):
        with tempfile.TemporaryDirectory() as d:
            pf, f1, f2 = Path(d) / "p.csv", Path(d) / "f.csv", Path(d) / "d.csv"
            pf.write_text(partners, encoding="utf-8")
            f1.write_text(FULL, encoding="utf-8")
            f2.write_text(DIFF, encoding="utf-8")
            out = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), str(pf), str(f1), str(f2), period],
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(out.returncode, 0, out.stderr)
            return json.loads(out.stdout)

    def test_same_as_python(self):
        js = self._js(PARTNERS, "2026")
        py = run()
        self.assertEqual(js["period"], py["period"])
        self.assertEqual([r.get("gaps") for r in js["results"]], [r.get("gaps") for r in py["results"]])
        self.assertEqual([r["notes"] for r in js["results"]], [r["notes"] for r in py["results"]])
        self.assertEqual([r["alert"] for r in js["results"]], [r["alert"] for r in py["results"]])

    def test_dated_rows_same_as_python(self):
        p = f"名前,登録番号,取引日\n佐藤見本(電気工事),{IND},2026-08-15\n"
        js = self._js(p, "2026-04-01:2027-03-31")
        py = run(partners=p, period="2026-04-01:2027-03-31")
        self.assertEqual(js["results"][0]["status"], "expired")
        self.assertEqual(js["results"][0]["gaps"], py["results"][0]["gaps"])


if __name__ == "__main__":
    unittest.main()
