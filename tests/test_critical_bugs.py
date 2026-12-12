import os
import re
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)


class TestCriticalBugs(unittest.TestCase):
    def setUp(self):
        self.app_js_path = os.path.join(ROOT_DIR, "web_ui", "js", "app.js")
        self.index_html_path = os.path.join(ROOT_DIR, "web_ui", "index.html")
        with open(self.app_js_path, "r", encoding="utf-8") as f:
            self.app_js = f.read()
        with open(self.index_html_path, "r", encoding="utf-8") as f:
            self.index_html = f.read()

    def test_no_undefined_submitChat_call_in_app_js(self):
        """renderQuickSuggestions must invoke handleSendMessage(), not undefined submitChat()."""
        self.assertNotIn("submitChat(", self.app_js)
        m = re.search(r"function renderQuickSuggestions\b[\s\S]*?\n  \}", self.app_js)
        self.assertIsNotNone(m, "renderQuickSuggestions function not found")
        self.assertIn("handleSendMessage()", m.group(0))

    def test_all_referenced_svg_icons_are_defined_in_html(self):
        """Every <use href="#icon-..."> must match a defined <symbol id="icon-...">."""
        used = set(re.findall(r'href="#(icon-[a-zA-Z0-9_-]+)"', self.index_html + "\n" + self.app_js))
        defined = set(re.findall(r'<symbol\s+[^>]*id="(icon-[a-zA-Z0-9_-]+)"', self.index_html))
        missing = sorted(used - defined)
        self.assertEqual(missing, [], f"Missing SVG <symbol> definitions: {missing}")

    def test_low_stock_urgency_threshold_order(self):
        """estDays > 7 purple tier must be reachable (checked before estDays > 3)."""
        m = re.search(
            r"let urgencyStyle =[\s\S]*?else if \(!isOut && estDays > \d+\)\s*\{[\s\S]*?\}",
            self.app_js,
        )
        self.assertIsNotNone(m, "Urgency threshold block not found in renderLowStockTable")
        block = m.group(0)
        node_script = (
            "function evalStyle(isOut, estDays) {\n"
            + block
            + "\nreturn urgencyStyle;\n}\n"
            "console.log(JSON.stringify({\n"
            "  out: evalStyle(true, 10),\n"
            "  urgent: evalStyle(false, 2),\n"
            "  mid: evalStyle(false, 5),\n"
            "  safe: evalStyle(false, 10)\n"
            "}));\n"
        )
        proc = subprocess.run(
            ["node", "-e", node_script],
            capture_output=True,
            text=True,
            check=True,
        )
        import json
        res = json.loads(proc.stdout.strip())
        self.assertIn("#ff453a", res["out"])
        self.assertIn("#ff453a", res["urgent"])
        self.assertIn("#ff9f0a", res["mid"])
        self.assertIn("#af52de", res["safe"])

    def test_filter_low_stock_matches_code_category_and_branch(self):
        """filterLowStock must match product_code, code, sku, category_name, and branch_name."""
        m = re.search(r"function filterLowStock\(query\)\s*\{[\s\S]*?\n  \}", self.app_js)
        self.assertIsNotNone(m, "filterLowStock function not found")
        fn_body = m.group(0)
        node_script = (
            "let rendered = [];\n"
            "const currentLowStockData = [\n"
            "  {product_name: 'جاكيت شتوي', product_code: 'SKU-909', category_name: 'ألبسة', branch_name: 'فرع العقبة'},\n"
            "  {product_name: 'حذاء رياضي', product_code: 'SKU-111', category_name: 'أحذية', branch_name: 'فرع إربد'}\n"
            "];\n"
            "function renderLowStockTable(items) { rendered = items; }\n"
            + fn_body
            + "\nfilterLowStock('sku-909'); const byCode = rendered.length;"
            + "\nfilterLowStock('العقبة'); const byBranch = rendered.length;"
            + "\nfilterLowStock('ألبسة'); const byCategoryName = rendered.length;"
            + "\nconsole.log(JSON.stringify({byCode, byBranch, byCategoryName}));"
        )
        proc = subprocess.run(
            ["node", "-e", node_script],
            capture_output=True,
            text=True,
            check=True,
        )
        import json
        res = json.loads(proc.stdout.strip())
        self.assertEqual(res, {"byCode": 1, "byBranch": 1, "byCategoryName": 1})

    def test_main_py_handles_missing_gui_app_without_crash(self):
        """main.py must not crash with ModuleNotFoundError on --legacy or WebView failure."""
        import main

        with patch.object(sys, "argv", ["main.py", "--legacy"]), \
             patch("main.ensure_ai_engine"), \
             patch("tkinter.messagebox.showerror") as mock_err, \
             patch("tkinter.Tk") as mock_tk:
            main.main()
            self.assertTrue(mock_err.called)

        with patch.object(sys, "argv", ["main.py"]), \
             patch("main.ensure_ai_engine"), \
             patch("webview.create_window", side_effect=RuntimeError("WebView2 missing")), \
             patch("tkinter.messagebox.showerror") as mock_err2, \
             patch("tkinter.Tk") as mock_tk2:
            main.main()
            self.assertTrue(mock_err2.called)

    def test_utf8_stream_helper_prevents_cp1252_charmap_crash(self):
        """configure_utf8_streams must prevent Windows cp1252 charmap UnicodeEncodeError on Arabic prints."""
        import io
        from backend.app_paths import configure_utf8_streams

        raw_out = io.BytesIO()
        raw_err = io.BytesIO()
        cp_out = io.TextIOWrapper(raw_out, encoding="cp1252")
        cp_err = io.TextIOWrapper(raw_err, encoding="cp1252")

        with patch.object(sys, "stdout", cp_out), patch.object(sys, "stderr", cp_err):
            configure_utf8_streams()
            sys.stdout.write("[StoreAI] خطأ أو جاري تحميل النموذج 🚀\n")
            sys.stderr.write("[StoreAI] تم التحقق بنجاح ✅\n")
            sys.stdout.flush()
            sys.stderr.flush()

        self.assertIn("خطأ", raw_out.getvalue().decode("utf-8"))
        self.assertIn("تم التحقق", raw_err.getvalue().decode("utf-8"))

        # Simulate PyInstaller windowed mode (console=False) where sys.stdout/stderr start as None
        with patch.object(sys, "stdout", None), patch.object(sys, "stderr", None):
            configure_utf8_streams()
            self.assertIsNotNone(sys.stdout)
            self.assertIsNotNone(sys.stderr)
            self.assertEqual(getattr(sys.stdout, "encoding", "").lower(), "utf-8")
            self.assertEqual(getattr(sys.stderr, "encoding", "").lower(), "utf-8")
            sys.stdout.write("[StoreAI] جاري تحميل النموذج وخطأ\n")
            sys.stderr.write("[StoreAI] خطأ تجريبي\n")


if __name__ == "__main__":
    unittest.main()
