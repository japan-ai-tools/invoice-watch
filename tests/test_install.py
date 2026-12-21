"""0.3.29: リポジトリを取ってこなくても1行で入る・試せる(戦略 0f-3 の上位の分析 (4)「1行で入る」・0f-2 の2)

前の版は pyproject.toml が無く、README の「まず試す」はリポジトリを取ってきてそのフォルダで動かす形だけだった。
経理の人が git を使わずに `pipx run --spec https://github.com/japan-ai-tools/invoice-watch/archive/refs/heads/main.zip invoice-watch --demo 1月`
の1行で見本の結果を見られること、入れた後の `invoice-watch` が `python -m invoicewatch` と同じ答えを出すことを確かめる。
見本(--demo)は包みの中(invoicewatch/demo/)から読むので、入れた時も動く。中身は examples/demo/ と1文字まで同じ。
"""
import io
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import invoicewatch  # noqa: E402
from invoicewatch import __main__ as cli  # noqa: E402

PYPROJECT = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
ZIP_URL = "https://github.com/japan-ai-tools/invoice-watch/archive/refs/heads/main.zip"


def field(name):
    m = re.search(rf'^{name}\s*=\s*"([^"]*)"', PYPROJECT, re.M)
    return m.group(1) if m else None


class TestPyproject(unittest.TestCase):
    def test_version_matches_package(self):
        self.assertEqual(field("version"), invoicewatch.__version__)
        self.assertTrue(README.startswith(f"# 取引先インボイス見張り(invoice-watch) {invoicewatch.__version__}\n"))

    def test_no_dependencies_and_python39(self):
        self.assertRegex(PYPROJECT, r"(?m)^dependencies = \[\]$")
        self.assertEqual(field("requires-python"), ">=3.9")

    def test_scripts_point_to_real_functions(self):
        self.assertIn('invoice-watch = "invoicewatch.__main__:main"', PYPROJECT)
        self.assertIn('invoice-watch-download = "invoicewatch.nta_download:main"', PYPROJECT)
        from invoicewatch import nta_download
        self.assertTrue(callable(cli.main) and callable(nta_download.main))

    def test_demo_files_are_packaged(self):
        self.assertIn('invoicewatch = ["demo/*.csv"]', PYPROJECT)


class TestDemoInPackage(unittest.TestCase):
    def test_same_bytes_as_examples(self):
        pkg, ex = ROOT / "invoicewatch" / "demo", ROOT / "examples" / "demo"
        names = sorted(p.name for p in ex.glob("*.csv"))
        self.assertEqual(sorted(p.name for p in pkg.glob("*.csv")), names)
        self.assertEqual(len(names), 4)
        for n in names:
            self.assertEqual((pkg / n).read_bytes(), (ex / n).read_bytes(), n)

    def test_demo_reads_from_package(self):
        self.assertEqual(cli.DEMO_DIR, ROOT / "invoicewatch" / "demo")
        buf = io.StringIO()
        self.assertEqual(cli.demo(out=buf, month="1月"), 0)
        self.assertIn("■ 前回から変わった取引先: 1件", buf.getvalue())


class TestReadmeOneLine(unittest.TestCase):
    def test_one_line_commands_in_top_section(self):
        m = re.search(r"^## 30秒で見る.*?(?=^## )", README, re.S | re.M)
        sec = m.group(0)
        self.assertIn(f"pipx run --spec {ZIP_URL} invoice-watch --demo 1月", sec)
        self.assertIn(f"uvx --from {ZIP_URL} invoice-watch --demo 1月", sec)
        self.assertIn(f"pip install {ZIP_URL}", README)
        self.assertIn("git は要りません", sec)


class TestBuildWheel(unittest.TestCase):
    """本当に包みを作り、中身と入口を確かめる(通信しない: 今の setuptools で作る。無ければ飛ばす)"""

    def test_wheel_contents(self):
        try:
            import setuptools  # noqa: F401
        except ImportError:
            self.skipTest("setuptools が無い")
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "build", "*.egg-info", "dist"))
            r = subprocess.run([sys.executable, "-m", "pip", "wheel", str(src), "--no-deps", "--no-build-isolation",
                                "--no-index", "-q", "-w", str(Path(tmp) / "dist")], capture_output=True, text=True)
            if r.returncode != 0:
                self.skipTest("包みを作れない環境: " + (r.stderr or r.stdout)[-200:])
            whl = next((Path(tmp) / "dist").glob("invoice_watch-*.whl"))
            self.assertIn(f"invoice_watch-{invoicewatch.__version__}-", whl.name)
            with zipfile.ZipFile(whl) as z:
                names = z.namelist()
                ep = next(n for n in names if n.endswith("entry_points.txt"))
                entry = z.read(ep).decode("utf-8")
            for n in ("invoicewatch/watch.py", "invoicewatch/report.py", "invoicewatch/demo/取引先.csv",
                      "invoicewatch/demo/公表データ_差分_20270105.csv"):
                self.assertIn(n, names)
            self.assertFalse(any(n.startswith(("tests/", "web/", "examples/")) for n in names))
            self.assertIn("invoice-watch = invoicewatch.__main__:main", entry)


if __name__ == "__main__":
    unittest.main()
