import re
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.data_connector import escape_sql_literal
from backend.ai.intent_analyzer import IntentAnalyzer, KEYWORD_MAPPINGS, normalize_arabic
from backend.ai.schema_profiler import build_distinct_values_context, dialect_display_name, format_limit_query, get_sql_dialect


class SQLBuilder:
    """Dialect-aware Text-to-SQL generator, sanitizer, LLM self-healing, and dynamic SQL router."""

    def __init__(
        self,
        db: Any,
        intent_analyzer: Optional[IntentAnalyzer] = None,
        get_llama_fn: Optional[Callable[[], Any]] = None,
        chat_fn: Optional[Callable[..., Any]] = None,
        history_fn: Optional[Callable[[], List[Dict[str, Any]]]] = None,
        latest_date_fn: Optional[Callable[[], Any]] = None,
        hints_fn: Optional[Callable[[str], List[str]]] = None,
    ):
        self.db = db
        self.intent_analyzer = intent_analyzer or IntentAnalyzer()
        self._get_llama_fn = get_llama_fn or (lambda: None)
        self._chat_fn = chat_fn or (lambda llama, **kw: llama.create_chat_completion(**kw))
        self._history_fn = history_fn or (lambda: [])
        self._latest_date_fn = latest_date_fn or (lambda: None)
        self._hints_fn = hints_fn or (lambda prompt: [])

    def is_standard_schema(self) -> bool:
        """Return True if database matches standard relational store schema (pc_store)."""
        try:
            tables = [t.lower() for t in self.db.get_table_names()]
            return all(t in tables for t in ["inventory", "products", "branches", "sales"])
        except Exception:
            return False

    def _recent_history_block(self, limit: int = 2) -> str:
        history = self._history_fn()
        if not history:
            return ""
        lines = ["Recent Conversation Context (use to resolve pronouns/follow-ups):"]
        for item in history[-limit:]:
            lines.append(f"- User: {item.get('user', '')}")
            if item.get("sql"):
                lines.append(f"  Previous SQL: {str(item.get('sql'))[:160]}")
        return "\n".join(lines) + "\n\n"

    def _business_rules(self, schema: str, prompt: str) -> str:
        """Facts the model cannot guess: which column is real revenue and where the data ends."""
        rules = []
        if "net_amount" in schema:
            rules.append("- Sales / revenue (مبيعات، إيراد، دخل) = SUM(net_amount). total_amount is before discount.")
        latest = self._latest_date_fn()
        if latest and re.search(r"يوم|اسبوع|شهر|سنه|عام|اخر|تاريخ|حاليا", normalize_arabic(prompt)):
            rules.append(f"- The data ends on {latest}; use it instead of DATE('now') when the question names a period.")
        else:
            rules.append("- The question names no period: do not filter by date.")
        hints = self._hints_fn(prompt)
        if hints:
            rules.append("- Filters that match the words of this question (copy the needed ones exactly):")
            rules.extend(hints)
        return ("Business Rules:\n" + "\n".join(rules) + "\n") if rules else ""

    @staticmethod
    def wants_inventory(prompt: str) -> bool:
        """True only when the question is about stock, so unmatched questions are not answered with a stock list."""
        norm = normalize_arabic(prompt)
        return any(w in norm for w in ("جرد", "مخزون", "متوفر", "رصيد", "بضاعه", "بضائع", "المستودع", "كل المنتجات", "كل القطع", "كافه الاصناف"))

    @staticmethod
    def is_empty_or_zero_where_result(rows: List[Dict[str, Any]], sql: str) -> bool:
        """Detect queries whose WHERE literal matched 0 rows or scalar COUNT=0/NULL."""
        if not rows:
            return True
        if len(rows) == 1 and len(rows[0]) <= 2 and re.search(r"\bWHERE\b", sql or "", re.IGNORECASE) and re.search(r"'[^']+'", sql or ""):
            vals = list(rows[0].values())
            all_zero_or_null = True
            for v in vals:
                if v is None:
                    continue
                try:
                    if float(v) == 0.0:
                        continue
                except (TypeError, ValueError):
                    pass
                all_zero_or_null = False
                break
            return all_zero_or_null
        return False

    def sanitize_sql_for_execution(self, sql: str, dialect: Optional[str] = None) -> str:
        """Sanitize LLM-generated SQL for the active dialect while preserving string literals."""
        if not sql:
            return ""
        d = dialect or get_sql_dialect(self.db)
        s = sql.strip().rstrip(";")

        literals: List[str] = []

        def _stash_literal(match):
            literals.append(match.group(0))
            return f"__SQL_LIT_{len(literals) - 1}__"

        s = re.sub(r"'(?:''|[^'])*'", _stash_literal, s)
        s = re.sub(r":([^\s\),]+)", r"[\1]", s)
        s = either_or(s, literals)
        s = re.sub(r"\b(SUM|AVG|COUNT|MAX|MIN|ROUND)\s*\(\s*([^\(\)]+?)\s+(AS\b|FROM\b)", r"\1(\2) \3", s, flags=re.IGNORECASE)
        # Quote multi-word Arabic aliases only; Latin words here are SQL keywords or table.column names
        ar_name = r"([\u0600-\u06FF][\w]*(?:\s+[\u0600-\u06FF][\w]*)+)"
        s = re.sub(rf"\bAS\s+{ar_name}(?=\s*(?:,|$|FROM\b|WHERE\b|GROUP\b|ORDER\b))", r"AS [\1]", s, flags=re.IGNORECASE)
        s = re.sub(rf"\bORDER\s+BY\s+{ar_name}(?=\s*(?:,|$|ASC\b|DESC\b|LIMIT\b))", r"ORDER BY [\1]", s, flags=re.IGNORECASE)

        if d in ("sqlite", "mssql"):
            s = re.sub(r'"([^"]+)"', r"[\1]", s)
            s = re.sub(r"\[+([^\[\]]+)\]+", r"[\1]", s)
        elif d == "postgresql":
            s = re.sub(r"\[([^\[\]]+)\]", r'"\1"', s)
        elif d == "mysql":
            s = re.sub(r"\[([^\[\]]+)\]", r"`\1`", s)

        if d in ("mssql", "postgresql"):
            s = re.sub(r"\bDATE\s*\(\s*([^\(\)]+?)\s*\)", r"CAST(\1 AS DATE)", s, flags=re.IGNORECASE)
        if d == "mssql":
            m_limit = re.search(r"\s+LIMIT\s+(\d+)\s*$", s, re.IGNORECASE)
            if m_limit:
                s = format_limit_query(s[: m_limit.start()], int(m_limit.group(1)), "mssql")

        for idx, lit in enumerate(literals):
            s = s.replace(f"__SQL_LIT_{idx}__", lit)
        return s

    def generate_sql_with_llm(self, prompt: str) -> Optional[str]:
        """Generate dialect-specific SELECT SQL via local LLM."""
        llama = self._get_llama_fn()
        if not llama:
            return None

        dialect = get_sql_dialect(self.db)
        dialect_label = dialect_display_name(dialect)
        schema = self.db.get_schema()
        distinct_ctx = build_distinct_values_context(self.db, limit=8)
        history_ctx = self._recent_history_block(limit=2)

        rules_by_dialect = {
            "mssql": ("- Dialect is Microsoft SQL Server (T-SQL): NEVER use LIMIT. Use `SELECT TOP N ...` and `CAST(col AS DATE)`.", "Always enclose table/column names in `[col]`."),
            "postgresql": ("- Dialect is PostgreSQL: Use `LIMIT N` and `CAST(col AS DATE)`.", 'Enclose identifiers in `"col"`.'),
            "mysql": ("- Dialect is MySQL: Use `LIMIT N` and `DATE(col)`.", "Enclose identifiers in `` `col` ``."),
        }
        dialect_rules, quote_hint = rules_by_dialect.get(
            dialect, ("- Dialect is SQLite: Use `LIMIT N` and `DATE(col)`.", "Always enclose table/column names in `[col]`.")
        )

        llm_prompt = f"""You are an expert SQL analyst for {dialect_label} databases.
Database Schema:
{schema}
{distinct_ctx}
{self._business_rules(schema, prompt)}{history_ctx}User Question (in Arabic): "{prompt}"

Critical Intent & Dialect Rules:
{dialect_rules}
1. "آخر / أحدث / أجدد / نزلت حديثاً / مؤخراً": sort `ORDER BY` date DESC (1-5 rows).
2. "أول / أقدم": sort `ORDER BY` date ASC (5 rows).
3. "أعلى / أغلى / أقصى سعر": sort `ORDER BY` price DESC (10 rows).
4. "أرخص / أقل سعر": sort `ORDER BY` price ASC (10 rows).
5. "أكثر مبيعاً / طلباً / رواجاً / شهرة": sort `ORDER BY` sales/quantity/ratings DESC (10 rows).
6. "مقارنة / قارن": use `GROUP BY` and aggregations (COUNT, SUM, AVG).
7. Text filtering: NEVER split one Distinct Value into `IN (...)`. Use the EXACT string from Distinct Values (e.g. `= 'Apple Pay / كليك'`) or `LIKE '%keyword%'`.
8. {quote_hint} Always alias aggregates clearly (e.g. `COUNT(*) AS [عدد_الفواتير]`), default top cap = 15 rows if unspecified, escape apostrophes as `''`.
9. Output ONLY the raw executable {dialect_label} SELECT query without markdown, comments, or explanations.

SQL Query:"""

        try:
            res = self._chat_fn(
                llama,
                messages=[
                    {"role": "system", "content": f"You are an expert {dialect_label} query generator. Output ONLY the raw executable SQL SELECT query."},
                    {"role": "user", "content": llm_prompt},
                ],
                max_tokens=320,
                temperature=0.0,
            )
            raw = res.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
            clean = re.sub(r"```sql\s*|```\s*", "", raw, flags=re.IGNORECASE).strip()
            m = re.search(r"((?:SELECT|WITH)\s+.+)", clean, re.IGNORECASE | re.DOTALL)
            if m:
                return self.sanitize_sql_for_execution(m.group(1).strip().rstrip(";"), dialect=dialect)
        except Exception as e:
            print(f"[StoreAI] LLM Text-to-SQL error: {e}")
        return None

    def retry_sql_with_llm(self, prompt: str, failed_sql: str, error_msg: str) -> Optional[str]:
        """Self-heal failed SQL statement via local LLM using error message context."""
        llama = self._get_llama_fn()
        if not llama:
            return None

        dialect = get_sql_dialect(self.db)
        dialect_label = dialect_display_name(dialect)
        schema = self.db.get_schema()
        distinct_ctx = build_distinct_values_context(self.db, limit=8)
        retry_prompt = f"""You are an expert {dialect_label} debugger. The previous query failed or matched zero rows.
Database Schema:
{schema}
{distinct_ctx}
{self._business_rules(schema, prompt)}User Question: "{prompt}"
Failed Query: {failed_sql}
Error / Feedback: {error_msg}

Fix the query for {dialect_label} using exact table/column names and EXACT Distinct Values (or LIKE '%keyword%'). Output ONLY the corrected SELECT query without explanation or markdown:"""

        try:
            res = self._chat_fn(
                llama,
                messages=[
                    {"role": "system", "content": f"You are an expert {dialect_label} debugger. Output ONLY the corrected raw SELECT query."},
                    {"role": "user", "content": retry_prompt},
                ],
                max_tokens=320,
                temperature=0.0,
            )
            raw = res.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
            clean = re.sub(r"```sql\s*|```\s*", "", raw, flags=re.IGNORECASE).strip()
            m = re.search(r"((?:SELECT|WITH)\s+.+)", clean, re.IGNORECASE | re.DOTALL)
            if m:
                return self.sanitize_sql_for_execution(m.group(1).strip().rstrip(";"), dialect=dialect)
        except Exception as e:
            print(f"[StoreAI] LLM SQL retry error: {e}")
        return None

    def generate_smart_sql(self, prompt: str) -> Tuple[str, str]:
        """Build deterministic SQL query dynamically across arbitrary Excel/CSV/DB schemas."""
        tables = self.db.get_discovered_tables()
        if not tables:
            return "SELECT 1", "general"

        intent = self.intent_analyzer.analyze_arabic_intent(prompt)
        p = prompt.lower()

        sales_keywords = ["order", "sale", "invoice", "مبيعات", "فواتير", "طلبيات", "طلبات"]
        inv_keywords = ["product", "item", "stock", "inventory", "بضاعة", "منتجات", "اصناف", "مخزون", "ملابس", "قطع"]

        sales_tbl_info = next((t for t in tables if any(k in t["name"].lower() for k in sales_keywords)), tables[0])
        items_tbl_info = next(
            (t for t in tables if any(k in t["name"].lower() for k in inv_keywords) and not any(b in t["name"].lower() for b in sales_keywords)),
            None,
        ) or next((t for t in tables if not any(b in t["name"].lower() for b in sales_keywords)), tables[0])

        # ملف مستورد: نوع كل جدول معروف، فلا حاجة للتخمين من الاسم
        of_kind = lambda kind: next((t for t in tables if self.db._import_kind(t["name"]) == kind), None)  # noqa: E731
        sales_tbl_info = of_kind("sales") or of_kind("daily") or sales_tbl_info
        items_tbl_info = of_kind("stock") or items_tbl_info
        s_tbl, s_cols = sales_tbl_info["name"], sales_tbl_info["columns"]
        i_tbl, i_cols = items_tbl_info["name"], items_tbl_info["columns"]

        i_name = next((c for c in i_cols if any(k in c.lower() for k in ["name", "title", "اسم", "وصف", "موديل"]) and not any(b in c.lower() for b in ["id", "code", "sku", "كود", "رمز"])), i_cols[0])
        i_code = next((c for c in i_cols if any(k in c.lower() for k in ["code", "sku", "id", "رمز", "كود"])), None)
        i_dept = next((c for c in i_cols if any(k in c.lower() for k in ["dept", "department", "قسم", "القسم"])), None)
        i_cat = next((c for c in i_cols if any(k in c.lower() for k in ["category", "تصنيف", "التصنيف", "فئة", "فئه"])), None)
        i_qty = next((c for c in i_cols if any(k in c.lower() for k in ["stock", "quantity", "qty", "كمية", "كميه", "مخزون", "الرصيد", "رصيد", "متوفر"])), None)
        i_price = (
            next((c for c in i_cols if any(k in c.lower() for k in ["selling_price", "سعر_البيع", "سعر بيع"])), None)
            or next((c for c in i_cols if any(k in c.lower() for k in ["price", "سعر"]) and not any(b in c.lower() for b in ["cost", "تكلفة", "شراء"])), None)
            or next((c for c in i_cols if "سعر" in c.lower() or "price" in c.lower()), None)
        )
        i_cost = next((c for c in i_cols if any(k in c.lower() for k in ["cost_price", "cost", "سعر_التكلفة", "تكلفة", "شراء"])), None)
        i_branch = next((c for c in i_cols if any(k in c.lower() for k in ["branch", "city", "store", "فرع", "الفرع", "موقع"])), None)

        s_name = self.db._pick_item_name_col(s_cols) or next((c for c in s_cols if any(k in c.lower() for k in ["name", "title", "اسم", "وصف", "موديل"]) and not any(b in c.lower() for b in ["id", "code", "sku", "كود", "رمز"])), s_cols[0])
        s_dept = next((c for c in s_cols if any(k in c.lower() for k in ["dept", "department", "قسم", "القسم"])), None)
        s_cat = next((c for c in s_cols if any(k in c.lower() for k in ["category", "تصنيف", "التصنيف", "فئة", "فئه"])), None)
        s_branch = next((c for c in s_cols if any(k in c.lower() for k in ["branch", "city", "store", "فرع", "الفرع", "موقع"])), None)
        s_payment = next((c for c in s_cols if any(k in c.lower() for k in ["payment", "دفع", "الدفع", "طريقة", "طريقه"])), None)
        s_qty = next((c for c in s_cols if any(k in c.lower() for k in ["qty", "quantity", "stock", "كمية", "كميه", "عدد"])), None)
        s_amount = (
            next((c for c in s_cols if any(k in c.lower() for k in ["إجمالي", "total", "net", "amount", "مبلغ", "subtotal"])), None)
            or next((c for c in s_cols if any(k in c.lower() for k in ["price", "سعر"])), None)
        )
        s_date = next((c for c in s_cols if any(k in c.lower() for k in ["date", "time", "created", "تاريخ", "يوم", "وقت"])), None)

        if intent["is_category_price"]:
            grp_cols = [c for c in (i_dept, i_cat) if c]
            grp_cols = list(dict.fromkeys(grp_cols)) or [i_cols[min(1, len(i_cols) - 1)]]
            sel_grp = ", ".join(f"[{c}]" for c in grp_cols)
            price_exp = f"ROUND(AVG([{i_price}]), 2) AS متوسط_السعر, ROUND(MIN([{i_price}]), 2) AS ادنى_سعر, ROUND(MAX([{i_price}]), 2) AS اعلى_سعر" if i_price else "0 AS متوسط_السعر, 0 AS ادنى_سعر, 0 AS اعلى_سعر"
            qty_exp = f"SUM([{i_qty}]) AS اجمالي_المخزون" if i_qty else "0 AS اجمالي_المخزون"
            return f"SELECT {sel_grp}, COUNT(*) AS عدد_الاصناف, {price_exp}, {qty_exp} FROM [{i_tbl}] GROUP BY {sel_grp} ORDER BY عدد_الاصناف DESC", "category_analysis"

        if intent["is_category_sales"] and (s_dept or s_cat):
            grp_c = f"[{s_dept}]" if s_dept else f"[{s_cat}]"
            amt_exp = f"ROUND(SUM([{s_amount}]), 2) AS اجمالي_المبيعات, ROUND(AVG([{s_amount}]), 2) AS متوسط_الفاتورة" if s_amount else "0 AS اجمالي_المبيعات"
            qty_exp = f"SUM([{s_qty}]) AS القطع_المباعة" if s_qty else "COUNT(*) AS القطع_المباعة"
            return f"SELECT {grp_c}, COUNT(*) AS عدد_العمليات, {qty_exp}, {amt_exp} FROM [{s_tbl}] GROUP BY {grp_c} ORDER BY اجمالي_المبيعات DESC", "category_sales"

        if intent["is_branch_sales"] and s_branch:
            amt_exp = f"ROUND(SUM([{s_amount}]), 2) AS اجمالي_المبيعات, ROUND(AVG([{s_amount}]), 2) AS متوسط_الفاتورة" if s_amount else "0 AS اجمالي_المبيعات"
            qty_exp = f"SUM([{s_qty}]) AS القطع_المباعة" if s_qty else "COUNT(*) AS القطع_المباعة"
            return f"SELECT [{s_branch}], COUNT(*) AS عدد_الفواتير, {qty_exp}, {amt_exp} FROM [{s_tbl}] GROUP BY [{s_branch}] ORDER BY اجمالي_المبيعات DESC", "branch_sales"

        if intent["is_payment"] and s_payment:
            amt_exp = f"ROUND(SUM([{s_amount}]), 2) AS اجمالي_المبيعات, ROUND(AVG([{s_amount}]), 2) AS متوسط_العملية" if s_amount else "0 AS اجمالي_المبيعات"
            qty_exp = f"SUM([{s_qty}]) AS القطع_المباعة" if s_qty else "COUNT(*) AS القطع_المباعة"
            return f"SELECT [{s_payment}], COUNT(*) AS عدد_العمليات, {qty_exp}, {amt_exp} FROM [{s_tbl}] GROUP BY [{s_payment}] ORDER BY اجمالي_المبيعات DESC", "payment_analysis"

        if intent["is_top_selling"]:
            cat_sel = f"MAX([{s_dept}]) AS category," if s_dept else (f"MAX([{s_cat}]) AS category," if s_cat else "'' AS category,")
            qty_expr = f"SUM([{s_qty}])" if s_qty else "COUNT(*)"
            rev_expr = f"ROUND(SUM([{s_amount}]), 2)" if s_amount else "0.00"
            return f"SELECT [{s_name}] AS product_name, {cat_sel} {qty_expr} AS total_units_sold, {rev_expr} AS total_sales_jod, COUNT(*) AS total_invoices FROM [{s_tbl}] GROUP BY [{s_name}] ORDER BY total_units_sold DESC LIMIT 12", "top_selling"

        if intent["is_low_stock"] and i_qty:
            low_cond = self.db.get_low_stock_threshold_rule(i_cols, i_qty)
            q_i_tbl = self.db._quote_identifier(i_tbl)
            q_i_qty = self.db._quote_identifier(i_qty)
            if intent["branch"] and i_branch:
                clean_b = escape_sql_literal(intent["branch"].replace("فرع", "").strip())
                low_cond = f"({low_cond}) AND {self.db._quote_identifier(i_branch)} LIKE '%{clean_b}%'"
            return f"SELECT * FROM {q_i_tbl} WHERE {low_cond} ORDER BY {q_i_qty} ASC", "low_stock"

        if intent["is_profit"] and i_price and i_cost:
            cat_c = f"[{i_dept}]" if i_dept else (f"[{i_cat}]" if i_cat else "''")
            return f"SELECT [{i_name}], {cat_c} AS القسم, [{i_price}], [{i_cost}], ROUND([{i_price}] - [{i_cost}], 2) AS هامش_الربح, ROUND((([{i_price}] - [{i_cost}]) / [{i_price}]) * 100, 1) AS نسبة_الربح FROM [{i_tbl}] ORDER BY هامش_الربح DESC LIMIT 15", "profit_analysis"

        if intent["is_price_high"] and i_price:
            return f"SELECT * FROM [{i_tbl}] ORDER BY [{i_price}] DESC LIMIT 15", "price_extremes"
        if intent["is_price_low"] and i_price:
            return f"SELECT * FROM [{i_tbl}] ORDER BY [{i_price}] ASC LIMIT 15", "price_extremes"

        i_date = next((c for c in i_cols if any(k in c.lower() for k in ["date", "time", "created", "release", "تاريخ", "اصدار", "وقت"])), None)
        if intent.get("is_latest") and (i_date or s_date):
            target_date = i_date or s_date
            target_tbl = i_tbl if i_date else s_tbl
            return f"SELECT * FROM [{target_tbl}] ORDER BY [{target_date}] DESC LIMIT 5", "custom_dynamic"
        if intent.get("is_oldest") and (i_date or s_date):
            target_date = i_date or s_date
            target_tbl = i_tbl if i_date else s_tbl
            return f"SELECT * FROM [{target_tbl}] ORDER BY [{target_date}] ASC LIMIT 5", "custom_dynamic"

        where_conds: List[str] = []
        if intent["branch"] and s_branch:
            clean_b = escape_sql_literal(intent["branch"].replace("فرع", "").strip())
            where_conds.append(f"[{s_branch}] LIKE '%{clean_b}%'")

        if any(k in p for k in ["اكثر يوم", "أكثر يوم", "اعلى يوم", "أعلى يوم"]) and s_date and s_amount:
            w_str = f"WHERE {' AND '.join(where_conds)}" if where_conds else ""
            return f"SELECT DATE([{s_date}]) AS sale_day, COUNT(*) AS total_orders, ROUND(SUM([{s_amount}]), 2) AS total_revenue_jod FROM [{s_tbl}] {w_str} GROUP BY DATE([{s_date}]) ORDER BY total_revenue_jod DESC LIMIT 10", "date_sales_summary"

        m_full = re.search(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", p)
        if m_full and s_date:
            y, m, d = m_full.groups()
            target_date = escape_sql_literal(f"{y}-{int(m):02d}-{int(d):02d}")
            where_conds.append(f"DATE([{s_date}]) = '{target_date}'")
            return f"SELECT * FROM [{s_tbl}] WHERE {' AND '.join(where_conds)} ORDER BY [{s_date}] DESC LIMIT 100", "date_sales_items"

        is_last_day = any(k in p for k in ["اخر يوم", "آخر يوم", "احدث يوم", "أحدث يوم", "اليوم الاخير", "اليوم الأخير"]) or (
            any(w in p.split() for w in ["اليوم", "امس", "أمس", "مبارح"]) and any(s in p for s in ["مبيعات", "ارباح", "أرباح", "بعنا", "انباع", "فواتير", "دخل"])
        )
        if is_last_day and s_date:
            where_conds.append(f"DATE([{s_date}]) = (SELECT MAX(DATE([{s_date}])) FROM [{s_tbl}])")
            return f"SELECT * FROM [{s_tbl}] WHERE {' AND '.join(where_conds)} ORDER BY [{s_date}] DESC LIMIT 100", "date_sales_items"

        if intent["product_keywords"]:
            conditions: List[str] = []
            mappings = getattr(self.intent_analyzer, "keyword_mappings", KEYWORD_MAPPINGS)
            for kw in intent["product_keywords"]:
                matched_terms = [kw]
                if kw.startswith("ال") and len(kw) > 3:
                    matched_terms.append(kw[2:])
                if kw.startswith("و") and len(kw) > 3:
                    matched_terms.append(kw[1:])
                for ar_term, mapped_list in mappings.items():
                    if ar_term in kw or kw in ar_term:
                        matched_terms.extend(mapped_list)

                term_conds: List[str] = []
                for term in set(matched_terms):
                    safe_term = escape_sql_literal(term)
                    for col in (i_name, i_code, i_dept, i_cat):
                        if col:
                            term_conds.append(f"[{col}] LIKE '%{safe_term}%'")
                if term_conds:
                    conditions.append(f"({' OR '.join(term_conds)})")

            where_clause = " AND ".join(conditions) if conditions else "1=1"
            if intent["branch"] and i_branch:
                clean_branch = escape_sql_literal(intent["branch"].replace("فرع", "").strip())
                where_clause = f"({where_clause}) AND ([{i_branch}] LIKE '%{clean_branch}%')"
            return f"SELECT * FROM [{i_tbl}] WHERE {where_clause} LIMIT 100", "product_inventory"

        if not self.wants_inventory(prompt):
            return "", "no_match"

        if intent["branch"] and i_branch:
            clean_branch = escape_sql_literal(intent["branch"].replace("فرع", "").strip())
            return f"SELECT * FROM [{i_tbl}] WHERE [{i_branch}] LIKE '%{clean_branch}%' LIMIT 100", "full_inventory"

        return f"SELECT * FROM [{i_tbl}] LIMIT 100", "full_inventory"

    def rule_based_query_router(self, user_prompt: str) -> Tuple[str, str]:
        """Route queries on the relational pc_store schema."""
        p = user_prompt.lower()
        intent = self.intent_analyzer.analyze_arabic_intent(user_prompt)

        where_branch = ""
        if "عقبة" in p or "عقبه" in p:
            where_branch = "AND b.city = 'العقبة'"
        elif "إربد" in p or "اربد" in p:
            where_branch = "AND b.city = 'إربد'"
        elif "مرج الحمام" in p:
            where_branch = "AND b.branch_name LIKE '%مرج الحمام%'"
        elif "جاردنز" in p:
            where_branch = "AND b.branch_name LIKE '%الجاردنز%'"
        elif "عمان" in p and not any(k in p for k in ["جاردنز", "مرج"]):
            where_branch = "AND b.city = 'عمان'"

        if intent["is_category_price"]:
            # stock is summed per product first, so products are not counted once per branch
            return (
                "SELECT c.category_name AS [التصنيف], COUNT(p.product_id) AS [عدد_الأصناف], "
                "ROUND(AVG(p.selling_price), 2) AS [متوسط_السعر], ROUND(MIN(p.selling_price), 2) AS [أدنى_سعر], "
                "ROUND(MAX(p.selling_price), 2) AS [أعلى_سعر], COALESCE(SUM(i.quantity), 0) AS [إجمالي_المخزون] "
                "FROM categories c JOIN products p ON c.category_id = p.category_id "
                "LEFT JOIN (SELECT product_id, SUM(quantity) AS quantity FROM inventory GROUP BY product_id) i "
                "ON p.product_id = i.product_id GROUP BY c.category_id, c.category_name ORDER BY [عدد_الأصناف] DESC",
                "category_analysis",
            )

        if intent["is_category_sales"]:
            return (
                f"SELECT c.category_name AS [التصنيف], COUNT(DISTINCT s.sale_id) AS [عدد_الفواتير], "
                "SUM(si.quantity) AS [القطع_المباعة], ROUND(SUM(si.subtotal), 2) AS [إجمالي_المبيعات] "
                "FROM categories c JOIN products p ON c.category_id = p.category_id "
                f"JOIN sale_items si ON p.product_id = si.product_id JOIN sales s ON si.sale_id = s.sale_id "
                f"JOIN branches b ON s.branch_id = b.branch_id WHERE 1=1 {where_branch} "
                "GROUP BY c.category_id, c.category_name ORDER BY [إجمالي_المبيعات] DESC",
                "category_sales",
            )

        if intent["is_payment"]:
            return (
                f"SELECT s.payment_method AS [طريقة_الدفع], COUNT(s.sale_id) AS [عدد_الفواتير], "
                f"ROUND(SUM(s.net_amount), 2) AS [إجمالي_المبيعات], ROUND(AVG(s.net_amount), 2) AS [متوسط_الفاتورة] "
                f"FROM sales s JOIN branches b ON s.branch_id = b.branch_id WHERE 1=1 {where_branch} "
                f"GROUP BY s.payment_method ORDER BY [إجمالي_المبيعات] DESC",
                "payment_analysis",
            )

        if intent["is_branch_sales"] or any(w in p for w in ["مبيعات الفروع", "اكثر فرع ببيع", "مقارنة الفروع", "اجمالي المبيعات لكل فرع", "مين اكثر فرع"]):
            return (
                "SELECT b.branch_name, b.city, b.manager_name, COUNT(s.sale_id) AS total_orders, "
                "ROUND(SUM(s.net_amount), 2) AS total_revenue_jod, ROUND(AVG(s.net_amount), 2) AS avg_invoice_jod "
                f"FROM sales s JOIN branches b ON s.branch_id = b.branch_id WHERE 1=1 {where_branch} "
                "GROUP BY b.branch_id, b.branch_name, b.city, b.manager_name ORDER BY total_revenue_jod DESC",
                "branch_sales",
            )

        if intent["is_top_selling"]:
            return (
                f"SELECT p.product_name, c.category_name, p.selling_price, SUM(si.quantity) AS total_units_sold, "
                f"ROUND(SUM(si.subtotal), 2) AS total_sales_jod, COUNT(DISTINCT s.sale_id) AS total_invoices "
                f"FROM sale_items si JOIN sales s ON si.sale_id = s.sale_id JOIN products p ON si.product_id = p.product_id "
                f"JOIN categories c ON p.category_id = c.category_id JOIN branches b ON s.branch_id = b.branch_id "
                f"WHERE 1=1 {where_branch} GROUP BY p.product_id ORDER BY total_units_sold DESC LIMIT 12",
                "top_selling",
            )

        if intent["is_profit"]:
            return (
                "SELECT p.product_name AS [اسم_المنتج], c.category_name AS [التصنيف], p.selling_price AS [سعر_البيع], "
                "p.cost_price AS [سعر_التكلفة], ROUND(p.selling_price - p.cost_price, 2) AS [هامش_الربح], "
                "ROUND(((p.selling_price - p.cost_price) / p.selling_price) * 100, 1) AS [نسبة_الربح] "
                "FROM products p JOIN categories c ON p.category_id = c.category_id ORDER BY [هامش_الربح] DESC LIMIT 15",
                "profit_analysis",
            )

        if intent["is_price_high"] or intent["is_price_low"]:
            direction = "DESC" if intent["is_price_high"] else "ASC"
            return (
                f"SELECT p.product_name AS [اسم_المنتج], c.category_name AS [التصنيف], p.selling_price AS [السعر], "
                f"COALESCE(SUM(i.quantity), 0) AS [المخزون] FROM products p JOIN categories c ON p.category_id = c.category_id "
                f"LEFT JOIN inventory i ON p.product_id = i.product_id GROUP BY p.product_id ORDER BY p.selling_price {direction} LIMIT 15",
                "price_extremes",
            )

        if intent["is_low_stock"]:
            return (
                f"SELECT b.branch_name, p.product_name, c.category_name, p.selling_price, i.quantity, i.min_reorder_level "
                f"FROM inventory i JOIN products p ON i.product_id = p.product_id JOIN categories c ON p.category_id = c.category_id "
                f"JOIN branches b ON i.branch_id = b.branch_id WHERE i.quantity <= i.min_reorder_level {where_branch} "
                f"ORDER BY i.quantity ASC, b.branch_name",
                "low_stock",
            )

        is_last_day = any(k in p for k in ["اخر يوم", "آخر يوم", "احدث يوم", "أحدث يوم", "اليوم الاخير", "اليوم الأخير"]) or (
            any(w in p.split() for w in ["اليوم", "امس", "أمس", "مبارح"]) and any(s in p for s in ["مبيعات", "ارباح", "أرباح", "بعنا", "انباع", "فواتير", "دخل"])
        )
        if is_last_day:
            return (
                f"SELECT s.invoice_number AS invoice_num, b.branch_name AS branch, p.product_name AS product, "
                f"si.quantity AS qty, si.unit_price AS price, si.subtotal AS total, s.sale_date AS sale_time "
                f"FROM sales s JOIN sale_items si ON s.sale_id = si.sale_id JOIN products p ON si.product_id = p.product_id "
                f"JOIN branches b ON s.branch_id = b.branch_id "
                f"WHERE DATE(s.sale_date) = (SELECT MAX(DATE(sale_date)) FROM sales) {where_branch} ORDER BY s.sale_date DESC LIMIT 100",
                "date_sales_items",
            )

        if any(k in p for k in ["اكثر يوم", "أكثر يوم", "اعلى يوم", "أعلى يوم"]):
            return (
                f"SELECT DATE(s.sale_date) AS sale_day, COUNT(s.sale_id) AS total_orders, "
                f"ROUND(SUM(s.net_amount), 2) AS total_revenue_jod, ROUND(AVG(s.net_amount), 2) AS avg_invoice_jod "
                f"FROM sales s JOIN branches b ON s.branch_id = b.branch_id WHERE 1=1 {where_branch} "
                f"GROUP BY DATE(s.sale_date) ORDER BY total_revenue_jod DESC LIMIT 10",
                "date_sales_summary",
            )

        if not (intent["is_full_inv"] or self.wants_inventory(user_prompt)):
            return "", "no_match"

        # one column per branch, read from the data instead of fixed branch names
        _, branch_rows, _ = self.db.execute_query(f"SELECT b.branch_id, b.branch_name FROM branches b WHERE 1=1 {where_branch} ORDER BY b.branch_id")
        per_branch = "".join(
            f"SUM(CASE WHEN b.branch_id = {int(b['branch_id'])} THEN i.quantity ELSE 0 END) AS {self.db._quote_identifier(str(b['branch_name']))}, "
            for b in branch_rows[:8]
        )
        return (
            f"SELECT p.product_name AS product_name, c.category_name AS category_name, p.selling_price AS selling_price, "
            f"{per_branch}SUM(i.quantity) AS total_stock "
            f"FROM inventory i JOIN products p ON i.product_id = p.product_id JOIN categories c ON p.category_id = c.category_id "
            f"JOIN branches b ON i.branch_id = b.branch_id WHERE 1=1 {where_branch} GROUP BY p.product_id, p.product_name, c.category_name, p.selling_price ORDER BY total_stock DESC LIMIT 500",
            "full_inventory",
        )


_CONDITION = r"((?:\w+\s*\.\s*)?(?:\[[^\]]+\]|\"[^\"]+\"|[^\W\d]\w*))\s*(?:=|LIKE\b)\s*(?:__SQL_LIT_(\d+)__|(\d+(?:\.\d+)?))(?![\w.])"


def either_or(sql: str, literals: List[str]) -> str:
    """"a = 'x' OR a LIKE '%x%' AND branch = '44'" means all of the first part in every branch to a database.
    Conditions that name the same column or the same value belong together, so they get their parentheses."""
    if not (re.search(r"\bOR\b", sql, re.IGNORECASE) and re.search(r"\bAND\b", sql, re.IGNORECASE)):
        return sql
    said = lambda m: (re.sub(r"\s", "", m[1]).lower(), literals[int(m[2])].strip("'%").lower() if m[2] else m[3])  # noqa: E731
    out, at = [], 0
    while first := re.compile(_CONDITION, re.IGNORECASE).search(sql, at):
        (column, value), end = said(first), first.end()
        while more := re.compile(rf"\s+OR\s+{_CONDITION}", re.IGNORECASE).match(sql, end):
            if said(more)[0] != column and said(more)[1] != value:
                break
            end = more.end()
        chain = sql[first.start():end]
        out += [sql[at:first.start()], f"({chain})" if end > first.end() else chain]
        at = end
    return "".join([*out, sql[at:]])


def shape_problem(sql: str, words: str) -> str:
    """What is wrong with the form of a query, in words the model can act on."""
    top = re.match(r"\s*SELECT\s+(.*?)\s+FROM\b", sql, re.I | re.S)
    parts = re.split(r",(?![^()]*\))", top[1]) if top else []
    totals = [p for p in parts if re.search(r"\b(?:SUM|COUNT|AVG|MIN|MAX)\s*\(", p, re.I)]
    if totals and len(totals) < len(parts) and not re.search(r"\bGROUP\s+BY\b|\bOVER\s*\(", sql, re.I):
        return "A column next to SUM or COUNT needs GROUP BY."
    if re.search(r"(?<!\w)(?:دفع|دفعنا|دفعوا|صرف|صرفنا|ايراد|ايرادات|دخل|دخلنا)(?!\w)", words) and totals and not re.search(r"\b(?:SUM|AVG|MAX|MIN)\s*\(", sql, re.I):
        return "The question is about money: use SUM of the amount, not COUNT."
    return ""


def no_number(rows: List[Dict[str, Any]], words: str) -> bool:
    """Names only, for a question about amounts."""
    return bool(rows) and bool(re.search(r"(?<!\w)(?:كم|عدد|مجموع|متوسط|ايراد|ايرادات|نسبه)(?!\w)", words)) and not any(
        isinstance(v, (int, float, Decimal)) for row in rows for v in row.values())


def unnamed(rows: List[Dict[str, Any]], prompt: str) -> bool:
    """Several numbers and nothing that says what each one is, or a share between 0 and 1."""
    values = [v for row in rows for v in row.values()]
    numbers = all(isinstance(v, (int, float, Decimal)) for v in values)
    return numbers and (len(rows) > 1 or (len(values) == 1 and "نسب" in prompt and 0 < values[0] < 1))
