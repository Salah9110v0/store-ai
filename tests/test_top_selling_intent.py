import sys
import os
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(ROOT_DIR)

from backend.data_connector import UniversalDataConnector
from backend.ai_engine import StoreAIEngine


class TestTopSellingIntent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = UniversalDataConnector()
        demo_path = os.path.join(ROOT_DIR, "data", "demo_store.xlsx")
        if os.path.exists(demo_path):
            cls.db.load_tabular_file_into_sql(demo_path, "excel")
            cls.db.refresh_schema()
        cls.ai = StoreAIEngine(cls.db)

    def test_intent_detection_afdal_sanf(self):
        prompts = [
            "شو افضل صنف بالبيع",
            "شو أفضل صنف بالبيع",
            "افضل صنف بالمبيعات",
            "أفضل صنف انباع",
            "احسن صنف بعناه",
            "اكثر صنف بعناه",
            "افضل المنتجات مبيعا",
        ]
        for p in prompts:
            intent = self.ai.analyze_arabic_intent(p)
            self.assertTrue(
                intent["is_top_selling"],
                f"Failed for prompt: '{p}'. Intent: {intent}",
            )
            self.assertNotIn(
                "افضل",
                intent.get("product_keywords", []),
                f"'افضل' wrongly included in product_keywords for '{p}'",
            )
            self.assertNotIn(
                "بالبيع",
                intent.get("product_keywords", []),
                f"'بالبيع' wrongly included in product_keywords for '{p}'",
            )

    def test_sql_generation_and_execution(self):
        res = self.ai.process_manager_request("شو افضل صنف بالبيع")
        self.assertEqual(res.get("scenario"), "top_selling")
        self.assertIsNotNone(res.get("sql"))
        self.assertGreater(
            len(res.get("data", [])), 0, "Top selling query should return at least 1 record"
        )
        first_row = res["data"][0]
        self.assertIn("product_name", first_row)
        self.assertIn("total_units_sold", first_row)
        self.assertGreater(first_row["total_units_sold"], 0)


if __name__ == "__main__":
    unittest.main()
