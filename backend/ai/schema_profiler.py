import hashlib
import json
import os
import re
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.app_paths import get_default_profile_path

PROFILE_VERSION = 5  # يتغير عند تغيير طريقة حساب المؤشرات حتى لا تُقرأ نسخة محفوظة قديمة


def get_sql_dialect(db: Any) -> str:
    """Resolve active SQLAlchemy dialect name (sqlite, mssql, postgresql, mysql)."""
    try:
        if getattr(db, "engine", None) is not None:
            d_name = str(getattr(db.engine.dialect, "name", "sqlite")).lower()
            if "mssql" in d_name:
                return "mssql"
            if "postgres" in d_name:
                return "postgresql"
            if "mysql" in d_name:
                return "mysql"
    except Exception:
        pass
    src = str((getattr(db, "config", {}) or {}).get("source_type", "sqlite")).lower()
    if src == "sqlserver":
        return "mssql"
    if src == "postgres":
        return "postgresql"
    if src == "mysql":
        return "mysql"
    return "sqlite"


def dialect_display_name(dialect: str) -> str:
    return {
        "mssql": "Microsoft SQL Server (T-SQL)",
        "postgresql": "PostgreSQL",
        "mysql": "MySQL",
        "sqlite": "SQLite",
    }.get(dialect, "SQLite")


def format_limit_query(base_select: str, limit: int, dialect: str) -> str:
    base = base_select.strip().rstrip(";")
    if dialect == "mssql":
        if re.match(r"^SELECT\s+DISTINCT\b", base, re.IGNORECASE):
            return re.sub(r"^SELECT\s+DISTINCT\b", f"SELECT DISTINCT TOP {limit}", base, count=1, flags=re.IGNORECASE)
        if re.match(r"^SELECT\b", base, re.IGNORECASE):
            return re.sub(r"^SELECT\b", f"SELECT TOP {limit}", base, count=1, flags=re.IGNORECASE)
    return f"{base} LIMIT {limit}"


def build_source_signature(db: Any, current_mtime: float = 0.0) -> str:
    """Build deterministic source signature across file sources and cloud DB settings."""
    cfg = getattr(db, "config", {}) or {}
    source_type = cfg.get("source_type", "")
    active_source = cfg.get("file_path", "")
    cloud = cfg.get("cloud_config") or {}
    sig_payload = {
        "source_type": source_type,
        "file_path": os.path.abspath(active_source) if active_source else "",
        "mtime": current_mtime,
        "cloud": {
            "db_type": cloud.get("db_type", ""),
            "host": cloud.get("host", ""),
            "port": cloud.get("port", ""),
            "database": cloud.get("database", ""),
            "username": cloud.get("username", ""),
        }
        if source_type in ("sqlserver", "postgres", "mysql")
        else {},
    }
    raw = json.dumps(sig_payload, sort_keys=True, ensure_ascii=False)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def build_distinct_values_context(db: Any, limit: int = 8) -> str:
    """Return formatted exact distinct categorical values per table to ground SQL WHERE filters."""
    try:
        tables = db.get_discovered_tables() if hasattr(db, "get_discovered_tables") else []
    except Exception:
        tables = []
    if not tables:
        return ""
    profiler = SchemaProfiler(db)
    lines: List[str] = []
    for t in tables[:4]:
        samples = profiler.collect_distinct_samples(t, limit=limit)
        if samples:
            lines.append(f"- {t['name']}: {json.dumps(samples, ensure_ascii=False)}")
    if not lines:
        return ""
    return "Exact Distinct Categorical Values (use EXACT string or LIKE '%keyword%' in WHERE):\n" + "\n".join(lines) + "\n"


class SchemaProfiler:
    """Discovers database semantics, currency, categorical samples, and validated KPI cards."""

    def __init__(
        self,
        db: Any,
        get_llama_fn: Optional[Callable[[], Any]] = None,
        chat_fn: Optional[Callable[..., Any]] = None,
        sanitize_fn: Optional[Callable[[str, Optional[str]], str]] = None,
        overview_fn: Optional[Callable[[str], List[Dict[str, Any]]]] = None,
        examples_fn: Optional[Callable[[], List[str]]] = None,
    ):
        self.db = db
        self._overview_fn = overview_fn or (lambda currency: [])
        self._examples_fn = examples_fn or (lambda: [])
        self._get_llama_fn = get_llama_fn or (lambda: None)
        self._chat_fn = chat_fn or (lambda llama, **kw: llama.create_chat_completion(**kw))
        self._sanitize_fn = sanitize_fn

    def detect_currency_symbol(self, tables: Optional[List[Dict[str, Any]]] = None) -> str:
        """Detect currency unit from source filename, columns, and samples without false JOD bias."""
        written = next((t["currency"] for t in getattr(self.db, "imported_tables", []) if t.get("currency")), "")
        if written:
            return written
        cfg = getattr(self.db, "config", {}) or {}
        active_source = str(cfg.get("file_path", "") or "").lower()
        sample_chunks = [active_source]
        if tables is None and getattr(self.db, "engine", None) is not None:
            try:
                tables = self.db.get_discovered_tables()
            except Exception:
                tables = []
        for t in (tables or []):
            sample_chunks.append(str(t.get("name", "")).lower())
            sample_chunks.extend([str(c).lower() for c in t.get("columns", [])])
            for row in t.get("sample_rows", [])[:3]:
                sample_chunks.append(json.dumps(row, ensure_ascii=False, default=str).lower())

        blob = " ".join(sample_chunks)
        if any(k in blob for k in ["$", "usd", "dollar", "steam", "store_sales"]):
            return "$"
        if any(k in blob for k in ["ر.س", "sar", "ريال"]):
            return "ر.س"
        if any(k in blob for k in ["€", "eur", "euro"]):
            return "€"
        if any(k in blob for k in [
            "د.أ", "jod", "دينار", "pc_store", "demo_store", "fashion_store",
            "عمان", "إربد", "اربد", "عقبة", "العقبة", "الجاردنز", "الصويفية", "العبدلي", "مرج الحمام",
        ]):
            return "د.أ"
        return ""

    def collect_distinct_samples(self, table_info: Dict[str, Any], limit: int = 8) -> Dict[str, List[str]]:
        """Collect up to `limit` real distinct categorical values per column to ground LLM filters."""
        results: Dict[str, List[str]] = {}
        if not getattr(self.db, "engine", None):
            return results
        t_name = table_info.get("name", "")
        cols = table_info.get("columns", [])
        cat_tokens = [
            "branch", "category", "dept", "payment", "status", "type", "genre", "platform",
            "city", "فرع", "قسم", "تصنيف", "فئة", "طريقة", "دفع", "حالة", "نوع", "لون",
        ]
        candidates = [
            c for c in cols
            if any(k in c.lower() for k in cat_tokens)
            and not any(b in c.lower() for b in ["id", "url", "date", "time", "price", "cost", "total", "qty"])
        ]
        dialect = get_sql_dialect(self.db)
        q_t = self.db._quote_identifier(t_name) if hasattr(self.db, "_quote_identifier") else f"[{t_name}]"
        for col in candidates[:5]:
            q_c = self.db._quote_identifier(col) if hasattr(self.db, "_quote_identifier") else f"[{col}]"
            sql = format_limit_query(f"SELECT DISTINCT {q_c} AS v FROM {q_t} WHERE {q_c} IS NOT NULL", limit, dialect)
            _, rows, err = self.db.execute_query(sql)
            if not err and rows:
                vals = [str(r.get("v", "")).strip() for r in rows if r.get("v") is not None and str(r.get("v", "")).strip()]
                if vals:
                    results[col] = vals[:limit]
        return results

    def profile_database(self, force_refresh: bool = False) -> Dict[str, Any]:
        """Profile connected dataset with cache-signature invalidation and KPI hallucination checks."""
        profile_cache_path = get_default_profile_path()
        active_source = self.db.config.get("file_path", "")
        current_mtime = 0
        if active_source and os.path.exists(active_source):
            try:
                current_mtime = os.path.getmtime(active_source)
            except Exception:
                pass

        source_signature = build_source_signature(self.db, current_mtime=current_mtime)

        stamp, source_id = str(self.db.stamp_key()), build_source_signature(self.db)
        known: Dict[str, Any] = {}
        if not force_refresh and os.path.exists(profile_cache_path):
            try:
                with open(profile_cache_path, "r", encoding="utf-8") as f:
                    cached = json.load(f)
                same_source = cached.get("version") == PROFILE_VERSION and cached.get("source_id") == source_id
                if same_source:
                    known = cached  # البيانات زادت لكن المصدر نفسه: العنوان والأسئلة تبقى، والأرقام تنحسب من جديد
                if (
                    same_source
                    and cached.get("stamp") == stamp
                    and cached.get("kpi_cards")
                    and len(cached["kpi_cards"]) == 4
                ):
                    return cached
            except Exception as e:
                print(f"[StoreAI] Error reading cached profile: {e}")

        tables = self.db.get_discovered_tables()
        detected_currency = self.detect_currency_symbol(tables)

        if not tables:
            return {
                "system_title": "لوحة إدارة المتجر الذكية",
                "system_subtitle": "Store AI Executive Assistant",
                "source_file": active_source,
                "source_signature": source_signature,
                "currency_symbol": detected_currency,
                "mtime": current_mtime,
                "kpi_cards": [
                    {"id": "kpi_1", "title": "إجمالي الإيرادات", "value": 0, "formatted_value": f"0.00 {detected_currency}".strip(), "unit": detected_currency, "icon": "icon-revenue"},
                    {"id": "kpi_2", "title": "عدد حركات البيع", "value": 0, "formatted_value": "0 حركة", "unit": "حركة", "icon": "icon-invoices"},
                    {"id": "kpi_3", "title": "إجمالي القطع في المستودعات", "value": 0, "formatted_value": "0 قطعة", "unit": "قطعة", "icon": "icon-stock"},
                    {"id": "kpi_4", "title": "أصناف وصلت حد النفاد", "value": 0, "formatted_value": "0 صنف", "unit": "صنف", "icon": "icon-alert"},
                ],
                "suggested_questions": [
                    "شو أفضل صنف بالبيع؟", "تقرير جرد شامل للمنتجات", "مبيعات وأرباح آخر يوم",
                    "كشف النواقص وحد الأمان", "استعراض مخزون الأقسام", "مقارنة الأداء حسب الفئات",
                ],
            }

        tables_sorted = sorted(tables, key=lambda x: x.get("row_count", 0), reverse=True)
        primary_tbl = tables_sorted[0]
        p_name = primary_tbl["name"]
        p_cols = primary_tbl["columns"]

        heuristic_title, heuristic_sub, heuristic_questions = self._build_heuristic_metadata(active_source, tables, primary_tbl)
        heuristic_kpis = self._build_heuristic_kpis(tables_sorted, primary_tbl, detected_currency)

        ai_profile = None
        llama = None if known else self._get_llama_fn()
        if known:
            ai_profile = {"system_title": known.get("system_title"), "system_subtitle": known.get("system_subtitle"),
                          "kpis": known.get("kpi_cards"), "suggested_questions": known.get("suggested_questions") or []}
        elif llama:
            ai_profile = self._query_llm_profile(llama, tables, p_name, detected_currency)

        final_title = (ai_profile and ai_profile.get("system_title")) or heuristic_title
        final_sub = (ai_profile and ai_profile.get("system_subtitle")) or heuristic_sub
        # بيانات محل معروفة: أرقام محسوبة بتعريف ثابت بدل مؤشرات يقترحها النموذج
        store_kpis = self._overview_fn(detected_currency)
        candidate_kpis = store_kpis or (ai_profile and ai_profile.get("kpis")) or heuristic_kpis
        final_questions = (store_kpis and self._examples_fn()) or (ai_profile and ai_profile.get("suggested_questions")[:6]) or heuristic_questions

        final_kpi_cards = self._validate_and_execute_kpis(candidate_kpis, heuristic_kpis, p_name, detected_currency)

        profile_data = {
            "system_title": final_title,
            "system_subtitle": final_sub,
            "version": PROFILE_VERSION,
            "source_id": source_id,
            "stamp": stamp,
            "source_file": active_source,
            "source_signature": source_signature,
            "currency_symbol": detected_currency,
            "mtime": current_mtime,
            "kpi_cards": final_kpi_cards,
            "suggested_questions": final_questions,
            "created_at": datetime.now().isoformat(),
        }

        try:
            os.makedirs(os.path.dirname(profile_cache_path), exist_ok=True)
            with open(profile_cache_path, "w", encoding="utf-8") as f:
                json.dump(profile_data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[StoreAI] Note saving profile: {e}")

        return profile_data

    def _build_heuristic_metadata(
        self, active_source: str, tables: List[Dict[str, Any]], primary_tbl: Dict[str, Any]
    ) -> Tuple[str, str, List[str]]:
        p_name = primary_tbl["name"]
        p_cols = primary_tbl["columns"]
        is_pc = "pc_store" in active_source.lower() or "branches" in [t["name"].lower() for t in tables]
        is_fashion = "fashion" in active_source.lower() or "demo_store" in active_source.lower()
        is_steam = "steam" in active_source.lower() or "steam" in p_name.lower() or "appid" in [c.lower() for c in p_cols]
        is_stores = "stores" in active_source.lower() or "stores" in p_name.lower() or "store_sales" in [c.lower() for c in p_cols]

        if is_pc:
            return (
                "نظام إدارة متجر الحواسيب والإلكترونيات",
                "Electronics & PC Store Intelligence",
                [
                    "شو أفضل صنف بالبيع؟", "تقرير جرد شامل لكافة المنتجات والأسعار",
                    "مبيعات وأرباح آخر يوم", "كشف النواقص والقطع التي أوشكت على النفاد",
                    "استعراض مخزون كروت الشاشة والمعالجات", "فحص التوفر في الفروع",
                ],
            )
        if is_fashion:
            return (
                "نظام إدارة متجر الأزياء والموضة",
                "Fashion Boutique & Apparel Analytics",
                [
                    "شو أفضل صنف بالبيع؟", "تقرير جرد شامل لكافة المنتجات والأسعار",
                    "مبيعات وأرباح آخر يوم", "كشف النواقص والقطع التي أوشكت على النفاد",
                    "تحليل متوسط أسعار المنتجات بحسب الأقسام والتصنيفات", "مبيعات الفروع ومقارنتها",
                ],
            )
        if is_steam:
            return (
                "نظام إدارة وتحليل مكتبة ألعاب Steam",
                "Steam Games Analytics & Platform Hub",
                [
                    "ما هي الألعاب الأكثر تقييماً إيجابياً؟", "أعلى 10 ألعاب سعراً في المنصة",
                    "كم عدد الألعاب حسب منصات التشغيل المدعومة؟", "تحليل متوسط الأسعار بحسب التصنيفات والأنواع",
                    "الألعاب المجانية الأعلى شعبية ومتوسط ساعات اللعب", "توزيع الألعاب حسب التقييم والناشرين",
                ],
            )
        if is_stores:
            return (
                "نظام إدارة شبكة ومبيعات المتاجر",
                "Retail Chain Performance & Store Analytics",
                [
                    "ما هي المتاجر الأعلى مبيعاً؟", "المتاجر الأكثر جذباً للعملاء يومياً",
                    "كم متوسط مبيعات المتاجر؟", "ترتيب الفروع حسب توفر البضائع",
                    "المتاجر ذات المساحة الكبيرة وأدائها المالي", "كشف المتاجر ذات الأداء الأقل وبحاجة لدعم",
                ],
            )
        db_label = ((self.db.config.get("cloud_config") or {}).get("database") or "").strip()
        clean_display = (
            os.path.splitext(os.path.basename(active_source))[0].replace("_", " ").title()
            if active_source
            else (db_label or "البيانات")
        )
        return (
            f"نظام إدارة وتحليل {clean_display}",
            "Universal Data & Business Intelligence Hub",
            [
                f"عرض أهم السجلات في جدول {p_name}", "تحليل إجمالي وأعلى القيم المسجلة",
                f"تقرير إحصائي شامل لجدول {p_name}", "المقارنة والترتيب حسب أهم الأعمدة",
                "كشف السجلات ذات القيم الاستثنائية", "ملخص تنفيذي للمؤشرات العامة",
            ],
        )

    def _build_heuristic_kpis(
        self, tables_sorted: List[Dict[str, Any]], primary_tbl: Dict[str, Any], detected_currency: str
    ) -> List[Dict[str, Any]]:
        p_name = primary_tbl["name"]
        p_cols = primary_tbl["columns"]
        money_tokens = ["price", "sales", "revenue", "amount", "total", "cost", "fee", "سعر", "مبلغ", "إجمالي", "تكلفة"]
        metric_tokens = money_tokens + ["qty", "quantity", "stock", "ratings", "score", "customers", "items", "area", "playtime", "owners", "كمية", "مخزون"]
        num_cols: List[Tuple[str, str]] = []
        for t in tables_sorted[:2]:
            for c in t["columns"]:
                c_low = c.lower()
                if any(k in c_low for k in metric_tokens) and not any(bad in c_low for bad in ["id", "code", "كود"]):
                    num_cols.append((t["name"], c))

        heuristic_kpis: List[Dict[str, Any]] = [
            {"id": "kpi_1", "title": f"إجمالي السجلات ({p_name})", "sql": f"SELECT COUNT(*) FROM [{p_name}]", "unit": "سجل", "icon": "icon-stock"}
        ]
        if num_cols:
            tbl1, c1 = num_cols[0]
            c1_low = c1.lower()
            is_avg = any(k in c1_low for k in ["price", "score", "area", "rate", "avg", "سعر"])
            op, op_lbl = ("AVG", "متوسط") if is_avg else ("SUM", "إجمالي")
            unit1 = detected_currency if any(k in c1_low for k in money_tokens) else ""
            heuristic_kpis.append({"id": "kpi_2", "title": f"{op_lbl} {c1.replace('_', ' ')}", "sql": f"SELECT ROUND({op}([{c1}]), 2) FROM [{tbl1}] WHERE [{c1}] IS NOT NULL", "unit": unit1, "icon": "icon-revenue"})
        else:
            heuristic_kpis.append({"id": "kpi_2", "title": "عدد الأعمدة المتاحة", "sql": f"SELECT {len(p_cols)}", "unit": "عمود", "icon": "icon-chart"})

        if len(num_cols) > 1:
            tbl2, c2 = num_cols[1]
            c2_low = c2.lower()
            is_avg2 = any(k in c2_low for k in ["price", "score", "playtime", "سعر"])
            op2, op_lbl2 = ("AVG", "متوسط") if is_avg2 else ("SUM", "إجمالي")
            unit2 = detected_currency if any(k in c2_low for k in money_tokens) else ("قطعة" if any(k in c2_low for k in ["qty", "quantity", "stock", "كمية", "مخزون"]) else "")
            heuristic_kpis.append({"id": "kpi_3", "title": f"{op_lbl2} {c2.replace('_', ' ')}", "sql": f"SELECT ROUND({op2}([{c2}]), 2) FROM [{tbl2}] WHERE [{c2}] IS NOT NULL", "unit": unit2, "icon": "icon-chart"})
        else:
            heuristic_kpis.append({"id": "kpi_3", "title": "عدد الجداول المكتشفة", "sql": f"SELECT {len(tables_sorted)}", "unit": "جدول", "icon": "icon-invoices"})

        num_col_names = {c for _, c in num_cols}
        text_cols = [c for c in p_cols if c not in num_col_names and not any(k in c.lower() for k in ["id", "code", "date", "url", "كود"])]
        if text_cols:
            c3 = text_cols[0]
            heuristic_kpis.append({"id": "kpi_4", "title": f"التصنيفات الفريدة ({c3.replace('_', ' ')})", "sql": f"SELECT COUNT(DISTINCT [{c3}]) FROM [{p_name}] WHERE [{c3}] IS NOT NULL", "unit": "فئة", "icon": "icon-alert"})
        elif len(num_cols) > 2:
            tbl3, c3 = num_cols[2]
            heuristic_kpis.append({"id": "kpi_4", "title": f"أعلى قيمة في {c3.replace('_', ' ')}", "sql": f"SELECT ROUND(MAX([{c3}]), 2) FROM [{tbl3}]", "unit": "", "icon": "icon-alert"})
        else:
            heuristic_kpis.append({"id": "kpi_4", "title": "عدد الحقول النشطة", "sql": f"SELECT {len(p_cols)}", "unit": "حقل", "icon": "icon-alert"})

        return heuristic_kpis

    def _query_llm_profile(self, llama: Any, tables: List[Dict[str, Any]], p_name: str, detected_currency: str) -> Optional[Dict[str, Any]]:
        try:
            dialect_label = dialect_display_name(get_sql_dialect(self.db))
            schema_brief: List[str] = []
            for t in tables[:3]:
                c_list = t.get("columns", [])[:15]
                schema_brief.append(f"Table: {t['name']} (Rows: {t.get('row_count', 0)})")
                schema_brief.append(f"Columns: {', '.join(c_list)}")
                distinct_map = self.collect_distinct_samples(t, limit=8)
                if distinct_map:
                    schema_brief.append(f"Distinct Values (EXACT): {json.dumps(distinct_map, ensure_ascii=False)}")
                samples = t.get("sample_rows", [])
                if samples:
                    s_sub = [{k: v for k, v in row.items() if k in c_list[:8]} for row in samples[:2]]
                    schema_brief.append(f"Sample: {json.dumps(s_sub, ensure_ascii=False, default=str)[:250]}")

            curr_hint = detected_currency if detected_currency else "(leave empty '' if non-monetary)"
            prompt = f"""أنت خبير ذكاء اصطناعي وتحليل نظم قواعد بيانات ({dialect_label}). حلل المخطط التالي:
{chr(10).join(schema_brief)}

قواعد صارمة لمنع الهلوسة:
1. استخدم فقط أسماء الجداول والأعمدة الموجودة حرفياً أعلاه.
2. لا تخترع أي قيمة نصية داخل WHERE؛ إذا استخدمت WHERE فلا تستخدم إلا قيمة موجودة حرفياً ضمن Distinct Values أعلاه.
3. اجعل المؤشرات الأربعة مختلفة تماماً (لا تكرر COUNT مرتين على نفس الجدول).
4. رمز العملة المكتشف: {curr_hint}.

المطلوب: توليد JSON فقط بالشكل التالي:
{{
  "system_title": "اسم النظام بالعربية المناسب لمجال هذه البيانات",
  "system_subtitle": "Subtitle in English",
  "kpis": [
    {{"title": "عنوان المؤشر 1", "sql": "SELECT COUNT(*) FROM [{p_name}]", "unit": "سجل", "icon": "icon-stock"}},
    {{"title": "عنوان المؤشر 2", "sql": "استعلام SQL يرجع رقماً واحداً", "unit": "{detected_currency}", "icon": "icon-revenue"}},
    {{"title": "عنوان المؤشر 3", "sql": "استعلام SQL مختلف يرجع رقماً واحداً", "unit": "", "icon": "icon-chart"}},
    {{"title": "عنوان المؤشر 4", "sql": "استعلام SQL مختلف يرجع رقماً واحداً", "unit": "", "icon": "icon-alert"}}
  ],
  "suggested_questions": ["س1", "س2", "س3", "س4", "س5", "س6"]
}}"""
            res = self._chat_fn(
                llama,
                messages=[
                    {"role": "system", "content": "You are a professional database analyst. Always output ONLY valid JSON without markdown."},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=650,
                temperature=0.1,
            )
            raw_out = res.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
            clean_json_match = re.search(r"(\{[\s\S]*\})", raw_out)
            if clean_json_match:
                parsed = json.loads(clean_json_match.group(1))
                if parsed.get("kpis") and len(parsed["kpis"]) >= 4 and parsed.get("suggested_questions"):
                    return parsed
        except Exception as e:
            print(f"[StoreAI] LLM profiling note: {e}")
        return None

    def _validate_and_execute_kpis(
        self, candidate_kpis: List[Dict[str, Any]], heuristic_kpis: List[Dict[str, Any]], p_name: str, detected_currency: str
    ) -> List[Dict[str, Any]]:
        final_kpi_cards: List[Dict[str, Any]] = []
        valid_icons = ["icon-stock", "icon-revenue", "icon-invoices", "icon-chart", "icon-alert"]
        seen_sql_norms = set()
        seen_count_signatures = set()
        dialect = get_sql_dialect(self.db)

        def _evaluate(sql_raw: str) -> Tuple[Optional[Any], str]:
            sanitized = self._sanitize_fn(sql_raw, dialect) if self._sanitize_fn else sql_raw
            try:
                _, c_rows, c_err = self.db.execute_query(sanitized)
                if c_rows and not c_err:
                    return list(c_rows[0].values())[0], sanitized
            except Exception:
                pass
            return None, sanitized

        def _is_suspect(sql_sanitized: str, val: Any) -> bool:
            norm_s = re.sub(r"\s+", " ", sql_sanitized.strip().lower())
            if norm_s in seen_sql_norms:
                return True
            if re.search(r"\bWHERE\b", sql_sanitized, re.IGNORECASE) and re.search(r"'[^']+'", sql_sanitized):
                try:
                    if float(val) == 0.0:
                        return True
                except Exception:
                    pass
            m_cnt = re.match(r"^select\s+count\s*\(([^)]+)\)\s+from\s+([^\s]+)(.*)$", norm_s)
            if m_cnt and not m_cnt.group(1).strip().startswith("distinct"):
                tbl_key = (m_cnt.group(2), m_cnt.group(3).strip(), str(val))
                if tbl_key in seen_count_signatures:
                    return True
            return False

        def _record(sql_sanitized: str, val: Any):
            norm_s = re.sub(r"\s+", " ", sql_sanitized.strip().lower())
            seen_sql_norms.add(norm_s)
            m_cnt = re.match(r"^select\s+count\s*\(([^)]+)\)\s+from\s+([^\s]+)(.*)$", norm_s)
            if m_cnt and not m_cnt.group(1).strip().startswith("distinct"):
                seen_count_signatures.add((m_cnt.group(2), m_cnt.group(3).strip(), str(val)))

        unused_heuristics = list(heuristic_kpis)
        for idx, k in enumerate(candidate_kpis[:4]):
            k_id = f"kpi_{idx + 1}"
            k_title = k.get("title", f"مؤشر {idx + 1}")
            k_sql_raw = k.get("sql", f"SELECT COUNT(*) FROM [{p_name}]")
            k_unit = k.get("unit", "")
            k_icon = k.get("icon", valid_icons[idx % len(valid_icons)])
            if k_icon not in valid_icons:
                k_icon = valid_icons[idx % len(valid_icons)]

            val, k_sql = _evaluate(k_sql_raw)
            if val is None or _is_suspect(k_sql, val):
                replaced = False
                for h_idx, fb in enumerate(list(unused_heuristics)):
                    fb_val, fb_sql = _evaluate(fb["sql"])
                    if fb_val is not None and not _is_suspect(fb_sql, fb_val):
                        k_title, k_sql, k_unit, k_icon, val = fb["title"], fb_sql, fb["unit"], fb["icon"], fb_val
                        unused_heuristics.pop(h_idx)
                        replaced = True
                        break
                if not replaced:
                    fb = heuristic_kpis[idx % len(heuristic_kpis)]
                    k_title, k_unit, k_icon = fb["title"], fb["unit"], fb["icon"]
                    val, k_sql = _evaluate(fb["sql"])
                    if val is None:
                        val = 0

            if k_unit == "د.أ" and detected_currency != "د.أ":
                k_unit = detected_currency

            _record(k_sql, val)

            formatted_val = "0"
            if isinstance(val, float):
                formatted_val = f"{val:,.2f}"
            elif isinstance(val, int):
                formatted_val = f"{val:,}"
            elif val is not None:
                try:
                    f_val = float(str(val))
                    formatted_val = f"{f_val:,.2f}" if "." in str(val) else f"{int(f_val):,}"
                except Exception:
                    formatted_val = str(val)

            final_kpi_cards.append({
                "id": k_id,
                "title": k_title,
                "sql": k_sql,
                "value": val,
                "formatted_value": f"{formatted_val} {k_unit}".strip() if k_unit else formatted_val,
                "unit": k_unit,
                "icon": k_icon,
            })

        while len(final_kpi_cards) < 4:
            idx = len(final_kpi_cards)
            final_kpi_cards.append({
                "id": f"kpi_{idx + 1}",
                "title": f"مؤشر {idx + 1}",
                "sql": "SELECT 0",
                "value": 0,
                "formatted_value": "0",
                "unit": "",
                "icon": valid_icons[idx % len(valid_icons)],
            })
        return final_kpi_cards
