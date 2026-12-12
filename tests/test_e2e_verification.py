import os
import sys
import unittest
from unittest.mock import patch

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.api_bridge import StoreAPIBridge


class TestE2EVerification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = StoreAPIBridge()

    def test_01_top_selling_query_fashion_store(self):
        """التحقق من أن استفسار 'شو افضل صنف بالبيع' يرجع بيانات حقيقية ومصنفة بدقة"""
        res = self.bridge.ask_ai("شو افضل صنف بالبيع")
        self.assertEqual(res.get("scenario"), "top_selling")
        self.assertGreater(len(res.get("data", [])), 0)
        self.assertGreater(len(res.get("table_rows", [])), 0)

        top_item = res["data"][0]
        self.assertIn("product_name", top_item)
        self.assertIn("total_units_sold", top_item)
        self.assertGreater(top_item["total_units_sold"], 0)

    def test_02_session_lifecycle(self):
        """التحقق من دورة حياة جلسات المحادثة وحفظ السجلات"""
        sess = self.bridge.new_session()
        sess_id = sess["id"]

        self.bridge.ask_ai("شو المتوفر حاليا", sess_id)

        updated = self.bridge.switch_session(sess_id)
        self.assertEqual(len(updated["messages"]), 2)
        self.assertEqual(updated["messages"][0]["sender"], "user")
        self.assertEqual(updated["messages"][1]["sender"], "ai")

    def test_03_export_excel(self):
        """التحقق من وظيفة تصدير التقارير إلى Excel"""
        headers = ["المنتج", "الكمية", "السعر"]
        rows = [
            ["هودي رجالي", 15, "24.00 د.أ"],
            ["بنطلون جينز", 8, "35.00 د.أ"],
        ]
        with patch("os.startfile", create=True):
            res = self.bridge.export_excel("فحص_التصدير_الآلي", headers, rows)
        self.assertTrue(res.get("success"), f"Export failed: {res.get('error')}")
        file_path = res.get("file_path", "")
        self.assertTrue(os.path.exists(file_path), f"File not found at {file_path}")
        try:
            os.remove(file_path)
        except OSError:
            pass

    def test_04_kpis_and_charts(self):
        """التحقق من حساب المؤشرات والرسوم البيانية"""
        kpis = self.bridge.get_kpis()
        self.assertNotEqual(kpis["total_revenue"], "0.00 د.أ")

        charts = self.bridge.get_charts_data()
        self.assertGreater(len(charts["top_products"]["labels"]), 0)
        self.assertGreater(len(charts["top_products"]["data"]), 0)


if __name__ == "__main__":
    unittest.main()
