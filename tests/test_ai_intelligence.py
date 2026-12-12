import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)


class TestAIIntelligence(unittest.TestCase):
    def test_profile_cache_invalidates_on_cloud_db_change(self):
        """Switching cloud DB names with empty file_path must invalidate data_profile.json cache."""
        from backend.ai_engine import StoreAIEngine

        with tempfile.TemporaryDirectory() as tmp_data:
            with patch.dict(os.environ, {"STORE_AI_DATA_DIR": tmp_data}, clear=False):
                fake_dc = MagicMock()
                fake_dc.config = {
                    "source_type": "sqlserver",
                    "file_path": "",
                    "cloud_config": {"db_type": "sqlserver", "host": "localhost", "database": "DB_Alpha"},
                }
                fake_dc.engine = None
                fake_dc.get_discovered_tables.return_value = [
                    {
                        "name": "orders",
                        "row_count": 10,
                        "columns": ["order_id", "amount"],
                        "column_types": {"order_id": "INTEGER", "amount": "REAL"},
                        "sample_rows": [{"order_id": 1, "amount": 50.0}],
                    }
                ]
                fake_dc.execute_query.return_value = (["val"], [{"val": 10}], "")

                ai = StoreAIEngine(fake_dc)
                ai._get_llama = lambda: None
                prof1 = ai.profile_database(force_refresh=False)
                self.assertIn("orders", prof1["suggested_questions"][0] + json.dumps(prof1, ensure_ascii=False))

                # Switch database to DB_Beta without changing file_path or mtime
                fake_dc.config = {
                    "source_type": "sqlserver",
                    "file_path": "",
                    "cloud_config": {"db_type": "sqlserver", "host": "localhost", "database": "DB_Beta"},
                }
                fake_dc.get_discovered_tables.return_value = [
                    {
                        "name": "patients",
                        "row_count": 42,
                        "columns": ["patient_id", "fee_usd"],
                        "column_types": {"patient_id": "INTEGER", "fee_usd": "REAL"},
                        "sample_rows": [{"patient_id": 1, "fee_usd": 120.0}],
                    }
                ]
                fake_dc.execute_query.return_value = (["val"], [{"val": 42}], "")

                prof2 = ai.profile_database(force_refresh=False)
                self.assertIn("patients", json.dumps(prof2, ensure_ascii=False))
                self.assertNotEqual(prof1.get("source_signature"), prof2.get("source_signature"))

    def test_profile_rejects_hallucinated_zero_kpi_and_duplicates(self):
        """Profiler must reject duplicate KPI queries and 0-value hallucinated WHERE filters."""
        from backend.data_connector import UniversalDataConnector
        from backend.ai_engine import StoreAIEngine

        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = os.path.join(tmp_dir, "retail.db")
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE sales (code TEXT, qty INTEGER, total REAL, payment_method TEXT)")
            conn.execute("INSERT INTO sales VALUES ('A1', 5, 100.0, 'بطاقة')")
            conn.execute("INSERT INTO sales VALUES ('A2', 3, 60.0, 'نقدي')")
            conn.commit()
            conn.close()

            cfg_path = os.path.join(tmp_dir, "config.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({"source_type": "sqlite", "file_path": db_path}, f)

            with patch.dict(os.environ, {"STORE_AI_DATA_DIR": tmp_dir}, clear=False):
                dc = UniversalDataConnector(config_path=cfg_path)
                try:
                    ai = StoreAIEngine(dc)
                    ai._get_llama = lambda: object()
                    bad_llm_json = json.dumps(
                        {
                            "system_title": "نظام اختبار",
                            "system_subtitle": "Test",
                            "kpis": [
                                {"title": "إجمالي العمليات", "sql": "SELECT COUNT(*) FROM [sales]", "unit": "عملية", "icon": "icon-stock"},
                                {"title": "إجمالي المبيعات", "sql": "SELECT ROUND(SUM([total]), 2) FROM [sales]", "unit": "", "icon": "icon-revenue"},
                                {"title": "تكرار الكود", "sql": "SELECT COUNT([code]) FROM [sales]", "unit": "قطعة", "icon": "icon-chart"},
                                {"title": "دفع مخترع", "sql": "SELECT COUNT(*) FROM [sales] WHERE [payment_method] = 'كامل'", "unit": "عملية", "icon": "icon-alert"},
                            ],
                            "suggested_questions": ["س1", "س2", "س3", "س4", "س5", "س6"],
                        },
                        ensure_ascii=False,
                    )
                    ai._safe_chat_completion = lambda llama, **kwargs: {
                        "choices": [{"message": {"content": bad_llm_json}}]
                    }

                    prof = ai.profile_database(force_refresh=True)
                    sqls = [c["sql"] for c in prof["kpi_cards"]]
                    self.assertFalse(any("WHERE [payment_method] = 'كامل'" in s for s in sqls), f"Failed to reject hallucinated 0 WHERE KPI: {sqls}")
                    self.assertFalse(any("COUNT([code])" in s for s in sqls), f"Failed to reject duplicate COUNT KPI: {sqls}")
                finally:
                    dc.close()

    def test_currency_detection_no_jod_on_steam_or_usd(self):
        """USD / Steam datasets must never have 'د.أ' injected into KPIs or reports."""
        from backend.data_connector import UniversalDataConnector
        from backend.ai_engine import StoreAIEngine

        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = os.path.join(tmp_dir, "steam_test.db")
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE steam_games (appid INTEGER, name TEXT, genres TEXT, price REAL, positive_ratings INTEGER)")
            conn.execute("INSERT INTO steam_games VALUES (1, 'Portal 2', 'Puzzle', 9.99, 250000)")
            conn.execute("INSERT INTO steam_games VALUES (2, 'Half-Life', 'Action', 4.99, 100000)")
            conn.commit()
            conn.close()

            cfg_path = os.path.join(tmp_dir, "config.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({"source_type": "sqlite", "file_path": db_path}, f)

            with patch.dict(os.environ, {"STORE_AI_DATA_DIR": tmp_dir}, clear=False):
                dc = UniversalDataConnector(config_path=cfg_path)
                try:
                    ai = StoreAIEngine(dc)
                    ai._get_llama = lambda: None
                    prof = ai.profile_database(force_refresh=True)
                    self.assertNotIn("د.أ", json.dumps(prof, ensure_ascii=False))

                    res = ai.process_manager_request("اغلى المنتجات")
                    serialized = json.dumps(
                        {
                            "metrics": res.get("metrics"),
                            "headers": res.get("table_headers"),
                            "deep": res.get("deep_analysis"),
                        },
                        ensure_ascii=False,
                    )
                    self.assertNotIn("د.أ", serialized)
                finally:
                    dc.close()

    def test_mssql_dialect_prompt_and_sanitization(self):
        """MSSQL dialect must convert LIMIT/DATE syntax into valid T-SQL TOP/CAST."""
        from backend.ai_engine import StoreAIEngine

        fake_dc = MagicMock()
        fake_dc.config = {"source_type": "sqlserver", "file_path": "", "cloud_config": {"database": "StoreDB"}}
        fake_dc.engine = MagicMock()
        fake_dc.engine.dialect.name = "mssql"
        fake_dc.get_schema.return_value = "Table: sales (id, total, sale_date)"

        ai = StoreAIEngine(fake_dc)
        sanitized = ai._sanitize_sql_for_execution(
            "SELECT DATE(sale_date) AS d, SUM(total) AS s FROM [sales] GROUP BY DATE(sale_date) ORDER BY s DESC LIMIT 10"
        )
        self.assertIn("TOP 10", sanitized.upper())
        self.assertNotRegex(sanitized.upper(), r"\bLIMIT\s+10\b")
        self.assertIn("CAST(", sanitized.upper())
        self.assertNotRegex(sanitized.upper(), r"\bDATE\s*\(")

    def test_escaping_single_quotes_in_search(self):
        """Searching product names containing apostrophes must escape single quotes safely."""
        from backend.data_connector import UniversalDataConnector
        from backend.ai_engine import StoreAIEngine

        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = os.path.join(tmp_dir, "games.db")
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE games (id INTEGER, name TEXT, category TEXT, price REAL, stock INTEGER)")
            conn.execute("INSERT INTO games VALUES (1, 'Assassin''s Creed Odyssey', 'Action', 29.99, 12)")
            conn.execute("INSERT INTO games VALUES (2, 'Assassins Fake', 'Action', 9.99, 5)")
            conn.commit()
            conn.close()

            cfg_path = os.path.join(tmp_dir, "config.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({"source_type": "sqlite", "file_path": db_path}, f)

            dc = UniversalDataConnector(config_path=cfg_path)
            try:
                ai = StoreAIEngine(dc)
                ai._get_llama = lambda: None
                res = ai.process_manager_request("بحث Assassin's")
                self.assertIn("''", res.get("sql", ""), f"Expected escaped apostrophe in SQL: {res.get('sql')}")
                self.assertEqual(len(res.get("data", [])), 1)
                self.assertIn("Assassin's", res["data"][0]["name"])
            finally:
                dc.close()

    def test_no_hardcoded_developer_path_and_history_in_llm_prompt(self):
        """ai_engine.py must not hardcode developer username path and must pass recent history to LLM."""
        ai_path = os.path.join(ROOT_DIR, "backend", "ai_engine.py")
        with open(ai_path, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertNotIn("salah911", content, "Found hardcoded salah911 path in ai_engine.py")

        from backend.ai_engine import StoreAIEngine
        fake_dc = MagicMock()
        fake_dc.config = {"source_type": "sqlite", "file_path": ""}
        fake_dc.engine = MagicMock()
        fake_dc.engine.dialect.name = "sqlite"
        fake_dc.get_schema.return_value = "Table: products (id, name, price)"

        ai = StoreAIEngine(fake_dc)
        ai.conversation_history = [
            {"user": "أغلى الألعاب", "title": "تقرير الأسعار", "scenario": "price_extremes", "sql": "SELECT * FROM [products] ORDER BY [price] DESC LIMIT 5"}
        ]
        captured_prompts = []

        def fake_completion(llama, **kwargs):
            captured_prompts.append(kwargs["messages"][-1]["content"])
            return {"choices": [{"message": {"content": "SELECT * FROM [products] LIMIT 5"}}]}

        ai._get_llama = lambda: object()
        ai._safe_chat_completion = fake_completion
        ai.generate_sql_with_llm("ما متوسط سعرها؟")
        self.assertTrue(captured_prompts)
        self.assertIn("أغلى الألعاب", captured_prompts[0])

    def test_sql_prompt_includes_distinct_samples_and_retries_zero_where_count(self):
        """SQL LLM prompt must include Distinct Values and retry when WHERE returns scalar COUNT=0."""
        from backend.data_connector import UniversalDataConnector
        from backend.ai_engine import StoreAIEngine

        demo_xlsx = os.path.join(ROOT_DIR, "data", "demo_store.xlsx")
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_path = os.path.join(tmp_dir, "config.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({"source_type": "excel", "file_path": demo_xlsx}, f)

            dc = UniversalDataConnector(config_path=cfg_path)
            try:
                ai = StoreAIEngine(dc)
                prompts_seen = []
                call_idx = {"n": 0}

                def fake_completion(llama, **kwargs):
                    content = kwargs["messages"][-1]["content"]
                    prompts_seen.append(content)
                    call_idx["n"] += 1
                    if call_idx["n"] == 1:
                        return {"choices": [{"message": {"content": "SELECT COUNT(*) FROM [سجل_فواتير_المبيعات] WHERE [طريقة_الدفع] IN ('Apple Pay', 'كليك')"}}]}
                    if call_idx["n"] == 2:
                        return {"choices": [{"message": {"content": "SELECT COUNT(*) AS [عدد_الفواتير] FROM [سجل_فواتير_المبيعات] WHERE [طريقة_الدفع] = 'Apple Pay / كليك'"}}]}
                    return {"choices": [{"message": {"content": "تحليل ممتاز: بلغ عدد الفواتير المدفوعة عبر خدمة Apple Pay وكليك 814 فاتورة من إجمالي الفواتير.\n[سؤال] ما هو متوسط قيمة الفاتورة لهذه الوسيلة؟"}}]}

                ai._get_llama = lambda: object()
                ai._safe_chat_completion = fake_completion
                # The metric engine answers this question without the model; switch it off to test the retry
                ai.metrics.answer = lambda *a, **k: None
                res = ai.process_manager_request("كم عدد الفواتير التي تم دفعها بـ Apple Pay / كليك؟")

                self.assertGreaterEqual(call_idx["n"], 2, "Expected retry when initial WHERE COUNT(*) returned 0")
                self.assertIn("Apple Pay / كليك", prompts_seen[0], "Initial SQL prompt must expose distinct values")
                self.assertEqual(res["direct_kpi"]["main_value"], "814")
                self.assertNotEqual(res["direct_kpi"]["main_label"].upper(), "COUNT(*)")
            finally:
                dc.close()

    def test_payment_apple_pay_and_cash_exact_values_on_demo_store(self):
        """Real LLM queries for Apple Pay / كليك and كاش on demo_store.xlsx must return 814 and 800."""
        from backend.data_connector import UniversalDataConnector
        from backend.ai_engine import StoreAIEngine

        demo_xlsx = os.path.join(ROOT_DIR, "data", "demo_store.xlsx")
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_path = os.path.join(tmp_dir, "config.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({"source_type": "excel", "file_path": demo_xlsx}, f)

            dc = UniversalDataConnector(config_path=cfg_path)
            try:
                ai = StoreAIEngine(dc)
                if not ai._get_llama():
                    self.skipTest("GGUF model not available")

                res_apple = ai.process_manager_request("كم عدد الفواتير التي تم دفعها بـ Apple Pay / كليك؟")
                vals_apple = [str(v) for row in res_apple.get("data", []) for v in row.values()]
                self.assertIn("814", vals_apple, f"Expected 814 in {res_apple.get('sql')} -> {res_apple.get('data')}")

                res_cash = ai.process_manager_request("كم عدد الفواتير التي تم دفعها بالكاش؟")
                vals_cash = [str(v) for row in res_cash.get("data", []) for v in row.values()]
                self.assertIn("800", vals_cash, f"Expected 800 in {res_cash.get('sql')} -> {res_cash.get('data')}")
            finally:
                dc.close()

    def test_clean_ai_output_strips_numbered_question_prefixes(self):
        """clean_ai_output must extract clean questions from numbered/bulleted [سؤال] lines and drop blank section headers."""
        from backend.ai.llm_runtime import LLMRuntime
        from backend.ai.report_formatter import ReportFormatter

        raw = (
            "تحليل البيانات والمتاجر:\n\n"
            "بلغت فواتير الخدمة 814 فاتورة.\n\n"
            "أسئلة استراتيجية ذكية مرتبطة بهذه النتائج:\n"
            "1. [سؤال] ما هو متوسط قيمة الفاتورة لهذه الوسيلة؟\n"
            "[سؤال 2] ما هي التواريخ التي شهدت أعلى عدد من الفواتير؟\n"
            ". [سؤال] كيف يمكن زيادة نسبة الدفع الإلكتروني في الفروع؟"
        )
        cleaned, qs = LLMRuntime.clean_ai_output(raw)
        self.assertNotIn("أسئلة استراتيجية", cleaned)
        self.assertEqual(len(qs), 3)
        for q in qs:
            self.assertFalse(q.startswith((".", "1", "[")))

        summary = ReportFormatter._extract_direct_summary(cleaned, "fallback")
        self.assertIn("814", summary)
        self.assertNotEqual(summary.strip(), "تحليل البيانات والمتاجر:")

    def test_nvidia_gpu_detection_and_cpu_gpu_selection(self):
        """LLMRuntime must detect NVIDIA GPU via nvidia-smi and pick GPU vs CPU layers accordingly."""
        from backend.ai.llm_runtime import LLMRuntime
        import subprocess
        import llama_cpp

        rt = LLMRuntime()
        fake_ok = MagicMock(returncode=0, stdout="NVIDIA GeForce RTX 3050 Laptop GPU, 4096, 3600\n")
        with patch.object(subprocess, "run", return_value=fake_ok), \
             patch.object(llama_cpp, "llama_supports_gpu_offload", return_value=True, create=True):
            LLMRuntime._NVIDIA_GPU_CACHE = None
            info = rt.detect_nvidia_gpu()
            self.assertTrue(info["available"])
            self.assertIn("RTX 3050", info["name"])
            self.assertEqual(rt.resolve_gpu_layers(), -1)
            if rt.model_path:
                badge, _ = rt.get_ai_status()
                self.assertIn("GPU", badge)

        fake_small = MagicMock(returncode=0, stdout="NVIDIA GeForce MX450, 2048, 1800\n")
        with patch.object(subprocess, "run", return_value=fake_small), \
             patch.object(llama_cpp, "llama_supports_gpu_offload", return_value=True, create=True):
            LLMRuntime._NVIDIA_GPU_CACHE = None
            self.assertEqual(rt.resolve_gpu_layers(), 18)

        with patch.object(subprocess, "run", side_effect=FileNotFoundError("no nvidia-smi")), \
             patch.object(llama_cpp, "llama_supports_gpu_offload", return_value=True, create=True):
            LLMRuntime._NVIDIA_GPU_CACHE = None
            info_none = rt.detect_nvidia_gpu()
            self.assertFalse(info_none["available"])
            self.assertEqual(rt.resolve_gpu_layers(), 0)
            if rt.model_path:
                badge, _ = rt.get_ai_status()
                self.assertIn("CPU", badge)


if __name__ == "__main__":
    unittest.main()
