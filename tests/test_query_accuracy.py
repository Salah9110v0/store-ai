# -*- coding: utf-8 -*-
import os
import sys
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)

from backend.data_connector import UniversalDataConnector
from backend.ai_engine import StoreAIEngine


class TestQueryAccuracy(unittest.TestCase):
    def test_fashion_store_excel_queries(self):
        excel_path = os.path.join(ROOT_DIR, "data", "fashion_store.xlsx")
        self.assertTrue(os.path.exists(excel_path), f"Missing dataset: {excel_path}")

        db_fashion = UniversalDataConnector()
        db_fashion.load_tabular_file_into_sql(excel_path, "excel")
        db_fashion.refresh_schema()

        ai_fashion = StoreAIEngine(db_fashion)
        ai_fashion._get_llama = lambda: None

        fashion_tests = [
            ("تحليل متوسط اسعار المنتجات بحسب الاقسام والتصنيفات", "category_analysis", True),
            ("شو افضل صنف بالبيع", "top_selling", True),
            ("طرق الدفع المستخدمة", "payment_analysis", True),
            ("مبيعات الفروع ومقارنتها", "branch_sales", True),
            ("كشف النواقص", "low_stock", True),
            ("تقرير جرد شامل", "full_inventory", True),
            ("اغلى المنتجات في المتجر", "price_extremes", True),
            ("ارخص المنتجات", "price_extremes", True),
            ("توزيع المخزون حسب الاقسام", "category_analysis", True),
            ("ارباح ومبيعات كل قسم", "category_sales", True),
            ("اعلى المنتجات في هامش الربح", "profit_analysis", True),
        ]

        failures = []
        for q, expected_sc, must_have_rows in fashion_tests:
            res = ai_fashion.process_manager_request(q)
            sc = res["scenario"]
            rows_cnt = res["row_count"]
            if sc != expected_sc or (must_have_rows and rows_cnt <= 0):
                failures.append(f"'{q}': got scenario={sc} (expected {expected_sc}), rows={rows_cnt}")

        self.assertEqual(failures, [], f"Fashion store failures: {failures}")

    def test_pc_store_sqlite_queries(self):
        pc_db_path = os.path.join(ROOT_DIR, "data", "pc_store.db")
        self.assertTrue(os.path.exists(pc_db_path), f"Missing dataset: {pc_db_path}")

        db_pc = UniversalDataConnector()
        db_pc.config["source_type"] = "sqlite"
        db_pc.config["file_path"] = pc_db_path
        db_pc.connect()

        ai_pc = StoreAIEngine(db_pc)
        ai_pc._get_llama = lambda: None

        pc_tests = [
            ("تحليل متوسط اسعار المنتجات بحسب الاقسام والتصنيفات", "category_analysis", True),
            ("شو افضل صنف بالبيع", "top_selling", True),
            ("طرق الدفع المستخدمة", "payment_analysis", True),
            ("مبيعات الفروع ومقارنتها", "branch_sales", True),
            ("كشف النواقص", "low_stock", True),
            ("تقرير جرد شامل", "full_inventory", True),
            ("اغلى المنتجات في المتجر", "price_extremes", True),
            ("ارخص المنتجات", "price_extremes", True),
            ("ارباح ومبيعات كل قسم", "category_sales", True),
            ("اعلى المنتجات في هامش الربح", "profit_analysis", True),
        ]

        failures = []
        for q, expected_sc, must_have_rows in pc_tests:
            res = ai_pc.process_manager_request(q)
            sc = res["scenario"]
            rows_cnt = res["row_count"]
            if sc != expected_sc or (must_have_rows and rows_cnt <= 0):
                failures.append(f"'{q}': got scenario={sc} (expected {expected_sc}), rows={rows_cnt}")

        self.assertEqual(failures, [], f"PC store failures: {failures}")


if __name__ == "__main__":
    unittest.main()
