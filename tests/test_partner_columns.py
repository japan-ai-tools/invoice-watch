"""取引先の一覧の見出し(0.3.4): 会計ソフトや Excel の書き出しの CSV をそのまま入れられるか。Python と画面の版で同じ答えか。"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import describe_columns, load_partners_csv, read_partners_csv  # noqa: E402
from invoicewatch.__main__ import main  # noqa: E402

EX = ROOT / "examples"
EXPORT = (EX / "取引先_書き出しの見本.csv").read_text(encoding="utf-8")

CASES = {
    "standard": "名前,登録番号,取引日\n見本商事株式会社,T9234567890123,2026-11-01\n",
    "tokuisaki": "得意先コード,得意先名,得意先名カナ,適格請求書発行事業者登録番号\n1,見本商事株式会社,ミホン,T9234567890123\n",
    "invoice_col": "仕入先名,インボイス登録番号,インボイス登録の有無,登録番号の確認日,取引年月日\n山田見本,T2000000000001,有,2026-10-01,2026-11-20\n",
    "title_rows": EXPORT,
    "official_name": "取引先名(通称),正式名称,住所,登録番号\nミホン,見本商事株式会社,東京都,T9234567890123\n",
    "fullwidth_head": "名前,Ｔ番号\n見本商事株式会社,T9234567890123\n",
    "name_only": "会社名,電話\n見本商事株式会社,03-0000-0000\n",
}


class TestPartnerColumns(unittest.TestCase):
    def test_standard_is_unchanged(self):
        info = read_partners_csv(CASES["standard"])
        self.assertEqual(info["columns"], {"name": "名前", "number": "登録番号", "date": "取引日"})
        self.assertEqual(info["header_line"], 1)
        self.assertEqual(describe_columns(info), "")
        self.assertEqual(info["partners"], load_partners_csv(CASES["standard"]))

    def test_accounting_export_headers(self):
        info = read_partners_csv(CASES["tokuisaki"])
        self.assertEqual(info["columns"], {"name": "得意先名", "number": "適格請求書発行事業者登録番号"})
        self.assertEqual(info["partners"], [{"name": "見本商事株式会社", "registration_number": "T9234567890123", "date": ""}])
        self.assertIn("得意先名", describe_columns(info))

    def test_skip_flag_and_date_columns(self):
        info = read_partners_csv(CASES["invoice_col"])
        # 「登録の有無」「確認日」は登録番号の列ではない。取引年月日は取引日として使う
        self.assertEqual(info["columns"], {"name": "仕入先名", "number": "インボイス登録番号", "date": "取引年月日"})
        self.assertEqual(info["partners"][0]["date"], "2026-11-20")

    def test_title_rows_above_header(self):
        info = read_partners_csv(CASES["title_rows"])
        self.assertEqual(info["header_line"], 3)
        self.assertEqual(info["columns"], {"name": "取引先名", "number": "インボイス登録番号"})  # カナ・コード・担当者は使わない
        self.assertEqual([p["name"] for p in info["partners"]], ["見本商事株式会社", "(株)見本工業", "見本運輸合同会社"])
        self.assertIn("3行目", describe_columns(info))

    def test_official_name_preferred(self):
        info = read_partners_csv(CASES["official_name"])
        self.assertEqual(info["columns"]["name"], "正式名称")  # 公表の名称と比べるので正式名称を先に使う
        self.assertEqual(info["partners"][0]["name"], "見本商事株式会社")

    def test_fullwidth_header(self):
        self.assertEqual(read_partners_csv(CASES["fullwidth_head"])["columns"]["number"], "T番号")

    def test_name_only_warns(self):
        info = read_partners_csv(CASES["name_only"])
        self.assertNotIn("number", info["columns"])
        self.assertIn("登録番号の列が無い", describe_columns(info))

    def test_no_usable_columns_is_clear_error(self):
        with self.assertRaises(ValueError) as cm:
            read_partners_csv("コード,金額\n1,1000\n")
        self.assertIn("見出し: コード、金額", str(cm.exception))

    def test_shift_jis_bytes(self):
        info = read_partners_csv(EXPORT.encode("cp932"))  # Excel の CSV(Shift_JIS)
        self.assertEqual(len(info["partners"]), 3)

    def test_cli_reads_export_and_tells_columns(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as t:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main([str(EX / "取引先_書き出しの見本.csv"), str(EX / "public_records.json"), "--date", "2026-11-11"])
            res = json.loads(out.getvalue())
            self.assertEqual(len(res["results"]), 3)
            self.assertIn("インボイス登録番号", err.getvalue())
            self.assertIn(code, (0, 1))

    def test_cli_bad_headers_exit_2(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "p.csv"
            p.write_text("コード,金額\n1,1000\n", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                code = main([str(p), str(EX / "public_records.json")])
            self.assertEqual(code, 2)
            self.assertIn("列が見つかりません", err.getvalue())


NODE = r'''
const IW = require(process.argv[1]);
const cases = JSON.parse(process.argv[2]);
const out = {};
for (const k of Object.keys(cases)) {
  try { const i = IW.readPartnersCsv(cases[k]); out[k] = {info: i, desc: IW.describeColumns(i)}; }
  catch (e) { out[k] = {error: e.message}; }
}
process.stdout.write(JSON.stringify(out));
'''


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestSameAsPython(unittest.TestCase):
    def test_same_answers(self):
        cases = dict(CASES, bad="コード,金額\n1,1000\n",
                     extra="名前,登録番号,取引日\n東京, 見本商事,T9234567890123,2026-01-05\n")
        r = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), json.dumps(cases)],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        js = json.loads(r.stdout)
        for k, text in cases.items():
            try:
                info = read_partners_csv(text)
                py = {"info": info, "desc": describe_columns(info)}
            except ValueError as e:
                py = {"error": str(e)}
            self.assertEqual(js[k], py, k)


if __name__ == "__main__":
    unittest.main()
