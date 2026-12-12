import sys
import os
import unittest

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestWebviewIntegration(unittest.TestCase):
    def setUp(self):
        self.root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def test_web_assets_exist(self):
        assets = [
            os.path.join(self.root_dir, "web_ui", "index.html"),
            os.path.join(self.root_dir, "web_ui", "css", "style.css"),
            os.path.join(self.root_dir, "web_ui", "js", "app.js"),
            os.path.join(self.root_dir, "web_ui", "js", "vendor", "chart.umd.min.js"),
            os.path.join(self.root_dir, "web_ui", "assets", "app_icon.png"),
        ]
        for path in assets:
            self.assertTrue(os.path.exists(path), f"Missing web asset: {path}")
            self.assertGreater(os.path.getsize(path), 0, f"Empty asset: {path}")

    def test_pywebview_import_and_bridge_attachment(self):
        import webview
        from backend.api_bridge import StoreAPIBridge

        bridge = StoreAPIBridge()
        self.assertIsNotNone(bridge.get_kpis())
        self.assertIsNotNone(bridge.get_active_source())
        self.assertIsNotNone(bridge.get_ai_status())


if __name__ == "__main__":
    unittest.main()
