import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)


class TestSecurityAndStorage(unittest.TestCase):
    def test_app_paths_user_data_and_cache_dirs(self):
        from backend import app_paths

        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.dict(os.environ, {"STORE_AI_DATA_DIR": tmp_dir}, clear=False):
                user_dir = app_paths.get_user_data_dir()
                cache_dir = app_paths.get_cache_dir()
                self.assertEqual(os.path.abspath(user_dir), os.path.abspath(tmp_dir))
                self.assertTrue(os.path.isdir(user_dir))
                self.assertTrue(os.path.isdir(cache_dir))
                self.assertNotIn(os.path.join(ROOT_DIR, "data"), cache_dir)

    def test_execute_query_blocks_injection_and_allows_cte(self):
        from backend.data_connector import UniversalDataConnector

        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = os.path.join(tmp_dir, "test.db")
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE sales (id INTEGER, item TEXT)")
            conn.execute("INSERT INTO sales VALUES (1, 'Drop Dead Hoodie')")
            conn.commit()
            conn.close()

            cfg_path = os.path.join(tmp_dir, "config.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({"source_type": "sqlite", "file_path": db_path}, f)

            dc = UniversalDataConnector(config_path=cfg_path)
            try:
                for bad_sql in [
                    "SELECT 1; DROP TABLE sales",
                    "PRAGMA table_info(sales)",
                    "ATTACH DATABASE 'evil.db' AS evil",
                    "WITH x AS (SELECT 1) DROP TABLE sales",
                    "SELECT * FROM sales; -- trailing injection",
                ]:
                    _, _, err = dc.execute_query(bad_sql)
                    self.assertTrue(err, f"Expected security rejection for: {bad_sql}")

                # Valid CTE must work cleanly
                cols, rows, err = dc.execute_query("WITH cte AS (SELECT id, item FROM sales) SELECT * FROM cte")
                self.assertEqual(err, "", f"Valid CTE failed: {err}")
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["item"], "Drop Dead Hoodie")

                # Valid string literal containing 'Drop' must NOT trigger false positive
                cols, rows, err = dc.execute_query("SELECT * FROM sales WHERE item = 'Drop Dead Hoodie'")
                self.assertEqual(err, "", f"Quoted literal query failed: {err}")
                self.assertEqual(len(rows), 1)

                # Confirm table was never dropped
                _, rows_check, err_check = dc.execute_query("SELECT COUNT(*) AS cnt FROM sales")
                self.assertEqual(err_check, "")
                self.assertEqual(rows_check[0]["cnt"], 1)
            finally:
                dc.close()

    def test_get_table_data_rejects_unlisted_table_name(self):
        from backend.api_bridge import StoreAPIBridge

        bridge = StoreAPIBridge()
        res = bridge.get_table_data("nonexistent]; DROP TABLE sales--")
        self.assertIn("error", res)
        self.assertEqual(res.get("rows", []), [])

    def test_tabular_loader_writes_cache_in_cache_dir_not_next_to_source(self):
        from backend.data_connector import UniversalDataConnector

        with tempfile.TemporaryDirectory() as src_dir, tempfile.TemporaryDirectory() as cache_dir:
            csv_path = os.path.join(src_dir, "products.csv")
            with open(csv_path, "w", encoding="utf-8") as f:
                f.write("name,price\nKeyboard,45\nMouse,25\n")

            cfg_path = os.path.join(src_dir, "config.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({"source_type": "csv", "file_path": csv_path}, f)

            with patch.dict(os.environ, {"STORE_AI_CACHE_DIR": cache_dir}, clear=False):
                dc = UniversalDataConnector(config_path=cfg_path)
                try:
                    self.assertFalse(
                        os.path.exists(os.path.join(src_dir, "_temp_store_cache.db")),
                        "_temp_store_cache.db should NOT be written beside user CSV file",
                    )
                    _, rows, err = dc.execute_query("SELECT COUNT(*) AS cnt FROM products")
                    self.assertEqual(err, "")
                    self.assertEqual(rows[0]["cnt"], 2)
                finally:
                    dc.close()

    def test_session_manager_trims_oversized_payload_on_disk(self):
        from backend.session_manager import ChatSessionManager

        with tempfile.TemporaryDirectory() as tmp_dir:
            sess_path = os.path.join(tmp_dir, "chat_sessions.json")
            sm = ChatSessionManager(storage_path=sess_path)
            sid = sm.create_new_session("جلسة اختبار")
            orig_payload = {
                "title": "Big Result",
                "row_count": 220,
                "data": [{"id": i} for i in range(220)],
                "table_rows": [[str(i)] for i in range(220)],
                "metrics": [{"label": "Count", "value": "220"}],
            }
            sm.add_message(sid, "ai", "Summary", payload=orig_payload)

            # In-memory caller payload remains untrimmed
            self.assertEqual(len(orig_payload["data"]), 220)

            with open(sess_path, "r", encoding="utf-8") as f:
                saved = json.load(f)
            stored_payload = saved["sessions"][0]["messages"][0]["payload"]
            self.assertLessEqual(len(stored_payload["data"]), 50)
            self.assertLessEqual(len(stored_payload["table_rows"]), 50)
            self.assertTrue(stored_payload.get("data_truncated"))
            self.assertEqual(stored_payload.get("original_row_count"), 220)

    def test_get_ai_status_surfaces_error_instead_of_fake_active(self):
        from backend.api_bridge import StoreAPIBridge

        bridge = StoreAPIBridge()
        with patch.object(bridge.ai, "get_ai_status", side_effect=RuntimeError("GGUF load error")):
            status = bridge.get_ai_status()
            self.assertNotEqual(status.get("text"), "المحرك المحلي نشط")
            self.assertEqual(status.get("color"), "#FF453A")
            self.assertIn("error", status)


if __name__ == "__main__":
    unittest.main()
