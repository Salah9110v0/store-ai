import importlib
import os
import sys
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)


class TestModularArchitecture(unittest.TestCase):
    def test_ai_submodules_import_independently_and_expose_classes(self):
        expected = {
            "backend.ai.llm_runtime": "LLMRuntime",
            "backend.ai.intent_analyzer": "IntentAnalyzer",
            "backend.ai.schema_profiler": "SchemaProfiler",
            "backend.ai.sql_builder": "SQLBuilder",
            "backend.ai.chart_advisor": "ChartAdvisor",
            "backend.ai.report_formatter": "ReportFormatter",
        }
        for mod_name, cls_name in expected.items():
            mod = importlib.import_module(mod_name)
            self.assertTrue(hasattr(mod, cls_name), f"{mod_name} missing class {cls_name}")

    def test_facade_is_thin_and_preserves_backward_compatible_api(self):
        facade_path = os.path.join(ROOT_DIR, "backend", "ai_engine.py")
        with open(facade_path, "r", encoding="utf-8") as f:
            line_count = len(f.readlines())
        self.assertLess(line_count, 350, f"backend/ai_engine.py should be a thin facade (<350 lines), got {line_count}")

        from backend.ai_engine import StoreAIEngine, normalize_arabic
        self.assertTrue(callable(normalize_arabic))
        for method_name in [
            "reload_config",
            "get_ai_status",
            "_get_llama",
            "_safe_chat_completion",
            "_sanitize_sql_for_execution",
            "profile_database",
            "detect_currency_symbol",
            "analyze_arabic_intent",
            "extract_and_update_entities",
            "resolve_context_prompt",
            "generate_sql_with_llm",
            "retry_sql_with_llm",
            "generate_smart_sql",
            "rule_based_query_router",
            "process_manager_request",
            "generate_custom_chart",
            "get_dynamic_chart_suggestions",
        ]:
            self.assertTrue(hasattr(StoreAIEngine, method_name), f"StoreAIEngine missing facade method: {method_name}")

    def test_unused_legacy_database_py_is_removed(self):
        legacy_db = os.path.join(ROOT_DIR, "backend", "database.py")
        self.assertFalse(os.path.exists(legacy_db), "Unused legacy backend/database.py must be removed")


if __name__ == "__main__":
    unittest.main()
