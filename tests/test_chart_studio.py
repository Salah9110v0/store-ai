import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)


class TestChartStudio(unittest.TestCase):
    def _create_games_db(self, tmp_dir: str):
        db_path = os.path.join(tmp_dir, "games_studio.db")
        conn = sqlite3.connect(db_path)
        conn.execute(
            "CREATE TABLE games (id INTEGER, title TEXT, genre TEXT, platform TEXT, release_date TEXT, price REAL, positive_ratings INTEGER)"
        )
        rows = [
            (1, "Portal 2", "Puzzle", "PC", "2024-04-19", 9.99, 250000),
            (2, "Hades", "Action", "PC", "2024-09-17", 24.99, 180000),
            (3, "Baldur Gate 3", "RPG", "Mac", "2025-08-03", 59.99, 410000),
            (4, "Celeste", "Platformer", "Linux", "2025-01-25", 19.99, 95000),
        ]
        conn.executemany("INSERT INTO games VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        conn.commit()
        conn.close()

        cfg_path = os.path.join(tmp_dir, "config.json")
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump({"source_type": "sqlite", "file_path": db_path}, f)
        return cfg_path

    def test_dynamic_chart_suggestions_no_retail_hallucination_on_games_db(self):
        """Chart suggestions on a non-retail DB must never mention missing retail dimensions."""
        from backend.data_connector import UniversalDataConnector
        from backend.ai_engine import StoreAIEngine

        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_path = self._create_games_db(tmp_dir)
            with patch.dict(os.environ, {"STORE_AI_DATA_DIR": tmp_dir}, clear=False):
                dc = UniversalDataConnector(config_path=cfg_path)
                try:
                    ai = StoreAIEngine(dc)
                    ai._get_llama = lambda: None
                    suggestions = ai.get_dynamic_chart_suggestions()
                    self.assertGreaterEqual(len(suggestions), 3)
                    joined = " | ".join(suggestions)
                    self.assertNotIn("الفروع", joined)
                    self.assertNotIn("طرق الدفع", joined)
                    self.assertNotIn("الدفع", joined)
                    self.assertTrue(
                        any(k in joined for k in ["genre", "platform", "title", "price", "positive_ratings", "النوع", "المنصة", "التقييم", "السعر"]),
                        f"Suggestions should reference real games columns: {suggestions}",
                    )
                finally:
                    dc.close()

    def test_dynamic_chart_suggestions_llm_filters_hallucinated_dimensions(self):
        """LLM-generated chart suggestions referencing missing columns like branches must be filtered out."""
        from backend.data_connector import UniversalDataConnector
        from backend.ai_engine import StoreAIEngine

        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_path = self._create_games_db(tmp_dir)
            with patch.dict(os.environ, {"STORE_AI_DATA_DIR": tmp_dir}, clear=False):
                dc = UniversalDataConnector(config_path=cfg_path)
                try:
                    ai = StoreAIEngine(dc)
                    ai._get_llama = lambda: object()
                    ai._safe_chat_completion = lambda llama, **kwargs: {
                        "choices": [{
                            "message": {
                                "content": json.dumps([
                                    "مقارنة مبيعات الفروع الرئيسية",
                                    "توزيع طرق الدفع (كاش مقابل بطاقة)",
                                    "مقارنة متوسط السعر (price) حسب النوع (genre)",
                                    "أعلى الألعاب في التقييمات الإيجابية (positive_ratings)",
                                    "توزيع الألعاب حسب منصة التشغيل (platform)"
                                ], ensure_ascii=False)
                            }
                        }]
                    }
                    suggestions = ai.get_dynamic_chart_suggestions()
                    joined = " | ".join(suggestions)
                    self.assertNotIn("الفروع", joined)
                    self.assertNotIn("طرق الدفع", joined)
                    self.assertTrue(any(k in joined for k in ("genre", "platform", "positive_ratings", "النوع", "المنصة", "السعر")))
                finally:
                    dc.close()

    def test_generate_custom_chart_followups_grounded_in_games_schema(self):
        """generate_custom_chart follow-up suggestions must reflect real columns, never retail-only text."""
        from backend.data_connector import UniversalDataConnector
        from backend.ai_engine import StoreAIEngine

        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_path = self._create_games_db(tmp_dir)
            with patch.dict(os.environ, {"STORE_AI_DATA_DIR": tmp_dir}, clear=False):
                dc = UniversalDataConnector(config_path=cfg_path)
                try:
                    ai = StoreAIEngine(dc)
                    ai._get_llama = lambda: None
                    res = ai.generate_custom_chart("توزيع الألعاب حسب تصنيف genre")
                    self.assertTrue(res.get("success"), res.get("error"))
                    self.assertGreater(len(res.get("labels", [])), 0)
                    joined_followups = " | ".join(res.get("suggested_charts", []))
                    self.assertNotIn("الفروع", joined_followups)
                    self.assertNotIn("طرق الدفع", joined_followups)
                    self.assertNotIn("مبيعات الأقسام", joined_followups)
                finally:
                    dc.close()

    def test_get_charts_data_adapts_to_non_retail_schema(self):
        """Overview charts (timeline, top entities, category breakdown) must populate on non-retail schemas."""
        from backend.api_bridge import StoreAPIBridge
        from backend.data_connector import UniversalDataConnector
        from backend.ai_engine import StoreAIEngine

        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_path = self._create_games_db(tmp_dir)
            with patch.dict(os.environ, {"STORE_AI_DATA_DIR": tmp_dir}, clear=False):
                dc = UniversalDataConnector(config_path=cfg_path)
                try:
                    bridge = StoreAPIBridge.__new__(StoreAPIBridge)
                    bridge._window = None
                    bridge.dc = dc
                    bridge.ai = StoreAIEngine(dc)
                    bridge.ai._get_llama = lambda: None

                    charts = bridge.get_charts_data()
                    self.assertGreater(len(charts["sales_trend"]["labels"]), 0, "Timeline chart empty on games DB")
                    self.assertGreater(len(charts["top_products"]["labels"]), 0, "Top entities chart empty on games DB (title column missed)")
                    self.assertGreater(len(charts["categories"]["labels"]), 0, "Categories chart empty on games DB (genre column missed)")
                finally:
                    dc.close()


if __name__ == "__main__":
    unittest.main()
