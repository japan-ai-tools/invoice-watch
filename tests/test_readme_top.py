"""README の一番上の「30秒で見る」(2026-12-20・戦略 0f-3 の2 (a))

初めての人が README を開いて30秒で結果が見えること。載せた結果が本物の --demo 1月 と同じこと、
画面の画像が本物の PNG で、1枚のページ(web/)には入れていないことを確かめる。
"""
import io
import re
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from invoicewatch.__main__ import demo  # noqa: E402

README = (ROOT / "README.md").read_text(encoding="utf-8")
IMAGE = ROOT / "docs" / "sample-january.png"


def top_section():
    m = re.search(r"^## 30秒で見る.*?(?=^## )", README, re.S | re.M)
    return m.group(0) if m else ""


class TestReadmeTop(unittest.TestCase):
    def test_section_is_first(self):
        heads = re.findall(r"^## .*$", README, re.M)
        self.assertTrue(heads and heads[0].startswith("## 30秒で見る"), heads[:3])
        self.assertLess(README.index("## 30秒で見る"), README.index("## In English"))
        self.assertLess(README[: README.index("## 30秒で見る")].count("\n"), 12)

    def test_block_matches_real_demo(self):
        sec = top_section()
        block = re.search(r"```\n(.*?)```", sec, re.S).group(1).strip("\n").splitlines()
        buf = io.StringIO()
        demo(out=buf, month="1月")
        out = buf.getvalue().splitlines()
        self.assertGreaterEqual(len(block), 2)
        i = out.index(block[0])
        self.assertEqual(out[i:i + len(block)], block)
        # 変わった取引先は1件だけ・取引先でない事業者は出ない
        self.assertIn("■ 前回から変わった取引先: 1件", block[0])
        self.assertEqual(sum(1 for line in block if line.startswith("  - ")), 1)

    def test_commands_and_web_button_exist(self):
        sec = top_section()
        self.assertIn("python -m invoicewatch --demo 1月", sec)
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn("1月の朝の見本(すぐ結果)", sec)
        self.assertIn(">1月の朝の見本(すぐ結果)</button>", html)

    def test_core_words(self):
        sec = top_section()
        for w in ("あなたの取引先の一覧のうち変わった所だけ", "個人事業者", "通信しない"):
            self.assertIn(w, sec)

    def test_image_is_real_png_and_not_in_page(self):
        self.assertIn("](docs/sample-january.png)", top_section())
        data = IMAGE.read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(data[12:16], b"IHDR")
        w, h = struct.unpack(">II", data[16:24])
        self.assertTrue(300 <= w <= 1600 and 300 <= h <= 2400, (w, h))
        self.assertLess(len(data), 300_000)
        for f in (ROOT / "web").iterdir():
            if f.suffix in (".html", ".js"):
                self.assertNotIn("sample-january", f.read_text(encoding="utf-8"), f.name)


if __name__ == "__main__":
    unittest.main()
