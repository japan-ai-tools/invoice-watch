"""0.3.20 取引先の番号だけを読む: 全件データ(数百万行)でもメモリが足りなくならない。答えは全部を読んだときと同じ"""
import io
import json
import subprocess
import sys
import tempfile
import tracemalloc
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import (check_partners, data_as_of, freshness, load_public_file, load_public_records,  # noqa: E402
                          merge_records, partner_numbers)


def corp(base12):
    """検査用数字つきの法人番号(13桁)"""
    digits = [int(c) for c in base12][::-1]
    s = sum(d * (1 if i % 2 == 0 else 2) for i, d in enumerate(digits))
    return str(9 - s % 9) + base12


def row(seq, num, process="01", kind="2", reg="2023-10-01", upd="2023-10-01", dis="", exp="", name="見本商事株式会社"):
    cols = [str(seq), num, process, "0", kind, "1", "1", reg, upd, dis, exp, "東京都千代田区見本町1-1", "13", "101",
            "", "", "", "", name, "", "", "", "", ""]
    return ",".join(f'"{c}"' if i in (1, 11, 18) else c for i, c in enumerate(cols))


def big_text(n, start=0, newest_at=None):
    """架空の全件データ n 行。newest_at 行目だけ更新年月日が新しい(取引先ではない番号)"""
    out = []
    for i in range(start, start + n):
        upd = "2026-11-30" if i == newest_at else "2024-05-01"
        out.append(row(i + 1, "T" + corp(f"{i:012d}"), upd=upd, name=f"架空商事{i}株式会社"))
    return "\n".join(out) + "\n"


def write_zip(path, members):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in members:
            z.writestr(name, text)
            z.writestr(name + ".asc", "-----BEGIN PGP SIGNATURE-----")


N = 30000
A = "T" + corp(f"{120:012d}")        # 登録中のまま
B = "T" + corp(f"{25000:012d}")      # 差分で失効
C = corp(f"{7000:012d}")             # 法人番号の列だけ(登録番号の欄は空)
PARTNERS = [
    {"name": "架空商事120株式会社", "registration_number": A, "date": ""},
    {"name": "架空商事25000株式会社", "registration_number": B, "date": "2026-12-01"},
    {"name": "架空商事7000株式会社", "registration_number": "", "corporate_number": C, "date": ""},
    {"name": "どこにも無い株式会社", "registration_number": "T" + corp("999999999999"), "date": ""},
    {"name": "一人親方", "registration_number": "", "date": ""},
]
DIFF = row(1, B, process="03", upd="2026-11-14", exp="2026-11-15", name="架空商事25000株式会社") + "\n"


class TestKeepOnlyPartners(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.d = Path(cls.tmp.name)
        # 法人の全件は地域ごとに分かれる: 1つの ZIP の中に CSV が2つ(実物は5ファイル)
        write_zip(d / "h_all_20261101_csv_001.zip", [("h_all_a.csv", big_text(N // 2, 0, newest_at=9)),
                                                    ("h_all_b.csv", big_text(N // 2, N // 2))])
        write_zip(d / "diff_20261115.zip", [("diff_20261115.csv", DIFF)])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def files(self):
        return [self.d / "h_all_20261101_csv_001.zip", self.d / "diff_20261115.zip"]

    def full_records(self):
        return merge_records(*(load_public_records(f.read_bytes()) for f in self.files()))

    def test_partner_numbers(self):
        keep = partner_numbers(PARTNERS)
        self.assertEqual(keep, {A, B, "T" + C, "T" + corp("999999999999")})   # 空の欄は入れない・法人番号は T+法人番号

    def test_same_answers_as_reading_everything(self):
        stats = {}
        kept = merge_records(*(load_public_file(f, keep=partner_numbers(PARTNERS), stats=stats) for f in self.files()))
        full = self.full_records()
        for on in ("2026-11-10", "2026-12-15"):
            a = check_partners(PARTNERS, full, on=on, period="2026")
            b = check_partners(PARTNERS, kept, on=on, period="2026")
            self.assertEqual(a, b)
        st = [x["status"] for x in check_partners(PARTNERS, kept, on="2026-12-15")["results"]]
        self.assertEqual(st, ["registered", "expired", "registered", "not_found", "no_number"])
        self.assertEqual(sorted(kept), sorted([A, B, "T" + C]))
        self.assertEqual(stats["rows"], N + 1)
        self.assertEqual(stats["kept"], 4)                  # A・B(全件+差分の2つ)・C

    def test_freshness_counts_rows_that_were_dropped(self):
        stats = {}
        kept = merge_records(*(load_public_file(f, keep=partner_numbers(PARTNERS), stats=stats) for f in self.files()))
        full = self.full_records()
        self.assertEqual(stats["as_of"], data_as_of(full))     # 一番新しい更新は取引先でない行(2026-11-30)
        self.assertEqual(stats["as_of"], "2026-11-30")
        a = freshness(full, on="2026-12-15", max_age=7)
        b = freshness(kept, on="2026-12-15", max_age=7, as_of=stats["as_of"])
        self.assertEqual(a, b)
        # as_of を渡さないと、取引先の記録だけでは古く見える(だから main は渡す)
        self.assertNotEqual(freshness(kept, on="2026-12-15", max_age=7)["data_as_of"], a["data_as_of"])

    def test_uses_much_less_memory(self):
        f = self.d / "h_all_20261101_csv_001.zip"
        tracemalloc.start()
        load_public_records(f.read_bytes())
        old_peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        tracemalloc.start()
        load_public_file(f, keep=partner_numbers(PARTNERS))
        new_peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        self.assertLess(new_peak * 10, old_peak, (new_peak, old_peak))   # 1/10 より小さい(行の数に比例しない)

    def test_no_partner_in_data_is_not_an_error(self):
        stats = {}
        got = load_public_file(self.d / "diff_20261115.zip", keep={A}, stats=stats)
        self.assertEqual(got, {})
        self.assertEqual(stats["rows"], 1)

    def test_broken_row_still_stops(self):
        p = self.d / "broken.zip"
        write_zip(p, [("x.csv", row(1, A) + "\n" + row(2, B).rsplit(",", 1)[0] + "\n")])
        with self.assertRaises(ValueError) as e:
            load_public_file(p, keep={A})
        self.assertIn("2行目が 23列", str(e.exception))

    def test_empty_zip_still_stops(self):
        p = self.d / "empty.zip"
        write_zip(p, [("x.csv", "\n\n")])
        with self.assertRaises(ValueError):
            load_public_file(p, keep={A})

    def test_unzipped_csv_and_headed_csv_and_json(self):
        p = self.d / "diff.csv"
        p.write_text("﻿" + DIFF, encoding="utf-8")
        self.assertEqual(list(load_public_file(p, keep={B})), [B])
        h = self.d / "headed.zip"
        write_zip(h, [("x.csv", f"登録番号,名称,登録年月日\n{A},架空,2023-10-01\n{B},架空2,2023-10-01\n")])
        self.assertEqual(list(load_public_file(h, keep={B})), [B])
        j = self.d / "api.json"
        j.write_text(json.dumps({"announcement": [{"registratedNumber": A, "name": "x", "registrationDate": "2023-10-01"}]}), encoding="utf-8")
        self.assertEqual(list(load_public_file(j, keep={A})), [A])
        self.assertEqual(load_public_file(j, keep={B}), {})

    def test_keep_none_reads_everything(self):
        stats = {}
        got = load_public_file(self.d / "diff_20261115.zip", stats=stats)
        self.assertEqual(list(got), [B])
        self.assertEqual(stats["as_of"], "2026-11-14")

    def test_cli_same_output_and_message(self):
        d = self.d
        (d / "取引先.csv").write_text("名前,登録番号,法人番号,取引日\n" + "\n".join(
            f"{p['name']},{p['registration_number']},{p.get('corporate_number', '')},{p['date']}" for p in PARTNERS) + "\n", encoding="utf-8")
        (d / "data").mkdir(exist_ok=True)
        for f in self.files():
            (d / "data" / f.name).write_bytes(f.read_bytes())
        r = subprocess.run([sys.executable, "-m", "invoicewatch", str(d / "取引先.csv"), str(d / "data"), "--date", "2026-12-15"],
                           cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn(f"{N + 1}行", r.stderr)
        self.assertIn("うち取引先の登録番号 3件・記録 4件を使います", r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual([x["status"] for x in res["results"]], ["registered", "expired", "registered", "not_found", "no_number"])
        self.assertEqual(res["freshness"]["data_as_of"], "2026-11-30")   # 捨てた行の日付も新しさに入る
        self.assertFalse(res["freshness"]["stale"])


if __name__ == "__main__":
    unittest.main()
