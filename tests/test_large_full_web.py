"""0.3.21 画面(web/)でも取引先の番号だけを読む: 全件データ(数百万行)を選んでも端末のメモリが足りなくならない。

0.3.20 で Python のコマンドは取引先の番号の行だけを残すようになったが、画面の版はファイルを選んだ時に
ZIP を全部展開して1つの文字にし、全行を記録にしていた。この版から、画面は「確かめる」の時に
取引先の一覧の番号(登録番号と T+法人番号)を先に作り、ZIP を少しずつ展開して1行ずつ読み、その番号の行だけを残す。
答えは全部を読んだときと同じ(ここで node で比べる)。"""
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
from invoicewatch import check_partners, load_public_file, merge_records, partner_numbers  # noqa: E402
from test_large_full import A, B, C, DIFF, N, PARTNERS, big_text, corp, row, write_zip  # noqa: E402

WEB = ROOT / "web"

NODE = r'''
const IW = require(process.argv[1]);
const fs = require('fs');
const partners = JSON.parse(process.argv[2]);
const files = JSON.parse(process.argv[3]);
const mode = process.argv[4];
const on = process.argv[5];
function blob(f) { return fs.openAsBlob ? fs.openAsBlob(f) : Promise.resolve(new Blob([fs.readFileSync(f)])); }
(async () => {
  const out = {};
  try {
    const keep = mode === 'full' ? null : (mode === 'keep' ? IW.partnerNumbers(partners) : JSON.parse(mode));
    out.keep = keep ? Object.keys(keep).sort() : null;
    const stats = {}, parts = [];
    for (const f of files) parts.push(await IW.loadPublicFile(await blob(f), keep, stats));
    const recs = IW.mergeRecords.apply(null, parts);
    out.stats = stats; out.numbers = Object.keys(recs).sort(); out.count = IW.countRecords(recs);
    out.res = on === '-' ? null : IW.checkPartners(partners, recs, on, null, "2026");
    out.heapMB = Math.round(process.memoryUsage().heapUsed / 1048576);
  } catch (e) { out.error = e.message || String(e); }
  process.stdout.write(JSON.stringify(out));
})();
'''


def node(partners, files, mode="keep", on="2026-12-15", heap=None):
    cmd = ["node"] + ([f"--max-old-space-size={heap}"] if heap else []) + [
        "-e", NODE, str(WEB / "watch.js"), json.dumps(partners, ensure_ascii=False), json.dumps([str(f) for f in files]), mode, on]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=600)
    if r.returncode != 0:
        return {"error": "node が止まりました: " + r.stderr[-400:]}
    return json.loads(r.stdout)


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestWebKeepOnlyPartners(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.d = Path(cls.tmp.name)
        write_zip(d / "h_all_20261101_csv_001.zip", [("h_all_a.csv", big_text(N // 2, 0, newest_at=9)),
                                                    ("h_all_b.csv", big_text(N // 2, N // 2))])
        write_zip(d / "diff_20261115.zip", [("diff_20261115.csv", DIFF)])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def files(self):
        return [self.d / "h_all_20261101_csv_001.zip", self.d / "diff_20261115.zip"]

    def test_partner_numbers_same_as_python(self):
        out = node(PARTNERS, [], on="-")
        self.assertEqual(out["keep"], sorted(partner_numbers(PARTNERS)))

    def test_same_answers_as_reading_everything(self):
        kept = node(PARTNERS, self.files())
        full = node(PARTNERS, self.files(), mode="full")
        self.assertNotIn("error", kept, kept.get("error"))
        self.assertEqual(kept["res"], full["res"])               # 判定・期間・メモまで同じ
        self.assertEqual(kept["numbers"], sorted([A, B, "T" + C]))
        self.assertEqual(kept["count"], {"numbers": 3, "records": 4})
        self.assertEqual(full["count"]["numbers"], N)
        self.assertEqual([r["status"] for r in kept["res"]["results"]], ["registered", "expired", "registered", "not_found", "no_number"])

    def test_same_stats_and_statuses_as_python(self):
        stats = {}
        recs = merge_records(*(load_public_file(f, keep=partner_numbers(PARTNERS), stats=stats) for f in self.files()))
        py = check_partners(PARTNERS, recs, on="2026-12-15", period="2026")
        js = node(PARTNERS, self.files())
        self.assertEqual(js["stats"], {"rows": stats["rows"], "kept": stats["kept"]})
        self.assertEqual([r["status"] for r in js["res"]["results"]], [r["status"] for r in py["results"]])
        self.assertEqual([r.get("expire_date") for r in js["res"]["results"]], [r.get("expire_date") for r in py["results"]])

    def test_big_zip_fits_in_small_memory(self):
        # 架空の24万行(ZIP の中の CSV 約5,000万字)。全部を読む前の読み方は 64MB の枠では止まり、新しい読み方は通る
        big = self.d / "h_all_big.zip"
        if not big.exists():
            write_zip(big, [(f"h_all_{k}.csv", big_text(60000, k * 60000)) for k in range(4)])
        ps = [{"name": "架空商事120株式会社", "registration_number": A, "date": ""},
              {"name": "架空商事239999株式会社", "registration_number": "T" + corp(f"{239999:012d}"), "date": ""}]
        kept = node(ps, [big], on="2026-12-15", heap=64)
        self.assertNotIn("error", kept, kept.get("error"))
        self.assertEqual(kept["stats"], {"rows": 240000, "kept": 2})
        self.assertEqual([r["status"] for r in kept["res"]["results"]], ["registered", "registered"])
        full = node(ps, [big], mode="full", on="-", heap=64)
        self.assertIn("error", full)                             # 前の読み方は同じ枠に入らない

    def test_no_partner_in_data_is_not_an_error(self):
        out = node(PARTNERS, [self.d / "diff_20261115.zip"], mode=json.dumps({A: True}), on="-")
        self.assertEqual(out["numbers"], [])
        self.assertEqual(out["stats"], {"rows": 1, "kept": 0})

    def test_broken_row_and_empty_zip_still_stop(self):
        p = self.d / "broken.zip"
        write_zip(p, [("x.csv", row(1, A) + "\n" + row(2, B).rsplit(",", 1)[0] + "\n")])
        out = node(PARTNERS, [p], on="-")
        self.assertIn("(x.csv)の 2行目が 23列", out["error"])
        e = self.d / "empty.zip"
        write_zip(e, [("x.csv", "\n\n")])
        self.assertTrue(node(PARTNERS, [e], on="-").get("error"))   # 1行も無いのに「問題なし」と出さない

    def test_newline_inside_quotes_and_crlf(self):
        # 住所の欄に改行がある行・Windows の改行(CRLF)でも、行を取り違えない(Python の csv と同じ)
        r1 = row(1, A).replace("東京都千代田区見本町1-1", "東京都千代田区\n見本町1-1")
        text = (r1 + "\r\n" + DIFF.strip() + "\r\n")
        p = self.d / "quoted.zip"
        write_zip(p, [("q.csv", text)])
        out = node(PARTNERS, [p], on="-")
        self.assertNotIn("error", out, out.get("error"))
        self.assertEqual(out["stats"], {"rows": 2, "kept": 2})
        self.assertEqual(out["numbers"], sorted([A, B]))
        stats = {}
        load_public_file(p, keep=partner_numbers(PARTNERS), stats=stats)
        self.assertEqual(stats["rows"], 2)

    def test_unzipped_csv_and_headed_csv_and_json(self):
        p = self.d / "diff.csv"
        p.write_text("﻿" + DIFF, encoding="utf-8")
        self.assertEqual(node(PARTNERS, [p], on="-")["numbers"], [B])
        h = self.d / "headed.zip"
        write_zip(h, [("x.csv", f"登録番号,名称,登録年月日\n{A},架空,2023-10-01\n{B},架空2,2023-10-01\n")])
        self.assertEqual(node(PARTNERS, [h], mode=json.dumps({B: True}), on="-")["numbers"], [B])
        j = self.d / "api.json"
        j.write_text(json.dumps({"announcement": [{"registratedNumber": A, "name": "x", "registrationDate": "2023-10-01"}]}), encoding="utf-8")
        self.assertEqual(node(PARTNERS, [j], mode=json.dumps({A: True}), on="-")["numbers"], [A])
        self.assertEqual(node(PARTNERS, [j], mode=json.dumps({B: True}), on="-")["numbers"], [])


if __name__ == "__main__":
    unittest.main()
