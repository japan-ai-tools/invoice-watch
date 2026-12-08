"""0.3.9: これから登録が終わる取引先を前もって知らせる。
判定の日には登録中でも、公表データに判定の日より後の失効・取消の日が載っていれば、報告の別の欄に出し、
見張りでは「その日付が載った日」に1行で届ける(前は失効の当日まで何も届かなかった)。
登録の取消しを求める届出書を出した事業者は、原則 翌課税期間の初日に失効する(国税庁 D1-70)。"""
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


def recs(ind_exp="", reg_dis=""):
    return load_public_records(("\n".join([
        dl_row(1, IND, "03" if ind_exp else "01", kind="1", name="", exp=ind_exp),
        dl_row(2, REG, "04" if reg_dis else "01", dis=reg_dis),
    ]) + "\n").encode("utf-8"))


def run(records, on="2026-12-08", partners=PARTNERS):
    return check_partners(load_partners_csv(partners), records, on=on)


class TestCheck(unittest.TestCase):
    def test_future_expiry_is_registered_with_ends_on(self):
        r = run(recs(ind_exp="2027-01-01"))["results"][0]
        self.assertEqual(r["status"], "registered")
        self.assertEqual(r["ends_on"], "2027-01-01")
        self.assertEqual(r["ends_as"], "expired")
        self.assertFalse(r["alert"])
        self.assertTrue(any("2027-01-01 に失効になります" in n and "70%" in n for n in r["notes"]))

    def test_past_expiry_is_expired_without_ends_on(self):
        r = run(recs(ind_exp="2026-12-01"))["results"][0]
        self.assertEqual(r["status"], "expired")
        self.assertNotIn("ends_on", r)

    def test_end_on_judgment_day_is_already_expired(self):
        r = run(recs(ind_exp="2026-12-08"))["results"][0]
        self.assertEqual(r["status"], "expired")
        self.assertNotIn("ends_on", r)

    def test_no_end_date_no_note(self):
        r = run(recs())["results"][1]
        self.assertNotIn("ends_on", r)
        self.assertFalse(any("になります" in n for n in r["notes"]))

    def test_transaction_date_row_still_gets_upcoming(self):
        # 取引日の時点の判定は今までどおり。判定の日より後に終わる予定なら、その行にも知らせる
        res = run(recs(reg_dis="2027-04-01"), partners=f"名前,登録番号,取引日\n見本商事株式会社,{REG},2026-11-20\n")
        r = res["results"][0]
        self.assertEqual(r["status"], "registered")
        self.assertEqual(r["ends_on"], "2027-04-01")
        self.assertEqual(r["ends_as"], "revoked")

    def test_rate_after_transitional_end(self):
        r = run(recs(ind_exp="2031-10-01"))["results"][0]
        self.assertTrue(any("控除できません" in n for n in r["notes"]))

    def test_report_section(self):
        txt = format_text(run(recs(ind_exp="2027-01-01", reg_dis="2026-12-20")))
        self.assertIn("■ これから登録が終わる取引先: 2件(今は登録中)", txt)
        a = txt.index("見本商事株式会社 T9234567890123: 2026-12-20 に取消")
        b = txt.index("佐藤見本(電気工事)(個人事業者) T3000000000002: 2027-01-01 に失効")
        self.assertLess(a, b)  # 日付の早い順
        self.assertIn("■ 要確認: 0件", txt)


class TestDiff(unittest.TestCase):
    def test_new_expiry_date_is_one_change(self):
        before, after = run(recs()), run(recs(ind_exp="2027-01-01"))
        ch = diff_results(before, after)
        self.assertEqual(len(ch), 1, ch)
        self.assertEqual(ch[0]["kind"], "ending")
        self.assertEqual((ch[0]["before"], ch[0]["now"], ch[0]["as"]), ("", "2027-01-01", "失効"))
        res = dict(after, changes=ch)
        self.assertIn("2027-01-01 に失効になると公表されました", format_text(res))

    def test_same_expiry_is_silent(self):
        self.assertEqual(diff_results(run(recs(ind_exp="2027-01-01")), run(recs(ind_exp="2027-01-01"), on="2026-12-09")), [])

    def test_day_of_expiry_is_status_change_only(self):
        ch = diff_results(run(recs(ind_exp="2027-01-01")), run(recs(ind_exp="2027-01-01"), on="2027-01-01"))
        self.assertEqual([c["kind"] for c in ch], ["status"])
        self.assertEqual(ch[0]["since"], "2027-01-01")

    def test_expiry_withdrawn(self):
        ch = diff_results(run(recs(ind_exp="2027-01-01")), run(recs()))
        self.assertEqual([(c["kind"], c["before"], c["now"]) for c in ch], [("ending", "2027-01-01", "")])
        self.assertIn("予定が、公表データから消えました", format_text(dict(run(recs()), changes=ch)))

    def test_old_version_results_not_reported(self):
        # 0.3.8 までの結果には ends_on が無い。前から載っていた予定を、版を上げた日に「新しく公表された」と届けない
        old = run(recs(ind_exp="2027-01-01"))
        for r in old["results"]:
            r.pop("ends_on", None)
            r.pop("ends_as", None)
        self.assertEqual(diff_results(old, run(recs(ind_exp="2027-01-01"))), [])
        # 予定が無かった古い結果からは、載った日に届く
        old2 = run(recs())
        self.assertEqual([c["kind"] for c in diff_results(old2, run(recs(ind_exp="2027-01-01")))], ["ending"])

    def test_changes_csv(self):
        after = run(recs(ind_exp="2027-01-01"))
        res = dict(after, changes=diff_results(run(recs()), after))
        rows = list(csv.reader(io.StringIO(changes_to_csv(res))))
        self.assertEqual(rows[1][3], "これから登録が終わる")
        self.assertEqual(rows[1][2], "個人")
        self.assertEqual(rows[1][6], "2027-01-01")
        self.assertIn("2027-01-01 以後の取引の請求書", rows[1][7])


NODE = r'''
const IW = require(process.argv[1]);
const fs = require('fs');
const a = IW.checkPartners(IW.loadPartnersCsv(fs.readFileSync(process.argv[2], 'utf8')), IW.loadPublicRecords(fs.readFileSync(process.argv[3], 'utf8')), "2026-12-08", null);
const b = IW.checkPartners(IW.loadPartnersCsv(fs.readFileSync(process.argv[2], 'utf8')), IW.loadPublicRecords(fs.readFileSync(process.argv[4], 'utf8')), "2026-12-08", null);
process.stdout.write(JSON.stringify({a: a, b: b, ab: IW.diffResults(a, b), ba: IW.diffResults(b, a)}));
'''


def rec_text(ind_exp="", reg_dis=""):
    return "\n".join([dl_row(1, IND, "03" if ind_exp else "01", kind="1", name="", exp=ind_exp),
                      dl_row(2, REG, "04" if reg_dis else "01", dis=reg_dis)]) + "\n"


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestWebSame(unittest.TestCase):
    def test_same_as_python(self):
        partners = PARTNERS + f"見本商事株式会社,{REG}\n"
        with tempfile.TemporaryDirectory() as d:
            pf, r1, r2 = Path(d) / "p.csv", Path(d) / "r1.csv", Path(d) / "r2.csv"
            pf.write_text(partners, encoding="utf-8")
            r1.write_text(rec_text(), encoding="utf-8")
            r2.write_text(rec_text(ind_exp="2027-01-01", reg_dis="2026-12-20"), encoding="utf-8")
            out = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), str(pf), str(r1), str(r2)],
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(out.returncode, 0, out.stderr)
            js = json.loads(out.stdout)
        pa = run(load_public_records(rec_text().encode("utf-8")), partners=partners)
        pb = run(load_public_records(rec_text(ind_exp="2027-01-01", reg_dis="2026-12-20").encode("utf-8")), partners=partners)
        for key in ("status", "notes", "alert", "ends_on", "ends_as"):
            self.assertEqual([r.get(key) for r in js["b"]["results"]], [r.get(key) for r in pb["results"]], key)
        self.assertEqual(js["ab"], diff_results(pa, pb))
        self.assertEqual(js["ba"], diff_results(pb, pa))
        self.assertEqual([c["kind"] for c in js["ab"]], ["ending", "ending"])


if __name__ == "__main__":
    unittest.main()
