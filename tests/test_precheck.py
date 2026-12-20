"""0.3.27: 取引先の一覧だけの点検(公表データなし・通信しない)。
前の版は公表データを渡さないと何も出さず止まった。初めての人は国税庁のどのファイルを取るかを調べる前に、
自分の一覧が読めるのかも分からなかった。一覧だけを渡すと、照らす前に直す所と照らす番号の数を出す。"""
import io
import json
import socket
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch import check_partners, load_partners_csv, load_public_records, partner_numbers, precheck_partners  # noqa: E402
from invoicewatch.__main__ import DEMO_DIR, main  # noqa: E402
from invoicewatch.watch import decode_text, looks_corporate  # noqa: E402

CORP_OK = "9234567890123"  # 検査用数字の合う法人番号


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def no_network(*a, **k):
    raise AssertionError("通信しようとしました")


class TestPrecheckCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text, name="取引先.csv"):
        p = self.dir / name
        p.write_text(text, encoding="utf-8")
        return str(p)

    def test_list_only_runs_without_public_data_and_network(self):
        with mock.patch.object(socket, "socket", no_network), mock.patch.object(socket, "create_connection", no_network):
            code, out, _ = run([str(ROOT / "examples" / "partners.csv")])
        self.assertEqual(code, 1)  # 直す所がある
        self.assertIn("一覧の点検(公表データなし・通信しない) — 取引先 6件", out)
        self.assertIn("登録の有無はまだ判定していません", out)
        self.assertIn("番号まちがい株式会社 T123: 番号の形", out)

    def test_clean_list_exits_0_and_shows_next_step(self):
        p = str(DEMO_DIR / "取引先.csv")
        code, out, _ = run([p])
        self.assertEqual(code, 0)
        self.assertIn("■ 照らす前に直す所: 0件(ありません)", out)
        self.assertIn("https://www.invoice-kohyo.nta.go.jp/download/index.html", out)
        self.assertIn(f"python -m invoicewatch {p} そのフォルダ --state 見張り.json --text", out)

    def test_sole_proprietor_numbers_are_not_errors(self):
        # 個人事業者の番号は法人番号の検査の対象外。名前で法人と分からない行は「直す所」にしない
        code, out, _ = run([str(DEMO_DIR / "取引先.csv")])
        self.assertEqual(code, 0)
        self.assertIn("法人番号の検査用数字と合わない番号: 2件(個人事業者の番号ならふつうです", out)
        self.assertIn("山田見本(内装) T2000000000001", out)

    def test_corporate_name_with_bad_check_digit_is_a_fix(self):
        p = self.write("名前,登録番号\n載っていない株式会社,T1234567890123\n")
        code, out, _ = run([p])
        self.assertEqual(code, 1)
        self.assertIn("載っていない株式会社 T1234567890123: 法人の番号なのに検査用数字が合わない", out)
        self.assertTrue(looks_corporate("(株)見本"))
        self.assertTrue(looks_corporate("見本商事株式会社"))
        self.assertFalse(looks_corporate("山田見本(内装)"))
        self.assertFalse(looks_corporate("株式会社"))

    def test_blank_number_is_no_number_with_rate(self):
        p = self.write("名前,登録番号,取引日\n鈴木見本(左官),,2026-10-15\n")
        code, out, _ = run([p])
        self.assertEqual(code, 0)
        self.assertIn("■ 登録番号なし(登録のない相手として扱う・一人親方など): 1件", out)
        self.assertIn("鈴木見本(左官): 取引日 2026-10-15 の経過措置 70%", out)

    def test_corporate_number_column_is_planned_not_judged(self):
        p = self.write(f"名前,登録番号,法人番号\n見本商事株式会社,,{CORP_OK}\n")
        code, out, _ = run([p])
        self.assertEqual(code, 0)
        self.assertIn(f"見本商事株式会社: T{CORP_OK} で照らします", out)
        self.assertIn("うち法人番号から作る番号 1件", out)
        self.assertNotIn("公表データにありません", out)  # まだ照らしていないのに「無い」と言わない
        self.assertNotIn("登録番号なし", out)

    def test_same_number_and_excel_damage_and_corp_mismatch(self):
        p = self.write("名前,登録番号,法人番号\n"
                       f"見本商事株式会社,T{CORP_OK},\n"
                       f"見本別会社株式会社,T{CORP_OK},\n"
                       "見本崩れ株式会社,9.23457E+12,\n"
                       f"見本食い違い株式会社,T9111111111111,{CORP_OK}\n")
        code, out, _ = run([p])
        self.assertEqual(code, 1)
        self.assertIn("見本商事株式会社 T9234567890123: 同じ番号が別の名前", out)
        self.assertIn("見本崩れ株式会社 9.23457E+12: Excel で崩れた番号", out)
        self.assertIn("見本食い違い株式会社 T9111111111111: 登録番号と法人番号の食い違い", out)

    def test_options_that_need_public_data_stop(self):
        p = self.write("名前,登録番号\n見本商事株式会社,T9234567890123\n")
        for opt in (["--state", "s.json"], ["--ics", "x.ics"], ["--period", "2026"], ["--log", "l.csv"]):
            code, _, err = run([p] + opt)
            self.assertEqual(code, 2, opt)
            self.assertIn("公表データと照らすときに使います", err)
        self.assertFalse((self.dir / "s.json").exists())

    def test_out_writes_json(self):
        p = self.write("名前,登録番号\n見本商事株式会社,T9234567890123\n番号まちがい株式会社,T123\n")
        out = self.dir / "点検.json"
        code, _, _ = run([p, "--out", str(out)])
        self.assertEqual(code, 1)
        d = json.loads(out.read_text(encoding="utf-8"))
        self.assertTrue(d["precheck"])
        self.assertEqual((d["total"], d["lookup"], d["ok"], len(d["fix"])), (2, 1, 1, 1))
        self.assertEqual(d["fix"][0]["reasons"], ["bad_number"])

    def test_unreadable_file_exits_2(self):
        code, _, err = run([str(self.dir / "ない.csv")])
        self.assertEqual(code, 2)
        self.assertIn("動かせませんでした", err)

    def test_accounting_export_and_xlsx_are_read(self):
        code, out, err = run([str(ROOT / "examples" / "取引先_書き出しの見本.csv")])
        self.assertEqual(code, 0)
        self.assertIn("名前=取引先名・登録番号=インボイス登録番号", err)
        code, out, err = run([str(ROOT / "examples" / "取引先_Excelの見本.xlsx")])
        self.assertEqual(code, 0)
        self.assertIn("取引先 3件", out)


class TestPrecheckAgreesWithFullCheck(unittest.TestCase):
    def test_same_numbers_and_fixes_as_the_real_check(self):
        # 点検で「照らす番号」と数えた番号は、本当の照合で読む番号と同じ。形の誤りは本当の照合でも形の誤り
        partners = load_partners_csv(decode_text((ROOT / "examples" / "partners.csv").read_bytes()))
        pre = precheck_partners(partners, on="2026-11-12")
        self.assertEqual(pre["lookup"], len(partner_numbers(partners)))
        full = check_partners(partners, load_public_records((ROOT / "examples" / "public_records.json").read_bytes()), on="2026-11-12")
        bad = {r["name"] for r in full["results"] if r["status"] == "bad_number"}
        self.assertEqual(bad, {r["name"] for r in pre["fix"] if "bad_number" in r["reasons"]})

    def test_readme_shows_the_command(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("python -m invoicewatch 取引先.csv\n", readme)
        self.assertIn("まず一覧だけで点検(0.3.27", readme)
        # README に載せた結果は、examples/partners.csv で本当に出る行と同じ
        _, out, _ = run([str(ROOT / "examples" / "partners.csv")])
        sec = readme.split("まず一覧だけで点検(0.3.27", 1)[1].split("(`examples/partners.csv` で動かした結果)", 1)[0]
        shown = sec.split("```\n")[3].strip().splitlines()
        self.assertGreater(len(shown), 4)
        for line in shown:
            self.assertIn(line, out.splitlines())


if __name__ == "__main__":
    unittest.main()
