"""0.3.19: 画面(web/)の期間の確かめの欄。

0.3.18 で Python と画面の版の計算はそろったが、画面に期間を入れる欄が無く、画面の利用者は使えなかった。
この版で「期間の確かめ」の欄(去年・今年のボタンつき)と、結果の「期間に登録の無い日があった取引先」の欄を足した。
欄の文は Python の報告(format_text)と同じ文を watch.js の periodLines で作る。"""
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
from invoicewatch import parse_period  # noqa: E402
from invoicewatch.report import format_text  # noqa: E402
from test_period import DIFF, FULL, IND, NEW, PARTNERS, REG, run  # noqa: E402

WEB = ROOT / "web"

NODE = r'''
const IW = require(process.argv[1]);
const fs = require('fs');
const p = IW.loadPartnersCsv(fs.readFileSync(process.argv[2], 'utf8'));
const recs = IW.mergeRecords(IW.loadPublicRecords(fs.readFileSync(process.argv[3], 'utf8')), IW.loadPublicRecords(fs.readFileSync(process.argv[4], 'utf8')));
const period = process.argv[5] === '-' ? null : process.argv[5];
const res = IW.checkPartners(p, recs, "2026-12-14", null, period);
const parsed = JSON.parse(process.argv[6]).map(function (t) { try { return IW.parsePeriod(t); } catch (e) { return null; } });
process.stdout.write(JSON.stringify({lines: IW.periodLines(res), parsed: parsed, period: res.period || null}));
'''

INPUTS = ["2026", "２０２６", "2026-04-01:2027-03-31", "2026-04-01〜2027-03-31", "2026/04/01..2027/03/31",
          "令和8年4月1日〜令和9年3月31日", "2023", "2026-12-31:2026-01-01", "去年", "2022", ""]


def block(text):
    """format_text の「■ 期間 …」の段だけを行の並びで取り出す"""
    lines = text.split("\n")
    for i, ln in enumerate(lines):
        if ln.startswith("■ 期間 "):
            out = [ln]
            for x in lines[i + 1:]:
                if not x.startswith("  "):
                    break
                out.append(x)
            return out
    return []


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestPeriodLines(unittest.TestCase):
    def js(self, partners=PARTNERS, period="2026"):
        with tempfile.TemporaryDirectory() as d:
            pf, f1, f2 = Path(d) / "p.csv", Path(d) / "f.csv", Path(d) / "d.csv"
            pf.write_text(partners, encoding="utf-8")
            f1.write_text(FULL, encoding="utf-8")
            f2.write_text(DIFF, encoding="utf-8")
            out = subprocess.run(["node", "-e", NODE, str(WEB / "watch.js"), str(pf), str(f1), str(f2), period or "-",
                                  json.dumps(INPUTS, ensure_ascii=False)],
                                 capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            return json.loads(out.stdout)

    def test_lines_same_as_python_report(self):
        for period in ("2026", "2026-04-01:2027-03-31", "2026-08-01:2026-12-31"):
            js = self.js(period=period)
            py = block(format_text(run(period=period)))
            self.assertTrue(py, period)
            self.assertEqual(js["lines"], py, period)

    def test_gapped_partner_is_listed_with_label(self):
        lines = self.js()["lines"]
        self.assertIn("2件", lines[0])   # 途中で失効した個人事業者と、途中から登録した法人
        self.assertTrue(any(NEW in x and x.startswith("  - 株式会社見本工業 ") and "2026-01-01〜2026-03-31" in x for x in lines), lines)
        self.assertTrue(any("(個人事業者)" in x and IND in x and "2026-07-01〜2026-12-31(失効)" in x for x in lines), lines)
        self.assertFalse(any(REG in x for x in lines[1:]), lines)   # ずっと登録中の法人は並ばない

    def test_no_gap_says_so(self):
        p = f"名前,登録番号\n見本商事株式会社,{REG}\n"
        js = self.js(partners=p)
        self.assertEqual(js["lines"], ["■ 期間 2026-01-01〜2026-12-31 に登録の無い日があった取引先: 0件(全員 期間中ずっと登録中か、登録番号なし)"])
        self.assertEqual(js["lines"], block(format_text(run(partners=p))))

    def test_no_period_no_lines(self):
        js = self.js(period=None)
        self.assertEqual(js["lines"], [])
        self.assertIsNone(js["period"])

    def test_parse_period_same_as_python(self):
        js = self.js()["parsed"]
        for t, j in zip(INPUTS, js):
            try:
                a, b = parse_period(t)
                py = [a.isoformat(), b.isoformat()]
            except ValueError:
                py = None
            self.assertEqual(j, py, t)
        self.assertEqual(js[INPUTS.index("令和8年4月1日〜令和9年3月31日")], ["2026-04-01", "2027-03-31"])
        self.assertEqual(js[INPUTS.index("2023")], ["2023-10-01", "2023-12-31"])   # 制度の前は 2023-10-01 にそろえる


class TestScreen(unittest.TestCase):
    def setUp(self):
        self.html = (WEB / "index.html").read_text(encoding="utf-8")
        self.app = (WEB / "app.js").read_text(encoding="utf-8")

    def test_period_field_and_buttons(self):
        for i in ('id="period"', 'id="lastYearBtn"', 'id="thisYearBtn"', 'id="periodBox"', 'id="periodGaps"', 'for="period"'):
            self.assertIn(i, self.html)

    def test_app_passes_period_and_uses_shared_lines(self):
        self.assertIn('IW.checkPartners(partners, records, $("onDate").value, IW.FREE_LIMIT, period || null, diffOnly)', self.app)  # 0.3.31: 差分だけの見方
        self.assertIn("IW.periodLines(res)", self.app)

    def test_still_no_network(self):
        for word in ("fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon"):
            self.assertNotIn(word, self.app)


if __name__ == "__main__":
    unittest.main()
