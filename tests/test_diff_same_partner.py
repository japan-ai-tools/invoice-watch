"""0.3.5: 前回と今回で、取引日だけが動いた行・名前の書き方だけが違う行(登録番号が同じ)は、同じ取引先として比べる。
会計ソフトの書き出しの「取引年月日」は最後の取引の日で毎月変わるので、そのたびに
「一覧から外れた」「一覧に追加」の2行が届くと、芯の「変わった所だけ届く」が崩れる。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from invoicewatch import check_partners, diff_results, load_partners_csv, load_public_records  # noqa: E402
from test_invoicewatch import dl_row  # noqa: E402

IND = "T3000000000002"   # 個人事業者(氏名は空)
CORP = "T9234567890123"  # 法人

BEFORE = "\n".join([
    dl_row(1, IND, "01", kind="1", reg="2023-10-01", upd="2026-10-01", name=""),
    dl_row(2, CORP, "01", reg="2023-10-01", upd="2026-10-01", name="見本商事株式会社"),
]) + "\n"
# 11/20 に個人事業者の登録が取り消された
AFTER = "\n".join([
    dl_row(1, IND, "04", kind="1", reg="2023-10-01", upd="2026-11-20", dis="2026-11-20", name=""),
    dl_row(2, CORP, "01", reg="2023-10-01", upd="2026-10-01", name="見本商事株式会社"),
]) + "\n"


def run(csv_text, records=BEFORE, on="2026-12-01"):
    return check_partners(load_partners_csv(csv_text), load_public_records(records.encode("utf-8")), on=on)


class TestDiffSamePartner(unittest.TestCase):
    def test_date_moved_no_change(self):
        prev = run(f"名前,登録番号,取引日\n佐藤見本,{IND},2026-10-31\n見本商事株式会社,{CORP},2026-10-15\n")
        cur = run(f"名前,登録番号,取引日\n佐藤見本,{IND},2026-11-30\n見本商事株式会社,{CORP},2026-11-14\n")
        self.assertEqual(diff_results(prev, cur), [])

    def test_name_notation_changed_no_change(self):
        prev = run(f"名前,登録番号\n見本商事(株),{CORP}\n")
        cur = run(f"名前,登録番号\n見本商事 株式会社,{CORP}\n")
        self.assertEqual(diff_results(prev, cur), [])

    def test_date_moved_and_revoked_reports_status_only(self):
        prev = run(f"名前,登録番号,取引日\n佐藤見本,{IND},2026-10-31\n")
        cur = run(f"名前,登録番号,取引日\n佐藤見本,{IND},2026-11-30\n", records=AFTER)
        ch = diff_results(prev, cur)
        self.assertEqual(len(ch), 1)
        self.assertEqual(ch[0]["kind"], "status")
        self.assertEqual(ch[0]["since"], "2026-11-20")
        self.assertEqual(ch[0]["name"], "佐藤見本")

    def test_really_new_and_removed_still_reported(self):
        prev = run(f"名前,登録番号\n佐藤見本,{IND}\n")
        cur = run(f"名前,登録番号\n見本商事株式会社,{CORP}\n")
        kinds = sorted(c["kind"] for c in diff_results(prev, cur))
        self.assertEqual(kinds, ["new", "removed"])

    def test_different_name_same_number_not_merged(self):
        # 名前が本当に違う(写し間違いの疑い)なら、同じ取引先とはしない
        prev = run(f"名前,登録番号\n佐藤見本,{IND}\n")
        cur = run(f"名前,登録番号\n鈴木見本,{IND}\n")
        kinds = sorted(c["kind"] for c in diff_results(prev, cur))
        self.assertEqual(kinds, ["new", "removed"])

    def test_extra_row_for_same_partner_is_one_new(self):
        # 同じ取引先の取引日の行が1つ増えたときは、増えた1行だけ「追加」
        prev = run(f"名前,登録番号,取引日\n佐藤見本,{IND},2026-10-31\n")
        cur = run(f"名前,登録番号,取引日\n佐藤見本,{IND},2026-11-15\n佐藤見本,{IND},2026-11-30\n")
        ch = diff_results(prev, cur)
        self.assertEqual([c["kind"] for c in ch], ["new"])

    def test_malformed_number_not_merged(self):
        prev = run("名前,登録番号\nA工務店,T123\n")
        cur = run("名前,登録番号\nA工務店(株),T123\n")
        kinds = sorted(c["kind"] for c in diff_results(prev, cur))
        self.assertEqual(kinds, ["new", "removed"])

    def test_cli_state_date_moved_exit_0(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "rec.csv").write_text(BEFORE, encoding="utf-8")
            st = d / "state.json"
            for date in ("2026-10-31", "2026-11-30"):
                (d / "p.csv").write_text(f"名前,登録番号,取引年月日\n佐藤見本,{IND},{date}\n", encoding="utf-8")
                r = subprocess.run([sys.executable, "-m", "invoicewatch", str(d / "p.csv"), str(d / "rec.csv"),
                                    "--state", str(st), "--max-age", "0", "--text"],
                                   cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn("一覧から外れた", r.stdout)


NODE = r'''
const IW = require(process.argv[1]);
const recA = IW.loadPublicRecords(process.argv[4]);
const recB = IW.loadPublicRecords(process.argv[5]);
const prev = IW.checkPartners(IW.loadPartnersCsv(process.argv[2]), recA, "2026-12-01", null);
const cur = IW.checkPartners(IW.loadPartnersCsv(process.argv[3]), recB, "2026-12-01", null);
process.stdout.write(JSON.stringify(IW.diffResults(prev, cur)));
'''

CASES = [
    (f"名前,登録番号,取引日\n佐藤見本,{IND},2026-10-31\n見本商事(株),{CORP},2026-10-15\n",
     f"名前,登録番号,取引日\n佐藤見本,{IND},2026-11-30\n見本商事株式会社,{CORP},2026-11-14\n", AFTER),
    (f"名前,登録番号\n佐藤見本,{IND}\n", f"名前,登録番号\n鈴木見本,{IND}\n", BEFORE),
    (f"名前,登録番号,取引日\n佐藤見本,{IND},2026-10-31\n",
     f"名前,登録番号,取引日\n佐藤見本,{IND},2026-11-15\n佐藤見本,{IND},2026-11-30\n", AFTER),
]


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestDiffSamePartnerJs(unittest.TestCase):
    def test_same_as_python(self):
        for a, b, rec in CASES:
            r = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), a, b, BEFORE, rec],
                               capture_output=True, text=True, encoding="utf-8", timeout=60)
            if r.returncode != 0:
                raise AssertionError(r.stderr)
            py = diff_results(run(a), run(b, records=rec))
            self.assertEqual(json.loads(r.stdout), py)


if __name__ == "__main__":
    unittest.main()
