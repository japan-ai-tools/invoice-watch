"""0.3.22: 画面(web/)でも「前回から変わった取引先だけ」を CSV で書き出す。

Python には --changes-csv(0.3.1)があったが、画面の版は全部の行の CSV しか書き出せず、
Python を使わない経理の人は「変わった所だけ」をメールに添える・会計の担当に渡すことができなかった。
watch.js の changesToCsv は Python の changes_to_csv と1文字まで同じ文字を返す(node で比べる)。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from invoicewatch import changes_to_csv, diff_results  # noqa: E402
from test_changes_csv import demo_days  # noqa: E402

WEB = ROOT / "web"

NODE = r'''
const IW = require(process.argv[1]);
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(cases.map(function (c) { return IW.changesToCsv(c.res, c.changes, c.attribution); })));
'''

# 変化の種類を全部(日付の訂正・これから終わる・予定が消えた・屋号・通称・名称・追加・外れた・番号なし・式に見える名前)
ALL_KINDS = [
    {"kind": "status", "name": "見本商事株式会社", "number": "T9234567890123", "before": "登録中", "now": "失効", "since": "2026-10-01"},
    {"kind": "status", "name": "見本工業", "number": "T9111111111111", "before": "取消", "now": "登録中"},
    {"kind": "ending", "name": "山田見本(内装)", "number": "T2000000000001", "before": "", "now": "2027-01-01", "as": "失効"},
    {"kind": "ending", "name": "山田見本(内装)", "number": "T2000000000001", "before": "2027-01-01", "now": ""},
    {"kind": "date", "name": "佐藤電気", "number": "T3000000000002", "field": "失効年月日", "before": "2026-10-01",
     "now": "2026-07-01", "from": "2026-07-01", "until": "2026-09-30"},
    {"kind": "date", "name": "佐藤電気", "number": "T3000000000002", "field": "登録年月日", "before": "2023-10-01",
     "now": "2024-01-01", "from": "2023-10-01", "until": "2023-12-31"},
    {"kind": "name", "name": "見本工業", "number": "T9111111111111", "before": "株式会社見本工業", "now": "株式会社見本テック"},
    {"kind": "trade_name", "name": "佐藤", "number": "T3000000000002", "before": "佐藤電気", "now": "佐藤電設"},
    {"kind": "popular_name", "name": "佐藤", "number": "T3000000000002", "before": "旧姓A", "now": "旧姓B"},
    {"kind": "new", "name": "=SUM(A1)", "number": None, "now": "登録番号なし"},
    {"kind": "removed", "name": "見本, \"引用\"\n改行", "number": "T1111111111111", "before": "登録中"},
]
RESULTS = [
    {"name": "見本商事株式会社", "number": "T9234567890123", "input": "T9234567890123", "kind": "法人"},
    {"name": "佐藤", "number": "T3000000000002", "input": "T3000000000002", "kind": "個人"},
    {"name": "=SUM(A1)", "number": None, "input": "", "kind": ""},
]


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestChangesCsvWeb(unittest.TestCase):
    def js(self, cases):
        out = subprocess.run(["node", "-e", NODE, str(WEB / "watch.js")], input=json.dumps(cases, ensure_ascii=False),
                             capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_demo_same_as_python(self):
        d1, d2 = demo_days()
        ch = diff_results(d1, d2)
        self.assertEqual(len(ch), 3)
        res = dict(d2, changes=ch)
        js = self.js([{"res": res, "changes": ch}, {"res": res}])
        self.assertEqual(js[0], changes_to_csv(res))
        self.assertEqual(js[1], changes_to_csv(res))   # changes を渡さなければ res.changes を使う(Python と同じ)
        self.assertIn(",T3000000000002,個人,状態,", js[0])            # 区分の列: 一人親方・フリーランスの取引先も分かる

    def test_all_kinds_same_as_python(self):
        res = {"results": RESULTS, "changes": ALL_KINDS}
        js = self.js([{"res": res, "changes": ALL_KINDS}])[0]
        self.assertEqual(js, changes_to_csv(res))

    def test_formula_cell_is_defused(self):
        res = {"results": RESULTS, "changes": ALL_KINDS}
        js = self.js([{"res": res, "changes": ALL_KINDS}])[0]
        self.assertIn("\r\n'=SUM(A1),,,一覧に追加,", js)   # 式として動かない
        self.assertIn('"見本, ""引用""\n改行"', js)

    def test_no_changes_is_header_and_attribution(self):
        res = {"results": RESULTS, "changes": []}
        js = self.js([{"res": res, "changes": []}])[0]
        self.assertEqual(js, changes_to_csv(res))
        self.assertTrue(js.startswith("名前,登録番号,区分,変わったこと,前回,今回,取消・失効の日,確かめること\r\n\r\n出典"))

    def test_stale_and_attribution_same_as_python(self):
        res = {"results": RESULTS, "changes": [],
               "freshness": {"stale": True, "data_as_of": "2026-12-01", "age_days": 15}}
        js = self.js([{"res": res, "changes": [], "attribution": "出典: 見本"}])[0]
        self.assertEqual(js, changes_to_csv(res, "出典: 見本"))
        self.assertIn("15日前", js)

    def test_screen_has_button_shown_only_with_prev(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="changesCsvBtn" type="button" hidden', html)
        self.assertIn('$("changesCsvBtn").hidden = !changes;', app)
        self.assertIn("IW.changesToCsv(last, lastChanges)", app)
        self.assertIn('"\\ufeff" + IW.changesToCsv', app)   # Excel で開けるよう BOM つき
        self.assertNotIn("fetch(", app)                     # 通信しない


if __name__ == "__main__":
    unittest.main()
