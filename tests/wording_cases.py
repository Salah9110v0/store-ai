"""Builds shop questions from interchangeable parts, each with its answer from hand-written SQL.

Nothing here imports the backend: the expected value must not come from the code being tested.
`pick` chooses one item from a list, so the same builder serves Hypothesis and a plain random sweep.
"""
import os
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Tuple

PC_STORE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "pc_store.db")

SALE = ("sales s JOIN branches b ON b.branch_id = s.branch_id JOIN customers cu ON cu.customer_id = s.customer_id "
        "JOIN (SELECT si2.sale_id, SUM(p2.cost_price * si2.quantity) AS cost FROM sale_items si2 "
        "JOIN products p2 ON p2.product_id = si2.product_id GROUP BY si2.sale_id) k ON k.sale_id = s.sale_id")
ITEM = ("sale_items si JOIN sales s ON s.sale_id = si.sale_id JOIN branches b ON b.branch_id = s.branch_id "
        "JOIN customers cu ON cu.customer_id = s.customer_id JOIN products p ON p.product_id = si.product_id "
        "JOIN categories c ON c.category_id = p.category_id")
STOCK = ("inventory i JOIN products p ON p.product_id = i.product_id JOIN branches b ON b.branch_id = i.branch_id "
         "JOIN categories c ON c.category_id = p.category_id")

# field -> [(wordings, SQL condition)]
PLACES = [
    (["بفرع إربد", "في فرع إربد", "فرع إربد", "بإربد"], "b.branch_id = 3"),
    (["بفرع العقبة", "فرع العقبة", "بالعقبة", "لفرع العقبة"], "b.branch_id = 2"),
    (["بفرع الجاردنز", "بالجاردنز", "فرع الجاردنز"], "b.branch_id = 1"),
    (["بفرع مرج الحمام", "بمرج الحمام"], "b.branch_id = 4"),
    (["بفروع عمان", "بعمان"], "b.branch_id IN (1, 4)"),
]
PAYMENTS = [
    (["كاش", "بالكاش"], "s.payment_method = 'كاش'"), (["بالفيزا", "فيزا"], "s.payment_method LIKE 'فيزا%'"),
    (["بكليك", "كليك"], "s.payment_method LIKE 'كليك%'"), (["بالتقسيط", "تقسيط"], "s.payment_method LIKE 'تقسيط%'"),
]
BUYERS = [
    (["للشركات"], "cu.customer_type = 'شركات وصالات'"), (["للأفراد"], "cu.customer_type = 'فردي'"),
    (["لزباين عمان", "لزبائن عمان"], "cu.city = 'عمان'"), (["لزباين الزرقاء", "لعملاء الزرقاء"], "cu.city = 'الزرقاء'"),
]
GOODS = [
    (["كروت الشاشة", "كروت شاشة"], "c.category_id = 1"), (["المعالجات", "معالجات"], "c.category_id = 2"),
    (["الرامات", "رامات"], "c.category_id = 4"), (["شاشات الألعاب"], "c.category_id = 10"),
    (["مزودات الطاقة"], "c.category_id = 6"), (["ASUS", "ماركة ASUS", "أسوس"], "p.brand = 'ASUS'"),
    (["سامسونج", "Samsung"], "p.brand = 'Samsung'"), (["انتل", "Intel"], "p.brand = 'Intel'"),
    (["سوني", "Sony"], "p.brand = 'Sony'"), (["MSI"], "p.brand = 'MSI'"),
]
FILTERS = {"place": PLACES, "payment": PAYMENTS, "buyer": BUYERS, "goods": GOODS}


def _between(start: str, end: str) -> str:
    return f"s.sale_date >= '{start}' AND s.sale_date < '{end}'"


# the last sale in the data is on 2026-11-15
PERIODS = [
    (["شهر 5", "بشهر 5", "بأيار", "شهر أيار", "خلال شهر 5"], _between("2026-05-01", "2026-06-01")),
    (["بشهر آب", "شهر 8", "بآب"], _between("2026-08-01", "2026-09-01")),
    (["شهر 12", "بشهر 12"], _between("2025-12-01", "2026-01-01")),
    (["الشهر الماضي", "الشهر اللي فات", "بالشهر الماضي"], _between("2026-10-01", "2026-11-01")),
    (["هالشهر", "هذا الشهر"], _between("2026-11-01", "2026-12-01")),
    (["آخر 7 أيام", "آخر أسبوع", "بآخر 7 أيام"], _between("2026-11-09", "2026-11-16")),
    (["آخر 30 يوم", "بآخر 30 يوم"], _between("2026-10-17", "2026-11-16")),
    (["آخر أسبوعين"], _between("2026-11-02", "2026-11-16")),
    (["مبارح", "امبارح"], _between("2026-11-14", "2026-11-15")),
    (["هالسنة", "سنة 2026"], _between("2026-01-01", "2027-01-01")),
    (["من 2026-03-01 إلى 2026-03-15", "بين 2026-03-01 و 2026-03-15"], _between("2026-03-01", "2026-03-16")),
]

# name -> (wordings, sale-level SQL, item-level SQL); None means the question makes no sense at that level
FIGURES: Dict[str, Tuple[List[str], Any, Any]] = {
    "revenue": (["كم مبيعات", "كم مبيعاتنا", "قديش المبيعات", "شو إجمالي المبيعات", "مبيعات", "المبيعات", "بكم بعنا"],
                "SUM(s.net_amount)", "SUM(si.subtotal)"),
    "invoices": (["كم فاتورة", "كم عدد الفواتير", "عدد الفواتير", "كم فاتورة عملنا", "قديش عدد الفواتير"],
                 "COUNT(*)", "COUNT(DISTINCT s.sale_id)"),
    "units": (["كم قطعة بعنا", "كم حبة بعنا", "عدد القطع المباعة"], "ITEM SUM(si.quantity)", "SUM(si.quantity)"),
    "discount": (["كم الخصومات", "إجمالي الخصومات", "كم خصم عملنا", "قديش الخصم"], "SUM(s.discount)", None),
    "profit": (["كم ربحنا", "كم أرباحنا", "كم الربح", "قديش ربحنا", "إجمالي الأرباح"],
               "SUM(s.net_amount - k.cost)", "SUM(si.subtotal - p.cost_price * si.quantity)"),
    "avg_invoice": (["متوسط الفاتورة", "معدل الفاتورة", "كم متوسط الفاتورة", "شو متوسط قيمة الفاتورة"], "AVG(s.net_amount)", None),
    "customers": (["كم زبون اشترى", "كم عميل اشترى", "عدد الزباين اللي اشتروا"],
                  "COUNT(DISTINCT s.customer_id)", "COUNT(DISTINCT s.customer_id)"),
    "avg_day": (["متوسط المبيعات اليومية", "معدل المبيعات باليوم"],
                "SUM(s.net_amount) / COUNT(DISTINCT substr(s.sale_date, 1, 10))", None),
}
# group -> (singular wordings, "each" wordings, SQL, field it would repeat)
GROUPS = {
    "branch": (["فرع"], ["كل فرع", "حسب الفرع", "لكل فرع"], "b.branch_name", "place"),
    "category": (["قسم"], ["كل قسم", "حسب القسم", "لكل قسم"], "c.category_name", "goods"),
    "brand": (["ماركة"], ["كل ماركة", "حسب الماركة"], "p.brand", "goods"),
    "payment": (["طريقة دفع"], ["كل طريقة دفع", "حسب طريقة الدفع"], "s.payment_method", "payment"),
    "customer": (["زبون", "عميل"], [], "cu.customer_name", "buyer"),
    "month": (["شهر"], ["كل شهر", "حسب الشهر"], "substr(s.sale_date, 1, 7)", "period"),
}
BREAKDOWN_WORDS = {"revenue": ["مبيعات", "المبيعات"], "invoices": ["عدد الفواتير"], "profit": ["أرباح", "الأرباح"], "units": ["عدد القطع المباعة"]}
RANK_WORDS = {"revenue": ["مبيعات", "مبيعاً", "مبيعا"], "profit": ["ربح", "أرباح"], "invoices": ["فواتير"]}

POLITE_START = ["", "", "", "بدي أعرف ", "لو سمحت ", "احكيلي ", "طيب "]
END = ["", "؟", " ؟", "؟؟"]
# words that change the meaning: the figures engine must not answer as if they were not there
TWISTS = [
    "المرتجعة", "الملغية", "المؤجلة", "للموظفين", "بعد العيد", "برمضان", "أونلاين", "بالتوصيل", "المتوقعة",
    "ما عدا المرتجعة", "بدون الضريبة", "غير المدفوعة", "إلا الموظفين",
]
LEFT_OUT = [("إربد", "b.branch_id <> 3"), ("فرع العقبة", "b.branch_id <> 2"), ("عمان", "b.branch_id NOT IN (1, 4)"),
            ("الكاش", "s.payment_method <> 'كاش'"), ("التقسيط", "s.payment_method NOT LIKE 'تقسيط%'")]


@dataclass
class Case:
    question: str
    kind: str
    expected: Any
    compare: str  # value, first, rows, refuse
    parts: Dict[str, Any] = field(default_factory=dict)


def run(sql: str) -> List[tuple]:
    conn = sqlite3.connect(f"file:{PC_STORE}?mode=ro", uri=True)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def _filters(pick: Callable, allowed: List[str], most: int = 2) -> Tuple[Dict[str, str], List[str]]:
    """Up to `most` filters on different fields: {field: wording} and their SQL conditions."""
    chosen, conds = {}, []
    for _ in range(pick(list(range(most + 1)))):
        name = pick(allowed)
        if name in chosen:
            continue
        words, cond = pick(FILTERS[name])
        chosen[name] = pick(words)
        conds.append(cond)
    return chosen, conds


def _order(pick: Callable, head: str, middle: List[str], period: str) -> str:
    """The period may come first, last, or right after the figure."""
    layout = pick(["last", "last", "first", "after"]) if period else "last"
    if layout == "first":
        return " ".join([period, head, *middle])
    if layout == "after" and middle:
        return " ".join([head, period, *middle])
    return " ".join(x for x in [head, *middle, period] if x)


def _spelling(text: str, pick: Callable) -> str:
    """Ways people really type the same words."""
    style = pick(["plain"] * 5 + ["no_hamza", "taa", "digits", "tatweel", "spaces"])
    if style == "no_hamza":
        return text.translate(str.maketrans("أإآ", "ااا"))
    if style == "taa":
        return text.replace("ة ", "ه ").replace("ى ", "ي ")
    if style == "digits":
        return text.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
    if style == "tatweel":
        return text.replace("مبيعات", "مبيـــعات").replace("فرع", "فـــرع")
    return text.replace(" ", "  ") if style == "spaces" else text


def _finish(pick: Callable, text: str) -> str:
    return _spelling(pick(POLITE_START) + text + pick(END), pick)


def _source(expr_sale: Any, expr_item: Any, item_level: bool) -> Tuple[str, str]:
    if item_level:
        return expr_item, ITEM
    return (expr_sale[5:], ITEM) if str(expr_sale).startswith("ITEM ") else (expr_sale, SALE)


def _period(pick: Callable) -> Tuple[str, List[str]]:
    if not pick([True, True, False]):
        return "", []
    words, cond = pick(PERIODS)
    return pick(words), [cond]


def _by(expr: str) -> str:
    """Two customers can share a name, so customers are grouped by their number."""
    return "cu.customer_id" if expr == "cu.customer_name" else "1"


def _where(conds: List[str]) -> str:
    return f" WHERE {' AND '.join(conds)}" if conds else ""


def figure_case(pick: Callable) -> Case:
    name = pick(list(FIGURES))
    words, sale, item = FIGURES[name]
    allowed = ["place", "payment", "buyer"] + (["goods"] if item else [])
    if name == "customers":
        allowed.remove("buyer")
    chosen, conds = _filters(pick, allowed)
    period, when = _period(pick)
    expr, base = _source(sale, item, "goods" in chosen)
    expected = run(f"SELECT {expr} FROM {base}{_where(conds + when)}")[0][0]
    goods = chosen.pop("goods", "")
    link = "من " if goods and name in ("units", "profit", "customers", "invoices") else ""
    middle = ([link + goods] if goods else []) + list(chosen.values())
    return Case(_finish(pick, _order(pick, pick(words), middle, period)), f"figure:{name}", expected, "value")


def rank_case(pick: Callable) -> Case:
    group = pick([g for g in GROUPS])
    single, _, expr, repeats = GROUPS[group]
    measure = pick(["revenue", "revenue", "profit", "invoices"])
    low = pick([False, False, True])
    chosen, conds = _filters(pick, [f for f in ("place", "payment", "goods") if f != repeats], 1)
    period, when = ("", []) if repeats == "period" else _period(pick)
    item_level = group in ("category", "brand") or "goods" in chosen
    value, base = _source(FIGURES[measure][1], FIGURES[measure][2], item_level)
    rows = run(f"SELECT {expr}, {value} v FROM {base}{_where(conds + when)} GROUP BY {_by(expr)} ORDER BY v {'ASC' if low else 'DESC'}")
    best = {r[0] for r in rows if abs(r[1] - rows[0][1]) < 0.005}
    head = f"{pick(['', 'شو ', 'مين '])}{pick(['أقل', 'أضعف'] if low else ['أكثر', 'أعلى'])} {pick(single)} {pick(RANK_WORDS[measure])}"
    return Case(_finish(pick, _order(pick, head, list(chosen.values()), period)), f"rank:{group}:{measure}", best, "first")


def breakdown_case(pick: Callable) -> Case:
    group = pick([g for g in GROUPS if GROUPS[g][1]])
    _, each, expr, repeats = GROUPS[group]
    measure = pick(list(BREAKDOWN_WORDS))
    chosen, conds = _filters(pick, [f for f in ("place", "payment", "goods") if f != repeats], 1)
    period, when = ("", []) if repeats == "period" else _period(pick)
    value, base = _source(FIGURES[measure][1], FIGURES[measure][2], group in ("category", "brand") or "goods" in chosen)
    rows = run(f"SELECT {expr}, {value} FROM {base}{_where(conds + when)} GROUP BY 1")
    head = f"{pick(BREAKDOWN_WORDS[measure])} {pick(each)}"
    return Case(_finish(pick, _order(pick, head, list(chosen.values()), period)), f"each:{group}:{measure}", dict(rows), "rows")


def invoice_size_case(pick: Callable) -> Case:
    amount = pick([50, 100, 500, 1000, 5000])
    words, op = pick([(["فوق", "أكثر من", "أكبر من"], ">"), (["تحت", "أقل من"], "<")])
    chosen, conds = _filters(pick, ["place", "payment", "buyer"], 1)
    period, when = _period(pick)
    expected = run(f"SELECT COUNT(*) FROM {SALE}{_where(conds + when + [f's.net_amount {op} {amount}'])}")[0][0]
    head = f"{pick(['كم فاتورة', 'كم عدد الفواتير', 'عدد الفواتير اللي'])} {pick(words)} {amount}{pick(['', ' دينار'])}"
    return Case(_finish(pick, _order(pick, head, list(chosen.values()), period)), "invoice_size", expected, "value")


def stock_case(pick: Callable) -> Case:
    words, cond = pick(GOODS)
    goods, conds = pick(words), [cond]
    asks = pick(["pieces", "kinds", "dearest", "cheapest", "average"])
    place = ""
    if asks == "pieces" and pick([True, False]):
        place_words, place_cond = pick(PLACES)
        place, conds = pick(place_words), conds + [place_cond]
    products = "products p JOIN categories c ON c.category_id = p.category_id"
    if asks == "pieces":
        text = pick([f"كم قطعة عنا من {goods}", f"كم قطعة متوفرة من {goods}", f"كم قطعة بالمخزون من {goods}", f"كم {goods} بالمخزون"])
        return Case(_finish(pick, f"{text} {place}".strip()), "stock:pieces", run(f"SELECT SUM(i.quantity) FROM {STOCK}{_where(conds)}")[0][0], "value")
    if asks == "kinds":
        text = pick([f"كم صنف عنا من {goods}", f"كم منتج عنا من {goods}", f"كم عدد أصناف {goods}"])
        return Case(_finish(pick, text), "stock:kinds", run(f"SELECT COUNT(*) FROM {products}{_where(conds)}")[0][0], "value")
    if asks == "average":
        text = pick([f"متوسط سعر {goods}", f"شو معدل أسعار {goods}", f"كم متوسط سعر {goods}"])
        return Case(_finish(pick, text), "stock:average", run(f"SELECT AVG(p.selling_price) FROM {products}{_where(conds)}")[0][0], "value")
    low = asks == "cheapest"
    rows = run(f"SELECT p.product_name, p.selling_price FROM {products}{_where(conds)} ORDER BY 2 {'ASC' if low else 'DESC'}")
    text = f"{pick(['شو ', ''])}{'أرخص' if low else 'أغلى'} {pick(['منتج', 'صنف'])} من {goods}"
    return Case(_finish(pick, text), f"stock:{asks}", {r[0] for r in rows if r[1] == rows[0][1]}, "first")


def share_case(pick: Callable) -> Case:
    words, cond = pick(FILTERS[pick(["place", "payment"])])
    period, when = _period(pick)
    share = run(f"SELECT 100.0 * SUM(CASE WHEN {cond} THEN s.net_amount ELSE 0 END) / SUM(s.net_amount) FROM {SALE}{_where(when)}")[0][0]
    head = f"{pick(['كم نسبة مبيعات', 'نسبة مبيعات', 'شو نسبة مبيعات'])} {pick(words)}{pick(['', ' من المبيعات', ' من إجمالي المبيعات'])}"
    if pick([True, False, False]):
        head = f"{pick(['كم نسبة', 'كم بيشكل', 'شو نسبة'])} {pick(words)} من {pick(['مبيعاتنا', 'المبيعات'])}"
    return Case(_finish(pick, _order(pick, head, [], period)), "share", share, "value")


def compare_case(pick: Callable) -> Case:
    a, b = pick([(5, 6), (7, 8), (3, 9), (8, 10)])
    chosen, conds = _filters(pick, ["place", "payment"], 1)
    months = {f"2026-{m:02d}": run(f"SELECT SUM(s.net_amount) FROM {SALE}{_where(conds + [_between(f'2026-{m:02d}-01', f'2026-{m + 1:02d}-01')])}")[0][0]
              for m in (a, b)}
    head = pick([f"قارن مبيعات شهر {a} مع شهر {b}", f"قارن مبيعات شهر {a} بشهر {b}", f"الفرق بين مبيعات شهر {a} وشهر {b}", f"مقارنة مبيعات شهر {a} و {b}"])
    return Case(_finish(pick, _order(pick, head, list(chosen.values()), "")), "compare", months, "rows")


def twist_case(pick: Callable) -> Case:
    """A figure plus a word the data cannot honour."""
    name = pick(["revenue", "invoices", "profit", "units"])
    twist = pick(TWISTS)
    period, _ = _period(pick)
    return Case(_finish(pick, _order(pick, pick(FIGURES[name][0]), [twist], period)), f"twist:{twist}", None, "refuse")


def _month_span(a: int, b: int) -> str:
    return _between(f"2026-{a:02d}-01", f"2026-{b + 1:02d}-01")


def span_case(pick: Callable) -> Case:
    """Periods that are easy to read as something shorter or longer."""
    words, cond = pick([
        (["من شهر 5 لشهر 7", "من شهر 5 إلى شهر 7", "بين شهر 5 وشهر 7", "من شهر 5 لـ 7", "بين شهر 5 و 7"], _month_span(5, 7)),
        (["من شهر 3 لشهر 6", "من شهر 3 حتى شهر 6", "من آذار لحزيران"], _month_span(3, 6)),
        (["بعد شهر 8", "من بعد شهر 8"], _between("2026-09-01", "2027-01-01")),
        (["من بداية السنة", "من أول السنة"], _between("2026-01-01", "2027-01-01")),
        (["بأول أسبوع من شهر 10", "أول 7 أيام من شهر 10"], _between("2026-10-01", "2026-10-08")),
        (["بأول 10 أيام من شهر 10", "أول عشر أيام بشهر 10"], _between("2026-10-01", "2026-10-11")),
        (["السنة الماضية", "سنة 2025"], _between("2025-01-01", "2026-01-01")),
        (["قبل شهر 3"], "s.sale_date < '2026-03-01'"),
        (["يوم 2026-10-20", "بتاريخ 2026-10-20"], _between("2026-10-20", "2026-10-21")),
        (["بالربع الثالث", "بالربع الثالث من السنة"], _month_span(7, 9)),
        (["بالنصف الأول من السنة"], _month_span(1, 6)),
    ])
    name = pick(["revenue", "invoices", "profit"])
    chosen, conds = _filters(pick, ["place", "payment"], 1)
    expected = run(f"SELECT {FIGURES[name][1]} FROM {SALE}{_where(conds + [cond])}")[0][0]
    return Case(_finish(pick, _order(pick, pick(FIGURES[name][0]), list(chosen.values()), pick(words))), "span", expected, "value")


def pair_case(pick: Callable) -> Case:
    """Two values of one field, or two months: side by side or added up are both fair answers."""
    name = pick(["revenue", "invoices", "profit"])
    words, cond = pick([
        (["إربد والعقبة", "فرع إربد وفرع العقبة", "بإربد والعقبة"], "b.branch_id IN (2, 3)"),
        (["الجاردنز ومرج الحمام"], "b.branch_id IN (1, 4)"),
        (["كاش وفيزا", "بالكاش والفيزا"], "(s.payment_method = 'كاش' OR s.payment_method LIKE 'فيزا%')"),
        (["شهر 5 وشهر 6", "شهر 5 و 6", "بشهري 5 و 6"], _month_span(5, 6)),
        (["بإربد بشهر 5 وشهر 6"], f"b.branch_id = 3 AND {_month_span(5, 6)}"),
        (["بإربد كاش وفيزا"], "b.branch_id = 3 AND (s.payment_method = 'كاش' OR s.payment_method LIKE 'فيزا%')"),
    ])
    expected = run(f"SELECT {FIGURES[name][1]} FROM {SALE} WHERE {cond}")[0][0]
    return Case(_finish(pick, f"{pick(FIGURES[name][0])} {pick(words)}"), "pair", expected, "total")


def top_n_case(pick: Callable) -> Case:
    n = pick([2, 3, 5])
    plural, expr, value, base, measure = pick([
        ("فروع", "b.branch_name", "SUM(s.net_amount)", SALE, "مبيعات"), ("زباين", "cu.customer_name", "SUM(s.net_amount)", SALE, "مبيعات"),
        ("أقسام", "c.category_name", "SUM(si.subtotal)", ITEM, "مبيعات"), ("ماركات", "p.brand", "SUM(si.subtotal)", ITEM, "مبيعات"),
        ("أصناف", "p.product_name", "SUM(si.quantity)", ITEM, "مبيعاً"), ("شهور", "substr(s.sale_date, 1, 7)", "SUM(s.net_amount)", SALE, "مبيعات"),
    ])
    low = pick([False, False, True])
    period, when = ("", []) if plural == "شهور" else _period(pick)
    rows = run(f"SELECT {expr}, {value} v FROM {base}{_where(when)} GROUP BY {_by(expr)} ORDER BY v {'ASC' if low else 'DESC'}")
    head = f"{pick(['', 'اعطيني ', 'شو '])}{pick(['أقل', 'أضعف'] if low else ['أعلى', 'أكثر', 'أفضل'])} {n} {plural} {measure}"
    return Case(_finish(pick, _order(pick, head, [], period)), f"top:{plural}", [round(float(r[1]), 2) for r in rows[:n]], "ordered")


def ordinal_case(pick: Callable) -> Case:
    word, at = pick([("ثاني", 1), ("ثالث", 2)])
    single, expr = pick([("فرع", "b.branch_name"), ("زبون", "cu.customer_name"), ("طريقة دفع", "s.payment_method"), ("شهر", "substr(s.sale_date, 1, 7)")])
    rows = run(f"SELECT {expr}, SUM(s.net_amount) v FROM {SALE} GROUP BY {_by(expr)} ORDER BY v DESC")
    text = pick([f"{word} أكثر {single} مبيعات", f"مين {word} أعلى {single} بالمبيعات", f"{word} أفضل {single} مبيعاً"])
    return Case(_finish(pick, text), "ordinal", {rows[at][0]}, "last")


def weekday_case(pick: Callable) -> Case:
    day, number = pick([("الجمعة", 5), ("السبت", 6), ("الخميس", 4), ("الأحد", 0), ("الاثنين", 1)])
    name = pick(["revenue", "invoices", "profit"])
    chosen, conds = _filters(pick, ["place", "payment"], 1)
    expected = run(f"SELECT {FIGURES[name][1]} FROM {SALE}{_where(conds + [f'CAST(strftime(chr, s.sale_date) AS INTEGER) = {number}'.replace('chr', repr('%w'))])}")[0][0]
    text = " ".join([pick(FIGURES[name][0]), pick([f"يوم {day}", f"أيام {day}", f"بيوم {day}"]), *chosen.values()])
    return Case(_finish(pick, text), "weekday", expected, "value")


def threshold_case(pick: Callable) -> Case:
    """A number that limits items, customers or branches, not invoices."""
    text, sql = pick([
        ("كم صنف سعره فوق 500", "SELECT COUNT(*) FROM products WHERE selling_price > 500"),
        ("كم منتج سعره أقل من 50 دينار", "SELECT COUNT(*) FROM products WHERE selling_price < 50"),
        ("كم صنف بعنا منه أكثر من 400 قطعة", "SELECT COUNT(*) FROM (SELECT 1 FROM sale_items GROUP BY product_id HAVING SUM(quantity) > 400)"),
        ("كم زبون اشترى بأكثر من 50000 دينار", "SELECT COUNT(*) FROM (SELECT 1 FROM sales GROUP BY customer_id HAVING SUM(net_amount) > 50000)"),
        ("كم زبون اشترى أكثر من 30 مرة", "SELECT COUNT(*) FROM (SELECT 1 FROM sales GROUP BY customer_id HAVING COUNT(*) > 30)"),
        ("كم زبون عنده أكثر من 30 فاتورة", "SELECT COUNT(*) FROM (SELECT 1 FROM sales GROUP BY customer_id HAVING COUNT(*) > 30)"),
        ("كم فاتورة فيها أكثر من 3 قطع", "SELECT COUNT(*) FROM (SELECT 1 FROM sale_items GROUP BY sale_id HAVING SUM(quantity) > 3)"),
        ("كم فاتورة فيها أكثر من صنف", "SELECT COUNT(*) FROM (SELECT 1 FROM sale_items GROUP BY sale_id HAVING COUNT(DISTINCT product_id) > 1)"),
        ("كم فرع مبيعاته فوق 900000", "SELECT COUNT(*) FROM (SELECT 1 FROM sales GROUP BY branch_id HAVING SUM(net_amount) > 900000)"),
        ("كم صنف باقي منه أقل من 10 قطع", "SELECT COUNT(*) FROM (SELECT 1 FROM inventory GROUP BY product_id HAVING SUM(quantity) < 10)"),
        ("كم فاتورة بين 100 و 500 دينار", "SELECT COUNT(*) FROM sales WHERE net_amount BETWEEN 100 AND 500"),
        ("كم فاتورة خصمها أكثر من 50 دينار", "SELECT COUNT(*) FROM sales WHERE discount > 50"),
    ])
    return Case(_finish(pick, text), "threshold", run(sql)[0][0], "value")


def exclusion_case(pick: Callable) -> Case:
    name = pick(["revenue", "invoices", "profit", "units", "discount"])
    words, cond = pick(LEFT_OUT)
    period, when = _period(pick)
    expr, base = _source(FIGURES[name][1], FIGURES[name][2], False)
    expected = run(f"SELECT {expr} FROM {base}{_where([cond] + when)}")[0][0]
    link = pick(["ما عدا", "غير", "إلا", "بدون", "باستثناء", "عدا"])
    return Case(_finish(pick, _order(pick, pick(FIGURES[name][0]), [f"{link} {words}"], period)), "exclusion", expected, "value")


def clock_case(pick: Callable) -> Case:
    """Hours and seasons: the shop opens at 9, so "6" without more detail is the evening."""
    hour = "CAST(substr(s.sale_date, 12, 2) AS INTEGER)"
    words, cond = pick([
        (["الصبح", "قبل الظهر"], f"{hour} < 12"), (["بالليل", "المسا"], f"{hour} >= 18"), (["بعد الظهر"], f"{hour} BETWEEN 12 AND 17"),
        (["بين الساعة 6 و 9", "من الساعة 6 للساعة 9 المسا", "بين الساعة 6 و 9 المسا"], f"{hour} BETWEEN 18 AND 20"),
        (["بعد الساعة 8"], f"{hour} >= 20"), (["قبل الساعة 11 الصبح"], f"{hour} < 11"),
        (["بالشتا", "بفصل الشتاء"], _between("2025-12-01", "2026-03-01")), (["بالصيف"], _between("2026-06-01", "2026-09-01")),
    ])
    name = pick(["revenue", "invoices", "profit", "units"])
    chosen, conds = _filters(pick, ["place", "payment"], 1)
    expr, base = _source(FIGURES[name][1], FIGURES[name][2], False)
    expected = run(f"SELECT {expr} FROM {base}{_where(conds + [cond])}")[0][0]
    return Case(_finish(pick, " ".join([pick(FIGURES[name][0]), *chosen.values(), pick(words)])), "clock", expected, "value")


def daily_case(pick: Callable) -> Case:
    text, sql = pick([
        (["متوسط ربحنا باليوم", "معدل الربح اليومي"], "SUM(s.net_amount - k.cost)"),
        (["متوسط عدد الفواتير باليوم", "كم معدل الفواتير اليومي"], "COUNT(*)"),
        (["متوسط المبيعات باليوم"], "SUM(s.net_amount)"),
        (["كم قطعة بنبيع باليوم تقريبا", "متوسط عدد القطع المباعة باليوم"], "(SELECT SUM(quantity) FROM sale_items)"),
    ])
    return Case(_finish(pick, pick(text)), "daily", run(f"SELECT {sql} * 1.0 / COUNT(DISTINCT substr(s.sale_date, 1, 10)) FROM {SALE}")[0][0], "value")


def negation_case(pick: Callable) -> Case:
    text, sql = pick([
        ("كم فاتورة مش كاش", "SELECT COUNT(*) FROM sales WHERE payment_method <> 'كاش'"),
        ("كم فاتورة ما اندفعت كاش", "SELECT COUNT(*) FROM sales WHERE payment_method <> 'كاش'"),
        ("كم زبون ما اشترى من إربد", "SELECT COUNT(*) FROM customers WHERE customer_id NOT IN (SELECT customer_id FROM sales WHERE branch_id = 3)"),
        ("كم زبون ما اشترى كاش", "SELECT COUNT(*) FROM customers WHERE customer_id NOT IN (SELECT customer_id FROM sales WHERE payment_method = 'كاش')"),
        ("كم زبون من العقبة ما اشترى بشهر 10", "SELECT COUNT(*) FROM customers WHERE city = 'العقبة' AND customer_id NOT IN (SELECT customer_id FROM sales WHERE sale_date LIKE '2026-10%')"),
        ("كم مبيعات الفروع غير العقبة", "SELECT SUM(net_amount) FROM sales WHERE branch_id <> 2"),
        ("مبيعاتنا بدون العقبة", "SELECT SUM(net_amount) FROM sales WHERE branch_id <> 2"),
        ("كم فاتورة بدون خصم", "SELECT COUNT(*) FROM sales WHERE discount = 0"),
        ("مبيعاتنا قبل الخصم", "SELECT SUM(total_amount) FROM sales"),
        ("كم مبيعاتنا بدون الخصم", "SELECT SUM(total_amount) FROM sales"),
    ])
    return Case(_finish(pick, text), "negation", run(sql)[0][0], "value")


ITEMS = [(["RTX 4090", "كرت RTX 4090"], "RTX 4090"), (["RTX 4080"], "RTX 4080"), (["i7 14700K", "معالج 14700K"], "14700K"), (["PlayStation 5 Slim"], None)]


def item_case(pick: Callable) -> Case:
    words, like = pick(ITEMS[:3])
    name, cond = pick(words), f"p.product_name LIKE '%{like}%'"
    ask = pick(["sold", "revenue", "price", "left", "left_at"])
    period, when = _period(pick) if ask in ("sold", "revenue") else ("", [])
    if ask == "sold":
        text, sql = pick(["كم بعنا", "كم قطعة بعنا من", "كم حبة انباع من"]), f"SELECT SUM(si.quantity) FROM {ITEM}{_where([cond] + when)}"
    elif ask == "revenue":
        text, sql = pick(["كم مبيعات", "بكم بعنا"]), f"SELECT SUM(si.subtotal) FROM {ITEM}{_where([cond] + when)}"
    elif ask == "price":
        text, sql = pick(["كم سعر", "شو سعر", "بكم"]), f"SELECT p.selling_price FROM products p WHERE {cond}"
        return Case(_finish(pick, f"{text} {name}"), "item:price", run(sql)[0][0], "cell")
    else:
        place, conds = "", [cond]
        if ask == "left_at":
            place_words, place_cond = pick(PLACES)
            place, conds = " " + pick(place_words), conds + [place_cond]
        text = pick(["كم باقي من", "كم ضايل من", "كم قطعة عنا من"])
        return Case(_finish(pick, f"{text} {name}{place}"), "item:left", run(f"SELECT SUM(i.quantity) FROM {STOCK}{_where(conds)}")[0][0], "value")
    return Case(_finish(pick, f"{text} {name} {period}".strip()), f"item:{ask}", run(sql)[0][0], "value")


HARD = [span_case, pair_case, top_n_case, ordinal_case, weekday_case, exclusion_case, clock_case, daily_case, threshold_case, negation_case, item_case]
BUILDERS = [figure_case, figure_case, figure_case, rank_case, rank_case, breakdown_case, invoice_size_case, stock_case, share_case, compare_case, twist_case] + HARD * 2


def build(pick: Callable) -> Case:
    return pick(BUILDERS)(pick)


def verdict(case: Case, answer: Any) -> str:
    """right, wrong, or passed (the engine left the question to the model)."""
    if answer is None:
        return "passed"
    if case.compare == "refuse":
        return "wrong"
    rows, main = answer["rows"], answer["main"]
    close = lambda x, y: abs(float(x or 0) - float(y or 0)) <= 0.011  # noqa: E731
    if case.compare == "value":
        if not rows:
            return "right" if not case.expected else "wrong"
        return "right" if len(rows) == 1 and main in rows[0] and close(rows[0][main], case.expected) else "wrong"
    if case.compare == "total":
        return "right" if close(sum(float(r.get(main) or 0) for r in rows), case.expected) else "wrong"
    if case.compare == "cell":
        return "right" if len(rows) == 1 and any(isinstance(v, (int, float)) and close(v, case.expected) for v in rows[0].values()) else "wrong"
    if case.compare == "ordered":
        return "right" if len(rows) == len(case.expected) and all(close(r.get(main), v) for r, v in zip(rows, case.expected)) else "wrong"
    if case.compare == "last":
        return "right" if rows and next(iter(rows[-1].values())) in case.expected and next(iter(case.expected)) in answer["summary"] else "wrong"
    if case.compare == "first":
        return "right" if rows and next(iter(rows[0].values())) in case.expected else "wrong" if rows or case.expected else "right"
    got = {next(iter(r.values())): r.get(main) for r in rows}
    return "right" if set(got) == set(case.expected) and all(close(got[k], v) for k, v in case.expected.items()) else "wrong"
