"""0.3.23: 取引先の一覧の「金額」の列から、登録の無い日の取引の金額を経過措置の割合ごとに合計する。

確定申告の前に「登録のない相手(取消・失効・登録日より前・登録番号なし=一人親方など)からの仕入れが、
80%・70% のどの割合でいくらあるか」を1回で見るため。金額は一覧の値をそのまま足す(税額は計算しない)。
金額の列が無い一覧の答えは前の版と同じ。Python と画面の版(web/watch.js)で同じ答え・同じ文。"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch.report import amount_lines, format_text  # noqa: E402
from invoicewatch.watch import (check_partners, describe_columns, load_public_records,  # noqa: E402
                                parse_amount, read_partners_csv)

WEB = ROOT / "web"

# 公表データ(ダウンロードの CSV の形・24列)。見本A は登録中、見本B は 2026-10-01 に失効、個人C は 2024-04-01 に登録
FULL = (
    "1,T9234567890123,01,0,2,1,1,2023-10-01,2023-10-01,,,東京都千代田区見本町1-1,13,101,,,,,見本商事株式会社,,,,,\n"
    "2,T9111111111111,03,0,2,1,1,2023-10-01,2026-10-02,,2026-10-01,東京都千代田区見本町1-1,13,101,,,,,株式会社見本工業,,,,,\n"
    "3,T2000000000001,01,0,1,1,1,2024-04-01,2024-04-01,,,,,,,,,,,,,,,\n"
)

PARTNERS = (
    "取引先名,登録番号,取引日,税込金額\n"
    "見本商事株式会社,T9234567890123,2026-09-30,\"110,000\"\n"      # 登録中 → 合計に入らない
    "株式会社見本工業,T9111111111111,2026-09-30,\"220,000\"\n"      # 失効の前 → 入らない
    "株式会社見本工業,T9111111111111,2026-10-15,\"330,000\"\n"      # 失効の後 → 70%
    "山田工務店,,2026-09-21,55000\n"                                # 登録番号なし → 80%
    "山田工務店,,2026-10-05,\"¥33,000\"\n"                          # 登録番号なし → 70%
    "山田見本(個人),T2000000000001,2024-01-10,11000円\n"             # 登録日より前 → 80%
    "佐藤電気,,,△1100\n"                                            # 取引日なし
    "鈴木,,2026-10-10,未定\n"                                        # 読めない金額
    "高橋,,2026-10-11,\n"                                            # 空の金額は数えない
    "古い取引,,2023-09-01,9999\n"                                    # 制度の前 → 入らない
    "後の取引,,2031-10-01,500\n"                                     # 経過措置の後 → 0%
)


def run(partners=PARTNERS):
    info = read_partners_csv(partners)
    res = check_partners(info["partners"], load_public_records(FULL), on="2026-12-16")
    return info, res


class TestParseAmount(unittest.TestCase):
    def test_forms(self):
        cases = {"110000": 110000, "110,000": 110000, "¥110,000": 110000, "￥110,000": 110000, "110000円": 110000,
                 "１１０，０００": 110000, "110000.0": 110000, "-5000": -5000, "△5,000": -5000, "▲5000": -5000,
                 " 1 000 ": 1000, "\\2,000": 2000}
        for s, n in cases.items():
            self.assertEqual(parse_amount(s), (n, False), s)

    def test_blank_and_bad(self):
        self.assertEqual(parse_amount(""), (None, False))
        self.assertEqual(parse_amount(None), (None, False))
        for s in ("未定", "1.5", "12a", "--1", "1,000ドル"):
            self.assertEqual(parse_amount(s), (None, True), s)


class TestAmountSummary(unittest.TestCase):
    def test_columns(self):
        info, _ = run()
        self.assertEqual(info["columns"]["amount"], "税込金額")
        self.assertIn("金額=税込金額", describe_columns(info))

    def test_buckets(self):
        _, res = run()
        am = res["amounts"]
        self.assertEqual(am["rates"], [
            {"rate": 80, "from": "2023-10-01", "to": "2026-09-30", "count": 2, "total": 66000},
            {"rate": 70, "from": "2026-10-01", "to": "2028-09-30", "count": 2, "total": 363000},
            {"rate": 0, "from": "", "to": "", "count": 1, "total": 500},
        ])
        self.assertEqual(am["no_date"], {"count": 1, "total": -1100})
        self.assertEqual(am["unreadable"], 1)

    def test_row_fields(self):
        _, res = run()
        rows = {(r["name"], r["date"]): r for r in res["results"]}
        self.assertEqual(rows[("見本商事株式会社", "2026-09-30")]["amount"], 110000)
        self.assertEqual(rows[("株式会社見本工業", "2026-10-15")]["deduction_rate"], 70)
        bad = rows[("鈴木", "2026-10-10")]
        self.assertIsNone(bad["amount"])
        self.assertTrue(bad["amount_unreadable"])
        self.assertTrue(any("金額「未定」" in n for n in bad["notes"]))
        self.assertIsNone(rows[("高橋", "2026-10-11")]["amount"])
        self.assertNotIn("amount_unreadable", rows[("高橋", "2026-10-11")])

    def test_report_text(self):
        _, res = run()
        text = format_text(res)
        self.assertIn("■ 登録の無い相手との取引の金額(一覧の金額の列): 6件", text)
        self.assertIn("  - 経過措置 80%(2023-10-01〜2026-09-30): 2件 66,000円", text)
        self.assertIn("  - 経過措置 70%(2026-10-01〜2028-09-30): 2件 363,000円", text)
        self.assertIn("  - 経過措置の後(控除できない): 1件 500円", text)
        self.assertIn("  - 取引日が無く割合を決められない: 1件 -1,100円", text)
        self.assertIn("  - 金額が読めない行: 1件", text)
        self.assertLess(text.index("■ 登録の無い相手との取引の金額"), text.index("■ 要確認"))

    def test_no_amount_column_same_as_before(self):
        p = "名前,登録番号,取引日\n見本商事株式会社,T9234567890123,2026-09-30\n山田工務店,,2026-10-05\n"
        info, res = run(p)
        self.assertNotIn("amount", info["columns"])
        self.assertNotIn("amounts", res)
        self.assertTrue(all("amount" not in r for r in res["results"]))
        self.assertEqual(amount_lines(res), [])
        self.assertNotIn("取引の金額", format_text(res))

    def test_column_but_nothing_unregistered(self):
        p = "名前,登録番号,取引日,金額\n見本商事株式会社,T9234567890123,2026-09-30,1000\n"
        info, res = run(p)
        self.assertEqual(describe_columns(info), "")  # 決まった見出しなら説明の行は出さない(前と同じ)
        self.assertEqual(res["amounts"], {"rates": [], "no_date": {"count": 0, "total": 0}, "unreadable": 0})
        self.assertEqual(amount_lines(res), ["", "■ 登録の無い相手との取引の金額(一覧の金額の列): 0件(登録の無い日の取引はありません)"])

    def test_tax_column_not_taken(self):
        p = "名前,登録番号,取引日,消費税額,単価\n見本,T9234567890123,2026-09-30,100,50\n"
        info, res = run(p)
        self.assertNotIn("amount", info["columns"])
        self.assertNotIn("amounts", res)
        p = "名前,登録番号,取引日,消費税額,支払額\n見本,T9234567890123,2026-09-30,100,1100\n"
        info, _ = run(p)
        self.assertEqual(info["columns"]["amount"], "支払額")


NODE = r'''
const IW = require(process.argv[1]);
const fs = require('fs');
const info = IW.readPartnersCsv(fs.readFileSync(process.argv[2], 'utf8'));
const recs = IW.loadPublicRecords(fs.readFileSync(process.argv[3], 'utf8'));
const res = IW.checkPartners(info.partners, recs, "2026-12-16", null, null);
const parsed = JSON.parse(process.argv[4]).map(function (t) { return IW.parseAmount(t); });
process.stdout.write(JSON.stringify({lines: IW.amountLines(res), amounts: res.amounts || null, describe: IW.describeColumns(info),
  rows: res.results.map(function (r) { return [r.amount === undefined ? "none" : r.amount, !!r.amount_unreadable, r.notes]; }), parsed: parsed}));
'''

AMOUNTS = ["110000", "110,000", "¥110,000", "￥110,000", "110000円", "１１０，０００", "110000.0", "-5000", "△5,000",
           "▲5000", " 1 000 ", "\\2,000", "", "未定", "1.5", "12a", "--1"]


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestAmountWeb(unittest.TestCase):
    def js(self, partners=PARTNERS):
        with tempfile.TemporaryDirectory() as d:
            pf, rf = Path(d) / "p.csv", Path(d) / "r.csv"
            pf.write_text(partners, encoding="utf-8")
            rf.write_text(FULL, encoding="utf-8")
            out = subprocess.run(["node", "-e", NODE, str(WEB / "watch.js"), str(pf), str(rf), json.dumps(AMOUNTS)],
                                 capture_output=True, text=True, encoding="utf-8", check=True)
        return json.loads(out.stdout)

    def test_same_as_python(self):
        info, res = run()
        js = self.js()
        self.assertEqual(js["amounts"], res["amounts"])
        self.assertEqual(js["lines"], amount_lines(res))
        self.assertEqual(js["describe"], describe_columns(info))
        py_rows = [[r["amount"] if "amount" in r else "none", bool(r.get("amount_unreadable")), r["notes"]] for r in res["results"]]
        self.assertEqual(js["rows"], py_rows)
        self.assertEqual(js["parsed"], [list(parse_amount(a)) for a in AMOUNTS])

    def test_same_as_python_without_column(self):
        p = "名前,登録番号,取引日\n見本商事株式会社,T9234567890123,2026-09-30\n山田工務店,,2026-10-05\n"
        js = self.js(p)
        self.assertIsNone(js["amounts"])
        self.assertEqual(js["lines"], [])
        self.assertTrue(all(r[0] == "none" for r in js["rows"]))

    def test_screen_has_box(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="amountBox"', html)
        self.assertIn("IW.amountLines(res)", app)


if __name__ == "__main__":
    unittest.main()
