import json
import os
import sqlite3
import sys
import tempfile
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)


class TestLowStockAccuracy(unittest.TestCase):
    def test_daily_burn_rate_uses_date_span_not_invoice_average(self):
        """120 units sold over 30 days (60 invoices x 2 units) must yield burn rate 4.0/day, not 2.0."""
        from backend.data_connector import UniversalDataConnector

        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = os.path.join(tmp_dir, "burn_rate.db")
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE products (product_code TEXT, product_name TEXT, category_name TEXT, branch_name TEXT, quantity INTEGER, min_reorder_level INTEGER)"
            )
            conn.execute(
                "CREATE TABLE sales (invoice_id INTEGER, product_name TEXT, product_code TEXT, quantity INTEGER, sale_date TEXT)"
            )
            conn.execute(
                "INSERT INTO products VALUES ('P-1', 'هودي شتوي', 'ألبسة', 'عمان', 20, 25)"
            )
            # 60 invoices x 2 units each = 120 units over 30 calendar days (Jan 1 .. Jan 30)
            for idx in range(60):
                day = (idx // 2) + 1
                conn.execute(
                    "INSERT INTO sales VALUES (?, 'هودي شتوي', 'P-1', 2, ?)",
                    (idx + 1, f"2026-01-{day:02d}"),
                )
            conn.commit()
            conn.close()

            cfg_path = os.path.join(tmp_dir, "config.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({"source_type": "sqlite", "file_path": db_path}, f)

            dc = UniversalDataConnector(config_path=cfg_path)
            try:
                items = dc.check_low_stock()
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]["daily_burn_rate"], 4.0)
                self.assertEqual(items[0]["estimated_days"], 5.0)
            finally:
                dc.close()

    def test_check_low_stock_does_not_truncate_above_50_items(self):
        """Low stock results must not be silently truncated at LIMIT 50 when 65 items qualify."""
        from backend.data_connector import UniversalDataConnector

        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = os.path.join(tmp_dir, "many_low.db")
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE stock_items (product_name TEXT, category TEXT, stock INTEGER)")
            for i in range(65):
                conn.execute("INSERT INTO stock_items VALUES (?, 'عام', ?)", (f"Item {i}", 2))
            conn.commit()
            conn.close()

            cfg_path = os.path.join(tmp_dir, "config.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({"source_type": "sqlite", "file_path": db_path}, f)

            dc = UniversalDataConnector(config_path=cfg_path)
            try:
                items = dc.check_low_stock()
                self.assertEqual(len(items), 65)
            finally:
                dc.close()

    def test_chat_low_stock_matches_connector_threshold_count(self):
        """Chat 'كشف النواقص' and check_low_stock() must agree on the exact same threshold."""
        from backend.data_connector import UniversalDataConnector
        from backend.ai_engine import StoreAIEngine

        demo_path = os.path.join(ROOT_DIR, "data", "demo_store.xlsx")
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_path = os.path.join(tmp_dir, "config.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({"source_type": "excel", "file_path": demo_path}, f)

            dc = UniversalDataConnector(config_path=cfg_path)
            try:
                ai = StoreAIEngine(dc)
                ai._get_llama = lambda: None

                tab_items = dc.check_low_stock()
                chat_res = ai.process_manager_request("كشف النواقص")

                self.assertEqual(chat_res.get("scenario"), "low_stock")
                self.assertEqual(
                    len(chat_res.get("data", [])),
                    len(tab_items),
                    "Mismatch between chat low_stock count and low-stock tab count",
                )
            finally:
                dc.close()


if __name__ == "__main__":
    unittest.main()
