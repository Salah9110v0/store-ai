import os
import re
import shutil
import sqlite3
import subprocess
import sys

import pandas as pd
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from backend.api_bridge import StoreAPIBridge


def _create_paginated_sqlite(db_path: str, row_count: int = 150) -> None:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        "CREATE TABLE catalog_items (id INTEGER PRIMARY KEY, sku TEXT, item_name TEXT, price REAL, stock_qty INTEGER)"
    )
    rows = [
        (i, f"SKU-{i:04d}", f"Item {i}", round(10.0 + i * 0.5, 2), i % 25 + 1)
        for i in range(1, row_count + 1)
    ]
    cur.executemany("INSERT INTO catalog_items VALUES (?, ?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()


class TestBackendUIFeatures:
    def test_explorer_pagination_and_full_excel_export(self, tmp_path, monkeypatch):
        db_path = str(tmp_path / "paginated.db")
        _create_paginated_sqlite(db_path, row_count=150)

        downloads_dir = tmp_path / "Downloads"
        downloads_dir.mkdir(parents=True, exist_ok=True)
        orig_expanduser = os.path.expanduser
        monkeypatch.setattr(os.path, "expanduser", lambda p: str(tmp_path) if p == "~" else orig_expanduser(p))

        bridge = StoreAPIBridge()
        res_switch = bridge.update_data_source("sqlite", file_path=db_path)
        assert res_switch["success"] is True

        page1 = bridge.get_table_data("catalog_items", limit=50, offset=0)
        assert page1["total_table_rows"] == 150
        assert len(page1["rows"]) == 50
        assert str(page1["rows"][0][0]) == "1"

        page2 = bridge.get_table_data("catalog_items", limit=50, offset=50)
        assert page2["total_table_rows"] == 150
        assert len(page2["rows"]) == 50
        assert str(page2["rows"][0][0]) == "51"

        page3 = bridge.get_table_data("catalog_items", limit=50, offset=100)
        assert page3["total_table_rows"] == 150
        assert len(page3["rows"]) == 50
        assert str(page3["rows"][0][0]) == "101"

        assert hasattr(bridge, "export_explorer_excel")
        exp = bridge.export_explorer_excel("catalog_items")
        assert exp["success"] is True, exp
        assert os.path.exists(exp["file_path"])
        df_exported = pd.read_excel(exp["file_path"])
        assert len(df_exported) == 150

        bad_exp = bridge.export_explorer_excel("nonexistent_table_xyz")
        assert bad_exp["success"] is False

    def test_export_pdf_generates_valid_arabic_pdf(self, tmp_path, monkeypatch):
        downloads_dir = tmp_path / "Downloads"
        downloads_dir.mkdir(parents=True, exist_ok=True)
        orig_expanduser = os.path.expanduser
        monkeypatch.setattr(os.path, "expanduser", lambda p: str(tmp_path) if p == "~" else orig_expanduser(p))

        bridge = StoreAPIBridge()
        assert hasattr(bridge, "export_pdf")
        res = bridge.export_pdf(
            title="تقرير مبيعات المتجر الربع سنوي",
            headers=["الصنف", "الكمية", "الإيرادات"],
            rows=[
                ["جاكيت شتوي صوف", 24, "1,200.00 د.أ"],
                ["حذاء رياضي كاجوال", 18, "720.00 د.أ"],
            ],
            summary="تحليل أداء المبيعات المباشر مع التوصية بزيادة مخزون الأصناف الأعلى طلباً.",
        )
        assert res["success"] is True, res
        pdf_path = res["file_path"]
        assert os.path.exists(pdf_path)
        assert os.path.getsize(pdf_path) > 1000
        with open(pdf_path, "rb") as f:
            header = f.read(5)
        assert header == b"%PDF-"

    def test_data_connection_does_not_mutate_active_source(self, tmp_path):
        test_db = str(tmp_path / "probe.db")
        _create_paginated_sqlite(test_db, row_count=5)

        bridge = StoreAPIBridge()
        assert hasattr(bridge, "test_data_connection")
        before = bridge.get_active_source()
        before_file = before["file_path"]
        before_type = before["source_type"]

        ok_res = bridge.test_data_connection("sqlite", file_path=test_db)
        assert ok_res["success"] is True
        assert "catalog_items" in ok_res.get("tables", [])

        after_ok = bridge.get_active_source()
        assert after_ok["file_path"] == before_file
        assert after_ok["source_type"] == before_type

        fail_res = bridge.test_data_connection("sqlite", file_path=str(tmp_path / "missing_file_999.db"))
        assert fail_res["success"] is False
        assert fail_res.get("error")

        after_fail = bridge.get_active_source()
        assert after_fail["file_path"] == before_file
        assert after_fail["source_type"] == before_type

        pg_fail = bridge.test_data_connection(
            "postgres",
            cloud_config={"db_type": "postgres", "host": "127.0.0.1", "port": 1, "database": "x", "username": "u", "password": "p"},
        )
        assert pg_fail["success"] is False


class TestFrontendOfflineAndStandards:
    def test_css_offline_fonts_and_no_dead_sidebar(self):
        css_path = os.path.join(PROJECT_ROOT, "web_ui", "css", "style.css")
        with open(css_path, "r", encoding="utf-8") as f:
            css = f.read()

        assert "http://" not in css and "https://" not in css
        assert "@font-face" in css
        assert ".sidebar-right" not in css

        font_refs = re.findall(r"url\(['\"]?([^'\")]+woff2)['\"]?\)", css)
        assert len(font_refs) >= 6
        css_dir = os.path.dirname(css_path)
        for rel_url in font_refs:
            resolved = os.path.normpath(os.path.join(css_dir, rel_url))
            assert os.path.exists(resolved), f"Missing font file: {resolved}"

    def test_html_modern_dialogs_toast_shortcuts_and_server_fields(self):
        html_path = os.path.join(PROJECT_ROOT, "web_ui", "index.html")
        with open(html_path, "r", encoding="utf-8") as f:
            html = f.read()

        assert "http://" not in html and "https://" not in html
        assert '<dialog id="app-confirm-dialog"' in html
        assert 'id="toast-region"' in html
        assert 'popover="manual"' in html
        assert 'id="btn-explorer-prev"' in html
        assert 'id="btn-explorer-next"' in html
        assert 'id="explorer-page-info"' in html
        assert 'id="wizard-sql-type"' in html
        assert 'id="wizard-sql-port"' in html
        assert 'id="wizard-sql-user"' in html
        assert 'id="wizard-sql-pass"' in html
        assert 'id="btn-wizard-test-conn"' in html
        assert 'dir="ltr"' in html
        assert "فروع عمان" not in html
        assert "القسم النسائي" not in html

        sync_line_match = re.search(r'id="badge-key-sync_data"[^>]*>(.*?)</span>', html)
        assert sync_line_match is not None
        assert "<kbd>Shift</kbd>" in sync_line_match.group(1)

    def test_js_no_native_alerts_clean_syntax_and_features(self):
        js_path = os.path.join(PROJECT_ROOT, "web_ui", "js", "app.js")
        proc = subprocess.run(["node", "--check", js_path], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr

        with open(js_path, "r", encoding="utf-8") as f:
            js = f.read()

        assert re.search(r"(?<![.\w])alert\s*\(", js) is None
        assert re.search(r"(?<![.\w])confirm\s*\(", js) is None
        assert "sidebarRight" not in js
        assert "toggleSidebar" not in js
        assert "btnToggleSidebar" not in js

        assert "export_pdf" in js
        assert "export_explorer_excel" in js
        assert "test_data_connection" in js
        assert "showToast" in js
        assert "showConfirmModal" in js
        assert "shift: true" in js
        assert "wizard-sql-type" in js
        assert "recordingAbortController" in js
