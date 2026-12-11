"""0.3.14: Excel のまま(.xlsx)の取引先の一覧を読む。
会計ソフトの書き出しを Excel で開いて「Excel ブック」で保存した人は、前の版では CSV に保存し直す必要があった。
しかも CSV に保存し直すと T の無い13桁の番号が「9.23457E+12」に崩れる(0.3.13)。.xlsx の中には数値が15桁まで
そのまま入っているので、.xlsx のまま読めば番号は崩れない(芯「あなたの取引先の一覧をそのまま入れられる」)。
標準ライブラリ(zipfile と xml)だけ・通信しない。画面の版(web/watch.js)も同じ答え。"""
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import check_partners, load_public_records, read_partners_csv, read_partners_file, read_xlsx_rows  # noqa: E402
from invoicewatch.watch import XLSX_OLD_NOTE, describe_columns  # noqa: E402

REG = "T9234567890123"
NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" ' \
     'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def col(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def make_xlsx(sheets, shared=(), numfmts=(), xfs=(0,), date1904=False, prefix=""):
    """小さな .xlsx を作る(テスト用・標準ライブラリだけ)。
    sheets: [(名前, 状態 or None, 行の並び)]。行は {行番号(1から): [(列番号(0から), 升の XML の中身と属性)]}
    升は ("n", "値", s) 数値 / ("s", 共有文字列の番号) / ("inline", "文字") / ("b", "1") / ("str", "文字") / ("raw", "<c …/>")"""
    p = prefix
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
                             'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(len(sheets)))
                   + '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   '</Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   '</Relationships>')
        wbpr = f'<{p}workbookPr date1904="1"/>' if date1904 else f"<{p}workbookPr/>"
        sh = "".join(f'<{p}sheet name="{escape(n)}" sheetId="{i + 1}" r:id="rId{i + 1}"' + (f' state="{st}"' if st else "") + "/>"
                     for i, (n, st, _) in enumerate(sheets))
        ns = NS.replace('xmlns="', f'xmlns:{p[:-1]}="') if p else NS
        z.writestr("xl/workbook.xml", f'<?xml version="1.0" encoding="UTF-8"?><{p}workbook {ns}>{wbpr}<{p}sheets>{sh}</{p}sheets></{p}workbook>')
        rels = "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                       f'Target="worksheets/sheet{i + 1}.xml"/>' for i in range(len(sheets)))
        n = len(sheets)
        rels += (f'<Relationship Id="rId{n + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
                 f'<Relationship Id="rId{n + 2}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}</Relationships>')
        z.writestr("xl/sharedStrings.xml", f'<?xml version="1.0" encoding="UTF-8"?><{p}sst {ns} count="{len(shared)}" uniqueCount="{len(shared)}">'
                   + "".join(s if s.startswith("<") else f"<{p}si><{p}t>{escape(s)}</{p}t></{p}si>" for s in shared) + f"</{p}sst>")
        nf = "".join(f'<{p}numFmt numFmtId="{i}" formatCode="{escape(c, {chr(34): "&quot;"})}"/>' for i, c in numfmts)
        z.writestr("xl/styles.xml", f'<?xml version="1.0" encoding="UTF-8"?><{p}styleSheet {ns}>'
                   + (f'<{p}numFmts count="{len(numfmts)}">{nf}</{p}numFmts>' if numfmts else "")
                   + f'<{p}fonts count="1"><{p}font/></{p}fonts><{p}fills count="1"><{p}fill><{p}patternFill patternType="none"/></{p}fill></{p}fills><{p}borders count="1"><{p}border/></{p}borders>'
                   f'<{p}cellStyleXfs count="1"><{p}xf numFmtId="0"/></{p}cellStyleXfs>'
                   f'<{p}cellXfs count="{len(xfs)}">' + "".join(f'<{p}xf numFmtId="{x}" xfId="0"/>' for x in xfs) + f"</{p}cellXfs></{p}styleSheet>")
        for i, (_, _, rows) in enumerate(sheets):
            body = []
            for rn in sorted(rows):
                cells = []
                for ci, cell in rows[rn]:
                    ref = f"{col(ci)}{rn}"
                    kind = cell[0]
                    if kind == "n":
                        s = f' s="{cell[2]}"' if len(cell) > 2 else ""
                        cells.append(f'<{p}c r="{ref}"{s}><{p}v>{cell[1]}</{p}v></{p}c>')
                    elif kind == "s":
                        cells.append(f'<{p}c r="{ref}" t="s"><{p}v>{cell[1]}</{p}v></{p}c>')
                    elif kind == "inline":
                        cells.append(f'<{p}c r="{ref}" t="inlineStr"><{p}is><{p}t>{escape(cell[1])}</{p}t></{p}is></{p}c>')
                    elif kind == "b":
                        cells.append(f'<{p}c r="{ref}" t="b"><{p}v>{cell[1]}</{p}v></{p}c>')
                    elif kind == "str":
                        cells.append(f'<{p}c r="{ref}" t="str"><{p}f>A1</{p}f><{p}v>{escape(cell[1])}</{p}v></{p}c>')
                    elif kind == "raw":
                        cells.append(cell[1])
                body.append(f'<{p}row r="{rn}">' + "".join(cells) + f"</{p}row>")
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml",
                       f'<?xml version="1.0" encoding="UTF-8"?><{p}worksheet {ns}><{p}sheetData>' + "".join(body) + f"</{p}sheetData></{p}worksheet>")
    return buf.getvalue()


def accounting_book():
    """会計ソフトの書き出しを Excel で開いて .xlsx で保存した形: 表題の行・見出し・番号は T の無い数値・取引日は日付の書式"""
    shared = ["取引先一覧(2026-12-01 書き出し)", "取引先コード", "取引先名", "インボイス登録番号", "取引年月日",
              '<si><t>見本商事株式会社</t><rPh sb="0" eb="4"><t>ミホンショウジ</t></rPh><phoneticPr fontId="1"/></si>',
              "(株)見本工業", "001", "002"]
    rows = {1: [(0, ("s", 0))],
            3: [(0, ("s", 1)), (1, ("s", 2)), (2, ("s", 3)), (3, ("s", 4))],
            4: [(0, ("s", 7)), (1, ("s", 5)), (2, ("n", "9.234567890123E+12", 1)), (3, ("n", "46295", 2))],
            5: [(0, ("s", 8)), (1, ("s", 6)), (2, ("inline", "T9111111111111")), (3, ("n", "46296", 3))]}
    return make_xlsx([("取引先", None, rows)], shared=shared,
                     numfmts=[(176, 'yyyy"年"m"月"d"日"')], xfs=(0, 1, 14, 176))


def records():
    return load_public_records(json.dumps({"announcement": [
        {"registratedNumber": REG, "process": "01", "kind": "2", "latest": "1", "registrationDate": "2023-10-01",
         "updateDate": "2023-10-01", "disposalDate": "", "expireDate": "", "name": "見本商事株式会社"},
        {"registratedNumber": "T9111111111111", "process": "04", "kind": "2", "latest": "1", "registrationDate": "2023-10-01",
         "updateDate": "2026-09-15", "disposalDate": "2026-09-01", "expireDate": "", "name": "株式会社見本工業"},
    ]}, ensure_ascii=False))


class TestReadXlsx(unittest.TestCase):
    def test_accounting_export_saved_as_xlsx(self):
        info = read_partners_file(accounting_book())
        self.assertEqual(info["header_line"], 3)
        self.assertEqual(info["columns"], {"number": "インボイス登録番号", "name": "取引先名", "date": "取引年月日"})
        self.assertEqual(info["sheet"], "取引先")
        p = info["partners"]
        self.assertEqual([x["name"] for x in p], ["見本商事株式会社", "(株)見本工業"])  # ふりがな(rPh)は入らない
        self.assertEqual(p[0]["registration_number"], "9234567890123")  # 指数で入っていても13桁のまま
        self.assertEqual([x["date"] for x in p], ["2026-09-30", "2026-10-01"])  # 組み込み(14)と独自の日付の書式

    def test_number_is_not_damaged_and_rate_follows_the_date(self):
        res = check_partners(read_partners_file(accounting_book())["partners"], records(), on="2026-12-11")
        a, b = res["results"]
        self.assertEqual(a["number"], REG)
        self.assertEqual(a["status"], "registered")
        self.assertFalse(a.get("excel_damaged"))
        self.assertEqual(b["status"], "revoked")
        self.assertEqual(b["deduction_rate"], 70)  # 2026-10-01 の取引は 70%(日付の升が読めている)

    def test_describe_names_the_sheet(self):
        s = describe_columns(read_partners_file(accounting_book()))
        self.assertIn("シート「取引先」", s)
        self.assertIn("3行目を見出しとして", s)

    def test_first_visible_sheet_and_count(self):
        hidden = {1: [(0, ("inline", "名前")), (1, ("inline", "登録番号"))], 2: [(0, ("inline", "隠れ")), (1, ("inline", "T1111111111111"))]}
        main = {1: [(0, ("inline", "名前")), (1, ("inline", "登録番号"))], 2: [(0, ("inline", "見本商事株式会社")), (1, ("inline", REG))]}
        other = {1: [(0, ("inline", "メモ"))]}
        data = make_xlsx([("作業用", "hidden", hidden), ("一覧", None, main), ("メモ", None, other)])
        info = read_partners_file(data)
        self.assertEqual(info["sheet"], "一覧")
        self.assertEqual(info["sheets"], 3)
        self.assertEqual(info["partners"], [{"name": "見本商事株式会社", "registration_number": REG, "date": ""}])
        self.assertEqual(describe_columns(info), "取引先の Excel のシート「一覧」(シート 3つのうち最初のシート) を読みました")
        one = make_xlsx([("一覧", None, main)])
        self.assertEqual(describe_columns(read_partners_file(one)), "")  # 決まった見出し・シート1つなら何も言わない

    def test_cell_kinds(self):
        rows = {1: [(0, ("inline", "名前")), (1, ("inline", "登録番号")), (2, ("inline", "メモ"))],
                2: [(0, ("str", "式の結果_x000D_")), (1, ("n", "9234567890123")), (2, ("b", "1"))],
                4: [(0, ("inline", "a&b<c>")), (2, ("n", "1234.50"))],
                5: [(1, ("raw", '<c r="B5" t="s"/>'))]}
        x = read_xlsx_rows(make_xlsx([("S", None, rows)]))
        self.assertEqual(x["rows"], [["名前", "登録番号", "メモ"], ["式の結果\r", "9234567890123", "TRUE"], [],
                                     ["a&b<c>", "", "1234.5"], ["", ""]])

    def test_date1904_and_prefixed_namespace(self):
        rows = {1: [(0, ("inline", "名前")), (1, ("inline", "登録番号")), (2, ("inline", "取引日"))],
                2: [(0, ("inline", "見本")), (1, ("inline", REG)), (2, ("n", "44834", 1))]}
        x = read_xlsx_rows(make_xlsx([("S", None, rows)], xfs=(0, 14), date1904=True, prefix="x:"))
        self.assertEqual(x["rows"][1][2], "2026-10-01")  # 1904 年の暦の基準

    def test_japanese_era_and_non_date_formats(self):
        rows = {1: [(0, ("n", "46295", 1)), (1, ("n", "46295", 2)), (2, ("n", "46295", 3)), (3, ("n", "46295", 4))]}
        x = read_xlsx_rows(make_xlsx([("S", None, rows)], numfmts=[(177, '[$-ja-JP]ggge"年"m"月"d"日"'), (178, "0"), (179, '#,##0"円"')],
                                     xfs=(0, 177, 178, 179, 57)))
        self.assertEqual(x["rows"][0], ["2026-09-30", "46295", "46295", "2026-09-30"])  # 和暦の書式(独自・組み込み57)は日付

    def test_old_xls_and_broken(self):
        with self.assertRaises(ValueError) as e:
            read_partners_file(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100)
        self.assertEqual(str(e.exception), XLSX_OLD_NOTE)
        with self.assertRaises(ValueError):
            read_partners_file(b"PK\x03\x04broken")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("hello.txt", "x")
        with self.assertRaises(ValueError):
            read_partners_file(buf.getvalue())

    def test_same_as_csv_when_saved_as_csv(self):
        """同じ一覧を CSV にした時と同じ取引先が読める(番号が崩れないことだけが違う)"""
        csv_text = "取引先一覧(2026-12-01 書き出し)\n\n取引先コード,取引先名,インボイス登録番号,取引年月日\n" \
                   "001,見本商事株式会社,9234567890123,2026-09-30\n002,(株)見本工業,T9111111111111,2026-10-01\n"
        a = read_partners_csv(csv_text)
        b = read_partners_file(accounting_book())
        self.assertEqual(a["partners"], b["partners"])
        self.assertEqual(a["columns"], b["columns"])

    def test_example_file(self):
        info = read_partners_file((ROOT / "examples" / "取引先_Excelの見本.xlsx").read_bytes())
        self.assertEqual(len(info["partners"]), 3)
        self.assertTrue(all(p["registration_number"].isdigit() and len(p["registration_number"]) == 13 for p in info["partners"]))


class TestCli(unittest.TestCase):
    def run_cli(self, data, *extra):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "取引先.xlsx"
            p.write_bytes(data)
            r = subprocess.run([sys.executable, "-m", "invoicewatch", str(p), str(ROOT / "examples" / "demo"), "--date", "2026-11-12", *extra],
                               cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
            return r

    def test_cli_reads_xlsx(self):
        r = self.run_cli(make_xlsx([("一覧", None, {1: [(0, ("inline", "名前")), (1, ("inline", "登録番号"))],
                                                    2: [(0, ("inline", "見本商事株式会社")), (1, ("n", "9234567890123"))]})]))
        self.assertIn(r.returncode, (0, 1), r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual(res["results"][0]["number"], REG)
        self.assertEqual(res["results"][0]["status"], "registered")

    def test_cli_old_xls_exit_2(self):
        r = self.run_cli(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100)
        self.assertEqual(r.returncode, 2)
        self.assertIn(".xlsx", r.stderr)


NODE = r'''
const IW = require(process.argv[1]);
const fs = require('fs');
const out = [];
(async () => {
  for (const f of process.argv.slice(2)) {
    try { out.push({ok: await IW.readPartnersFile(fs.readFileSync(f)), rows: (await IW.readXlsxRows(fs.readFileSync(f))).rows}); }
    catch (e) { out.push({err: e.message}); }
  }
  process.stdout.write(JSON.stringify(out));
})();
'''


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestSameAsJs(unittest.TestCase):
    def test_same_answers(self):
        books = {
            "acc": accounting_book(),
            "kinds": make_xlsx([("S", None, {1: [(0, ("inline", "名前")), (1, ("inline", "登録番号")), (2, ("inline", "メモ"))],
                                             2: [(0, ("str", "式_x000D_")), (1, ("n", "9234567890123")), (2, ("b", "0"))],
                                             4: [(0, ("inline", "a&b<c>,\"x\"")), (2, ("n", "1234.50"))],
                                             6: [(1, ("n", "0.000123")), (2, ("n", "-12E-1"))]})]),
            "era": make_xlsx([("S", None, {1: [(0, ("inline", "名前")), (1, ("inline", "登録番号")), (2, ("inline", "取引日"))],
                                           2: [(0, ("inline", "見本")), (1, ("inline", REG)), (2, ("n", "46295", 1))],
                                           3: [(0, ("inline", "見本2")), (1, ("inline", REG)), (2, ("n", "46296.75", 2))]})],
                             numfmts=[(177, '[$-ja-JP]ggge"年"m"月"d"日"')], xfs=(0, 177, 22), date1904=False, prefix="x:"),
            "sheets": make_xlsx([("作業用", "hidden", {1: [(0, ("inline", "x"))]}),
                                 ("一覧", None, {1: [(0, ("inline", "名前")), (1, ("inline", "登録番号"))],
                                                2: [(0, ("inline", "見本")), (1, ("inline", REG))]})]),
            "old": b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100,
            "example": (ROOT / "examples" / "取引先_Excelの見本.xlsx").read_bytes(),
        }
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for k, v in books.items():
                p = Path(d) / f"{k}.xlsx"
                p.write_bytes(v)
                paths.append(str(p))
            r = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), *paths],
                               capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            js = json.loads(r.stdout)
        for (k, v), j in zip(books.items(), js):
            try:
                py = read_partners_file(v)
            except ValueError as e:
                self.assertEqual(j.get("err"), str(e), k)
                continue
            self.assertNotIn("err", j, k)
            self.assertEqual(j["ok"], py, k)
            self.assertEqual(j["rows"], read_xlsx_rows(v)["rows"], k)


if __name__ == "__main__":
    unittest.main()
