import re
from typing import Any, Dict, List, Optional


def normalize_arabic(text: str) -> str:
    """توحيد الحروف العربية وإزالة التشكيل للتطابق الدلالي الدقيق"""
    if not text:
        return ""
    t = text.strip()
    t = re.sub(r"[\u064B-\u065F\u0670]", "", t)
    t = re.sub(r"[إأآٱ]", "ا", t)
    t = re.sub(r"ى", "ي", t)
    t = re.sub(r"ة", "ه", t)
    t = re.sub(r"ـ", "", t)
    return t.lower()


KEYWORD_MAPPINGS: Dict[str, List[str]] = {
    "كيبورد": ["keyboard", "كيبورد"],
    "كيبوردات": ["keyboard"],
    "لوحة مفاتيح": ["keyboard"],
    "رايزر": ["razer", "رايزر"],
    "ريزر": ["razer"],
    "لابتوب": ["laptop", "لابتوب"],
    "لابتوبات": ["laptop"],
    "اسوس": ["asus", "اسوس"],
    "بلايستيشن": ["playstation", "ps5", "بلايستيشن"],
    "بليستيشن": ["playstation", "ps5"],
    "سوني": ["sony", "سوني"],
    "اكسبوكس": ["xbox", "اكسبوكس"],
    "إكسبوكس": ["xbox"],
    "ماوس": ["mouse", "ماوس"],
    "شاشة": ["monitor", "screen", "شاشة"],
    "شاشات": ["monitor", "monitors"],
    "رامات": ["ram", "ddr4", "ddr5", "رامات"],
    "معالج": ["cpu", "processor", "ryzen", "core"],
    "كرت شاشة": ["gpu", "rtx", "gtx"],
    "كروت": ["gpu", "rtx"],
    "عمان": ["amman", "عمان"],
    "اربد": ["irbid", "إربد", "اربد"],
    "إربد": ["irbid", "إربد"],
    "العقبة": ["aqaba", "العقبة", "عقبة"],
    "عقبة": ["aqaba", "عقبة"],
}

ANALYTICS_STOPWORDS = {normalize_arabic(w) for w in (
    "شو", "ايش", "اي", "في", "فيه", "فيها", "عنا", "عندنا", "عندكم", "لدينا", "لديكم",
    "بدنا", "بدي", "حاب", "ممكن", "اعطيني", "اعمل", "طلعلي", "ورجيني", "شوف", "تفقد", "عرض", "كشف",
    "كم", "وين", "باي", "من", "عن", "هل", "ما", "هو", "هي", "هم", "كل", "جميع", "كافه",
    "قطع", "قطعه", "بضاعه", "بضائع", "منتجات", "منتج", "اصناف", "صنف", "مواد", "ماده",
    "متوفر", "المتوفر", "متوفره", "المتوفره", "مخزون", "المخزون", "رصيد", "الرصيد", "توزيع",
    "حاليا", "الان", "اليوم", "هنا", "موجود", "الموجود",
    "محل", "محلات", "المحل", "المحلات", "بالمحل", "بالمحلات",
    "فرع", "فروع", "الفرع", "الفروع", "بالفرع", "بالفروع",
    "متجر", "متاجر", "المتجر", "المتاجر", "بالمتجر", "بالمتاجر",
    "مستودع", "مستودعات", "المستودع", "المستودعات", "بالمستودع", "بالمستودعات",
    "قسم", "اقسام", "القسم", "الاقسام", "بالقسم", "بالاقسام", "قطاع", "قطاعات",
    "تصنيف", "تصنيفات", "التصنيف", "التصنيفات", "بالتصنيف", "بالتصنيفات", "فئه", "فئات", "الفئه", "الفئات",
    "الي", "اللي", "التي", "الذي", "الذين", "انها", "انه", "انهم", "هاد", "هادا", "هذا", "هذه",
    "اكثر", "اكبر", "اعلى", "اقل", "ارخص", "اغلى", "توب",
    "تقرير", "كامل", "شامل", "قائمه", "جدول", "سعر", "اسعار", "الاسعار", "والاسعار", "بالاسعار", "كميه", "كميات", "ارقام",
    "بحث", "ابحث", "استعلام", "تفاصيل",
    "تاريخ", "بتاريخ", "يوم", "ايام", "شهر", "اشهر", "سنه", "سنوات", "عام",
    "اخر", "احدث", "الماضي", "ماضي", "الماضيه", "ماضيه",
    "افضل", "الافضل", "احسن", "الاحسن", "بالبيع",
    "جرد", "الجرد", "تحليل", "متوسط", "معدل", "احصائيات", "نسبه", "مقارنه", "ترتيب", "حسب", "بحسب",
    "ومقارنتها", "مقارنتها", "طرق", "طريقه", "الدفع", "دفع", "كاش", "فيزا", "بطاقه", "مدفوعات", "المستخدمه",
    "مبيعات", "ارباح", "ايرادات", "فواتير", "فاتوره", "طلبيات", "طلبات", "طلب", "بيع", "دخل", "انباع", "بعنا", "مبيوع",
    "هامش", "ربحيه", "تكلفه", "سعر_البيع", "سعر_التكلفه", "الربح", "ارباحنا", "مبيعاتنا",
)}


class IntentAnalyzer:
    """Semantic Arabic intent classifier and lightweight conversation entity tracker."""

    def __init__(self, keyword_mappings: Optional[Dict[str, List[str]]] = None):
        self.keyword_mappings = keyword_mappings if keyword_mappings is not None else dict(KEYWORD_MAPPINGS)
        self.last_entity: Dict[str, Optional[str]] = {
            "product": None,
            "branch": None,
            "category": None,
        }

    def extract_and_update_entities(self, prompt: str):
        """Update tracked entity/branch context from user prompt."""
        p = prompt.lower()
        norm = normalize_arabic(prompt)

        if any(
            w in norm
            for w in [
                "كل قطعه", "كل القطع", "كل المنتجات", "جرد كامل", "بالمحلات", "بالمحل",
                "شو في عنا", "شو في قطع", "كافه الاصناف", "ارباح", "مبيعات",
                "فواتير", "اخر يوم", "بتاريخ", "اقسام", "تصنيفات", "طرق الدفع",
            ]
        ):
            self.last_entity["product"] = None
            if not any(b in p for b in ["عمان", "إربد", "اربد", "عقبة", "العقبة", "جاردنز", "مرج"]):
                self.last_entity["branch"] = None
            return

        if "جاردنز" in p:
            self.last_entity["branch"] = "فرع عمان (الجاردنز)"
        elif "عقبة" in p or "عقبه" in p:
            self.last_entity["branch"] = "فرع العقبة"
        elif "إربد" in p or "اربد" in p:
            self.last_entity["branch"] = "فرع إربد"
        elif "مرج الحمام" in p:
            self.last_entity["branch"] = "فرع عمان (مرج الحمام)"
        elif "عمان" in p:
            self.last_entity["branch"] = "فروع عمان"

        for kw, entity_val in self.keyword_mappings.items():
            if kw in p:
                self.last_entity["product"] = entity_val[0]
                break

    def resolve_context_prompt(self, user_prompt: str) -> str:
        """Resolve conversational pronouns using previously tracked product/branch context."""
        p = user_prompt.lower()
        has_continuity = any(
            w in p
            for w in [
                "سعره", "سعرها", "كم سعر", "منه", "منها", "عنده", "فيه", "فيها",
                "هناك", "بأي فرع", "اي فرع", "هذاك", "هدول", "هذا", "هذه", "مديره", "طب وباقي", "طب و",
            ]
        )
        is_general_or_analytics = any(
            s in p
            for s in ["مبيعات", "ارباح", "ايرادات", "فواتير", "دخل", "تاريخ", "اخر يوم", "اقسام", "أقسام", "تصنيفات", "طرق الدفع", "جرد"]
        )

        enriched_prompt = user_prompt
        if has_continuity and self.last_entity["product"] and not is_general_or_analytics:
            if not any(k in p for k in ["4090", "4080", "4070", "4060", "ps5", "xbox", "بلايستيشن", "اكسبوكس"]):
                enriched_prompt = f"{user_prompt} (المنتج السابق: {self.last_entity['product']})"

        if has_continuity and self.last_entity["branch"]:
            if not any(b in p for b in ["عقبة", "إربد", "اربد", "جاردنز", "مرج الحمام"]):
                enriched_prompt += f" (في {self.last_entity['branch']})"

        return enriched_prompt

    def analyze_arabic_intent(self, prompt: str) -> Dict[str, Any]:
        """Classify Arabic query intent across analytics scenarios and extract product keywords."""
        p = prompt.strip().lower()
        norm = normalize_arabic(prompt)

        branch_terms = {
            "عمان (الصويفية)": ["صويفية", "الصويفية", "sweifieh"],
            "عمان (العبدلي مول)": ["عبدلي", "العبدلي", "abdali"],
            "عمان (الجاردنز)": ["الجاردنز", "جاردنز", "gardens"],
            "عمان (مرج الحمام)": ["مرج الحمام", "مرج", "marj"],
            "عمان": ["عمان", "amman"],
            "إربد": ["إربد", "اربد", "irbid"],
            "العقبة": ["العقبة", "عقبة", "aqaba"],
        }
        detected_branch = next((b_name for b_name, aliases in branch_terms.items() if any(a in p for a in aliases)), None)

        is_category_price = (
            any(w in norm for w in ["قسم", "اقسام", "تصنيف", "تصنيفات", "فئه", "فئات"])
            and (
                any(w in norm for w in ["متوسط", "معدل", "اسعار", "سعر", "توزيع", "تحليل", "احصائيات", "ارقام", "جرد"])
                or "حسب" in norm or "بحسب" in norm or "لكل" in norm
            )
            and not any(w in norm for w in ["مبيعات", "ارباح", "فواتير", "دخل", "بعنا", "انباع"])
        )

        is_category_sales = any(w in norm for w in ["قسم", "اقسام", "تصنيف", "تصنيفات", "فئه", "فئات"]) and any(
            w in norm for w in ["مبيعات", "ارباح", "ايرادات", "دخل", "بعنا", "انباع", "طلب", "فواتير"]
        )

        is_branch_sales = any(w in norm for w in ["فروع", "الفرع", "فروعنا", "فرع"]) and any(
            w in norm for w in ["مبيعات", "ارباح", "ايرادات", "مقارنه", "مقارنتها", "اداء", "اكثر", "افضل", "اعلي", "ترتيب", "دخل", "فواتير", "بيع"]
        )

        is_payment = any(w in norm for w in ["طرق الدفع", "طريقه الدفع", "دفع", "كاش", "فيزا", "بطاقه", "مدفوعات"])

        is_top_selling = any(
            w in norm
            for w in ["افضل صنف", "اكثر صنف", "توب", "اكثر مبيعا", "افضل مبيعا", "اكثر اشي بعناه", "اكثر طلب", "احسن بيع", "افضل بيع"]
        ) or (
            any(w in norm.split() for w in ["اكثر", "افضل", "احسن", "اعلي", "توب"])
            and any(s in norm for s in ["مبيعا", "طلبا", "بيع", "بالبيع", "بعناه", "انباع"])
        )

        is_low_stock = any(w in norm for w in ["نواقص", "ناقص", "نفاد", "نفدت", "اوشكت", "قربت تخلص", "رح تخلص", "رح يخلص", "مخلصه", "منتهيه", "حد الامان", "عجز"])

        is_profit = any(w in norm for w in ["هامش الربح", "هامش", "اعلي ربحيه", "ارباح المنتجات", "الربح لكل صنف", "نسبه الربح", "ربح كل صنف"])

        is_price_high = any(w in norm for w in ["اغلي", "اعلي سعر", "اغلي صنف", "اغلي القطع", "اغلي منتج", "اعلي المنتجات"]) and not is_profit
        is_price_low = any(w in norm for w in ["ارخص", "اقل سعر", "ادني سعر", "ارخص صنف", "ارخص القطع", "ارخص منتج", "اقل المنتجات"])

        is_latest = any(w in norm for w in ["اخر", "احدث", "اجدد", "جديد", "نزلت حديثا", "صدرت حديثا", "اخر لعبه", "اخر منتج", "اخر صنف", "اخر طلب", "اخر فاتوره"])
        is_oldest = any(w in norm for w in ["اقدم", "اول لعبه", "اول صنف", "اول منتج", "اول فاتوره"])

        sales_terms = ["مبيعات", "ارباح", "ايرادات", "فواتير", "فاتوره", "طلبيات", "طلبات", "طلب", "بيع", "بالبيع", "دخل", "انباع", "بعنا", "مبيوع"]
        is_sales_general = any(t in norm for t in sales_terms)

        is_full_inv = any(w in norm for w in ["جرد شامل", "جرد كامل", "كل المنتجات", "كافه الاصناف", "كامل البضاعه", "المتوفر حاليا", "تقرير جرد", "كل القطع", "كافه المنتجات"])

        is_any_analytical_scenario = (
            is_category_price or is_category_sales or is_branch_sales or is_payment
            or is_top_selling or is_low_stock or is_price_high or is_price_low or is_profit or is_full_inv
        )

        real_keywords: List[str] = []
        if not is_any_analytical_scenario:
            words = [re.sub(r"[^\w\s']", "", w).strip("'") for w in norm.split()]
            for w in words:
                if len(w) >= 2 and w not in ANALYTICS_STOPWORDS:
                    if detected_branch and any(a in w for a in branch_terms.get(detected_branch, [])):
                        continue
                    real_keywords.append(w)

        return {
            "is_category_price": is_category_price,
            "is_category_sales": is_category_sales,
            "is_branch_sales": is_branch_sales,
            "is_payment": is_payment,
            "is_top_selling": is_top_selling,
            "is_low_stock": is_low_stock,
            "is_price_high": is_price_high,
            "is_price_low": is_price_low,
            "is_latest": is_latest,
            "is_oldest": is_oldest,
            "is_profit": is_profit,
            "is_sales_general": is_sales_general,
            "is_full_inv": is_full_inv,
            "product_keywords": real_keywords,
            "branch": detected_branch,
        }
