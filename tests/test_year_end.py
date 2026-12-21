"""0.3.28: 年末年始(12月29日〜1月3日)は国税庁が差分を出さない。その日数を「公表データが古い」の日数に数えない。

前の版は、12/25 の差分のまま 1/3 に見張ると 9日前で目安(7日)を超え、毎年の正月に「差分の取得が止まった」と
誤って知らせた(知らせが鳴り続けると、本当に止まった日に気づかれない)。出典: 公表サイトのダウンロードの説明
「休日は、土曜日、日曜日、祝日、年末年始(12月29日から1月3日)」"""
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import format_text, freshness  # noqa: E402
from invoicewatch.watch import year_end_days  # noqa: E402


def recs(day):
    return {"T1": [{"number": "T1", "updateDate": day, "registrationDate": "2023-10-01"}]}


class TestYearEnd(unittest.TestCase):
    def test_count_days(self):
        self.assertEqual(year_end_days(date(2026, 12, 25), date(2027, 1, 3)), 6)
        self.assertEqual(year_end_days(date(2026, 12, 25), date(2026, 12, 30)), 2)
        self.assertEqual(year_end_days(date(2026, 12, 1), date(2026, 12, 28)), 0)
        self.assertEqual(year_end_days(date(2027, 1, 3), date(2027, 1, 10)), 0)
        self.assertEqual(year_end_days(None, date(2027, 1, 3)), 0)

    def test_new_year_morning_is_not_stale(self):
        f = freshness(recs("2026-12-25"), on="2027-01-03", max_age=7)
        self.assertEqual((f["age_days"], f["year_end_days"], f["stale"]), (9, 6, False))
        # 1/5 に 12/28 の差分(1/4 の朝に出る)まで取れていれば古くない
        self.assertFalse(freshness(recs("2026-12-28"), on="2027-01-05", max_age=7)["stale"])

    def test_really_stopped_is_still_stale(self):
        # 年末年始の6日を除いても目安を超えたら知らせる(取得が本当に止まった)
        self.assertTrue(freshness(recs("2026-12-20"), on="2027-01-04", max_age=7)["stale"])
        self.assertTrue(freshness(recs("2026-11-01"), on="2026-11-20", max_age=7)["stale"])  # ふつうの日は前の版と同じ
        self.assertEqual(freshness(recs("2026-11-01"), on="2026-11-20", max_age=7)["year_end_days"], 0)

    def test_report_says_why(self):
        res = {"on": "2027-01-03", "results": [], "skipped": 0, "summary": {}, "alerts": 0,
               "freshness": freshness(recs("2026-12-25"), on="2027-01-03", max_age=7)}
        text = format_text(res)
        self.assertNotIn("古いままです", text)
        self.assertIn("年末年始(12月29日〜1月3日)は国税庁が差分を出さないので、その 6日は古さに数えていません", text)
        res["freshness"] = freshness(recs("2026-11-01"), on="2026-11-05", max_age=7)
        self.assertNotIn("年末年始", format_text(res))


if __name__ == "__main__":
    unittest.main()
