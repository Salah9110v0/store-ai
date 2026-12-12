"""Deterministic answers for common store questions.

The question is parsed into a small spec (metric + group + filters + period) and compiled to SQL.
Every word must be understood: an unknown word returns None so the next engine (rules, then the
LLM) gets the question instead of this one answering something else.
"""
import re
import time
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import inspect

from backend.ai.intent_analyzer import KEYWORD_MAPPINGS, normalize_arabic
from backend.ai.schema_profiler import format_limit_query, get_sql_dialect
from backend.commercial.analytics import CommercialAnalytics

# ---------------------------------------------------------------- vocabulary (normalized Arabic)
_MONTHS = {
    1: "يناير", 2: "فبراير شباط", 3: "مارس اذار", 4: "ابريل نيسان", 5: "مايو ايار", 6: "يونيو حزيران",
    7: "يوليو تموز", 8: "اغسطس اب", 9: "سبتمبر ايلول", 10: "اكتوبر", 11: "نوفمبر", 12: "ديسمبر",
}
MONTH_NAMES = {name: num for num, names in _MONTHS.items() for name in names.split()}
NUMBER_WORDS = {
    "واحد": 1, "اثنين": 2, "ثلاث": 3, "ثلاثه": 3, "اربع": 4, "اربعه": 4, "خمس": 5, "خمسه": 5, "ست": 6, "سته": 6,
    "سبع": 7, "سبعه": 7, "ثمان": 8, "ثمانيه": 8, "تسع": 9, "تسعه": 9, "عشر": 10, "عشره": 10,
}
# noun -> (dimension, is_plural)
DIM_NOUNS: Dict[str, Tuple[str, bool]] = {}
for _dim, _single, _plural in [
    ("branch", "فرع", "فروع فروعنا افرع"),
    ("dept", "قسم", "اقسام"),
    ("category", "تصنيف فئه", "تصنيفات فئات"),
    ("product", "صنف منتج سلعه موديل شي اشي شغله", "اصناف منتجات سلع موديلات بضاعه بضائع مواد"),
    ("customer", "زبون عميل", "زباين زبائن عملاء"),
    ("brand", "ماركه براند", "ماركات براندات"),
    ("city", "مدينه", "مدن"),
    ("month", "شهر", "شهور اشهر شهري شهريا شهريه"),
    ("day", "يوم", "ايام يومي يوميا يوميه"),
    ("payment", "طريقه_دفع", "طرق_دفع"),
    ("weekday", "يوم_اسبوع", "ايام_اسبوع"),
    ("hour", "ساعه", "ساعات"),
]:
    DIM_NOUNS.update({w: (_dim, False) for w in _single.split()})
    DIM_NOUNS.update({w: (_dim, True) for w in _plural.split()})

METRIC_WORDS: Dict[str, str] = {}
for _metric, _words in {
    "revenue": "مبيعات مبيعاتنا مبيعا مبيع ايراد ايرادات ايراداتنا دخل دخلنا بيع مبيوع مصاري فلوس",
    "sold": "بنبيع بيبيع بتبيع نبيعه بعتوا بعتو بيعنا بعنا بعناه بعناها انباع انباعت ينباع باع بعت نبيع",
    "bought": "اشتري اشترت اشتروا يشتري شراء",
    "invoice": "فاتوره فواتير فواتيرنا طلبيه طلبيات معامله معاملات عمليه عمليات حركه حركات مره مرات",
    "unit": "قطعه قطع حبه حبات كميه كميات",
    "discount": "خصم خصومات خصوماتنا تخفيض تخفيضات",
    "profit": "ربح ربحنا ارباح ارباحنا مربح مرابح مكسب كسبنا ربحيه",
    "stock": "مخزون مخزوننا ستوك رصيد متوفر متوفره موجود موجوده باقي بقي ضايل مستودع مستودعات",
    "price": "سعر بسعر ثمن بكم",
    "average": "متوسط معدل وسطي",
    "value": "قيمه",
}.items():
    METRIC_WORDS.update({w: _metric for w in _words.split()})

# question word -> (label, column keywords): facts stored on one branch, item or customer
ATTRIBUTES = {
    "كفاله": ("الكفالة", "warranty كفالة ضمان"), "ضمان": ("الكفالة", "warranty كفالة ضمان"),
    "تلفون": ("رقم الهاتف", "phone mobile هاتف تلفون جوال"), "هاتف": ("رقم الهاتف", "phone mobile هاتف تلفون جوال"),
    "مدير": ("المدير", "manager مدير"), "عنوان": ("الموقع", "location address عنوان موقع"),
    "موقع": ("الموقع", "location address عنوان موقع"), "مواصفات": ("المواصفات", "specification مواصفات"),
}
HIGH_WORDS = set("اكثر اعلي اكبر افضل احسن اقوي توب".split())
LOW_WORDS = set("اقل اضعف اسوا اسوء ادني".split())
GROUP_WORDS = set("كل لكل بكل حسب بحسب اي باي بين ترتيب".split())
COUNT_WORDS = set("كم عدد قديش اديش".split())
COMPARE_WORDS = set("قارن قارنلي قارني مقارنه مقارنتها الفرق مقابل".split())
TREND_WORDS = {
    "نزلت": -1, "نزل": -1, "انخفضت": -1, "قلت": -1, "تراجعت": -1, "هبطت": -1, "نزول": -1, "انخفاض": -1, "تراجع": -1,
    "زادت": 1, "ارتفعت": 1, "تحسنت": 1, "طلعت": 1, "زياده": 1, "ارتفاع": 1,
}
USAGE_WORDS = set("مستخدمه مستخدم المستخدمه المستخدم استخداما استخدام بيستخدموها يستخدمها".split())
UNSOLD_PATTERN = re.compile(r"\b(?:ما|لم|مش|ولا)\s+(?:انباع\w*|بعنا\w*|تنباع|بتنباع|بنباع|يباع|تباع|مبيوع\w*)|\bراكد\w*|\bالراكد\w*")
STOPWORDS = set(
    """شو ايش ما هو هي هم مين من في فيه فيها عن علي الي ب و ل ال مع يا هل لو سمحت بدي اعطيني اعطني ورجيني فرجيني اعرض اعرضلي
    طلعلي احسبلي احسب عنا عندنا عندي عندكم لدينا لديكم لديها لدي لديه المتجر متجر المحل محل المحلات محلات الشركه اجمالي الاجمالي
    مجموع المجموع كامل الكلي الكليه صافي الصافي تم صار كان كانت عملنا عملناها سوينا حققنا حقق الي اللي التي الذي هاد هذا هذه
    اليوم_ حاليا الان هلق هلا لسا بس كمان ايضا طب طيب ماذا بالنسبه تقرير كشف ملخص خلال فتره لنا النا تاعتنا تبعنا تبعتنا
    ليش لماذا سبب اسباب شهدت سجلت المسجله مسجله بالمحل واحد عليها عليه منها منه رقم
    اعرف نعرف تعرف احكيلي قولي قوللي اعطينا عطيني ابي عايز محتاج عملناه عملناهم اعطيناه عطيناه انعملت انعمل دينار دنانير دفعت بندفع
    رسم رسمه بياني مخطط مسار اداء توزيع تطور عبر الزمن نسب
    كيف جاب جابت جابوا جابولنا جابلنا عنده عندها عندهم مسجل يعني والله
    كلها كله كلهم الكل شغل دفع دفعها دفعوا مدفوعه المدفوعه اندفعت انباعو""".split()
)
SYNONYMS: Dict[str, Set[str]] = {}
for _line in """ps5 ps4 بليستيشن بلاستيشن بلايستيشن=playstation|انتل=intel|سامسونج سامسونغ سامسنج=samsung|لوجيتك لوجيتيك=logitech|جيجابايت
    جيغابايت=gigabyte|مايكروسوفت=microsoft|كورسير=corsair|كينجستون كنغستون كينغستون=kingston|ابل=apple|ايفون=iphone|هواوي=huawei
    |شاومي=xiaomi|نايك نايكي=nike|اديداس=adidas|زارا=zara|ديل=dell|لينوفو=lenovo|سوداء سودا=اسود|بيضاء بيضا=ابيض|حمراء حمرا=احمر
    |زرقاء زرقا=ازرق|خضراء خضرا=اخضر|صفراء صفرا=اصفر""".split("|"):
    _words, _target = _line.split("=")
    for _w in _words.split():
        SYNONYMS.setdefault(_w, set()).add(_target.strip())
BROKEN_PLURALS = {
    "كرت": "كروت", "فستان": "فساتين", "قميص": "قمصان", "بنطلون": "بناطيل", "حذاء": "احذيه", "بوت": "احذيه",
    "حزام": "احزمه", "جاكيت": "جواكيت", "شنطه": "حقائب", "حقيبه": "حقائب", "طفل": "اطفال", "لعبه": "العاب",
    "جهاز": "اجهزه", "بلوزه": "بلوزات", "رام": "رامات", "ذاكره": "ذواكر", "لوحه": "لوحات", "تيشيرت": "تيشيرتات",
}
WEEKDAYS = ["الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت"]
ENTITY_FIELDS = ["branch", "payment", "weekday", "dept", "category", "brand", "city", "customer_city", "customer", "product"]
PREFIXES = ("وال", "بال", "فال", "كال", "هال", "عال", "ولل", "لل", "ال", "وب", "ول", "و", "ف", "ب", "ل")
SUFFIXES = ("يات", "ات", "يه", "ين", "ون", "ه", "ي")

DIM_LABELS = {
    "branch": "الفرع", "dept": "القسم", "category": "التصنيف", "product": "الصنف", "customer": "الزبون",
    "brand": "الماركة", "city": "المدينة", "customer_city": "مدينة الزبون", "month": "الشهر", "day": "اليوم",
    "weekday": "يوم الأسبوع", "hour": "الساعة",
    "payment": "طريقة الدفع", "invoice": "رقم الفاتورة", "period": "الفترة",
}
DIM_ALIASES = {"branch": "branch_name", "product": "product_name", "customer": "customer_name"}
SCENARIOS = {
    "branch": "branch_sales", "dept": "category_sales", "category": "category_sales", "product": "top_selling",
    "payment": "payment_analysis", "day": "date_sales_summary", "month": "date_sales_summary",
    "weekday": "date_sales_summary", "hour": "date_sales_summary",
}
MEASURES = {
    # key: (label, kind)
    "revenue": ("صافي المبيعات", "money"),
    "invoices": ("عدد الفواتير", "count"),
    "units": ("القطع المباعة", "count"),
    "avg_invoice": ("متوسط الفاتورة", "money"),
    "avg_day": ("متوسط المبيعات اليومية", "money"),
    "avg_month": ("متوسط المبيعات الشهرية", "money"),
    "discount": ("إجمالي الخصومات", "money"),
    "profit": ("الربح الإجمالي", "money"),
    "margin": ("هامش الربح %", "count"),
    "customers": ("عدد الزبائن", "count"),
    "products": ("عدد الأصناف", "count"),
    "branches": ("عدد الفروع", "count"),
    "depts": ("عدد الأقسام", "count"),
    "stock": ("المخزون الحالي", "count"),
    "stock_value": ("قيمة المخزون بسعر التكلفة", "money"),
}
MEASURE_ALIASES = {"units": "total_units_sold", "revenue": "total_sales_jod", "invoices": "total_invoices"}
COMPANIONS = {
    "branch": ["revenue", "invoices", "avg_invoice"], "dept": ["revenue", "units", "invoices"],
    "category": ["revenue", "units", "invoices"], "product": ["units", "revenue", "invoices"],
    "brand": ["revenue", "units", "invoices"],
}


def _lex(token: str) -> List[str]:
    """Forms for vocabulary lookup: prefixes, then attached pronouns (فرعكم، زباينا، بنبيعه)."""
    base = [token] + [f for f in _forms(token) if f != token]
    return base + [f[: -len(suf)] for f in base for suf in ("نا", "كم", "ها", "هم", "ه") if f.endswith(suf) and len(f) - len(suf) >= 3]


def _forms(token: str) -> List[str]:
    """The token and what is left after common Arabic prefixes, longest first."""
    out = [token]
    for pre in PREFIXES:
        if token.startswith(pre) and len(token) - len(pre) >= 3:
            out.append(token[len(pre):])
    return out


def _variants(token: str) -> Set[str]:
    """Forms used to compare a question word with a stored value word."""
    if not re.search(r"[؀-ۿ]", token):
        return {token, token[:-1]} if token.endswith("s") and len(token) > 3 else {token}
    out: Set[str] = set()
    for form in _forms(token):
        out.add(form)
        plural = BROKEN_PLURALS.get(form)
        if plural:
            out.add(plural)
        for suf in SUFFIXES:
            if form.endswith(suf) and len(form) - len(suf) >= 3:
                out.add(form[: -len(suf)])
    return out


def _tokens(text: str) -> List[str]:
    text = normalize_arabic(str(text)).translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    text = re.sub(r"(?<=[\u0600-\u06ff])(?=[a-z0-9])|(?<=[a-z0-9])(?=[\u0600-\u06ff])", " ", text)
    return [t for t in re.sub(r"[^\w\s]", " ", text).replace("_", " ").split() if t]


def _parse_iso(value: Any) -> Optional[date]:
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(value or ""))
    if not m:
        return None
    try:
        return date(*map(int, m.groups()))
    except ValueError:
        return None


def _month_range(year: int, month: int) -> Tuple[date, date]:
    return date(year, month, 1), date(year + month // 12, month % 12 + 1, 1)


def asks_for_one_number(prompt: str) -> bool:
    """"كم ..." without a grouping word expects a single figure, not a list."""
    words = _tokens(prompt)
    return bool(words) and words[0] in ("كم", "قديش", "اديش") and not {"كل", "لكل", "بكل", "حسب", "بحسب"} & set(words)


# things managers ask about -> name shown, words in the question, column/table words that prove the data has it
MISSING_CONCEPTS = [
    ("الموظفين والبائعين", "موظف موظفين بياع بياعين بائع بائعين كاشير", "employee staff seller cashier salesman موظف بائع بياع كاشير"),
    ("الرواتب", "راتب رواتب معاش معاشات", "salary wage payroll راتب رواتب"),
    ("الضرائب", "ضريبه ضرائب", "tax vat ضريبة ضرائب"),
    ("المصاريف", "مصاريف مصروف مصروفات ايجار كهرباء", "expense rent مصاريف مصروف ايجار"),
    ("الموردين", "مورد موردين مورّد تاجر", "supplier vendor مورد"),
    ("المرتجعات", "مرتجع مرتجعات مرجع ترجيع ارجاع استرجاع", "return refund مرتجع ارجاع"),
    ("الديون والذمم", "دين ديون ذمه ذمم مديون", "debt credit due ذمم ديون"),
    ("الزبائن", "زبون زبائن زباين عميل عملاء", "customer client عميل زبون زبائن عملاء"),
    ("الألوان", "لون الوان", "color colour لون"),
    ("المقاسات", "مقاس مقاسات", "size مقاس"),
]
FUTURE_PATTERN = re.compile(r"(?:ال)?(?:جاي|جايه|قادم|قادمه|مقبل)\b|\bتوقع|\bمتوقع|\bرح (?:ن|ي|ت)")


def ranked_words(flags: Dict[str, Any]) -> bool:
    return bool(flags["high"] or flags["low"] or flags["count"])


class _Period(dict):
    """start (inclusive), end (exclusive) and the words shown to the manager."""

    def __init__(self, start: date, end: date, label: str, key: str = ""):
        super().__init__(start=start, end=end, label=label, key=key or label)

    @property
    def text(self) -> str:
        last = self["end"] - timedelta(days=1)
        if self["start"] == last:
            return f"{self['label']} ({last})"
        return f"{self['label']} (من {self['start']} إلى {last})"

    def previous(self) -> "_Period":
        start, end = self["start"], self["end"]
        if start.day == 1 and end.day == 1 and _month_range(start.year, start.month)[1] == end:
            py, pm = (start.year - 1, 12) if start.month == 1 else (start.year, start.month - 1)
            return _Period(*_month_range(py, pm), f"شهر {pm}/{py}", f"{py}-{pm:02d}")
        return _Period(start - (end - start), start, "الفترة السابقة")


class _Source:
    """Maps business fields to SQL for the connected data (relational store or flat sales sheet)."""

    def __init__(self, db: Any):
        self.db = db
        self.dialect = get_sql_dialect(db)
        self.q = db._quote_identifier
        insp = inspect(db.engine)
        self.tables = {t.lower(): t for t in insp.get_table_names()}
        self._cols = {t: [c["name"] for c in insp.get_columns(t)] for t in self.tables.values()}
        self.sales: Dict[str, Any] = {}
        self.stock: Dict[str, Any] = {}
        self.customers: Dict[str, Any] = {}
        if all(t in self.tables for t in ("sales", "sale_items", "products")):
            self._build_relational()
        else:
            self._build_flat()

    def _has(self, table: str, *cols: str) -> bool:
        real = [c.lower() for c in self._cols.get(self.tables.get(table, ""), [])]
        return bool(real) and all(c in real for c in cols)

    def _build_relational(self):
        t = lambda name: self.q(self.tables[name])  # noqa: E731
        if not (self._has("sales", "sale_id", "sale_date") and self._has("sale_items", "sale_id", "product_id", "quantity")
                and self._has("products", "product_id", "product_name")):
            return
        net = next((c for c in ("net_amount", "total_amount") if self._has("sales", c)), None)
        line = "si.subtotal" if self._has("sale_items", "subtotal") else (
            "si.quantity * si.unit_price" if self._has("sale_items", "unit_price") else None)
        if not net or not line:
            return
        joins: Dict[str, Tuple[str, List[str]]] = {
            "si": (f"JOIN {t('sale_items')} si ON si.sale_id = s.sale_id", []),
            "p": (f"JOIN {t('products')} p ON p.product_id = si.product_id", ["si"]),
        }
        fields = {"product": ("p.product_name", "p")}
        stock_joins: Dict[str, Tuple[str, List[str]]] = {}
        stock_fields = {"product": ("p.product_name", "")}
        if self._has("products", "brand"):
            fields["brand"] = ("p.brand", "p")
            stock_fields["brand"] = ("p.brand", "")
        if self._has("sales", "payment_method"):
            fields["payment"] = ("s.payment_method", "")
        if self._has("categories", "category_id", "category_name") and self._has("products", "category_id"):
            cat = f"JOIN {t('categories')} c ON c.category_id = p.category_id"
            joins["c"], stock_joins["c"] = (cat, ["p"]), (cat, [])
            fields["category"], stock_fields["category"] = ("c.category_name", "c"), ("c.category_name", "c")
        has_inv = self._has("inventory", "product_id", "quantity")
        if has_inv:
            stock_joins["i"] = (f"LEFT JOIN {t('inventory')} i ON i.product_id = p.product_id", [])
        if self._has("branches", "branch_id", "branch_name"):
            if self._has("sales", "branch_id"):
                joins["b"] = (f"JOIN {t('branches')} b ON b.branch_id = s.branch_id", [])
                fields["branch"] = ("b.branch_name", "b")
            if has_inv and self._has("inventory", "branch_id"):
                stock_joins["b"] = (f"JOIN {t('branches')} b ON b.branch_id = i.branch_id", ["i"])
                stock_fields["branch"] = ("b.branch_name", "b")
            if self._has("branches", "city") and "branch" in fields:
                fields["city"] = ("b.city", "b")
        if self._has("customers", "customer_id", "customer_name") and self._has("sales", "customer_id"):
            joins["cu"] = (f"JOIN {t('customers')} cu ON cu.customer_id = s.customer_id", [])
            fields["customer"] = ("cu.customer_name", "cu")
            self.customers = {"base": f"{t('customers')} cu", "joins": {}, "fields": {"customer": ("cu.customer_name", "")},
                              "measures": {"customers": ("COUNT(*)", "")}}
            if self._has("customers", "city"):
                fields["customer_city"] = ("cu.city", "cu")
                self.customers["fields"]["customer_city"] = ("cu.city", "")

        cost = self._has("products", "cost_price")
        sale_measures = {
            "revenue": (f"SUM(s.{net})", ""), "invoices": ("COUNT(*)", ""), "avg_invoice": (f"AVG(s.{net})", ""),
        }
        item_measures = {
            "revenue": (f"SUM({line})", "si"), "invoices": ("COUNT(DISTINCT s.sale_id)", ""),
            "avg_invoice": (f"SUM({line}) / NULLIF(COUNT(DISTINCT s.sale_id), 0)", "si"),
        }
        for m in (sale_measures, item_measures):
            m["units"] = ("SUM(si.quantity)", "si")
            m["products"] = ("COUNT(DISTINCT si.product_id)", "si")
            if "customer" in fields:
                m["customers"] = ("COUNT(DISTINCT s.customer_id)", "")
        if self._has("sales", "discount"):
            sale_measures["discount"] = ("SUM(s.discount)", "")
        if cost:
            # cost per invoice is joined once so the invoice net is not repeated per line
            joins["k"] = (
                f"LEFT JOIN (SELECT si2.sale_id, SUM(p2.cost_price * si2.quantity) AS cost_total FROM {t('sale_items')} si2 "
                f"JOIN {t('products')} p2 ON p2.product_id = si2.product_id GROUP BY si2.sale_id) k ON k.sale_id = s.sale_id", [])
            sale_measures["profit"] = (f"SUM(s.{net} - COALESCE(k.cost_total, 0))", "k")
            item_measures["profit"] = (f"SUM({line} - p.cost_price * si.quantity)", "p")
        self.sales = {
            "base": f"{t('sales')} s", "joins": joins, "fields": fields, "date": "s.sale_date",
            "sale_measures": sale_measures, "item_measures": item_measures, "item_aliases": {"si", "p", "c"},
            "invoice": "s.invoice_number" if self._has("sales", "invoice_number") else "s.sale_id", "net": f"s.{net}",
            "sold_key": ("si.product_id", "p.product_id"), "gross_note": net == "net_amount",
        }
        self.stock = {
            "base": f"{t('products')} p", "joins": stock_joins, "fields": stock_fields,
            "measures": {"products": ("COUNT(DISTINCT p.product_id)", "")}, "key": "p.product_id",
        }
        if has_inv:
            self.stock["measures"]["stock"] = ("COALESCE(SUM(i.quantity), 0)", "i")
            if cost:
                self.stock["measures"]["stock_value"] = ("COALESCE(SUM(i.quantity * p.cost_price), 0)", "i")
        if self._has("products", "selling_price"):
            self.stock["price"] = "p.selling_price"
        if cost:
            self.stock["cost"] = "p.cost_price"

    def _build_flat(self):
        src = CommercialAnalytics._find_sales_source(self.db)
        pick = CommercialAnalytics._pick_col
        col = lambda a, name: f"{a}.{self.q(name)}"  # noqa: E731

        def role_fields(cols: List[str], alias: str) -> Dict[str, Tuple[str, str]]:
            found = {
                "branch": pick(cols, ("branch_name", "الفرع", "branch", "فرع", "store_name")),
                "dept": pick(cols, ("department", "dept", "القسم", "قسم")),
                "category": pick(cols, ("category_name", "category", "التصنيف", "تصنيف", "فئة")),
                "product": self.db._pick_item_name_col(cols) or pick(cols, ("اسم_الموديل", "موديل")),
                "brand": pick(cols, ("brand", "الماركة", "ماركة")),
                "payment": pick(cols, ("payment_method", "طريقة_الدفع", "payment", "دفع")),
                "customer": pick(cols, ("customer_name", "اسم_العميل", "اسم_الزبون", "العميل", "الزبون", "زبون", "عميل")),
                "city": pick(cols, ("city", "المدينة", "مدينة")),
            }
            return {k: (col(alias, v), "") for k, v in found.items() if v and not v.lower().endswith("_id")}

        if src and src.get("amt_col"):
            cols, amt = src["cols"], col("s", src["amt_col"])
            qty = pick(cols, ("quantity", "الكمية", "qty", "كمية", "عدد_القطع"))
            inv = pick(cols, ("invoice_number", "رقم_الفاتورة", "invoice_id", "order_id", "sale_id", "فاتورة"))
            disc = pick(cols, ("discount", "الخصم", "خصم"))
            # a bare unit price is not a line total
            if any(k in src["amt_col"].lower() for k in ("price", "سعر")):
                amt = f"{amt} * {col('s', qty)}" if qty else ""
            if amt:
                fields = role_fields(cols, "s")
                invoices = f"COUNT(DISTINCT {col('s', inv)})" if inv else "COUNT(*)"
                measures = {
                    "revenue": (f"SUM({amt})", ""), "invoices": (invoices, ""),
                    "avg_invoice": (f"SUM({amt}) / NULLIF({invoices}, 0)", ""),
                }
                if qty:
                    measures["units"] = (f"SUM({col('s', qty)})", "")
                if disc:
                    measures["discount"] = (f"SUM({col('s', disc)})", "")
                if "customer" in fields:
                    measures["customers"] = (f"COUNT(DISTINCT {fields['customer'][0]})", "")
                if "product" in fields:
                    measures["products"] = (f"COUNT(DISTINCT {fields['product'][0]})", "")
                self.sales = {
                    "base": f"{self.q(src['table'])} s", "joins": {}, "fields": fields,
                    "date": col("s", src["date_col"]) if src.get("date_col") else "",
                    "sale_measures": measures, "item_measures": measures, "item_aliases": set(),
                    "invoice": col("s", inv) if inv else "", "net": amt, "gross_note": False,
                }

        for table, cols in self._cols.items():
            if src and table == src["table"]:
                continue
            qty = pick(cols, ("stock", "الكمية_المتوفرة", "quantity", "الرصيد", "مخزون", "qty", "كمية"))
            fields = role_fields(cols, "i")
            if "product" not in fields or any(k in table.lower() for k in ("sale", "order", "invoice", "فواتير", "مبيعات")):
                continue
            cost = pick(cols, ("cost_price", "سعر_التكلفة", "cost", "تكلفة"))
            price = pick(cols, ("selling_price", "سعر_البيع", "price", "سعر"), exclude=cost)
            name = fields["product"][0]
            self.stock = {"base": f"{self.q(table)} i", "joins": {}, "fields": fields, "key": name,
                          "measures": {"products": (f"COUNT(DISTINCT {name})", "")}}
            if qty:
                self.stock["measures"]["stock"] = (f"SUM({col('i', qty)})", "")
                if cost:
                    self.stock["measures"]["stock_value"] = (f"SUM({col('i', qty)} * {col('i', cost)})", "")
            if price:
                self.stock["price"] = col("i", price)
            if cost:
                self.stock["cost"] = col("i", cost)
            if self.sales:
                if "product" in self.sales["fields"]:
                    self.sales["sold_key"] = (self.sales["fields"]["product"][0], name)
                s_code = pick(src["cols"], ("product_code", "كود_القطعة", "item_code", "sku", "كود"))
                i_code = pick(cols, ("product_code", "كود_القطعة", "item_code", "sku", "كود"))
                units = self.sales["sale_measures"].get("units")
                if cost and s_code and i_code and units:
                    s_qty = units[0][4:-1]
                    self.sales["joins"]["k"] = (
                        f"LEFT JOIN (SELECT {self.q(i_code)} AS code, AVG({self.q(cost)}) AS cost_price FROM {self.q(table)} "
                        f"GROUP BY {self.q(i_code)}) k ON k.code = {col('s', s_code)}", [])
                    self.sales["sale_measures"]["profit"] = (
                        f"SUM({self.sales['net']} - COALESCE(k.cost_price, 0) * {s_qty})", "k")
            break

    def add_time_fields(self, sample: Any):
        """Weekday and hour become ordinary fields, so they can group or filter like a branch."""
        d = self.sales["date"]
        number = {"mssql": f"(DATEDIFF(day, 0, {d}) + 1) % 7", "postgresql": f"EXTRACT(DOW FROM {d})",
                  "mysql": f"DAYOFWEEK({d}) - 1"}.get(self.dialect, f"CAST(strftime('%w', {d}) AS INTEGER)")
        whens = " ".join(f"WHEN {i} THEN {self.literal(name)}" for i, name in enumerate(WEEKDAYS))
        self.sales["fields"]["weekday"] = (f"CASE {number} {whens} END", "")
        if re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:", str(sample)):
            hour = {"mssql": f"DATEPART(hour, {d})", "postgresql": f"EXTRACT(HOUR FROM {d})", "mysql": f"HOUR({d})"}.get(
                self.dialect, f"substr({d}, 12, 2)")
            self.sales["fields"]["hour"] = (hour, "")

    # -------------------------------------------------------------- SQL pieces
    def literal(self, value: Any) -> str:
        text = str(value).replace("'", "''")
        return f"N'{text}'" if self.dialect == "mssql" else f"'{text}'"

    def date_part(self, expr: str, part: str) -> str:
        size = 7 if part == "month" else 10
        if self.dialect == "mssql":
            return f"CONVERT(varchar({size}), {expr}, 120)"
        if self.dialect == "postgresql":
            return f"to_char({expr}, '{'YYYY-MM' if part == 'month' else 'YYYY-MM-DD'}')"
        if self.dialect == "mysql":
            return f"LEFT({expr}, {size})"
        return f"substr({expr}, 1, {size})"


class MetricQueryEngine:
    """Parse -> spec -> SQL -> rows -> deterministic Arabic answer."""

    def __init__(self, db: Any):
        self.db = db
        self._source: Optional[_Source] = None
        self._source_key: Any = None
        self._values: Dict[str, List[Tuple[str, List[Set[str]]]]] = {}
        self._max_date: Optional[date] = None
        self._loaded_at = 0.0

    # -------------------------------------------------------------- cached facts about the data
    def _load(self) -> Optional[_Source]:
        key = (id(self.db.engine), getattr(self.db, "last_file_mtime", 0))
        if self._source is None or key != self._source_key or time.time() - self._loaded_at > 300:
            self._source, self._source_key, self._loaded_at = _Source(self.db), key, time.time()
            self._values, self._max_date = {}, None
            if self._source.sales.get("date"):
                d = self._source.sales["date"]
                _, rows, err = self.db.execute_query(f"SELECT MAX({d}) AS mx FROM {self._source.sales['base']}")
                if not err and rows:
                    self._max_date = _parse_iso(rows[0]["mx"])
                    if self._max_date:
                        self._source.add_time_fields(rows[0]["mx"])
        return self._source

    def _field_values(self, field: str) -> List[Tuple[str, List[Set[str]]]]:
        if field == "weekday" and field not in self._values:
            known = "weekday" in self._source.sales.get("fields", {})
            self._values[field] = [(d, [_variants(t) for t in _tokens(d)]) for d in WEEKDAYS] if known else []
        if field not in self._values:
            src, found = self._source, []
            for fact in (src.customers, src.stock, src.sales):
                if not fact or field not in fact["fields"]:
                    continue
                expr, alias = fact["fields"][field]
                sql = f"SELECT DISTINCT {expr} AS v FROM {fact['base']}{self._joins(fact, {alias} - {''})} WHERE {expr} IS NOT NULL"
                _, rows, err = self.db.execute_query(format_limit_query(sql, 5000, src.dialect))
                if not err:
                    seen = {v for v, _ in found}
                    for r in rows:
                        v = str(r["v"])
                        if v.strip() and v not in seen:
                            found.append((v, [_variants(t) for t in _tokens(v)]))
                if fact is src.customers or fact is src.stock:
                    break
            self._values[field] = found
        return self._values[field]

    @staticmethod
    def _joins(fact: Dict[str, Any], needed: Set[str]) -> str:
        order: List[str] = []

        def add(alias: str):
            if not alias or alias in order or alias not in fact["joins"]:
                return
            for dep in fact["joins"][alias][1]:
                add(dep)
            order.append(alias)

        for a in fact["joins"]:
            if a in needed:
                add(a)
        return "".join(" " + fact["joins"][a][0] for a in order)

    def hints(self, prompt: str) -> List[str]:
        """Exact stored values and date ranges named in the question, so the model does not guess them."""
        try:
            src = self._load()
            text, periods = self._take_periods(" ".join(_tokens(prompt)))
            known = STOPWORDS | set(METRIC_WORDS) | set(DIM_NOUNS) | COUNT_WORDS | HIGH_WORDS | LOW_WORDS | GROUP_WORDS | COMPARE_WORDS
            words = [w for w in text.split() if not set(_forms(w)) & known and len(w) > 1]
            lines = []
            usable = [w for w in words if self._match_entities([w], {"city", "customer_city"})]
            matched = self._match_entities(usable, {"city", "customer_city"}) if usable else None
            names = {"p": "products", "b": "branches", "c": "categories", "cu": "customers", "s": "sales"}
            for field, values in (matched[0] if matched else {}).items():
                expr = next((f["fields"][field][0] for f in (src.sales, src.stock, src.customers) if f and field in f["fields"]), "")
                alias, _, column = expr.partition(".")
                column = f"{names.get(alias, alias)}.{column}" if src.sales.get("joins") and "si" in src.sales["joins"] else column
                if column and len(values) <= 6:
                    lines.append(f"- {column} IN ({', '.join(src.literal(v) for v in values)})")
            date_col = src.sales.get("date", "").partition(".")[2]
            for p in periods:
                lines.append(f"- {p['label']}: {date_col} >= '{p['start']}' AND {date_col} < '{p['end']}'")
            return lines
        except Exception:
            return []

    def missing_data_note(self, prompt: str) -> str:
        """Explain that the data has no such information, or an empty string."""
        text = " ".join(_tokens(prompt))
        if FUTURE_PATTERN.search(text):
            return "هذا سؤال عن المستقبل، وأنا أحسب من المبيعات المسجلة فقط وما بتوقع أرقام قادمة."
        try:
            src = self._load()
            names = normalize_arabic(" ".join([t for t in src._cols] + [c for cols in src._cols.values() for c in cols]))
        except Exception:
            return ""
        asked = {f for w in text.split() for f in _lex(w)}
        for label, words, evidence in MISSING_CONCEPTS:
            if asked & set(words.split()) and not any(normalize_arabic(e) in names for e in evidence.split()):
                return f"بياناتك المتصلة ما فيها معلومات عن {label}، فما بقدر أجاوب على هذا السؤال منها."
        return self._unknown_name_note(text)

    def is_off_topic(self, prompt: str) -> bool:
        """True when nothing in the question is a known measure, field, column name or stored value."""
        try:
            src = self._load()
        except Exception:
            return False
        if not src.sales:
            return False
        topics = set(METRIC_WORDS) | set(DIM_NOUNS) | set(ATTRIBUTES) | {w for _, words, _ in MISSING_CONCEPTS for w in words.split()}
        names = {f for t, cols in src._cols.items() for n in [t, *cols] for w in re.split(r"[_\s]+", normalize_arabic(n)) for f in _forms(w)}
        for w in self._take_periods(" ".join(_tokens(prompt)))[0].split():
            forms = set(_lex(w))
            if forms & (topics | names):
                return False
            if len(w) > 1 and not forms & (STOPWORDS | COUNT_WORDS | HIGH_WORDS | LOW_WORDS) and self._match_entities([w], set()):
                return False
        return True

    def _unknown_name_note(self, text: str) -> str:
        """"فرع المفرق" when there is no such branch: say so and list the real ones."""
        words = self._take_periods(text)[0].split()
        fields = {**self._source.stock.get("fields", {}), **self._source.sales.get("fields", {})}
        known = STOPWORDS | set(METRIC_WORDS) | set(DIM_NOUNS) | COUNT_WORDS | HIGH_WORDS | LOW_WORDS | GROUP_WORDS | COMPARE_WORDS | USAGE_WORDS
        for word, name in zip(words, words[1:]):
            dim = next((DIM_NOUNS[f][0] for f in _lex(word) if f in DIM_NOUNS and not DIM_NOUNS[f][1]), "")
            dim = "category" if dim == "dept" and "dept" not in fields else dim
            if dim not in ("branch", "dept", "category", "brand") or dim not in fields or set(_lex(name)) & known or len(name) < 3:
                continue
            if self._match_entities([name], set()) is None:
                values = [v for v, _ in self._field_values(dim)]
                return f"ما لقيت {DIM_LABELS[dim]} \"{name}\" في بياناتك. الموجود: {'، '.join(values[:12])}."
        return ""

    def literals_match(self, sql: str, question: str) -> bool:
        """Reject model SQL that filters on an Arabic name the manager never mentioned."""
        asked: Set[str] = set()
        for w in _tokens(question):
            asked |= _variants(w)
        for literal in re.findall(r"'((?:''|[^'])*)'", sql):
            names = [t for t in _tokens(literal) if re.search(r"[\u0600-\u06ff]", t) and t not in DIM_NOUNS]
            if names and not any(_variants(t) & asked for t in names):
                return False
        return True

    def breakdown(self, metric: str, dims: Tuple[str, ...], top_n: int = 0) -> List[Tuple[str, float]]:
        """(name, value) pairs for the first available grouping, using the same definitions as the chat answers."""
        try:
            fields = self._load().sales.get("fields", {})
        except Exception:
            return []
        dim = next((d for d in dims if d == "month" or d in fields), "")
        if not dim or not self._source.sales.get("date"):
            return []
        plan = self._compile({"metric": metric, "sort": metric, "dim": dim, "filters": {}, "periods": [], "ranked": dim != "month",
                              "low": False, "top_n": top_n, "trend": 0, "from_sales": True})
        if not plan:
            return []
        _, rows, error = self.db.execute_query(plan["sql"])
        name = plan["columns"][0][0]
        return [] if error else [(str(r[name]), round(float(r[plan["main"]] or 0), 2)) for r in rows if r[name] is not None]

    def overview(self, currency: str = "") -> List[Dict[str, Any]]:
        """Four headline figures for the home page, or an empty list when the data is not a store's."""
        try:
            if not self._load().sales.get("date") or not self._source.stock:
                return []
        except Exception:
            return []
        cards = []
        for metric, unit, icon in (("revenue", currency, "icon-revenue"), ("invoices", "فاتورة", "icon-invoices"), ("stock", "قطعة", "icon-stock")):
            spec = {"metric": metric, "sort": metric, "dim": "", "filters": {}, "periods": [], "ranked": False, "low": False,
                    "top_n": 0, "trend": 0, "from_sales": metric != "stock"}
            plan = self._compile(spec)
            if not plan:
                return []
            cards.append({"title": self._measure_label(metric, False), "sql": plan["sql"], "unit": unit, "icon": icon})
        cards.append({"title": "بنود وصلت حد النواقص", "sql": f"SELECT {len(self.db.check_low_stock())}", "unit": "بند", "icon": "icon-alert"})
        return cards

    def latest_date(self) -> Optional[date]:
        try:
            self._load()
        except Exception:
            return None
        return self._max_date

    # -------------------------------------------------------------- parsing
    def _take_periods(self, text: str) -> Tuple[str, List[_Period]]:
        """Remove period words from the text and return them as date ranges ending at the last sale date."""
        ref = self._max_date
        if not ref:
            return text, []
        found: List[Tuple[int, _Period]] = []
        num = r"(\d{1,3}|" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + r")"
        to_int = lambda s: NUMBER_WORDS.get(s) or int(s)  # noqa: E731
        tomorrow = ref + timedelta(days=1)

        def last_days(n: int, label: str) -> _Period:
            return _Period(tomorrow - timedelta(days=n), tomorrow, label)

        def month(m: int, y: Optional[int] = None) -> Optional[_Period]:
            if not 1 <= m <= 12:
                return None
            y = y or (ref.year if m <= ref.month else ref.year - 1)
            return _Period(*_month_range(y, m), f"شهر {m}/{y}", f"{y}-{m:02d}")

        def take(pattern: str, build):
            nonlocal text
            while True:
                m = re.search(r"(?<!\w)" + pattern + r"(?!\w)", text)
                period = build(m) if m else None
                if not period:
                    return
                for p in period if isinstance(period, list) else [period]:
                    found.append((m.start(), p))
                text = text[: m.start()] + " " * (m.end() - m.start()) + text[m.end():]

        def full_date(g) -> Optional[date]:
            try:
                return date(int(g[0]), int(g[1]), int(g[2]))
            except ValueError:
                return None

        iso = r"(\d{4}) (\d{1,2}) (\d{1,2})"

        def date_range(m):
            a, b = full_date(m.groups()[:3]), full_date(m.groups()[3:])
            return _Period(a, b + timedelta(days=1), "الفترة") if a and b and a <= b else None

        def one_date(m):
            a = full_date(m.groups())
            return _Period(a, a + timedelta(days=1), "يوم") if a else None

        pre = r"(?:و|ب|ل)?"
        take(rf"(?:من |بين )?{iso} (?:الي|لـ|ل|حتي|و) ?{iso}", date_range)
        take(rf"(?:ب?تاريخ |يوم )?{iso}", one_date)
        take(rf"{pre}اخر {num} (?:يوم|ايام)", lambda m: last_days(to_int(m[1]), f"آخر {to_int(m[1])} {'أيام' if 3 <= to_int(m[1]) <= 10 else 'يوم'}"))
        take(rf"{pre}اخر {num} (?:اسبوع|اسابيع)", lambda m: last_days(7 * to_int(m[1]), f"آخر {to_int(m[1])} أسابيع"))
        take(rf"{pre}اخر {num} (?:شهر|اشهر|شهور)", lambda m: last_days(30 * to_int(m[1]), f"آخر {30 * to_int(m[1])} يوم"))
        take(rf"{pre}اخر يومين", lambda m: last_days(2, "آخر يومين"))
        take(rf"{pre}اخر اسبوعين", lambda m: last_days(14, "آخر أسبوعين"))
        take(rf"{pre}اخر شهرين", lambda m: last_days(60, "آخر 60 يوم"))
        take(rf"{pre}اخر اسبوع", lambda m: last_days(7, "آخر 7 أيام"))
        take(rf"{pre}اخر شهر", lambda m: last_days(30, "آخر 30 يوم"))
        take(rf"{pre}اخر (?:سنه|عام)", lambda m: last_days(365, "آخر 365 يوم"))
        take(rf"{pre}(?:اخر يوم|اليوم)", lambda m: last_days(1, "آخر يوم بيع مسجل"))
        take(rf"{pre}(?:امس|امبارح|مبارح)", lambda m: _Period(ref - timedelta(days=1), ref, "اليوم السابق لآخر يوم مسجل"))
        past = r"(?:ال)?(?:ماضي|ماضيه|فائت|فايت|سابق|سابقه|(?:لي|الي|اللي) (?:فات|مضي|راح)|قبل)"
        this = month(ref.month, ref.year)
        take(rf"{pre}(?:ال)?شهر {past}", lambda m: this.previous())
        take(rf"{pre}(?:ال)?اسبوع {past}", lambda m: last_days(7, "").previous() and _Period(
            tomorrow - timedelta(days=14), tomorrow - timedelta(days=7), "الأسبوع السابق"))
        take(rf"{pre}(?:ال)?(?:سنه|عام) {past}", lambda m: _Period(date(ref.year - 1, 1, 1), date(ref.year, 1, 1), f"سنة {ref.year - 1}"))
        here = r"(?:هذا|هاد|هادا|هاذا|هذه|هاي)"
        take(rf"(?:{pre}{here} (?:ال)?شهر|{pre}هالشهر|{pre}الشهر (?:الحالي|هذا|هاد))", lambda m: this)
        take(rf"(?:{pre}{here} (?:ال)?اسبوع|{pre}هالاسبوع|{pre}الاسبوع (?:الحالي|هذا|هاد))", lambda m: last_days(7, "آخر 7 أيام"))
        take(rf"(?:{pre}{here} (?:ال)?(?:سنه|عام)|{pre}هالسنه|{pre}السنه (?:الحاليه|هاي|هذه)|{pre}العام الحالي)",
             lambda m: _Period(date(ref.year, 1, 1), tomorrow, f"سنة {ref.year} حتى آخر تاريخ"))
        names = "|".join(sorted(MONTH_NAMES, key=len, reverse=True))
        year = r"(?: (?:سنه |عام |ل?سنه )?(20\d\d))?"
        take(rf"{pre}(?:ال)?(?:شهر|شهور) {num}{year}",
             lambda m: month(to_int(m[1]), int(m[2]) if m[2] else None))
        take(rf"{pre}(?:شهر )?(?:كانون الثاني|كانون ثاني){year}", lambda m: month(1, int(m[1]) if m[1] else None))
        take(rf"{pre}(?:شهر )?(?:كانون الاول|كانون اول){year}", lambda m: month(12, int(m[1]) if m[1] else None))
        take(rf"{pre}(?:شهر )?(?:تشرين الثاني|تشرين ثاني){year}", lambda m: month(11, int(m[1]) if m[1] else None))
        take(rf"{pre}(?:شهر )?(?:تشرين الاول|تشرين اول){year}", lambda m: month(10, int(m[1]) if m[1] else None))
        take(rf"{pre}(?:شهر )?({names}){year}", lambda m: month(MONTH_NAMES[m[1]], int(m[2]) if m[2] else None))
        take(rf"{pre}(?:ال)?(?:سنه|عام) (20\d\d)", lambda m: _Period(date(int(m[1]), 1, 1), date(int(m[1]) + 1, 1, 1), f"سنة {m[1]}"))
        take(r"(20\d\d)", lambda m: _Period(date(int(m[1]), 1, 1), date(int(m[1]) + 1, 1, 1), f"سنة {m[1]}")
             if ref.year - 10 < int(m[1]) <= ref.year and not found else None)
        if found:
            # "شهر 5 و 6": a bare number right after a month is another month
            take(r"(?:و|مع|ل) ?(\d{1,2})", lambda m: month(int(m[1])) if any(len(p["key"]) == 7 for _, p in found) else None)
        return text, sorted((p for _, p in found), key=lambda p: (p["start"], p["end"]))

    def _match_entities(self, words: List[str], skip: Set[str]) -> Optional[Tuple[Dict[str, List[str]], Set[str]]]:
        """Map left-over words to stored values. None when some word matches nothing."""
        mapped: List[Tuple[str, Set[str]]] = []
        for w in words:
            forms = _variants(w)
            for ar, eng in KEYWORD_MAPPINGS.items():
                if normalize_arabic(ar) in forms:
                    forms = forms | {normalize_arabic(e) for e in eng if " " not in e}
            for f in list(forms):
                forms = forms | SYNONYMS.get(f, set())
            mapped.append((w, forms))

        def hit(forms: Set[str], value_tokens: List[Set[str]]) -> bool:
            for vt in value_tokens:
                if forms & vt:
                    return True
            for f in forms:  # 14900 -> 14900k, rtx4090 -> 4090
                if re.search(r"\d", f) and len(f) >= 4:
                    if any(v.startswith(f) or (len(v) >= 4 and f.endswith(v)) for vt in value_tokens for v in vt):
                        return True
            return False

        filters: Dict[str, List[str]] = {}
        repeated: Set[str] = set()
        left = mapped
        while left:
            best = None
            for rank, field in enumerate(ENTITY_FIELDS):
                if field in skip:
                    continue
                for value, vts in self._field_values(field):
                    covered = tuple(i for i, (_, forms) in enumerate(left) if hit(forms, vts))
                    if not covered:
                        continue
                    score = (len(covered), round(len(covered) / max(1, len(vts)), 3) if field != "product" else 0, -rank)
                    if best is None or score > best[0]:
                        best = (score, field, covered)
            if best is None:
                return None
            _, field, covered = best
            words_hit = [left[i] for i in covered]
            values = [v for v, vts in self._field_values(field) if all(hit(f, vts) for _, f in words_hit)]
            exact = [v for v, vts in self._field_values(field)
                     if v in values and len(vts) == len(words_hit)]
            if field in filters:
                repeated.add(field)
            filters.setdefault(field, []).extend(v for v in (exact or values) if v not in filters[field])
            left = [x for i, x in enumerate(left) if i not in covered]
        return filters, repeated

    def parse(self, prompt: str, last: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        if not self._load() or not (self._source.sales or self._source.stock):
            return None
        toks = _tokens(prompt)
        if not toks or len(toks) > 22:
            return None
        text = " ".join(toks)
        threshold = None
        m = re.search(r"\b(?:(اكثر|اكبر|اعلي) من|(فوق)|(?:اقل|اصغر) من|تحت) (?:ال)?(\d+)\b", text)
        if m:
            if not re.search(r"فاتور|فواتير", text):
                return None
            threshold = (">" if m[1] or m[2] else "<", int(m[3]))
            text = text[: m.start()] + " " + text[m.end():]
        if re.search(r"\bبدون\b|\bغير\b|\bالا\b", text):
            return None
        unsold = bool(UNSOLD_PATTERN.search(text))
        text = UNSOLD_PATTERN.sub(" ", text)
        text = re.sub(r"\b(?:ال)?(طريقه|طرق|وسيله|وسائل) (?:ال)?دفع\b",
                      lambda m: "طرق_دفع" if m[1] in ("طرق", "وسائل") else "طريقه_دفع", text)
        text = re.sub(r"\b(?:ال|ب|بال)?يوم (?:ب|من|في )(?:ال)?اسبوع\b", "يوم_اسبوع", text)
        text = re.sub(r"\b(?:ال|ب)?ايام (?:ال)?اسبوع\b", "ايام_اسبوع", text)
        text = re.sub(r"\b(?:يوم|ايام) (?=(?:ال)?(?:احد|اثنين|ثلاثاء|اربعاء|خميس|جمعه|سبت)\b)", "", text)
        if re.search(r"\b(?:ال|ب)?(?:متوسط|معدل)", text):
            text = re.sub(r"\b(?:باليوم|في اليوم|كل يوم)\b", "يوميه", text)
            text = re.sub(r"\b(?:بالشهر|في الشهر|كل شهر)\b", "شهريه", text)
        latest = re.search(r"\b(?:ال)?اخر (?:(\d{1,2}) )?(?=(?:ال)?(?:فاتوره|فواتير|طلبيه|طلبيات)\b)", text)
        if latest:
            text = text[: latest.start()] + text[latest.end():]
        text, periods = self._take_periods(text)
        share = bool(re.search(r"\b(?:ال)?نسبه\b(?! (?:ال)?ربح)", text))
        if share:
            text = re.sub(r"\b(?:ال)?نسبه\b", " ", text)
            text = re.sub(r"\b(?:من|الي) (?:(?:ال)?(?:مجموع|اجمالي) )?(?:ال)?(?:مبيعات|كل|دخل)(?: (?:كلها|كله|الكليه|الكلي|ككل))?\b", " ", text)
        # "أكثر إشي" names no group when the question already has one (زبون، فرع، قسم...)
        if any(DIM_NOUNS.get(f, ("product",))[0] != "product" for w in text.split() for f in _forms(w)):
            text = re.sub(r"\b(?:اشي|شي)\b", " ", text)
        follow_up = toks[0] in ("طب", "طيب", "ماذا", "وماذا") or (
            toks[0].startswith("و") and toks[0] not in ("وين", "وصل", "ورجيني", "وسطي"))

        price_rank = 1 if re.search(r"\b(?:ال|ب)?اغلي\b|\bاعلي سعر", text) else -1 if re.search(r"\b(?:ال|ب)?ارخص\b|\b(?:اقل|ادني) سعر", text) else 0
        margin = bool(re.search(r"\b(?:ال|ب)?(?:هامش|هوامش|ربحيه)\b|\bنسبه (?:ال)?ربح\b", text))
        if price_rank or margin:
            text = re.sub(r"\b(?:ال|ب)?(?:اغلي|ارخص|هامش|هوامش|ربحيه)\b|\bنسبه (?=(?:ال)?ربح)|\bلكل (?=صنف|منتج)", " ", text)
        words = text.split()
        metrics: Dict[str, int] = {}
        dims: List[Tuple[int, str, bool]] = []
        high = low = compare = usage = wants_count = where_word = False
        trend, top_n, attribute = 0, 0, ""
        leftovers: List[Tuple[int, str]] = []
        for i, w in enumerate(words):
            forms = _lex(w)
            if re.fullmatch(r"\d{1,2}", w) and i and (set(_forms(words[i - 1])) & (HIGH_WORDS | LOW_WORDS)):
                top_n = int(w)
                continue
            if w == "وين":
                where_word = True
                continue
            if w == "بكم":
                if not any(METRIC_WORDS.get(f) in ("sold", "revenue") for x in words for f in _forms(x)):
                    metrics.setdefault("price", i)
                continue
            found = False
            for f in forms:
                if f in HIGH_WORDS:
                    high = found = True
                elif f in LOW_WORDS:
                    low = found = True
                elif f in COMPARE_WORDS:
                    compare = found = True
                elif f in TREND_WORDS:
                    trend, found = TREND_WORDS[f], True
                elif f in USAGE_WORDS:
                    usage = found = True
                elif f in COUNT_WORDS:
                    wants_count = found = True
                elif f in GROUP_WORDS:
                    found = True
                elif f in ATTRIBUTES:
                    attribute, found = f, True
                elif f in DIM_NOUNS:
                    dims.append((i, *DIM_NOUNS[f]))
                    found = True
                elif f in METRIC_WORDS:
                    metrics.setdefault(METRIC_WORDS[f], i)
                    found = True
                elif f in STOPWORDS:
                    found = f != "ما" or i == 0
                if found:
                    break
            if not found:
                leftovers.append((i, w))

        # a place name means the branch, unless the question is about the city or where customers live
        about_customers = any(d == "customer" for _, d, _ in dims) and not {"sold", "bought", "revenue"} & set(metrics)
        if any(d == "city" for _, d, _ in dims) or (about_customers and not any(d == "branch" for _, d, _ in dims)):
            skip = {"branch"}
        else:
            skip = {"city", "customer_city"} if self._field_values("branch") else set()
        matched = self._match_entities([w for _, w in leftovers], skip) if leftovers else ({}, set())
        if matched is None:
            return None
        filters, repeated = matched
        if where_word and not attribute and set(filters) == {"branch"} and not metrics:
            attribute = "موقع"
        if attribute:
            return {"metric": "attribute", "attribute": attribute, "dim": "", "filters": filters, "periods": [], "from_sales": False,
                    "ranked": False, "low": False, "top_n": 0, "trend": 0, "sort": ""} if filters and not periods else None
        if set(words) & {"منه", "منها", "سعره", "سعرها", "عليه", "عليها"} and not (
                dims or high or low or {"product", "brand", "category"} & set(filters)):
            # "كم باقي منه": the item of the previous answer, never the whole store
            if not last or not (last.get("top_product") or {"product", "brand", "category"} & set(last["filters"])):
                return None
            about = {k: v for k, v in last["filters"].items() if k in ("product", "brand", "category")}
            filters = {**filters, **(about or {"product": [last["top_product"]]})}
        return self._interpret(words, metrics, dims, filters, repeated, periods, dict(
            high=high, low=low, compare=compare, usage=usage, count=wants_count, where=where_word,
            latest=(int(latest[1] or 1) if latest else 0), threshold=threshold, share=share, price_rank=price_rank, margin=margin, trend=trend, top_n=top_n, unsold=unsold, follow_up=follow_up, leftovers=[i for i, _ in leftovers]), last)

    def _interpret(self, words, metrics, dims, filters, repeated, periods, flags, last) -> Optional[Dict[str, Any]]:
        """Choose one metric, one group and the filters out of the recognized words."""
        src = self._source
        has_dept = "dept" in (src.sales.get("fields") or src.stock.get("fields") or {})

        def resolve_dim(d: str) -> str:
            if d == "dept" and not has_dept:
                return "category"
            return d

        def before(i: int, n: int = 1) -> List[str]:
            return [f for w in words[max(0, i - n): i] for f in _forms(w)]

        if flags["price_rank"] or flags["margin"]:
            if "invoice" in metrics and flags["price_rank"]:
                flags["high"], flags["low"] = flags["price_rank"] > 0, flags["price_rank"] < 0
            else:
                groups = [resolve_dim(d) for _, d, _ in dims if d not in filters and resolve_dim(d) != "product"]
                if flags["margin"] and (groups or periods or flags["count"]) and not {"product"} & set(filters):
                    if len(set(groups)) > 1 or len(periods) > 1 or set(metrics) - {"profit", "revenue"}:
                        return None
                    return {"metric": "margin", "sort": "margin", "dim": groups[0] if groups else "", "filters": filters, "periods": periods,
                            "ranked": bool(groups), "low": flags["low"], "top_n": min(flags["top_n"], 50), "trend": 0, "from_sales": True}
                if periods or any(resolve_dim(d) != "product" for _, d, p in dims if d not in filters) or set(metrics) - {"price", "profit", "stock"}:
                    return None
                return {"metric": "lookup", "sort": "margin" if flags["margin"] else "price", "dim": "", "filters": filters, "periods": [],
                        "ranked": True, "low": flags["low"] or flags["price_rank"] < 0, "top_n": min(flags["top_n"], 50) or 15, "trend": 0,
                        "from_sales": False}

        if flags["latest"]:
            if any(d not in filters for _, d, _ in dims) or set(metrics) != {"invoice"} or ranked_words(flags):
                return None
            return {"metric": "invoice_list", "sort": "", "dim": "", "filters": filters, "periods": periods, "ranked": False, "low": False,
                    "top_n": min(flags["latest"], 50), "trend": 0, "from_sales": True}

        # the noun being counted: "كم فاتورة", "عدد العملاء", "أكبر عدد من العملاء"
        counted, counted_at = "", -1
        for i, w in enumerate(words):
            if not set(_forms(w)) & COUNT_WORDS:
                continue
            for j in range(i + 1, min(i + 4, len(words))):
                fs = _forms(words[j])
                if any(f in COUNT_WORDS or f == "من" for f in fs):
                    continue
                noun = next((f for f in fs if f in DIM_NOUNS), None)
                metric = next((METRIC_WORDS[f] for f in fs if f in METRIC_WORDS), None)
                if noun and DIM_NOUNS[noun][0] not in ("month", "day", "payment"):
                    counted, counted_at = resolve_dim(DIM_NOUNS[noun][0]), j
                elif metric in ("invoice", "unit"):
                    counted, counted_at = metric, j
                elif words[j] == "واحد":
                    counted, counted_at = "invoice", j
                elif j in flags["leftovers"]:
                    counted, counted_at = "entity", j
                break

        sales_words = any(m in metrics for m in ("revenue", "sold", "bought", "profit", "discount", "invoice"))
        ranked = flags["high"] or flags["low"]

        # group
        dim = ""
        for i, d, plural in dims:
            d = resolve_dim(d)
            if i == counted_at:
                continue
            grouped = bool(set(before(i)) & GROUP_WORDS) or (plural and d in ("month", "day") and words[i] not in ("ايام", "اشهر"))
            bound = d in filters and not plural
            wanted = grouped or (ranked and not bound and not (d == "product" and plural and {"brand", "category", "dept"} & set(filters) and dim)) \
                or (plural and d not in ("product", "customer", "day", "month"))
            if d == "product" and plural and not ranked and not grouped:
                wanted = bool(sales_words) and not flags["count"] and not filters
            if wanted:
                if dim and dim != d:
                    return None  # two groups in one question: left to the LLM
                dim = d

        # metric
        metric = ""
        if flags["unsold"]:
            metric = "unsold"
        elif "average" in metrics:
            day_words = {"day": "avg_day", "month": "avg_month"}
            unit = next((day_words[d] for _, d, _ in dims if d in day_words), "")
            if "price" in metrics:
                return None
            if unit and not counted:
                metric, dim = unit, "" if dim in ("day", "month") else dim
            elif "invoice" in metrics:
                metric = "avg_invoice"
            else:
                return None
        elif "profit" in metrics:
            metric = "profit"
        elif "discount" in metrics:
            metric = "discount"
        elif "price" in metrics:
            metric = "price"
        elif counted == "invoice":
            metric = "invoices"
        elif counted == "customer":
            metric = "customers"
        elif counted == "branch":
            metric = "branches"
        elif counted in ("dept", "category"):
            metric = "depts"
        elif counted in ("unit", "entity", "product"):
            if "sold" in metrics or "revenue" in metrics or "bought" in metrics:
                metric = "products" if counted == "product" and any(
                    f in ("صنف", "اصناف") for f in _forms(words[counted_at])) else "units"
            elif counted == "product":
                metric = "stock" if "stock" in metrics and filters.get("product") else "products"
            else:
                metric = "stock"
        elif "stock" in metrics:
            if not (filters or dim or flags["count"] or "value" in metrics or {"اجمالي", "مجموع"} & set(words)):
                return None  # "شو المتوفر" wants the inventory list
            metric = "stock_value" if "value" in metrics else "stock"
        elif "unit" in metrics and (sales_words or ranked):
            metric = "units"
        elif "revenue" in metrics or "sold" in metrics or "bought" in metrics:
            goods = {"product", "brand", "category"} & set(filters)
            metric = "units" if goods and flags["count"] and "sold" in metrics and "بكم" not in words else "revenue"
        elif "invoice" in metrics:
            metric = "invoices" if dim or flags["count"] or not (ranked or periods) else "invoice_list"

        if metric == "invoices" and not dim and ranked:
            metric = "invoice_list"
        if not metric and flags["trend"]:
            return None
        if not metric and dim and (ranked or dim == "payment" or flags["compare"]):
            metric = "revenue"
        if not metric and flags["compare"] and (len(periods) == 2 or (filters and max(len(v) for v in filters.values()) > 1 and repeated)):
            metric = "revenue"

        if not metric and not dim and (filters or periods) and flags["follow_up"] and last:
            spec = dict(last)
            spec["filters"] = {**last["filters"], **filters}
            spec["periods"] = periods or last["periods"]
            return spec
        if flags["where"]:
            if not ({"product", "brand"} & set(filters)):
                return None
            metric, dim = "stock", "branch"
        if not metric and {"product", "brand", "category", "dept"} & set(filters) and not flags["trend"]:
            have = {"عنا", "عندنا", "عندي", "لدينا", "بالمحل"} & set(words)
            metric = "stock" if flags["count"] and have else "lookup"
        if metric == "stock" and filters and not flags["count"] and not dim:
            metric = "lookup" if {"product", "brand", "category", "dept"} & set(filters) else "stock"
        if metric == "price":
            if not filters or dim or ranked:
                return None
            metric = "lookup"
        if not metric:
            return None

        # two values of one field, or "قارن" with several: show them side by side
        if not dim and (repeated or (flags["compare"] and len(periods) < 2)):
            dim = next(iter(repeated), "") or next((f for f, v in filters.items() if len(v) > 1), "")
            if not dim and not periods and not flags["trend"]:
                return None
        if len(periods) > 2 or (len(periods) == 2 and dim):
            return None
        if flags["compare"] and len(periods) == 1 and not dim:
            periods = [periods[0].previous(), periods[0]]

        if flags["share"] and (metric not in ("revenue", "units") or len(periods) > 1 or not (dim or filters)):
            return None
        if flags["threshold"]:
            if metric not in ("invoices", "invoice_list") or dim:
                return None
            metric = "invoices" if flags["count"] else "invoice_list"

        if flags["trend"]:
            if metric not in ("revenue", "invoices", "units", "profit") or not self._max_date:
                return None
            cur = periods[-1] if periods else _Period(
                self._max_date - timedelta(days=6), self._max_date + timedelta(days=1), "آخر 7 أيام")
            periods = [periods[0] if len(periods) == 2 else cur.previous(), cur]
            dim = dim or ("branch" if "branch" in src.sales.get("fields", {}) and "branch" not in filters else "")

        if metric == "revenue" and dim == "product" and "revenue" in metrics and not ranked:
            sort = "revenue"
        elif dim == "product" and metric in ("revenue", "units"):
            money = {"ايراد", "ايرادات", "دخل"} & {f for w in words for f in _forms(w)}
            metric = sort = "revenue" if money else "units"
        elif dim == "payment" and flags["usage"]:
            metric = sort = "invoices"
        else:
            sort = metric
        return {
            "metric": metric, "sort": sort, "dim": dim, "filters": filters, "periods": periods, "ranked": ranked,
            "low": flags["low"], "top_n": min(flags["top_n"], 50), "trend": flags["trend"], "threshold": flags["threshold"], "share": flags["share"],
            "from_sales": sales_words or bool(periods),
        }

    # -------------------------------------------------------------- SQL
    def _where(self, fact: Dict[str, Any], spec: Dict[str, Any], period: Optional[_Period], needed: Set[str]) -> Optional[str]:
        conds = []
        for field, values in spec["filters"].items():
            if field not in fact["fields"]:
                return None
            expr, alias = fact["fields"][field]
            needed.add(alias)
            lits = [self._source.literal(v) for v in values]
            conds.append(f"{expr} = {lits[0]}" if len(lits) == 1 else f"{expr} IN ({', '.join(lits)})")
        if spec.get("threshold"):
            op, amount = spec["threshold"]
            conds.append(f"{self._source.sales['net']} {op} {amount}")
        if period:
            d = fact.get("date")
            if not d:
                return None
            conds.append(f"{d} >= '{period['start']}' AND {d} < '{period['end']}'")
        return f" WHERE {' AND '.join(conds)}" if conds else ""

    def _pick_fact(self, spec: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any], bool]:
        """Return (fact table, measures, is_item_level) able to answer the spec."""
        src, metric = self._source, spec["metric"]
        if metric in ("stock", "stock_value", "lookup", "unsold") or (metric == "products" and not spec["from_sales"]):
            return src.stock, src.stock.get("measures", {}), False
        if metric == "customers" and not spec["from_sales"] and src.customers:
            for old, new in (("city", "customer_city"),):
                if spec["dim"] == old:
                    spec["dim"] = new
                if old in spec["filters"]:
                    spec["filters"][new] = spec["filters"].pop(old)
            if "branch" not in spec["filters"] and spec["dim"] in ("", "customer_city"):
                return src.customers, src.customers["measures"], False
        if not src.sales:
            return {}, {}, False
        touched = set(spec["filters"]) | {spec["dim"]}
        item = any(src.sales["fields"].get(f, ("", ""))[1] in src.sales["item_aliases"] for f in touched) or metric in ("units", "products")
        return src.sales, src.sales["item_measures" if item else "sale_measures"], item

    def _compile(self, spec: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        src, metric, dim = self._source, spec["metric"], spec["dim"]
        if metric in ("branches", "depts"):
            return self._compile_count_of_names(spec)
        if metric == "attribute":
            return self._compile_attribute(spec)
        fact, measures, item_level = self._pick_fact(spec)
        dim = spec["dim"]
        if not fact:
            return None
        if metric == "lookup":
            return self._compile_lookup(fact, spec)
        if metric == "unsold":
            return self._compile_unsold(fact, spec)
        if metric == "invoice_list":
            return self._compile_invoices(fact, spec)

        base_metric = {"avg_day": "revenue", "avg_month": "revenue", "margin": "profit"}.get(metric, metric)
        if base_metric not in measures:
            return None
        show = [metric]
        if metric == "stock" and not dim and "products" in measures and {"category", "dept", "brand"} & set(spec["filters"]):
            show.append("products")  # "كم كرت شاشة عنا": القطع وعدد الأصناف معاً
        if fact is src.sales:
            extra = COMPANIONS.get(dim, ["revenue", "invoices"]) if dim and metric in ("revenue", "units", "invoices") else (
                ["profit", "revenue"] if metric == "margin" else ["revenue"] if metric in ("profit", "units") else ["invoices"] if metric in ("revenue", "avg_invoice") else [])
            show = list(dict.fromkeys([metric] + [m for m in extra if m in measures]))
            if dim in COMPANIONS and metric in COMPANIONS[dim]:
                show = [m for m in COMPANIONS[dim] if m in show]

        def expr(m: str, needed: Set[str]) -> str:
            if m in ("avg_day", "avg_month"):
                total, alias = measures["revenue"]
                needed.add(alias)
                return f"{total} / NULLIF(COUNT(DISTINCT {src.date_part(fact['date'], m[4:])}), 0)"
            if m == "margin":
                needed |= {measures["profit"][1], measures["revenue"][1]}
                return f"{measures['profit'][0]} * 100.0 / NULLIF({measures['revenue'][0]}, 0)"
            e, alias = measures[m]
            needed.add(alias)
            return e

        alias_of = lambda m: MEASURE_ALIASES[m] if dim == "product" and m in MEASURE_ALIASES else MEASURES[m][0].replace(" ", "_") if m != "revenue" else "إجمالي_المبيعات"  # noqa: E731
        columns = [(alias_of(m), self._measure_label(m, item_level), MEASURES[m][1]) for m in show]
        keys = {alias_of(m): m for m in show}
        main = alias_of(spec["sort"] if spec["sort"] in show else metric)
        periods = spec["periods"]

        if len(periods) == 2 and dim:
            return self._compile_trend_by_dim(fact, measures, spec)
        if len(periods) == 2:
            parts = []
            for p in periods:
                needed: Set[str] = set()
                cols = ", ".join(f"{expr(m, needed)} AS {src.q(a)}" for m, (a, _, _) in zip(show, columns))
                where = self._where(fact, spec, p, needed)
                if where is None:
                    return None
                parts.append(f"SELECT {src.literal(p['key'])} AS {src.q('الفترة')}, {cols} FROM {fact['base']}{self._joins(fact, needed)}{where}")
            return {"sql": " UNION ALL ".join(parts), "columns": [("الفترة", "الفترة", "text")] + columns,
                    "item_level": item_level, "keys": keys, "main": main}

        period = periods[0] if periods else None
        needed = set()
        if spec.get("share") and not dim:
            total, alias = measures[metric]
            needed.add(alias)
            inside = self._where(fact, {"filters": spec["filters"]}, None, needed)
            where = self._where(fact, {"filters": {}}, period, needed)
            if inside is None or where is None:
                return None
            part = f"SUM(CASE WHEN {inside[7:]} THEN {total[4:-1]} ELSE 0 END)"
            label = self._measure_label(metric, item_level)
            return {"sql": f"SELECT {part} * 100.0 / NULLIF({total}, 0) AS {src.q('النسبة')}, {part} AS {src.q('القيمة')}, {total} AS {src.q('الإجمالي')} "
                           f"FROM {fact['base']}{self._joins(fact, needed)}{where}",
                    "columns": [("النسبة", "النسبة من الإجمالي %", "count"), ("القيمة", label, MEASURES[metric][1]),
                                ("الإجمالي", f"{label} - الكل", MEASURES[metric][1])], "item_level": item_level, "keys": {}, "main": "النسبة"}
        if dim == "day" and not period and not spec["ranked"] and self._max_date:
            end = self._max_date + timedelta(days=1)
            period = _Period(end - timedelta(days=30), end, "آخر 30 يوم")
            spec["periods"] = [period]
        cols = ", ".join(f"{expr(m, needed)} AS {src.q(a)}" for m, (a, _, _) in zip(show, columns))
        where = self._where(fact, spec, period, needed)
        if where is None:
            return None
        if not dim:
            return {"sql": f"SELECT {cols} FROM {fact['base']}{self._joins(fact, needed)}{where}", "columns": columns,
                    "item_level": item_level, "keys": keys, "main": main}

        if dim in ("month", "day"):
            if not fact.get("date"):
                return None
            group = src.date_part(fact["date"], dim)
        elif dim in fact["fields"]:
            group, alias = fact["fields"][dim]
            needed.add(alias)
        else:
            return None
        dim_alias = DIM_ALIASES.get(dim, DIM_LABELS[dim].replace(" ", "_"))
        order = group if dim in ("month", "day", "hour") and not spec["ranked"] else f"{src.q(main)} {'ASC' if spec['low'] else 'DESC'}"
        sql = (f"SELECT {group} AS {src.q(dim_alias)}, {cols} FROM {fact['base']}{self._joins(fact, needed)}{where}"
               f" GROUP BY {group} ORDER BY {order}")
        limit = spec["top_n"] or (12 if dim == "product" else 10 if dim in ("customer", "day") and spec["ranked"] else 0)
        if limit:
            sql = format_limit_query(sql, limit, src.dialect)
        return {"sql": sql, "columns": [(dim_alias, DIM_LABELS[dim], "text")] + columns, "item_level": item_level,
                "keys": keys, "main": main}

    def _measure_label(self, measure: str, item_level: bool) -> str:
        """Say whether a sales figure is after or before the invoice discount."""
        if measure == "revenue":
            if item_level and self._source.sales.get("gross_note"):
                return "المبيعات (قبل الخصم)"
            return "صافي المبيعات" if re.search(r"net|صافي", self._source.sales.get("net", ""), re.I) else "إجمالي المبيعات"
        return MEASURES[measure][0]

    def _compile_trend_by_dim(self, fact, measures, spec) -> Optional[Dict[str, Any]]:
        src, (prev, cur) = self._source, spec["periods"]
        if spec["metric"] != "revenue" or prev["end"] != cur["start"] or spec["dim"] not in fact["fields"]:
            return None
        total, alias = measures["revenue"]
        inner = total[4:-1]
        group, g_alias = fact["fields"][spec["dim"]]
        needed = {alias, g_alias}
        whole = _Period(prev["start"], cur["end"], "")
        where = self._where(fact, spec, whole, needed)
        if where is None:
            return None
        d, start = fact["date"], cur["start"]
        name = DIM_ALIASES.get(spec["dim"], DIM_LABELS[spec["dim"]].replace(" ", "_"))
        now_e = f"SUM(CASE WHEN {d} >= '{start}' THEN {inner} ELSE 0 END)"
        old_e = f"SUM(CASE WHEN {d} < '{start}' THEN {inner} ELSE 0 END)"
        sql = (f"SELECT {group} AS {src.q(name)}, {old_e} AS {src.q('الفترة_السابقة')}, {now_e} AS {src.q('الفترة_الحالية')}, "
               f"{now_e} - {old_e} AS {src.q('الفرق')} FROM {fact['base']}{self._joins(fact, needed)}{where} "
               f"GROUP BY {group} ORDER BY {src.q('الفرق')} ASC")
        return {"sql": sql, "item_level": False, "trend_table": True, "columns": [
            (name, DIM_LABELS[spec["dim"]], "text"), ("الفترة_السابقة", "الفترة السابقة", "money"),
            ("الفترة_الحالية", "الفترة الحالية", "money"), ("الفرق", "الفرق", "money")]}

    def _compile_count_of_names(self, spec) -> Optional[Dict[str, Any]]:
        field = "branch" if spec["metric"] == "branches" else ("dept" if "dept" in (self._source.stock.get("fields") or {}) else "category")
        if spec["dim"] or spec["filters"] or spec["periods"]:
            return None
        for fact in (self._source.stock, self._source.sales):
            if fact and field in fact["fields"]:
                expr, alias = fact["fields"][field]
                label = MEASURES[spec["metric"]][0]
                return {"sql": f"SELECT COUNT(DISTINCT {expr}) AS {self._source.q(label.replace(' ', '_'))} FROM {fact['base']}"
                               f"{self._joins(fact, {alias})}",
                        "columns": [(label.replace(" ", "_"), label, "count")], "main": label.replace(" ", "_"), "item_level": False}
        return None

    def _compile_attribute(self, spec) -> Optional[Dict[str, Any]]:
        src, (label, keywords) = self._source, ATTRIBUTES[spec["attribute"]]
        field = next((f for f in ("product", "customer", "branch") if f in spec["filters"]), "")
        if not field or len(spec["filters"]) != 1:
            return None
        fact = next((f for f in (src.stock, src.customers, src.sales) if f and field in f["fields"]), None)
        expr = fact["fields"][field][0] if fact else ""
        alias, _, _ = expr.partition(".")
        table = {"p": "products", "b": "branches", "cu": "customers"}.get(alias)
        table_sql = self.q_table(table) if table else (fact["base"].rpartition(" ")[0] if fact else "")
        columns = src._cols.get(src.tables.get(table, ""), []) if table else next(
            (c for t, c in src._cols.items() if src.q(t) == table_sql), [])
        column = next((c for k in keywords.split() for c in columns if k in c.lower()), None)
        if not column:
            return None
        if "month" in column.lower():
            label += " (بالأشهر)"
        values = ", ".join(src.literal(v) for v in spec["filters"][field])
        name, key = DIM_ALIASES.get(field, field), label.replace(" ", "_")
        sql = (f"SELECT DISTINCT {expr} AS {src.q(name)}, {alias}.{src.q(column)} AS {src.q(key)} FROM {table_sql} {alias} "
               f"WHERE {expr} IN ({values}) ORDER BY {expr}")
        return {"sql": sql, "columns": [(name, DIM_LABELS[field], "text"), (key, label, "text")], "main": key, "item_level": False}

    def q_table(self, name: str) -> str:
        return self._source.q(self._source.tables[name])

    def _compile_lookup(self, fact, spec) -> Optional[Dict[str, Any]]:
        if not fact.get("price") or spec["periods"] or spec["dim"]:
            return None
        src, needed = self._source, set()
        where = self._where(fact, spec, None, needed)
        if where is None:
            return None
        name = fact["fields"]["product"][0]
        cols = [("product_name", "الصنف", "text", name)]
        for f in ("category", "dept"):
            if f in fact["fields"]:
                e, alias = fact["fields"][f]
                needed.add(alias)
                cols.append((DIM_LABELS[f], DIM_LABELS[f], "text", f"MAX({e})"))
                break
        cols.append(("سعر_البيع", "سعر البيع", "money", f"MAX({fact['price']})"))
        if "stock" in fact["measures"]:
            e, alias = fact["measures"]["stock"]
            needed.add(alias)
            cols.append(("المخزون_الحالي", "المخزون الحالي", "count", e))
        order = f"MAX({fact['price']})"
        if spec["sort"] == "margin":
            if not fact.get("cost"):
                return None
            order = f"MAX({fact['price']} - {fact['cost']})"
            cols = [c for c in cols if c[0] != "المخزون_الحالي"] + [
                ("سعر_التكلفة", "سعر التكلفة", "money", f"MAX({fact['cost']})"),
                ("هامش_الربح", "هامش الربح للقطعة", "money", order),
                ("نسبة_الربح", "نسبة الربح %", "count", f"MAX(({fact['price']} - {fact['cost']}) * 100.0 / NULLIF({fact['price']}, 0))")]
        group = name if fact["key"] == name else f"{fact['key']}, {name}"
        sql = (f"SELECT {', '.join(f'{e} AS {src.q(a)}' for a, _, _, e in cols)} FROM {fact['base']}{self._joins(fact, needed)}{where}"
               f" GROUP BY {group} ORDER BY {order} {'ASC' if spec['low'] else 'DESC'}")
        return {"sql": format_limit_query(sql, spec["top_n"] or 50, src.dialect), "columns": [c[:3] for c in cols], "item_level": False}

    def _compile_unsold(self, fact, spec) -> Optional[Dict[str, Any]]:
        src = self._source
        if not src.sales.get("sold_key") or not src.sales.get("date") or not self._max_date or "stock" not in fact["measures"]:
            return None
        if not spec["periods"]:
            end = self._max_date + timedelta(days=1)
            spec["periods"] = [_Period(end - timedelta(days=30), end, "آخر 30 يوم")]
        if len(spec["periods"]) != 1 or spec["dim"] not in ("", "product"):
            return None
        sold, own = src.sales["sold_key"]
        p, d = spec["periods"][0], src.sales["date"]
        sold_joins = self._joins(src.sales, {"si"} if "si" in src.sales["joins"] else set())
        sold_conds = [f"{d} >= '{p['start']}'", f"{d} < '{p['end']}'", f"{sold} IS NOT NULL"]
        inner_needed: Set[str] = set()
        if "branch" in spec["filters"]:
            inner = self._where(src.sales, {"filters": {"branch": spec["filters"]["branch"]}}, None, inner_needed)
            sold_joins = self._joins(src.sales, inner_needed | ({"si"} if "si" in src.sales["joins"] else set()))
            sold_conds.append(inner[7:])
        needed: Set[str] = set()
        where = self._where(fact, spec, None, needed)
        if where is None:
            return None
        name = fact["fields"]["product"][0]
        stock, alias = fact["measures"]["stock"]
        needed.add(alias)
        group = name if fact["key"] == name else f"{fact['key']}, {name}"
        sql = (f"SELECT {name} AS {src.q('product_name')}, {stock} AS {src.q('المخزون_الحالي')} FROM {fact['base']}{self._joins(fact, needed)}"
               f"{where}{' AND' if where else ' WHERE'} {own} NOT IN (SELECT {sold} FROM {src.sales['base']}{sold_joins} WHERE {' AND '.join(sold_conds)})"
               f" GROUP BY {group} HAVING {stock} > 0 ORDER BY {src.q('المخزون_الحالي')} DESC")
        return {"sql": sql, "item_level": False,
                "columns": [("product_name", "الصنف", "text"), ("المخزون_الحالي", "المخزون الحالي", "count")]}

    def _compile_invoices(self, fact, spec) -> Optional[Dict[str, Any]]:
        src, needed = self._source, set()
        if not fact.get("invoice") or not fact.get("date") or len(spec["periods"]) > 1 or fact is not src.sales:
            return None
        if any(fact["fields"].get(f, ("", ""))[1] in fact["item_aliases"] for f in spec["filters"]):
            return None
        where = self._where(fact, spec, spec["periods"][0] if spec["periods"] else None, needed)
        if where is None:
            return None
        cols = [("رقم_الفاتورة", "رقم الفاتورة", "text", fact["invoice"]), ("التاريخ", "التاريخ", "text", src.date_part(fact["date"], "day"))]
        for f in ("branch", "customer"):
            if f in fact["fields"]:
                e, alias = fact["fields"][f]
                needed.add(alias)
                cols.append((DIM_LABELS[f], DIM_LABELS[f], "text", e))
        cols.append(("قيمة_الفاتورة", "قيمة الفاتورة", "money", fact["net"]))
        sql = (f"SELECT {', '.join(f'{e} AS {src.q(a)}' for a, _, _, e in cols)} FROM {fact['base']}{self._joins(fact, needed)}{where}"
               f" ORDER BY {fact['net'] if spec['ranked'] else fact['date']} {'ASC' if spec['low'] else 'DESC'}")
        return {"sql": format_limit_query(sql, spec["top_n"] or (10 if spec["ranked"] else 200), src.dialect), "item_level": False,
                "columns": [c[:3] for c in cols]}

    # -------------------------------------------------------------- public
    def answer(self, prompt: str, last: Optional[Dict[str, Any]] = None, currency: str = "") -> Optional[Dict[str, Any]]:
        """Return sql/columns/rows/summary for the question, or None when it is not fully understood."""
        try:
            spec = self.parse(prompt, last)
            plan = self._compile(spec) if spec else None
            if not plan:
                return None
            _, rows, err = self.db.execute_query(plan["sql"])
            if err:
                print(f"[StoreAI] metric query note: {err}")
                return None
            if spec.get("share") and spec["dim"] and not spec["top_n"]:
                whole = sum(float(r[plan["main"]] or 0) for r in rows)
                rows = [{**r, "النسبة": float(r[plan["main"]] or 0) * 100 / whole if whole else None} for r in rows]
                plan["columns"].append(("النسبة", "النسبة %", "count"))
            rows = [self._clean_row(r, plan["columns"]) for r in rows]
            empty = not rows or (not spec["dim"] and len(rows) == 1 and all(v is None for v in rows[0].values()))
            if rows and spec["dim"] == "product":
                spec["top_product"] = rows[0].get("product_name")
            elif len(spec["filters"].get("product", [])) == 1:
                spec["top_product"] = spec["filters"]["product"][0]
            return {
                "spec": spec, "sql": plan["sql"], "columns": plan["columns"], "rows": [] if empty else rows, "empty": empty, "main": plan.get("main", ""),
                "scenario": self._scenario(spec), "title": self._title(spec),
                "summary": self._empty_text(spec) if empty else self._summary(spec, plan, rows, currency),
                "cards": [] if empty else self._cards(spec, plan, rows, currency),
            }
        except Exception as e:
            print(f"[StoreAI] metric engine note: {type(e).__name__}: {e}")
            return None

    @staticmethod
    def _clean_row(row: Dict[str, Any], columns: List[Tuple[str, str, str]]) -> Dict[str, Any]:
        out = {}
        for alias, _, kind in columns:
            v = row.get(alias)
            if v is not None and kind == "money":
                v = round(float(v), 2)
            elif v is not None and kind == "count":
                v = int(v) if float(v) == int(v) else round(float(v), 2)
            elif v is not None:
                v = str(v)
            out[alias] = v
        return out

    @staticmethod
    def format_value(value: Any, kind: str, currency: str = "") -> str:
        if value is None:
            return "-"
        if kind == "money":
            return f"{value:,.2f} {currency}".strip()
        return f"{value:,}" if kind == "count" else str(value)

    @staticmethod
    def _scenario(spec: Dict[str, Any]) -> str:
        if spec["metric"] == "lookup" and spec["ranked"]:
            return "profit_analysis" if spec["sort"] == "margin" else "price_extremes"
        if spec["metric"] == "stock" and spec["dim"] in ("category", "dept"):
            return "category_analysis"
        if spec["metric"] in ("lookup", "unsold") or (spec["metric"] in ("stock", "stock_value") and spec["dim"]):
            return "product_inventory"
        if spec["metric"] == "margin":
            return "profit_analysis"
        if spec["metric"] in ("revenue", "units", "invoices", "profit", "avg_invoice", "discount") and len(spec["periods"]) < 2:
            return SCENARIOS.get(spec["dim"], "custom_dynamic")
        return "custom_dynamic"

    @staticmethod
    def _scope(spec: Dict[str, Any]) -> str:
        parts = []
        for field, values in spec["filters"].items():
            shown = "، ".join(values[:3]) + (f" و{len(values) - 3} غيرها" if len(values) > 3 else "")
            label = "" if field == "branch" and values[0].startswith("فرع") else DIM_LABELS[field] + " "
            parts.append(f"{label}{shown}")
        return " - ".join(parts)

    def _title(self, spec: Dict[str, Any]) -> str:
        ranked_price = "هوامش الربح" if spec["sort"] == "margin" else "الأرخص سعراً" if spec["low"] else "الأغلى سعراً"
        special = {"attribute": ATTRIBUTES[spec["attribute"]][0] if spec.get("attribute") else "", "lookup": ranked_price if spec["ranked"] else "السعر والتوفر", "unsold": "أصناف لم تُبع", "invoice_list": ("أقل الفواتير قيمة" if spec["low"] else "أعلى الفواتير قيمة") if spec["ranked"] else "آخر الفواتير" if spec["top_n"] else "قائمة الفواتير"}
        name = special.get(spec["metric"]) or MEASURES[spec["metric"]][0]
        if spec["dim"]:
            name += f" حسب {DIM_LABELS[spec['dim']]}"
        scope = self._scope(spec)
        when = " مقارنة بـ ".join(p["label"] for p in reversed(spec["periods"])) if len(spec["periods"]) == 2 else (
            spec["periods"][0]["label"] if spec["periods"] else "")
        return " | ".join(x for x in (name, scope, when) if x)

    def _where_text(self, spec: Dict[str, Any]) -> str:
        scope = self._scope(spec)
        text = f" ضمن {scope}" if scope else ""
        if spec.get("threshold"):
            text += f" بقيمة {'أكثر' if spec['threshold'][0] == '>' else 'أقل'} من {spec['threshold'][1]:,}"
        if len(spec["periods"]) == 1:
            text += f" خلال {spec['periods'][0].text}"
        elif not spec["periods"] and spec["metric"] not in ("stock", "stock_value", "lookup", "branches", "depts", "attribute") and not (
                spec["metric"] in ("products", "customers") and not spec["from_sales"]):
            text += " لكل الفترة المسجلة"
        return text

    def _empty_text(self, spec: Dict[str, Any]) -> str:
        extra = f" آخر تاريخ بيع في البيانات هو {self._max_date}." if spec["periods"] and self._max_date else ""
        if spec["metric"] == "unsold":
            return f"كل الأصناف التي عليها مخزون انباع منها شيء{self._where_text(spec)}."
        return f"لا توجد سجلات{self._where_text(spec)}.{extra}"

    def _summary(self, spec, plan, rows, currency) -> str:
        fmt = lambda v, k: self.format_value(v, k, currency)  # noqa: E731
        if spec["metric"] == "attribute":
            (a, _, _), (b, label, _) = plan["columns"]
            return f"{label}: " + "؛ ".join(f"{r[a]}: {r[b] or 'غير مسجل'}" for r in rows[:5]) + "."
        cols, first = plan["columns"], rows[0]
        where = self._where_text(spec)
        if spec["metric"] == "lookup":
            if len(rows) == 1:
                parts = [f"{label}: {fmt(first[a], k)}" for a, label, k in cols[1:]]
                return f"{first['product_name']} - {'، '.join(parts)}."
            if spec["ranked"]:
                key = "هامش_الربح" if spec["sort"] == "margin" else "سعر_البيع"
                word = ("أقل" if spec["low"] else "أعلى") + (" هامش ربح" if spec["sort"] == "margin" else " سعر")
                return f"{word}{where}: {first['product_name']} ({fmt(first[key], 'money')}). يليه {rows[1]['product_name']} ({fmt(rows[1][key], 'money')})."
            return f"عدد الأصناف المطابقة: {len(rows)}، مرتبة من الأعلى سعراً إلى الأقل."
        if spec["metric"] == "unsold":
            return f"عدد الأصناف التي عليها مخزون ولم تُبع{where}: {len(rows)}، أعلاها مخزوناً: {first['product_name']} ({first['المخزون_الحالي']:,} قطعة)."
        if spec["metric"] == "invoice_list" and not spec["ranked"]:
            total = round(sum(r[cols[-1][0]] or 0 for r in rows), 2)
            if spec["top_n"]:
                return f"آخر فاتورة{where}: رقم {first[cols[0][0]]} بتاريخ {first[cols[1][0]]} بقيمة {fmt(first[cols[-1][0]], 'money')}."
            return f"عدد الفواتير المعروضة{where}: {len(rows):,} بمجموع {fmt(total, 'money')}."
        if spec["metric"] == "invoice_list":
            word = "أقل" if spec["low"] else "أعلى"
            return f"{word} فاتورة{where}: رقم {first[cols[0][0]]} بتاريخ {first[cols[1][0]]} بقيمة {fmt(first[cols[-1][0]], 'money')}."
        if plan.get("trend_table"):
            old, new = (sum(r[c] or 0 for r in rows) for c in ("الفترة_السابقة", "الفترة_الحالية"))
            worst = rows[0] if new < old else rows[-1]
            prev, cur = spec["periods"]
            change = f"{abs(new - old) / old * 100:,.1f}%" if old else "-"
            direction = "انخفضت" if new < old else "ارتفعت"
            return (f"{direction} المبيعات {change}: من {fmt(old, 'money')} خلال {prev.text} إلى {fmt(new, 'money')} خلال {cur.text}. "
                    f"أكبر تأثير من {worst[cols[0][0]]} بفرق {fmt(worst['الفرق'], 'money')}. "
                    "هذه مقارنة أرقام تبيّن أين حصل التغيّر، أما السبب فيحتاج مراجعتك.")
        partial = ""
        if self._max_date and any(p["end"] > self._max_date + timedelta(days=1) for p in spec["periods"]):
            partial = f" انتبه: الفترة الأخيرة غير مكتملة، فالبيانات تنتهي في {self._max_date}."
        main_alias, main_label, main_kind = next(c for c in cols if c[0] == plan["main"])
        if len(spec["periods"]) == 2:
            a, b = (r[main_alias] or 0 for r in rows)
            diff = f" بفرق {fmt(round(b - a, 2), main_kind)}" + (f" ({(b - a) / a * 100:+,.1f}%)" if a else "")
            p1, p2 = spec["periods"]
            return f"{main_label}{where}: {fmt(a, main_kind)} خلال {p1.text}، و{fmt(b, main_kind)} خلال {p2.text}،{diff}.{partial}"
        note = partial
        if spec["metric"] == "profit":
            note += " الربح هنا هو المبيعات ناقص تكلفة البضاعة، دون المصاريف الأخرى."
            if plan["item_level"] and self._source.sales.get("gross_note"):
                note += " ومحسوب قبل خصم الفاتورة."
        if not spec["dim"]:
            extra = "، ".join(f"{label}: {fmt(first[a], k)}" for a, label, k in cols if a != main_alias)
            return f"{main_label}{where}: {fmt(first[main_alias], main_kind)}." + (f" {extra}." if extra else "") + note
        dim_alias = cols[0][0]
        ordered = sorted((r for r in rows if r[main_alias] is not None), key=lambda r: r[main_alias], reverse=not spec["low"])
        if not ordered:
            return self._empty_text(spec)
        top = ordered[0]
        word = "الأقل" if spec["low"] else "الأعلى"
        text = f"{word} في {main_label}{where}: {top[dim_alias]} ({fmt(top[main_alias], main_kind)})."
        if len(ordered) > 1:
            text += f" يليه {ordered[1][dim_alias]} ({fmt(ordered[1][main_alias], main_kind)})."
        return text + note

    def _cards(self, spec, plan, rows, currency) -> List[Dict[str, str]]:
        colors = ["#48BB78", "#4299E1", "#ED8936", "#9F7AEA"]
        cols, cards = plan["columns"], []
        if len(rows) == 1 or spec["metric"] in ("lookup", "unsold", "invoice_list", "attribute"):
            pairs = [(label, self.format_value(rows[0][a], k, currency)) for a, label, k in cols if k != "text"]
            if len(rows) > 1:
                pairs = [("عدد النتائج", f"{len(rows):,}")]
        else:
            additive = {"revenue", "units", "discount", "profit", "stock", "stock_value"}
            if spec["dim"] in ("branch", "payment", "month", "day", "customer", "weekday", "hour"):
                additive.add("invoices")
            keys = plan.get("keys", {})
            limited = spec["ranked"] and spec["dim"] in ("product", "customer", "day")
            word = "مجموع المعروض" if limited or spec["dim"] == "product" else "الإجمالي"
            pairs = [] if len(spec["periods"]) == 2 and not plan.get("trend_table") else [
                (f"{label} ({word})", self.format_value(round(sum(r[a] or 0 for r in rows), 2) if k == "money" else sum(r[a] or 0 for r in rows), k, currency))
                for a, label, k in cols if keys.get(a) in additive or (plan.get("trend_table") and k == "money")]
            if len(spec["periods"]) == 2 and not plan.get("trend_table"):
                a, label, k = cols[1]
                pairs = [(f"{label} - {r[cols[0][0]]}", self.format_value(r[a], k, currency)) for r in rows]
        for i, (label, value) in enumerate(pairs[:4]):
            cards.append({"label": label, "value": value, "color": colors[i]})
        return cards
