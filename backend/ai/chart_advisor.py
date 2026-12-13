import json
import re
from typing import Any, Callable, Dict, List, Optional

from backend.ai.english import is_english, question_to_arabic
from backend.ai.intent_analyzer import normalize_arabic
from backend.ai.schema_profiler import build_source_signature, dialect_display_name, format_limit_query, get_sql_dialect


class ChartAdvisor:
    """Generates schema-grounded Chart.js comparisons and filtered AI chart suggestions."""

    def __init__(
        self,
        db: Any,
        get_llama_fn: Optional[Callable[[], Any]] = None,
        chat_fn: Optional[Callable[..., Any]] = None,
        sanitize_fn: Optional[Callable[[str, Optional[str]], str]] = None,
        retry_sql_fn: Optional[Callable[[str, str, str], Optional[str]]] = None,
        metrics: Any = None,
        any_table: Any = None,
    ):
        self._metrics, self._any_table = metrics, any_table
        self.db = db
        self._get_llama_fn = get_llama_fn or (lambda: None)
        self._chat_fn = chat_fn or (lambda llama, **kw: llama.create_chat_completion(**kw))
        self._sanitize_fn = sanitize_fn
        self._retry_sql_fn = retry_sql_fn
        self._chart_suggestions_cache: Optional[Dict[str, Any]] = None

    @staticmethod
    def extract_schema_roles(tables: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Inspect actual columns across tables to identify real semantic dimensions."""
        all_cols: List[str] = []
        primary_tbl = sorted(tables, key=lambda x: x.get("row_count", 0), reverse=True)[0]
        p_cols = list(primary_tbl.get("columns", []))
        for t in tables:
            if isinstance(t, dict):
                all_cols.extend([str(c) for c in t.get("columns", [])])

        all_lower = [c.lower() for c in all_cols]
        cat_tokens = ["category", "genre", "platform", "dept", "department", "type", "branch", "قسم", "تصنيف", "فئة", "نوع", "منصة", "فرع"]
        cat_col = next((c for c in p_cols if any(k in c.lower() for k in cat_tokens)), None)
        alt_cat_col = next(
            (c for c in p_cols if c != cat_col and any(k in c.lower() for k in cat_tokens + ["payment", "publisher", "developer", "دفع", "ناشر", "مطور"])),
            None,
        )
        entity_col = next(
            (c for c in p_cols if any(k in c.lower() for k in ["product_name", "item_name", "title", "name", "game", "اسم", "صنف", "موديل", "عنوان"]) and not any(b in c.lower() for b in ["branch", "category", "dept", "فرع", "قسم", "تصنيف"])),
            None,
        )
        metric_col = next(
            (c for c in p_cols if any(k in c.lower() for k in ["total", "sales", "revenue", "amount", "positive_ratings", "ratings", "score", "price", "quantity", "qty", "stock", "playtime", "customers", "مبيعات", "إجمالي", "سعر", "كمية", "تقييم"]) and not any(b in c.lower() for b in ["id", "code", "كود"])),
            None,
        )
        return {
            "primary_table": primary_tbl["name"],
            "has_branch": any(k in c for c in all_lower for k in ["branch", "فرع", "city", "مدينة", "store_id", "location"]),
            "has_payment": any(k in c for c in all_lower for k in ["payment", "دفع", "كاش", "طريقة_الدفع"]),
            "has_stock": any(k in c for c in all_lower for k in ["stock", "quantity", "qty", "مخزون", "كمية", "الرصيد"]),
            "has_dept": any(k in c for c in all_lower for k in ["department", "dept", "قسم"]),
            "cat_col": cat_col,
            "alt_cat_col": alt_cat_col,
            "entity_col": entity_col,
            "metric_col": metric_col,
            "price_col": next((c for c in p_cols if any(k in c.lower() for k in ["price", "selling_price", "cost", "سعر", "تكلفة"])), None),
            "date_col": next((c for c in p_cols if any(k in c.lower() for k in ["date", "time", "created", "release", "تاريخ", "اصدار", "يوم", "وقت"])), None),
        }

    @staticmethod
    def filter_suggestions_against_schema(suggestions: List[str], roles: Dict[str, Any]) -> List[str]:
        """Remove any chart suggestion referencing dimensions absent from schema."""
        filtered: List[str] = []
        seen = set()
        for raw in suggestions or []:
            s = str(raw or "").strip()
            if not s or len(s) < 6:
                continue
            low = normalize_arabic(s)
            if not roles.get("has_branch") and any(w in low for w in ["فروع", "فرع", "فروعنا"]):
                continue
            if not roles.get("has_payment") and any(w in low for w in ["طرق الدفع", "دفع", "نقدي", "بطاقه", "كاش"]):
                continue
            if not roles.get("has_stock") and any(w in low for w in ["مخزون", "مستودع", "رصيد القطع"]):
                continue
            if not roles.get("has_dept") and "مبيعات الاقسام" in low:
                continue
            if s not in seen:
                seen.add(s)
                filtered.append(s)
        return filtered

    def generate_custom_chart(self, prompt: str) -> Dict[str, Any]:
        """Generate dialect-safe aggregated Chart.js payload and grounded follow-up prompts."""
        tables = self.db.get_discovered_tables()
        if not tables:
            return {"success": False, "error": "لا توجد قاعدة بيانات متصلة."}

        schema = self.db.get_schema()
        llama = self._get_llama_fn()
        dialect = get_sql_dialect(self.db)
        dialect_label = dialect_display_name(dialect)

        asked = question_to_arabic(prompt) if is_english(prompt) else prompt
        norm_p = normalize_arabic(asked)
        if any(w in norm_p or w in prompt.lower() for w in ["توزيع", "نسب", "حصص", "دائري", "طرق الدفع", "share", "percent", "pie", "payment"]):
            chart_type = "doughnut"
        elif any(w in norm_p for w in ["تطور", "مسار", "عبر الزمن", "اشهر", "ايام", "شهري", "يومي", "خطي"]):
            chart_type = "line"
        else:
            chart_type = "bar"

        sql_query = None
        cols, rows, err = [], [], ""
        # السؤال المفهوم يُحسب بنفس تعريفات الشات، والباقي للنموذج
        shop = not (self._any_table and self._any_table.covers_everything())
        answer = self._metrics.answer(asked) if self._metrics and shop else None
        if answer is None and self._any_table and not shop:
            answer = self._any_table.answer(prompt)
        missing = self._metrics.missing_data_note(asked) if self._metrics and shop and not answer else ""
        if missing:
            return {"success": False, "error": missing}
        if answer and answer["spec"].get("dim") not in (None, "rows") and answer["rows"]:
            label_col, main = answer["columns"][0][0], answer["main"]
            main_label = next(label for alias, label, _ in answer["columns"] if alias == main)
            cols = [label_col, main_label]
            by = answer["spec"].get("dim") or ""
            over_time = by in ("month", "day", "hour") and not answer["spec"].get("ranked") or bool(re.fullmatch(r"\d{4}-\d\d(?:-\d\d)?", str(answer["rows"][0][label_col])))
            picked = answer["rows"][-31:] if over_time else answer["rows"][:12]
            chart_type = "line" if over_time else "bar" if chart_type == "line" else chart_type
            rows = [{label_col: r[label_col], main_label: r[main]} for r in picked]
            sql_query = answer["sql"]
        elif llama:
            limit_rule = "Use `SELECT TOP 10 ...` (T-SQL, no LIMIT)." if dialect == "mssql" else "LIMIT to 10 rows maximum."
            llm_prompt = f"""You are a business intelligence and Chart.js expert for {dialect_label}.
Database Schema:
{schema}

User Chart/Comparison Request: "{prompt}"

Instructions:
1. Write a single {dialect_label} SELECT query returning EXACTLY 2 columns:
   - Column 1: Category/Entity/Label string.
   - Column 2: Aggregated numeric metric (SUM, COUNT, AVG).
2. Group by Column 1 and order by Column 2 DESC or date ASC.
3. {limit_rule}
4. Output ONLY the raw executable {dialect_label} SELECT query without markdown or explanations.

SQL Query:"""
            try:
                res = self._chat_fn(
                    llama,
                    messages=[
                        {"role": "system", "content": f"You are an expert {dialect_label} query generator for charts. Output ONLY raw SELECT query."},
                        {"role": "user", "content": llm_prompt},
                    ],
                    max_tokens=160,
                    temperature=0.0,
                )
                raw = res.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
                clean = re.sub(r"```sql\s*|```\s*", "", raw, flags=re.IGNORECASE).strip()
                m = re.search(r"((?:SELECT|WITH)\s+.+)", clean, re.IGNORECASE | re.DOTALL)
                if m:
                    sql_query = m.group(1).strip().rstrip(";")
            except Exception as e:
                print(f"[StoreAI] Chart SQL error: {e}")

        if sql_query and not rows:
            sql_query = self._sanitize_fn(sql_query, dialect) if self._sanitize_fn else sql_query
            cols, rows, err = self.db.execute_query(sql_query)
            if err and self._retry_sql_fn:
                retry_sql = self._retry_sql_fn(prompt, sql_query, err)
                if retry_sql:
                    retry_sql = self._sanitize_fn(retry_sql, dialect) if self._sanitize_fn else retry_sql
                    r_cols, r_rows, r_err = self.db.execute_query(retry_sql)
                    if not r_err and r_rows:
                        sql_query, cols, rows, err = retry_sql, r_cols, r_rows, r_err

        if not rows and self._metrics and self._metrics.breakdown("revenue", ("month",)):
            return {"success": False, "error": "ما قدرت أفهم الرسم المطلوب. جرّب مثلاً: مبيعات كل فرع، أو المبيعات حسب الشهر."}

        if not rows:
            sales_keywords = ["order", "sale", "invoice", "مبيعات", "فواتير", "طلبيات", "طلبات"]
            target_tbl_info = next((t for t in tables if any(k in t["name"].lower() for k in sales_keywords)), tables[0])
            t_name, t_cols = target_tbl_info["name"], target_tbl_info["columns"]

            cat_c = next((c for c in t_cols if c.lower() in norm_p or c.lower() in prompt.lower()), None)
            if not cat_c:
                if any(w in norm_p for w in ["فرع", "فروع", "مدينة", "مناطق"]):
                    cat_c = next((c for c in t_cols if any(k in c.lower() for k in ["branch", "فرع", "city", "مدينة"])), None)
                elif any(w in norm_p for w in ["منصه", "منصات", "platform"]):
                    cat_c = next((c for c in t_cols if "platform" in c.lower() or "منص" in c.lower()), None)
                elif any(w in norm_p for w in ["قسم", "اقسام", "تصنيف", "فئه", "نوع", "انواع"]):
                    cat_c = next((c for c in t_cols if any(k in c.lower() for k in ["category", "genre", "dept", "department", "type", "قسم", "تصنيف", "فئة", "نوع"])), None)
                elif any(w in norm_p for w in ["منتج", "منتجات", "صنف", "اصناف", "موديل", "سلعه", "العاب", "لعبه"]):
                    cat_c = next((c for c in t_cols if any(k in c.lower() for k in ["product", "item", "name", "title", "اسم", "موديل", "صنف"])), None)
                elif any(w in norm_p for w in ["تاريخ", "شهر", "يوم", "سنه", "فتره", "وقت", "اصدار"]):
                    cat_c = next((c for c in t_cols if any(k in c.lower() for k in ["date", "time", "created", "release", "تاريخ", "يوم"])), None)

            if not cat_c:
                cat_c = next((c for c in t_cols if any(k in c.lower() for k in ["branch", "category", "genre", "platform", "dept", "product", "title", "name", "type", "فرع", "قسم", "اسم"])), t_cols[0])

            num_priority = [
                "إجمالي_المبلغ", "المبلغ_الإجمالي", "إجمالي", "total_amount", "total_sales",
                "total", "amount", "sales", "revenue", "positive_ratings", "ratings", "score",
                "مبلغ", "سعر_البيع", "سعر", "price", "subtotal", "playtime", "customers",
                "qty", "quantity", "stock", "كمية", "عدد",
            ]
            num_c = next((c for kw in num_priority for c in t_cols if kw in c.lower() and c != cat_c), None)

            q_t = self.db._quote_identifier(t_name) if hasattr(self.db, "_quote_identifier") else f"[{t_name}]"
            q_cat = self.db._quote_identifier(cat_c) if hasattr(self.db, "_quote_identifier") else f"[{cat_c}]"
            if num_c:
                q_num = self.db._quote_identifier(num_c) if hasattr(self.db, "_quote_identifier") else f"[{num_c}]"
                raw_fb = f"SELECT {q_cat}, ROUND(SUM({q_num}), 2) AS metric FROM {q_t} GROUP BY {q_cat} ORDER BY metric DESC"
            else:
                raw_fb = f"SELECT {q_cat}, COUNT(*) AS metric FROM {q_t} GROUP BY {q_cat} ORDER BY metric DESC"
            fallback_sql = format_limit_query(raw_fb, 10, dialect)
            f_cols, f_rows, f_err = self.db.execute_query(fallback_sql)
            if f_rows:
                sql_query, cols, rows, err = fallback_sql, f_cols, f_rows, f_err

        if err or not rows:
            return {"success": False, "error": f"تعذر استخراج بيانات الرسم: {err or 'لا توجد نتائج مطابقة'}"}

        lbl_col, val_col = cols[0], cols[1] if len(cols) > 1 else cols[0]
        labels = [str(r.get(lbl_col, "")) for r in rows]
        values = [float(r.get(val_col, 0) or 0) for r in rows]

        palette = [
            "rgba(56, 189, 248, 0.75)", "rgba(129, 140, 248, 0.75)",
            "rgba(52, 211, 153, 0.75)", "rgba(251, 191, 36, 0.75)",
            "rgba(244, 114, 182, 0.75)", "rgba(167, 139, 250, 0.75)",
            "rgba(45, 212, 191, 0.75)", "rgba(251, 146, 60, 0.75)",
        ]
        border_palette = [c.replace("0.75", "1.0") for c in palette]

        ranked = sorted(zip(values, labels), key=lambda v: -v[0])
        top_val, top_name = ranked[0] if ranked else (0.0, "")
        summary = f"الأعلى {top_name}: {top_val:,.10g}."
        if len(labels) >= 2:
            second_val, second_name = ranked[1]
            diff = round(top_val - second_val, 2)
            pct = (diff / second_val * 100) if second_val else 0
            summary += f" وبعده {second_name}: {second_val:,.10g}، يعني الأول أعلى بـ{diff:,.10g} ({pct:.1f}%)." if second_val > 0 and diff else f" وبعده {second_name}: {second_val:,.10g}."

        roles = self.extract_schema_roles(tables)
        candidates: List[str] = []
        if top_name and roles.get("entity_col") and roles.get("metric_col"):
            candidates.append(f"أعلى العناصر ({roles['entity_col']}) في {top_name} حسب {roles['metric_col']}")
        if roles.get("alt_cat_col") and roles.get("metric_col"):
            candidates.append(f"مقارنة {roles['metric_col']} حسب ({roles['alt_cat_col']})")
        if roles.get("cat_col") and roles.get("price_col") and roles["cat_col"] != roles["price_col"]:
            candidates.append(f"متوسط ({roles['price_col']}) بحسب ({roles['cat_col']})")
        ideas = self.get_dynamic_chart_suggestions()
        if not shop or (self._metrics and self._metrics.breakdown("revenue", ("month",))):
            candidates = []  # the ideas are charts the app can surely draw
        follow_up_charts = self.filter_suggestions_against_schema(candidates + ideas, roles)[:5]

        return {
            "success": True,
            "chart_type": chart_type,
            "title": prompt,
            "labels": labels,
            "values": values,
            "metric_name": val_col,
            "backgroundColors": palette[: len(labels)],
            "borderColors": border_palette[: len(labels)],
            "summary": summary,
            "sql": sql_query,
            "suggested_charts": follow_up_charts,
        }

    def get_dynamic_chart_suggestions(self) -> List[str]:
        """Generate schema-grounded chart suggestions cached by schema signature."""
        try:
            tables = self.db.get_discovered_tables()
            if not tables:
                return []

            roles = self.extract_schema_roles(tables)
            sig = build_source_signature(self.db, 0) + ":" + "|".join(
                f"{t.get('name')}:{','.join(t.get('columns', []))}" for t in tables[:3]
            )
            if self._chart_suggestions_cache and self._chart_suggestions_cache.get("sig") == sig:
                return self._chart_suggestions_cache["items"]

            if self._metrics and self._metrics.breakdown("revenue", ("month",)):
                # بيانات محل: رسوم محسوبة يقدر التطبيق يرسمها أكيد
                ideas = ["مبيعات كل فرع", "المبيعات حسب الشهر", "مبيعات كل قسم", "أكثر الأصناف مبيعاً", "المبيعات حسب طريقة الدفع", "المبيعات حسب يوم الأسبوع"]
                return [i for i in ideas if (self._metrics.answer(i) or {}).get("rows")][:5]

            if self._any_table and self._any_table.covers_everything():
                ideas = [q for q in self._any_table.example_questions() if " حسب " in q][:5]
                if ideas:
                    self._chart_suggestions_cache = {"sig": sig, "items": ideas}
                    return ideas

            llm_candidates: List[str] = []
            llama = self._get_llama_fn()
            if llama:
                try:
                    schema_brief = "\n".join(
                        f"Table {t.get('name')}: {', '.join(t.get('columns', [])[:14])}"
                        for t in tables[:3]
                    )
                    llm_prompt = f"""Based ONLY on these exact tables and columns:
{schema_brief}

Generate 5 short chart/comparison ideas in Arabic (each referencing actual columns like {roles.get('cat_col') or 'category'} or {roles.get('metric_col') or 'metric'}).
Rules:
- NEVER mention branches (فروع), payment methods (طرق الدفع), or stock (مخزون) unless matching columns exist above!
- Output ONLY a JSON array of 5 Arabic strings."""
                    res = self._chat_fn(
                        llama,
                        messages=[
                            {"role": "system", "content": "Output ONLY a JSON array of 5 concise Arabic chart ideas."},
                            {"role": "user", "content": llm_prompt},
                        ],
                        max_tokens=260,
                        temperature=0.1,
                    )
                    raw = res.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
                    m_arr = re.search(r"(\[[\s\S]*\])", raw)
                    if m_arr:
                        parsed = json.loads(m_arr.group(1))
                        if isinstance(parsed, list):
                            llm_candidates = self.filter_suggestions_against_schema([str(x) for x in parsed], roles)
                except Exception as e:
                    print(f"[StoreAI] LLM chart suggestions note: {e}")

            schema_candidates: List[str] = []
            cat_c, alt_c = roles.get("cat_col"), roles.get("alt_cat_col")
            ent_c, met_c = roles.get("entity_col"), roles.get("metric_col")
            price_c, date_c = roles.get("price_col"), roles.get("date_col")

            if cat_c and met_c:
                schema_candidates.append(f"مقارنة {met_c} حسب ({cat_c})")
            if alt_c:
                schema_candidates.append(f"توزيع السجلات حسب ({alt_c})")
            if cat_c and price_c and cat_c != price_c:
                schema_candidates.append(f"متوسط السعر ({price_c}) حسب ({cat_c})")
            if ent_c and met_c:
                schema_candidates.append(f"أعلى 8 عناصر في ({ent_c}) حسب ({met_c})")
            elif ent_c:
                schema_candidates.append(f"توزيع أبرز العناصر ({ent_c})")
            if date_c and met_c:
                schema_candidates.append(f"المسار الزمني لـ ({met_c}) عبر ({date_c})")
            elif date_c:
                schema_candidates.append(f"التوزيع الزمني للسجلات عبر ({date_c})")
            if roles.get("has_branch") and met_c:
                schema_candidates.append("مقارنة أداء الفروع والمبيعات")
            if roles.get("has_payment"):
                schema_candidates.append("توزيع نسب طرق الدفع")

            unique = self.filter_suggestions_against_schema(llm_candidates + schema_candidates, roles)[:5]
            if unique:
                self._chart_suggestions_cache = {"sig": sig, "items": unique}
            return unique
        except Exception as e:
            print(f"[StoreAI] Error in dynamic chart suggestions: {e}")
            return []
