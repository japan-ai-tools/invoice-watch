"""0.3.31: 画面(web/)でも、差分(diff_…)の ZIP だけを選ぶと「その期間に変わった取引先だけ」を出す

0.3.30 で Python の版は差分だけで見られるようになったが、画面の版は差分に出てこない取引先を全部
「公表データに見つからない」(要確認)にしていた。この版で watch.js に isDiffName・diffSpan・autoDiffOnly・
diffOnlyLines と checkPartners の diffOnly を足し、文は Python の報告(format_text)と1文字まで同じにした。
差分だけの結果は端末の「前回」にしない(次に全件で確かめた日に、全員が「変わった」と届かないように)。
"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import check_partners, diff_span, is_diff_name, load_public_file, merge_records, read_partners_file  # noqa: E402
from invoicewatch.report import format_text  # noqa: E402

WEB = ROOT / "web"
DEMO = ROOT / "examples" / "demo"
PARTNERS = DEMO / "取引先.csv"
DIFFS = [DEMO / "公表データ_差分_20261112.csv", DEMO / "公表データ_差分_20270105.csv"]
FULL = DEMO / "公表データ_全件_20261110.csv"
NAMES = ["diff_20261112.zip", "diff_20261112_csv.zip", "公表データ/diff_20261113.zip", r"C:\データ\diff_20270105.zip",
         "公表データ_差分_20261112.csv", "h_all_20261101_csv_005.zip", "c_all_20261101.zip", "public_records.json",
         "公表データ_全件_20261110.csv", r"C:\差分\h_all_20261101.zip", "DIFF_20261201.ZIP", "nodiff_20261201.zip"]

NODE = r'''
const IW = require(process.argv[1]);
const fs = require('fs');
const a = JSON.parse(process.argv[2]);
const partners = IW.loadPartnersCsv(fs.readFileSync(a.partners, 'utf8'));
const recs = IW.mergeRecords.apply(null, a.diffs.map(function (f) { return IW.loadPublicRecords(fs.readFileSync(f, 'utf8')); }));
const span = IW.diffSpan(a.diffs.map(function (f) { return f.split('/').pop(); }));
const res = IW.checkPartners(partners, recs, "2027-01-05", null, null, span);
const plain = IW.checkPartners(partners, recs, "2027-01-05", null, null, null);
let periodErr = "";
try { IW.checkPartners(partners, recs, "2027-01-05", null, "2026", true); } catch (e) { periodErr = e.message; }
const corp = IW.checkPartners([{name: "株式会社見本", registration_number: "", corporate_number: "9234567890123"}], recs, "2027-01-05", null, null, true);
process.stdout.write(JSON.stringify({
  names: a.names.map(IW.isDiffName), span: span, lines: IW.diffOnlyLines(res), plainLines: IW.diffOnlyLines(plain),
  statuses: res.results.map(function (r) { return [r.number, r.status, r.status_ja, r.alert]; }),
  plainStatuses: plain.results.map(function (r) { return [r.number, r.status]; }),
  summary: res.summary, diff_only: res.diff_only, plainHas: "diff_only" in plain || "not_in_diff" in plain.summary,
  periodErr: periodErr, corpNotes: corp.results[0].notes, corpChecked: !!corp.results[0].corp_checked,
  auto: [IW.autoDiffOnly(["diff_20261112.zip", "diff_20261113.zip"], false), IW.autoDiffOnly(["diff_20261112.zip"], true),
         IW.autoDiffOnly(["h_all_20261101.zip", "diff_20261112.zip"], false), IW.autoDiffOnly([], false), IW.autoDiffOnly(null, false)]
}));
'''


def block(text):
    """format_text の「■ 差分だけで見ました」から「毎日見張るなら」の行まで"""
    lines = text.split("\n")
    i = next(k for k, ln in enumerate(lines) if ln.startswith("■ 差分だけで見ました"))
    j = next(k for k in range(i, len(lines)) if lines[k].startswith("  毎日見張るなら"))
    return lines[i:j + 1]


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestDiffOnlyWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        arg = {"partners": str(PARTNERS), "diffs": [str(d) for d in DIFFS], "names": NAMES}
        out = subprocess.run(["node", "-e", NODE, str(WEB / "watch.js"), json.dumps(arg, ensure_ascii=False)],
                             capture_output=True, text=True, encoding="utf-8", check=True).stdout
        cls.js = json.loads(out)
        partners = read_partners_file(PARTNERS.read_bytes())["partners"]
        records = merge_records(*(load_public_file(str(d)) for d in DIFFS))
        cls.py = check_partners(partners, records, on="2027-01-05", diff_only=diff_span([d.name for d in DIFFS]))
        cls.plain = check_partners(partners, records, on="2027-01-05")

    def test_names_same_as_python(self):
        self.assertEqual(self.js["names"], [is_diff_name(n) for n in NAMES])

    def test_span_same_as_python(self):
        self.assertEqual(self.js["span"], diff_span([d.name for d in DIFFS]))
        self.assertEqual(self.js["span"], {"from": "2026-11-12", "until": "2027-01-05", "files": 2})

    def test_statuses_same_as_python(self):
        py = [[r["number"], r["status"], r["status_ja"], r["alert"]] for r in self.py["results"]]
        self.assertEqual(self.js["statuses"], py)
        self.assertIn(["T9234567890123", "not_in_diff", "差分に出てこない(この期間に変更なし)", False], self.js["statuses"])

    def test_summary_same_as_python(self):
        self.assertEqual(self.js["summary"], self.py["summary"])
        self.assertEqual(self.js["diff_only"], self.py["diff_only"])

    def test_lines_same_as_python_report(self):
        self.assertEqual(self.js["lines"], block(format_text(self.py)))
        self.assertTrue(any("失効" in x and "個人事業者" in x for x in self.js["lines"]), self.js["lines"])

    def test_without_diff_only_unchanged(self):
        self.assertEqual(self.js["plainLines"], [])
        self.assertFalse(self.js["plainHas"])
        self.assertEqual(self.js["plainStatuses"], [[r["number"], r["status"]] for r in self.plain["results"]])
        self.assertIn(["T9234567890123", "not_found"], self.js["plainStatuses"])

    def test_period_needs_full(self):
        self.assertIn("全件データが要ります", self.js["periodErr"])

    def test_corporate_only_row(self):
        self.assertFalse(self.js["corpChecked"])
        self.assertTrue(any("差分に出てきません" in n for n in self.js["corpNotes"]))

    def test_auto(self):
        a = self.js["auto"]
        self.assertEqual(a[0], {"from": "2026-11-12", "until": "2026-11-13", "files": 2})
        self.assertEqual(a[1:], [None, None, None, None])


class TestPage(unittest.TestCase):
    def test_page_has_box(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        for i in ("diffBox", "diffHead", "diffSeen", "diffRows", "diffNote"):
            self.assertIn(f'id="{i}"', html)
        self.assertIn("差分(diff_…)の ZIP だけを選ぶと", html)

    def test_app_uses_auto_and_does_not_store(self):
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn("IW.autoDiffOnly(names, !!prev || !!period)", app)
        self.assertIn("if (!isSample() && !diffOnly) { store(res);", app)
        self.assertIn("IW.diffOnlyLines(res)", app)
        self.assertIn("recordFiles.map(function (f) { return f.name; })", app)


if __name__ == "__main__":
    unittest.main()
