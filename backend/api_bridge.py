import copy
import os
import sys
import json
import re
import shutil
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional

# Add project root to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.data_connector import UniversalDataConnector
from backend.large_files import LARGE_FILE, CsvFile
from backend.table_importer import ROLE_LABELS
from backend.ai_engine import StoreAIEngine
from backend.session_manager import ChatSessionManager
from backend.ui_language import UiSettings, in_ui_language, ui_english
from backend.app_paths import get_app_root, configure_utf8_streams
from backend.commercial import (
    BrandingManager,
    LicenseManager,
    PrivacyPinManager,
    CommercialAnalytics,
)


@in_ui_language
class StoreAPIBridge:
    """
    جسر الربط البرمجي الشامل (Python <-> JavaScript Bridge):
    - يربط واجهة الويب التفاعلية (HTML/CSS/JS) بمحركات البايثون المحلية
    - استدعاء آمن وسريع للمؤشرات الحيوية، استعلامات الذكاء الاصطناعي، الرسوم البيانية، والجلسات
    """
    ui: Optional[UiSettings] = None

    @property
    def language(self) -> str:
        return self.ui.language if self.ui else "ar"

    def __init__(self, window=None):
        configure_utf8_streams()
        self._window = window
        self.dc = UniversalDataConnector()
        self.ai = StoreAIEngine(self.dc)
        self.ai.analyst.reasons.hidden = lambda name: self.privacy.is_locked() and self.privacy.is_sensitive_column(name)
        self.sm = ChatSessionManager()
        self.branding = BrandingManager()
        self.license = LicenseManager()
        self.privacy = PrivacyPinManager()
        self.commercial = CommercialAnalytics()
        from backend.ai.owner_answers import OwnerAnswers
        self.owner_answers = OwnerAnswers(self)
        self.ai.owner = self.owner_answers.answer  # what to order, forecast, money lost, discounts, the day
        self.ui = UiSettings()
        self.ai.ui_language = self.ui.language

    # ==========================
    # لغة الواجهة وشكلها
    # ==========================
    def get_ui_settings(self) -> Dict[str, Any]:
        return self.ui.data

    def save_ui_settings(self, settings: Dict[str, Any]) -> Dict[str, Any]:
        """حفظ اللغة والوضع (فاتح / غامق) والاختصارات بملف، لأن نافذة البرنامج بتنساهم لما تتسكر"""
        saved = self.ui.save(settings)
        self.ai.ui_language = self.ui.language
        return saved

    def _say(self, text: str) -> str:
        """نص من نصوص البرنامج بلغة الواجهة"""
        return ui_english(text, self.data_names()) if self.language == "en" else text

    def _askable(self, questions: List[str]) -> List[str]:
        """الأسئلة المقترحة بالإنجليزي: بنعرض بس السؤال اللي جوابه نفس جواب السؤال العربي"""
        names = self.data_names()
        if self.language != "en" or not names:
            return questions
        out = []
        for question in questions:
            english = ui_english(question, names)
            right, got = self.ai.any_table.answer(question), self.ai.any_table.answer(english)
            if right and got and right["sql"] == got["sql"]:
                out.append(english)
        return out

    def data_names(self) -> Dict[str, str]:
        """أسماء الأعمدة والجداول كما هي بالبيانات، للنصوص الإنجليزية"""
        try:
            return self.ai.any_table.original_names() if self.ai.any_table.covers_everything() else {}
        except Exception:
            return {}

    def set_window(self, window):
        """تعيين مرجع نافذة pywebview لدعم الحوارات الأصلية"""
        self._window = window

    # ==========================
    # قفل خصوصية المدير
    # ==========================
    LOCKED_TITLE = "هذا الجواب مقفول برمز المدير"

    def _reads_locked_data(self, sql: str, headers: Optional[List[str]] = None) -> bool:
        tables = {t["name"]: t["columns"] for t in self.dc.get_discovered_tables()}
        return self.privacy.sql_reads_sensitive(sql, tables) or any(self.privacy.is_sensitive_column(h) for h in headers or [])

    def _locked_report(self, prompt: str) -> Dict[str, Any]:
        report = self.ai.formatter.format_no_answer(prompt, note="-")
        report.update({
            "title": self.LOCKED_TITLE,
            "scenario": "privacy_locked",
            "source_label": "مقفول",
            "deep_analysis": "الجواب بيعتمد على أسعار التكلفة أو الأرباح أو الرواتب، وهي مخفية بوضع الموظف. افتح وضع المدير برمز الـ PIN واسأل مرة ثانية.",
        })
        return report

    def _mask_session(self, session: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """نسخة للعرض من المحادثة بدون أجوبة التكلفة والأرباح وقت القفل (الملف المحفوظ لا يتغير)"""
        if not session or not self.privacy.is_locked():
            return session or {}
        messages = []
        for msg in session.get("messages", []):
            payload = msg.get("payload")
            if isinstance(payload, dict) and self._reads_locked_data(
                payload.get("sql") or payload.get("sql_query") or "", payload.get("table_headers")
            ):
                msg = {**msg, "text": self.LOCKED_TITLE, "payload": self._locked_report(payload.get("prompt", ""))}
            messages.append(msg)
        return {**session, "messages": messages}

    def _mask_profile(self, profile: Dict[str, Any]) -> Dict[str, Any]:
        """إخفاء بطاقات المؤشرات المحسوبة من التكلفة أو الربح وقت القفل"""
        if not self.privacy.is_locked():
            return profile
        cards = [
            {**c, "value": "••••", "formatted_value": "••••"} if self._reads_locked_data(c.get("sql", ""), [c.get("title", "")]) else c
            for c in profile.get("kpi_cards", [])
        ]
        return {**profile, "kpi_cards": cards}

    # ==========================
    # 1. المؤشرات والحالة العامة
    # ==========================
    def get_database_profile(self) -> Dict[str, Any]:
        """استرجاع بروفايل قاعدة البيانات والمؤشرات المحللة بالذكاء الاصطناعي"""
        try:
            self.dc.check_and_sync_live_changes()
            return self._mask_profile(self.ai.profile_database(force_refresh=False))
        except Exception as e:
            return {"error": str(e), "kpi_cards": [], "suggested_questions": []}

    def reanalyze_database(self) -> Dict[str, Any]:
        """إعادة تشغيل استكشاف وتحليل قاعدة البيانات بالذكاء الاصطناعي فورياً"""
        try:
            self.dc.reload()
            return self._mask_profile(self.ai.profile_database(force_refresh=True))
        except Exception as e:
            return {"error": str(e), "kpi_cards": [], "suggested_questions": []}

    def get_kpis(self) -> Dict[str, Any]:
        """إرجاع بطاقات الأداء الرئيسية (KPIs) بناءً على بروفايل الذكاء الاصطناعي والبيانات الحية"""
        try:
            self.dc.check_and_sync_live_changes()
            profile = self._mask_profile(self.ai.profile_database(force_refresh=False))
            cards = profile.get("kpi_cards", [])
            curr = profile.get("currency_symbol", "")
            rev_fallback = f"0.00 {curr}".strip()
            brand = self.branding.get_branding()
            comparison = self.commercial.compute_period_comparison(self.dc)
            return {
                "cards": cards,
                "is_shop": not self.ai.any_table.covers_everything(),
                "system_title": self._system_title(brand, profile),
                "system_subtitle": brand["effective_subtitle"] if brand.get("subtitle") else profile.get("system_subtitle", "Store AI Executive Assistant"),
                "currency_symbol": curr,
                "suggested_questions": self._askable(profile.get("suggested_questions", [])),
                "total_revenue": cards[0].get("formatted_value", rev_fallback) if len(cards) > 0 else rev_fallback,
                "total_invoices": cards[1].get("formatted_value", "0 حركة") if len(cards) > 1 else "0 حركة",
                "total_stock": cards[2].get("formatted_value", "0 قطعة") if len(cards) > 2 else "0 قطعة",
                "low_stock_count": cards[3].get("formatted_value", "0 صنف") if len(cards) > 3 else "0 صنف",
                "branding": brand,
                "period_comparison": comparison,
                "privacy": self.privacy.get_status(),
                "license": self.license.get_status(),
                "raw": profile
            }
        except Exception as e:
            return {
                "total_revenue": "0.00",
                "total_invoices": "0 حركة بيع",
                "total_stock": "0 قطعة",
                "low_stock_count": "0 صنف بحاجة توريد",
                "cards": [],
                "error": str(e)
            }

    def _system_title(self, brand: Dict[str, Any], profile: Dict[str, Any]) -> str:
        if brand.get("company_name"):
            return brand["effective_title"]
        if self.language == "en" and profile.get("system_subtitle"):
            return profile["system_subtitle"]
        return profile.get("system_title", "لوحة إدارة المتجر الذكية")

    def get_active_source(self) -> Dict[str, Any]:
        """معلومات مصدر البيانات النشط حالياً والتحقق من صلاحيته"""
        cfg = self.dc.config
        source_type = cfg.get("source_type", "")
        file_path = cfg.get("file_path", "")
        
        has_valid_source = False
        if source_type in ["excel", "csv", "sqlite"]:
            has_valid_source = bool(file_path and os.path.exists(file_path))
        elif source_type in ["sqlserver", "postgres", "mysql"]:
            has_valid_source = bool(self.dc.get_connection())

        display_name = os.path.basename(file_path) if file_path else (source_type.upper() if source_type else "غير محدد")
        if source_type == "excel":
            type_label = "ملف Excel"
        elif source_type == "sqlite":
            type_label = "قاعدة SQLite"
        elif source_type == "csv":
            type_label = "ملف CSV"
        elif source_type:
            type_label = {"sqlserver": "SQL Server", "postgres": "PostgreSQL", "postgresql": "PostgreSQL", "mysql": "MySQL"}.get(source_type, source_type)
        else:
            type_label = "لا يوجد مصدر"

        cfg_cloud = cfg.get("cloud_config") or {}
        safe_cloud = {
            "db_type": cfg_cloud.get("db_type", source_type if source_type in ["sqlserver", "postgres", "mysql"] else "sqlserver"),
            "host": cfg_cloud.get("host", "localhost\\SQLEXPRESS"),
            "port": cfg_cloud.get("port", 1433),
            "database": cfg_cloud.get("database", ""),
            "username": cfg_cloud.get("username", ""),
        }

        return {
            "source_type": source_type,
            "file_path": file_path,
            "display_name": display_name,
            "type_label": type_label,
            "has_valid_source": has_valid_source,
            "status": "connected" if (has_valid_source and self.dc.get_connection()) else "disconnected",
            "cloud_config": safe_cloud,
        }

    def load_demo_data(self) -> Dict[str, Any]:
        """تحميل وتفعيل قاعدة بيانات المتجر النموذجية (Demo) فورياً"""
        try:
            demo_candidates = [
                os.path.join(get_app_root(), "data", "demo_store.xlsx"),
                os.path.join(get_app_root(), "_internal", "data", "demo_store.xlsx"),
                os.path.join(get_app_root(), "data", "fashion_store.xlsx"),
                os.path.join(get_app_root(), "_internal", "data", "fashion_store.xlsx"),
                os.path.join(get_app_root(), "data", "sample_retail_store.xlsx")
            ]
            demo_path = next((p for p in demo_candidates if os.path.exists(p)), None)
            if not demo_path:
                return {"success": False, "error": "ملف البيانات النموذجية غير متوفر"}
            
            return self.update_data_source("excel", demo_path)
        except Exception as e:
            return {"success": False, "error": str(e)}

    def get_daily_brief(self) -> Dict[str, Any]:
        """ملخص اليوم: يطلع أول ما يفتح صاحب المحل البرنامج، بدون ما يسأل"""
        try:
            self.dc.check_and_sync_live_changes()
            if not self.dc.engine:
                return {}
            say = (lambda ar, en: en) if self.language == "en" else (lambda ar, en: ar)
            brief = self.owner_answers.daily_brief(self.ai.detect_currency_symbol(), say) or {}
            if brief:
                brief["questions"] = [say(*q) for q in (("شو لازم أطلب هالأسبوع؟", "What should I order this week?"),
                                                         ("وين عم بخسر مصاري؟", "Where am I losing money?"),
                                                         ("توقع مبيعات الشهر الجاي", "Forecast next month's sales"),
                                                         ("قديش أعمل خصم على الراكد؟", "How much discount on slow stock?"))]
            return brief
        except Exception as e:
            print(f"[StoreAI] daily brief note: {type(e).__name__}: {e}")
            return {}

    def get_ai_status(self) -> Dict[str, Any]:
        """حالة محرك الذكاء الاصطناعي المحلي"""
        try:
            status_text, status_color = self.ai.get_ai_status()
            return {
                "text": status_text,
                "color": status_color,
                "is_local": True
            }
        except Exception as e:
            return {
                "text": f"تعذر تشغيل المحرك: {str(e)[:60]}",
                "color": "#FF453A",
                "is_local": False,
                "error": str(e)
            }

    def test_ai_connection(self) -> Dict[str, Any]:
        """فحص واختبار استجابة محرك الذكاء الاصطناعي المحلي فورياً"""
        try:
            status_text, status_color = self.ai.get_ai_status()
            llama = self.ai._get_llama()
            if not llama:
                return {"success": False, "text": status_text, "color": status_color, "error": "الذكاء الاصطناعي مش شغال. الحسابات شغالة، بس الأسئلة المفتوحة لأ."}
            t0 = datetime.now()
            self.ai._safe_chat_completion(llama, messages=[{"role": "user", "content": "Say: ready"}], max_tokens=8, temperature=0.0)
            latency = (datetime.now() - t0).total_seconds()
            return {
                "success": True,
                "text": status_text,
                "color": status_color,
                "message": f"الذكاء الاصطناعي شغال، وجاوب خلال {latency:.1f} ثانية."
            }
        except Exception as e:
            return {
                "success": False,
                "text": "تعذر فحص المحرك",
                "color": "#FF453A",
                "error": str(e)
            }

    # ==========================
    # 2. استفسارات المدير والشات
    # ==========================
    def ask_ai(self, prompt: str, session_id: Optional[str] = None) -> Dict[str, Any]:
        """معالجة استفسار إداري عبر المحرك الذكي وتخزينه في جلسة المحادثة"""
        p = prompt.strip()
        if not p:
            return {"error": "النص المدخل فارغ"}

        # التحقق من الجلسة
        if not session_id or not self.sm.get_session(session_id):
            session_id = self.sm.active_session_id or self.sm.create_new_session("محادثة جديدة")

        lic = self.license.get_status()
        if not lic.get("is_active", True):
            return {
                "title": "انتهت الفترة التجريبية للنظام",
                "prompt": p,
                "scenario": "license_required",
                "metrics": [{"label": "بصمة الجهاز (HWID)", "value": lic.get("hwid", "")}],
                "table_headers": [],
                "table_rows": [],
                "deep_analysis": "يرجى تفعيل النسخة التجارية من لوحة الإعدادات للمتابعة.",
                "recommendations": [f"زود المزود ببصمة الجهاز ({lic.get('hwid', '')}) للحصول على مفتاح التفعيل."],
                "sql_query": "",
                "sql": "",
                "row_count": 0,
                "data": [],
            }

        # 1. تسجيل رسالة المستخدم
        self.sm.add_message(session_id, sender="user", text=p)

        # 2. تشغيل المحرك الذكي
        try:
            self.dc.check_and_sync_live_changes()
            self.ai.set_session(session_id)
            report = self.ai.process_manager_request(p)
            if self.privacy.is_locked() and self._reads_locked_data(report.get("sql", ""), report.get("table_headers")):
                report = self._locked_report(p)
            
            # 3. تسجيل رد الذكاء الاصطناعي
            self.sm.add_message(
                session_id,
                sender="ai",
                text=report.get("title", "تقرير إداري"),
                payload=report
            )
            return report
        except Exception as e:
            err_report = {
                "title": "تنبيه أثناء معالجة الاستعلام",
                "prompt": p,
                "scenario": "error",
                "metrics": [],
                "table_headers": [],
                "table_rows": [],
                "deep_analysis": f"تعذر استكمال التحليل بسبب: {str(e)}",
                "recommendations": ["يرجى التأكد من صحة مصدر البيانات أو إعادة صياغة السؤال."],
                "sql_query": "",
                "sql": "",
                "row_count": 0,
                "data": []
            }
            self.sm.add_message(session_id, sender="ai", text="خطأ في المعالجة", payload=err_report)
            return err_report

    # ==========================
    # 3. إدارة جلسات المحادثة
    # ==========================
    def get_sessions(self) -> List[Dict[str, Any]]:
        """قائمة بكافة الجلسات المحفوظة"""
        return self.sm.get_all_sessions()

    def switch_session(self, session_id: str) -> Dict[str, Any]:
        """تفعيل جلسة معينة وإرجاع كامل محتواها"""
        self.sm.set_active_session(session_id)
        return self._mask_session(self.sm.get_session(session_id))

    def new_session(self) -> Dict[str, Any]:
        """بدء جلسة عمل جديدة فارغة"""
        new_id = self.sm.create_new_session("محادثة جديدة")
        return self.sm.get_session(new_id) or {}

    def delete_session(self, session_id: str) -> Dict[str, Any]:
        """حذف جلسة محادثة معينة"""
        self.sm.delete_session(session_id)
        active = self.sm.get_active_session()
        return {
            "success": True,
            "sessions": self.sm.get_all_sessions(),
            "active_session": self._mask_session(active)
        }

    def clear_all_sessions(self) -> Dict[str, Any]:
        """مسح كامل سجل المحادثات والبدء من جديد"""
        self.sm.clear_all_sessions()
        active = self.sm.get_active_session()
        return {
            "success": True,
            "sessions": self.sm.get_all_sessions(),
            "active_session": self._mask_session(active)
        }

    # ==========================
    # 4. الرسوم البيانية والتحليل المالي
    # ==========================
    def _sales_charts(self) -> Optional[Dict[str, Any]]:
        """رسوم المبيعات من نفس تعريفات الشات، حتى تتطابق الأرقام بينهما.
        Kept until the data changes: each one adds up every sale row, seconds on a few million of them"""
        self.dc.check_and_sync_live_changes()
        key = (self.dc.data_version, id(self.dc.engine))
        kept = getattr(self, "_charts_kept", None)
        if kept and kept[0] == key:
            return copy.deepcopy(kept[1])
        charts = self._sales_charts_now()
        self._charts_kept = (key, copy.deepcopy(charts))
        return charts

    def _sales_charts_now(self) -> Optional[Dict[str, Any]]:
        months = self.ai.metrics.breakdown("revenue", ("month",))[-12:]
        if not months:
            return None
        last_day = self.ai.metrics.latest_date()
        if last_day and (last_day + timedelta(days=1)).month == last_day.month:
            # شهر غير مكتمل: نوضحه حتى لا يبدو نزولاً في المبيعات
            months[-1] = (f"{months[-1][0]} (حتى يوم {last_day.day})", months[-1][1])
        products = self.ai.metrics.breakdown("units", ("product",), top_n=6)
        by, cats = next(((d, c) for d in ("category", "dept", "branch") if (c := self.ai.metrics.breakdown("revenue", (d,)))), ("", []))
        if len(cats) > 7:
            cats = cats[:6] + [("أخرى", round(sum(v for _, v in cats[6:]), 2))]
        shorten = lambda n: n[:36] + "..." if len(n) > 38 else n  # noqa: E731
        return {
            "sales_trend": {"labels": [n for n, _ in months], "data": [v for _, v in months]},
            "top_products": {"labels": [shorten(n) for n, _ in products], "data": [int(v) if v.is_integer() else v for _, v in products]},
            "categories": {"labels": [n for n, _ in cats], "data": [v for _, v in cats], "by": by},
        }

    def get_charts_data(self) -> Dict[str, Any]:
        """تجهيز بيانات الرسوم البيانية المتكيفة مع أي جدول (المبيعات أو الألعاب أو المخزون العام)"""
        charts = self._sales_charts()
        if not charts and not self.ai.metrics.example_questions():
            charts = self.ai.any_table.charts(hidden=lambda name: self.privacy.is_locked() and self.privacy.is_sensitive_column(name))
        if charts:
            return charts

        tables = self.dc.get_discovered_tables()
        if not tables:
            return {"sales_trend": {"labels": [], "data": []}, "top_products": {"labels": [], "data": []}, "categories": {"labels": [], "data": []}}

        sales_keywords = ["order", "sale", "invoice", "مبيعات", "فواتير", "طلبيات", "طلبات"]
        sales_tbl_info = next((t for t in tables if any(k in t["name"].lower() for k in sales_keywords)), tables[0])
        sales_tbl = sales_tbl_info["name"]
        s_cols = sales_tbl_info["columns"]
        dialect = getattr(self.dc.engine.dialect, "name", "sqlite") if self.dc.engine else "sqlite"
        q_tbl = self.dc._quote_identifier(sales_tbl)

        date_col = next((c for c in s_cols if any(k in c.lower() for k in ["date", "time", "created", "release", "تاريخ", "يوم", "وقت", "اصدار"])), None)
        amount_col = next((c for c in s_cols if any(k in c.lower() for k in ["إجمالي", "total", "net", "amount", "مبلغ", "subtotal", "sales", "revenue"])), None)
        if not amount_col:
            amount_col = next((c for c in s_cols if any(k in c.lower() for k in ["price", "سعر", "positive_ratings", "ratings", "score", "playtime", "customers"])), None)

        bad_name_tokens = ["id", "code", "branch", "category", "dept", "genre", "platform", "payment", "كود", "فرع", "قسم", "تصنيف", "منصة"]
        name_col = next(
            (c for c in s_cols if any(k in c.lower() for k in ["product_name", "item_name", "title", "name", "item", "product", "اسم", "موديل", "صنف", "وصف", "عنوان"]) and not any(b in c.lower() for b in bad_name_tokens)),
            None,
        )
        if not name_col:
            name_col = next((c for c in s_cols if any(k in c.lower() for k in ["name", "title", "item", "product", "اسم", "موديل", "صنف"])), None)

        qty_col = next((c for c in s_cols if any(k in c.lower() for k in ["qty", "quantity", "stock", "الكمية", "كمية", "عدد", "positive_ratings", "ratings", "score", "playtime", "customers"])), None)
        if not qty_col and amount_col != name_col:
            qty_col = amount_col

        cat_col = next(
            (c for c in s_cols if c != name_col and any(k in c.lower() for k in ["category", "dept", "department", "genre", "platform", "type", "branch", "قسم", "تصنيف", "فئة", "نوع", "منصة", "فرع"])),
            None,
        )

        # 1. الاتجاه الزمني / السلاسل التاريخية
        trend_labels: List[str] = []
        trend_data: List[float] = []
        if date_col and (amount_col or qty_col):
            t_metric = amount_col or qty_col
            q_d = self.dc._quote_identifier(date_col)
            q_m = self.dc._quote_identifier(t_metric)
            if dialect == "mssql":
                sql_trend = (
                    f"SELECT CONVERT(VARCHAR(7), {q_d}, 120) AS period, "
                    f"ROUND(SUM({q_m}), 2) AS total_rev FROM {q_tbl} "
                    f"WHERE {q_d} IS NOT NULL GROUP BY CONVERT(VARCHAR(7), {q_d}, 120) ORDER BY period ASC"
                )
            else:
                sql_trend = (
                    f"SELECT SUBSTR({q_d}, 1, 7) AS period, ROUND(SUM({q_m}), 2) AS total_rev "
                    f"FROM {q_tbl} WHERE {q_d} IS NOT NULL AND CAST({q_d} AS TEXT) != '' "
                    f"GROUP BY period ORDER BY period ASC"
                )
            try:
                _, rows, err = self.dc.execute_query(sql_trend)
                if not err:
                    for r in rows[-12:]:
                        trend_labels.append(str(r.get("period", "")))
                        trend_data.append(float(r.get("total_rev", 0.0) or 0.0))
            except Exception as e:
                print("Trend error:", e)

        # 2. أعلى 6 عناصر / منتجات
        top_labels: List[str] = []
        top_data: List[float] = []
        if name_col:
            q_n = self.dc._quote_identifier(name_col)
            metric_expr = f"SUM({self.dc._quote_identifier(qty_col)})" if qty_col else "COUNT(*)"
            top_prefix = "TOP 6 " if dialect == "mssql" else ""
            top_suffix = "" if dialect == "mssql" else " LIMIT 6"
            sql_top = (
                f"SELECT {top_prefix}{q_n} AS prod_name, {metric_expr} AS total_sold "
                f"FROM {q_tbl} WHERE {q_n} IS NOT NULL GROUP BY {q_n} ORDER BY total_sold DESC{top_suffix}"
            )
            try:
                _, rows, err = self.dc.execute_query(sql_top)
                if not err:
                    for r in rows:
                        p_name = str(r.get("prod_name", ""))
                        short_name = p_name[:22] + "..." if len(p_name) > 24 else p_name
                        top_labels.append(short_name)
                        val = float(r.get("total_sold", 0) or 0)
                        top_data.append(int(val) if val.is_integer() else round(val, 2))
            except Exception:
                pass

        # 3. التوزيع حسب الفئة / النوع / القسم
        cat_labels: List[str] = []
        cat_data: List[float] = []
        if cat_col:
            q_c = self.dc._quote_identifier(cat_col)
            c_metric_expr = f"ROUND(SUM({self.dc._quote_identifier(amount_col)}), 2)" if amount_col else "COUNT(*)"
            top_prefix = "TOP 6 " if dialect == "mssql" else ""
            top_suffix = "" if dialect == "mssql" else " LIMIT 6"
            sql_cat = (
                f"SELECT {top_prefix}{q_c} AS cat_name, {c_metric_expr} AS total_rev "
                f"FROM {q_tbl} WHERE {q_c} IS NOT NULL GROUP BY {q_c} ORDER BY total_rev DESC{top_suffix}"
            )
            try:
                _, rows, err = self.dc.execute_query(sql_cat)
                if not err:
                    for r in rows:
                        cat_labels.append(str(r.get("cat_name", "")))
                        cat_data.append(float(r.get("total_rev", 0.0) or 0.0))
            except Exception:
                pass

        return {
            "sales_trend": {"labels": trend_labels, "data": trend_data},
            "top_products": {"labels": top_labels, "data": top_data},
            "categories": {"labels": cat_labels, "data": cat_data}
        }

    def generate_custom_chart(self, prompt: str) -> Dict[str, Any]:
        """توليد رسم بياني تفاعلي ومقارنة ذكية حسب طلب المستخدم عبر Qwen 3"""
        try:
            chart = self.ai.generate_custom_chart(prompt)
            if self.privacy.is_locked() and chart.get("success") and self._reads_locked_data(chart.get("sql", ""), [chart.get("metric_name", "")]):
                return {"success": False, "error": "هذا الرسم بيعتمد على التكلفة أو الأرباح، وهي مخفية بوضع الموظف. افتح وضع المدير برمز الـ PIN."}
            return chart
        except Exception as e:
            return {"success": False, "error": str(e)}

    # ==========================
    # 5. تنبيهات النواقص وإعادة التوريد
    # ==========================
    def get_low_stock(self) -> Dict[str, Any]:
        """استرجاع قائمة الأصناف والقطع التي وصلت إلى حد النفاد أو نفدت تماماً"""
        try:
            self.dc.check_and_sync_live_changes()
            items = self.dc.check_low_stock()
            items = self.privacy.mask_low_stock_items(items)
            return {
                "items": items,
                "count": len(items),
                "privacy_locked": self.privacy.is_locked(),
            }
        except Exception as e:
            return {"items": [], "count": 0, "error": str(e)}

    # ==========================
    # 6. استعراض الجداول والبيانات
    # ==========================
    def get_explorer_tables(self) -> List[str]:
        """إرجاع أسماء كافة الجداول المتوفرة في مركز البيانات"""
        try:
            return self.dc.get_table_names()
        except Exception:
            return []

    def get_table_data(self, table_name: str, limit: int = 100, offset: int = 0) -> Dict[str, Any]:
        """استعراض بيانات جدول محدد مع التحقق من القائمة البيضاء ودعم Pagination والعدد الكلي"""
        try:
            valid_tables = self.dc.get_table_names()
            if not table_name or table_name not in valid_tables:
                return {
                    "table_name": table_name,
                    "columns": [],
                    "rows": [],
                    "total_rows": 0,
                    "total_table_rows": 0,
                    "offset": 0,
                    "limit": limit,
                    "error": f"الجدول '{table_name}' غير موجود أو غير مصرح باستعراضه."
                }

            safe_limit = max(1, min(int(limit or 100), 1000))
            safe_offset = max(0, int(offset or 0))
            q_tbl = self.dc._quote_identifier(table_name)

            # حساب العدد الكلي للصفوف في الجدول
            total_table_rows = 0
            _, cnt_rows, cnt_err = self.dc.execute_query(f"SELECT COUNT(*) AS cnt FROM {q_tbl}")
            if not cnt_err and cnt_rows:
                total_table_rows = int(cnt_rows[0].get("cnt", 0) or 0)

            dialect = getattr(self.dc.engine.dialect, "name", "sqlite") if self.dc.engine else "sqlite"
            if dialect == "mssql":
                sql = (
                    f"SELECT * FROM {q_tbl} ORDER BY (SELECT NULL) "
                    f"OFFSET {safe_offset} ROWS FETCH NEXT {safe_limit} ROWS ONLY"
                )
            else:
                sql = f"SELECT * FROM {q_tbl} LIMIT {safe_limit} OFFSET {safe_offset}"

            columns, rows, err = self.dc.execute_query(sql)
            if err and dialect == "mssql" and safe_offset == 0:
                columns, rows, err = self.dc.execute_query(f"SELECT TOP {safe_limit} * FROM {q_tbl}")

            if err:
                return {
                    "table_name": table_name,
                    "columns": [],
                    "rows": [],
                    "total_rows": 0,
                    "total_table_rows": total_table_rows,
                    "offset": safe_offset,
                    "limit": safe_limit,
                    "error": err,
                }

            if rows:
                if not columns and len(rows) > 0:
                    columns = list(rows[0].keys())
                data_rows = []
                for r in rows:
                    row_vals = []
                    for c in columns:
                        v = r.get(c)
                        if isinstance(v, float):
                            row_vals.append(f"{v:,.2f}")
                        elif v is None:
                            row_vals.append("-")
                        else:
                            row_vals.append(str(v))
                    data_rows.append(row_vals)
                masked_cols, masked_rows = self.privacy.mask_table_response(columns, data_rows)
                return {
                    "table_name": table_name,
                    "columns": masked_cols,
                    "rows": masked_rows,
                    "total_rows": len(rows),
                    "total_table_rows": total_table_rows or len(rows),
                    "offset": safe_offset,
                    "limit": safe_limit,
                    "privacy_locked": self.privacy.is_locked(),
                }
            return {
                "table_name": table_name,
                "columns": columns or [],
                "rows": [],
                "total_rows": 0,
                "total_table_rows": total_table_rows,
                "offset": safe_offset,
                "limit": safe_limit,
            }
        except Exception as e:
            return {"table_name": table_name, "columns": [], "rows": [], "total_rows": 0, "total_table_rows": 0, "error": str(e)}

    # ==========================
    # 7. تغيير وربط مصدر البيانات (Setup Wizard)
    # ==========================
    @staticmethod
    def _normalize_cloud_config(source_type: str, cloud_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        default_ports = {"sqlserver": 1433, "postgres": 5432, "mysql": 3306}
        raw = dict(cloud_config or {})
        db_type = (raw.get("db_type") or source_type or "sqlserver").strip().lower()
        raw_port = raw.get("port")
        try:
            port = int(raw_port) if raw_port not in (None, "") else default_ports.get(db_type, 1433)
        except (TypeError, ValueError):
            port = default_ports.get(db_type, 1433)
        return {
            "db_type": db_type,
            "host": str(raw.get("host") or "localhost").strip(),
            "port": port,
            "database": str(raw.get("database") or "").strip(),
            "username": str(raw.get("username") or "").strip(),
            "password": str(raw.get("password") or ""),
        }

    def test_data_connection(
        self,
        source_type: str,
        file_path: str = "",
        cloud_config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """اختبار الاتصال بمصدر البيانات بدون تعديل الإعدادات النشطة أو config.json"""
        probe = None
        try:
            src_type = (source_type or "").strip().lower()
            clean_cloud = self._normalize_cloud_config(src_type, cloud_config)
            if src_type in ("sqlserver", "postgres", "mysql"):
                src_type = clean_cloud["db_type"]

            active_file = self.dc.config.get("file_path", "") or ""
            if (
                src_type in ("excel", "csv")
                and file_path
                and active_file
                and os.path.exists(file_path)
                and os.path.abspath(file_path) == os.path.abspath(active_file)
                and self.dc.get_connection()
            ):
                tables = self.dc.get_table_names()
                return {
                    "success": True,
                    "tables": tables,
                    "table_count": len(tables),
                    "message": f"الاتصال بالملف النشط سليم (تم اكتشاف {len(tables)} جدول).",
                }

            if src_type == "csv" and file_path and os.path.exists(file_path) and os.path.getsize(file_path) > LARGE_FILE:
                head = CsvFile(file_path)  # الفحص ما بيستاهل قراءة الملف كله
                if len(head.head) < 2:
                    return {"success": False, "error": "الملف فاضي أو ما فيه جدول بيانات."}
                return {"success": True, "tables": [], "table_count": 1, "message": f"الملف سليم وحجمه {head.size / 1024 ** 3:.1f} غيغا. قراءته أول مرة ممكن تاخذ عدة دقائق."}

            probe = UniversalDataConnector.__new__(UniversalDataConnector)
            probe.reset_state(config={"source_type": src_type, "file_path": file_path, "cloud_config": clean_cloud})
            ok, msg = probe.connect()
            if not ok:
                return {"success": False, "error": msg}

            tables = probe.get_table_names()
            return {
                "success": True,
                "tables": tables,
                "table_count": len(tables),
                "message": f"{msg} (تم اكتشاف {len(tables)} جدول).",
            }
        except Exception as e:
            return {"success": False, "error": f"فشل اختبار الاتصال: {str(e)}"}
        finally:
            if probe is not None:
                probe.close()

    def update_data_source(self, source_type: str, file_path: str = "", cloud_config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """تحديث مصدر البيانات في config.json وإعادة الاتصال الذاتي وتشغيل استكشاف الذكاء الاصطناعي"""
        prev_cfg = dict(self.dc.config)
        try:
            norm_cloud = self._normalize_cloud_config(source_type, cloud_config)
            effective_type = norm_cloud["db_type"] if source_type in ("sqlserver", "postgres", "mysql") else source_type
            cfg = {
                "source_type": effective_type,
                "file_path": file_path,
                "cloud_config": norm_cloud,
                "column_roles": prev_cfg.get("column_roles") or {},
            }
            self.dc.config = cfg
            ok, msg = self.dc.connect()
            if not ok:
                self.dc.config = prev_cfg
                try:
                    self.dc.connect()
                except Exception:
                    pass
                return {"success": False, "error": msg}

            self.dc.save_config(cfg)
            self.ai.reload_config()

            # تشغيل استكشاف وتحليل الذكاء الاصطناعي فورياً على البيانات الجديدة
            profile = self.ai.profile_database(force_refresh=True)
            kpis = self.get_kpis()
            source = self.get_active_source()
            return {
                "success": True,
                "message": f"انربطت البيانات وصارت جاهزة: {source['display_name']}",
                "profile": profile,
                "kpis": kpis,
                "source": source
            }
        except Exception as e:
            self.dc.config = prev_cfg
            try:
                self.dc.connect()
            except Exception:
                pass
            return {
                "success": False,
                "error": f"فشل الاتصال بمصدر البيانات: {str(e)}"
            }

    def get_load_progress(self) -> Dict[str, Any]:
        """وين وصلت قراءة الملف الكبير. بترجع فوراً حتى والقراءة شغالة"""
        return self.dc.load_progress()

    def cancel_loading(self) -> Dict[str, Any]:
        self.dc.cancel_load()
        return {"success": True}

    def get_data_state(self) -> Dict[str, Any]:
        """تسأل عنها الشاشة كل كم ثانية: إذا زاد رقم النسخة معناه في بيانات جديدة"""
        try:
            self.dc.check_and_sync_live_changes()
        except Exception as e:
            self.dc.sync_error = str(e)
        return self.dc.sync_state()

    KIND_LABELS = {"sales": "مبيعات", "daily": "ملخص مبيعات يومي", "stock": "أصناف ومخزون", "items": "أصناف مأخوذة من المبيعات", "purchases": "مشتريات أو مصاريف", "activity": "مشاهدات وسلة", "other": "بيانات إضافية", "": "بيانات عامة"}

    def get_import_report(self) -> Dict[str, Any]:
        """كيف فهم البرنامج البيانات المربوطة: نوع كل جدول ومن وين انقرأ ومعنى كل عمود وما تم تنظيفه"""
        source_of = {"sales": self.dc.sources.get("sales", ""), "purchases": self.dc.sources.get("purchases", "")}
        if self.dc.sources.get("returns"):
            source_of["sales"] += f" − {self.dc.sources['returns']}"
        tables = [{**t, "kind_label": self.KIND_LABELS.get(t["kind"], ""), "source": source_of.get(t["kind"], "")} for t in self.dc.imported_tables if t["kind"] != "other"]
        is_file = self.dc.config.get("source_type") in ("excel", "csv")
        if not is_file:  # العمود المحسوب (مثل الصافي) ليس له عمود واحد بالقاعدة، فلا يمكن تغيير معناه
            tables = [{**t, "columns": [c for c in t["columns"] if "." in c["original"] and "+" not in c["original"]]} for t in tables]
        return {"tables": tables, "is_file": is_file, "roles": [{"id": k, "label": v} for k, v in ROLE_LABELS.items()]}

    def save_column_roles(self, roles: Dict[str, str]) -> Dict[str, Any]:
        """حفظ تصحيح المستخدم لمعاني أعمدة المصدر النشط وإعادة قراءته (المفتاح: اسم العمود كما هو في المصدر)"""
        path = self.dc.config.get("file_path", "")
        if not self.dc.imported_tables:
            return {"success": False, "error": "البيانات المربوطة شكلها معروف للبرنامج، وما بتحتاج تصحيح."}
        if self.privacy.is_locked():  # otherwise a cost column could be renamed to a visible one
            return {"success": False, "error": "افتح وضع المدير برمز الـ PIN حتى تغيّر معاني الأعمدة."}
        clean = {str(k): str(v) for k, v in (roles or {}).items() if v in ROLE_LABELS}
        is_file = self.dc.config.get("source_type") in ("excel", "csv")
        if not is_file:  # ما تغيّر فقط، لأن نفس العمود قد يظهر بأكثر من جدول
            now = {c["original"]: c["role"] for t in self.dc.imported_tables for c in t["columns"]}
            clean = {**self.dc._column_roles(), **{k: v for k, v in clean.items() if now.get(k) != v}}
        key, saved = self.dc.source_key(), dict(self.dc.config.get("column_roles") or {})
        before = dict(self.dc.config)
        self.dc.config = {**before, "column_roles": {**saved, key: clean}}
        result = self.update_data_source(before["source_type"], path, before.get("cloud_config"))
        if not result.get("success"):
            self.dc.config = before
        return result

    def open_file_dialog(self, file_type: str = "") -> Optional[str]:
        """فتح نافذة اختيار ملف محلية مخصصة بحسب نوع المصدر المحدد (Excel, SQLite, CSV)"""
        t = (file_type or "").strip().lower()

        # تحديد مرشح الملفات بدقة حسب اختيار المستخدم
        if t == "excel":
            pywebview_filter = ('Excel Files (*.xlsx;*.xls)',)
            tk_filter = [("Excel Files (*.xlsx;*.xls)", "*.xlsx;*.xls")]
            title_text = self._say("اختر ملف Excel (.xlsx / .xls)")
        elif t == "sqlite":
            pywebview_filter = ('SQLite Databases (*.db;*.sqlite;*.sqlite3)',)
            tk_filter = [("SQLite Databases (*.db;*.sqlite;*.sqlite3)", "*.db;*.sqlite;*.sqlite3")]
            title_text = self._say("اختر قاعدة بيانات SQLite (.db / .sqlite)")
        elif t == "csv":
            pywebview_filter = ('CSV Files (*.csv)',)
            tk_filter = [("CSV Files (*.csv)", "*.csv")]
            title_text = self._say("اختر ملف CSV (.csv)")
        else:
            pywebview_filter = ('Data Files (*.xlsx;*.xls;*.db;*.sqlite;*.csv)', 'All Files (*.*)')
            tk_filter = [
                ("Data Files", "*.xlsx;*.xls;*.db;*.sqlite;*.csv"),
                ("All Files", "*.*")
            ]
            title_text = self._say("اختر ملف قاعدة البيانات أو البيانات")

        try:
            if self._window:
                import webview
                res = self._window.create_file_dialog(
                    webview.OPEN_DIALOG,
                    allow_multiple=False,
                    file_types=pywebview_filter
                )
                if res and len(res) > 0:
                    return res[0]
        except Exception as e:
            print(f"[StoreAI] pywebview file dialog notice: {e}")

        # Fallback to tkinter filedialog
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            selected = filedialog.askopenfilename(
                title=title_text,
                filetypes=tk_filter
            )
            root.destroy()
            return selected if selected else None
        except Exception as e:
            print(f"[StoreAI] Error in open_file_dialog: {e}")
            return None

    # ==========================
    # 8. تصدير التقارير إلى Excel و PDF
    # ==========================
    def _resolve_export_path(self, title: str, ext: str, prefix: str = "تقرير") -> tuple:
        prefix = self._say(prefix)
        user_downloads = os.path.join(os.path.expanduser("~"), "Downloads")
        if not os.path.exists(user_downloads):
            user_downloads = os.path.join(os.path.expanduser("~"), "Desktop")
        os.makedirs(user_downloads, exist_ok=True)
        clean_title = re.sub(r'[^\w\s-]', '', title or prefix).strip().replace(" ", "_") or prefix
        time_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{prefix}_{clean_title}_{time_tag}.{ext.lstrip('.')}"
        return filename, os.path.join(user_downloads, filename)

    @staticmethod
    def _open_file_safe(path: str) -> None:
        try:
            os.startfile(path)
        except Exception:
            pass

    @staticmethod
    def _find_arabic_ttf_pair() -> tuple:
        win_fonts = os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts")
        candidates = [
            (os.path.join(win_fonts, "arial.ttf"), os.path.join(win_fonts, "arialbd.ttf")),
            (os.path.join(win_fonts, "tahoma.ttf"), os.path.join(win_fonts, "tahomabd.ttf")),
            (os.path.join(win_fonts, "segoeui.ttf"), os.path.join(win_fonts, "segoeuib.ttf")),
        ]
        candidates += [  # Linux servers
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            ("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf", "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf"),
            ("/usr/share/fonts/truetype/freefont/FreeSans.ttf", "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"),
        ]
        for reg, bold in candidates:
            if os.path.exists(reg):
                return reg, bold if os.path.exists(bold) else reg
        return None, None

    @staticmethod
    def _write_excel(df, path: str) -> None:
        """جدول مرتب: ترويسة واضحة ثابتة، أعمدة على قد محتواها، والورقة من اليمين إذا الأعمدة عربية"""
        import pandas as pd
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter
        df = df.map(lambda v: v.replace("\u2068", "").replace("\u2069", "") if isinstance(v, str) else v)
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            df.to_excel(writer, index=False)
            sheet = next(iter(writer.sheets.values()))
            sheet.sheet_view.rightToLeft = any(re.search("[\u0600-\u06ff]", str(c)) for c in df.columns)
            sheet.freeze_panes = "A2"
            for i, column in enumerate(df.columns, 1):
                sheet.cell(1, i).font = Font(bold=True, color="FFFFFF")
                sheet.cell(1, i).fill = PatternFill("solid", fgColor="123D31")
                widest = max([len(str(column)), *(len(str(v)) for v in df.iloc[:200, i - 1])])
                sheet.column_dimensions[get_column_letter(i)].width = min(max(widest + 3, 10), 48)
                for row in range(2, sheet.max_row + 1):
                    if isinstance(sheet.cell(row, i).value, float):
                        sheet.cell(row, i).number_format = "#,##0.00"

    @staticmethod
    def _numbers_for_excel(df):
        """الأرقام المكتوبة نص مثل 41,096.50 بترجع أرقام حتى تنجمع بالإكسل. عمود فيه كود بأوله صفر بيضل نص"""
        number = re.compile(r"-?(0|[1-9]\d{0,2}(,\d{3})+|[1-9]\d{0,11})(\.\d+)?")
        for i in range(df.shape[1]):
            values = df.iloc[:, i]
            written = [v for v in values if isinstance(v, str)]
            if written and all(number.fullmatch(v) for v in written):
                df.isetitem(i, [(float if "." in v else int)(v.replace(",", "")) if isinstance(v, str) else v for v in values])
        return df

    def export_excel(self, title: str, headers: List[str], rows: List[List[Any]]) -> Dict[str, Any]:
        """تصدير أي جدول تقرير إداري مباشرة إلى ملف Excel منسق"""
        try:
            import pandas as pd
            df = self._numbers_for_excel(pd.DataFrame(rows, columns=headers))
            filename, out_path = self._resolve_export_path(title, "xlsx", prefix="تقرير")
            self._write_excel(df, out_path)
            self._open_file_safe(out_path)
            return {
                "success": True,
                "file_path": out_path,
                "message": f"تم تصدير التقرير بنجاح إلى: {filename}"
            }
        except Exception as e:
            return {
                "success": False,
                "error": f"فشل تصدير الإكسل: {str(e)}"
            }

    EXPORT_ROWS = 200_000  # ملف Excel أكبر من هيك بياخذ دقائق وبيعلّق عند فتحه

    def export_explorer_excel(self, table_name: str) -> Dict[str, Any]:
        """تصدير كامل صفوف الجدول المحدد من مستعرض الجداول إلى Excel دون حد الـ 100 صف"""
        try:
            valid_tables = self.dc.get_table_names()
            if not table_name or table_name not in valid_tables:
                return {"success": False, "error": f"الجدول '{table_name}' غير موجود أو غير مصرح بتصديره."}

            q_tbl = self.dc._quote_identifier(table_name)
            total = next((t["rows"] for t in self.dc.imported_tables if t["name"] == table_name), 0)
            many = total > self.EXPORT_ROWS
            columns, rows, err = self.dc.execute_query(f"SELECT * FROM {q_tbl}" + (f" LIMIT {self.EXPORT_ROWS}" if many else ""))
            if err:
                return {"success": False, "error": f"تعذر قراءة بيانات الجدول: {err}"}

            import pandas as pd
            if self.privacy.is_locked() and rows:
                masked_dicts = []
                for r in rows:
                    masked_dicts.append({
                        k: ("••••" if self.privacy.is_sensitive_column(k) else v)
                        for k, v in r.items()
                    })
                df = pd.DataFrame(masked_dicts)
            else:
                df = pd.DataFrame(rows) if rows else pd.DataFrame(columns=columns)
            if columns and not df.empty and list(df.columns) != columns:
                df = df.reindex(columns=columns)
            filename, out_path = self._resolve_export_path(table_name, "xlsx", prefix="جدول")
            self._write_excel(df, out_path)
            self._open_file_safe(out_path)
            return {
                "success": True,
                "file_path": out_path,
                "rows_exported": len(df),
                "message": f"تم تصدير أول {len(df):,} صف من {total:,} إلى: {filename}" if many else f"تم تصدير كامل الجدول ({len(df)} صف) إلى: {filename}"
            }
        except Exception as e:
            return {"success": False, "error": f"فشل تصدير الجدول إلى Excel: {str(e)}"}

    def _create_branded_pdf(self, title: str, orientation: str = "P", language: str = ""):
        """مستند PDF باسم الشركة وشعارها: من اليمين بالعربي ومن اليسار بالإنجليزي"""
        from fpdf import FPDF

        reg_font, bold_font = self._find_arabic_ttf_pair()
        if not reg_font:
            raise RuntimeError("لم يتم العثور على خط عربي متوافق على النظام.")

        english = (language or self.language) == "en"
        brand = self.branding.get_branding()
        pdf = FPDF(orientation=orientation, unit="mm", format="A4")
        pdf.start_side = "L" if english else "R"
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()
        pdf.add_font("ArabicDoc", "", reg_font)
        pdf.add_font("ArabicDoc", "B", bold_font or reg_font)
        if english:
            pdf.set_text_shaping(use_shaping_engine=True)  # every cell takes the direction of its own text, so Arabic names stay right
        else:
            pdf.set_text_shaping(use_shaping_engine=True, direction="rtl", script="arab", language="ara")

        safe_title = str(title or "").strip() or ("Report" if english else "تقرير إداري")
        brand_label = brand["company_name"] or ("Store AI" if english else "مساعد المدير الذكي (Store AI)")
        top = pdf.get_y()
        if brand.get("has_custom_logo") and brand.get("logo_path"):
            try:
                pdf.image(brand["logo_path"], x=pdf.w - pdf.r_margin - 14 if english else pdf.l_margin, y=top, h=14)
            except Exception:
                pass
        pdf.set_text_color(*self.PDF_INK)
        pdf.set_font("ArabicDoc", "B", 17)
        pdf.cell(0, 9, self._pdf_text(safe_title), new_x="LMARGIN", new_y="NEXT", align=pdf.start_side)
        pdf.set_font("ArabicDoc", "", 9)
        pdf.set_text_color(*self.PDF_MUTED)
        created = datetime.now().strftime("%Y-%m-%d %H:%M")
        pdf.cell(0, 6, f"{brand_label} | {created}", new_x="LMARGIN", new_y="NEXT", align=pdf.start_side)
        # خطين تحت العنوان، مثل إقفال الحساب بدفتر المحاسبة
        y = max(pdf.get_y() + 2, top + 16)
        pdf.set_draw_color(*self.PDF_PINE)
        pdf.set_line_width(0.5)
        pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
        pdf.set_line_width(0.2)
        pdf.line(pdf.l_margin, y + 1.2, pdf.w - pdf.r_margin, y + 1.2)
        pdf.set_y(y + 5)
        return pdf, safe_title

    PDF_INK, PDF_MUTED, PDF_PINE, PDF_PAPER, PDF_RULE = (23, 39, 31), (88, 108, 98), (18, 96, 74), (240, 245, 241), (205, 217, 209)

    @staticmethod
    def _pdf_text(value: Any) -> str:
        return re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf\u23f3\ufe0f\u2068\u2069]", "", str(value)).strip()

    @staticmethod
    def _pdf_number(value: Any) -> str:
        return "-" if value is None else f"{value:,.2f}" if isinstance(value, (int, float)) else str(value)

    def _pdf_heading(self, pdf, text: str) -> None:
        pdf.set_font("ArabicDoc", "B", 12.5)
        pdf.set_text_color(*self.PDF_PINE)
        pdf.cell(0, 9, self._pdf_text(text), new_x="LMARGIN", new_y="NEXT", align=pdf.start_side)

    def _pdf_paragraph(self, pdf, text: str) -> None:
        pdf.set_fill_color(*self.PDF_PAPER)
        pdf.set_text_color(*self.PDF_INK)
        pdf.set_font("ArabicDoc", "", 11)
        pdf.multi_cell(0, 7, self._pdf_text(text), align=pdf.start_side, fill=True, padding=(2, 3), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(4)

    @staticmethod
    def _pdf_widths(headers: List[str], rows: List[List[Any]]) -> tuple:
        """عمود الاسم بياخذ مساحة أكبر من عمود الرقم"""
        longest = [max([len(h)] + [len(str(r[i])) for r in rows]) for i, h in enumerate(headers)]
        return tuple(min(max(n, 9), 42) for n in longest)

    def _write_pdf_table(self, pdf, headers: List[str], rows: List[List[Any]]) -> None:
        from fpdf.fonts import FontFace

        if not headers or not rows:
            return
        rtl = pdf.start_side == "R"
        order = (lambda cells: list(reversed(cells))) if rtl else list
        pdf.set_font("ArabicDoc", "", 10)
        pdf.set_text_color(*self.PDF_INK)
        pdf.set_draw_color(*self.PDF_RULE)
        pdf.set_line_width(0.2)
        with pdf.table(
            text_align="RIGHT" if rtl else "LEFT",
            headings_style=FontFace(emphasis="BOLD", color=(255, 255, 255), fill_color=self.PDF_PINE),
            cell_fill_color=self.PDF_PAPER,
            cell_fill_mode="EVEN_ROWS",
            borders_layout="HORIZONTAL_LINES",
            col_widths=self._pdf_widths(order([str(h) for h in headers]), [order(list(r)[:len(headers)] + [""] * (len(headers) - len(r))) for r in rows[:100]]),
            line_height=7,
            padding=2,
        ) as tbl:
            h_row = tbl.row()
            for h in order([str(h) for h in headers]):
                h_row.cell(h if h else " ")
            for row in rows[:500]:
                r_obj = tbl.row()
                cells = list(row)[:len(headers)]
                for val in order(cells + [""] * (len(headers) - len(cells))):
                    # الخط العربي لا يحتوي الرموز التعبيرية، ووجودها يخرّب ترتيب الأرقام المجاورة
                    txt = "" if val is None else self._pdf_text(val)
                    r_obj.cell(txt if txt else " ")

    def export_pdf(
        self,
        title: str,
        headers: List[str],
        rows: List[List[Any]],
        summary: str = "",
        language: str = "",
    ) -> Dict[str, Any]:
        """تصدير تقرير إلى ملف PDF بلغة الجواب نفسه، أو بلغة الواجهة إذا مش محددة"""
        try:
            orientation = "L" if len(headers or []) > 4 else "P"
            pdf, safe_title = self._create_branded_pdf(title, orientation=orientation, language=language)

            if summary and str(summary).strip():
                self._pdf_paragraph(pdf, str(summary).strip())
            self._write_pdf_table(pdf, headers, rows)

            filename, out_path = self._resolve_export_path(safe_title, "pdf", prefix="تقرير")
            pdf.output(out_path)
            self._open_file_safe(out_path)
            return {
                "success": True,
                "file_path": out_path,
                "message": self._say(f"تم تصدير التقرير بصيغة PDF بنجاح إلى: {filename}")
            }
        except Exception as e:
            return {"success": False, "error": self._say(f"فشل تصدير ملف PDF: {str(e)}")}

    # ==========================
    # 9. حفظ صور الرسوم البيانية (Save As Dialog)
    # ==========================
    def save_chart_image(self, base64_data: str, filename_suggestion: str = "chart.png") -> Dict[str, Any]:
        """فتح نافذة Save As ليختار المستخدم بنفسه مكان واسم حفظ صورة الرسم البياني"""
        try:
            import base64
            if not filename_suggestion.lower().endswith(".png"):
                clean_name = f"{filename_suggestion}.png"
            else:
                clean_name = filename_suggestion
            clean_name = re.sub(r'[^\w\s\.-]', '', clean_name).strip().replace(" ", "_")

            file_path = None

            # 1. محاولة فتح نافذة حفظ عبر pywebview
            try:
                if self._window:
                    import webview
                    save_type = getattr(webview, 'SAVE_DIALOG', 30)
                    if hasattr(webview, 'FileDialog') and hasattr(webview.FileDialog, 'SAVE'):
                        save_type = webview.FileDialog.SAVE
                    res = self._window.create_file_dialog(
                        save_type,
                        save_filename=clean_name,
                        file_types=('PNG Images (*.png)',)
                    )
                    if res:
                        file_path = res if isinstance(res, str) else res[0]
            except Exception as e:
                print(f"[StoreAI] pywebview save dialog notice: {e}")

            # 2. في حال لم يُحدد المسار، استخدام tkinter filedialog كبديل موثوق 100%
            if not file_path:
                try:
                    import tkinter as tk
                    from tkinter import filedialog
                    root = tk.Tk()
                    root.withdraw()
                    root.attributes("-topmost", True)
                    selected = filedialog.asksaveasfilename(
                        title=self._say("اختر مكان حفظ الرسم البياني"),
                        initialfile=clean_name,
                        defaultextension=".png",
                        filetypes=[("PNG Image", "*.png"), ("All Files", "*.*")]
                    )
                    root.destroy()
                    if selected:
                        file_path = selected
                except Exception as e:
                    print(f"[StoreAI] tkinter save dialog error: {e}")

            # إذا ألغى المستخدم النافذة
            if not file_path:
                return {"success": False, "cancelled": True}

            # التأكد من امتداد .png
            if not file_path.lower().endswith(".png"):
                file_path = f"{file_path}.png"

            # فك تشفير بيانات base64 وكتابة الصورة
            if "," in base64_data:
                base64_data = base64_data.split(",", 1)[1]

            img_bytes = base64.b64decode(base64_data)
            with open(file_path, "wb") as f:
                f.write(img_bytes)

            return {
                "success": True,
                "file_path": file_path,
                "message": f"تم حفظ الرسم البياني بنجاح في:\n{file_path}"
            }
        except Exception as e:
            return {"success": False, "error": f"حدث خطأ أثناء حفظ الصورة: {str(e)}"}

    # ==========================
    # 10. اقتراحات الرسوم البيانية التفاعلية بالذكاء الاصطناعي
    # ==========================
    def get_chart_suggestions(self) -> List[str]:
        """استرجاع اقتراحات الرسوم البيانية والمقارنات الذكية المولدة تلقائياً بحسب بيانات المصدر النشط"""
        try:
            return self._askable(self.ai.get_dynamic_chart_suggestions())
        except Exception as e:
            print(f"[StoreAI] Error getting chart suggestions: {e}")
            return []

    # ==========================
    # 11. المزايا التجارية (الهوية، التدقيق، طلبات الشراء، التقرير التنفيذي، الترخيص والخصوصية)
    # ==========================
    def get_branding(self) -> Dict[str, Any]:
        return self.branding.get_branding()

    def pick_brand_logo(self) -> Dict[str, Any]:
        """فتح نافذة اختيار صورة شعار الشركة"""
        try:
            file_path = None
            try:
                if self._window:
                    import webview
                    res = self._window.create_file_dialog(
                        webview.OPEN_DIALOG,
                        allow_multiple=False,
                        file_types=('Image Files (*.png;*.jpg;*.jpeg;*.webp)',)
                    )
                    if res and len(res) > 0:
                        file_path = res[0]
            except Exception:
                pass
            if not file_path:
                import tkinter as tk
                from tkinter import filedialog
                root = tk.Tk()
                root.withdraw()
                root.attributes("-topmost", True)
                file_path = filedialog.askopenfilename(
                    title="اختر شعار المتجر أو الشركة",
                    filetypes=[("Image Files", "*.png;*.jpg;*.jpeg;*.webp;*.bmp")]
                )
                root.destroy()
            if not file_path:
                return {"success": False, "cancelled": True}
            return {"success": True, "path": file_path, "filename": os.path.basename(file_path)}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def save_branding(
        self,
        company_name: str = "",
        subtitle: str = "",
        logo_source_path: str = "",
        watermark_text: str = "",
        clear_logo: bool = False,
    ) -> Dict[str, Any]:
        return self.branding.save_branding(
            company_name=company_name,
            subtitle=subtitle,
            logo_source_path=logo_source_path or None,
            watermark_text=watermark_text,
            clear_logo=bool(clear_logo),
        )

    def reset_branding(self) -> Dict[str, Any]:
        return self.branding.reset_branding()

    def get_period_comparison(self) -> Dict[str, Any]:
        try:
            self.dc.check_and_sync_live_changes()
            return self.commercial.compute_period_comparison(self.dc)
        except Exception as e:
            return {"has_comparison": False, "error": str(e)}

    def get_smart_audit(self) -> Dict[str, Any]:
        """تشغيل رادار التدقيق الذكي مع احترام قفل خصوصية المدير للتكاليف"""
        try:
            self.dc.check_and_sync_live_changes()
            audit = self.commercial.run_smart_audit(self.dc, ai_engine=self.ai)
            if self.privacy.is_locked():
                audit["summary"].update({"frozen_capital_display": "••••", "frozen_capital": "••••"})
                safe_alerts = []
                for al in audit.get("alerts", []):
                    c = dict(al)
                    if c.get("type") in ("pricing_loss", "dead_stock"):
                        c["impact_value"] = None
                        c["detail"] = "تفاصيل التكلفة والربحية مخفية — افتح وضع المدير لعرضها."
                    safe_alerts.append(c)
                audit["alerts"] = safe_alerts
                audit["privacy_locked"] = True
            else:
                audit["privacy_locked"] = False
            return audit
        except Exception as e:
            return {"alerts": [], "summary": {"total_alerts": 0, "critical": 0, "warning": 0, "frozen_capital": 0.0}, "error": str(e)}

    def get_reorder_po(self, coverage_days: int = 14) -> Dict[str, Any]:
        """توليد قائمة طلب الشراء التوريدي مع احترام قفل الخصوصية لأسعار التكلفة"""
        try:
            self.dc.check_and_sync_live_changes()
            po = self.commercial.build_reorder_po(self.dc, coverage_days=coverage_days)
            if self.privacy.is_locked():
                po["privacy_locked"] = True
                po["estimated_total_cost"] = "••••"
                for it in po.get("items", []):
                    if it.get("cost_price") is not None:
                        it["cost_price"] = "••••"
                    if it.get("estimated_line_cost") is not None:
                        it["estimated_line_cost"] = "••••"
            else:
                po["privacy_locked"] = False
            return po
        except Exception as e:
            return {"coverage_days": coverage_days, "total_items": 0, "total_units_to_order": 0, "items": [], "error": str(e)}

    def export_reorder_po_excel(self, coverage_days: int = 14) -> Dict[str, Any]:
        po = self.get_reorder_po(coverage_days=coverage_days)
        items = po.get("items", [])
        if not items:
            return {"success": True, "nothing": True,
                    "message": self._say(f"ما في إشي لازم تطلبه هلأ: كل الأصناف بتكفي أكثر من {po.get('coverage_days', coverage_days)} يوم على سرعة بيعها.")}
        headers = ["الصنف", "الكود", "الفرع", "الرصيد الحالي", "السحب اليومي", "كمية الطلب المقترحة", "تكلفة الوحدة", "إجمالي الصنف"]
        headers = [self._say(h) for h in headers]
        rows = [
            [
                it.get("product_name", ""),
                it.get("product_code", ""),
                it.get("branch_name", ""),
                it.get("current_qty", 0),
                it.get("daily_burn_rate") if it.get("daily_burn_rate") is not None else "-",
                it.get("suggested_order_qty", 0),
                it.get("cost_price") if it.get("cost_price") is not None else "-",
                it.get("estimated_line_cost") if it.get("estimated_line_cost") is not None else "-",
            ]
            for it in items
        ]
        return self.export_excel(self._say(f"امر_شراء_توريد_{po['coverage_days']}_يوم"), headers, rows)

    def export_reorder_po_pdf(self, coverage_days: int = 14) -> Dict[str, Any]:
        po = self.get_reorder_po(coverage_days=coverage_days)
        items = po.get("items", [])
        if not items:
            return {"success": True, "nothing": True,
                    "message": self._say(f"ما في إشي لازم تطلبه هلأ: كل الأصناف بتكفي أكثر من {po.get('coverage_days', coverage_days)} يوم على سرعة بيعها.")}
        headers = [self._say(h) for h in ("الصنف", "الفرع", "الرصيد", "الكمية المطلوبة", "تكلفة الوحدة", "الإجمالي التقديري")]
        rows = [
            [
                it.get("product_name", ""),
                it.get("branch_name", ""),
                it.get("current_qty", 0),
                it.get("suggested_order_qty", 0),
                self._pdf_number(it.get("cost_price")),
                self._pdf_number(it.get("estimated_line_cost")),
            ]
            for it in items
        ]
        curr = self.ai.profile_database(force_refresh=False).get("currency_symbol", "")
        tot_cost = po.get("estimated_total_cost", 0)
        summary = (
            f"طلب شراء توريدي لتغطية {po['coverage_days']} يوم | عدد الأصناف: {po['total_items']} | "
            f"إجمالي الوحدات: {po['total_units_to_order']} | التكلفة التقديرية: {self._pdf_number(tot_cost)} {curr}".strip()
        )
        return self.export_pdf(self._say(f"أمر شراء موردين (تغطية {po['coverage_days']} يوم)"), headers, rows, summary=self._say(summary))

    def save_store_template(self) -> Dict[str, Any]:
        """The Excel template with the sheets and columns the program knows, saved to Downloads and opened to fill in"""
        root = get_app_root()
        found = next((p for p in (os.path.join(root, "web_ui", "assets", "store_template.xlsx"),
                                  os.path.join(root, "_internal", "web_ui", "assets", "store_template.xlsx"),
                                  os.path.join(getattr(sys, "_MEIPASS", root), "web_ui", "assets", "store_template.xlsx"))
                      if os.path.exists(p)), None)
        if not found:
            return {"success": False, "error": self._say("ما لقيت الملف النموذجي مع البرنامج.")}
        name, path = self._resolve_export_path(self._say("نموذج بيانات المحل"), "xlsx", prefix=self._say("نموذج"))
        try:
            shutil.copyfile(found, path)
        except OSError as e:
            return {"success": False, "error": f"{self._say('ما قدرت أحفظ الملف.')} {e}"}
        self._open_file_safe(path)
        return {"success": True, "file_path": path, "message": self._say(f"انحفظ الملف النموذجي: {name}. عبّيه بمبيعاتك واربطه من هون.")}

    def export_executive_brief_pdf(self) -> Dict[str, Any]:
        """تصدير التقرير التنفيذي الدوري الشامل بضغطة زر"""
        try:
            self.dc.check_and_sync_live_changes()
            charts_data = self.get_charts_data()
            locked = self.privacy.is_locked()
            cards = self._mask_profile(self.ai.profile_database(force_refresh=False)).get("kpi_cards", [])
            brief = self.commercial.gather_executive_brief_data(self.dc, self.ai, charts=charts_data, kpi_cards=cards, hide_costs=locked)
            curr = brief.get("currency_symbol", "")

            say = self._say
            pdf, _ = self._create_branded_pdf(say("التقرير التنفيذي الدوري الشامل"), orientation="P")

            # 1. أبرز النتائج
            self._pdf_heading(pdf, say("الملخص التنفيذي وأبرز المؤشرات"))
            lines = [say(h) for h in brief.get("highlights", [])]
            if locked:
                lines.append(say("ملاحظة: وضع خصوصية المدير مفعل؛ أرقام التكلفة والأرباح مخفية في هذا المستند."))
            if lines:
                self._pdf_paragraph(pdf, "\n".join(f"• {h}" for h in lines))

            # 2. مقارنة الفترات
            comp = brief.get("period_comparison", {})
            if comp.get("has_comparison"):
                self._pdf_heading(pdf, say("مقارنة الأداء الدوري"))
                amount = lambda v: say(f"{v:,.2f} {curr}".strip())  # noqa: E731
                change = lambda p: f"{p['delta_pct']:+.1f}%" if p.get("delta_pct") is not None else "-"  # noqa: E731
                comp_rows = [[say(label), amount(p["current"]), amount(p["previous"]), change(p)]
                             for label, p in (("الأسبوع الأخير vs السابق", comp["weekly"]), ("آخر 30 يوم vs السابق", comp["monthly"]))]
                self._write_pdf_table(pdf, [say(h) for h in ("الفترة", "الفترة الحالية", "الفترة السابقة", "نسبة التغير")], comp_rows)
                pdf.ln(5)

            # 3. أعلى الأصناف أو أكبر المجموعات
            top_p = brief.get("charts", {}).get("top_products", {})
            if top_p.get("labels") and top_p.get("data"):
                self._pdf_heading(pdf, say(top_p.get("title") or "أعلى الأصناف حركةً ومبيعاً"))
                top_rows = [[lbl, f"{val:,.10g}"] for lbl, val in list(zip(top_p["labels"], top_p["data"]))[:8]]
                self._write_pdf_table(pdf, [say("الاسم" if top_p.get("title") else "الصنف"), say("الإجمالي / الكمية")], top_rows)
                pdf.ln(5)

            # 4. ملاحظات التدقيق
            alerts = brief.get("audit", {}).get("alerts", [])[:8]
            if alerts:
                self._pdf_heading(pdf, say("أهم تنبيهات رادار التدقيق الذكي"))
                hidden = lambda a: locked and a.get("type") in ("pricing_loss", "dead_stock")  # noqa: E731
                al_rows = [[say(a.get("badge", "")), a.get("title", "") if a.get("type") in ("pricing_loss", "dead_stock") else say(a.get("title", "")),
                            say("مخفي بوضع الموظف" if hidden(a) else a.get("detail", ""))] for a in alerts]
                self._write_pdf_table(pdf, [say(h) for h in ("التنبيه", "الصنف / البند", "التفاصيل المالية")], al_rows)
                pdf.ln(5)

            # 5. شو لازم ينطلب
            po_items = brief.get("reorder_po", {}).get("items", [])[:10]
            if po_items:
                self._pdf_heading(pdf, say("أولويات إعادة التوريد (تغطية 14 يوم)"))
                cost = lambda it: "••••" if locked else self._pdf_number(it.get("estimated_line_cost"))  # noqa: E731
                po_rows = [[it.get("product_name", ""), say(it.get("branch_name", "")) if it.get("branch_name") == "الفرع الرئيسي" else it.get("branch_name", ""),
                            it.get("current_qty", 0), it.get("suggested_order_qty", 0), cost(it)] for it in po_items]
                self._write_pdf_table(pdf, [say(h) for h in ("الصنف", "الفرع", "المتبقي", "طلب مقترح", "التكلفة التقديرية")], po_rows)

            filename, out_path = self._resolve_export_path(say("التقرير_التنفيذي_الدوري"), "pdf", prefix="تنفيذي")
            pdf.output(out_path)
            self._open_file_safe(out_path)
            return {
                "success": True,
                "file_path": out_path,
                "message": f"تم إنشاء التقرير التنفيذي الدوري بنجاح: {filename}",
            }
        except Exception as e:
            return {"success": False, "error": f"فشل إنشاء التقرير التنفيذي: {str(e)}"}

    # التراخيص وخصوصية المدير
    def get_license_status(self) -> Dict[str, Any]:
        return self.license.get_status()

    def activate_license(self, license_key: str, customer_name: str = "") -> Dict[str, Any]:
        return self.license.activate(license_key, customer_name=customer_name)

    def get_privacy_status(self) -> Dict[str, Any]:
        return self.privacy.get_status()

    def setup_privacy_pin(self, new_pin: str, current_pin: str = "") -> Dict[str, Any]:
        return self.privacy.setup_pin(new_pin, current_pin=current_pin)

    def unlock_privacy_pin(self, pin: str) -> Dict[str, Any]:
        return self.privacy.unlock(pin)

    def lock_privacy_pin(self) -> Dict[str, Any]:
        return self.privacy.lock()

    def disable_privacy_pin(self, current_pin: str) -> Dict[str, Any]:
        return self.privacy.disable_pin(current_pin)
