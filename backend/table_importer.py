"""Reads Excel/CSV exports of any shop program into clean tables with the column names the app understands.

Shop programs write reports for people, not for programs: titles above the table, total rows inside it,
"1,250.00 د.أ" as text, Arabic digits, day-first dates, and a different name for every column.
Everything that is changed is recorded in ImportedTable.notes, so the user can see it.
"""
import csv
import io
import os
import re
from dataclasses import dataclass, field
from itertools import combinations
from string import ascii_letters
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from backend.arabic_text import normalize_arabic

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")
ENCODINGS = ("utf-8-sig", "cp1256", "latin1")  # latin1 accepts anything, so it must stay last
HEADER_SCAN_ROWS = 30

# The canonical name of every role, as the rest of the app knows it
ROLE_NAMES = {
    "invoice": "رقم_الفاتورة", "date": "تاريخ_البيع", "time": "الوقت", "customer": "العميل", "product": "اسم_الصنف",
    "code": "كود_الصنف", "category": "التصنيف", "dept": "القسم", "brand": "الماركة", "branch": "الفرع",
    "payment": "طريقة_الدفع", "qty": "الكمية", "unit_price": "سعر_الوحدة", "total": "إجمالي_المبلغ",
    "net": "صافي_المبلغ", "discount": "الخصم", "cost": "سعر_التكلفة", "profit": "الربح", "stock": "الكمية_المتوفرة",
    "min_level": "حد_الأمان", "doc_type": "نوع_الحركة", "employee": "الموظف", "supplier": "المورد", "city": "المدينة",
    "size": "المقاس", "color": "اللون", "invoice_count": "عدد_الفواتير",
}
# Names the app already understands stay as they are in the file
_KNOWN_NAMES = set(ROLE_NAMES.values()) | set("""اسم_الموديل كود_القطعة سعر_البيع المخزون invoice_number sale_date customer_name
product_name product_code category_name department brand branch_name payment_method quantity unit_price total_amount net_amount
discount cost_price selling_price stock min_reorder_level city size color""".split())
ROLE_LABELS = {
    "": "بدون تحديد", "invoice": "رقم الفاتورة", "date": "تاريخ البيع", "time": "الوقت", "customer": "العميل",
    "product": "اسم الصنف", "code": "كود الصنف", "category": "التصنيف", "dept": "القسم", "brand": "الماركة",
    "branch": "الفرع", "payment": "طريقة الدفع", "qty": "الكمية المباعة", "unit_price": "سعر الوحدة",
    "total": "إجمالي السطر", "net": "الصافي بعد الخصم", "discount": "الخصم", "cost": "سعر التكلفة", "profit": "الربح",
    "stock": "الكمية بالمخزون", "min_level": "حد الطلب", "doc_type": "نوع الحركة (بيع / مرتجع)", "employee": "الموظف",
    "supplier": "المورد", "city": "المدينة", "size": "المقاس", "color": "اللون", "invoice_count": "عدد الفواتير (ملخص يومي)",
}

# Patterns are matched against the normalised header: no "ال", one space between words, ه instead of ة.
# The first matching pattern of the first role in this order wins, so specific names come before general ones.
_ROLE_PATTERNS: List[Tuple[str, str]] = [
    ("invoice_count", r"عدد (?:فواتير|طلبات|حركات|عمليات)|(?:number|no|count) of (?:invoices|orders|sales)|(?:invoices|orders|transactions)(?: count)?"),
    ("phone", r"هاتف|موبايل|جوال|تلفون|phone|mobile|tel"),
    ("tax", r"(?:(?:قيمه|مبلغ|نسبه) )?ضريبه(?: \w+)*|vat(?: \w+)?|(?:sales )?tax(?: \w+)?"),
    ("notes", r"ملاحظ\w*|notes?|remarks?"),
    ("doc_type", r"نوع (?:فاتوره|حركه|سند|مستند|عمليه)|حاله (?:فاتوره|طلب)|(?:doc|document|transaction|trans|invoice|order|sale)(?: type| status)|حركه"),
    ("min_level", r"حد (?:امان|طلب|ادني|اعاده طلب)|حد ادني.*|(?:min|minimum)(?: \w+)*|reorder(?: \w+)*|نقطه (?:اعاده )?طلب"),
    ("payment", r"(?:طريقه|نوع|وسيله|اسلوب) دفع|pay(?:ment)?(?: (?:method|type|mode|way|name|kind|status))?|tender(?: type)?"),
    ("time", r"وقت(?: \w+)?|ساعه(?: \w+)?|(?:\w+ )?time"),
    ("date", r"(?!.*(?:انتهاء|صلاحيه|استحقاق|ميلاد|expir|due|birth))(?:تاريخ(?: \w+)*|(?:\w+ )*date|date(?: \w+)*)|يوم|created(?: at)?|timestamp|datetime"),
    ("invoice", r"(?:رقم|كود|رمز) (?:فاتوره|سند|طلب|طلبيه|حركه|مستند|عمليه|وصل|ايصال)|فاتوره(?: رقم)?|(?:invoice|order|receipt|bill|transaction|trans|ticket|sale|doc|document)(?: (?:no|number|num|id|code|ref))?|inv(?: no| number)?"),
    ("customer", r"(?:اسم )?(?:عميل|زبون|مشتري)(?: \w+)?|(?:customer|client|buyer)(?: name)?"),
    ("supplier", r"(?:اسم )?(?:مورد|تاجر)|(?:supplier|vendor)(?: name)?"),
    ("employee", r"(?:اسم )?(?:موظف|بائع|مندوب|كاشير|مستخدم)|(?:cashier|employee|salesman|sales ?person|seller|user)(?: name)?"),
    ("code", r"(?:كود|رمز|رقم) (?:صنف|ماده|منتج|سلعه|قطعه|موديل)|باركود|كود|رمز|(?:item|product) (?:code|no|number|id)|sku|barcode|code|upc"),
    ("category", r"(?:اسم )?(?:تصنيف|مجموعه|فئه)(?: (?:صنف|ماده|منتج))?|(?:صنف|قسم) رئيسي|(?:نوع|عائله|مجموعه) (?:صنف|ماده|منتج)|(?:item |product )?(?:category|group|class|family)(?: name)?"),
    ("dept", r"(?:اسم )?قسم|department|dept|section"),
    ("brand", r"(?:اسم )?(?:ماركه|علامه تجاريه|براند)|شركه (?:مصنعه|منتجه)|brand(?: name)?|manufacturer"),
    ("branch", r"(?:اسم )?(?:فرع|محل|معرض|متجر|مستودع|مخزن)|(?:branch|store|shop|location|warehouse|outlet)(?: name)?"),
    ("city", r"مدينه|محافظه|city"),
    ("size", r"مقاس|قياس|size"),
    ("color", r"لون|colou?r"),
    ("net", r"صافي(?: \w+)*|(?:مبلغ|قيمه|اجمالي|سعر) (?:صافي|نهائي|بعد (?:خصم|ضريبه))|net(?: \w+)*|(?:مبلغ )?مستحق|grand total"),
    ("discount", r"(?:قيمه |مبلغ |اجمالي )?خصم|(?:total |invoice |line |unit price |item )?discount(?: amount| value| percent| percentage| pct| rate)?|disc|نسبه خصم"),
    ("profit", r"(?:صافي |اجمالي |قيمه |هامش )?ربح|ارباح|profit|margin"),
    ("cost", r"(?:سعر |متوسط )?(?:تكلفه|كلفه|شراء|راس مال)(?: \w+)?|(?:unit |item |avg |average |last |standard )?cost(?: price)?|(?:last |average )?purchase price|buy(?:ing)? price|(?:average|standard) price"),
    ("unit_price", r"سعر(?: (?:وحده|بيع|مفرد|افرادي|قطعه|صنف|ماده|حبه|مستهلك|مفرق|واحد))?|افرادي|(?:unit |selling |sell |sale |sales |retail |item |list )?price|price unit|retail|rate"),
    ("total", r"(?:price )?(?:sub ?)?total|amount total|(?:اجمالي|مجموع|قيمه|مبلغ|حاصل)(?: (?:اجمالي|كلي|مبلغ|سعر|سطر|فاتوره|مبيعات|بيع|مبيع|قيمه|طلب))?|(?:line |sub ?|sales |total |invoice |order )?(?:total|amount|value)(?: (?:price|amount|sales|value))?|sales|revenue|extended price|مبيعات"),
    ("stock", r"(?:units?|quantity|qty) (?:in stock|on hand)|رصيد(?: (?:حالي|مخزون|متوفر|كميه))?|مخزون(?: حالي)?|كميه (?:متوفره|حاليه|متاحه|مخزون|متبقيه|موجوده)|متوفر|متبقي|(?:in |current |available )?stock(?: qty| quantity| level)?|on hand(?: qty)?|(?:qty|quantity) available|available(?: qty)?|(?:qty |quantity |stock |current )?balance"),
    ("qty", r"(?:order|sale|sales|sold|invoice|item) (?:qty|quantity)|كميه(?: (?:مباعه|بيع|مبيعه|مبيعات))?|عدد(?: (?:قطع|وحدات|حبات|اصناف مباعه))?|مباع|(?:sold |sales )?(?:qty|quantity)(?: sold)?|units?(?: sold)?|(?:unit|units) sales?|sales? units?|pcs|pieces"),
    ("product", r"(?:اسم |وصف |بيان )?(?:صنف|ماده|منتج|سلعه|قطعه|موديل|بضاعه)|بيان|وصف|(?:item|product|article|goods|model)(?: (?:name|description|desc|title))?|description"),
    ("name", r"اسم|name|title"),
]
_ROLE_RE = [(role, re.compile(rf"^(?:{pattern})$")) for role, pattern in _ROLE_PATTERNS]
# Short names used inside databases ("tblSlsH", "CstPrc", "ItmNm"), written in full before the patterns are tried
_SHORT_WORDS = {
    "inv": "invoice", "invc": "invoice", "cust": "customer", "cst": "cost", "clnt": "client", "itm": "item", "prod": "product", "prd": "product", "mat": "item",
    "material": "item", "art": "article", "grp": "group", "gr": "group", "cat": "category", "categ": "category", "ctg": "category", "qty": "quantity", "qnt": "quantity",
    "qte": "quantity", "quan": "quantity", "prc": "price", "pric": "price", "amt": "amount", "amnt": "amount", "nm": "name", "nme": "name", "no": "number", "num": "number",
    "nbr": "number", "sls": "sales", "sal": "sales", "dsc": "discount", "disc": "discount", "descr": "description", "desc": "description", "str": "store", "wh": "warehouse",
    "whs": "warehouse", "br": "branch", "brn": "branch", "brnch": "branch", "emp": "employee", "usr": "user", "stk": "stock", "bal": "balance", "dt": "date", "tot": "total",
    "ttl": "total", "typ": "type", "pay": "payment", "pmt": "payment", "supp": "supplier", "sup": "supplier", "vend": "vendor", "pur": "purchase", "purch": "purchase",
    "prch": "purchase", "ret": "return", "rtn": "return", "barcd": "barcode", "bcode": "barcode", "dtl": "details", "det": "details", "dtls": "details", "hdr": "header",
    "hd": "header", "trn": "transaction", "trx": "transaction", "txn": "transaction", "min": "min", "max": "max", "avg": "average", "addr": "address", "tel": "phone", "mob": "mobile",
    "val": "value", "cd": "code", "tmp": "temp", "dept": "department", "ord": "order", "rcpt": "receipt", "qoh": "quantity on hand", "uom": "unit", "tmpl": "template",
}
_FULL_WORDS = set("""invoice customer client item product article group category quantity price amount name number sales sale discount description store warehouse branch employee
user stock balance date total type payment supplier vendor purchase return barcode details detail header transaction code order receipt unit cost id guid brand cashier on hand
net line sub hand min level reorder time bill tax city phone value department address""".split())
_SHOP_NUMBER = re.compile(r"^(?:(?:branch|store|shop|warehouse|outlet)(?: (?:number|id|code|key))|(?:رقم|كود|رمز) (?:فرع|محل|معرض|متجر))$")
_NAME_ROLES = {"product", "category", "dept", "brand", "branch", "employee"}  # "44" is the name of a shop here, not an amount
_IDENTIFIER_ROLES = {"invoice", "code", "phone"}
_NUMBER_ROLES = {"qty", "unit_price", "total", "net", "discount", "cost", "profit", "stock", "min_level", "tax", "invoice_count"}
_PURCHASE_RE = re.compile(r"مشتريات|شراء|purchas|توريد|مصروف|مصاريف|expens")
_SALES_WORDS = ("sale", "order", "invoice", "مبيعات", "فواتير", "طلبات")
_TOTAL_RE = re.compile(r"^(?:ال)?(?:اجمالي|مجموع|total|grand total|sub ?total|sum)\b", re.IGNORECASE)
_RETURN_RE = re.compile(r"مرتجع|مرتجعات|ارجاع|استرجاع|return|refund", re.IGNORECASE)
_CANCEL_RE = re.compile(r"ملغ|cancel|void", re.IGNORECASE)

_CURRENCY = re.compile(r"د\s*\.\s*[أا]\.?|دينار|دنانير|ر\s*\.\s*س\.?|ريال|ج\s*\.\s*م\.?|جنيه|د\s*\.\s*إ\.?|درهم|JOD|JD|SAR|USD|EUR|AED|EGP|[$€£]", re.IGNORECASE)
_CURRENCY_NAMES = [
    ("د.أ", r"د\s*\.\s*[أا]|دينار|دنانير|\bJOD\b|\bJD\b"), ("ر.س", r"ر\s*\.\s*س|ريال|\bSAR\b"), ("ج.م", r"ج\s*\.\s*م|جنيه|\bEGP\b"),
    ("د.إ", r"د\s*\.\s*إ|درهم|\bAED\b"), ("$", r"\$|\bUSD\b"), ("€", r"€|\bEUR\b"),
]
_PLAIN_NUMBER = re.compile(r"^[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$|^[+-]?\.\d+$")
_COMMA_DECIMAL = re.compile(r"^[+-]?(?:\d+|\d{1,3}(?:\.\d{3})+),\d+$")
_DATE_TEXT = re.compile(
    r"^(\d{1,4})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(\d{1,4})(?:[T\s،,]+(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?\s*(am|pm|ص|م|صباحا|مساء)?(?:\s*(?:z|utc|gmt|[+-]\d{2}:?\d{2}))?)?$",
    re.IGNORECASE)
_TIME_TEXT = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?\s*(am|pm|ص|م|صباحا|مساء)?$", re.IGNORECASE)


@dataclass
class ImportedTable:
    name: str
    frame: pd.DataFrame
    kind: str = ""  # sales, daily (one sales row per day), stock, items (taken from the sales), purchases, or "" when it is not shop data
    columns: List[Dict[str, str]] = field(default_factory=list)  # original header, role and final name of every column
    notes: List[str] = field(default_factory=list)
    currency: str = ""  # the currency written inside the numbers or the headers
    rows: int = -1  # of a table that was written to disk in parts, so the frame does not hold it

    @property
    def row_count(self) -> int:
        return len(self.frame) if self.rows < 0 else self.rows


# ------------------------------------------------------------------ headers
def header_words(header: Any) -> str:
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(header or "").translate(ARABIC_DIGITS))
    text = re.sub(r"\(.*?\)", " ", text)  # "السعر (دينار)"
    words = re.sub(r"[^\w]|_", " ", normalize_arabic(text)).split()
    return " ".join(w[2:] if w.startswith("ال") and len(w) > 3 else w for w in words)


def _split_glued(word: str) -> List[str]:
    """"custname" and "slsprc" are two words. Only when every part is a known word."""
    best: List[Optional[List[str]]] = [[]] + [None] * len(word)
    for end in range(2, len(word) + 1):
        for start in range(0, end - 1):
            part = word[start:end]
            if best[start] is not None and (part in _FULL_WORDS or part in _SHORT_WORDS) and (best[end] is None or len(best[start]) + 1 < len(best[end])):
                best[end] = best[start] + [part]
    return best[-1] or [word]


def full_words(name: Any) -> str:
    """The words of a database name without its abbreviations: "tblSlsD.CstPrc" is "cost price"."""
    out = []
    for word in header_words(name).split():
        parts = [word] if not re.fullmatch(r"[a-z]+", word) or word in _FULL_WORDS or word in _SHORT_WORDS else _split_glued(word)
        out += [_SHORT_WORDS.get(p, p) for p in parts]
    return re.sub(r"\bsales? (?:person|man|rep)\b", "salesperson", " ".join(out))


def role_of(header: Any) -> str:
    for words in dict.fromkeys((header_words(header), full_words(header))):
        found = next((role for role, rx in _ROLE_RE if rx.match(words)), "") if words else ""
        if found:
            return found
    return ""


def _clean_name(header: Any, position: int, used: set) -> str:
    """The name of a column that has no role, kept as close to the file as SQL allows."""
    base = re.sub(r"_+", "_", re.sub(r"[^\w\s]", "_", str(header or "").strip())).strip("_ ") or f"عمود_{position + 1}"
    name, count = base, 1
    while name.lower() in used:
        count += 1
        name = f"{base}_{count}"
    used.add(name.lower())
    return name


def _is_empty(value: Any) -> bool:
    return value is None or (isinstance(value, float) and value != value) or value is pd.NaT or (isinstance(value, str) and not value.strip())


def _looks_like_data(value: Any) -> bool:
    text = str(value).strip().translate(ARABIC_DIGITS)
    return not isinstance(value, str) or bool(_PLAIN_NUMBER.match(text) or _DATE_TEXT.match(text))


def find_header_row(raw: pd.DataFrame) -> Optional[int]:
    """The row that names the columns: the one with most known names, otherwise the first full row of words."""
    best, best_score = None, 0.0
    width = max((sum(not _is_empty(v) for v in raw.iloc[i]) for i in range(min(len(raw), HEADER_SCAN_ROWS))), default=0)
    for i in range(min(len(raw), HEADER_SCAN_ROWS)):
        cells = [v for v in raw.iloc[i] if not _is_empty(v)]
        if not cells or (len(cells) < 2 and width > 1):
            continue
        if sum(_looks_like_data(v) for v in cells) > len(cells) * 0.3:
            continue
        roles = {role_of(v) for v in cells} - {""}
        score = len(roles) * 3 + len(cells) / max(width, 1)
        if score > best_score + 0.5:
            best, best_score = i, score
    return best


# ------------------------------------------------------------------- values
def _only_text(series: pd.Series) -> bool:
    return series.dtype == object and pd.api.types.infer_dtype(series, skipna=True) in ("string", "empty")


def _clean_text(value: Any) -> Any:
    if isinstance(value, str):
        text = re.sub(r"[‎‏‪-‮﻿]", "", value).replace("\xa0", " ").strip()
        return text or None
    return None if _is_empty(value) else value


def _as_number(text: str, comma_decimal: bool) -> Optional[float]:
    t = _CURRENCY.sub("", text.translate(ARABIC_DIGITS)).strip().replace(" ", "")
    negative = (t.startswith("(") and t.endswith(")")) or t.endswith("-")
    t = t.strip("()").rstrip("-")
    if comma_decimal and _COMMA_DECIMAL.match(t):
        t = t.replace(".", "").replace(",", ".")
    elif not _PLAIN_NUMBER.match(t):
        return None
    number = float(t.replace(",", ""))
    return -number if negative else number


def _plain_numbers(filled: pd.Series) -> Optional[pd.Series]:
    """A long column of ordinary numbers, read at once. None when any of them needs a closer look."""
    if len(filled) < 5000 or not all(isinstance(v, str) and _PLAIN_NUMBER.match(v) for v in filled.iloc[:200]):
        return None
    written = "".join(filled)
    if any(c in written for c in ascii_letters + "_"):  # "1e5" and "nan" would pass for numbers
        return None
    numbers = pd.to_numeric(filled, errors="coerce")
    return None if numbers.isna().any() or numbers.abs().max() > 1e15 else numbers


def _parse_numbers(series: pd.Series, role: str, sure: bool = False) -> Optional[pd.Series]:
    """Numbers written as text. None when the column is not numeric, unless it is already sure that it is."""
    if series.dtype.kind in "iuf":
        return None
    filled = series.dropna()
    if (sure or role in _NUMBER_ROLES) and (plain := _plain_numbers(filled)) is not None:
        return plain if len(plain) == len(series) else plain.reindex(series.index)
    if len(filled) > 5000 and all(isinstance(v, str) for v in filled.iloc[:200]) and role not in _NUMBER_ROLES and any(
            _as_number(v, False) is None for v in filled.iloc[:200]):
        return None  # a long column of words needs no full check
    texts = filled[filled.map(lambda v: isinstance(v, str))]
    if texts.empty:
        return None
    if not sure and role in _IDENTIFIER_ROLES or (not sure and role not in _NUMBER_ROLES and texts.map(
            lambda t: len(re.sub(r"\D", "", t)) > 9 or bool(re.match(r"^0\d", t.translate(ARABIC_DIGITS)))).any()):
        return None  # 0791234567 and 000123 are names, not quantities
    bare = texts.map(lambda t: _CURRENCY.sub("", t.translate(ARABIC_DIGITS)).strip())
    comma_decimal = bool(bare.str.match(r"^[+-]?\d+(?:\.\d{3})*,\d{1,2}$").any()) and not bare.str.match(r"^.*,\d{3}(?:\.|$)").any()
    unique = {t: _as_number(t, comma_decimal) for t in texts.unique()}
    good = texts.map(lambda t: unique[t] is not None).sum()
    if not sure and good < len(texts) * (0.7 if role in _NUMBER_ROLES else 1.0):
        return None
    out = series.map(lambda v: unique.get(v) if isinstance(v, str) else v)
    numbers = pd.to_numeric(out, errors="coerce")
    return numbers.astype("int64") if numbers.notna().all() and (numbers % 1 == 0).all() else numbers


def _hour(hour: str, mark: Optional[str]) -> int:
    h, m = int(hour), (mark or "").lower()
    if m in ("pm", "م", "مساء") and h < 12:
        return h + 12
    return 0 if m in ("am", "ص", "صباحا") and h == 12 else h


def _day_first(parts: List[Tuple[str, ...]]) -> Tuple[bool, bool]:
    """(is the day written first, is that certain) for dates like 03/05/2026."""
    short = [p for p in parts if len(p[0]) <= 2]
    if any(int(p[0]) > 12 for p in short):
        return True, True
    if any(int(p[1]) > 12 for p in short):
        return False, True
    return True, not short


def _parse_dates(series: pd.Series, named_date: bool, fixed: Optional[Dict[str, bool]] = None) -> Tuple[Optional[pd.Series], bool]:
    """(ISO dates or None, whether day and month could be told apart).

    A file that is read in parts must read every part alike: `fixed` keeps how the first one was written.
    """
    filled = series.dropna()
    if filled.empty or (series.dtype.kind in "iuf" and not named_date):
        return None, True
    if len(filled) > 5000 and all(isinstance(v, str) and re.match(r"^\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d|$)", v) for v in filled.iloc[:200]):
        # year first, as computers write it: nothing to guess, so the whole column is read at once
        stamps = pd.to_datetime(filled.str.slice(0, 19).str.replace("T", " "), format="ISO8601", errors="coerce")
        if stamps.notna().all():
            return _format_dates(series, stamps, fixed), True
    if len(filled) > 5000 and all(isinstance(v, str) for v in filled.iloc[:200]):  # large tables: read every distinct text once
        codes, unique = pd.factorize(filled)
        if len(unique) < len(filled) * 0.9 or not named_date:
            if not named_date and not any(_DATE_TEXT.match(str(v).translate(ARABIC_DIGITS)) for v in unique[:200]):
                return None, True
            parsed, certain = _parse_dates(pd.Series(unique, dtype=object), named_date, fixed)
            if parsed is None:
                return None, certain
            return pd.Series(parsed.values[codes], index=filled.index, dtype=object).reindex(series.index).where(lambda s: s.notna(), None), certain
    native = filled.map(lambda v: hasattr(v, "year") and hasattr(v, "month"))
    texts = filled[~native & filled.map(lambda v: isinstance(v, str))]
    matches = {t: _DATE_TEXT.match(t.translate(ARABIC_DIGITS)) for t in texts.unique()}
    good = native.sum() + texts.map(lambda t: matches[t] is not None).sum()
    if named_date and not native.any() and pd.api.types.is_numeric_dtype(pd.to_numeric(filled, errors="coerce")):
        serial = pd.to_numeric(filled, errors="coerce")  # Excel day numbers (46023 is 2026-01-01)
        if serial.notna().all() and serial.between(36526, 73050).all():
            stamps = pd.to_datetime(serial, unit="D", origin="1899-12-30").dt.round("s")
            return _format_dates(series, stamps, fixed), True
    if good < len(filled) * (0.6 if named_date else 0.95) and not (fixed and good):
        return None, True
    day_first, certain = _day_first([m.groups() for m in matches.values() if m])
    if fixed is not None:
        day_first = fixed.setdefault("day_first", day_first)

    def build(m) -> Any:
        a, b, c, hour, minute, second, mark = m.groups()
        if len(a) == 4:
            year, month, day = int(a), int(b), int(c)
        else:
            year = int(c) + (2000 if len(c) <= 2 else 0)
            day, month = (int(a), int(b)) if day_first else (int(b), int(a))
        try:
            return pd.Timestamp(year, month, day, _hour(hour, mark) if hour else 0, int(minute or 0), int(second or 0))
        except ValueError:
            return pd.NaT

    built = {t: build(m) if m else pd.NaT for t, m in matches.items()}
    stamps = filled.map(lambda v: built.get(v, pd.NaT) if isinstance(v, str) else (pd.Timestamp(v) if hasattr(v, "year") else pd.NaT))
    return _format_dates(series, pd.to_datetime(stamps, errors="coerce"), fixed), certain


def _format_dates(series: pd.Series, stamps: pd.Series, fixed: Optional[Dict[str, bool]] = None) -> pd.Series:
    """ISO text. The hour is written only when the file has real hours, otherwise every sale would look like midnight."""
    known = stamps.dropna()
    has_time = bool((known != known.dt.normalize()).any()) if len(known) else False
    if fixed is not None:
        has_time = fixed.setdefault("has_time", has_time)
    text = stamps.dt.strftime("%Y-%m-%d %H:%M:%S" if has_time else "%Y-%m-%d")
    return text.where(text.notna(), None).reindex(series.index).astype(object).where(lambda s: s.notna(), None)


def _parse_times(series: pd.Series) -> Optional[pd.Series]:
    def one(value: Any) -> Optional[str]:
        if hasattr(value, "hour") and hasattr(value, "minute"):
            return f"{value.hour:02d}:{value.minute:02d}:{value.second:02d}"
        m = _TIME_TEXT.match(str(value).translate(ARABIC_DIGITS).strip()) if isinstance(value, str) else None
        return f"{_hour(m.group(1), m.group(4)):02d}:{m.group(2)}:{m.group(3) or '00'}" if m else None

    filled = series.dropna()
    parsed = filled.map(one)
    if filled.empty or parsed.notna().sum() < len(filled) * 0.9:
        return None
    return parsed.reindex(series.index).astype(object).where(lambda s: s.notna(), None)


# ------------------------------------------------------------------- tables
def _drop_report_rows(body: pd.DataFrame, header: List[Any], roles: List[str], notes: List[str], ends_here: bool = True) -> pd.DataFrame:
    """Removes page headers repeated inside the table and total rows, which would double every sum."""
    names = [str(h).strip() for h in header]
    named = [i for i, (n, h) in enumerate(zip(names, header)) if n and not _is_empty(h)]
    written_as = lambda c: c if len(c) > 5000 and _only_text(c) else c.astype(str).str.strip()  # noqa: E731
    same = sum((written_as(body.iloc[:, i]) == names[i]).astype(int) for i in named) if named else pd.Series(0, index=body.index)
    repeated = same >= max(2, len([n for n in names if n]) * 0.6)
    filled = body.notna().sum(axis=1)
    fewer = body[filled < filled.median()]
    totals = pd.Series(False, index=body.index)
    for i in range(fewer.shape[1]):
        values = fewer.iloc[:, i].dropna()
        written = {v for v in values.unique() if isinstance(v, str) and _TOTAL_RE.match(normalize_arabic(v))}
        totals.loc[values[values.isin(written)].index] = True
    # a total row is sometimes written without the word: only numbers, and no item, invoice or date
    keys = [i for i, r in enumerate(roles) if r in ("invoice", "date", "product", "code", "customer")]
    if len(keys) >= 2 and len(body) > 2 and ends_here:
        last = body.index[-1]
        if body.loc[last].iloc[keys].isna().all() and body.iloc[:-1, keys].notna().all(axis=1).mean() > 0.9:
            totals.loc[last] = True
    for mask, text in ((repeated, "عناوين مكررة"), (totals & ~repeated, "سطور مجاميع")):
        if mask.any():
            notes.append(f"انحذف {int(mask.sum())} من {text} حتى ما تنحسب مع البيانات.")
    return body[~(repeated | totals)]


def clean_table(raw: pd.DataFrame, name: str, overrides: Optional[Dict[str, str]] = None, fixed: Optional[Dict[str, Any]] = None) -> Optional[ImportedTable]:
    """One sheet as it is in the file, without headers, to a table that can be queried.

    `fixed` is filled with what was decided here, so that the rest of a large file can be read the same way (build_table).
    """
    raw = raw.map(_clean_text).astype(object)
    raw = raw.where(raw.notna(), None).dropna(axis=0, how="all").dropna(axis=1, how="all").reset_index(drop=True)
    if raw.empty:
        return None
    notes: List[str] = []
    top = find_header_row(raw)
    header = list(raw.iloc[top]) if top is not None else [None] * raw.shape[1]
    if top:
        notes.append(f"انتجاهل {top} سطر فوق الجدول (عنوان التقرير).")
    body = raw.iloc[(top + 1 if top is not None else 0):].reset_index(drop=True)

    overrides = overrides or {}
    roles = [overrides[str(h).strip()] if str(h or "").strip() in overrides else role_of(h) for h in header]
    if not body.empty:
        body = _drop_report_rows(body, header, roles, notes).reset_index(drop=True)
    roles = _settle_roles(roles, header, overrides)
    if "date" not in roles and "time" in roles and (at := roles.index("time")) is not None and str(header[at]).strip() not in overrides:
        if _parse_dates(body.iloc[:3000, at], False)[0] is not None:
            roles[at] = "date"  # "order_time" that holds the day as well

    found = _roles_from_values(body, roles, [str(h or "").strip() in overrides for h in header])
    if found:
        roles = [found.get(i, r) for i, r in enumerate(roles)]
        shown = "، ".join(f"{header[i] if not _is_empty(header[i]) else f'عمود {i + 1}'} = {ROLE_LABELS[r]}" for i, r in found.items())
        notes.append(f"أسماء بعض الأعمدة مش واضحة، فعرفت معناها من محتواها: {shown}. تأكد منها.")
    if fixed is not None:
        fixed.update(header=header, roles=list(roles), cells=list(raw.columns))
    return build_table(name, body, header, roles, notes, fixed)


_PAYMENT_VALUES = re.compile(r"نقد|كاش|فيزا|بطاق|ماستر|مدى|كليك|محفظ|شيك|آجل|اجل|ذمم|cash|card|visa|master|credit|wallet|cheque", re.IGNORECASE)
_BRANCH_VALUES = re.compile(r"^(?:فرع|معرض|محل|مستودع|branch|store|shop)\b", re.IGNORECASE)


def _roles_from_values(body: pd.DataFrame, roles: List[str], fixed: List[bool]) -> Dict[int, str]:
    """Roles of columns whose names say nothing ("Field3", no header at all), found from how the values relate.

    A sales table gives itself away: one number times another gives a third, and the price belongs to the item.
    Nothing is returned unless that relation holds, so other data is never mistaken for sales.
    """
    known = set(roles) - {""}
    if len(body) < 8 or {"stock", "min_level"} & known or ({"date"} <= known and {"total", "net"} & known and {"product", "code", "invoice"} & known):
        return {}
    sample = body.iloc[:3000].reset_index(drop=True)
    free = [i for i, r in enumerate(roles) if not r and not fixed[i]]
    dates = {i: d for i in free if (d := _parse_dates(sample.iloc[:, i], False)[0]) is not None}
    numbers: Dict[int, pd.Series] = {}
    for i, role in enumerate(roles):
        if i in dates or role in ("date", "time", "phone"):
            continue
        parsed = _parse_numbers(sample.iloc[:, i], role)
        values = pd.to_numeric(parsed if parsed is not None else sample.iloc[:, i], errors="coerce")
        if values.notna().mean() > 0.9:
            numbers[i] = values
    if "date" not in known and not dates:
        return {}
    out: Dict[int, str] = {}
    amount = None
    for c, total in numbers.items():
        for a, b in combinations([i for i in numbers if i != c], 2):
            left, right = numbers[a], numbers[b]
            if left.nunique() < 2 or right.nunique() < 2 or roles[c] in ("qty", "unit_price", "cost"):
                continue
            if ((left * right - total).abs() <= 0.011 + total.abs() * 0.0005).mean() > 0.95:
                amount = (a, b, c)
                break
        if amount:
            break
    if not amount:
        return {}
    a, b, c = amount
    whole = lambda i: (numbers[i] % 1 == 0).mean()  # noqa: E731
    qty, price = sorted((a, b), key=lambda i: (roles[i] != "qty", roles[i] == "unit_price", -whole(i), numbers[i].median()))
    for i, role in ((qty, "qty"), (price, "unit_price"), (c, "total")):
        if i in free and role not in known:
            out[i] = role
    if "date" not in known:
        out[next(iter(dates))] = "date"

    words = [i for i in free if i not in dates and i not in numbers and sample.iloc[:, i].notna().mean() > 0.5
             and sample.iloc[:, i].dropna().map(lambda v: bool(re.search(r"[^\W\d_]", str(v)))).mean() > 0.6]
    text = {i: sample.iloc[:, i].astype(str) for i in range(len(roles))}

    def decides(one: int, other: pd.Series) -> bool:
        groups = other.groupby(text[one])
        big = groups.size()[lambda s: s > 1].index
        return len(big) > 1 and (groups.nunique().loc[big] == 1).mean() > 0.9

    if not {"product", "code"} & known:
        items = [i for i in words if text[i].nunique() > 1 and decides(i, numbers[price])]
        if items:
            out[max(items, key=lambda i: text[i].nunique())] = "product"
    item = next((i for i, r in [*out.items(), *enumerate(roles)] if r == "product"), None)
    for i in [w for w in words if w not in out]:
        values = sample.iloc[:, i].dropna().astype(str)
        taken = known | set(out.values())
        if "payment" not in taken and values.map(lambda v: bool(_PAYMENT_VALUES.search(v))).mean() > 0.7:
            out[i] = "payment"
        elif "branch" not in taken and values.map(lambda v: bool(_BRANCH_VALUES.search(v))).mean() > 0.9:
            out[i] = "branch"
        elif "category" not in taken and item is not None and text[i].nunique() > 1 and decides(item, text[i]):
            out[i] = "category"
    if "invoice" not in known:
        day = next((i for i, r in [*out.items(), *enumerate(roles)] if r == "date"), None)
        ids = [i for i in free if i not in out and i not in words and text[i].nunique() > len(sample) * 0.15 and decides(i, text[day])]
        ids = [i for i in ids if (text[i] != text[i].shift()).sum() <= text[i].nunique() * 1.05]  # the rows of one invoice follow each other
        if ids:
            out[ids[0]] = "invoice"
    who = [i for i in words if i not in out]
    if "customer" not in known and len(who) == 1 and text[who[0]].nunique() > 1 and "invoice" in known | set(out.values()):
        number = next(i for i, r in [*out.items(), *enumerate(roles)] if r == "invoice")
        if decides(number, text[who[0]]):
            out[who[0]] = "customer"
    return out


def build_table(name: str, body: pd.DataFrame, header: List[Any], roles: List[str], notes: List[str], fixed: Optional[Dict[str, Any]] = None) -> ImportedTable:
    """Reads the values of every column according to its role and prepares the table for calculations.

    `fixed` holds the decisions of the first part of a large file. They are written there once and followed afterwards.
    """
    roles, fixed = list(roles), {} if fixed is None else fixed
    read_as: Dict[int, str] = fixed.setdefault("read_as", {})
    dates: Dict[int, Dict[str, bool]] = fixed.setdefault("dates", {})
    frame = pd.DataFrame(index=body.index)
    unsure_dates = False
    used: set = set()
    columns: List[Dict[str, str]] = []
    for i, head in enumerate(header):
        series, role = body.iloc[:, i], roles[i]
        parsed = None
        known = read_as.get(i, "")
        if role == "date" and known in ("number", "text"):
            role = ""
        if known == "skip" or (not known and _is_empty(head) and series.notna().mean() < 0.02):
            read_as[i] = "skip"
            continue  # a stray cell outside the table
        if role == "time" and known in ("", "time"):
            parsed = _parse_times(series)
            read_as[i] = "time" if parsed is not None else known
        if parsed is None and (known == "date" or (not known and role not in _NUMBER_ROLES | _IDENTIFIER_ROLES)):
            parsed, certain = _parse_dates(series, role == "date" or known == "date", dates.setdefault(i, {}))
            unsure_dates |= parsed is not None and not certain
            if parsed is not None:
                read_as[i] = "date"
            elif role == "date" and not known:
                role = ""  # "اليوم" may hold day names
        if parsed is None and known in ("", "number") and role not in _NAME_ROLES:
            parsed = _parse_numbers(series, role, sure=known == "number")
            read_as[i] = "number" if parsed is not None else known
        if parsed is None and known in ("date", "time", "number"):
            parsed = pd.Series(None, index=series.index, dtype=object)  # nothing readable in this part
        if parsed is None:
            read_as[i] = "text"
            if role in _NAME_ROLES:
                parsed = series if _only_text(series) else series.map(lambda v: None if _is_empty(v) else str(_plain_value(v)))
            else:
                parsed = series if series.dtype.kind in "iu" or _only_text(series) else series.map(_plain_value)
        own_name = _clean_name(head, i, set())
        final = _clean_name(own_name if own_name.lower() in _KNOWN_NAMES else ROLE_NAMES.get(role) or head, i, used)
        parsed = parsed.infer_objects()
        if role in _IDENTIFIER_ROLES and parsed.dtype.kind == "f" and (parsed.dropna() % 1 == 0).all():
            parsed = parsed.astype("Int64")  # an empty number must not turn invoice 1001 into 1001.0
        frame[final] = parsed
        columns.append({"original": str(head) if not _is_empty(head) else final, "role": role if role in ROLE_NAMES else "", "name": final})
    if unsure_dates:
        notes.append("التواريخ انقرأت على أساس اليوم أولاً ثم الشهر (مثال: 03/05 = 3 أيار).")

    money = [i for i, r in enumerate(roles) if r in ("unit_price", "total", "net", "cost", "profit", "discount")]
    written = " ".join([str(header[i]) for i in money] + [str(v) for i in money for v in body.iloc[:20, i] if isinstance(v, str)])
    currency = next((symbol for symbol, rx in _CURRENCY_NAMES if re.search(rx, written, re.IGNORECASE)), "")
    table = ImportedTable(name=name, frame=frame, columns=columns, notes=notes, currency=currency)
    _finish_shop_table(table, fixed)
    expenses = table.kind == "purchases" and not {"product", "code", "supplier"} & {c["role"] for c in table.columns}
    if not table.kind or expenses:  # not shop data: leave the names as the file has them
        used = set()
        for i, c in enumerate(table.columns):
            own_name = _clean_name(c["original"], i, used)
            table.frame.rename(columns={c["name"]: own_name}, inplace=True)
            c.update(role="", name=own_name)
    return table


def _plain_value(value: Any) -> Any:
    if isinstance(value, float) and value.is_integer():
        return int(value)  # invoice 1001, not 1001.0
    return str(value) if hasattr(value, "hour") or hasattr(value, "year") else value


def _settle_roles(roles: List[str], header: List[Any], overrides: Dict[str, str]) -> List[str]:
    """Every role belongs to one column; the user's choice first, then the column written first."""
    out = list(roles)
    chosen = {overrides[str(h).strip()] for h in header if str(h or "").strip() in overrides}
    seen: set = set()
    for i, role in enumerate(out):
        mine = str(header[i] or "").strip() in overrides
        if role and (role in seen or (role in chosen and not mine)):
            out[i] = ""
        elif role:
            seen.add(role)
    if "name" in out:
        out[out.index("name")] = "product" if "product" not in out and seen & {"qty", "stock", "unit_price", "code"} else ""
    if "branch" not in out and {"date", "invoice"} & seen and (shops := [i for i, h in enumerate(header) if not out[i] and _SHOP_NUMBER.match(full_words(h))]):
        out[shops[0]] = "branch"  # "store_nbr": the shops are known by a number only
    return ["" if r == "name" else r for r in out]


def _kind_of_table(name: str, frame: pd.DataFrame, col: Dict[str, str]) -> str:
    who = {"invoice", "product", "customer", "code"} & set(col)
    if _PURCHASE_RE.search(normalize_arabic(name)) or ("supplier" in col and "customer" not in col and "date" in col):
        return "purchases"
    if {"stock", "min_level"} & set(col) and not {"invoice", "customer"} & set(col):
        return "stock"
    if "date" in col and who and ({"total", "net", "qty"} & set(col) or {"invoice", "unit_price"} <= set(col)):
        return "sales"
    if "date" in col and {"total", "net"} & set(col) and not who and frame[col["date"]].nunique() >= len(frame) * 0.9:
        return "daily"
    return "stock" if {"product", "code"} & set(col) and {"stock", "qty", "unit_price", "cost"} & set(col) else ""


def _finish_shop_table(table: ImportedTable, fixed: Dict[str, Any]) -> None:
    """Decides what the table is and fills in what every calculation needs."""
    frame, notes = table.frame, table.notes
    col = {c["role"]: c["name"] for c in table.columns if c["role"]}

    def rename(role: str, new_role: str):
        old, new = col.pop(role), ROLE_NAMES[new_role]
        if new_role in col or new in frame.columns:
            col[role] = old
            return
        frame.rename(columns={old: new}, inplace=True)
        next(c for c in table.columns if c["name"] == old).update(role=new_role, name=new)
        col[new_role] = new

    table.kind = fixed["kind"] if "kind" in fixed else fixed.setdefault("kind", _kind_of_table(table.name, frame, col))
    if table.kind == "purchases":
        return
    if table.kind == "stock":
        for role in ("date", "time"):  # the day an item was added is not a sale date
            if role in col:
                c = next(c for c in table.columns if c["role"] == role)
                own_name = _clean_name(c["original"], 0, {str(n).lower() for n in frame.columns})
                frame.rename(columns={c["name"]: own_name}, inplace=True)
                c.update(role="", name=own_name)
                del col[role]
        if "qty" in col and "stock" not in col:
            rename("qty", "stock")
        if col.get("unit_price") == ROLE_NAMES["unit_price"]:
            old = col["unit_price"]
            frame.rename(columns={old: "سعر_البيع"}, inplace=True)
            next(c for c in table.columns if c["name"] == old)["name"] = "سعر_البيع"
        return
    if table.kind != "sales":
        return

    if "time" in col:
        days = frame[col["date"]]
        if not days.dropna().astype(str).str.contains(":").any() and frame[col["time"]].dropna().astype(str).str.match(r"^\d{2}:\d{2}:\d{2}$").all():
            both = days.notna() & frame[col["time"]].notna()
            frame.loc[both, col["date"]] = days[both].astype(str) + " " + frame.loc[both, col["time"]].astype(str)

    numeric = lambda role: pd.to_numeric(frame[col[role]], errors="coerce") if role in col else None  # noqa: E731
    qty, price, amount_role = numeric("qty"), numeric("unit_price"), "net" if "net" in col else "total" if "total" in col else ""
    whole_invoice = False
    if fixed.get("whole_invoice") is None and amount_role and "invoice" in col and qty is not None and price is not None:
        # "إجمالي الفاتورة" repeated on every row of the invoice must not be added up row by row
        groups = frame.assign(_a=numeric(amount_role), _l=(qty * price).round(2)).dropna(subset=["_a", "_l"]).groupby(col["invoice"])
        sizes = groups.size()
        several = sizes[sizes > 1].index
        if len(several):
            stats = groups["_a"].agg(["min", "max"]).loc[several]
            lines = groups["_l"].agg(["sum", "min", "max"]).loc[several]
            steady = (stats["max"] - stats["min"]).abs() < 0.01
            differs = (lines["sum"] - stats["max"]).abs() <= (lines["sum"] - stats["max"] / sizes[several]).abs()
            varied = (lines["max"] - lines["min"]).abs() > 0.01
            whole_invoice = bool(steady.mean() > 0.95 and varied.any() and differs[varied].mean() > 0.8)
    if fixed.setdefault("whole_invoice", whole_invoice) and amount_role:
        old = col.pop(amount_role)
        frame.rename(columns={old: "قيمة_الفاتورة_كاملة"}, inplace=True)
        next(c for c in table.columns if c["name"] == old).update(role="", name="قيمة_الفاتورة_كاملة")
        notes.append("قيمة الفاتورة مكررة على كل سطر، فالمبيعات محسوبة من الكمية × السعر.")
        amount_role = "total" if "total" in col else ""
    if not amount_role and qty is not None and price is not None:
        frame[ROLE_NAMES["total"]] = (qty * price).round(3)
        table.columns.append({"original": "الكمية × السعر", "role": "total", "name": ROLE_NAMES["total"]})
        col["total"] = ROLE_NAMES["total"]
        if not any("الكمية × السعر" in n for n in notes):
            notes.append("ما في عمود إجمالي، فانحسب من الكمية × السعر.")

    if "doc_type" in col:
        kinds = frame[col["doc_type"]].astype(str)
        cancelled, returned = kinds.str.contains(_CANCEL_RE), kinds.str.contains(_RETURN_RE)
        for role in ("qty", "total", "net", "discount", "profit"):
            if role in col and returned.any():
                values = numeric(role)
                frame[col[role]] = values.where(~returned, -values.abs())
        if returned.any() or fixed.get("in_parts"):
            if "invoice" in col:  # a return is not one more invoice
                numbers = frame[col["invoice"]].astype(object)
                frame["رقم_المرتجع"] = numbers.where(returned, None)
                frame[col["invoice"]] = numbers.where(~returned, None)
                table.columns.append({"original": "رقم المرتجع", "role": "", "name": "رقم_المرتجع"})
        if returned.any():
            notes.append(f"{int(returned.sum())} سطر مرتجع انطرح من المبيعات.")
        if cancelled.any():
            table.frame = frame[~cancelled].reset_index(drop=True)
            notes.append(f"{int(cancelled.sum())} سطر ملغي ما انحسب.")


def merge_same_sheets(tables: List[ImportedTable]) -> List[ImportedTable]:
    """Programs often write one sheet per month. Sales sheets with the same columns become one table."""
    out: List[ImportedTable] = []
    groups: Dict[Tuple[str, ...], List[ImportedTable]] = {}
    for t in tables:
        if t.kind == "sales":
            groups.setdefault(tuple(t.frame.columns), []).append(t)
    for t in tables:
        group = groups.get(tuple(t.frame.columns), []) if t.kind == "sales" else [t]
        if len(group) < 2:
            out.append(t)
            continue
        if group[0] is not t:
            continue
        rows = [set(map(tuple, g.frame.astype(str).values)) for g in group]
        keep = [i for i in range(len(group)) if rows[i] and not _covered(i, rows)]
        merged = ImportedTable("المبيعات", pd.concat([group[i].frame for i in keep], ignore_index=True), "sales", t.columns, currency=t.currency)
        merged.notes = list(dict.fromkeys(n for g in group for n in g.notes))
        merged.notes.append(f"انجمعت {len(keep)} صفحات مبيعات بنفس الأعمدة بجدول واحد ({'، '.join(group[i].name for i in keep[:12])}).")
        if len(keep) < len(group):
            merged.notes.append("في صفحة بتكرر بيانات غيرها، فما انحسبت مرتين.")
        out.append(merged)
    return out


def item_list_from_sales(sales: ImportedTable) -> Optional[ImportedTable]:
    """Items with their latest price, for a file that has sales and no item list. Quantities stay unknown."""
    col = {c["role"]: c["name"] for c in sales.columns if c["role"]}
    if not {"product", "unit_price", "date"} <= set(col):
        return None
    used = [col[r] for r in ("code", "product", "category", "dept", "brand", "unit_price", "cost") if r in col]
    last = sales.frame.dropna(subset=[col["product"], col["unit_price"]]).sort_values(col["date"], kind="stable")
    items = last.drop_duplicates(col["product"], keep="last")[used].rename(columns={col["unit_price"]: "سعر_البيع"})
    if items.empty:
        return None
    note = "ما في صفحة أصناف بالملف، فهاي الأصناف وآخر سعر لكل صنف مأخوذة من المبيعات."
    return ImportedTable("قائمة_الأصناف", items.reset_index(drop=True), "items", notes=[note], currency=sales.currency)


def _covered(i: int, rows: List[set]) -> bool:
    """Whether a sheet only repeats the others (an "all months" sheet, or a copy)."""
    earlier_copy = any(rows[i] == rows[j] for j in range(i))
    others = [rows[j] for j in range(len(rows)) if j != i and rows[j] != rows[i]]
    parts = [r for r in others if r < rows[i]]
    return earlier_copy or (len(parts) >= 2 and set().union(*parts) >= rows[i])


# -------------------------------------------------------------------- files
def _decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    for encoding in ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def separator(lines: List[str]) -> str:
    def fit(sep: str) -> Tuple[float, int]:
        widths = [len(r) for r in csv.reader(lines, delimiter=sep)]
        common = max(set(widths), key=widths.count) if widths else 1
        return (widths.count(common) / len(widths) if common > 1 else 0, common)

    return max((",", ";", "\t", "|"), key=fit)


def _read_text_table(data: bytes) -> pd.DataFrame:
    text = _decode(data)
    lines = [line for line in text.splitlines()[:200] if line.strip()]
    if lines and re.match(r"^sep=.$", lines[0].strip()):
        text, lines = text.split("\n", 1)[1], lines[1:]

    rows = list(csv.reader(io.StringIO(text), delimiter=separator(lines)))
    width = max((len(r) for r in rows), default=0)
    return pd.DataFrame([r + [None] * (width - len(r)) for r in rows], dtype=object)


def _read_raw_sheets(path: str, is_csv: bool) -> List[Tuple[str, pd.DataFrame]]:
    base = os.path.splitext(os.path.basename(path))[0]
    with open(path, "rb") as f:
        head = f.read(8)
        if is_csv or not (head.startswith(b"PK") or head.startswith(b"\xd0\xcf\x11\xe0")):
            f.seek(0)
            data = f.read()
            if re.search(rb"<table|<html", data[:5000], re.IGNORECASE):
                # many programs save a web page with the extension .xls
                raise ValueError("هذا الملف صفحة ويب محفوظة باسم Excel. افتحه ببرنامج Excel واحفظه بصيغة xlsx ثم جرّب مرة ثانية.")
            return [(base, _read_text_table(data))]
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        try:
            import xlrd  # noqa: F401
        except ImportError:
            raise ValueError("ملفات Excel القديمة (xls) غير مدعومة. افتح الملف ببرنامج Excel واحفظه بصيغة xlsx ثم جرّب مرة ثانية.")
    with pd.ExcelFile(path) as xls:
        sheets = [(str(s), pd.read_excel(xls, sheet_name=s, header=None, dtype=object)) for s in xls.sheet_names]
    filled = [i for i, (_, raw) in enumerate(sheets) if not raw.empty]
    if len(filled) == 1 and re.fullmatch(r"(?:sheet|ورقة|ورقه)\s*\d*", sheets[filled[0]][0].strip(), re.IGNORECASE) and re.search(r"[^\W\d_]{3}", base):
        sheets[filled[0]] = (base, sheets[filled[0]][1])  # "Sheet1" says nothing, the name of the file does
    return sheets


def names_from_codes(tables: List[ImportedTable], overrides: Dict[str, str]) -> Dict[str, str]:
    """When the items have codes and nothing in the file names them, the code is the name: {header: "product"}."""
    roles = {c["role"] for t in tables for c in t.columns}
    sold = next((t for t in tables if t.kind == "sales"), None)
    code = next((c["original"] for c in sold.columns if c["role"] == "code"), None) if sold else None
    return {code: "product"} if code and "product" not in roles and code not in overrides else {}


def import_file(path: str, is_csv: bool = False, overrides: Optional[Dict[str, str]] = None) -> List[ImportedTable]:
    """Every table in the file, cleaned, with names that are safe and unique."""
    sheets, overrides = _read_raw_sheets(path, is_csv), overrides or {}
    tables = [t for t in (clean_table(raw, sheet, overrides) for sheet, raw in sheets) if t is not None]
    if named := names_from_codes(tables, overrides):
        tables = [t for t in (clean_table(raw, sheet, {**overrides, **named}) for sheet, raw in sheets) if t is not None]
    tables = merge_same_sheets(tables)
    if not tables:
        raise ValueError("الملف فاضي أو ما فيه جدول بيانات.")
    sold = next((t for t in tables if t.kind == "sales"), None)
    items = item_list_from_sales(sold) if sold and not any(t.kind == "stock" for t in tables) else None
    if items:
        tables.append(items)
    return name_tables(tables)


def name_tables(tables: List[ImportedTable]) -> List[ImportedTable]:
    """Names that are safe in SQL, different from each other, and say it when a table holds sales."""
    used: set = set()
    for t in tables:
        name = re.sub(r"[^\w]", "_", t.name).strip("_").lower() or "data"
        if t.kind in ("sales", "daily") and not any(w in name for w in _SALES_WORDS):
            name = f"مبيعات_{name}" if re.search(r"[^\W\d_]", re.sub(r"sheet|ورقه?ة?|t_", "", name)) else "المبيعات"
        if name[0].isdigit():
            name = f"t_{name}"
        t.name = _clean_name(name, 0, used)
    return tables
