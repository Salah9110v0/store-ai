import sys
import os
import unittest

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.api_bridge import StoreAPIBridge


class TestStoreAPIBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = StoreAPIBridge()

    def test_get_kpis(self):
        kpis = self.bridge.get_kpis()
        self.assertIn("total_revenue", kpis)
        self.assertIn("total_invoices", kpis)
        self.assertIn("total_stock", kpis)
        self.assertIn("low_stock_count", kpis)

    def test_get_active_source(self):
        source = self.bridge.get_active_source()
        self.assertIn("source_type", source)
        self.assertIn("file_path", source)
        self.assertIn("display_name", source)

    def test_get_ai_status(self):
        status = self.bridge.get_ai_status()
        self.assertIn("text", status)
        self.assertIn("color", status)

    def test_ask_ai_and_sessions(self):
        sess = self.bridge.new_session()
        sess_id = sess["id"]

        res = self.bridge.ask_ai("شو افضل صنف بالبيع", sess_id)
        self.assertIn("title", res)
        self.assertEqual(res.get("scenario"), "top_selling")
        self.assertGreater(len(res.get("table_rows", [])), 0)

        updated_sess = self.bridge.switch_session(sess_id)
        self.assertGreaterEqual(len(updated_sess["messages"]), 2)

    def test_get_charts_data(self):
        charts = self.bridge.get_charts_data()
        self.assertIn("sales_trend", charts)
        self.assertIn("top_products", charts)
        self.assertIn("categories", charts)

    def test_get_low_stock(self):
        low = self.bridge.get_low_stock()
        self.assertIn("items", low)
        self.assertIn("count", low)

    def test_get_explorer_tables_and_data(self):
        tables = self.bridge.get_explorer_tables()
        self.assertIsInstance(tables, list)
        self.assertGreater(len(tables), 0)

        first_table = tables[0]
        data = self.bridge.get_table_data(first_table)
        self.assertIn("columns", data)
        self.assertIn("rows", data)


if __name__ == "__main__":
    unittest.main()
