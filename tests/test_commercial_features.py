import json
import os
import re
import sqlite3
import subprocess
from datetime import datetime, timedelta, timezone

import pandas as pd
from PIL import Image
import pytest

from backend.api_bridge import StoreAPIBridge
from backend.commercial.security import LicenseManager, PrivacyPinManager
from backend.commercial.branding import BrandingManager
from backend.commercial.analytics import CommercialAnalytics
from backend.data_connector import UniversalDataConnector


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _build_commercial_test_db(db_path: str) -> None:
    """بناء قاعدة بيانات SQLite اختبارية تحوي تسعيراً خاسراً، بضاعة راكدة، تراجعاً في المبيعات، ونواقص."""
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE branches (branch_id INTEGER PRIMARY KEY, branch_name TEXT);
        CREATE TABLE categories (category_id INTEGER PRIMARY KEY, category_name TEXT);
        CREATE TABLE products (
            product_id INTEGER PRIMARY KEY,
            product_code TEXT,
            product_name TEXT,
            category_id INTEGER,
            cost_price REAL,
            selling_price REAL
        );
        CREATE TABLE inventory (
            inventory_id INTEGER PRIMARY KEY,
            product_id INTEGER,
            branch_id INTEGER,
            quantity INTEGER,
            min_reorder_level INTEGER
        );
        CREATE TABLE sales (
            sale_id INTEGER PRIMARY KEY,
            invoice_number TEXT,
            branch_id INTEGER,
            sale_date TEXT,
            payment_method TEXT,
            net_amount REAL
        );
        CREATE TABLE sale_items (
            item_id INTEGER PRIMARY KEY,
            sale_id INTEGER,
            product_id INTEGER,
            quantity INTEGER,
            unit_price REAL,
            subtotal REAL
        );
        """
    )
    cur.execute("INSERT INTO branches VALUES (1, 'الفرع الرئيسي')")
    cur.execute("INSERT INTO categories VALUES (1, 'إلكترونيات')")

    # 1) منتج بتسعير خاسر + نقص مخزون
    cur.execute("INSERT INTO products VALUES (1, 'P-LOSS', 'شاحن سريع خاسر', 1, 25.0, 20.0)")
    # 2) منتج راكد بلا أي مبيعات وبكمية كبيرة تجمد رأس المال
    cur.execute("INSERT INTO products VALUES (2, 'P-DEAD', 'جهاز راكد قديم', 1, 100.0, 150.0)")
    # 3) منتج نشط في المبيعات ولكنه منخفض المخزون
    cur.execute("INSERT INTO products VALUES (3, 'P-FAST', 'سماعة مطلوبة جداً', 1, 15.0, 35.0)")

    cur.execute("INSERT INTO inventory VALUES (1, 1, 1, 2, 10)")
    cur.execute("INSERT INTO inventory VALUES (2, 2, 1, 20, 5)")
    cur.execute("INSERT INTO inventory VALUES (3, 3, 1, 3, 12)")

    # مبيعات الأسبوع السابق: عالية (1000)، ومبيعات الأسبوع الأخير: منخفضة (400 => تراجع -60%)
    # تاريخ مرجعي ثابت داخل البيانات
    base = datetime(2026, 6, 30)
    sales_rows = []
    item_rows = []
    sid = 1
    iid = 1
    # قبل 8..14 يوم: 5 فواتير × 200 = 1000
    for d in range(8, 13):
        dt = (base - timedelta(days=d)).strftime("%Y-%m-%d")
        sales_rows.append((sid, f"INV-{sid}", 1, dt, "نقداً", 200.0))
        item_rows.append((iid, sid, 3, 5, 35.0, 175.0))
        sid += 1
        iid += 1
    # آخر 7 أيام: فاتورتان × 200 = 400
    for d in (0, 2):
        dt = (base - timedelta(days=d)).strftime("%Y-%m-%d")
        sales_rows.append((sid, f"INV-{sid}", 1, dt, "بطاقة", 200.0))
        item_rows.append((iid, sid, 3, 4, 35.0, 140.0))
        sid += 1
        iid += 1

    cur.executemany("INSERT INTO sales VALUES (?, ?, ?, ?, ?, ?)", sales_rows)
    cur.executemany("INSERT INTO sale_items VALUES (?, ?, ?, ?, ?, ?)", item_rows)
    conn.commit()
    conn.close()


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    data_dir = tmp_path / "app_data"
    cache_dir = tmp_path / "app_cache"
    downloads_dir = tmp_path / "Downloads"
    data_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    downloads_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("STORE_AI_DATA_DIR", str(data_dir))
    monkeypatch.setenv("STORE_AI_CACHE_DIR", str(cache_dir))
    orig_expanduser = os.path.expanduser
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(tmp_path) if p == "~" else orig_expanduser(p))
    return tmp_path, data_dir, downloads_dir


class TestCommercialFeatures:
    def test_white_label_branding_and_branded_pdf(self, isolated_env):
        tmp_path, _, _ = isolated_env
        logo_src = str(tmp_path / "client_logo.png")
        Image.new("RGBA", (64, 64), (10, 132, 255, 255)).save(logo_src)

        db_path = str(tmp_path / "shop.db")
        _build_commercial_test_db(db_path)

        bridge = StoreAPIBridge()
        try:
            assert bridge.update_data_source("sqlite", file_path=db_path)["success"] is True

            saved = bridge.save_branding(
                company_name="مجموعة النخبة للتجارة",
                subtitle="نظام ذكاء الأعمال المخصص",
                logo_source_path=logo_src,
                watermark_text="Elite Group BI",
            )
            assert saved["success"] is True
            assert saved["has_custom_logo"] is True
            assert saved["logo_data_url"].startswith("data:image/png;base64,")
            assert saved["watermark_text"] == "Elite Group BI"

            kpis = bridge.get_kpis()
            assert kpis["system_title"] == "مجموعة النخبة للتجارة"
            assert kpis["branding"]["is_customized"] is True

            pdf_res = bridge.export_pdf(
                title="تقرير مخصص بالهوية التجارية",
                headers=["الصنف", "الكمية"],
                rows=[["سماعة", 10]],
                summary="ملخص تجاري مخصص",
            )
            assert pdf_res["success"] is True, pdf_res
            with open(pdf_res["file_path"], "rb") as f:
                assert f.read(5) == b"%PDF-"

            reset = bridge.reset_branding()
            assert reset["is_customized"] is False
            assert reset["has_custom_logo"] is False
        finally:
            bridge.dc.close()

    def test_smart_audit_period_comparison_and_reorder_po(self, isolated_env):
        tmp_path, _, _ = isolated_env
        db_path = str(tmp_path / "audit.db")
        _build_commercial_test_db(db_path)

        bridge = StoreAPIBridge()
        try:
            assert bridge.update_data_source("sqlite", file_path=db_path)["success"] is True

            comp = bridge.get_period_comparison()
            assert comp["has_comparison"] is True
            assert comp["weekly"]["current"] == 400.0
            assert comp["weekly"]["previous"] == 1000.0
            assert comp["weekly"]["delta_pct"] == -60.0

            audit = bridge.get_smart_audit()
            alert_types = {a["type"] for a in audit["alerts"]}
            assert "pricing_loss" in alert_types
            assert "dead_stock" in alert_types
            assert "sales_drop" in alert_types
            assert audit["summary"]["frozen_capital"] >= 2000.0

            po_7 = bridge.get_reorder_po(coverage_days=7)
            po_30 = bridge.get_reorder_po(coverage_days=30)
            assert po_7["total_items"] == 2
            assert po_30["total_units_to_order"] >= po_7["total_units_to_order"]
            assert po_30["has_cost_data"] is True
            assert po_30["estimated_total_cost"] > 0

            po_xl = bridge.export_reorder_po_excel(coverage_days=14)
            assert po_xl["success"] is True, po_xl
            df_po = pd.read_excel(po_xl["file_path"])
            assert len(df_po) == 2

            po_pdf = bridge.export_reorder_po_pdf(coverage_days=14)
            assert po_pdf["success"] is True, po_pdf
            with open(po_pdf["file_path"], "rb") as f:
                assert f.read(5) == b"%PDF-"

            brief = bridge.export_executive_brief_pdf()
            assert brief["success"] is True, brief
            with open(brief["file_path"], "rb") as f:
                assert f.read(5) == b"%PDF-"
        finally:
            bridge.dc.close()

    def test_old_trial_does_not_stop_the_chat_while_licensing_is_off(self, tmp_path, monkeypatch):
        monkeypatch.setattr("backend.commercial.security.LICENSE_REQUIRED", False)
        started = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
        (tmp_path / "license.json").write_text(json.dumps({"trial_started_at": started}), encoding="utf-8")
        status = LicenseManager(str(tmp_path)).get_status()
        assert status["is_active"] is True and status["status"] == "open"

    def test_offline_license_hwid_trial_expiry_and_activation(self, isolated_env, monkeypatch):
        monkeypatch.setattr("backend.commercial.security.LICENSE_REQUIRED", True)
        tmp_path, data_dir, _ = isolated_env
        db_path = str(tmp_path / "lic.db")
        _build_commercial_test_db(db_path)

        bridge = StoreAPIBridge()
        try:
            assert bridge.update_data_source("sqlite", file_path=db_path)["success"] is True
            st = bridge.get_license_status()
            assert re.match(r"^[0-9A-F]{4}(-[0-9A-F]{4}){3}$", st["hwid"])
            assert st["status"] == "trial"
            assert st["is_active"] is True

            # التحقق من رفض مفتاح مزور أو خاص بجهاز آخر
            bad_act = bridge.activate_license("STAI-PRO-0000-1111-2222-3333", "عميل")
            assert bad_act["success"] is False

            # محاكاة انتهاء الفترة التجريبية -> تقييد ask_ai
            lic_file = os.path.join(str(data_dir), "license.json")
            with open(lic_file, "r", encoding="utf-8") as f:
                lic_data = json.load(f)
            lic_data["trial_started_at"] = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
            with open(lic_file, "w", encoding="utf-8") as f:
                json.dump(lic_data, f)

            expired = bridge.get_license_status()
            assert expired["status"] == "expired"
            assert expired["is_active"] is False

            gated = bridge.ask_ai("ما إجمالي المبيعات؟")
            assert gated["scenario"] == "license_required"

            # تفعيل صحيح ببصمة الجهاز
            valid_key = LicenseManager.generate_license_key(st["hwid"], plan="PRO")
            ok_act = bridge.activate_license(valid_key, "متجر النخبة")
            assert ok_act["success"] is True
            assert ok_act["status"] == "activated"
            assert ok_act["is_active"] is True
        finally:
            bridge.dc.close()

    def test_manager_privacy_pin_masks_cost_columns(self, isolated_env):
        tmp_path, _, _ = isolated_env
        db_path = str(tmp_path / "priv.db")
        _build_commercial_test_db(db_path)

        bridge = StoreAPIBridge()
        try:
            assert bridge.update_data_source("sqlite", file_path=db_path)["success"] is True
            bad_pin = bridge.setup_privacy_pin("abc")
            assert bad_pin["success"] is False

            assert bridge.setup_privacy_pin("2580")["success"] is True
            assert bridge.lock_privacy_pin()["locked"] is True

            low = bridge.get_low_stock()
            assert low["privacy_locked"] is True
            assert all(it.get("cost_price") == "••••" for it in low["items"])

            tbl = bridge.get_table_data("products")
            cost_idx = tbl["columns"].index("cost_price")
            assert all(row[cost_idx] == "••••" for row in tbl["rows"])

            xl = bridge.export_explorer_excel("products")
            assert xl["success"] is True
            df_xl = pd.read_excel(xl["file_path"])
            assert all(str(v) == "••••" for v in df_xl["cost_price"].tolist())

            po = bridge.get_reorder_po(14)
            assert po["estimated_total_cost"] == "••••"

            brief_locked = bridge.export_executive_brief_pdf()
            assert brief_locked["success"] is True

            assert bridge.unlock_privacy_pin("0000")["success"] is False
            assert bridge.unlock_privacy_pin("2580")["success"] is True

            low_open = bridge.get_low_stock()
            assert low_open["privacy_locked"] is False
            assert any(isinstance(it.get("cost_price"), (int, float)) for it in low_open["items"])

            assert bridge.disable_privacy_pin("2580")["success"] is True
            assert bridge.get_privacy_status()["enabled"] is False
        finally:
            bridge.dc.close()

    def test_frontend_commercial_markup_standards_and_js_syntax(self):
        js_path = os.path.join(PROJECT_ROOT, "web_ui", "js", "app.js")
        proc = subprocess.run(["node", "--check", js_path], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr

        html_path = os.path.join(PROJECT_ROOT, "web_ui", "index.html")
        css_path = os.path.join(PROJECT_ROOT, "web_ui", "css", "style.css")
        with open(html_path, "r", encoding="utf-8") as f:
            html = f.read()
        with open(css_path, "r", encoding="utf-8") as f:
            css = f.read()
        with open(js_path, "r", encoding="utf-8") as f:
            js = f.read()

        assert "http://" not in html and "https://" not in html
        assert "http://" not in css and "https://" not in css
        assert '<dialog id="audit-radar-dialog"' in html
        assert '<dialog id="privacy-pin-dialog"' in html
        assert 'id="po-coverage-days"' in html
        assert 'class="pos-preset-btn"' in html
        assert 'id="btn-save-branding"' in html
        assert 'id="btn-activate-license"' in html
        assert "dialog:modal" in css and "overscroll-behavior: contain" in css
        assert "export_executive_brief_pdf" in js
        assert "export_reorder_po_pdf" in js

    def test_commercial_analytics_on_arabic_demo_store_excel(self, isolated_env):
        demo_xlsx = os.path.join(PROJECT_ROOT, "data", "demo_store.xlsx")
        assert os.path.exists(demo_xlsx)
        bridge = StoreAPIBridge()
        try:
            res = bridge.update_data_source("excel", file_path=demo_xlsx)
            assert res["success"] is True, res

            comp = bridge.get_period_comparison()
            assert comp["has_comparison"] is True
            assert comp["weekly"]["current"] > 0
            assert comp["monthly"]["current"] > 0

            aud = bridge.get_smart_audit()
            assert aud["summary"]["total_alerts"] > 0
            assert aud["summary"]["frozen_capital"] > 0

            po = bridge.get_reorder_po(coverage_days=60)
            assert po["total_items"] > 0
            assert po["total_units_to_order"] > 0
            assert po["has_cost_data"] is True
            # Stock that lasts longer than the days asked is not ordered, even under its minimum: it would freeze money
            two_weeks = bridge.get_reorder_po(coverage_days=14)
            assert all(not it["daily_burn_rate"] or it["estimated_days"] < 14 for it in two_weeks["items"])
            assert bridge.export_reorder_po_excel(14)["success"]
        finally:
            bridge.dc.close()

    def test_rust_native_crypto_backend_active_and_exact(self):
        from backend.commercial import security
        from backend.commercial import crypto_core
        # The native module is built for Windows only; a server uses the same code in Python
        crypto_core_rs = pytest.importorskip("backend.commercial.crypto_core_rs", exc_type=ImportError)

        assert security.CRYPTO_BACKEND == "rust_native"
        hwid_rs = crypto_core_rs.compute_hwid_digest("NODE-1", "AMD64", "12345", "guid-xyz")
        hwid_py = crypto_core.compute_hwid_digest("NODE-1", "AMD64", "12345", "guid-xyz")
        assert hwid_rs == hwid_py

        key_rs = crypto_core_rs.generate_license_key_core(hwid_rs, "PRO")
        key_py = crypto_core.generate_license_key_core(hwid_py, "PRO")
        assert key_rs == key_py
        assert crypto_core_rs.verify_license_key_core(hwid_rs, key_rs) is True
        assert crypto_core_rs.verify_license_key_core(hwid_rs, "STAI-PRO-0000-0000-0000-0000") is False

        salt = "00112233445566778899aabbccddeeff"
        h_rs = crypto_core_rs.hash_pin_core("2580", salt)
        h_py = crypto_core.hash_pin_core("2580", salt)
        assert h_rs == h_py
        assert crypto_core_rs.verify_pin_core("2580", salt, h_rs) is True
        assert crypto_core_rs.verify_pin_core("9999", salt, h_rs) is False
        assert crypto_core_rs.is_sensitive_column_core("سعر_التكلفة") is True


