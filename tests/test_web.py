"""画面(web/)のテスト。JavaScript の照合が Python の本体と同じ答えを出すか、外へ通信しないかを確かめる。"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import check_partners, diff_results, load_partners_csv, load_public_records  # noqa: E402

WEB = ROOT / "web"
EX = ROOT / "examples"

NODE_RUN = r'''
const IW = require(process.argv[1]);
const fs = require('fs');
const p = IW.loadPartnersCsv(fs.readFileSync(process.argv[2], 'utf8'));
const r = IW.loadPublicRecords(fs.readFileSync(process.argv[3], 'utf8'));
const on = process.argv[4];
const res = IW.checkPartners(p, r, on, process.argv[5] === '-' ? null : Number(process.argv[5]));
const prev = JSON.parse(JSON.stringify(res));
prev.results[0].status = 'revoked';
prev.results[1].public_name = '旧名';
process.stdout.write(JSON.stringify({res, diff: IW.diffResults(prev, res), csv: IW.resultsToCsv(res),
  quoted: IW.parseCsv('名前,登録番号\n"見本, ""株""",T9234567890123\n')}));
'''


def run_node(on="2026-11-11", limit="-", partners=None, records=None):
    r = subprocess.run(["node", "-e", NODE_RUN, str(WEB / "watch.js"), str(partners or EX / "partners.csv"),
                        str(records or EX / "public_records.json"), on, limit],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


KEYS = ("name", "input", "number", "date", "notes", "status", "status_ja", "public_name", "name_match",
        "registration_date", "disposal_date", "expire_date", "update_date", "alert", "kind", "deduction_rate")


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestSameAsPython(unittest.TestCase):
    def py(self, on="2026-11-11", limit=None):
        p = load_partners_csv((EX / "partners.csv").read_text(encoding="utf-8"))
        r = load_public_records((EX / "public_records.json").read_text(encoding="utf-8"))
        return check_partners(p, r, on=on, limit=limit)

    def test_results_match(self):
        for on in ("2026-11-11", "2026-10-31", "2023-09-30"):
            js = run_node(on)["res"]
            py = self.py(on)
            self.assertEqual(js["on"], py["on"])
            self.assertEqual(js["alerts"], py["alerts"], on)
            self.assertEqual(js["summary"], py["summary"], on)
            for a, b in zip(js["results"], py["results"]):
                self.assertEqual({k: a[k] for k in KEYS}, {k: b[k] for k in KEYS}, on)

    def test_demo_individuals_match(self):
        # 0.3.0: 個人事業者(人格区分=1)の取引先は、法人番号の検査用数字の注意を出さない。JS も同じ答え
        d = EX / "demo"
        js = run_node("2026-11-10", partners=d / "取引先.csv", records=d / "公表データ_全件_20261110.csv")["res"]
        p = load_partners_csv((d / "取引先.csv").read_text(encoding="utf-8"))
        r = load_public_records((d / "公表データ_全件_20261110.csv").read_bytes())
        py = check_partners(p, r, on="2026-11-10")
        self.assertEqual([x["kind"] for x in js["results"]], ["法人", "法人", "個人", "個人"])
        for a, b in zip(js["results"], py["results"]):
            self.assertEqual({k: a[k] for k in KEYS}, {k: b[k] for k in KEYS})

    def test_free_limit(self):
        js = run_node(limit="3")["res"]
        py = self.py(limit=3)
        self.assertEqual(js["skipped"], py["skipped"])
        self.assertEqual(len(js["results"]), 3)

    def test_diff_match(self):
        out = run_node()
        py = self.py()
        prev = json.loads(json.dumps(py))
        prev["results"][0]["status"] = "revoked"
        prev["results"][1]["public_name"] = "旧名"
        self.assertEqual(out["diff"], diff_results(prev, py))

    def test_csv_export_and_quotes(self):
        out = run_node()
        self.assertTrue(out["csv"].startswith("名前,登録番号,状態"))
        self.assertIn("要確認", out["csv"])
        self.assertEqual(out["quoted"][1][0], '見本, "株"')


class TestNoNetwork(unittest.TestCase):
    def test_csp_blocks_connections(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn("connect-src 'none'", html)
        for src in re.findall(r'<script[^>]*src="([^"]+)"', html):
            self.assertNotIn("//", src, "外のスクリプトを読まない")

    def test_js_does_not_send(self):
        for f in ("watch.js", "app.js"):
            t = (WEB / f).read_text(encoding="utf-8")
            for bad in ("fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "import("):
                self.assertNotIn(bad, t, f)

    def test_attribution_text_kept(self):
        t = (WEB / "watch.js").read_text(encoding="utf-8")
        from invoicewatch import ATTRIBUTION_API
        self.assertIn(ATTRIBUTION_API.split("、")[0], t)
        self.assertIn("サービスの内容は国税庁によって保証されたものではない", t)

    def test_legal_pages(self):
        for f in ("terms.html", "privacy.html"):
            self.assertTrue((WEB / f).exists(), f)


NODE_EDGES = r'''
const IW = require(process.argv[1]);
const dates = JSON.parse(process.argv[2]);
const sj = Buffer.from(process.argv[3], 'hex');
const res = {results: [{name: '=HYPERLINK("http://x")', input: '+SUM(1)', number: '@x', status_ja: '-1', public_name: '\tA',
  registration_date: '', disposal_date: '', expire_date: '', alert: false, notes: ['ok']}]};
process.stdout.write(JSON.stringify({dates: dates.map(IW.toDate), sjis: IW.decodeBytes(new Uint8Array(sj)),
  csv: IW.resultsToCsv(res)}));
'''

DATES = ["2026年10月31日", "令和8年10月31日", "R8.10.31", "Ｒ８．１０．３１", "令和元年5月1日", "2026/13/01", "あした"]


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestInputEdgesJs(unittest.TestCase):
    def run_edges(self):
        r = subprocess.run(["node", "-e", NODE_EDGES, str(WEB / "watch.js"), json.dumps(DATES, ensure_ascii=False),
                            "名前,登録番号".encode("cp932").hex()], capture_output=True, text=True, encoding="utf-8", timeout=60)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        return json.loads(r.stdout)

    def test_dates_same_as_python(self):
        from invoicewatch.watch import _to_date
        js = self.run_edges()["dates"]
        py = [(_to_date(d).isoformat() if _to_date(d) else None) for d in DATES]
        self.assertEqual(js, py)
        self.assertEqual(js[0], "2026-10-31")
        self.assertIsNone(js[5])

    def test_shift_jis_decoded(self):
        self.assertEqual(self.run_edges()["sjis"], "名前,登録番号")

    def test_csv_export_keeps_attribution(self):
        # 公表サイトの利用規約(出典と加工した旨の記載)。書き出した CSV の最後の行に残す
        from invoicewatch import ATTRIBUTION_DOWNLOAD
        out = run_node()
        self.assertEqual(out["csv"].rstrip("\r\n").splitlines()[-1], ATTRIBUTION_DOWNLOAD)

    def test_csv_formula_neutralized(self):
        csv = self.run_edges()["csv"]
        row = csv.splitlines()[1]
        for bad in (',=HYPERLINK', ',+SUM', ',@x', ',-1'):
            self.assertNotIn(bad, "," + row)
        self.assertIn('"\'=HYPERLINK(""http://x"")"', row)
        self.assertIn('"\'@x"', row)
        self.assertIn('"\'-1"', row)

    def test_unreadable_date_same_as_python(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "p.csv"
            lines = (EX / "partners.csv").read_text(encoding="utf-8-sig").splitlines()
            f.write_text(lines[0].rstrip() + ("" if "取引日" in lines[0] else ",取引日") + "\n" + lines[1].split(",")[0] + "," + lines[1].split(",")[1] + ",2026/13/01\n" + lines[2] + "\n", encoding="utf-8")
            r = subprocess.run(["node", "-e", NODE_RUN, str(WEB / "watch.js"), str(f), str(EX / "public_records.json"), "2026-11-11", "-"],
                               capture_output=True, text=True, encoding="utf-8", timeout=60)
            p = load_partners_csv(f.read_text(encoding="utf-8"))
        js = json.loads(r.stdout)["res"]["results"][0]
        py = check_partners(p, load_public_records((EX / "public_records.json").read_text(encoding="utf-8")), on="2026-11-11")["results"][0]
        self.assertTrue(js["alert"] and py["alert"])
        self.assertEqual(js["notes"], py["notes"])


NODE_DL = r"""
const IW = require(process.argv[1]);
const fs = require('fs');
const files = JSON.parse(process.argv[2]);
const p = IW.loadPartnersCsv(fs.readFileSync(process.argv[3], 'utf8'));
(async () => {
  const parts = [];
  for (const f of files) parts.push(await IW.loadPublicRecordsBytes(new Uint8Array(fs.readFileSync(f))));
  const recs = IW.mergeRecords(...parts);
  const out = {count: IW.countRecords(recs), res: IW.checkPartners(p, recs, process.argv[4], null), errors: {}};
  for (const [k, t] of Object.entries({cols: '1,"T9234567890123",01,0\n', empty: '[]', heads: 'a,b\n1,2\n'})) {
    try { IW.loadPublicRecords(t); out.errors[k] = null; } catch (e) { out.errors[k] = e.message; }
  }
  try { await IW.loadPublicRecordsBytes(new Uint8Array(fs.readFileSync(process.argv[5]))); out.errors.nocsv = null; }
  catch (e) { out.errors.nocsv = e.message; }
  process.stdout.write(JSON.stringify(out));
})().catch(e => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


@unittest.skipUnless(shutil.which("node"), "node が無い")
class TestDownloadFilesJs(unittest.TestCase):
    """ブラウザ版でも、公表サイトのダウンロード(見出しの無い24列の CSV と、その ZIP)を Python と同じに読む"""

    def make(self, d):
        import io
        import zipfile
        sys.path.insert(0, str(ROOT / "tests"))
        from test_invoicewatch import dl_row

        def z(name, text, method):
            b = io.BytesIO()
            with zipfile.ZipFile(b, "w", method) as f:
                f.writestr(name, text)
                f.writestr(name + ".asc", "-----BEGIN PGP SIGNATURE-----")
            return b.getvalue()
        full_txt = "\n".join([dl_row(1, "T9234567890123", "01", upd="2026-10-01"),
                              dl_row(2, "T1234567890124", "01", reg="2026-11-12", name="見本,工務店")]) + "\n"
        diff_txt = dl_row(1, "T9234567890123", "03", upd="2026-11-12", exp="2026-11-13") + "\n"
        files = {"full.zip": z("h_all_20261101_005.csv", full_txt, zipfile.ZIP_DEFLATED),
                 "diff.zip": z("diff_20261113.csv", diff_txt, zipfile.ZIP_STORED),
                 "diff.csv": ("﻿" + diff_txt).encode("utf-8"),
                 "nocsv.zip": z("readme.txt", "x", zipfile.ZIP_DEFLATED)}
        for k, v in files.items():
            (d / k).write_bytes(v)
        (d / "p.csv").write_text("名前,登録番号\n見本商事株式会社,T9234567890123\n見本工務店,T1234567890124\n", encoding="utf-8")
        return files

    def run_js(self, d, names, on="2026-11-16"):
        r = subprocess.run(["node", "-e", NODE_DL, str(WEB / "watch.js"), json.dumps([str(d / n) for n in names]),
                            str(d / "p.csv"), on, str(d / "nocsv.zip")], capture_output=True, text=True, encoding="utf-8", timeout=60)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        return json.loads(r.stdout)

    def test_zip_deflate_and_stored_same_as_python(self):
        import tempfile
        from invoicewatch import count_records, merge_records
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            files = self.make(d)
            for names in (["full.zip", "diff.zip"], ["full.zip", "diff.csv"]):
                js = self.run_js(d, names)
                recs = merge_records(*[load_public_records(files[n]) for n in names])
                p = load_partners_csv((d / "p.csv").read_text(encoding="utf-8"))
                py = check_partners(p, recs, on="2026-11-16")
                self.assertEqual(js["count"], count_records(recs), names)
                self.assertEqual(js["count"], {"numbers": 2, "records": 3})
                for a, b in zip(js["res"]["results"], py["results"]):
                    self.assertEqual({k: a[k] for k in KEYS}, {k: b[k] for k in KEYS}, names)
                self.assertEqual(js["res"]["results"][0]["status"], "expired")   # 差分が全件に勝つ
                self.assertEqual(js["res"]["results"][1]["public_name"], "見本,工務店")   # 引用符の中のカンマ

    def test_errors_not_silent(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.make(d)
            e = self.run_js(d, ["diff.csv"])["errors"]
        self.assertIn("24列のはず", e["cols"])
        self.assertIn("1件も読めませんでした", e["empty"])
        self.assertIn("形が分かりません", e["heads"])
        self.assertIn("CSV がありません", e["nocsv"])

    def test_page_accepts_zip(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn(".zip", html)
        self.assertIn("multiple", html)


if __name__ == "__main__":
    unittest.main()
