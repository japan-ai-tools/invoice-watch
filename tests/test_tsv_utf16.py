"""0.3.16: タブ区切り・UTF-16 の取引先の一覧も、そのまま読む。
Excel の「名前を付けて保存」→「Unicode テキスト」は BOM つきの UTF-16(リトルエンディアン)・タブ区切り、
「テキスト(タブ区切り)」は Shift_JIS・タブ区切りになる。会計ソフト・販売管理にもタブ区切りの書き出しがある。
前の版は UTF-16 を Shift_JIS として読もうとして文字化けし、タブ区切りは1列とみなして「名前と登録番号の列が見つかりません」で止まっていた。"""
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
from invoicewatch import check_partners, decode_text, describe_columns, load_public_records, read_partners_csv, read_partners_file  # noqa: E402
from test_invoicewatch import dl_row  # noqa: E402

REG = "T9234567890123"   # 法人・登録中
IND = "T3000000000002"   # 個人事業者・登録中
RECORDS = "\n".join([
    dl_row(1, REG, "01", reg="2023-10-01", name="見本商事株式会社"),
    dl_row(2, IND, "01", kind="1", reg="2023-10-01", name=""),
]) + "\n"

# 会計ソフトの書き出しを Excel で開き「Unicode テキスト」で保存した形(表題の行・会計ソフトの見出し・名前にカンマ)
TSV = ("得意先一覧\t\t\t\r\n"
       "\t\t\t\r\n"
       "得意先コード\t得意先名\tインボイス登録番号\t取引年月日\r\n"
       f"001\t見本商事株式会社\t{REG}\t2026/11/20\r\n"
       f"002\t山田工務店, 山田太郎\t{IND}\t2026/11/21\r\n"
       "003\t見本未登録\t\t2026/09/30\r\n")
WANT = [
    {"name": "見本商事株式会社", "registration_number": REG, "date": "2026/11/20"},
    {"name": "山田工務店, 山田太郎", "registration_number": IND, "date": "2026/11/21"},
    {"name": "見本未登録", "registration_number": "", "date": "2026/09/30"},
]


def recs():
    return load_public_records(RECORDS.encode("utf-8"))


class TestDecode(unittest.TestCase):
    def test_utf16_with_bom(self):
        self.assertEqual(decode_text(TSV.encode("utf-16")), TSV)          # Excel の「Unicode テキスト」(BOM つき)
        self.assertEqual(decode_text(("﻿" + TSV).encode("utf-16-be")), TSV)

    def test_utf16_without_bom(self):
        t = "name\tregistration_number\r\nMihon\tT9234567890123\r\n"
        self.assertEqual(decode_text(t.encode("utf-16-le")), t)

    def test_old_encodings_unchanged(self):
        self.assertEqual(decode_text(TSV.encode("utf-8-sig")), TSV)
        self.assertEqual(decode_text(TSV.encode("cp932")), TSV)
        self.assertEqual(decode_text("名前,登録番号\n".encode("utf-8")), "名前,登録番号\n")


class TestRead(unittest.TestCase):
    def test_tab_all_encodings(self):
        for enc in ("utf-16", "utf-16-le", "utf-8", "utf-8-sig", "cp932"):
            info = read_partners_file(TSV.encode(enc))
            self.assertEqual(info["partners"], WANT, enc)
            self.assertEqual(info["delimiter"], "tab", enc)
            self.assertEqual(info["header_line"], 3, enc)
            self.assertEqual(info["columns"], {"number": "インボイス登録番号", "name": "得意先名", "date": "取引年月日"}, enc)

    def test_tab_is_reported(self):
        info = read_partners_csv("名前\t登録番号\n見本商事株式会社\tT9234567890123\n")
        self.assertEqual(describe_columns(info), "取引先のタブ区切りの一覧 を読みました")
        self.assertIn("タブ区切り", describe_columns(read_partners_file(TSV.encode("utf-16"))))

    def test_comma_csv_unchanged(self):
        # 名前にタブを含むカンマ区切りの CSV は、今までどおりカンマ区切りで読む
        info = read_partners_csv("名前,登録番号\n見本\t商事,T9234567890123\n")
        self.assertNotIn("delimiter", info)
        self.assertEqual(info["partners"][0]["name"], "見本\t商事")
        self.assertEqual(describe_columns(read_partners_csv("名前,登録番号\n見本,T9234567890123\n")), "")

    def test_tab_name_only_header(self):
        # 登録番号の列が無いタブ区切りでも、1列と見なさず名前の列を読む(全部 番号の形が正しくない、と前の版と同じ扱い)
        info = read_partners_csv("名前\t住所\n見本商事株式会社\t東京\n")
        self.assertEqual(info["delimiter"], "tab")
        self.assertEqual(info["partners"], [{"name": "見本商事株式会社", "registration_number": "", "date": ""}])

    def test_extra_columns_note_without_comma_tip(self):
        info = read_partners_csv("名前\t登録番号\n見本商事株式会社\tT9234567890123\t余り\n")
        self.assertEqual(len(info["partners"][0]["notes"]), 1)
        self.assertNotIn("カンマ", info["partners"][0]["notes"][0])

    def test_quoted_tab_field(self):
        info = read_partners_csv('名前\t登録番号\n"見本\t商事"\tT9234567890123\n')
        self.assertEqual(info["partners"][0]["name"], "見本\t商事")

    def test_no_header_still_error(self):
        with self.assertRaises(ValueError):
            read_partners_csv("住所\t電話\n東京\t03\n")


class TestCheck(unittest.TestCase):
    def test_same_answer_as_csv(self):
        buf = io.StringIO()
        csv.writer(buf).writerows(csv.reader(io.StringIO(TSV), delimiter="\t"))
        csv_text = buf.getvalue()
        a = check_partners(read_partners_file(TSV.encode("utf-16"))["partners"], recs(), on="2026-12-12")
        b = check_partners(read_partners_csv(csv_text)["partners"], recs(), on="2026-12-12")
        for key in ("status", "number", "deduction_rate", "alert"):
            self.assertEqual([r[key] for r in a["results"]], [r[key] for r in b["results"]], key)
        self.assertEqual([r["status"] for r in a["results"]], ["registered", "registered", "no_number"])


class TestCli(unittest.TestCase):
    def test_cli_utf16(self):
        with tempfile.TemporaryDirectory() as d:
            pf, rf = Path(d) / "取引先.txt", Path(d) / "公表.csv"
            pf.write_bytes(TSV.encode("utf-16"))
            rf.write_text(RECORDS, encoding="utf-8")
            out = subprocess.run([sys.executable, "-m", "invoicewatch", str(pf), str(rf), "--date", "2026-12-12", "--text",
                                  "--max-age", "0"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        self.assertIn(out.returncode, (0, 1), out.stderr)
        self.assertIn("タブ区切り", out.stderr)
        self.assertIn("取引先 3件(うち個人事業者 1件)", out.stdout)
        self.assertIn("見本未登録", out.stdout)
        self.assertNotIn("列が見つかりません", out.stderr)


NODE = r'''
const IW = require(process.argv[1]);
const fs = require('fs');
const rec = IW.loadPublicRecords(fs.readFileSync(process.argv[2], 'utf8'));
const out = [];
for (const f of process.argv.slice(3)) {
  const text = IW.decodeBytes(new Uint8Array(fs.readFileSync(f)));
  const info = IW.readPartnersCsv(text);
  out.push({p: info.partners, d: info.delimiter || null, h: info.header_line, c: IW.describeColumns(info),
            s: IW.checkPartners(info.partners, rec, "2026-12-12", null).results.map(r => [r.status, r.number, r.alert])});
}
process.stdout.write(JSON.stringify(out));
'''


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestWebSame(unittest.TestCase):
    def test_same_as_python(self):
        samples = [TSV.encode("utf-16"), TSV.encode("utf-16-le"), TSV.encode("cp932"), TSV.encode("utf-8"),
                   "名前\t住所\n見本商事株式会社\t東京\n".encode("utf-8"), "名前,登録番号\n見本\t商事,T9234567890123\n".encode("utf-8"),
                   "名前\t登録番号\n見本商事株式会社\tT9234567890123\t余り\n".encode("utf-16")]
        with tempfile.TemporaryDirectory() as d:
            rf = Path(d) / "r.csv"
            rf.write_text(RECORDS, encoding="utf-8")
            files = []
            for i, b in enumerate(samples):
                f = Path(d) / f"p{i}.txt"
                f.write_bytes(b)
                files.append(str(f))
            out = subprocess.run(["node", "-e", NODE, str(ROOT / "web" / "watch.js"), str(rf), *files],
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(out.returncode, 0, out.stderr)
            js = json.loads(out.stdout)
        for b, got in zip(samples, js):
            info = read_partners_file(b)
            res = check_partners(info["partners"], recs(), on="2026-12-12")
            self.assertEqual(got["p"], info["partners"])
            self.assertEqual(got["d"], info.get("delimiter"))
            self.assertEqual(got["h"], info["header_line"])
            self.assertEqual(got["c"], describe_columns(info))
            self.assertEqual(got["s"], [[r["status"], r["number"], r["alert"]] for r in res["results"]])


if __name__ == "__main__":
    unittest.main()
