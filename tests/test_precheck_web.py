"""0.3.28: 画面(web/)の「一覧だけの点検」。Python の precheck_partners・format_precheck と同じ答え。

0.3.27 で `python -m invoicewatch 取引先.csv`(公表データなし)を足したが、画面は公表データが空だと
「国税庁の公表データを入れてください」で止まった。Python を使わない経理の人は、国税庁のファイルを探す前に
自分の一覧が読めるのか・直す所があるのかを見られなかった。画面でも一覧だけで「確かめる」を押すと点検を出す。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch.report import format_precheck  # noqa: E402
from invoicewatch.watch import looks_corporate, precheck_partners, read_partners_csv, read_partners_file  # noqa: E402

WEB = ROOT / "web"
CORP_OK = "9234567890123"

CASES = {
    "partners": (ROOT / "examples" / "partners.csv").read_text(encoding="utf-8"),
    "demo": (ROOT / "examples" / "demo" / "取引先.csv").read_text(encoding="utf-8"),
    "export": (ROOT / "examples" / "取引先_書き出しの見本.csv").read_text(encoding="utf-8-sig"),
    "no_number": "名前,登録番号,取引日\n鈴木見本(左官),,2026-10-15\n高橋見本(塗装),,2027-01-10\n見本(日付なし),,\n",
    "corp_col": f"名前,登録番号,法人番号\n見本商事株式会社,,{CORP_OK}\n",
    "mixed": ("名前,登録番号,法人番号,取引日\n"
              f"見本商事株式会社,T{CORP_OK},,\n"
              f"見本別会社株式会社,T{CORP_OK},,\n"
              "見本崩れ株式会社,9.23457E+12,,\n"
              f"見本食い違い株式会社,T9111111111111,{CORP_OK},\n"
              "載っていない株式会社,T1234567890123,,\n"
              "見本日付,T9234567890123,,あした\n"),
    # 無料の版の上限(10件)を超えても、照らさない点検は全部の行を見る
    "many": "名前,登録番号\n" + "".join(f"見本{i}株式会社,T{CORP_OK}\n" if i else "番号まちがい株式会社,T123\n" for i in range(12)),
}

NODE = r'''
const IW = require(process.argv[1]);
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
const out = {};
Object.keys(cases).forEach(function (k) {
  const pre = IW.precheckPartners(IW.readPartnersCsv(cases[k]).partners, "2026-12-21");
  out[k] = { pre: pre, lines: IW.precheckLines(pre) };
});
out.looks = ["(株)見本", "見本商事株式会社", "山田見本(内装)", "株式会社", "見本税理士法人"].map(IW.looksCorporate);
process.stdout.write(JSON.stringify(out));
'''


def keep(row):
    return {k: row.get(k) for k in ("name", "input", "number", "reasons", "deduction_rate", "date") if k in row}


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestPrecheckWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        out = subprocess.run(["node", "-e", NODE, str(WEB / "watch.js")], input=json.dumps(CASES), capture_output=True,
                             text=True, encoding="utf-8", timeout=60)
        if out.returncode:
            raise AssertionError(out.stderr)
        cls.js = json.loads(out.stdout)

    def python(self, k):
        return precheck_partners(read_partners_csv(CASES[k])["partners"], on="2026-12-21")

    def test_same_counts_and_rows_as_python(self):
        for k in CASES:
            py, js = self.python(k), self.js[k]["pre"]
            for f in ("on", "total", "lookup", "ok", "precheck", "note", "download_page"):
                self.assertEqual(js[f], py[f], (k, f))
            for f in ("fix", "no_number", "from_corporate", "check_digit"):
                self.assertEqual([keep(r) for r in js[f]], [keep(r) for r in py[f]], (k, f))

    def test_text_is_the_same_as_python_until_next_step(self):
        for k in CASES:
            py = format_precheck(self.python(k)).splitlines()
            js = self.js[k]["lines"]
            cut = py.index(next(x for x in py if x.startswith("■ 次")))
            self.assertEqual(js[:cut], py[:cut], k)
            self.assertEqual(js[-1], py[-1])

    def test_next_step_speaks_of_the_screen(self):
        js = self.js["demo"]["lines"]
        nxt = "\n".join(js[js.index(next(x for x in js if x.startswith("■ 次"))):])
        self.assertIn("「2. 国税庁の公表データ」", nxt)
        self.assertIn("「確かめる」", nxt)
        self.assertIn("https://www.invoice-kohyo.nta.go.jp/download/index.html", nxt)
        self.assertNotIn("python", nxt)

    def test_sole_proprietor_numbers_are_not_fixes(self):
        pre = self.js["demo"]["pre"]
        self.assertEqual(pre["fix"], [])
        self.assertEqual([r["name"] for r in pre["check_digit"]], ["山田見本(内装)", "佐藤見本(電気工事)"])

    def test_mixed_fixes(self):
        reasons = {r["name"]: r["reasons"] for r in self.js["mixed"]["pre"]["fix"]}
        self.assertEqual(reasons["見本崩れ株式会社"], ["excel_damaged"])
        self.assertEqual(reasons["載っていない株式会社"], ["corp_digit"])
        self.assertIn("same_number", reasons["見本商事株式会社"])
        self.assertIn("corp_mismatch", reasons["見本食い違い株式会社"])
        self.assertIn("date_unreadable", reasons["見本日付"])

    def test_no_free_limit_and_no_public_data_claim(self):
        self.assertEqual(self.js["many"]["pre"]["total"], 12)
        self.assertEqual(len(self.js["many"]["pre"]["fix"]), 12)  # 1件は形・11件は同じ番号が別の名前
        self.assertNotIn("公表データにありません", "\n".join(self.js["corp_col"]["lines"]))

    def test_looks_corporate_same_as_python(self):
        names = ["(株)見本", "見本商事株式会社", "山田見本(内装)", "株式会社", "見本税理士法人"]
        self.assertEqual(self.js["looks"], [looks_corporate(n) for n in names])

    def test_xlsx_example_reads_the_same(self):
        py = precheck_partners(read_partners_file((ROOT / "examples" / "取引先_Excelの見本.xlsx").read_bytes())["partners"])
        self.assertEqual(py["total"], 3)


class TestPrecheckPage(unittest.TestCase):
    def test_python_finds_unreadable_date_on_numbered_row(self):
        # 0.3.28: 前の版は番号のある行の取引日を、公表データにある時しか読まなかった
        pre = precheck_partners(read_partners_csv(f"名前,登録番号,取引日\n見本商事株式会社,T{CORP_OK},あした\n"
                                                  f"見本二株式会社,T9111111111111,2026-12-01\n")["partners"])
        self.assertEqual([(r["name"], r["reasons"]) for r in pre["fix"]], [("見本商事株式会社", ["date_unreadable"])])
        self.assertIn("取引日「あした」が読めません", format_precheck(pre))

    def test_page_shows_precheck_instead_of_stopping(self):
        app = (WEB / "app.js").read_text(encoding="utf-8")
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("国税庁の公表データを入れてください", app)  # 前の版はここで止まった
        self.assertIn("showPrecheck(partners, pinfo)", app)
        self.assertIn('id="precheckCard" hidden', html)
        self.assertIn('id="precheckBody"', html)
        # 点検の結果は端末に残さない(前回の結果にしない)
        body = app[app.index("function showPrecheck"):app.index("var running = false")]
        self.assertNotIn("store(", body)
        self.assertNotIn("localStorage", body)


if __name__ == "__main__":
    unittest.main()
