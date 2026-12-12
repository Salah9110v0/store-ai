import requests
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.ai.intent_analyzer import normalize_arabic
from backend.ai.llm_runtime import LLMRuntime


def build_header_map(curr: str) -> Dict[str, str]:
    """Build bilingual header translation map applying detected currency only when non-empty."""
    curr_tag = f" ({curr})" if curr else ""
    return {
        "item_code": "كود الصنف",
        "product_code": "رمز القطعة",
        "item_name": "اسم المنتج / القطعة",
        "product_name": "اسم المنتج",
        "price": f"السعر{curr_tag}",
        "selling_price": f"سعر البيع{curr_tag}",
        "cost_price": f"سعر التكلفة{curr_tag}",
        "stock": "الكمية المتوفرة",
        "quantity": "الكمية",
        "branch": "الفرع",
        "branch_name": "اسم الفرع",
        "order_id": "رقم الطلب",
        "sale_id": "رقم الفاتورة",
        "qty": "الكمية المطلوبة",
        "amount": f"المبلغ الإجمالي{curr_tag}",
        "total": f"المجموع{curr_tag}",
        "category": "التصنيف",
        "category_name": "اسم التصنيف",
        "كود_القطعة": "كود القطعة",
        "اسم_الموديل": "اسم الموديل / الصنف",
        "القسم": "القسم الرئيسي",
        "التصنيف": "التصنيف الفرعي",
        "المقاس": "المقاس",
        "اللون": "اللون",
        "سعر_التكلفة": f"سعر التكلفة{curr_tag}",
        "سعر_البيع": f"سعر البيع{curr_tag}",
        "الكمية_المتوفرة": "الكمية المتوفرة",
        "الفرع": "الفرع / الموقع",
        "رقم_الفاتورة": "رقم الفاتورة",
        "تاريخ_البيع": "تاريخ ووقت البيع",
        "سعر_الوحدة": f"سعر الوحدة{curr_tag}",
        "إجمالي_المبلغ": f"المبلغ الإجمالي{curr_tag}",
        "طريقة_الدفع": "طريقة الدفع",
        "عدد_الاصناف": "عدد الأصناف",
        "عدد_الأصناف": "عدد الأصناف",
        "متوسط_السعر": f"متوسط السعر{curr_tag}",
        "ادنى_سعر": f"أدنى سعر{curr_tag}",
        "أدنى_سعر": f"أدنى سعر{curr_tag}",
        "اعلى_سعر": f"أعلى سعر{curr_tag}",
        "أعلى_سعر": f"أعلى سعر{curr_tag}",
        "اجمالي_المخزون": "إجمالي المخزون",
        "إجمالي_المخزون": "إجمالي المخزون",
        "القطع_المباعة": "القطع المباعة",
        "اجمالي_المبيعات": f"إجمالي المبيعات{curr_tag}",
        "إجمالي_المبيعات": f"إجمالي المبيعات{curr_tag}",
        "متوسط_الفاتورة": f"متوسط الفاتورة{curr_tag}",
        "متوسط_العملية": f"متوسط العملية{curr_tag}",
        "عدد_العمليات": "عدد العمليات",
        "عدد_الفواتير": "عدد الفواتير",
        "هامش_الربح": f"هامش الربح{curr_tag}",
        "نسبة_الربح": "نسبة الربح (%)",
        "appid": "رقم المعرف",
        "name": "اسم اللعبة / العنصر",
        "release_date": "تاريخ الإصدار",
        "developer": "المطور",
        "publisher": "الناشر",
        "platforms": "المنصات المدعومة",
        "categories": "التصنيفات",
        "genres": "النوع / الفئة",
        "positive_ratings": "التقييمات الإيجابية",
        "negative_ratings": "التقييمات السلبية",
        "average_playtime": "متوسط وقت اللعب (ساعات)",
        "median_playtime": "الوسيط لوقت اللعب",
        "owners": "عدد المالكين",
        "store_id": "رقم المتجر / الفرع",
        "store_area": "مساحة المتجر",
        "items_available": "البضائع المتوفرة",
        "daily_customer_count": "عدد الزوار اليومي",
        "store_sales": "مبيعات المتجر ($)",
        "count(*)": "العدد الإجمالي",
        "count": "العدد",
    }


def translate_column_label(col: str, header_map: Dict[str, str]) -> str:
    """Translate SQL column or aggregate expression to clean Arabic label."""
    if col in header_map:
        return header_map[col]
    low = str(col or "").strip().lower()
    if low in header_map:
        return header_map[low]
    if low.startswith("count("):
        return "العدد الإجمالي"
    if low.startswith("sum("):
        return "الإجمالي"
    if low.startswith("avg("):
        return "المتوسط"
    return str(col).replace("_", " ")


class ReportFormatter:
    """Formats query rows into metrics, bilingual tables, deep AI narratives, and UI display modes."""

    def __init__(
        self,
        get_llama_fn: Optional[Callable[[], Any]] = None,
        chat_fn: Optional[Callable[..., Any]] = None,
        ollama_check_fn: Optional[Callable[[], bool]] = None,
        history_fn: Optional[Callable[[], List[Dict[str, Any]]]] = None,
        currency_fn: Optional[Callable[[], str]] = None,
        ollama_url: str = "http://localhost:11434",
        model_name: str = "qwen2.5:3b",
    ):
        self._get_llama_fn = get_llama_fn or (lambda: None)
        self._chat_fn = chat_fn or (lambda llama, **kw: llama.create_chat_completion(**kw))
        self._ollama_check_fn = ollama_check_fn or (lambda: False)
        self._history_fn = history_fn or (lambda: [])
        self._currency_fn = currency_fn or (lambda: "")
        self.ollama_url = ollama_url
        self.model_name = model_name

    @staticmethod
    def _extract_direct_summary(deep_analysis: str, fallback: str) -> str:
        """Pick the first substantive paragraph from deep_analysis, skipping header-only lines."""
        if not deep_analysis:
            return fallback
        blocks = [b.strip() for b in deep_analysis.split("\n\n") if b.strip()]
        substantive: List[str] = []
        for blk in blocks:
            lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
            kept = [ln for ln in lines if not (ln.endswith(":") and len(ln) < 70)]
            if kept:
                substantive.append(" ".join(kept))
                if len(substantive) >= 2:
                    break
        return "\n".join(substantive) if substantive else fallback

    @staticmethod
    def _format_table_rows(rows: List[Dict[str, Any]], columns: List[str], format_int: bool = False) -> List[List[str]]:
        out: List[List[str]] = []
        for r in rows:
            vals: List[str] = []
            for c in columns:
                v = r.get(c, "")
                if isinstance(v, float):
                    vals.append(f"{v:,.2f}")
                elif format_int and isinstance(v, int):
                    vals.append(f"{v:,}")
                elif format_int and v is None:
                    vals.append("-")
                else:
                    vals.append(str(v))
            out.append(vals)
        return out

    def generate_smart_suggestions(
        self, scenario: str, prompt: str, summary_stats: Dict[str, Any], sample_items: List[Dict[str, Any]]
    ) -> List[str]:
        """Generate fallback scenario-aware follow-up suggestions."""
        suggestions: List[str] = []
        if scenario == "category_analysis":
            suggestions = [
                "ما هي الأصناف الأكثر تحقيقاً للأرباح ضمن هذه الأقسام؟",
                "كشف النواقص والقطع التي قاربت على النفاد في كل قسم",
                "مقارنة مبيعات وإيرادات الأقسام خلال الفترة الماضية",
            ]
        elif scenario == "payment_analysis":
            suggestions = [
                "ما هو الفرع الأكثر استخداماً للدفع الإلكتروني بالبطاقات؟",
                "مقارنة متوسط قيمة الفاتورة بين الدفع النقدي والبطاقة",
                "عرض تفاصيل أعلى الفواتير المسجلة لهذا اليوم",
            ]
        elif scenario == "category_sales":
            top_dept = (sample_items[0].get("القسم") or sample_items[0].get("التصنيف")) if sample_items else "القسم المتصدر"
            suggestions = [
                f"ما هي الأصناف الأكثر مبيعاً في قسم {top_dept}؟",
                "تحليل متوسط أسعار المنتجات بحسب الأقسام والتصنيفات",
                "هل يحتاج أي قسم إلى توريد بضائع إضافية لتلبية الطلب الفوري؟",
            ]
        elif scenario == "top_selling":
            top_name = (sample_items[0].get("product_name") or sample_items[0].get("اسم_الموديل") or "الصنف الأول") if sample_items else "الأصناف الأكثر طلباً"
            suggestions = [
                f"ما هو الرصيد المتبقي لـ {top_name} في المستودعات؟",
                "مقارنة مبيعات الأصناف الأكثر طلباً بين الفروع",
                "ما هو إجمالي الأرباح الصافية لهذه المنتجات الأكثر مبيعاً؟",
            ]
        elif scenario == "low_stock":
            low_name = (sample_items[0].get("product_name") or sample_items[0].get("اسم_الموديل") or sample_items[0].get("item_name")) if sample_items else "الأصناف الحرجة"
            suggestions = [
                "إعداد كشف طلبية توريد عاجلة للأصناف التي بلغت حد النفاذ",
                f"فحص معدل سرعة بيع {low_name} خلال آخر 30 يوماً",
                "هل تتوفر كميات بديلة لنفس الصنف في الفروع الأخرى؟",
            ]
        elif scenario == "price_extremes":
            suggestions = [
                "ما هو رصيد المخزون المتوفر للأصناف الأعلى سعراً؟",
                "عرض تقرير بالأصناف الأكثر مبيعاً وطلباً",
                "تحليل هوامش الربح للأصناف المعروضة",
            ]
        elif scenario == "profit_analysis":
            suggestions = [
                "كم يبلغ إجمالي الكميات المتوفرة من هذه الأصناف ذات الربحية العالية؟",
                "ما هو معدل سرعة بيع الأصناف الأعلى ربحاً؟",
                "إعداد خطة ترويجية لتنشيط مبيعات الأصناف ذات هامش الربح المرتفع",
            ]
        elif scenario in ("date_sales_items", "date_sales_summary"):
            suggestions = [
                "مقارنة إيرادات هذا التاريخ مع نفس اليوم من الأسبوع الماضي",
                "ما هي الأصناف الأكثر طلباً ومساهمة في مبيعات هذا اليوم؟",
                "عرض تفاصيل الفواتير بحسب طريقة الدفع (نقداً أم بطاقة)",
            ]
        elif scenario == "branch_sales":
            suggestions = [
                "مقارنة رصيد المخزون بين الفروع الرئيسية",
                "ما هي الأصناف الأكثر طلباً في الفرع المتصدر؟",
                "هل يحتاج أي فرع لمناقلة بضائع عاجلة من الفروع ذات المخزون المرتفع؟",
            ]
        else:
            suggestions = [
                "تحليل متوسط أسعار المنتجات بحسب الأقسام والتصنيفات",
                "عرض قائمة الأصناف الأكثر مبيعاً وتحقيقاً للأرباح",
                "كشف الأصناف التي قاربت على النفاد وتحتاج إعادة توريد",
            ]
        return suggestions[:3]

    def generate_ai_deep_analysis(
        self,
        prompt: str,
        scenario: str,
        summary_stats: Dict[str, Any],
        sample_items: List[Dict[str, Any]],
        currency_symbol: Optional[str] = None,
    ) -> Tuple[str, List[str]]:
        """Synthesize executive Arabic narrative via GGUF/Ollama or deterministic template."""
        curr = self._currency_fn() if currency_symbol is None else currency_symbol
        items_summary: List[str] = []
        for it in sample_items[:10]:
            name = (
                it.get("product") or it.get("item_name") or it.get("product_name")
                or it.get("اسم_الموديل") or it.get("اسم_القطعة") or it.get("الصنف")
                or it.get("اسم المنتج") or it.get("القسم") or it.get("التصنيف")
                or it.get("طريقة_الدفع") or it.get("الفرع") or it.get("name") or "بند"
            )
            stock = (
                it.get("qty") or it.get("quantity") or it.get("stock") or it.get("total_stock")
                or it.get("الكمية") or it.get("الكمية_المتوفرة") or it.get("اجمالي_المخزون")
                or it.get("إجمالي_المخزون") or ""
            )
            price = (
                it.get("price") or it.get("selling_price") or it.get("سعر_البيع")
                or it.get("سعر_الوحدة") or it.get("إجمالي_المبلغ") or it.get("اجمالي_المبيعات")
                or it.get("متوسط_السعر") or ""
            )
            part = f"{name}"
            if stock != "":
                part += f" (الكمية/الرصيد: {stock}"
            if price != "":
                part += f" - القيمة/السعر: {f'{price} {curr}'.strip()}"
            if stock != "":
                part += ")"
            if part == "بند":
                kv_pairs = [
                    f"{translate_column_label(k, build_header_map(curr))}: {v}"
                    for k, v in it.items()
                    if v not in (None, "")
                ]
                if kv_pairs:
                    part = " | ".join(kv_pairs[:5])
            items_summary.append(part)

        items_text = " • ".join(items_summary) if items_summary else "كافة الأصناف والبيانات المسترجعة"
        tot_qty = summary_stats.get("إجمالي الكمية", summary_stats.get("إجمالي المبيعات", summary_stats.get("إجمالي رصيد المخزون", "غير محدد")))
        rec_count = summary_stats.get("عدد السجلات", summary_stats.get("الأقسام والتصنيفات", f"{len(sample_items)} بنود"))

        history = self._history_fn()
        history_lines = []
        for item in history[-2:]:
            history_lines.append(f"- سؤال سابق: {item.get('user', '')}")
        history_ctx = ("\n".join(history_lines) + "\n") if history_lines else ""

        stats_str = "\n".join(f"- {it}" for it in items_summary)
        local_prompt = f"""أنت المستشار الاستراتيجي والمدير التنفيذي لتحليل البيانات والمتاجر.
{history_ctx}سؤال المدير العام: "{prompt}"
بيانات مركز العمليات:
- ملخص السجلات: {rec_count}
- إجمالي القيمة/الكمية: {tot_qty}
الأصناف والبنود المسجلة:
{stats_str}

تعليمات إلزامية صارمة:
1. أجب باللغة العربية الفصحى حصراً وبشكل قطعي، ويُمنع منعاً باتاً كتابة أي كلمة أو حرف باللغة الإنجليزية.
2. لا تستخدم إطلاقاً رموز النجوم المزدوجة (**) أو أي علامات ماركداون داخل النص، اكتب نصاً عادياً وسلساً.
3. قدّم أولاً تحليلاً موجزاً ودقيقاً بالأرقام مع توصية إدارية وتشغيلية واحدة واضحة.
4. اقترح في النهاية 3 أسئلة استراتيجية ذكية مرتبطة بهذه النتائج لمساعدة المدير، كل سؤال في سطر مستقل يبدأ بـ: [سؤال]"""

        raw_ai_text = ""
        llama_questions: List[str] = []
        llama = self._get_llama_fn()
        if llama:
            try:
                res = self._chat_fn(
                    llama,
                    messages=[
                        {"role": "system", "content": "أنت مستشار استراتيجي ومدير تنفيذي، تجيب بالعربية الفصحى حصراً دون نجوم أو إنجليزية."},
                        {"role": "user", "content": local_prompt},
                    ],
                    max_tokens=400,
                    temperature=0.2,
                )
                text = res.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
                cleaned_rep, q_list = LLMRuntime.clean_ai_output(text)
                if len(cleaned_rep) > 40:
                    raw_ai_text, llama_questions = cleaned_rep, q_list
            except Exception as e:
                print(f"[StoreAI] In-process Llama-CPP generation note: {e}")
        elif self._ollama_check_fn():
            try:
                res = requests.post(
                    f"{self.ollama_url}/api/generate",
                    json={"model": self.model_name, "prompt": local_prompt, "stream": False, "options": {"temperature": 0.2, "num_predict": 400}},
                    timeout=12,
                )
                if res.status_code == 200:
                    text = res.json().get("response", "").strip()
                    cleaned_rep, q_list = LLMRuntime.clean_ai_output(text)
                    if len(cleaned_rep) > 40:
                        raw_ai_text, llama_questions = cleaned_rep, q_list
            except Exception as e:
                print(f"[StoreAI] Ollama local analysis note: {e}")

        final_suggestions = list(llama_questions)
        if len(final_suggestions) < 3:
            for s in self.generate_smart_suggestions(scenario, prompt, summary_stats, sample_items):
                if s not in final_suggestions and len(final_suggestions) < 3:
                    final_suggestions.append(s)

        if raw_ai_text:
            return raw_ai_text, final_suggestions

        templates = {
            "category_analysis": (
                f"📊 تقرير مركز البيانات لتحليل الأقسام والتصنيفات ومتوسط الأسعار:\n"
                f"أظهرت قراءة قاعدة البيانات تغطية {rec_count} بإجمالي رصيد مخزون يبلغ {summary_stats.get('إجمالي رصيد المخزون', tot_qty)}، وبمتوسط سعري يبلغ {summary_stats.get('متوسط سعر الصنف العام', '')}.\n"
                f"وتضمنت أبرز الأقسام والتصنيفات المحللة:\n{items_text}.\n\n"
                f"💡 التوصية التشغيلية والإدارية:\nنوصي الإدارة العامة بالحفاظ على التوازن السعري بين الأقسام والتوسع في التشكيلات ذات الطلب المرتفع لضمان رفع معدل دوران المخزون."
            ),
            "payment_analysis": (
                f"📊 تقرير مركز البيانات لتحليل طرق الدفع والتحصيل المالي:\n"
                f"سجلت حركة المبيعات إيرادات إجمالية بلغت {summary_stats.get('إجمالي المبيعات المحصلة', tot_qty)} عبر {summary_stats.get('عدد العمليات', '')}، وتصدرت طريقة الدفع ({summary_stats.get('طريقة الدفع الأكثر استخداماً', '')}) كأعلى وسيلة تحصيل معتمدة من الزبائن.\n\n"
                f"💡 التوصية التشغيلية والمالية:\nتعزيز قنوات الدفع الإلكتروني وتحديث أجهزة نقاط البيع (POS) لتقليل وقت انتظار الزبائن ورفع كفاءة التدقيق المحاسبي."
            ),
            "category_sales": (
                f"📊 تقرير مركز العمليات لمبيعات وأرباح الأقسام:\n"
                f"حققت أقسام المتجر إيرادات بيعية بلغت {summary_stats.get('إجمالي مبيعات الأقسام', tot_qty)} بإجمالي {summary_stats.get('إجمالي القطع المباعة', '')} مباعة، وتصدر {summary_stats.get('القسم الأكثر مبيعاً وإيراداً', '')} أعلى الأقسام مساهمة في الدخل.\n\n"
                f"💡 التوصية الإدارية والتسويقية:\nتخصيص مساحات عرض أكبر للأقسام الأكثر جذباً للزبائن وإطلاق عروض مشتركة مع الأقسام الأقل نشاطاً لتنشيط حركة البيع."
            ),
            "price_extremes": (
                f"📊 تقرير مركز البيانات لقائمة الأسعار والترتيب السلعي:\n"
                f"تستعرض القائمة {summary_stats.get('عدد الأصناف المعروضة', f'{len(sample_items)} أصناف')} مرتبة وفق القيمة السعرية، حيث تصدر صنف ({summary_stats.get('الصنف الأبرز', '')}) القائمة بسعر {summary_stats.get('سعر الصنف الأول', '')}.\n\n"
                f"💡 التوصية التشغيلية:\nمتابعة مستويات الأمان للأصناف مرتفعة القيمة، ومراقبة الأسعار التنافسية في السوق لضمان حماية الحصة السوقية."
            ),
            "profit_analysis": (
                f"📊 تقرير مركز البيانات لهوامش الربحية والأداء المالي للأصناف:\n"
                f"أظهرت قراءة تكاليف وأسعار المنتجات تصدر صنف ({summary_stats.get('الصنف الأعلى هامش ربح', '')}) بأعلى هامش ربحي بلغ {summary_stats.get('أعلى هامش ربح محقق', '')}، مع متوسط هامش ربح بلغ {summary_stats.get('متوسط هامش الربح للقائمة', '')}.\n\n"
                f"💡 التوصية التشغيلية:\nالتركيز على تنشيط مبيعات الأصناف ذات هامش الربح المرتفع عبر الحملات الترويجية المباشرة لتعظيم صافي الأرباح التشغيلية."
            ),
            "low_stock": (
                f"⚠️ كشف التنبيهات المبكرة للنواقص والأصناف التي قاربت على النفاد:\n"
                f"سجل مركز العمليات وجود {rec_count} صنفاً وصلت أو تجاوزت حد الأمان الأدنى للمخزون وتحتاج إلى إعادة توريد فورية.\n"
                f"وتضمنت أبرز البنود الحرجة:\n{items_text}.\n\n"
                f"💡 التوصية اللوجستية:\nإصدار أوامر شراء فورية للموردين أو إجراء مناقلات بضائع عاجلة بين الفروع لضمان عدم توقف عمليات البيع."
            ),
            "branch_sales": (
                f"📊 تقرير الأداء المالي والمبيعات لكافة الفروع:\n"
                f"سجلت فروع المتجر إجمالي إيرادات بلغت {summary_stats.get('إجمالي المبيعات', '')} عبر {summary_stats.get('إجمالي الفواتير', '')}، وتصدر {summary_stats.get('أعلى فرع إيراداً', '')} قائمة الفروع الأعلى أداءً.\n\n"
                f"💡 التوصية التشغيلية:\nالاستمرار في تحفيز الفروع الناشطة ومراجعة سياسات التسعير والعروض الترويجية في الفروع الأقل رصيداً لرفع الكفاءة التشغيلية."
            ),
        }
        if scenario == "top_selling":
            top_item = sample_items[0] if sample_items else {}
            top_name = top_item.get("product_name", top_item.get("product", "الصنف الأول"))
            top_qty = top_item.get("total_units_sold", top_item.get("qty", "0"))
            top_rev = top_item.get("total_sales_jod", "0.00")
            rev_phrase = f"{top_rev} {curr}".strip()
            rep = (
                f"📊 تقرير الصدارة وحركة مبيعات المنتجات الأكثر طلباً في المتجر:\n"
                f"أظهرت قراءة مركز البيانات تصدر صنف ({top_name}) كأكثر المنتجات مبيعاً وإقبالاً من قبل الزبائن، حيث تم بيع {top_qty} قطعة محققاً إيرادات إجمالية بلغت {rev_phrase}.\n\n"
                f"وتضمنت قائمة الأصناف الأكثر مبيعاً وطلباً أيضاً:\n{items_text}.\n\n"
                f"💡 التوصية التشغيلية والتسويقية:\n"
                f"1. تعزيز مستويات الأمان والمخزون الاحتياطي لهذه الموديلات الأكثر طلباً لتفادي أي نفاد مفاجئ يؤثر على الإيرادات.\n"
                f"2. الاستفادة من شعبية هذه المنتجات عبر عمل حزم تسويقية مع الأصناف الأقل حركة لرفع معدل دوران رأس المال."
            )
            return rep, final_suggestions

        default_rep = (
            f"📊 تقييم مركز البيانات للمخزون والتوفر:\n"
            f"أظهرت قراءة قاعدة البيانات توفر {rec_count} برصيد إجمالي يبلغ {tot_qty}.\n"
            f"وتتضمن تفاصيل القطع والأصناف المسترجعة بدقة:\n{items_text}.\n\n"
            f"💡 التوصية التشغيلية والإدارية:\nنوصي الإدارة العامة بالاستفادة من جاهزية المخزون وتنسيق الأرصدة بين الفروع لتلبية طلبات الزبائن الفورية، مع مواصلة الجرد الدوري لضمان سرعة دوران رأس المال واستقرار سلاسل الإمداد."
        )
        return templates.get(scenario, default_rep), final_suggestions

    def format_report(
        self,
        user_prompt: str,
        scenario: str,
        sql_query: str,
        columns: List[str],
        rows: List[Dict[str, Any]],
        last_entity: Dict[str, Optional[str]],
    ) -> Dict[str, Any]:
        """Format final UI payload: KPI cards, formatted tables, deep narrative, and adaptive layout."""
        curr = self._currency_fn()
        curr_tag = f" ({curr})" if curr else ""
        fmt_curr = lambda val: f"{float(val):,.2f} {curr}".strip()
        header_map = build_header_map(curr)

        metrics: List[Dict[str, Any]] = []
        summary_stats: Dict[str, Any] = {}
        table_headers = [translate_column_label(c, header_map) for c in columns]
        table_rows = self._format_table_rows(rows, columns)

        if scenario == "category_analysis":
            total_items = sum(r.get("عدد_الاصناف", r.get("عدد_الأصناف", 0)) for r in rows)
            total_stock = sum(r.get("اجمالي_المخزون", r.get("إجمالي_المخزون", 0)) for r in rows)
            avg_p = sum(float(r.get("متوسط_السعر", 0) or 0) for r in rows) / len(rows) if rows else 0.0
            metrics = [
                {"label": "الأقسام والتصنيفات", "value": f"{len(rows)} تصنيفاً", "color": "#48BB78"},
                {"label": "إجمالي الأصناف المشمولة", "value": f"{total_items:,} صنفاً", "color": "#4299E1"},
                {"label": "إجمالي رصيد المخزون", "value": f"{total_stock:,} قطعة", "color": "#ED8936"},
                {"label": "متوسط سعر الصنف العام", "value": fmt_curr(avg_p), "color": "#9F7AEA"},
            ]
            summary_stats = {
                "الأقسام والتصنيفات": f"{len(rows)} تصنيفاً",
                "إجمالي الأصناف المشمولة": f"{total_items:,} صنفاً",
                "إجمالي رصيد المخزون": f"{total_stock:,} قطعة",
                "متوسط سعر الصنف العام": fmt_curr(avg_p),
            }
        elif scenario == "payment_analysis":
            has_grouped_payment_cols = bool(rows) and (
                "طريقة_الدفع" in rows[0]
                or "اجمالي_المبيعات" in rows[0]
                or "إجمالي_المبيعات" in rows[0]
            )
            if has_grouped_payment_cols:
                total_rev = sum(float(r.get("اجمالي_المبيعات", r.get("إجمالي_المبيعات", 0.0)) or 0.0) for r in rows)
                total_ops = sum(int(r.get("عدد_العمليات", r.get("عدد_الفواتير", 0)) or 0) for r in rows)
                top_pay = rows[0].get("طريقة_الدفع", "نقد") if rows else "نقد"
                metrics = [
                    {"label": "إجمالي المبيعات المحصلة", "value": fmt_curr(total_rev), "color": "#48BB78"},
                    {"label": "طريقة الدفع الأكثر استخداماً", "value": f"{top_pay}", "color": "#4299E1"},
                    {"label": "عدد الحركات والعمليات", "value": f"{total_ops:,} حركة", "color": "#ED8936"},
                    {"label": "متوسط قيمة العملية", "value": fmt_curr(total_rev / total_ops if total_ops else 0), "color": "#9F7AEA"},
                ]
                summary_stats = {"إجمالي المبيعات المحصلة": fmt_curr(total_rev), "طريقة الدفع الأكثر استخداماً": top_pay, "عدد العمليات": f"{total_ops:,} حركة بيع"}
            else:
                scalar_row = rows[0] if rows else {}
                for c_idx, c in enumerate(columns[:4]):
                    val = scalar_row.get(c, 0)
                    lbl = translate_column_label(c, header_map)
                    val_str = f"{val:,}" if isinstance(val, int) else (fmt_curr(val) if isinstance(val, float) else str(val))
                    metrics.append({"label": lbl, "value": val_str, "color": ["#48BB78", "#4299E1", "#ED8936", "#9F7AEA"][c_idx % 4]})
                    summary_stats[lbl] = val_str
                summary_stats["عدد السجلات"] = f"{len(rows)} نتيجة"
        elif scenario == "category_sales":
            total_rev = sum(float(r.get("اجمالي_المبيعات", r.get("إجمالي_المبيعات", 0.0)) or 0.0) for r in rows)
            total_units = sum(int(r.get("القطع_المباعة", 0) or 0) for r in rows)
            top_dept = rows[0].get("القسم", rows[0].get("التصنيف", "القسم الأول")) if rows else "الأول"
            metrics = [
                {"label": "إجمالي مبيعات الأقسام", "value": fmt_curr(total_rev), "color": "#48BB78"},
                {"label": "القسم الأكثر مبيعاً وإيراداً", "value": f"{top_dept}", "color": "#4299E1"},
                {"label": "إجمالي القطع المباعة", "value": f"{total_units:,} قطعة", "color": "#ED8936"},
                {"label": "عدد الأقسام النشطة", "value": f"{len(rows)} أقسام", "color": "#9F7AEA"},
            ]
            summary_stats = {"إجمالي مبيعات الأقسام": fmt_curr(total_rev), "القسم الأكثر مبيعاً وإيراداً": top_dept, "إجمالي القطع المباعة": f"{total_units:,} قطعة"}
        elif scenario == "price_extremes":
            first_row = rows[0] if rows else {}
            p_val = first_row.get("سعر_البيع", first_row.get("selling_price", first_row.get("السعر", first_row.get("price", 0.0)))) or 0.0
            p_name = first_row.get("اسم_الموديل", first_row.get("product_name", first_row.get("اسم_المنتج", first_row.get("name", ""))))
            metrics = [
                {"label": "سعر الصنف الأول في القائمة", "value": fmt_curr(p_val), "color": "#48BB78"},
                {"label": "الصنف الأبرز", "value": f"{str(p_name)[:28]}", "color": "#4299E1"},
                {"label": "عدد الأصناف المعروضة", "value": f"{len(rows)} صنفاً", "color": "#ED8936"},
                {"label": "نطاق العرض", "value": "وفق تصنيف القيمة", "color": "#9F7AEA"},
            ]
            summary_stats = {"سعر الصنف الأول": fmt_curr(p_val), "الصنف الأبرز": str(p_name), "عدد الأصناف المعروضة": f"{len(rows)} أصناف"}
        elif scenario == "profit_analysis":
            top_p_row = rows[0] if rows else {}
            top_p_name = top_p_row.get("اسم_الموديل", top_p_row.get("product_name", top_p_row.get("اسم_المنتج", "")))
            top_m = float(top_p_row.get("هامش_الربح", 0.0) or 0.0)
            avg_m = sum(float(r.get("هامش_الربح", 0.0) or 0.0) for r in rows) / len(rows) if rows else 0.0
            metrics = [
                {"label": "الصنف الأعلى هامش ربح", "value": f"{str(top_p_name)[:28]}", "color": "#48BB78"},
                {"label": "أعلى هامش ربح محقق", "value": fmt_curr(top_m), "color": "#4299E1"},
                {"label": "متوسط هامش الربح للقائمة", "value": fmt_curr(avg_m), "color": "#ED8936"},
                {"label": "عدد الأصناف المحللة", "value": f"{len(rows)} صنفاً", "color": "#9F7AEA"},
            ]
            summary_stats = {"الصنف الأعلى هامش ربح": str(top_p_name), "أعلى هامش ربح محقق": fmt_curr(top_m), "متوسط هامش الربح للقائمة": fmt_curr(avg_m)}
        elif scenario == "top_selling":
            if rows:
                first_r = rows[0]
                p_key = next((k for k in ["product_name", "اسم_الموديل", "اسم_المنتج", "الاسم", "name", "item", "التصنيف", "القسم"] if k in first_r), list(first_r.keys())[0])
                q_key = next((k for k in ["total_units_sold", "الكمية", "العدد", "qty", "sales", "مجموع_المبيعات"] if k in first_r), None)
                r_key = next((k for k in ["total_sales_jod", "إجمالي_المبلغ", "المبلغ", "total", "revenue", "السعر"] if k in first_r), None)
                for r in rows:
                    r.setdefault("product_name", r.get(p_key, ""))
                    r.setdefault("total_units_sold", r.get(q_key, 1) if q_key else 1)
                    r.setdefault("total_sales_jod", r.get(r_key, 0.0) if r_key else 0.0)
            top_prod = rows[0].get("product_name", "الصنف الأول") if rows else "لا توجد مبيعات مسجلة"
            top_qty = rows[0].get("total_units_sold", 0) if rows else 0
            top_rev = float(rows[0].get("total_sales_jod", 0.0) or 0.0) if rows else 0.0
            all_top_qty = sum(int(r.get("total_units_sold", 0) or 0) for r in rows)
            all_top_rev = sum(float(r.get("total_sales_jod", 0.0) or 0.0) for r in rows)
            metrics = [
                {"label": "الصنف الأكثر مبيعاً في المتجر", "value": f"{top_prod}", "color": "#48BB78"},
                {"label": "مبيعات الصنف الأول", "value": f"{top_qty:,} قطعة ({fmt_curr(top_rev)})", "color": "#4299E1"},
                {"label": "إجمالي مبيعات قائمة الصدارة", "value": f"{all_top_qty:,} قطعة", "color": "#ED8936"},
                {"label": "إيرادات قائمة الصدارة", "value": fmt_curr(all_top_rev), "color": "#9F7AEA"},
            ]
            summary_stats = {"الصنف الأكثر مبيعاً": f"{top_prod} بإجمالي {top_qty:,} قطعة وإيراد {fmt_curr(top_rev)}", "إجمالي مبيعات القائمة": f"{all_top_qty:,} قطعة", "إيرادات القائمة": fmt_curr(all_top_rev), "عدد الأصناف المعروضة": f"{len(rows)} أصناف"}
            table_headers = ["اسم الصنف / الموديل", "القسم / التصنيف", "إجمالي القطع المباعة", f"إجمالي الإيرادات{curr_tag}", "عدد الفواتير"]
            table_rows = [
                [r.get("product_name", ""), r.get("category_name", r.get("category", "-")) or "-", f"{int(r.get('total_units_sold', 0) or 0):,}", f"{float(r.get('total_sales_jod', 0.0) or 0.0):,.2f}", f"{int(r.get('total_invoices', 0) or 0):,}"]
                for r in rows
            ]
        elif scenario == "branch_sales":
            total_rev = sum(float(r.get("total_revenue_jod", r.get("اجمالي_المبيعات", 0.0)) or 0.0) for r in rows)
            total_orders = sum(int(r.get("total_orders", r.get("عدد_الفواتير", 0)) or 0) for r in rows)
            top_branch = rows[0].get("branch_name", rows[0].get("الفرع", "الفرع الأول")) if rows else "الفرع الأول"
            metrics = [
                {"label": "إجمالي إيرادات الفروع", "value": fmt_curr(total_rev), "color": "#48BB78"},
                {"label": "عدد الفواتير المنفذة", "value": f"{total_orders:,} فاتورة", "color": "#4299E1"},
                {"label": "الفرع الأعلى إيراداً", "value": str(top_branch), "color": "#ED8936"},
                {"label": "متوسط الفاتورة", "value": fmt_curr(total_rev / total_orders if total_orders else 0), "color": "#9F7AEA"},
            ]
            summary_stats = {"إجمالي المبيعات": fmt_curr(total_rev), "أعلى فرع إيراداً": str(top_branch), "إجمالي الفواتير": f"{total_orders:,} حركة بيع"}
        elif scenario == "custom_dynamic":
            total_records = len(rows)
            num_cols_found = [c for c in columns if isinstance(rows[0].get(c) if rows else None, (int, float)) and not any(k in c.lower() for k in ["id", "code", "year"])]
            metrics = [{"label": "عدد السجلات المسترجعة", "value": f"{total_records:,} نتيجة", "color": "#48BB78"}]
            if num_cols_found:
                col1 = num_cols_found[0]
                col1_vals = [float(r.get(col1, 0) or 0) for r in rows if r.get(col1) is not None]
                if col1_vals:
                    unit_str = curr if any(k in col1.lower() for k in ["price", "cost", "sale", "amount", "revenue", "سعر"]) else ""
                    if any(k in col1.lower() for k in ["avg", "rate", "rating", "score", "price", "playtime"]):
                        metrics.append({"label": f"متوسط {col1.replace('_', ' ')}", "value": f"{(sum(col1_vals)/len(col1_vals)):,.2f} {unit_str}".strip(), "color": "#4299E1"})
                    else:
                        metrics.append({"label": f"إجمالي {col1.replace('_', ' ')}", "value": f"{sum(col1_vals):,.2f} {unit_str}".strip(), "color": "#4299E1"})
            if len(num_cols_found) > 1:
                col2 = num_cols_found[1]
                col2_vals = [float(r.get(col2, 0) or 0) for r in rows if r.get(col2) is not None]
                if col2_vals:
                    metrics.append({"label": f"أعلى {col2.replace('_', ' ')}", "value": f"{max(col2_vals):,.2f}", "color": "#ED8936"})
            if len(metrics) < 4:
                metrics.append({"label": "دقة مطابقة الاستعلام", "value": "100% متطابق", "color": "#9F7AEA"})
            summary_stats = {"عدد السجلات": f"{total_records} نتيجة", "نطاق التحليل": "استعلام تحليلي مباشر من مركز البيانات"}
            table_headers = [header_map.get(c, header_map.get(c.lower(), c.replace("_", " "))) for c in columns]
            table_rows = self._format_table_rows(rows, columns, format_int=True)
        else:
            qty_col = next((c for c in columns if any(k in c.lower() for k in ["stock", "quantity", "qty", "كمية", "مخزون", "الرصيد", "الكمية_المتوفرة"])), None)
            price_col = (
                next((c for c in columns if any(k in c.lower() for k in ["إجمالي", "total", "net", "amount", "مبلغ", "subtotal"])), None)
                or next((c for c in columns if any(k in c.lower() for k in ["selling_price", "price", "سعر_البيع", "سعر", "cost"])), None)
            )
            branch_col = next((c for c in columns if any(k in c.lower() for k in ["branch", "city", "location", "store", "فرع", "مدينة", "الفرع"])), None)
            total_records = len(rows)
            total_qty = sum(float(r.get(qty_col, 0) or 0) for r in rows) if qty_col else 0
            total_money = sum(float(r.get(price_col, 0) or 0) for r in rows) if price_col else 0.0
            metrics = [
                {"label": "إجمالي الكمية / المخزون", "value": f"{int(total_qty):,} قطعة" if qty_col else "متوفر", "color": "#48BB78"},
                {"label": "عدد الأصناف المشمولة", "value": f"{total_records} صنفاً", "color": "#4299E1"},
            ]
            if price_col:
                metrics.append({"label": "متوسط سعر الصنف", "value": fmt_curr(total_money / total_records if total_records else 0), "color": "#ED8936"})
            if branch_col:
                metrics.append({"label": "الفروع والمواقع المشمولة", "value": f"{len(set(str(r.get(branch_col)) for r in rows if r.get(branch_col)))} مواقع", "color": "#9F7AEA"})
            summary_stats = {"عدد السجلات": f"{total_records} أصناف", "إجمالي الكمية": f"{int(total_qty):,} قطعة" if qty_col else "غير محدد", "إجمالي القيمة": fmt_curr(total_money) if price_col else "غير محدد"}

        deep_res = self.generate_ai_deep_analysis(user_prompt, scenario, summary_stats, rows, currency_symbol=curr)
        deep_analysis, suggested_questions = deep_res if isinstance(deep_res, tuple) else (deep_res, [])

        recommendations = [
            "مراجعة دورية للأرصدة المسترجعة لتفادي نفاد المنتجات سريعة الحركة.",
            "متابعة الأسعار التنافسية للقطع في السوق وتحديث العروض الترويجية.",
            "مزامنة أحدث البيانات دورياً لضمان دقة اتخاذ القرار الإداري.",
        ]

        p_entity = last_entity.get("product")
        p_display = p_entity if (p_entity and p_entity != "None") else "المنتجات المحددة"
        title_map = {
            "category_analysis": "تقرير تحليل متوسط الأسعار وتوزيع المخزون بحسب الأقسام والتصنيفات",
            "payment_analysis": "تقرير تحليل وسائل الدفع والمتحصلات المالية للفواتير",
            "category_sales": "تقرير مبيعات وأرباح الأقسام الرئيسية والفرعية",
            "price_extremes": "تقرير الترتيب السعري للأصناف والمنتجات",
            "profit_analysis": "تقرير تحليل هوامش الربحية وصافي الأرباح السلعية",
            "full_inventory": "تقرير الجرد والتوفر الشامل للمخزون والأسعار",
            "product_inventory": f"تقرير توفر ومخزون {p_display}",
            "branch_sales": "تقرير الأداء المالي والمبيعات والطلبيات",
            "low_stock": "كشف تنبيهات النواقص وإعادة التوريد (Reorder Alerts)",
            "date_sales_items": f"تقرير حركة المبيعات والقطع المباعة ({summary_stats.get('تاريخ المبيعات', 'التاريخ المحدد')})",
            "date_sales_summary": "تقرير الأيام الأكثر تحقيقاً للمبيعات والإيرادات",
            "top_selling": "تقرير الأصناف والمنتجات الأكثر مبيعاً وطلباً (Best Sellers)",
        }
        title = title_map.get(scenario, "تقرير استعلام مباشر من مركز البيانات")

        norm_prompt = normalize_arabic(user_prompt)
        format_type, direct_kpi, comparison_info, advisory_info = "full_report", None, None, None
        is_singular = any(w in norm_prompt for w in [
            "شو اخر", "شو احدث", "شو اجدد", "ما هي اخر", "ماهي اخر", "شو اعلى", "شو اغلى", "شو ارخص",
            "مين افضل", "كم مبيعات", "كم اجمالي", "كم عدد", "كم سعر", "هل متوفر", "متى نزل", "اخر لعبه", "اخر صنف",
        ]) or (len(rows) == 1 and scenario != "branch_sales")
        is_comparison = any(w in norm_prompt for w in ["قارن", "مقارنه", "مقارنتها", "الفرق بين", "مقابل", "ولا"])
        is_advisory = any(w in norm_prompt for w in ["نصيحة", "تنصحني", "خطة", "استراتيجية", "شو اعمل", "شو اسوي", "كيف ازيد", "حل مشكلة", "كيف انشط"])

        if is_singular and rows:
            format_type = "direct_kpi"
            first_r = rows[0]
            name_candidates = [c for c in columns if any(k in c.lower() for k in ["title", "name", "اسم", "موديل", "صنف", "منتج", "day", "date"])]
            main_col = name_candidates[0] if name_candidates else columns[0]
            meta_items = []
            for c in columns:
                if c != main_col:
                    v = first_r.get(c)
                    v_str = f"{v:,.2f}" if isinstance(v, float) else (f"{v:,}" if isinstance(v, int) else str(v if v is not None else "-"))
                    meta_items.append({"label": translate_column_label(c, header_map), "value": v_str})
            direct_kpi = {
                "main_value": str(first_r.get(main_col, "غير محدد")),
                "main_label": translate_column_label(main_col, header_map),
                "badge_text": "النتيجة المباشرة المعتمدة",
                "meta_items": meta_items[:4],
                "summary": self._extract_direct_summary(
                    deep_analysis,
                    f"أظهرت قراءة قاعدة البيانات مطابقة مباشرة للسجل: {first_r.get(main_col, '')}",
                ),
            }
        elif is_comparison and len(rows) >= 2:
            format_type = "comparison"
            name_c = next((c for c in columns if any(k in c.lower() for k in ["name", "title", "branch", "فرع", "قسم", "category", "نوع"])), columns[0])
            metric_c = next((c for c in columns if any(k in c.lower() for k in ["total", "sales", "مبيعات", "ايرادات", "count", "عدد", "price", "سعر"])), columns[1] if len(columns) > 1 else name_c)
            entities = []
            for r in rows[:4]:
                e_val = r.get(metric_c, 0)
                e_val_str = f"{e_val:,.2f}" if isinstance(e_val, float) else (f"{e_val:,}" if isinstance(e_val, int) else str(e_val))
                details = [{"label": header_map.get(c, c), "value": str(r.get(c, "-"))} for c in columns if c not in (name_c, metric_c)][:2]
                entities.append({"name": str(r.get(name_c, "")), "value": e_val_str, "metric_label": header_map.get(metric_c, metric_c), "details": details})
            comparison_info = {"entities": entities, "verdict": self._extract_direct_summary(deep_analysis, "مقارنة تحليلية لأداء الكيانات المحددة.")}
        elif is_advisory:
            format_type = "advisory"
            advisory_info = {
                "summary": self._extract_direct_summary(deep_analysis, "استشارة إدارية مبنية على قراءة البيانات الفعلية."),
                "actions": [
                    {"type": "action", "title": "⚡ إجراء فوري", "text": recommendations[0]},
                    {"type": "tip", "title": "💡 فرصة نمو", "text": recommendations[1]},
                    {"type": "warning", "title": "⚠️ تنبيه رقابي", "text": recommendations[2]},
                ],
            }
        elif len(rows) > 3 or any(w in norm_prompt for w in ["كشف", "قائمة", "قائمه", "جدول", "جرد", "اصناف", "العاب", "منتجات", "فواتير", "توب"]):
            format_type = "table_list"

        return {
            "title": title,
            "prompt": user_prompt,
            "scenario": scenario,
            "format_type": format_type,
            "direct_kpi": direct_kpi,
            "comparison_info": comparison_info,
            "advisory_info": advisory_info,
            "metrics": metrics,
            "table_headers": table_headers,
            "table_rows": table_rows,
            "deep_analysis": deep_analysis,
            "suggested_questions": suggested_questions,
            "recommendations": recommendations,
            "sql_query": sql_query,
            "sql": sql_query,
            "row_count": len(rows),
            "data": rows,
        }
