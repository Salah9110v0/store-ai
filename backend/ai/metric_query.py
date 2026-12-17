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
    ("size", "مقاس", "مقاسات"),
    ("color", "لون", "الوان"),
    ("employee", "موظف بائع بياع كاشير مندوب", "موظفين بائعين بياعين كاشيريه مندوبين موظفينا"),
]:
    DIM_NOUNS.update({w: (_dim, False) for w in _single.split()})
    DIM_NOUNS.update({w: (_dim, True) for w in _plural.split()})

METRIC_WORDS: Dict[str, str] = {}
for _metric, _words in {
    "revenue": "مبيعات مبيعاتنا مبيعا مبيع ايراد ايرادات ايراداتنا دخل دخلنا بيع مبيوع مصاري فلوس",
    "sold": "بنبيع بيبيع بتبيع نبيعه بعتوا بعتو بيعنا بعنا بعناه بعناها انباع انباعت ينباع باع بعت نبيع مباعه مباع مبيوعه بتنباع بنباع تنباع",
    "bought": "صرف صرفت صرفوا اشتري اشترت اشتروا يشتري تشتري يشتروا شراء",
    "invoice": "فاتوره فواتير فواتيرنا طلبيه طلبيات معامله معاملات عمليه عمليات حركه حركات مره مرات",
    "unit": "قطعه قطع حبه حبات كميه كميات",
    "discount": "خصم خصومات خصوماتنا تخفيض تخفيضات",
    "profit": "ربح ربحنا ربحت ربحتو ربحتوا ربحان ارباح ارباحنا ارباحي مربح مرابح مكسب كسبنا كسبت ربحيه نربح يربح تربح",
    "stock": "مخزون مخزوننا ستوك رصيد متوفر متوفره موجود موجوده باقي بقي ضايل ضل ضلت مستودع مستودعات مخزن مخازن",
    "price": "سعر بسعر ثمن بكم اسعار",
    "average": "متوسط معدل وسطي",
    "value": "قيمه قيمتها قيمته",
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
# words that change nothing in what is being asked
EXTRA_KNOWN = set("""كيف قديه هيك يعني شويه بالضبط لحد هسا هسه عندو وصلنا نشوف شوف شوفلي خبرني حكيلي ممكن بتقدر تقدر ياريت رجاء فضلك سمحتي ثاني ثانيه تانيه تاني
    بالمجموع مجموعه معظم اغلب غالبا عاده دايما بتشتري بيشتروا يشتروه بيشتروه عليهم فيهم منهم الهم""".split())
# "بالعروض"، "بدون عروض": about a yes/no column of the sales that tells whether the item was on offer
PROMO_COLUMN = re.compile(r"promo|on_?offer|on_?sale|عروض|^(?:عليه_)?عرض$|تنزيلات", re.IGNORECASE)
PROMO_WORDS = re.compile(r"\b(?:(بدون|من غير|بلا|مش|خارج|مو|without|not) )?(?:(?:ب|ع|علي|في|من|ضمن|وقت|خلال|on|in|during) ?)?(?:(?:ال|بال|عال|وال)?(?:عروض|عروضات|تنزيلات)|عليها عرض|عليه عرض|بعرض|(?:the )?(?:promotions?|promo|offers?|special offers?))\b")
YES, NO = {"true", "yes", "y", "t", "1", "نعم", "اه"}, {"false", "no", "n", "f", "0", "لا"}
UNSOLD_PATTERN = re.compile(r"\b(?:و?ما|لم|مش|ولا|(?:ال)?غير)\s+(?:انباع\w*|بعنا\w*|تنباع|بتنباع|بنباع|يباع|تباع|مبيوع\w*|مباع\w*)|\bراكد\w*|\bالراكد\w*")
MAX_NAMES = 5000
MOST_KEPT_NAMES = 200_000  # the names of a field are read once and matched in memory up to this many; past it each question asks the database
_EITHER_LETTER = re.compile("[اأإآهةيىئوؤ]")  # letters people write in two ways: a word matches with any letter in their place
RETURNS = re.compile(r"\b(?:ال|لل|بال)?(?:مرتجع(?:ه|ات)?|ترجيع|ارجاع|استرجاع)\b|\b(?:رجعت|رجعوا|انرجعت|ترجعت|returns?|returned|refunds?|refunded)\b")
VISIT_QUESTION = re.compile(r"مشاهد|نقرات|سله|انشاف|تنشاف|ينشاف|تحويل|انضاف|\b(?:views?|viewed|carts?|clicks?|conversion)\b")
VISIT_WORDS = re.compile(r"\b(?:(?:و|اللي )?(?:ال[يه]ها|الها|عليها|عندها|فيها) )?(?:ال|و)?(?:مشاهدات|مشاهده|زيارات|نقرات|انشافت|تنشاف|بتنشاف|شافوها|شافها|زاروها|انضافت|انضافوا|حطوها)\b"
                         r"|\b(?:لل|بال|ال|عال)سله\b|\b(?:كثيره?|كتيره?|عاليه|بس|لكن|ولكن|وما|الناس|الزباين|الزوار)\b")
STOPWORDS = set(
    """شو ايش ما هو هي هم مين من في فيه فيها عن علي الي ب و ل ال مع يا هل لو سمحت بدي اعطيني اعطني ورجيني فرجيني اعرض اعرضلي
    طلعلي احسبلي احسب عنا عندنا عندي عندكم لدينا لديكم لديها لدي لديه المتجر متجر المحل محل المحلات محلات الشركه اجمالي الاجمالي
    مجموع المجموع كامل الكلي الكليه صافي الصافي تم صار كان كانت عمل عملوا عملت عملنا عملناها سوينا حققنا حقق الي اللي التي الذي هاد هذا هذه
    اليوم_ حاليا الان هلق هلا لسا بس كمان ايضا طب طيب ماذا بالنسبه تقرير كشف ملخص خلال فتره لنا النا تاعتنا تبعنا تبعتنا
    ليش لماذا سبب اسباب شهدت سجلت المسجله مسجله بالمحل واحد عليها عليه منها منه رقم
    اعرف نعرف تعرف احكيلي قولي قوللي اعطينا عطيني ابي عايز محتاج عملناه عملناهم اعطيناه عطيناه انعملت انعمل دينار دنانير دفعت بندفع
    رسم رسمه بياني مخطط مسار اداء توزيع تطور عبر الزمن نسب
    كيف جاب جابت جابوا جابولنا جابلنا عنده عندها عندهم مسجل يعني والله
    كلها كله كلهم الكل منا مننا بتطلع بيطلع تقريبا شغل دفع دفعها دفعوا دفعوها مدفوعه المدفوعه اندفعت انباعو""".split()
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
    "جهاز": "اجهزه", "بلوزه": "بلوزات", "رام": "رامات", "ذاكره": "ذواكر", "لوحه": "لوحات", "تيشيرت": "تيشيرتات", "فردي": "افراد",
}
ROUND_NUMBERS = {
    "عشرين": 20, "ثلاثين": 30, "اربعين": 40, "خمسين": 50, "ستين": 60, "سبعين": 70, "ثمانين": 80, "تسعين": 90,
    "ميه": 100, "مئه": 100, "ميتين": 200, "مئتين": 200, "خمسميه": 500, "خمسمئه": 500, "الف": 1000, "الفين": 2000,
}
ORDINALS = {"ثاني": 2, "ثالث": 3, "رابع": 4, "خامس": 5}
PARTS = {"اول": 1, **ORDINALS}
# fields a manager can leave out: "ما عدا إربد"، "مش كاش"
EXCLUDABLE = {"branch", "employee", "payment", "weekday", "dept", "category", "brand", "city", "customer_city", "customer_type"}
EXCLUDE_METRICS = {"revenue", "invoices", "units", "profit", "discount", "customers", "avg_invoice", "avg_units", "avg_day", "avg_month", "stock"}
SEASONS = {"شتا": (12, "الشتاء"), "ربيع": (3, "الربيع"), "صيف": (6, "الصيف"), "خريف": (9, "الخريف")}
# part of the day -> first hour, hour after the last one
MORNING, AFTERNOON, EVENING = (0, 12), (12, 18), (18, 24)
DAY_PARTS = {"صبح": MORNING, "صباح": MORNING, "صباحا": MORNING, "ظهر": AFTERNOON, "عصر": AFTERNOON, "مسا": EVENING, "مساء": EVENING, "ليل": EVENING, "ليلا": EVENING}
WEEKDAYS = ["الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت"]
ENTITY_FIELDS = ["branch", "employee", "payment", "weekday", "dept", "category", "brand", "city", "customer_city", "customer_type", "customer", "product"]
PREFIXES = ("وال", "بال", "فال", "كال", "هال", "عال", "ولل", "لل", "ال", "وب", "ول", "و", "ف", "ب", "ل")
SUFFIXES = ("يات", "ات", "يه", "ين", "ون", "ه", "ي")

DIM_LABELS = {
    "branch": "الفرع", "dept": "القسم", "category": "التصنيف", "product": "الصنف", "customer": "الزبون",
    "brand": "الماركة", "city": "المدينة", "customer_city": "مدينة الزبون", "month": "الشهر", "day": "اليوم",
    "weekday": "يوم الأسبوع", "hour": "الساعة", "size": "المقاس", "color": "اللون", "customer_type": "نوع الزبون",
    "payment": "طريقة الدفع", "invoice": "رقم الفاتورة", "period": "الفترة",
    "employee": "الموظف",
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
    "avg_day_profit": ("متوسط الربح اليومي", "money"),
    "avg_month_profit": ("متوسط الربح الشهري", "money"),
    "avg_day_units": ("متوسط القطع المباعة يومياً", "count"),
    "avg_month_units": ("متوسط القطع المباعة شهرياً", "count"),
    "avg_day_invoices": ("متوسط عدد الفواتير يومياً", "count"),
    "avg_month_invoices": ("متوسط عدد الفواتير شهرياً", "count"),
    "gross": ("المبيعات قبل الخصم", "money"),
    "avg_units": ("متوسط عدد القطع بالفاتورة", "count"),
    "avg_price": ("متوسط سعر البيع", "money"),
    "discount": ("إجمالي الخصومات", "money"),
    "profit": ("الربح الإجمالي", "money"),
    "margin": ("هامش الربح %", "count"),
    "customers": ("عدد الزبائن", "count"),
    "products": ("عدد الأصناف", "count"),
    "names": ("العدد", "count"),
    "stock": ("المخزون الحالي", "count"),
    "stock_value": ("قيمة المخزون بسعر التكلفة", "money"),
    "stock_value_sale": ("قيمة المخزون بسعر البيع", "money"),
}
COUNT_LABELS = {
    "employee": "عدد الموظفين", "branch": "عدد الفروع", "dept": "عدد الأقسام", "category": "عدد التصنيفات", "brand": "عدد الماركات",
    "size": "عدد المقاسات", "color": "عدد الألوان",
}
MEASURE_ALIASES = {"units": "total_units_sold", "revenue": "total_sales_jod", "invoices": "total_invoices"}
COMPANIONS = {
    "branch": ["revenue", "invoices", "avg_invoice"], "employee": ["revenue", "invoices", "avg_invoice"], "dept": ["revenue", "units", "invoices"],
    "category": ["revenue", "units", "invoices"], "product": ["units", "revenue", "invoices"],
    "brand": ["revenue", "units", "invoices"], "size": ["units", "revenue", "invoices"], "color": ["units", "revenue", "invoices"],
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
    text = re.sub(r"(?<=\d)[,،٬](?=\d{3}(?!\d))", "", text)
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
MISSING_IN_SALES = [  # only for shop data
    ("الفروع", "فرع فروع فروعنا افرع", "branch store city فرع مدينة"),
    ("الأقسام والتصنيفات", "قسم اقسام تصنيف تصنيفات فئه فئات", "category dept department قسم تصنيف فئة"),
    ("طرق الدفع", "كاش فيزا طريقه_دفع طرق_دفع", "payment دفع"),
    ("الماركات", "ماركه ماركات براند", "brand ماركة"),
]
# same shape, but a stored name with the same word wins ("قسم التوصيل")
MISSING_DETAILS = [
    ("الفواتير الملغية", "ملغي ملغيه ملغاه ملغيات الغاء", "cancel status ملغ حالة"),
    ("الدفع المؤجل", "مؤجل مؤجله مؤجلات", "due credit status deferred مؤجل حالة"),
    ("التوصيل", "توصيل دليفري", "delivery shipping توصيل"),
    ("البيع أونلاين", "اونلاين انترنت", "online channel web قناة"),
]
UNPAID_PATTERN = re.compile(r"\b(?:ال)?(?:غير|مش|مو) (?:ال)?مدفوع")
OCCASIONS = set("رمضان عيد اعياد".split())
FUTURE_PATTERN = re.compile(r"(?:ال)?(?:جاي|جايه|قادم|قادمه|مقبل)\b|\bتوقع|\bمتوقع|\bرح (?:ن|ي|ت)(?!خلص)")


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
        self.invoices: Dict[str, Any] = {}  # one row per invoice, when a sheet writes an invoice over several rows
        self.in_units = False  # the sales say how many pieces were sold, and no price: "revenue" is pieces then
        self.promo: Tuple[List[str], List[str]] = ()  # how "on offer" and "not on offer" are written
        if all(t in self.tables for t in ("sales", "sale_items", "products")):
            self._build_relational()
        else:
            self._build_flat()

    def _find_promo(self, table: str, cols: List[str], fields: Dict[str, Tuple[str, str]]) -> None:
        for name in filter(PROMO_COLUMN.search, cols):
            _, rows, _ = self.db.execute_query(f"SELECT DISTINCT {self.q(name)} AS v FROM {self.q(table)}")
            values = {str(r["v"]).strip().lower(): str(r["v"]) for r in rows[:5] if r["v"] is not None and str(r["v"]).strip()}
            yes, no = [v for k, v in values.items() if k in YES], [v for k, v in values.items() if k in NO]
            if yes and len(yes) + len(no) == len(values):
                fields["promo"], self.promo = (f"s.{self.q(name)}", ""), (yes, no or [""])
                return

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
            if self._has("customers", "customer_type"):
                fields["customer_type"] = ("cu.customer_type", "cu")
                self.customers["fields"]["customer_type"] = ("cu.customer_type", "")
            self.customers["key"] = "cu.customer_id"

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
            m["avg_units"] = ("SUM(si.quantity) * 1.0 / NULLIF(COUNT(DISTINCT s.sale_id), 0)", "si")
            m["products"] = ("COUNT(DISTINCT si.product_id)", "si")
            if "customer" in fields:
                m["customers"] = ("COUNT(DISTINCT s.customer_id)", "")
        if self._has("sales", "discount"):
            sale_measures["discount"] = ("SUM(s.discount)", "")
        if net == "net_amount" and self._has("sales", "total_amount"):
            sale_measures["gross"], item_measures["gross"] = ("SUM(s.total_amount)", ""), item_measures["revenue"]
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
            "gross": net == "net_amount" and self._has("sales", "total_amount"),
            "discount": "s.discount" if self._has("sales", "discount") else "", "customer_key": "s.customer_id",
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
            self.stock["measures"]["avg_price"] = ("AVG(p.selling_price)", "")
            if has_inv:
                self.stock["measures"]["stock_value_sale"] = ("COALESCE(SUM(i.quantity * p.selling_price), 0)", "i")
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
                "employee": pick(cols, ("employee_name", "الموظف", "cashier", "البائع", "الكاشير")),
                "size": pick(cols, ("size", "المقاس", "مقاس")),
                "color": pick(cols, ("color", "colour", "اللون", "لون")),
            }
            return {k: (col(alias, v), "") for k, v in found.items() if v and not v.lower().endswith("_id")}

        counts_only = bool(src and not src.get("amt_col") and src.get("date_col") and src.get("qty_col"))
        if src and (src.get("amt_col") or counts_only):
            self.in_units = counts_only
            cols, amt = src["cols"], col("s", src["amt_col"] or src["qty_col"])
            qty = None if counts_only else pick(cols, ("quantity", "الكمية", "qty", "كمية", "عدد_القطع"))
            inv = pick(cols, ("invoice_number", "رقم_الفاتورة", "invoice_id", "order_id", "sale_id", "فاتورة"))
            disc = pick(cols, ("discount", "الخصم", "خصم"))
            # a bare unit price is not a line total
            if not counts_only and any(k in src["amt_col"].lower() for k in ("price", "سعر")):
                amt = f"{amt} * {col('s', qty)}" if qty else ""
            if amt:
                fields = role_fields(cols, "s")
                invoices = f"COUNT(DISTINCT {col('s', inv)})" if inv else "COUNT(*)"
                daily = self.db.is_daily_summary(src["table"])  # one row per day, not per invoice
                if daily:
                    invoices = f"SUM({col('s', 'عدد_الفواتير')})" if "عدد_الفواتير" in cols else ""
                measures = {
                    "revenue": (f"SUM({amt})", ""), "invoices": (invoices, ""),
                    "avg_invoice": (f"SUM({amt}) / NULLIF({invoices}, 0)", ""),
                }
                if counts_only:  # without a number on it, a row is an item of a day and not an invoice
                    measures = {"revenue": measures["revenue"], **({"invoices": measures["invoices"]} if inv else {})}
                if not invoices:
                    measures = {"revenue": measures["revenue"]}
                if qty and invoices:
                    measures["units"] = (f"SUM({col('s', qty)})", "")
                    measures["avg_units"] = (f"SUM({col('s', qty)}) * 1.0 / NULLIF({invoices}, 0)", "")
                unit_cost = pick(cols, ("cost_price", "سعر_التكلفة"))
                if "الربح" in cols:
                    measures["profit"] = (f"SUM({col('s', 'الربح')})", "")
                elif unit_cost and qty:
                    measures["profit"] = (f"SUM({amt} - COALESCE({col('s', unit_cost)}, 0) * {col('s', qty)})", "")
                if disc:
                    measures["discount"] = (f"SUM({col('s', disc)})", "")
                self._find_promo(src["table"], cols, fields)
                if "customer" in fields:
                    measures["customers"] = (f"COUNT(DISTINCT {fields['customer'][0]})", "")
                if "product" in fields:
                    measures["products"] = (f"COUNT(DISTINCT {fields['product'][0]})", "")
                self.sales = {
                    "base": f"{self.q(src['table'])} s", "joins": {}, "fields": fields,
                    "date": col("s", src["date_col"]) if src.get("date_col") else "",
                    "sale_measures": measures, "item_measures": measures, "item_aliases": set(),
                    "invoice": col("s", inv) if inv and not counts_only else "", "net": amt, "daily": daily, "gross_note": False,
                    "discount": "", "customer_key": fields.get("customer", ("",))[0],
                }

        for table in self.db.analysis_tables():
            cols = self._cols.get(table, [])
            if (src and table == src["table"]) or self.db.is_movement_table(table):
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
                self.stock["measures"]["avg_price"] = (f"AVG({col('i', price)})", "")
                if qty:
                    self.stock["measures"]["stock_value_sale"] = (f"SUM({col('i', qty)} * {col('i', price)})", "")
            if cost:
                self.stock["cost"] = col("i", cost)
            if self.sales:
                if "product" in self.sales["fields"]:
                    self.sales["sold_key"] = (self.sales["fields"]["product"][0], name)
                s_code = pick(src["cols"], ("product_code", "كود_القطعة", "item_code", "sku", "كود"))
                i_code = pick(cols, ("product_code", "كود_القطعة", "item_code", "sku", "كود"))
                if not (s_code and i_code) and "product" in self.sales["fields"]:
                    # no shared code: the item name links the sale to its cost
                    s_code, i_code = (f[2:].strip('[]`"') for f in (self.sales["fields"]["product"][0], name))
                units = self.sales["sale_measures"].get("units")
                # size and colour are often kept only in the item list: bring them to the sales by item code
                extra = [f for f in ("size", "color") if f in fields and f not in self.sales["fields"]]
                if extra and s_code and i_code:
                    picked = ", ".join(f"MAX({fields[f][0]}) AS item_{f}" for f in extra)
                    self.sales["joins"]["a"] = (
                        f"LEFT JOIN (SELECT {col('i', i_code)} AS code, {picked} FROM {self.q(table)} i "
                        f"GROUP BY {col('i', i_code)}) a ON a.code = {col('s', s_code)}", [])
                    self.sales["fields"].update({f: (f"a.item_{f}", "a") for f in extra})
                if cost and s_code and i_code and units and "profit" not in self.sales["sale_measures"]:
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

    def group_invoice_rows(self):
        """Invoice values and limits must look at the whole invoice, not at one of its rows."""
        sales = self.sales
        if sales.get("joins", {}).get("si") or not sales.get("invoice"):
            return
        _, rows, err = self.db.execute_query(f"SELECT COUNT(*) AS n, COUNT(DISTINCT {sales['invoice']}) AS d FROM {sales['base']} WHERE {sales['invoice']} IS NOT NULL")
        if err or not rows or rows[0]["n"] == rows[0]["d"]:
            return
        kept = {f: v for f, v in sales["fields"].items() if f in ("branch", "customer", "payment", "city", "employee") and not v[1]}
        cols = {sales["date"], *(v[0] for v in kept.values())} - {sales["invoice"]}
        picked = ", ".join(f"MAX({c}) AS {c[2:]}" for c in sorted(cols))
        total = self.q("invoice_total")
        base = (f"(SELECT {sales['invoice']} AS {sales['invoice'][2:]}, {picked}, SUM({sales['net']}) AS {total} FROM {sales['base']} "
                f"WHERE {sales['invoice']} IS NOT NULL GROUP BY {sales['invoice']}) s")
        kept.update({f: sales["fields"][f] for f in ("weekday", "hour") if f in sales["fields"]})
        self.invoices = {**sales, "base": base, "joins": {}, "fields": kept, "net": f"s.{total}",
                         "sale_measures": {"invoices": ("COUNT(*)", ""), "revenue": (f"SUM(s.{total})", "")}}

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
        self._min_date: Optional[date] = None
        self._loaded_at = 0.0

    # -------------------------------------------------------------- cached facts about the data
    def _load(self) -> Optional[_Source]:
        key = (id(self.db.engine), self.db.data_version)
        if self._source is None or key != self._source_key or (not self.db.imported_tables and time.time() - self._loaded_at > 300):
            self._source, self._source_key, self._loaded_at = _Source(self.db), key, time.time()
            self._values, self._max_date, self._min_date = {}, None, None
            self._wide: Dict[str, Dict[str, Any]] = {}  # fields with more names than can be kept in memory
            self._every_name: Dict[str, Optional[List[str]]] = {}  # all names of a wide field, read once
            if self._source.sales.get("date"):
                d = self._source.sales["date"]
                _, rows, err = self.db.execute_query(f"SELECT MAX({d}) AS mx, MIN({d}) AS mn FROM {self._source.sales['base']}")
                if not err and rows:
                    self._max_date, self._min_date = _parse_iso(rows[0]["mx"]), _parse_iso(rows[0]["mn"])
                    if self._max_date:
                        self._source.add_time_fields(rows[0]["mx"])
                        self._source.group_invoice_rows()
        return self._source

    def own_tables(self) -> Set[str]:
        """Sales and stock tables, which only this engine may answer from: it knows what net sales and profit mean."""
        src = self._load()
        if not src.sales:
            return set()
        kinds = {t["name"]: t["kind"] for t in self.db.imported_tables}
        return {name for name, kind in kinds.items() if kind in ("sales", "daily", "items")} if kinds else set(src.tables.values())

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
                _, rows, err = self.db.execute_query(format_limit_query(sql, MAX_NAMES, src.dialect))
                if not err:
                    if len(rows) >= MAX_NAMES:
                        self._wide[field] = fact
                    seen = {v for v, _ in found}
                    for r in rows:
                        v = str(r["v"])
                        if v.strip() and v not in seen:
                            found.append((v, [_variants(t) for t in _tokens(v)]))
                if fact is src.customers or fact is src.stock:
                    break
            self._values[field] = found
        return self._values[field]

    def _look_up_names(self, prompt: str) -> None:
        """With very many items only the names that hold a word of the question are brought, from all of them."""
        src = self._load()
        for field in ("product", "customer"):
            if any(f and field in f["fields"] for f in (src.customers, src.stock, src.sales)):
                self._field_values(field)
        if not self._wide:
            return
        known = STOPWORDS | set(METRIC_WORDS) | set(DIM_NOUNS) | COUNT_WORDS | HIGH_WORDS | LOW_WORDS | GROUP_WORDS | COMPARE_WORDS | USAGE_WORDS | set(TREND_WORDS) | EXTRA_KNOWN
        words = list(dict.fromkeys(w for w in _tokens(prompt) if len(w) > 2 and not set(_forms(w)) & known))[:8]
        for field, fact in self._wide.items():
            expr, alias = fact["fields"][field]
            self._values[field] = []
            if not words:
                continue
            every = self._every_names(field, fact, expr, alias)
            if every is not None:
                self._values[field] = self._matching(every, words)
                continue
            # the letters that people write in two ways match any letter: "فستان" and "فُستان", "مكيفة" and "مكيفه"
            has = " + ".join(f"(CASE WHEN {' OR '.join(f'{expr} LIKE {src.literal(chr(37) + re.sub(chr(91) + 'اأإآهةيىئوؤ' + chr(93), '_', form) + chr(37))}' for form in sorted(_variants(w)) if len(form) > 2) or '1=0'} THEN 1 ELSE 0 END)" for w in words)
            sql = f"SELECT v, hits FROM (SELECT DISTINCT {expr} AS v, {has} AS hits FROM {fact['base']}{self._joins(fact, {alias} - {''})} WHERE {expr} IS NOT NULL) x WHERE hits > 0 ORDER BY hits DESC"
            _, rows, err = self.db.execute_query(format_limit_query(sql, MAX_NAMES, src.dialect))
            if err:
                continue
            if len(rows) >= MAX_NAMES:  # too many to bring: keep the best matches, and only when all of them are here
                least = rows[-1]["hits"]
                rows = [r for r in rows if r["hits"] > least]
            self._values[field] = [(str(r["v"]), [_variants(t) for t in _tokens(str(r["v"]))]) for r in rows if str(r["v"]).strip()]
        self._values.pop("full names", None)

    def _every_names(self, field: str, fact: Dict[str, Any], expr: str, alias: str) -> Optional[List[str]]:
        """Every name of a field with too many to keep matched, read once: thousands of customers are written on millions
        of sales rows, and looking through those rows for the words of each question took a second or two every time"""
        if field not in self._every_name:
            sql = f"SELECT DISTINCT {expr} AS v FROM {fact['base']}{self._joins(fact, {alias} - {''})} WHERE {expr} IS NOT NULL"
            _, rows, err = self.db.execute_query(format_limit_query(sql, MOST_KEPT_NAMES + 1, self._source.dialect))
            self._every_name[field] = None if err or len(rows) > MOST_KEPT_NAMES else [str(r["v"]) for r in rows if str(r["v"]).strip()]
        return self._every_name[field]

    @staticmethod
    def _matching(every: List[str], words: List[str]) -> List[Tuple[str, List[Set[str]]]]:
        """The names that hold the most words of the question, as the database would find them with LIKE"""
        patterns = []
        for w in words:
            forms = [f for f in sorted(_variants(w)) if len(f) > 2]
            if forms:
                patterns.append(re.compile("|".join(_EITHER_LETTER.sub(".", re.escape(f)) for f in forms), re.I))
        hits = [(name, sum(1 for p in patterns if p.search(name))) for name in every]
        found = sorted((h for h in hits if h[1] > 0), key=lambda h: -h[1])[:MAX_NAMES]
        if len(found) >= MAX_NAMES:  # too many: keep the best matches, and only when all of them are here
            least = found[-1][1]
            found = [h for h in found if h[1] > least]
        return [(name, [_variants(t) for t in _tokens(name)]) for name, _ in found]

    def names(self, field: str) -> List[str]:
        """The different products, categories or branches of the store."""
        self._load()
        return [value for value, _ in self._field_values(field)]

    def _shared_names(self) -> Set[str]:
        """Customer names that belong to more than one customer."""
        if "shared" not in self._values:
            who, found = self._source.customers, set()
            if who.get("key"):
                name = who["fields"]["customer"][0]
                _, rows, err = self.db.execute_query(f"SELECT {name} AS v FROM {who['base']} GROUP BY {name} HAVING COUNT(*) > 1")
                found = set() if err else {str(r["v"]) for r in rows}
            self._values["shared"] = found
        return self._values["shared"]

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

    def _unknown_number(self, text: str) -> Optional[Tuple[str, str, List[str]]]:
        """"فرع 3" where no branch is called 3. Otherwise the 3 is found in the name of some item and its sales are shown."""
        for m in re.finditer(r"\b(\w+)(?: رقم)? (\d+)\b(?! (?:من|ايام|يوم|اصناف|منتجات|مرات))", text):
            noun = next((f for f in _forms(m[1]) if f in DIM_NOUNS and not DIM_NOUNS[f][1] and DIM_NOUNS[f][0] in ("branch", "customer", "employee", "dept", "category")), "")
            names = self._field_values(DIM_NOUNS[noun][0]) if noun else []
            if noun and not any(m[2] in vt for _, vts in names for vt in vts) and DIM_NOUNS[noun][0] not in self._wide:  # of very many names only some are read
                return noun, m[2], [v for v, _ in names]
        return None

    def no_such_number(self, prompt: str) -> str:
        from backend.ai.english import question_to_arabic
        try:
            self._load()
            unknown = self._unknown_number(" ".join(_tokens(prompt if re.search(r"[\u0600-\u06ff]", prompt) else question_to_arabic(prompt))))
        except Exception:
            return ""
        return f"ما لقيت {unknown[0]} {unknown[1]} ببياناتك. الموجود عندك مثلاً: {'، '.join(unknown[2][:5])}." if unknown and unknown[2] else ""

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
        if unknown := self.no_such_number(prompt):
            return unknown
        asked = {f for w in text.split() for f in _lex(w)}
        for label, words, evidence in MISSING_CONCEPTS + (MISSING_IN_SALES if src.sales else []):
            if asked & set(words.split()) and not any(normalize_arabic(e) in names for e in evidence.split()):
                return f"بياناتك المتصلة ما فيها معلومات عن {label}، فما بقدر أجاوب على هذا السؤال منها."
        for label, words, evidence in MISSING_DETAILS:
            hits = [w for w in text.split() if set(_lex(w)) & set(words.split()) and self._match_entities([w], set()) is None]
            if hits and not any(normalize_arabic(e) in names for e in evidence.split()):
                return f"بياناتك المتصلة ما فيها معلومات عن {label}، فما بقدر أجاوب على هذا السؤال منها."
        if UNPAID_PATTERN.search(text) and not any(normalize_arabic(e) in names for e in ("status", "due", "paid", "حالة", "مدفوع")):
            return "بياناتك المتصلة ما فيها معلومات عن الفواتير غير المدفوعة، فما بقدر أجاوب على هذا السؤال منها."
        if any(set(_lex(w)) & OCCASIONS and self._match_entities([w], set()) is None for w in text.split()):
            example = f"، مثل: كم مبيعاتنا من {self._max_date - timedelta(days=9)} إلى {self._max_date}" if self._max_date else ""
            return f"ما بعرف تواريخ المناسبات. اكتب الفترة بالتاريخ{example}."
        if src.sales.get("date") and "hour" not in src.sales["fields"] and re.search(
                r"\bساعه\b|\b(?:ال|ب|بال|عال)(?:صبح|مسا|مساء|ليل|ظهر|عصر)(?!\w)", text):
            return "بياناتك فيها تاريخ البيع بدون الساعة، فما بقدر أفصل الصبح عن المسا."
        if src.in_units:
            asks = {METRIC_WORDS.get(f) for f in asked}
            if asks & {"profit", "discount", "price"} or asked & {"ايراد", "ايرادات", "دخل", "مصاري", "دينار", "دنانير"}:
                return "بياناتك فيها عدد القطع المباعة بس، بدون أسعار، فما بقدر أحسب مبالغ أو أرباح. ضيف عمود السعر حتى أقدر."
            if "invoice" in asks and "invoices" not in src.sales["sale_measures"]:
                return "بياناتك المتصلة ما فيها معلومات عن رقم الفاتورة، فما بقدر أجاوب على هذا السؤال منها."
        about_sales = {METRIC_WORDS.get(f) for f in asked} & {"revenue", "sold", "bought", "invoice", "profit", "discount"}
        if self.db.is_sales_only() and ({METRIC_WORDS.get(f) for f in asked} & {"stock"} or asked & {"نواقص", "ناقص", "جرد"}):
            return "البيانات اللي ربطتها فيها مبيعات بس، وما لقيت فيها كميات المخزون. ضيف إلها جدول أو صفحة للأصناف وكمياتها حتى أقدر أجاوب."
        if {METRIC_WORDS.get(f) for f in asked} & {"profit"} and src.sales and "profit" not in src.sales["sale_measures"]:
            return "بياناتك ما فيها سعر التكلفة لكل صنف، فما بقدر أحسب الربح. ضيف عمود سعر التكلفة (بصفحة الأصناف أو المبيعات)."
        if about_sales and not src.sales:
            if self.db.is_shop_stock():
                return "البيانات اللي ربطتها فيها مخزون بس، وما لقيت فيها حركة مبيعات. اربط بيانات المبيعات (تاريخ وكمية أو مبلغ) حتى أقدر أجاوب."
        elif about_sales and src.sales.get("daily"):
            return "البيانات اللي ربطتها ملخص يومي: فيها مجموع كل يوم، وما فيها تفاصيل الأصناف أو الزبائن."
        elif about_sales and "product" not in src.sales["fields"] and any(DIM_NOUNS.get(f, ("",))[0] == "product" for f in asked):
            return "جدول المبيعات اللي ربطته ما فيه أسماء الأصناف، فما بقدر أعرف شو انباع."
        elif about_sales and not src.in_units and "units" not in src.sales["sale_measures"] and any(METRIC_WORDS.get(f) == "unit" for f in asked):
            return "جدول المبيعات اللي ربطته ما فيه عمود كمية، فما بقدر أعد القطع."
        return self._unknown_name_note(text)

    def unknown_words(self, prompt: str) -> List[str]:
        """Words that are not vocabulary, a column name or a stored value, so an answer may have skipped them."""
        try:
            src = self._load()
            text = self._take_periods(" ".join(_tokens(prompt)))[0]
        except Exception:
            return []
        known = (STOPWORDS | set(METRIC_WORDS) | set(DIM_NOUNS) | COUNT_WORDS | HIGH_WORDS | LOW_WORDS | GROUP_WORDS | COMPARE_WORDS
                 | USAGE_WORDS | set(TREND_WORDS) | set(ATTRIBUTES) | set(DAY_PARTS) | EXTRA_KNOWN)
        names = {f for t, cols in src._cols.items() for n in [t, *cols] for w in re.split(r"[_\s]+", normalize_arabic(n)) for f in _forms(w)}
        return [w for w in text.split() if len(w) > 2 and not w.isdigit() and not set(_lex(w)) & (known | names)
                and self._match_entities([w], set()) is None]

    def _never_written(self, sql: str, column: str, literal: str) -> str:
        """The model asks for "yes" in a column that holds True and False."""
        src = self._source
        table = next((t for t in self.db.imported_tables if t["name"] in sql for c in src._cols.get(t["name"], []) if c.lower() == column.lower()), None)
        if not table or re.fullmatch(r"[\d\-:%.\s]+", literal):
            return ""
        _, rows, error = self.db.execute_query(f"SELECT DISTINCT {src.q(column)} AS v FROM {src.q(table['name'])} WHERE {src.q(column)} IS NOT NULL LIMIT 13", seconds=20)
        values = [str(r["v"]) for r in rows or []]
        if error or not values or len(values) > 12 or any(literal.strip("%").lower() in v.lower() for v in values):
            return ""
        return f"The column {column} never holds '{literal}'. Its values are: {', '.join(values)}."

    def model_sql_problem(self, sql: str, prompt: str, asked: str) -> str:
        """Why the model's query cannot be trusted for this question, or an empty string."""
        if not self.literals_match(sql, asked):
            return "The query filters on a name the question never mentioned."
        src = self._source
        text = " ".join(_tokens(prompt))
        fields = {}
        for fact in (src.sales, src.stock, src.customers):
            for field, (expr, _) in (fact.get("fields") or {}).items():
                if re.fullmatch(r"\w+\.\W?[\w ]+\W?", expr) and field in ENTITY_FIELDS:
                    fields.setdefault(re.sub(r"\W", "", expr.partition(".")[2]).lower(), field)
        for column, literal in re.findall(r"(\w+)[\]\"`]?\s*(?:NOT\s+)?(?:LIKE|=|<>|!=)\s*N?'([^']*)'", sql, re.I):
            field, wanted = fields.get(column.lower()), normalize_arabic(literal.replace("%", " ")).strip()
            if not field and wanted and self.db.imported_tables and (hint := self._never_written(sql, column, literal)):
                return hint
            if field and wanted and not any(wanted in normalize_arabic(v) for v, _ in self._field_values(field)):
                return f"No stored {column} contains '{literal}', so this filter means nothing. Use the exact stored values."
        has_cost = any(re.search(r"cost|تكلف", c, re.I) for cols in src._cols.values() for c in cols)
        if has_cost and any(METRIC_WORDS.get(f) == "profit" for w in text.split() for f in _lex(w)) and not re.search(r"cost|تكلف|profit\b.*\bfrom|هامش", sql, re.I):
            return "Profit is sales minus cost: the query must use the cost column of the products."
        if re.match(r"(?:كم|قديش|اديش) (?:كانت )?(?:ال)?مبيعات", text) and re.search(r"\bCOUNT\(", sql, re.I) and not re.search(r"\bSUM\(", sql, re.I):
            return "The question asks for the sales amount, so use SUM of the sales value, not COUNT."
        if not re.search(r"\bWHERE\b|\bHAVING\b", sql, re.I) and self.unknown_words(prompt):
            return f"The query ignores this part of the question: {' '.join(self.unknown_words(prompt))}."
        return ""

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
            has_sales, stock = bool(self._load().sales.get("date")), self._source.stock
        except Exception:
            return []
        wanted = {
            "revenue": (currency, "icon-revenue"), "invoices": ("فاتورة", "icon-invoices"), "units": ("قطعة", "icon-stock"),
            "avg_invoice": (currency, "icon-chart"), "avg_day": (currency, "icon-chart"), "avg_month": (currency, "icon-chart"),
            "stock": ("قطعة", "icon-stock"), "products": ("صنف", "icon-stock"), "stock_value": (currency, "icon-revenue"),
            "stock_value_sale": (currency, "icon-revenue"),
        }
        if self._source.in_units:
            wanted.update({m: ("قطعة", wanted[m][1]) for m in ("revenue", "avg_day", "avg_month")})
        counted = "stock" in stock.get("measures", {})
        if has_sales and self._source.in_units and not counted:
            names = [m for m in ("revenue", "products", "avg_day", "avg_month") if m != "products" or m in self._source.sales["sale_measures"]]
        elif has_sales and counted:
            names = ["revenue", "invoices", "stock"]
        elif has_sales:
            names = [m for m in ("revenue", "invoices", "units", "avg_invoice", "avg_day", "avg_month")
                     if m.startswith("avg_d") or m.startswith("avg_m") or m in self._source.sales["sale_measures"]][:4]
        elif counted and self.db.is_shop_stock():
            names = ["stock", "products", *[m for m in ("stock_value", "stock_value_sale") if m in stock["measures"]][:1]]
        else:
            return []
        cards = []
        for metric in names:
            unit, icon = wanted[metric]
            spec = {"metric": metric, "sort": metric, "dim": "", "filters": {}, "periods": [], "ranked": False, "low": False,
                    "top_n": 0, "trend": 0, "from_sales": has_sales and metric != "stock"}
            plan = self._compile(spec)
            if not plan:
                return []
            cards.append({"title": self._measure_label(metric, False), "sql": plan["sql"], "unit": unit, "icon": icon})
        if counted:
            cards.append({"title": "بنود وصلت حد النواقص", "sql": f"SELECT {len(self.db.check_low_stock())}", "unit": "بند", "icon": "icon-alert"})
        return cards

    def example_questions(self) -> List[str]:
        """Questions this data can really answer."""
        try:
            sales, stock = self._load().sales, self._source.stock
        except Exception:
            return []
        fields, out = sales.get("fields", {}), []
        if sales.get("date"):
            out += ["كم مبيعات آخر 7 أيام؟", "قارن مبيعات هذا الشهر بالشهر السابق"]
            out += ["مبيعات كل فرع"] if "branch" in fields else ["مبيعات كل قسم"] if {"dept", "category"} & set(fields) else []
            out += ["شو أكثر صنف مبيعاً؟"] if "product" in fields else ["أعلى فاتورة عنا"] if sales.get("invoice") else []
        if "stock" in stock.get("measures", {}):
            out += ["كشف النواقص", "تقرير جرد شامل"]
        if sales.get("date"):
            out.insert(4, "شو بتنصحني؟")
        return out[:6]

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

        def after(a: Optional[date], word: str, skip: int = 1) -> Optional[_Period]:
            a = a and a + timedelta(days=skip)
            return _Period(a, tomorrow, "الفترة") if a and a < tomorrow else None

        def before(b: Optional[date]) -> Optional[_Period]:
            return _Period(self._min_date, b, "الفترة") if b and self._min_date and self._min_date < b else None

        pre = r"(?:و|ب|ل)?"
        take(rf"(?:من |بين )?{iso} (?:الي|لـ|ل|حتي|و) ?{iso}", date_range)
        take(rf"(?:من )?بعد (?:تاريخ |يوم )?{iso}", lambda m: after(full_date(m.groups()), "بعد"))
        take(rf"قبل (?:تاريخ |يوم )?{iso}", lambda m: before(full_date(m.groups())))
        take(rf"(?:من|منذ) (?:تاريخ |يوم )?{iso}", lambda m: after(full_date(m.groups()), "من", 0))
        take(rf"(?:ب?تاريخ |يوم )?{iso}", one_date)

        # ranges built on months, read before the plain "شهر 5" below
        names = "|".join(sorted(MONTH_NAMES, key=len, reverse=True))
        one_month = rf"(?:(?:ال)?شهر (\d{{1,2}}|{'|'.join(sorted(NUMBER_WORDS, key=len, reverse=True))})|(?:شهر )?({names}))"
        till_month = rf"(?:(?:شهر )?(\d{{1,2}})|(?:شهر )?({names}))(?: (?:سنه )?(20\d\d))?"
        month_of = lambda n, name, y=None: month(to_int(n) if n else MONTH_NAMES[name], int(y) if y else None)  # noqa: E731
        this = month(ref.month, ref.year)

        def month_span(m):
            first, last = month_of(m[1], m[2], m[5]), month_of(m[3], m[4], m[5])
            if not first or not last:
                return None
            if first["start"] > last["start"]:
                first = month(first["start"].month, first["start"].year - 1)
            return _Period(first["start"], last["end"], f"{first['label']} إلى {last['label']}")

        def part_of_month(m):
            whole = this.previous() if m[6] else this if m[7] else month_of(m[4], m[5])
            days = {"اسبوع": 7, "اسبوعين": 14}.get(m[2]) or to_int(m[3])
            if not whole or not 1 <= days <= 28:
                return None
            start, end = whole["start"], min(whole["end"], tomorrow)
            start, end = (start, start + timedelta(days=days)) if m[1] == "اول" else (end - timedelta(days=days), end)
            return _Period(start, end, f"{'أول' if m[1] == 'اول' else 'آخر'} {days} {'أيام' if days <= 10 else 'يوم'} من {whole['label']}")

        def half_month(m):
            whole = this.previous() if m[4] else this if m[5] else month_of(m[2], m[3])
            if not whole:
                return None
            middle = whole["start"] + timedelta(days=15)
            return _Period(*((whole["start"], middle) if m[1] == "اول" else (middle, whole["end"])), f"النصف {'الأول' if m[1] == 'اول' else 'الثاني'} من {whole['label']}")

        def part_of_year(m, months: int, word: str):
            part = PARTS.get(m[1]) or int(m[1])
            first = (part - 1) * months + 1
            y = int(m[2]) if m[2] else ref.year - 1 if m[3] or first > ref.month else ref.year
            return _Period(date(y, first, 1), _month_range(y, first + months - 1)[1], f"{word} {part} من سنة {y}")

        # "بين شهر 5 وشهر 7" is a range, but "الفرق بين شهر 5 وشهر 7" puts two months side by side
        if not any(f in COMPARE_WORDS or f in TREND_WORDS for w in text.split() for f in _forms(w)):
            text = re.sub(r"\bمن اول (?=شهر \d)", "من ", re.sub(r"\b(الي |حتي |ل)(?:اخر|نهايه) (?=شهر \d)", r"\1", text))
            take(rf"من {one_month} (?:(?:الي|لحد|حتي) |ل ?){till_month}", month_span)
            take(rf"بين {one_month} (?:(?:الي|لحد|حتي) |ل ?|و ?){till_month}", month_span)
        past_month = r"(?:ال)?شهر (?:الماضي|الفائت|الفايت|السابق|(?:لي|الي|اللي) (?:فات|مضي|راح))"
        take(rf"{pre}(?:ال)?نصف? (?:ال)?(اول|ثاني|اخير) (?:من |ب|ل)?(?:{one_month}|({past_month})|(هالشهر|هذا الشهر|هاد الشهر|الشهر))", half_month)
        take(rf"{pre}(اول|اخر) (?:(اسبوع|اسبوعين)|{num} (?:يوم|ايام)) (?:من |في |ب|ل)?(?:{one_month}|({past_month})|(هالشهر|هذا الشهر|هاد الشهر|الشهر))", part_of_month)
        of_year = r"(?: (?:من |ب|ل)?(?:السنه|سنه|هالسنه|العام|عام))?(?: (20\d\d)| (الماضيه|الماضي|السابقه|(?:لي|الي|اللي) فاتت))?"
        take(rf"{pre}(?:ال)?ربع (?:ال)?(اول|ثاني|ثالث|رابع|[1-4]){of_year}", lambda m: part_of_year(m, 3, "الربع"))
        take(rf"{pre}(?:ال)?نصف? (?:ال)?(اول|ثاني|[12]){of_year}", lambda m: part_of_year(m, 6, "النصف"))
        take(r"من (?:بدايه|اول) (?:ال|هال)?(?:سنه|عام)", lambda m: _Period(date(ref.year, 1, 1), tomorrow, f"سنة {ref.year} حتى آخر تاريخ"))
        take(r"من (?:بدايه|اول) (?:ال|هال)?شهر", lambda m: this)

        def season(m):
            first, label = SEASONS[m[1]]
            y = ref.year if first <= ref.month else ref.year - 1
            return _Period(date(y, first, 1), _month_range(y + (first == 12), (first + 1) % 12 + 1)[1], label)

        take(r"(?:خلال |في |ب)(?:فصل )?(?:ال)?(شتا|ربيع|صيف|خريف)ء?", season)
        take(rf"(?:من )?بعد {one_month}", lambda m: after((month_of(m[1], m[2]) or {}).get("end"), "من", 0))
        take(rf"قبل {one_month}", lambda m: before((month_of(m[1], m[2]) or {}).get("start")))
        take(rf"(?:منذ {one_month}|من {one_month} (?:لليوم|للان|لهلق|لهلا|لحد (?:اليوم|الان|هلق|هلا)|وطالع))",
             lambda m: after((month_of(m[1] or m[3], m[2] or m[4]) or {}).get("start"), "من", 0))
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
        take(rf"{pre}(?:ال)?شهر {past}", lambda m: this.previous())
        take(rf"{pre}(?:ال)?اسبوع {past}", lambda m: last_days(7, "").previous() and _Period(
            tomorrow - timedelta(days=14), tomorrow - timedelta(days=7), "الأسبوع السابق"))
        take(rf"{pre}(?:ال)?(?:سنه|عام) {past}", lambda m: _Period(date(ref.year - 1, 1, 1), date(ref.year, 1, 1), f"سنة {ref.year - 1}"))
        here = r"(?:هذا|هاد|هادا|هاذا|هذه|هاي)"
        take(rf"(?:{pre}{here} (?:ال)?شهر|{pre}هالشهر|{pre}الشهر (?:الحالي|هذا|هاد))", lambda m: this)
        take(rf"(?:{pre}{here} (?:ال)?اسبوع|{pre}هالاسبوع|{pre}الاسبوع (?:الحالي|هذا|هاد))", lambda m: last_days(7, "آخر 7 أيام"))
        take(rf"(?:{pre}{here} (?:ال)?(?:سنه|عام)|{pre}هالسنه|{pre}السنه (?:الحاليه|هاي|هذه)|{pre}العام الحالي)",
             lambda m: _Period(date(ref.year, 1, 1), tomorrow, f"سنة {ref.year} حتى آخر تاريخ"))
        year = r"(?: (?:سنه |عام |ل?سنه )?(20\d\d))?"
        take(rf"{pre}(?:ال)?(?:شهر|شهور|شهري|شهرين) {num}{year}",
             lambda m: month(to_int(m[1]), int(m[2]) if m[2] else None))
        take(rf"{pre}(?:شهر )?(?:كانون الثاني|كانون ثاني){year}", lambda m: month(1, int(m[1]) if m[1] else None))
        take(rf"{pre}(?:شهر )?(?:كانون الاول|كانون اول){year}", lambda m: month(12, int(m[1]) if m[1] else None))
        take(rf"{pre}(?:شهر )?(?:تشرين الثاني|تشرين ثاني){year}", lambda m: month(11, int(m[1]) if m[1] else None))
        take(rf"{pre}(?:شهر )?(?:تشرين الاول|تشرين اول){year}", lambda m: month(10, int(m[1]) if m[1] else None))
        take(rf"{pre}(?:شهر )?({names}){year}", lambda m: month(MONTH_NAMES[m[1]], int(m[2]) if m[2] else None))
        take(rf"{pre}(?:ال)?(?:سنه|عام) (20\d\d)", lambda m: _Period(date(int(m[1]), 1, 1), date(int(m[1]) + 1, 1, 1), f"سنة {m[1]}"))
        take(r"(20\d\d)", lambda m: _Period(date(int(m[1]), 1, 1), date(int(m[1]) + 1, 1, 1), f"سنة {m[1]}")
             if ref.year - 10 < int(m[1]) <= ref.year and (not found or len(found) == 1 and found[0][1]["label"].startswith("سنة") and found[0][1]["label"] != f"سنة {m[1]}") else None)
        if found:
            # "شهر 5 و 6": a bare number right after a month is another month
            take(r"(?:و|مع|ل) ?(\d{1,2})", lambda m: month(int(m[1])) if any(len(p["key"]) == 7 for _, p in found) else None)
        periods = [p for _, p in found]
        if len(periods) == 2 and not any(f in COMPARE_WORDS for w in text.split() for f in _forms(w)):
            # "بالصيف، شهر 7": the second period only narrows the first
            a, b = sorted(periods, key=lambda p: p["end"] - p["start"])
            if b["start"] <= a["start"] and a["end"] <= b["end"]:
                periods = [a]
        return text, sorted(periods, key=lambda p: (p["start"], p["end"]))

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

    def _take_full_name(self, toks: List[str]) -> Tuple[List[str], str]:
        """An item written with its whole name: "4-5" and "PCIe 4.0" in it are neither limits nor dates."""
        if len(toks) < 4:
            return toks, ""
        if "full names" not in self._values:
            names: Dict[str, List[str]] = {}
            for value, _ in self._field_values("product"):
                names.setdefault(" ".join(_tokens(value)), []).append(value)
            self._values["full names"] = sorted(((n, v[0]) for n, v in names.items() if len(v) == 1 and n.count(" ") >= 2), key=lambda x: -len(x[0]))
        text = f" {' '.join(toks)} "
        for name, value in self._values["full names"]:
            if f" {name} " in text:
                return text.replace(f" {name} ", " ", 1).split(), value
        return toks, ""

    def parse(self, prompt: str, last: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        if not self._load() or not (self._source.sales or self._source.stock):
            return None
        toks, item = self._take_full_name(_tokens(prompt))
        if not toks or len(toks) > 22:
            return None
        text = " ".join(toks)
        text = re.sub(r"\b(\d+) (?:الاف|الف)\b", lambda m: m[1] + "000", text)
        if any(f in TREND_WORDS for w in toks for f in _forms(w)):  # "بالفترة الأخيرة مقارنة بالسابقة" is what a change means anyway
            text = re.sub(r"(?:\b(?:في|خلال) )?\b(?:ب|هال)?(?:ال)?(?:فتره|مده) (?:ال)?(?:اخيره|حاليه)\b", " ", text)
            text = re.sub(r"\b(?:مقارنه |مقابل |عن |من |مع )?(?:ب)?(?:(?:ال)?(?:فتره|مده) )?(?:ال)?(?:سابقه|قبلها)\b(?<!السنه السابقه)", " ", text)
            text = re.sub(r"\s+", " ", text).strip()
        text = re.sub(rf"\b(من|فوق|تحت) (?:ال)?({'|'.join(ROUND_NUMBERS)})\b", lambda m: f"{m[1]} {ROUND_NUMBERS[m[2]]}", text)
        text = re.sub(r"\b(من|فوق|تحت) (قطع|حب|صنف|منتج)(?:تين|ين)\b", lambda m: f"{m[1]} 2 {m[2]}{'ه' if m[2] in ('قطع', 'حب') else ''}", text)
        text = re.sub(r"\b(ال)?تا(ني|لت)\b", lambda m: (m[1] or "") + ("ثاني" if m[2] == "ني" else "ثالث"), text)
        text = re.sub(r"\b(?:ال)?فروع (?:ال)?(?:ثانيه|تانيه|باقيه|اخري) (?=غير|ما عدا|عدا|الا|بدون)", "الفروع ", text)
        text = re.sub(r"\b(?:كم |قديش )?(?:شو )?[بي]+[تي]?شكل\w* ", "كم نسبه ", text)
        if re.search(r"\b(?:ب?ال)?عاده\b", text) and re.search(r"\b(?:ب|ال|بال)?(?:يوم|ايام)\b", text) and not re.search(r"متوسط|معدل", text):
            counted_noun = re.sub(r"\bكم (?=فاتوره|قطعه|حبه)", "عدد ", re.sub(r"\b(?:ب?ال)?عاده\b", " ", text))
            text = f"متوسط {counted_noun} يوميه"  # "كم فاتورة بيوم الخميس عادة" is the average Thursday
        text = re.sub(r"\bكم واحد (?=\w*شتر)", "كم زبون ", text)
        threshold = having = lines = limit = None
        discounted = ""
        m = re.search(r"(?<!كانون )(?<!تشرين )(?<!الربع )(?<!النصف )\b(?:ال)?(ثاني|ثالث|رابع|خامس) (?=(?:" + "|".join(HIGH_WORDS | LOW_WORDS | {"اغلي", "ارخص"}) + r")\b)", text)
        nth = ORDINALS[m[1]] if m else 0
        if m:
            text = text[: m.start()] + text[m.end():]
        if re.search(r"فاتور|فواتير", text):
            m = re.search(r"\b(?:(?:ما|مش|بدون|بلا|من غير) (?:(?:عليها|عليهم|فيها|فيهم|الها|الهم) )?|(عليها|عليهم|فيها|فيهم|مع) )(?:اي )?(?:ال)?خصم\b(?! ب?(?:اكثر من|اكبر من|اعلي من|اقل من|فوق|تحت)\b)", text)
            if m:
                discounted = "> 0" if m[1] else "= 0"
                text = text[: m.start()] + " " + text[m.end():]
        absent = re.search(r"\b(?:ما|لم|مش) (?:رجع\w* )?[بي]?ا?شتر\w*(?: (?:ولا مره|ابدا|اشي|شي))?", text)
        if absent:
            if "رجع" in absent[0]:
                return None  # "ما رجع اشترى" means bought once, not never
            text = text[: absent.start()] + " اشتري " + text[absent.end():]
        text = re.sub(r"\bرجع\w* (?=ا?شتر|يشتر)", "", text)
        first_time = bool(re.search(r"\b(?:زبون|زباين|زبائن|عميل|عملاء) (?:ال)?(?:جديد|جدد|جداد)\b", text))
        if first_time:
            text = re.sub(r"\b(?:ال)?(?:جديد|جدد|جداد)\b|\b(?:اجانا|اجو|اجونا|اجي|دخل)\b", " ", text)
        numbers = "|".join(sorted(NUMBER_WORDS, key=len, reverse=True))
        m = re.search(rf"\b(?:اكثر من|فوق) (?:(مره)|(مرتين|فاتورتين)|(\d+|{numbers}) (?:مره|مرات|فاتوره|فواتير))(?: وحده)?(?!\w)", text)
        if m and re.search(r"زبون|زباين|زبائن|عميل|عملاء", text):
            having = 1 if m[1] else 2 if m[2] else NUMBER_WORDS.get(m[3]) or int(m[3])
            text = text[: m.start()] + " " + text[m.end():]
        at_sale_price = bool(re.search(r"\bقيمه\b.*\bبسعر (?:ال)?بيع\b", text))
        if at_sale_price:
            text = re.sub(r"\bبسعر (?:ال)?بيع\b", " ", text)
        one_invoice = bool(re.search(r"\bفاتوره (?:وحده|واحده)\b", text))
        text = re.sub(r"\bفاتوره (?:وحده|واحده)\b", "فاتوره", text)
        invoices_asked = bool(re.search(r"فاتور|فواتير", text))
        m = re.search(r"\bبين (\d+) و ?(\d+)(?: (?:دينار|دنانير)|$)", text) if invoices_asked else None
        if m:
            threshold = ("between", int(m[1]), int(m[2]))
            text = text[: m.start()] + " " + text[m.end():]
        m = re.search(r"\b(?:(?:اكثر|اكبر|اعلي) من|فوق) (\d+)(?: دينار)? (?:و ?)?(?:(?:اقل|اصغر) من|تحت) (\d+)(?: دينار)?\b", text) if invoices_asked else None
        if m:
            threshold = ("inside", int(m[1]), int(m[2]))
            text = text[: m.start()] + " " + text[m.end():]
        # what the number limits: the pieces in an invoice, its discount, its value, or each customer/item/branch
        m = re.search(r"\b(ب)?(?:(اكثر|اكبر|اعلي) من|(فوق)|(?:اقل|اصغر) من|تحت) (?:(?:ال)?(\d+)|(?=(?:صنف|منتج|قطعه|حبه)\b))"
                      r"(?: ?(?:(قطعه|قطع|حبه|حبات)|(صنف|اصناف|منتج|منتجات)|دينار|دنانير)\b)?", text)
        if m:
            if threshold:
                return None
            rule = (">" if m[2] or m[3] else "<", int(m[4] or 1))
            unit = "units" if m[5] else "products" if m[6] else ""
            rest = text[: m.start()] + " " + text[m.end():]
            reduced = re.search(r"\b(?:(?:ال)?خصم(?:ها|هم)?|عليها خصم|فيها خصم)(?: (?:عليها|فيها))? *$", text[: m.start()])
            if invoices_asked and reduced:
                if unit or discounted or re.search(r"%|٪|بالم[يئ]", prompt):
                    return None
                discounted, rest = f"{rule[0]} {rule[1]}", text[: reduced.start()] + " " + text[m.end():]
            elif invoices_asked and unit:
                lines = (*rule, unit)
            elif invoices_asked:
                threshold = rule
            elif not m[4]:
                return None
            else:
                limit = (*rule, unit, bool(m[1]))
            text = rest
            if re.search(r"\b(?:اكثر|اكبر|اقل|اصغر) من \d|\b(?:فوق|تحت) \d", text):
                return None  # a second limit that was not understood
        gross = False if invoices_asked else bool(re.search(r"\b(?:قبل|بدون|من غير) (?:ال)?(?:خصم|خصومات)\b", text))
        if gross:
            text = re.sub(r"\b(?:قبل|بدون|من غير) (?:ال)?(?:خصم|خصومات)\b", " ", text)
        promo = PROMO_WORDS.search(text) if self._source.promo else None
        if promo:
            text = text[: promo.start()] + " " + text[promo.end():]
        text, exclude = self._take_exclusion(text)
        text, hours = self._take_hours(text)
        if threshold:
            text = re.sub(r"\bطلعت\b", " ", text)  # "فاتورة طلعت فوق الألف" is not a trend
        if "تقريبا" in text and not re.search(r"متوسط|معدل", text) and re.search(r"\b(?:باليوم|بالشهر)\b", text):
            text = "متوسط " + text
        if exclude is None or re.search(r"\b(?:ال)?(?:بدون|غير|الا|عدا|باستثناء)\b", text):
            return None
        if any(set(_lex(w)) & (set(DIM_NOUNS) | set(METRIC_WORDS)) for w in re.findall(r"\b(?:اكثر|اقل|اكبر|اعلي) من (\w+)", text)):
            return None  # "أكثر من منتج" compares with a number, it does not rank
        text = re.sub(r"\b(?:ما|مش) (?:ب?[نت]?نباع\w*|انباع\w*|بعنا\w*|ب[نت]?بيع\w*) (?:(?:منه|منها|منهم) )?ك[تث]ير\b", "اقل مبيعا", text)
        unsold = bool(UNSOLD_PATTERN.search(text))
        text = UNSOLD_PATTERN.sub(" ", text)
        if unsold:  # "ما انباع منه ولا قطعة"
            text = re.sub(r"(?:\b(?:منه|منها|منهم) )?\bولا (?:قطعه|حبه|مره|وحده|اشي|شي)\b|\b(?:ابدا|نهائيا|بالمره)\b", " ", text)
            if self._visits():
                text = VISIT_WORDS.sub(" ", text)
        text = re.sub(r"\b(?:ال)?(طريقه|طرق|وسيله|وسائل) (?:ال)?دفع\b",
                      lambda m: "طرق_دفع" if m[1] in ("طرق", "وسائل") else "طريقه_دفع", text)
        text = re.sub(r"\b(?:ال|ب|بال)?يوم (?:ب|من|في )(?:ال)?اسبوع\b", "يوم_اسبوع", text)
        text = re.sub(r"\b(?:ال|ب)?ايام (?:ال)?اسبوع\b", "ايام_اسبوع", text)
        text = re.sub(r"\b(?:يوم|ايام) (?=(?:ال)?(?:احد|اثنين|ثلاثاء|اربعاء|خميس|جمعه|سبت)\b)", "", text)
        if re.search(r"\b(?:ال|ب)?(?:متوسط|معدل)", text):
            text = re.sub(r"\b(?:باليوم|في اليوم|كل يوم)\b", "يوميه", text)
            text = re.sub(r"\b(?:بالشهر|في الشهر|كل شهر)\b(?! (?:ال)?(?:ماضي|فائت|فايت|سابق|حالي|لي|الي|اللي)\b)", "شهريه", text)
        latest = re.search(r"\b(?:ال)?اخر (?:(\d{1,2}) )?(?=(?:ال)?(?:فاتوره|فواتير|طلبيه|طلبيات)\b)", text)
        if latest:
            text = text[: latest.start()] + text[latest.end():]
        text, periods = self._take_periods(text)
        if len(periods) == 2 and re.search(r"\bولا\b", text):  # "الربع الأول ولا الربع الثاني أحسن"
            text = "قارن " + re.sub(r"\b(?:ولا|(?:ال)?(?:" + "|".join(HIGH_WORDS) + r"))\b", " ", text)
        share = bool(re.search(r"\b(?:ال)?نسبه\b(?! (?:ال)?ربح)", text))
        if share:
            text = re.sub(r"\b(?:كم|قديش|اديش|(?:ال)?نسبه)\b", " ", text)
            text = re.sub(r"\b(?:من|الي) (?:(?:ال)?(?:مجموع|اجمالي) )?(?:ال)?(?:مبيعات|مبيعاتنا|كل|دخل|دخلنا)(?: (?:كلها|كله|الكليه|الكلي|ككل))?\b", " ", text)
        if self._unknown_number(text):
            return None
        # "أكثر إشي" names no group when the question already has one (زبون، فرع، قسم...)
        if any(DIM_NOUNS.get(f, ("product",))[0] != "product" for w in text.split() for f in _forms(w)):
            text = re.sub(r"\b(?:اشي|شي)\b", " ", text)
        follow_up = toks[0] in ("طب", "طيب", "ماذا", "وماذا") or (
            toks[0].startswith("و") and toks[0] not in ("وين", "وصل", "ورجيني", "وسطي"))

        price_rank = 1 if re.search(r"\b(?:ال|ب)?اغلي\b|\bاعلي سعر", text) else -1 if re.search(r"\b(?:ال|ب)?ارخص\b|\b(?:اقل|ادني) سعر", text) else 0
        margin = bool(re.search(r"\b(?:ال|ب)?(?:هامش|هوامش|ربحيه)\b|\bنسبه (?:ال)?ربح\b", text))
        per_piece = r"\b(?:بالقطعه|بالحبه|لكل قطعه|لكل حبه|للقطعه)(?: (?:ال)?(?:وحده|واحده))?(?!\w)"
        if re.search(r"ربح|مكسب", text) and re.search(per_piece, text):
            margin, text = True, re.sub(per_piece, " ", text)
        how_many = re.search(r"\b(?:ال|ب)?(?:اغلي|ارخص) (\d{1,2}|" + "|".join(w for w, n in NUMBER_WORDS.items() if n > 2) + r")\b", text)
        if how_many:  # "أغلى 3 أصناف": not the 3 in the name of "طقم 3 قطع"
            text = text[:how_many.start(1)] + text[how_many.end(1):]
        if price_rank or margin:
            text = re.sub(r"\b(?:ال|ب)?(?:اغلي|ارخص|هامش|هوامش|ربحيه)\b|\bنسبه (?=(?:ال)?ربح)|\bلكل (?=صنف|منتج)", " ", text)
        words = text.split()
        metrics: Dict[str, int] = {}
        dims: List[Tuple[int, str, bool]] = []
        high = low = compare = usage = wants_count = where_word = False
        trend, top_n, attribute = 0, int(NUMBER_WORDS.get(how_many[1]) or how_many[1]) if how_many else 0, ""
        leftovers: List[Tuple[int, str]] = []
        known_fields = {*self._source.stock.get("fields", {}), *self._source.sales.get("fields", {})}
        for i, w in enumerate(words):
            forms = [f for f in _lex(w) if DIM_NOUNS.get(f, ("",))[0] not in ("size", "color") or DIM_NOUNS[f][0] in known_fields]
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

        # "بشهري 5 و 6": a small number on its own is never an item name
        name_spots = {i for i, w in leftovers if not re.fullmatch(r"\d{1,2}", w)} | {i for i, d, _ in dims if d not in ("month", "day", "hour")}
        if any(re.fullmatch(r"\d{1,2}", w) and not {i - 1, i + 1} & name_spots for i, w in leftovers):
            return None
        if share and not metrics:
            metrics["revenue"] = -1  # "كم نسبة الكاش" without a measure is about sales
        # a place name means the branch, unless the question is about the city or where customers live
        about_customers = any(d == "customer" for _, d, _ in dims) and not {"sold", "bought", "revenue"} & set(metrics)
        if any(d == "city" for _, d, _ in dims) or (about_customers and not any(d == "branch" for _, d, _ in dims)):
            skip = {"branch"}
        else:
            skip = {"city", "customer_city"} if self._field_values("branch") else set()
        # "زباين عمان": a place right after the customer noun is where they live, not the branch
        lives = {}
        for at, d, _ in dims:
            spot = at + 2 if words[at + 1: at + 2] == ["من"] else at + 1
            name = next((w for i, w in leftovers if i == spot), "") if d == "customer" else ""
            towns = [v for v, vts in self._field_values("customer_city") if any({name, name[2:] if name.startswith("ال") else name} & vt for vt in vts)] if name else []
            if towns:
                lives, leftovers = {"customer_city": towns}, [x for x in leftovers if x[0] != spot]
        matched = self._match_entities([w for _, w in leftovers], skip) if leftovers else ({}, set())
        if matched is None and "branch" in skip and not any(d == "city" for _, d, _ in dims):
            matched = self._match_entities([w for _, w in leftovers], {"city", "customer_city"})  # "أكثر زبون ربح بمرج الحمام"
        if matched is None:
            return None
        filters, repeated = {**matched[0], **lives, **({"hour": hours} if hours else {}), **({"product": [item]} if item else {}), **({"promo": self._source.promo[bool(promo[1])]} if promo else {})}, matched[1]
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
            latest=(int(latest[1] or 1) if latest else 0), threshold=threshold, share=share, price_rank=price_rank, margin=margin, trend=trend, top_n=top_n, unsold=unsold,
            having=having, absent=bool(absent), discounted=discounted, at_sale_price=at_sale_price, one_invoice=one_invoice, nth=nth, lines=lines, limit=limit, exclude=exclude, gross=gross, first_time=first_time, follow_up=follow_up, leftovers=[i for i, _ in leftovers]), last)

    def _take_hours(self, text: str) -> Tuple[str, List[str]]:
        """"بين الساعة 6 و 9 المسا"، "الصبح": cut it out and return the hours as stored ("18", "19", "20")."""
        open_hours = sorted(int(v) for v, _ in self._field_values("hour")) if "hour" in self._source.sales.get("fields", {}) else []
        if not open_hours:
            return text, []
        part = r"(?: (?:ال|ب|بال|عال)?(" + "|".join(DAY_PARTS) + r"))?"

        def clock(value: str, word: Optional[str]) -> int:
            """6 means 18 in a shop that opens at 9, or when the evening is mentioned."""
            h = int(value)
            later = DAY_PARTS[word] != MORNING if word else h < open_hours[0]
            return h + 12 if later and h < 12 else h

        m = re.search(rf"\b(?:من|بين) (?:ال)?ساعه (\d{{1,2}}){part} (?:و|ل|الي|لل|حتي) ?(?:(?:ال)?ساعه )?(\d{{1,2}}){part}(?!\w)", text)
        if m:
            start, end = clock(m[1], m[2] or m[4]), clock(m[3], m[4] or m[2])
            end += 12 if end <= start and end < 12 else 0
        elif m := re.search(rf"\b(بعد|قبل) (?:ال)?ساعه (\d{{1,2}}){part}(?!\w)", text):
            at = clock(m[2], m[3])
            at += 12 if m[1] == "بعد" and not m[3] and at == open_hours[0] and at < 12 else 0  # "after" opening time would mean all day
            start, end = (at, 24) if m[1] == "بعد" else (0, at)
        elif m := re.search(r"\b(قبل |بعد )?(?:ال|ب|بال|عال)?(" + "|".join(DAY_PARTS) + r")(?!\w)", text):
            start, end = DAY_PARTS[m[2]]
            if m[1] and m[2] != "ظهر":
                return text, []
            start, end = MORNING if m[1] == "قبل " else (start, end)
        else:
            return text, []
        hours = [f"{h:02d}" for h in range(start, end)] if start < end <= 24 else []
        return (text[: m.start()] + " " + text[m.end():], hours) if hours else (text, [])

    def _take_exclusion(self, text: str) -> Tuple[str, Optional[Dict[str, List[str]]]]:
        """"ما عدا إربد"، "مش كاش": cut it out and return {field: values}; None when the name is not known."""
        m = re.search(r"\b(?:ما عدا|ماعدا|عدا|باستثناء|ب?غير|بدون|بلا|الا|مش|مو|ما (?:ا?ندفع\w*|دفع\w*)) "
                      r"(?:(?:ال|ب|بال)?(?:فرع|فروع|قسم|ماركه|يوم|مدفوع\w*) )?(\w+)(?: (\w+))?", text)
        if not m:
            return text, {}
        skip = set(ENTITY_FIELDS) - EXCLUDABLE | ({"city", "customer_city"} if self._field_values("branch") else set())
        for words, end in (([m[1], m[2]], m.end(2)), ([m[1]], m.end(1))):
            matched = self._match_entities(words, skip) if all(words) else None
            if matched and len(matched[0]) == 1 and not matched[1]:
                (field, values), = matched[0].items()
                # "ما عدا إربد والعقبة"
                while more := re.match(r" و(?:فرع |قسم |ماركه )?(\w+)", text[end:]):
                    also = self._match_entities([more[1]], skip)
                    if not also or set(also[0]) != {field}:
                        break
                    values, end = values + [v for v in also[0][field] if v not in values], end + more.end()
                return text[: m.start()] + " " + text[end:], {field: values}
        return text, {} if m[0].split()[0] in ("مش", "مو", "ما", "غير") and UNSOLD_PATTERN.search(text) else None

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

        if flags["exclude"] and (flags["price_rank"] or flags["margin"] or flags["latest"] or flags["having"] or flags["absent"] or flags["share"]
                                 or flags["trend"] or flags["unsold"] or flags["lines"] or flags["limit"]):
            return None
        if flags["gross"] and (set(metrics) - {"revenue", "sold"} or flags["share"] or flags["limit"] or flags["trend"] or flags["unsold"] or not src.sales.get("gross")):
            return None
        if flags["nth"] and (flags["top_n"] or flags["latest"] or flags["trend"] or not (flags["high"] or flags["low"] or flags["price_rank"])):
            return None
        flags["top_n"] = flags["top_n"] or flags["nth"]
        if flags["price_rank"] or flags["margin"]:
            if "invoice" in metrics and flags["price_rank"]:
                flags["high"], flags["low"] = flags["price_rank"] > 0, flags["price_rank"] < 0
            else:
                groups = [resolve_dim(d) for _, d, _ in dims if d not in filters and resolve_dim(d) != "product"]
                if flags["margin"] and (groups or periods or flags["count"]) and not {"product"} & set(filters):
                    if len(set(groups)) > 1 or len(periods) > 1 or set(metrics) - {"profit", "revenue"}:
                        return None
                    return {"metric": "margin", "sort": "margin", "dim": groups[0] if groups else "", "filters": filters, "periods": periods,
                            "ranked": bool(groups), "low": flags["low"], "top_n": min(flags["top_n"], 50), "trend": 0, "from_sales": True, "nth": flags["nth"]}
                if periods or any(resolve_dim(d) != "product" for _, d, p in dims if d not in filters) or set(metrics) - {"price", "profit", "stock"}:
                    return None
                return {"metric": "lookup", "sort": "margin" if flags["margin"] else "price", "dim": "", "filters": filters, "periods": [],
                        "ranked": True, "low": flags["low"] or flags["price_rank"] < 0, "top_n": min(flags["top_n"], 50) or 15, "trend": 0,
                        "from_sales": False, "nth": flags["nth"]}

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

        if counted in ("size", "color", "brand") and counted_at + 1 in flags["leftovers"] and any(
                _variants(words[counted_at + 1]) & vt for _, vts in self._field_values(counted) for vt in vts):
            counted = "entity"  # "كم مقاس L عنا" asks for pieces, not for the number of sizes

        if flags["lines"] or flags["limit"]:
            return self._interpret_limit(words, metrics, dims, filters, repeated, periods, flags, counted, resolve_dim)

        if flags["first_time"] and (flags["having"] or flags["absent"] or not periods or set(filters) - {"customer_city", "customer_type"}):
            return None
        if flags["having"] or flags["absent"] or flags["first_time"]:
            # customers counted by how often they bought
            if counted != "customer" or ranked_words({**flags, "count": False}) or len(periods) > 1 or flags["threshold"] or (
                    flags["having"] and flags["absent"]) or set(metrics) - {"bought", "invoice"} or any(d not in filters and d != "customer" for _, d, _ in dims):
                return None
            return {"metric": "customers", "sort": "customers", "dim": "", "filters": filters, "periods": periods, "ranked": False, "low": False,
                    "top_n": 0, "trend": 0, "from_sales": True, "having": flags["having"], "absent": flags["absent"], "first_time": flags["first_time"]}

        sales_words = any(m in metrics for m in ("revenue", "sold", "bought", "profit", "discount", "invoice"))
        ranked = flags["high"] or flags["low"]

        # group
        dim = ""
        for i, d, plural in dims:
            d = resolve_dim(d)
            if i == counted_at:
                continue
            grouped = bool(set(before(i)) & GROUP_WORDS) or (plural and d in ("month", "day") and words[i] not in ("ايام", "اشهر"))
            # "فروع عمان" names branches; "أكثر فروع عمان مبيعات" still ranks them
            named = plural and not grouped and d in filters and i + 1 in flags["leftovers"] and not set(before(i)) & (HIGH_WORDS | LOW_WORDS)
            left_out = plural and not grouped and not ranked and d in flags["exclude"]
            if named or left_out:
                continue
            bound = d in filters and not plural
            wanted = grouped or (ranked and not bound and not (d == "product" and plural and {"brand", "category", "dept"} & set(filters) and dim)) \
                or (plural and d not in ("product", "customer", "day", "month"))
            if d == "product" and plural and not ranked and not grouped:
                wanted = bool(sales_words) and not flags["count"] and not filters
            if wanted:
                if dim and dim != d:
                    return None  # two groups in one question: left to the LLM
                dim = d

        # "شو أكثر شركة بتشتري": the customers of that type are ranked
        if ranked and not dim and "customer_type" in filters and not flags["count"] and {"bought", "sold", "revenue", "invoice"} & set(metrics):
            dim = "customer"

        # metric
        metric = ""
        goods_value = "value" in metrics and not sales_words and ("stock" in metrics or any(d == "product" and p for _, d, p in dims))
        if flags["unsold"]:
            metric = "unsold"
        elif goods_value:
            metric = "stock_value_sale" if flags["at_sale_price"] else "stock_value"
        elif ranked and "discount" in metrics and not dim and not flags["count"]:
            metric = "invoice_list"
        elif "average" in metrics:
            day_words = {"day": "avg_day", "month": "avg_month"}
            unit = next((day_words[d] for _, d, _ in dims if d in day_words), "")
            if "discount" in metrics or ("profit" in metrics and not unit):
                return None
            if "price" in metrics:
                if sales_words or periods or ranked:
                    return None
                metric = "avg_price"
            elif "unit" in metrics and "invoice" in metrics:
                metric = "avg_units"
            elif unit:
                plural_invoices = {"فواتير", "طلبيات", "عدد"} & {f for w in words for f in _forms(w)}
                base = "profit" if "profit" in metrics else "units" if "unit" in metrics else "invoices" if "invoice" in metrics else ""
                if counted not in ("", "unit", "invoice") or (base == "invoices" and not plural_invoices):
                    return None
                metric, dim = f"{unit}_{base}" if base else unit, "" if dim in ("day", "month") else dim
            elif "invoice" in metrics:
                if flags["count"] and "عدد" in {f for w in words for f in _forms(w)}:
                    return None  # the average NUMBER of invoices, not their average value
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
        elif counted in COUNT_LABELS:
            metric = "names"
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
        if not metric and flags["compare"] and (len(periods) == 2 or (filters and repeated)):
            metric = "revenue"

        if not metric and flags["exclude"]:
            return None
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
            dim = next(iter(repeated), "") or next((f for f, v in filters.items() if len(v) > 1 and f != "hour"), "")
            if not dim and not periods and not flags["trend"]:
                return None
        if len(periods) > 2 or (len(periods) == 2 and dim):
            return None
        if flags["compare"] and len(periods) == 1 and not dim:
            periods = [periods[0].previous(), periods[0]]

        if flags["share"] and (metric not in ("revenue", "units", "invoices") or len(periods) > 1 or not (dim or filters)):
            return None
        if flags["discounted"] and (flags["threshold"] or metric not in ("invoices", "invoice_list") or not src.sales.get("discount")):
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

        if flags["exclude"] and (metric not in EXCLUDE_METRICS or set(flags["exclude"]) & set(filters) or (metric in ("revenue", "avg_invoice") and "price" in metrics)):
            return None
        if flags["gross"]:
            if metric != "revenue":
                return None
            metric = "gross"
        if flags["nth"] and (not ranked or not (dim or metric == "invoice_list")):
            return None

        if metric == "revenue" and dim == "product" and "revenue" in metrics and not ranked:
            sort = "revenue"
        elif dim in ("product", "size", "color") and metric in ("revenue", "units"):
            money = {"ايراد", "ايرادات", "دخل"} & {f for w in words for f in _forms(w)}
            metric = sort = "revenue" if money else "units"
        elif dim == "payment" and flags["usage"]:
            metric = sort = "invoices"
        else:
            sort = metric
        if metric == "invoice_list" and ranked and "discount" in metrics:
            sort = "discount"
            flags["top_n"] = flags["top_n"] or (1 if flags["one_invoice"] else 0)
        return {
            "metric": metric, "sort": sort, "dim": dim, "filters": filters, "periods": periods, "ranked": ranked,
            "low": flags["low"], "top_n": min(flags["top_n"], 50), "trend": flags["trend"], "threshold": flags["threshold"], "share": flags["share"],
            "from_sales": sales_words or bool(periods), "discounted": flags["discounted"], "field": counted if metric == "names" else "",
            "nth": flags["nth"], "exclude": flags["exclude"],
        }

    def _interpret_limit(self, words, metrics, dims, filters, repeated, periods, flags, counted, resolve_dim) -> Optional[Dict[str, Any]]:
        """"كم فاتورة فيها أكثر من 3 قطع"، "كم زبون اشترى بأكثر من 5000": count what passes a limit."""
        others = [d for _, d, _ in dims if resolve_dim(d) != counted and d not in filters]
        if ranked_words({**flags, "count": False}) or others or repeated or len(periods) > 1 or flags["threshold"] or flags["discounted"] or flags["having"]:
            return None
        if flags["lines"]:
            if counted != "invoice" or set(metrics) - {"invoice", "sold", "unit"}:
                return None
            op, number, measure = flags["lines"]
        else:
            op, number, unit, money = flags["limit"]
            if counted not in ("product", "customer", "branch", "category", "dept", "brand") or unit == "products":
                return None
            sold = bool({"sold", "bought"} & set(metrics))
            if "price" in metrics:
                measure = "price" if counted == "product" and not sold and not unit else ""
            elif "stock" in metrics or (unit and not sold and not {"revenue", "unit"} & set(metrics)):
                measure = "stock" if counted != "customer" and not periods else ""
            elif unit or "unit" in metrics:
                measure = "units"
            elif "profit" in metrics:
                measure = "profit"
            elif "revenue" in metrics or (sold and (money or number >= 100)):
                measure = "revenue"
            else:
                measure = ""
            if not measure or set(metrics) - {"price", "stock", "unit", "sold", "bought", "revenue", "profit"}:
                return None
        return {"metric": "limit", "sort": "", "dim": "", "filters": filters, "periods": periods, "ranked": False, "low": False, "top_n": 0, "trend": 0,
                "from_sales": measure not in ("price", "stock"), "entity": counted, "limit": (op, number, measure)}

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
        for field, values in (spec.get("exclude") or {}).items():
            if field not in fact["fields"]:
                return None
            expr, alias = fact["fields"][field]
            needed.add(alias)
            conds.append(f"({expr} IS NULL OR {expr} NOT IN ({', '.join(self._source.literal(v) for v in values)}))")
        if spec.get("threshold"):
            op, *amounts = spec["threshold"]
            net = fact["net"]
            conds.append(f"{net} BETWEEN {amounts[0]} AND {amounts[1]}" if op == "between" else
                         f"{net} > {amounts[0]} AND {net} < {amounts[1]}" if op == "inside" else f"{net} {op} {amounts[0]}")
        if spec.get("discounted"):
            conds.append(f"COALESCE({self._source.sales['discount']}, 0) {spec['discounted']}")
        if period:
            d = fact.get("date")
            if not d:
                return None
            conds.append(f"{d} >= '{period['start']}' AND {d} < '{period['end']}'")
        return f" WHERE {' AND '.join(conds)}" if conds else ""

    def _pick_fact(self, spec: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any], bool]:
        """Return (fact table, measures, is_item_level) able to answer the spec."""
        src, metric = self._source, spec["metric"]
        if metric == "products" and not src.stock and "product" in src.sales.get("fields", {}):
            return src.sales, src.sales["item_measures"], True  # no item list: the items that were sold
        if metric in ("stock", "stock_value", "stock_value_sale", "avg_price", "lookup", "unsold") or (metric == "products" and not spec["from_sales"]):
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
        if src.invoices and (metric == "invoice_list" or spec.get("threshold")):
            return src.invoices, src.invoices["sale_measures"], False
        touched = set(spec["filters"]) | set(spec.get("exclude") or {}) | {spec["dim"]}
        item = any(src.sales["fields"].get(f, ("", ""))[1] in src.sales["item_aliases"] for f in touched) or metric == "products" or metric.endswith("units")
        return src.sales, src.sales["item_measures" if item else "sale_measures"], item

    def _compile(self, spec: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        src = self._source
        if src.in_units:
            for key in ("metric", "sort"):
                spec[key] = {"units": "revenue", "gross": "revenue", "avg_day_units": "avg_day", "avg_month_units": "avg_month"}.get(spec.get(key), spec.get(key))
        metric, dim = spec["metric"], spec["dim"]
        if metric == "names":
            return self._compile_count_of_names(spec)
        if spec.get("having") or spec.get("absent") or spec.get("first_time"):
            return self._compile_customer_habit(spec)
        if metric == "attribute":
            return self._compile_attribute(spec)
        if metric == "limit":
            return self._compile_limit(spec)
        fact, measures, item_level = self._pick_fact(spec)
        dim = spec["dim"]
        if metric == "unsold" and not self._visits() and src.sales.get("date") and self._max_date and self.db.is_sales_only() and not src.sales.get("sold_key"):
            return self._compile_stopped(spec)
        if not fact:
            return None
        if metric == "lookup":
            return self._compile_lookup(fact, spec)
        if metric == "unsold":
            return self._compile_unsold(fact, spec)
        if metric == "invoice_list":
            return self._compile_invoices(fact, spec)

        averaged = re.fullmatch(r"avg_(day|month)(?:_(\w+))?", metric)
        base_metric = (averaged[2] or "revenue") if averaged else {"margin": "profit"}.get(metric, metric)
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
            if averaged and m == metric:
                total, alias = measures[base_metric]
                needed.add(alias)
                return f"{total} * 1.0 / NULLIF(COUNT(DISTINCT {src.date_part(fact['date'], averaged[1])}), 0)"
            if m == "margin":
                needed |= {measures["profit"][1], measures["revenue"][1]}
                return f"{measures['profit'][0]} * 100.0 / NULLIF({measures['revenue'][0]}, 0)"
            e, alias = measures[m]
            needed.add(alias)
            return e

        alias_of = lambda m: self._pieces_alias(dim) if src.in_units and m == "revenue" else MEASURE_ALIASES[m] if dim == "product" and m in MEASURE_ALIASES else MEASURES[m][0].replace(" ", "_") if m != "revenue" else "إجمالي_المبيعات"  # noqa: E731
        columns = [(alias_of(m), self._measure_label(m, item_level), self._kind_of(m)) for m in show]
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
            if total.startswith("COUNT(DISTINCT"):
                part = f"COUNT(DISTINCT CASE WHEN {inside[7:]} THEN {total[15:-1]} END)"
            else:
                part = f"SUM(CASE WHEN {inside[7:]} THEN {'1' if total == 'COUNT(*)' else total[4:-1]} ELSE 0 END)"
            label = self._measure_label(metric, item_level)
            return {"sql": f"SELECT {part} * 100.0 / NULLIF({total}, 0) AS {src.q('النسبة')}, {part} AS {src.q('القيمة')}, {total} AS {src.q('الإجمالي')} "
                           f"FROM {fact['base']}{self._joins(fact, needed)}{where}",
                    "columns": [("النسبة", "النسبة من الإجمالي %", "count"), ("القيمة", label, self._kind_of(metric)),
                                ("الإجمالي", f"{label} - الكل", self._kind_of(metric))], "item_level": item_level, "keys": {}, "main": "النسبة"}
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
        if dim == "customer":  # a sale nobody wrote a customer for is not a customer: it would top every list of them
            where += f"{' AND' if where else ' WHERE'} {group} IS NOT NULL"
        dim_alias = DIM_ALIASES.get(dim, DIM_LABELS[dim].replace(" ", "_"))
        names = f"{group} AS {src.q(dim_alias)}"
        head = [(dim_alias, DIM_LABELS[dim], "text")]
        if dim == "customer" and self._shared_names():
            # two people can have the same name: keep them apart, and show the number that tells them apart
            key = fact["customer_key"]
            names, group = f"{names}, {key} AS {src.q('رقم_الزبون')}", f"{key}, {group}"
            head.append(("رقم_الزبون", "رقم الزبون", "text"))
        order = group if dim in ("month", "day", "hour") and not spec["ranked"] else f"{src.q(main)} {'ASC' if spec['low'] else 'DESC'}"
        sql = (f"SELECT {names}, {cols} FROM {fact['base']}{self._joins(fact, needed)}{where}"
               f" GROUP BY {group} ORDER BY {order}")
        limit = spec["top_n"] or (12 if dim == "product" else 10 if dim in ("customer", "day") and spec["ranked"] else 0)
        if limit:
            sql = format_limit_query(sql, limit, src.dialect)
        return {"sql": sql, "columns": head + columns, "item_level": item_level,
                "keys": keys, "main": main}

    @staticmethod
    def _pieces_alias(dim: str) -> str:
        return "total_units_sold" if dim == "product" else "القطع_المباعة"

    def _kind_of(self, measure: str) -> str:
        return "count" if self._source.in_units and measure in ("revenue", "avg_day", "avg_month") else MEASURES[measure][1]

    def _measure_label(self, measure: str, item_level: bool) -> str:
        """Say whether a sales figure is after or before the invoice discount."""
        if self._source.in_units:
            measure = {"revenue": "units", "avg_day": "avg_day_units", "avg_month": "avg_month_units"}.get(measure, measure)
        if measure == "revenue":
            if item_level and self._source.sales.get("gross_note"):
                return "المبيعات (قبل الخصم)"
            return "صافي المبيعات" if re.search(r"net|صافي", self._source.sales.get("net", ""), re.I) else "إجمالي المبيعات"
        return MEASURES[measure][0]

    def _compile_trend_by_dim(self, fact, measures, spec) -> Optional[Dict[str, Any]]:
        src, (prev, cur) = self._source, spec["periods"]
        if spec["metric"] != "revenue" or prev["end"] != cur["start"] or spec["dim"] not in fact["fields"] or (spec["dim"] == "customer" and self._shared_names()):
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
        field, src = spec["field"], self._source
        if spec["dim"] or len(spec["periods"]) > 1:
            return None
        for fact in (src.sales,) if spec["from_sales"] else (src.stock, src.sales):
            if fact and field in fact["fields"]:
                expr, alias = fact["fields"][field]
                needed = {alias}
                where = self._where(fact, spec, spec["periods"][0] if spec["periods"] else None, needed)
                if where is None:
                    continue
                label = self._names_label(field)
                return {"sql": f"SELECT COUNT(DISTINCT {expr}) AS {src.q(label.replace(' ', '_'))} FROM {fact['base']}"
                               f"{self._joins(fact, needed)}{where}",
                        "columns": [(label.replace(" ", "_"), label, "count")], "main": label.replace(" ", "_"), "item_level": False}
        return None

    def _names_label(self, field: str) -> str:
        has_dept = "dept" in (self._source.stock.get("fields") or self._source.sales.get("fields") or {})
        return COUNT_LABELS["dept" if field == "category" and not has_dept else field]

    def _compile_limit(self, spec) -> Optional[Dict[str, Any]]:
        src, entity, (op, number, measure) = self._source, spec["entity"], spec["limit"]
        fact = src.sales if spec["from_sales"] else src.stock
        needed: Set[str] = set()
        if not fact or (entity != "invoice" and entity not in fact["fields"]):
            return None
        if entity == "invoice":
            key, value, alias = fact.get("invoice"), *fact["item_measures"].get(measure, ("", ""))
        else:
            key, key_alias = fact["fields"][entity]
            needed.add(key_alias)
            if entity == "product" and not spec["from_sales"]:
                key = fact["key"]
            elif entity == "product":
                key = fact.get("sold_key", (key,))[0]
            elif entity == "customer":
                key = fact.get("customer_key") or key
            if measure == "price":
                value, alias = f"MAX({fact['price']})" if fact.get("price") else "", ""
            elif spec["from_sales"]:
                item = any(fact["fields"].get(f, ("", ""))[1] in fact["item_aliases"] for f in (entity, *spec["filters"])) or measure == "units"
                value, alias = fact["item_measures" if item else "sale_measures"].get(measure, ("", ""))
            else:
                value, alias = fact["measures"].get(measure, ("", ""))
        if not key or not value:
            return None
        needed.add(alias)
        where = self._where(fact, spec, spec["periods"][0] if spec["periods"] else None, needed)
        if where is None:
            return None
        label = self._limit_label(entity)
        name = label.replace(" ", "_")
        return {"sql": f"SELECT COUNT(*) AS {src.q(name)} FROM (SELECT {key} AS counted FROM {fact['base']}{self._joins(fact, needed)}{where}"
                       f" GROUP BY {key} HAVING {value} {op} {number}) t",
                "columns": [(name, label, "count")], "main": name, "item_level": False, "keys": {}}

    def _limit_label(self, entity: str) -> str:
        fixed = {"invoice": MEASURES["invoices"][0], "product": MEASURES["products"][0], "customer": MEASURES["customers"][0]}
        return fixed.get(entity) or self._names_label(entity)

    def _compile_customer_habit(self, spec) -> Optional[Dict[str, Any]]:
        """How many customers bought more than N times, or did not buy at all in the period."""
        src, needed = self._source, set()
        key, sales = src.sales.get("customer_key"), src.sales
        if not key or not sales.get("date"):
            return None
        period = spec["periods"][0] if spec["periods"] else None
        label = MEASURES["customers"][0]
        if spec["absent"]:
            if not src.customers.get("key"):
                return None  # a sheet of sales only knows the customers who did buy
            # "زباين العقبة" limits the customers, "ما اشترى من إربد / كاش" limits what they did not do
            own = {f: v for f, v in spec["filters"].items() if f in src.customers["fields"]}
            bought = self._where(sales, {"filters": {f: v for f, v in spec["filters"].items() if f not in own}}, period, needed)
            if bought is None:
                return None
            who = self._where(src.customers, {"filters": own}, None, set())
            sql = (f"SELECT COUNT(*) AS {src.q('عدد_الزبائن')} FROM {src.customers['base']}{who}{' AND' if who else ' WHERE'} {src.customers['key']} "
                   f"NOT IN (SELECT {key} FROM {sales['base']}{self._joins(sales, needed)}{bought}{' AND' if bought else ' WHERE'} {key} IS NOT NULL)")
        elif spec.get("first_time"):
            where, first = self._where(sales, spec, None, needed), f"MIN({sales['date']})"
            if where is None:
                return None
            sql = (f"SELECT COUNT(*) AS {src.q('عدد_الزبائن')} FROM (SELECT {key} AS who FROM {sales['base']}{self._joins(sales, needed)}{where}"
                   f"{' AND' if where else ' WHERE'} {key} IS NOT NULL GROUP BY {key} HAVING {first} >= '{period['start']}' AND {first} < '{period['end']}') t")
        else:
            where = self._where(sales, spec, period, needed)
            if where is None:
                return None
            sql = (f"SELECT COUNT(*) AS {src.q('عدد_الزبائن')} FROM (SELECT {key} AS who FROM {sales['base']}{self._joins(sales, needed)}{where}"
                   f"{' AND' if where else ' WHERE'} {key} IS NOT NULL GROUP BY {key} HAVING COUNT(DISTINCT {sales['invoice'] or key}) > {spec['having']}) t")
        return {"sql": sql, "columns": [("عدد_الزبائن", label, "count")], "main": "عدد_الزبائن", "item_level": False, "keys": {}}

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
        if spec["ranked"]:  # an item without a price is not the cheapest one
            where += f"{' AND' if where else ' WHERE'} {fact['price']} IS NOT NULL"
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

    def _visits(self) -> Optional[Tuple[str, str, str]]:
        """(table, the column that counts visits, the one that counts purchases) when the data is the log of a web shop."""
        table = next((t["name"] for t in self.db.imported_tables if t["kind"] == "activity"), "")
        looks = [c for c in self._source._cols.get(table, []) if c in ("المشاهدات", "النقرات", "الإضافات_للسلة")]
        return (table, looks[0], "مرات_الشراء") if looks and "مرات_الشراء" in self._source._cols[table] else None

    def _compile_never_bought(self, fact, spec, visits: Tuple[str, str, str]) -> Optional[Dict[str, Any]]:
        """Items that visitors looked at and nobody bought, the most looked at first."""
        src, (table, looks, bought) = self._source, visits
        where, name = self._where(fact, spec, None, set()), fact["fields"]["product"][0]
        if where is None or len(spec["periods"]) > 1:
            return None
        for p in spec["periods"]:
            where += f"{' AND' if where else ' WHERE'} i.{src.q('التاريخ')} >= '{p['start']}' AND i.{src.q('التاريخ')} < '{p['end']}'"
        shown = [c for c in (looks, "الإضافات_للسلة") if c in src._cols[table]]
        sums = ", ".join(f"SUM(i.{src.q(c)}) AS {src.q(c)}" for c in dict.fromkeys(shown))
        sql = (f"SELECT {name} AS {src.q('product_name')}, {sums}, COUNT(*) OVER () AS {src.q('كل_العدد')} FROM {src.q(table)} i{where} GROUP BY {name} "
               f"HAVING SUM(i.{src.q(bought)}) = 0 ORDER BY SUM(i.{src.q(looks)}) DESC")
        return {"sql": format_limit_query(sql, spec["top_n"] or 200, src.dialect), "item_level": False, "never_bought": looks,
                "columns": [("product_name", "الصنف", "text")] + [(c, c.replace("_", " "), "count") for c in dict.fromkeys(shown)]}

    def _compile_unsold(self, fact, spec) -> Optional[Dict[str, Any]]:
        src, visits = self._source, self._visits()
        if visits and spec["dim"] in ("", "product"):
            return self._compile_never_bought(fact, spec, visits)
        if not src.sales.get("sold_key") or not src.sales.get("date") or not self._max_date or ("stock" not in fact["measures"] and not self.db.is_sales_only()):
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
        group = name if fact["key"] == name else f"{fact['key']}, {name}"
        not_sold = f"{own} NOT IN (SELECT {sold} FROM {src.sales['base']}{sold_joins} WHERE {' AND '.join(sold_conds)})"
        if "stock" not in fact["measures"]:  # only sales are known: items sold before and not in this period
            # The sales of each item are added up on their own, and the item list is made one row per item, before
            # the two meet: two rows of the list with the same name would otherwise count every sale twice
            sales_of = (f"SELECT {sold} AS item_key, MAX({d}) AS last_sale, SUM({src.sales['net']}) AS total_sales "
                        f"FROM {src.sales['base']}{self._joins(src.sales, {'si'} if 'si' in src.sales['joins'] else set())} "
                        f"WHERE {sold} IS NOT NULL GROUP BY {sold}")
            items = (f"SELECT {own} AS item_key, MAX({name}) AS item_name FROM {fact['base']}{self._joins(fact, needed)}{where}"
                     f"{' AND' if where else ' WHERE'} {own} IS NOT NULL GROUP BY {own}")
            gone = not_sold.replace(f"{own} NOT IN", "sa.item_key NOT IN", 1)
            sql = (f"SELECT it.item_name AS {src.q('product_name')}, sa.last_sale AS {src.q('آخر_بيع')}, sa.total_sales AS {src.q('إجمالي_المبيعات')} "
                   f"FROM ({sales_of}) sa JOIN ({items}) it ON it.item_key = sa.item_key WHERE {gone} ORDER BY sa.total_sales DESC")
            return {"sql": sql, "item_level": False, "columns": [
                ("product_name", "الصنف", "text"), ("آخر_بيع", "آخر بيع", "text"), ("إجمالي_المبيعات", "مبيعاته قبل ما يوقف", "money")]}
        stock, alias = fact["measures"]["stock"]
        needed.add(alias)
        sql = (f"SELECT {name} AS {src.q('product_name')}, {stock} AS {src.q('المخزون_الحالي')} FROM {fact['base']}{self._joins(fact, needed)}"
               f"{where}{' AND' if where else ' WHERE'} {not_sold}"
               f" GROUP BY {group} HAVING {stock} > 0 ORDER BY {src.q('المخزون_الحالي')} DESC")
        return {"sql": sql, "item_level": False,
                "columns": [("product_name", "الصنف", "text"), ("المخزون_الحالي", "المخزون الحالي", "count")]}

    def _compile_stopped(self, spec) -> Optional[Dict[str, Any]]:
        """One table of sales is all there is: the items that sold at other times and not in this period."""
        src, sales = self._source, self._source.sales
        if not spec["periods"]:
            end = self._max_date + timedelta(days=1)
            spec["periods"] = [_Period(end - timedelta(days=30), end, "آخر 30 يوم")]
        if len(spec["periods"]) != 1 or spec["dim"] not in ("", "product") or "product" not in sales["fields"] or "revenue" not in sales["item_measures"]:
            return None
        total, alias = sales["item_measures"]["revenue"]
        needed: Set[str] = {sales["fields"]["product"][1], alias} - {""}
        where = self._where(sales, {"filters": spec["filters"]}, None, needed)
        if where is None:
            return None
        name, d, p = sales["fields"]["product"][0], sales["date"], spec["periods"][0]
        last = f"substr(MAX({d}), 1, 10)" if src.dialect == "sqlite" else f"MAX({d})"
        if getattr(self.db, "_summaries", None):
            last = f"MAX(substr({d}, 1, 7))"  # the months of a very large table are ready, its days are not
        sql = (f"SELECT {name} AS {src.q('product_name')}, {last} AS {src.q('آخر_بيع')}, {total} AS {src.q('إجمالي_المبيعات')} FROM {sales['base']}{self._joins(sales, needed)}"
               f"{where}{' AND' if where else ' WHERE'} {name} IS NOT NULL GROUP BY {name}"
               f" HAVING SUM(CASE WHEN {d} >= '{p['start']}' AND {d} < '{p['end']}' THEN 1 ELSE 0 END) = 0 ORDER BY {src.q('إجمالي_المبيعات')} DESC")
        return {"sql": sql, "item_level": False, "columns": [("product_name", "الصنف", "text"), ("آخر_بيع", "آخر بيع", "text"),
                                                             ("إجمالي_المبيعات", "القطع المباعة منه" if src.in_units else "إجمالي مبيعاته", "count" if src.in_units else "money")]}

    def _compile_invoices(self, fact, spec) -> Optional[Dict[str, Any]]:
        src, needed = self._source, set()
        if not fact.get("invoice") or not fact.get("date") or len(spec["periods"]) > 1 or (fact is not src.sales and fact is not src.invoices):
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
        by_discount = spec["sort"] == "discount"
        if by_discount and not fact.get("discount"):
            return None
        if by_discount or spec.get("discounted"):
            cols.append(("الخصم", "الخصم", "money", fact["discount"]))
        cols.append(("قيمة_الفاتورة", "قيمة الفاتورة", "money", fact["net"]))
        sql = (f"SELECT {', '.join(f'{e} AS {src.q(a)}' for a, _, _, e in cols)} FROM {fact['base']}{self._joins(fact, needed)}{where}"
               f" ORDER BY {fact['discount'] if by_discount else fact['net'] if spec['ranked'] else fact['date']} {'ASC' if spec['low'] else 'DESC'}")
        return {"sql": format_limit_query(sql, spec["top_n"] or (10 if spec["ranked"] else 200), src.dialect), "item_level": False,
                "columns": [c[:3] for c in cols]}

    # -------------------------------------------------------------- public
    def answer(self, prompt: str, last: Optional[Dict[str, Any]] = None, currency: str = "") -> Optional[Dict[str, Any]]:
        """Return sql/columns/rows/summary for the question, or None when it is not fully understood."""
        try:
            self._look_up_names(prompt)
            if self._visits() and VISIT_QUESTION.search(normalize_arabic(prompt).lower()) and not UNSOLD_PATTERN.search(normalize_arabic(prompt)):
                return None  # the sales know nothing about visits
            if returned := self._returns(prompt):
                return returned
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
            plan["total"] = rows[0].get("كل_العدد", len(rows)) if rows else 0
            rows = [self._clean_row(r, plan["columns"]) for r in rows]
            if "product" in spec["filters"] and {"category", "brand", "dept"} & set(spec["filters"]) and not spec["dim"] and (
                    not rows or not any(v for v in rows[0].values())):
                return None  # the words matched names that never occur together, so zero would be misleading
            empty = not rows or (not spec["dim"] and len(rows) == 1 and all(v is None for v in rows[0].values()))
            if rows and spec["dim"] == "product":
                spec["top_product"] = rows[-1 if spec.get("nth") else 0].get("product_name")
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

    def _returns(self, prompt: str) -> Optional[Dict[str, Any]]:
        """"كم المرتجعات؟": the rows whose quantity is below zero, when the data writes returns that way."""
        text = " ".join(_tokens(prompt))
        src = self._source if RETURNS.search(text) and self._load() else None
        units = src and src.sales.get("date") and src.sales["item_measures"].get("revenue" if src.in_units else "units")
        if not units:
            return None
        text, periods = self._take_periods(RETURNS.sub(" ", text))
        if len(periods) > 1 or any(not set(_forms(w)) & (STOPWORDS | COUNT_WORDS | {"قطعه", "قطع", "صار", "صارت"}) for w in text.split()):
            return None
        qty, d = units[0][4:-1], src.sales["date"]
        when = f" AND {d} >= '{periods[0]['start']}' AND {d} < '{periods[0]['end']}'" if periods else ""
        sql = (f"SELECT -SUM({qty}) AS {src.q('القطع_المرتجعة')}, COUNT(*) AS {src.q('عدد_المرات')} FROM {src.sales['base']}"
               f"{self._joins(src.sales, {units[1]} if units[1] else set())} WHERE {qty} < 0{when}")
        _, rows, error = self.db.execute_query(sql)
        if error or not rows or not rows[0]["عدد_المرات"]:
            return None
        columns = [("القطع_المرتجعة", "القطع المرتجعة", "count"), ("عدد_المرات", "عدد المرات", "count")]
        spec = {"metric": "returns", "sort": "returns", "dim": "", "filters": {}, "periods": periods, "ranked": False, "low": False, "top_n": 0, "trend": 0, "from_sales": True}
        row = self._clean_row(rows[0], columns)
        where = self._where_text(spec)
        return {"spec": spec, "sql": sql, "columns": columns, "rows": [row], "empty": False, "main": "القطع_المرتجعة", "scenario": "custom_dynamic", "cards": [],
                "title": f"المرتجعات{where}", "summary": f"القطع المرتجعة{where}: {row['القطع_المرتجعة']:,}، على {row['عدد_المرات']:,} مرة (السطور اللي كميتها بالسالب)."}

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
        if spec["metric"] in ("lookup", "unsold") or (spec["metric"] in ("stock", "stock_value", "stock_value_sale") and spec["dim"]):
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
            if field == "hour" and len(values) > 1:
                parts.append(f"الساعة من {values[0]}:00 إلى {int(values[-1]) + 1:02d}:00")
                continue
            if field == "promo":
                parts.append("العروض" if str(values[0]).lower() in YES else "المبيعات اللي بدون عروض")
                continue
            shown = "، ".join(values[:3]) + (f" و{len(values) - 3} غيرها" if len(values) > 3 else "")
            label = "" if field == "branch" and values[0].startswith("فرع") else DIM_LABELS[field] + " "
            parts.append(f"{label}{shown}")
        return " - ".join(parts)

    @staticmethod
    def _exclude_text(spec: Dict[str, Any]) -> str:
        return "".join(f" باستثناء {'، '.join(values)}" for values in (spec.get("exclude") or {}).values())

    def _title(self, spec: Dict[str, Any]) -> str:
        ranked_price = "هوامش الربح" if spec["sort"] == "margin" else "الأرخص سعراً" if spec["low"] else "الأغلى سعراً"
        special = {"attribute": ATTRIBUTES[spec["attribute"]][0] if spec.get("attribute") else "", "lookup": ranked_price if spec["ranked"] else "السعر والتوفر", "unsold": "أصناف لم تُبع", "invoice_list": ("أقل الفواتير قيمة" if spec["low"] else "أعلى الفواتير قيمة") if spec["ranked"] else "آخر الفواتير" if spec["top_n"] else "قائمة الفواتير"}
        if spec["sort"] == "discount" and spec["metric"] == "invoice_list":
            special["invoice_list"] = "أقل الخصومات على فاتورة" if spec["low"] else "أعلى الخصومات على فاتورة"
        if spec["metric"] == "names":
            special["names"] = self._names_label(spec["field"])
        if spec["metric"] == "limit":
            special["limit"] = f"{self._limit_label(spec['entity'])} {self._limit_text(spec)}"
        name = special.get(spec["metric"]) or (self._measure_label(spec["metric"], False) if self._source.in_units else MEASURES[spec["metric"]][0])
        if spec["dim"]:
            name += f" حسب {DIM_LABELS[spec['dim']]}"
        scope = " | ".join(x for x in (
            self._scope(spec), self._exclude_text(spec).strip(), "لم يشتروا" if spec.get("absent") else "أول شراء" if spec.get("first_time") else "", f"أكثر من {spec['having']} مرات شراء" if spec.get("having") else "",
            self._discount_text(spec)) if x)
        when = " مقارنة بـ ".join(p["label"] for p in reversed(spec["periods"])) if len(spec["periods"]) == 2 else (
            spec["periods"][0]["label"] if spec["periods"] else "")
        return " | ".join(x for x in (name, scope, when) if x)

    @staticmethod
    def _limit_text(spec: Dict[str, Any]) -> str:
        op, number, measure = spec["limit"]
        what = {"units": "عدد القطع المباعة", "products": "عدد الأصناف فيها", "price": "سعر البيع", "stock": "المخزون", "profit": "الربح"}.get(measure, "المبيعات")
        if spec["entity"] == "invoice" and measure == "units":
            what = "عدد القطع فيها"
        return f"({what} {'أكثر' if op == '>' else 'أقل'} من {number:,})"

    @staticmethod
    def _discount_text(spec: Dict[str, Any]) -> str:
        rule = spec.get("discounted") or ""
        op, _, number = rule.partition(" ")
        return {"": "", "= 0": "بدون خصم", "> 0": "عليها خصم"}.get(rule, f"خصمها {'أكثر' if op == '>' else 'أقل'} من {number}")

    def _where_text(self, spec: Dict[str, Any]) -> str:
        scope = self._scope(spec)
        text = (f" ضمن {scope}" if scope else "") + self._exclude_text(spec)
        if spec["metric"] == "limit":
            text = f" {self._limit_text(spec)}{text}"
        if spec.get("threshold"):
            op, *amounts = spec["threshold"]
            text += f" بقيمة بين {amounts[0]:,} و{amounts[1]:,}" if len(amounts) == 2 else f" بقيمة {'أكثر' if op == '>' else 'أقل'} من {amounts[0]:,}"
        if spec.get("discounted"):
            text += f" {self._discount_text(spec)}"
        if spec.get("having"):
            text += " الذين اشتروا أكثر من " + {1: "مرة", 2: "مرتين"}.get(spec["having"], f"{spec['having']} مرات")
        if spec.get("absent"):
            text += " الذين لم يشتروا"
        if spec.get("first_time"):
            text += " الذين كان أول شراء مسجل لهم"
        if len(spec["periods"]) == 1:
            text += f" خلال {spec['periods'][0].text}"
        elif not spec["periods"] and spec["metric"] not in ("stock", "stock_value", "stock_value_sale", "avg_price", "lookup", "names", "attribute") and not (
                spec["metric"] in ("products", "customers", "limit") and not spec["from_sales"]):
            text += " لكل الفترة المسجلة"
        return text

    def _empty_text(self, spec: Dict[str, Any]) -> str:
        extra = f" آخر تاريخ بيع في البيانات هو {self._max_date}." if spec["periods"] and self._max_date else ""
        if spec["metric"] == "unsold":
            which = "" if "stock" in self._source.stock["measures"] else " المسجلة بالمبيعات"
            return f"كل الأصناف{which or ' التي عليها مخزون'} انباع منها شيء{self._where_text(spec)}."
        return f"لا توجد سجلات{self._where_text(spec)}.{extra}"

    @staticmethod
    def _spoken(value: Any, dim: str) -> Any:
        """"فرع 44": a name that is only a number says nothing without its kind."""
        kind = {"branch": "فرع", "product": "صنف", "category": "تصنيف", "dept": "قسم", "employee": "موظف"}.get(dim)
        return f"{kind} {value}" if kind and str(value).isdigit() else value

    def _summary(self, spec, plan, rows, currency) -> str:
        fmt = lambda v, k: self.format_value(v, k, currency)  # noqa: E731
        if spec["metric"] == "attribute":
            (a, _, _), (b, label, _) = plan["columns"]
            return f"{label}: " + "؛ ".join(f"{r[a]}: {r[b] or 'غير مسجل'}" for r in rows[:5]) + "."
        cols, first = plan["columns"], rows[0]
        where = self._where_text(spec)
        if spec.get("nth"):
            return self._nth_summary(spec, plan, rows, where, fmt)
        if spec["metric"] == "lookup":
            if len(rows) == 1:
                parts = [f"{label}: {fmt(first[a], k)}" for a, label, k in cols[1:]]
                return f"{first['product_name']} - {'، '.join(parts)}."
            if spec["ranked"]:
                key = "هامش_الربح" if spec["sort"] == "margin" else "سعر_البيع"
                word = ("أقل" if spec["low"] else "أعلى") + (" هامش ربح" if spec["sort"] == "margin" else " سعر")
                return f"{word}{where}: {first['product_name']} ({fmt(first[key], 'money')}). يليه {rows[1]['product_name']} ({fmt(rows[1][key], 'money')})."
            return f"عدد الأصناف المطابقة: {len(rows)}، مرتبة من الأعلى سعراً إلى الأقل."
        if plan.get("never_bought"):
            looks = plan["never_bought"]
            return f"عدد الأصناف اللي انشافت وما انباع منها إشي{where}: {plan['total']:,}. أكثر صنف منها: {first['product_name']} ({looks.replace('_', ' ')}: {first[looks]:,})."
        if spec["metric"] == "unsold" and "آخر_بيع" in first:
            return f"عدد الأصناف اللي كانت تنباع وما انباعت{where}: {len(rows):,}، أهمها: {self._spoken(first['product_name'], 'product')} (آخر بيع {str(first['آخر_بيع'])[:10]})."
        if spec["metric"] == "unsold":
            return f"عدد الأصناف التي عليها مخزون ولم تُبع{where}: {len(rows)}، أعلاها مخزوناً: {first['product_name']} ({first['المخزون_الحالي']:,} قطعة)."
        if spec["metric"] == "invoice_list" and not spec["ranked"]:
            total = round(sum(r[cols[-1][0]] or 0 for r in rows), 2)
            if spec["top_n"]:
                return f"آخر فاتورة{where}: رقم {first[cols[0][0]]} بتاريخ {first[cols[1][0]]} بقيمة {fmt(first[cols[-1][0]], 'money')}."
            return f"عدد الفواتير المعروضة{where}: {len(rows):,} بمجموع {fmt(total, 'money')}."
        if spec["metric"] == "invoice_list":
            word = "أقل" if spec["low"] else "أعلى"
            if spec["sort"] == "discount":
                return f"{word} خصم على فاتورة{where}: {fmt(first['الخصم'], 'money')} على الفاتورة رقم {first[cols[0][0]]} بتاريخ {first[cols[1][0]]}."
            return f"{word} فاتورة{where}: رقم {first[cols[0][0]]} بتاريخ {first[cols[1][0]]} بقيمة {fmt(first[cols[-1][0]], 'money')}."
        if plan.get("trend_table"):
            old, new = (sum(r[c] or 0 for r in rows) for c in ("الفترة_السابقة", "الفترة_الحالية"))
            named = lambda v: self._spoken(v, spec["dim"])  # noqa: E731
            worst = rows[0] if new < old else rows[-1]
            prev, cur = spec["periods"]
            change = f"{abs(new - old) / old * 100:,.1f}%" if old else "-"
            direction = "انخفضت" if new < old else "ارتفعت"
            return (f"{direction} المبيعات {change}: من {fmt(old, 'money')} خلال {prev.text} إلى {fmt(new, 'money')} خلال {cur.text}. "
                    f"أكبر تأثير من {named(worst[cols[0][0]])} بفرق {fmt(worst['الفرق'], 'money')}. "
                    f"{self._starts_late(prev)}هذه مقارنة أرقام تبيّن أين حصل التغيّر، أما السبب فيحتاج مراجعتك.")
        partial = ""
        if self._max_date and any(p["end"] > self._max_date + timedelta(days=1) for p in spec["periods"]):
            partial = f" انتبه: الفترة الأخيرة غير مكتملة، فالبيانات تنتهي في {self._max_date}."
        main_alias, main_label, main_kind = next(c for c in cols if c[0] == plan["main"])
        if len(spec["periods"]) == 2:
            partial = f" {self._starts_late(spec['periods'][0])}".rstrip() + partial
            a, b = (r[main_alias] or 0 for r in rows)
            diff = f" بفرق {fmt(round(b - a, 2), main_kind)}" + (f" ({(b - a) / a * 100:+,.1f}%)" if a else "")
            p1, p2 = spec["periods"]
            return f"{main_label}{where}: {fmt(a, main_kind)} خلال {p1.text}، و{fmt(b, main_kind)} خلال {p2.text}،{diff}.{partial}"
        note = partial
        shared = [v for v in spec["filters"].get("customer", []) if v in self._shared_names()]
        if shared and not spec["dim"]:
            note += f" انتبه: عندك أكثر من زبون باسم {shared[0]}، والرقم لهم مع بعض."
        if spec["metric"].endswith("profit"):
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
        person = lambda row: f"{row[dim_alias]} - زبون رقم {row['رقم_الزبون']}" if row.get("رقم_الزبون") and row[dim_alias] in self._shared_names() else self._spoken(row[dim_alias], spec["dim"])  # noqa: E731
        text = f"{word} في {main_label}{where}: {person(top)} ({fmt(top[main_alias], main_kind)})."
        if len(ordered) > 1:
            text += f" يليه {person(ordered[1])} ({fmt(ordered[1][main_alias], main_kind)})."
        return text + note

    def _starts_late(self, period: _Period) -> str:
        """A year whose first months were never recorded makes the next one look like a huge rise."""
        late = self._min_date and period["start"] < self._min_date < period["end"]
        return f"انتبه: بيانات الفترة الأقدم بتبلش من {self._min_date}، فهي مش كاملة. " if late else ""

    def _nth_summary(self, spec, plan, rows, where, fmt) -> str:
        """"ثاني أكثر فرع": the rows stop at the place asked for, so the answer is the last one."""
        nth, cols = spec["nth"], plan["columns"]
        if len(rows) < nth:
            return f"ما في ترتيب رقم {nth}{where}: عدد النتائج {len(rows)} فقط."
        row = rows[nth - 1]
        key = plan.get("main") or {"margin": "هامش_الربح", "price": "سعر_البيع", "discount": "الخصم"}.get(spec["sort"], cols[-1][0])
        _, label, kind = next(c for c in cols if c[0] == key)
        name = f"الفاتورة رقم {row[cols[0][0]]}" if spec["metric"] == "invoice_list" else row[cols[0][0]]
        return f"الترتيب رقم {nth} من {'الأقل' if spec['low'] else 'الأعلى'} في {label}{where}: {name} ({fmt(row[key], kind)})."

    def _cards(self, spec, plan, rows, currency) -> List[Dict[str, str]]:
        colors = ["#48BB78", "#4299E1", "#ED8936", "#9F7AEA"]
        cols, cards = plan["columns"], []
        if len(rows) == 1 or spec["metric"] in ("lookup", "unsold", "invoice_list", "attribute"):
            pairs = [(label, self.format_value(rows[0][a], k, currency)) for a, label, k in cols if k != "text"]
            if len(rows) > 1:
                pairs = [("عدد النتائج", f"{len(rows):,}")]
        else:
            additive = {"revenue", "units", "discount", "profit", "stock", "stock_value", "stock_value_sale"}
            if spec["dim"] in ("branch", "payment", "month", "day", "customer", "weekday", "hour"):
                additive.add("invoices")
            keys = plan.get("keys", {})
            limited = spec["ranked"] and (spec["top_n"] or spec["dim"] in ("product", "customer", "day"))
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
