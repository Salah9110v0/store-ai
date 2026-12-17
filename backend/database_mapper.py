"""Understands the database of any shop program: finds the sales, the items and the links between the tables.

Every program names and splits its tables differently. The mapper looks at names (full or abbreviated, Arabic or
English), declared keys and the values themselves, then writes the result as the same clean tables that
table_importer makes from a file. The rest of the app never sees the original names.
"""
import os
import re
import sys
from functools import lru_cache
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any, Dict, List, Optional, Set, Tuple
from weakref import WeakKeyDictionary

import pandas as pd
from sqlalchemy import Float, cast, column, func, inspect, select, table as sql_table

from backend.arabic_text import normalize_arabic
from backend.lexicon import similarity
from backend.table_importer import (
    ROLE_NAMES, ImportedTable, build_table, full_words, item_list_from_sales, role_of)

OTHER_ROWS, OTHER_TABLES = 100_000, 25  # tables that are not sales or stock are copied only when they are small
SECRET = re.compile(r"password|passwd|\bpwd\b|\bpass\b|token|secret|\bsalt\b|\bhash\b|\bpin\b|كلمه (?:سر|مرور)|رقم سري")


@lru_cache(maxsize=20000)
def is_secret(name: str) -> bool:
    """A column of passwords or keys: never shown, whoever asks."""
    return bool(SECRET.search(full_words(name)) or SECRET.search(str(name).lower()))


MAX_ROWS = 2_000_000  # always read at least this many; more when the memory of the server allows (max_rows)
MOST_ROWS = 40_000_000
ROW_BYTES = 900  # memory one sold row takes while a database is read: 2.57 million rows took 2.1 GB


def free_memory() -> int:
    """Bytes of memory free for the program now, inside a container's limit too. 0 when it cannot be told."""
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in (
                    "total", "free", "total_page", "free_page", "total_virtual", "free_virtual", "free_extended")]
            status = Status()
            status.length = ctypes.sizeof(Status)
            return int(status.free) if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else 0
        with open("/proc/meminfo") as f:
            free = next(int(line.split()[1]) * 1024 for line in f if line.startswith("MemAvailable:"))
        for most, used in (("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
                           ("/sys/fs/cgroup/memory/memory.limit_in_bytes", "/sys/fs/cgroup/memory/memory.usage_in_bytes")):
            try:
                with open(most) as a, open(used) as b:
                    limit, now = a.read().strip(), int(b.read().strip())
            except (OSError, ValueError):
                continue
            if limit.isdigit() and int(limit) < 1 << 60:
                free = min(free, int(limit) - now)
            break
        return max(0, free)
    except Exception:
        return 0


def max_rows() -> int:
    """How many rows of one table to read: half of the free memory, so the AI model and the other stores keep the rest.
    STOREAI_MAX_DB_ROWS sets it by hand."""
    fixed = os.environ.get("STOREAI_MAX_DB_ROWS", "").strip()
    if fixed.isdigit():
        return max(1000, int(fixed))
    return max(MAX_ROWS, min(MOST_ROWS, int(free_memory() * 0.5 / ROW_BYTES)))
KEY_WORDS = {"id", "number", "guid", "code", "key", "fk", "pk", "uid", "uuid", "ref", "رقم", "كود", "رمز", "معرف"}
NOISE_WORDS = {"tbl", "table", "t", "dbo", "data", "master", "main", "list", "file", "info", "card", "جدول", "ملف", "بطاقه", "بيانات", "قائمه", "دليل"}

# What a table (or the first part of a key column) is about. Plurals are listed because table names are often plural.
_ENTITY_WORDS = {
    "product": "product products item items article articles goods good sku صنف اصناف ماده مواد منتج منتجات سلعه سلع بضاعه بضائع قطعه قطع موديل موديلات",
    "customer": "customer customers client clients buyer partner partners party عميل عملاء زبون زبائن زباين مشتري",
    "supplier": "supplier suppliers vendor vendors مورد موردين موردون",
    "employee": "employee employees user users cashier cashiers salesman salesmen staff seller sellers salesperson موظف موظفين موظفون مستخدم مستخدمين بائع بائعين مندوب مندوبين كاشير",
    "branch": "branch branches store stores shop shops warehouse warehouses location locations outlet outlets فرع فروع مستودع مستودعات مخزن مخازن معرض معارض محل محلات",
    "category": "category categories group groups class classes family families genre genres section sections department departments مجموعه مجموعات تصنيف تصنيفات فئه فئات قسم اقسام",
    "brand": "brand brands manufacturer manufacturers ماركه ماركات براند",
    "payment": "payment payments tender دفع",
    "city": "city cities مدينه مدن محافظه محافظات",
}
ENTITY_OF_WORD = {w: entity for entity, words in _ENTITY_WORDS.items() for w in words.split()}
SALE_WORDS = set("sale sales invoice invoices order orders pos bill bills receipt receipts ticket tickets transaction transactions مبيعات مبيع بيع فاتوره فواتير طلب طلبات طلبيات حركه حركات".split())
PURCHASE_WORDS = set("purchase purchases purchasing buy receiving expense expenses مشتريات شراء توريد توريدات مصاريف مصروفات".split())
RETURN_WORDS = set("return returns refund refunds مرتجع مرتجعات ارجاع مردود مردودات".split())
OTHER_WORDS = set("quotation quotations quote quotes offer offers transfer transfers adjustment adjustments count production عرض عروض تحويل تحويلات جرد تسويه تسويات انتاج".split())
DEAD_WORDS = set("temp backup bak old log logs audit archive archived copy test draft drafts hold history deleted مؤقت مؤقته نسخه احتياطي ارشيف سجل محذوف محذوفات معلقه".split())
LINE_WORDS = set("detail details line lines items body تفاصيل تفصيل بنود سطور".split())
HEAD_WORDS = set("header head master راس رؤوس".split())
LOOKUP_WORDS = set("status statuses state states type types method methods reason reasons حاله حالات نوع انواع طريقه طرق".split())
STOCK_WORDS = set("stock balance inventory quantity quant رصيد ارصده مخزون كميات".split())

LATER_DATES = set("ship shipped due required modified updated update printed print delivery created entry insert last post posted تسليم تعديل استحقاق ادخال طباعه".split())
_DOC_KINDS = [
    ("drop", re.compile(r"cancel|void|draft|quot|hold|delet|ملغ|مسود|عرض سعر|عروض اسعار|معلق|محذوف|transfer|تحويل|نقل|adjust|تسوي|جرد|opening|اول المده|ادخال|اخراج")),
    ("return", re.compile(r"return|refund|مرتجع|ارجاع|مردود")),
    ("purchase", re.compile(r"purchas|\bbuy|شراء|مشتري")),
    ("sale", re.compile(r"sale|\bpos\b|invoice|مبيع|بيع")),
]
_FLAG_DROP = re.compile(r"\b(?:deleted|delete|cancelled|canceled|cancel|void|voided|محذوف|محذوفه|ملغي|ملغيه|ملغاه)\b")
_FLAG_RETURN = re.compile(r"\b(?:return|returned|refund|refunded|مرتجع)\b")
_YES = ("1", "1.0", "true", "yes", "y", "نعم")
_YES_OR_NO = (*_YES, "0", "0.0", "false", "no", "n", "لا", "")
SYSTEM_SCHEMAS = {"information_schema", "sys", "pg_catalog", "pg_toast", "guest", "mysql", "performance_schema"}
_GUID = re.compile(r"^\{?[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\}?$")
_GUID_TYPE = re.compile(r"UUID|UNIQUEIDENTIFIER|CHAR\((?:36|38)\)")
_LINE_ROLES = ("qty", "unit_price", "total", "net", "discount", "cost", "profit", "product", "code", "category", "brand", "size", "color",
               "date", "time", "invoice", "customer", "employee", "branch", "payment", "city")
_NAMED_THINGS = ("customer", "employee", "branch", "payment", "category", "brand", "product")


@dataclass(eq=False)
class Table:
    name: str
    schema: Optional[str]
    columns: List[str]
    types: Dict[str, str]
    key: str = ""  # the declared single column key
    declared: Dict[str, Tuple[str, str]] = field(default_factory=dict)  # column -> (table name, column)
    rows: int = 0

    def __post_init__(self):
        self.words = [w for w in full_words(self.name).split() if w not in NOISE_WORDS]

    def has(self, words: Set[str]) -> bool:
        return bool(words & set(self.words))

    @property
    def stems(self) -> Set[str]:
        return {w.rstrip("s") for w in self.words}

    @property
    def entity(self) -> str:
        return next((ENTITY_OF_WORD[w] for w in reversed(self.words) if w in ENTITY_OF_WORD), "")

    @property
    def is_document(self) -> bool:
        return not self.has(LOOKUP_WORDS) and self.has(SALE_WORDS | PURCHASE_WORDS | RETURN_WORDS | (LINE_WORDS - {"items"}))


@dataclass
class Link:
    columns: List[str]
    target: Table
    keys: List[str]


@dataclass
class MappedDatabase:
    tables: List[ImportedTable]
    used: List[Tuple[Optional[str], str]]  # (schema, table) that the result is made of
    sources: Dict[str, str]  # what each result is read from, for the user


def text_key(value: Any) -> Optional[str]:
    """Keys are compared as text, because one side may be a number and the other text."""
    if value is None or value != value:
        return None
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value).strip().lower()


_KEY_WORDS = set("id ids no num number key fk pk code guid ref idx رقم كود معرف رمز".split())


def _without_key_words(col: str) -> str:
    """"DepartmentID" gives "Department", "رقم_القسم" gives "القسم". Empty when nothing readable is left."""
    for words in (re.split(r"[_\W]+|(?<=[a-z])(?=[A-Z])", col), full_words(col).split()):
        left = [w for w in words if normalize_arabic(w) not in _KEY_WORDS]
        if left and len(left) < len(words):
            return " ".join(left)
    return ""


def text_keys(values: pd.Series) -> pd.Series:
    if values.dtype.kind in "iu":
        return values.astype(str)
    codes, unique = pd.factorize(values)
    texts = pd.Series([text_key(v) for v in unique] + [None], dtype=object)
    return pd.Series(texts.values[codes], index=values.index, dtype=object)  # code -1 is an empty value


class Schema:
    """Reads the structure of a live database and answers questions about its values. Never writes."""

    def __init__(self, engine):
        self.engine = engine
        self.limit = MAX_ROWS  # rows read of one table; the mapper sets it from the free memory
        self.tables: List[Table] = []
        self._samples: Dict[Tuple, List[Any]] = {}
        self._unique: Dict[Tuple, bool] = {}
        self.conn = None
        insp = inspect(engine)
        schemas: List[Optional[str]] = [None]
        if engine.dialect.name in ("mssql", "postgresql"):
            default = insp.default_schema_name
            schemas += [s for s in insp.get_schema_names() if s != default and s.lower() not in SYSTEM_SCHEMAS and not s.lower().startswith(("db_", "pg_"))]
        for schema in schemas:
            for name in insp.get_table_names(schema=schema):
                if name.lower().startswith(("sqlite_", "sysdiagram", "__", "mspeer", "msreplication")):
                    continue
                cols = insp.get_columns(name, schema=schema)
                key = insp.get_pk_constraint(name, schema=schema).get("constrained_columns") or []
                t = Table(name, schema, [c["name"] for c in cols], {c["name"]: str(c["type"]).upper() for c in cols}, key[0] if len(key) == 1 else "")
                for fk in insp.get_foreign_keys(name, schema=schema):
                    if len(fk["constrained_columns"]) == 1 and fk["referred_columns"]:
                        t.declared[fk["constrained_columns"][0]] = (fk["referred_table"], fk["referred_columns"][0])
                self.tables.append(t)
        starts = [t.words[0] for t in self.tables if t.words]
        for prefix in {w for w in starts if len(starts) >= 4 and starts.count(w) >= 0.6 * len(starts)}:  # "oc_order", "oc_product"
            for t in self.tables:
                if t.words[:1] == [prefix] and len(t.words) > 1:
                    t.words = t.words[1:]

    def __enter__(self):
        self.conn = self.engine.connect()
        for t in self.tables:
            t.rows = self.conn.execute(select(func.count()).select_from(self._from(t))).scalar() or 0
        return self

    def __exit__(self, *_):
        self.conn.close()
        self.conn = None

    @staticmethod
    def _from(t: Table):
        return sql_table(t.name, *[column(c) for c in t.columns], schema=t.schema)

    def _scalar(self, query, default=0):
        try:
            return self.conn.execute(query).scalar() or default
        except Exception:  # text and image columns of old servers cannot be compared
            self.conn.rollback()
            return default

    def sample(self, t: Table, col: str, limit: int = 200) -> List[Any]:
        key = (t.schema, t.name, col)
        if key not in self._samples:
            c = self._from(t).c[col]
            try:
                self._samples[key] = [r[0] for r in self.conn.execute(select(c).where(c.isnot(None)).distinct().limit(limit)).fetchall()]
            except Exception:
                self.conn.rollback()
                self._samples[key] = []
        return self._samples[key]

    def is_unique(self, t: Table, cols: List[str]) -> bool:
        if len(cols) == 1 and t.key == cols[0]:
            return True
        key = (t.schema, t.name, *sorted(cols))
        if key not in self._unique:
            src = self._from(t)
            distinct = select(*[src.c[c] for c in cols]).where(src.c[cols[0]].isnot(None)).distinct().subquery()
            self._unique[key] = self._scalar(select(func.count()).select_from(distinct), -1) == t.rows > 0
        return self._unique[key]

    def share_found(self, t: Table, col: str, other: Table, key: str) -> float:
        """How many of the column's values exist in the key of the other table."""
        values = [v for v in self.sample(t, col) if str(v).strip() not in ("", "0", "-1", "00000000-0000-0000-0000-000000000000")]
        if not values:
            return 0.0
        target = self._from(other).c[key]
        return self._scalar(select(func.count()).select_from(select(target).where(target.in_(values)).distinct().subquery())) / len(values)

    def read(self, t: Table, cols: List[str]) -> pd.DataFrame:
        src = self._from(t)
        query = select(*[src.c[c] for c in cols])
        if t.rows > self.limit and t.key:
            query = query.order_by(src.c[t.key].desc()).limit(self.limit)
        frame = pd.DataFrame([tuple(r) for r in self.conn.execute(query).fetchall()], columns=cols)
        for c in cols:
            if frame[c].dtype == object:
                kind = type(next((v for v in frame[c] if v is not None), None)).__name__
                if kind == "Decimal":
                    frame[c] = pd.to_numeric(frame[c], errors="coerce")
                elif kind == "UUID":
                    frame[c] = frame[c].map(lambda v: v if v is None else str(v))
        return frame


class DatabaseMapper:
    def __init__(self, schema: Schema, overrides: Optional[Dict[str, str]] = None):
        self.schema = schema
        schema.limit = self.limit = max_rows()
        self.overrides = overrides or {}  # "table.column" -> role chosen by the user
        self.tables = [t for t in schema.tables if t.rows]
        self._links: Dict[Table, Dict[str, Link]] = {}
        self._labels: Dict[Table, str] = {}
        self._keys: Dict[Tuple[Table, Optional[bool]], str] = {}
        self._beside: List[Tuple[Table, str, str, str]] = []  # names kept in another table: (table, name column, my key, its key)
        self._product: Optional[Table] = None  # the item table of the sales, when its name does not say what it is
        self._buying = False  # suppliers matter only in purchases
        self.notes: List[str] = []
        self.used: List[Table] = []

    # ------------------------------------------------------------ columns
    def role(self, t: Table, col: str) -> str:
        return self.overrides.get(f"{t.name}.{col}", role_of(col))

    def col_of(self, t: Table, *roles: str) -> str:
        """The column with the first of these roles. The user's choice first, then a filled one, then the shortest name."""
        for role in roles:
            found = [c for c in t.columns if self.role(t, c) == role]
            if role == "product":
                found = [c for c in found if f"{t.name}.{c}" in self.overrides or self._has_letters(t, c)]
            if found:
                return min(found, key=lambda c: (f"{t.name}.{c}" not in self.overrides, self._is_empty(t, c), role == "code" and c == self.key_of(t),
                                                 role == "date" and bool(set(full_words(c).split()) & LATER_DATES), len(c)))
        return ""

    def _is_empty(self, t: Table, col: str) -> bool:
        return not any(str(v).strip() not in ("", "0", "0.0", "0.00") for v in self.schema.sample(t, col))

    def _has_letters(self, t: Table, col: str) -> bool:
        values = [str(v) for v in self.schema.sample(t, col) if str(v).strip()]
        return bool(values) and not _GUID.match(values[0]) and sum(bool(re.search(r"[^\W\d_]", v)) for v in values) >= len(values) * 0.5

    def _is_number(self, t: Table, col: str) -> bool:
        if any(k in t.types[col] for k in ("INT", "REAL", "FLOAT", "DOUBLE", "NUMERIC", "DECIMAL", "MONEY")):
            return True
        values = self.schema.sample(t, col)
        return bool(values) and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values)

    @staticmethod
    def _useful(t: Table) -> List[str]:
        return [c for c in t.columns if not any(k in t.types[c] for k in ("BLOB", "BINARY", "IMAGE", "XML"))]

    @staticmethod
    def _about(col: str) -> str:
        """The thing a key column points to: "CustNo" is about a customer."""
        return next((ENTITY_OF_WORD[w] for w in reversed(full_words(col).split()) if w in ENTITY_OF_WORD), "")

    def label_col(self, t: Table) -> str:
        """The column that a person would read to know which row this is. A first and last name are read together: "first+last"."""
        if t in self._labels:
            return self._labels[t]
        words = {full_words(c).replace(" ", ""): c for c in t.columns}
        for one, two in (("firstname", "lastname"), ("fname", "lname"), ("اسماول", "اسماخير"), ("اسماول", "عائله")):
            if one in words and two in words and not self._is_empty(t, words[one]) and "companyname" not in words:
                self._labels[t] = f"{words[one]}+{words[two]}"
                return self._labels[t]
        best, best_score = "", 0.0
        for i, c in enumerate(self._useful(t)):
            if self._is_number(t, c) or c == t.key or c in t.declared:
                continue
            values = [str(v) for v in self.schema.sample(t, c) if str(v).strip()]
            if not self._has_letters(t, c):
                continue
            words = set(full_words(c).split())
            score = 1.0 + 6 * bool(words & {"name", "اسم", "title"}) + 3 * bool(words & {"description", "وصف", "بيان", "عنوان", "login"})
            score += 3 * bool(t.entity and any(ENTITY_OF_WORD.get(w) == t.entity for w in words))
            score += 2 * any(re.search(r"[؀-ۿ]", v) for v in values)
            score -= 5 * bool(words & {"phone", "mobile", "address", "email", "notes", "note", "password", "هاتف", "ملاحظات", "barcode", "code", "latin", "english", "en", "short", "type", "unit"})
            score += len(values) / max(min(t.rows, 200), 1) - i * 0.01
            if score > best_score:
                best, best_score = c, score
        if best_score < 6:  # no real name here: some programs keep names in a table of their own, one row for each
            self._labels[t] = best
            beside = self._label_beside(t)
            best = beside or best
        self._labels[t] = best
        return best

    def _label_beside(self, t: Table) -> str:
        """"@3" for names that are kept in another table: "oc_product" and "oc_product_description", "Customer" and "Person"."""
        key = self.key_of(t)
        for other in self.tables:
            if other is t or other.is_document or other.has(DEAD_WORDS):
                continue
            mine = next((c for c, x in self.links(t).items() if x.target is other and other.entity in ("", t.entity)), "")
            theirs = next((c for c, x in self.links(other).items() if x.target is t), "") if key else ""
            if not mine and (not theirs or not set(t.stems) <= other.stems or other.rows > t.rows * 5):
                continue
            label = self.label_col(other)
            if label and not label.startswith("@") and ("+" in label or set(full_words(label).split()) & {"name", "title", "اسم"}):
                self._beside.append((other, label, mine or key, self.links(t)[mine].keys[0] if mine else theirs))
                return f"@{len(self._beside) - 1}"
        return ""

    def source_name(self, t: Table, col: str) -> str:
        if col.startswith("@"):
            other, label, _, _ = self._beside[int(col[1:])]
            return f"{other.name}.{label}"
        return f"{t.name}.{col}"

    # -------------------------------------------------------------- links
    def _is_guid(self, t: Table, col: str) -> bool:
        sample = self.schema.sample(t, col)
        return bool(sample) and bool(_GUID.match(str(sample[0])))

    def key_of(self, t: Table, guid: Optional[bool] = None) -> str:
        """The column that identifies a row. guid: only a key of that sort, because other tables point to it with the same sort."""
        if (t, guid) not in self._keys:
            named = [c for c in t.columns if c != t.key and set(full_words(c).split()) & KEY_WORDS]
            named.sort(key=lambda c: not set(full_words(c).split()) & {"id", "guid", "uid", "uuid"})
            options = ([t.key] if t.key else []) + named[:5]
            self._keys[t, guid] = next((c for c in options if (guid is None or self._is_guid(t, c) == guid) and self.schema.is_unique(t, [c])), "")
        return self._keys[t, guid]

    def links(self, t: Table) -> Dict[str, Link]:
        """The columns of a table that point to a row of another table."""
        if t not in self._links:
            self._links[t] = {}
            self._links[t] = {c: link for c in t.columns if (link := self._link(t, c))}
        return self._links[t]

    @staticmethod
    def _names_itself(t: Table, about: List[str]) -> bool:
        """Whether a key with these words is the table's own number: "TrackId" in Track, but not in PlaylistTrack."""
        stems = {w.rstrip("s") for w in about}
        return not about or stems == t.stems or (len(t.words) == 1 and t.entity != "" and {ENTITY_OF_WORD.get(w) for w in about} == {t.entity})

    def _link(self, t: Table, col: str) -> Optional[Link]:
        if col in t.declared:
            name, key = t.declared[col]
            other = next((o for o in self.tables if o.name.lower() == name.lower()), None)
            if other and self.schema.is_unique(other, [key]):
                return Link([col], other, [key])
        if any(k in t.types[col] for k in ("DATE", "TIME", "FLOAT", "REAL", "MONEY", "BLOB", "BINARY", "BOOL", "BIT")):
            return None
        words = full_words(col).split()
        about = [w for w in words if w not in KEY_WORDS]
        if col in (t.key, self.key_of(t)) and self._names_itself(t, about):
            return None
        guid = self._is_guid(t, col)
        if not guid and not set(words) & KEY_WORDS and not any(w in ENTITY_OF_WORD or w in SALE_WORDS or w == "type" for w in about):
            return None
        if role_of(col) in ("phone", "tax", "qty", "unit_price", "total", "net", "cost", "discount", "stock", "min_level"):
            return None
        entity = self._about(col)
        options = []
        for other in self.tables:
            key = self.key_of(other, guid) if other is not t else ""
            if not key or (other.has(DEAD_WORDS) and not t.has(DEAD_WORDS)):
                continue
            same_name = bool(about) and about == [w for w in full_words(key).split() if w not in KEY_WORDS]
            same_thing = bool(entity) and other.entity == entity and not other.is_document
            score = 3 * same_name + 3 * same_thing + 2 * bool(other.stems & {w.rstrip("s") for w in about})
            if not score and about and len(other.words) <= 2:  # specialty_id and specialties, رقم_القسم and الأقسام
                score = 2 * any(similarity(w, n) >= 0.85 for w in about if w not in LINE_WORDS for n in other.words)
            if score and self._names_itself(other, [w for w in full_words(key).split() if w not in KEY_WORDS]):
                score += 1  # the table this key belongs to, not one that only mentions it
            score += 2 * bool(about and about[0] in ("parent", "header", "head", "master", "رئيسي"))
            if not score and not guid:
                continue
            shared = len((t.stems & other.stems) - LINE_WORDS - HEAD_WORDS)
            against = sum(t.has(g) != other.has(g) for g in (PURCHASE_WORDS, RETURN_WORDS)) if other.is_document and t.is_document else 0
            options.append((score + shared - 2 * against, other, key))
        for _, other, key in sorted(options, key=lambda o: -o[0])[:60 if guid else 6]:
            if self.schema.share_found(t, col, other, key) >= 0.85:
                return Link([col], other, [key])
        return None

    def header_link(self, t: Table) -> Optional[Link]:
        """From the rows of an invoice to the invoice itself. The number may repeat for every branch, type or year."""
        direct = [x for x in self.links(t).values() if self.col_of(x.target, "date") and (x.target.is_document or not x.target.entity) and x.target.rows <= t.rows * 1.5]
        if direct:
            return max(direct, key=lambda x: (bool(x.target.stems & t.stems), x.target.rows))
        names = {full_words(c): c for c in t.columns}
        best = None
        for other in self.tables:
            if other is t or not self.col_of(other, "date") or not self.col_of(other, "total", "net", "invoice") or other.has(DEAD_WORDS):
                continue
            shared = [(names[full_words(c)], c) for c in other.columns if full_words(c) in names and role_of(c) not in ("qty", "total", "net", "unit_price", "discount", "notes")]
            for combo in [c for size in (2, 3) for c in combinations(shared[:7], size)]:
                mine, theirs = [c for c, _ in combo], [c for _, c in combo]
                if any(role_of(c) == "invoice" or set(full_words(c).split()) & KEY_WORDS for c in theirs) and self.schema.is_unique(other, theirs) and not self.schema.is_unique(t, mine):
                    affinity = len(other.stems & t.stems) - 2 * sum(t.has(g) != other.has(g) for g in (PURCHASE_WORDS, RETURN_WORDS))
                    if best is None or affinity > best[0]:
                        best = (affinity, Link(mine, other, theirs))
                    break
        return best[1] if best else None

    # ---------------------------------------------------------- documents
    def candidates(self) -> List[Dict[str, Any]]:
        """Tables that hold what was sold or bought, with the table of invoices they belong to. The best comes first."""
        out = []
        for t in self.tables:
            qty, links = self.col_of(t, "qty"), self.links(t)
            product = next((x for c, x in links.items() if (x.target.entity or self._about(c)) == "product" and not x.target.is_document), None)
            if not product:  # the link itself says nothing: an item table has a name and a price
                product = next((x for x in links.values() if not x.target.entity and not x.target.is_document and self.label_col(x.target) and self.col_of(x.target, "unit_price", "cost")), None)
            money = self.col_of(t, "unit_price", "total", "net", "cost") or (product and self.col_of(product.target, "unit_price"))
            if not qty or not money or not (product or self.col_of(t, "product", "code")):
                continue
            head = self.header_link(t)
            if head or self.col_of(t, "date"):
                out.append({"lines": t, "head": head, "product": product})
        heads = {c["head"].target for c in out if c["head"]}
        for t in self.tables:  # invoices without their items
            if t not in heads and not any(c["lines"] is t for c in out) and self.col_of(t, "date") and self.col_of(t, "net", "total") and (
                    t.has(SALE_WORDS | RETURN_WORDS | PURCHASE_WORDS) or any(x.target.entity == "customer" for x in self.links(t).values())):
                out.append({"lines": None, "head": Link([], t, [k for k in [self.key_of(t)] if k]), "product": None})
        for c in out:
            tables = [x for x in (c["lines"], c["head"].target if c["head"] else None) if x]
            has = lambda words: any(x.has(words) for x in tables)  # noqa: E731
            parties = {self._about(col) for x in tables for col in x.columns}
            c["kind"] = "purchase" if has(PURCHASE_WORDS) or ("supplier" in parties and "customer" not in parties) else "return" if has(RETURN_WORDS) else "sale"
            c["score"] = (3 * has(SALE_WORDS) + 2 * ("customer" in parties) + 3 * (c["lines"] is not None) + len(str(tables[0].rows))
                          + (c["product"] is not None) - 10 * has(DEAD_WORDS) - 8 * has(OTHER_WORDS))
        return sorted((c for c in out if c["score"] > 0), key=lambda c: -c["score"])

    def _read(self, t: Table, cols: List[str]) -> pd.DataFrame:
        if t not in self.used:
            self.used.append(t)
            if t.rows > self.limit:
                self.notes.append(f"الجدول {t.name} أكبر من ذاكرة السيرفر، فانقرأ منه آخر {self.limit:,} سطر.")
        beside = {c: self._beside[int(c[1:])] for c in cols if c.startswith("@")}
        cols = [c for c in cols if c not in beside] + [mine for _, _, mine, _ in beside.values()]
        plain = list(dict.fromkeys(part for c in cols for part in ([c] if c in t.columns else c.split("+"))))
        frame = self.schema.read(t, plain)
        for c, (other, label, mine, theirs) in beside.items():
            names = self._read(other, [theirs, label]).dropna(subset=[label])
            frame[c] = frame[mine].map(text_key).map(dict(zip(names[theirs].map(text_key), names[label])))
        for c in cols:
            if c not in frame:
                frame[c] = frame[c.split("+")].apply(lambda row: " ".join(str(v).strip() for v in row if v is not None and str(v).strip()) or None, axis=1)
        return frame

    def _lookup(self, left: pd.DataFrame, columns: List[str], link: Link, wanted: Dict[str, str]) -> pd.DataFrame:
        """Columns of the linked table for every row of `left`. wanted is {new name: column in the linked table}."""
        other = self._read(link.target, link.keys + list(wanted.values()))
        keys = [f"__k{i}" for i in range(len(link.keys))]
        right = pd.DataFrame({**{k: text_keys(other[c]) for k, c in zip(keys, link.keys)}, **{new: other[c] for new, c in wanted.items()}})
        mine = pd.DataFrame({k: text_keys(left[c]) for k, c in zip(keys, columns)})
        return mine.merge(right.dropna(subset=keys).drop_duplicates(keys), on=keys, how="left")[list(wanted)].set_axis(left.index)

    def _describe(self, frame: pd.DataFrame, t: Table, prefix: str, out: pd.DataFrame, names: Dict[str, str], skip: Tuple[str, ...] = (), depth: int = 0) -> None:
        """Adds the customer, item, branch and so on to `out` from the tables that the columns of `t` point to."""
        for col, link in self.links(t).items():
            target = link.target
            if col in skip or target.is_document or f"{prefix}{col}" not in frame:
                continue
            entity = self.overrides.get(f"{t.name}.{col}") or ("product" if target is self._product else "") or self._about(col) or target.entity
            if not entity or (entity == "supplier" and not self._buying):
                continue
            inner = self.links(target) if depth < 3 else {}
            label, wanted = self.label_col(target), {}
            if label and entity not in out:
                wanted[entity] = label
            extra = ("code", "cost", "brand", "category", "size", "color", *(() if {"unit_price", "total", "net"} & set(out) else ("unit_price",))) if entity == "product" else ("city",) if entity in ("customer", "branch") else ()
            for role in extra:
                c = self.col_of(target, role)
                # the city of a sale is the city of its branch when the branches have one: every sale has a branch,
                # while many are made to a customer nobody wrote down
                again = entity == "branch" and role == "city"
                if c and (role not in out or again) and c not in inner and not self._is_empty(target, c) and not (role == "code" and c in (link.keys[0], label) and self._is_number(target, c)):
                    wanted[role] = c
            onward = {"product": ("product", "category", "brand"), "customer": ("city",)}.get(entity, ())
            follow = {c: x for c, x in inner.items() if not x.target.is_document and x.target is not t and (self._about(c) or x.target.entity) in onward}
            if not wanted and not follow:
                continue
            got = self._lookup(frame, [f"{prefix}{col}"], link, {**wanted, **{f"@{c}": c for c in follow}})
            for role, source in wanted.items():
                if got[role].notna().any():
                    out[role], names[role] = got[role], self.source_name(target, source)
                    if role == entity and role in ("customer", "employee"):
                        out[role] = self._tell_apart(frame[f"{prefix}{col}"], out[role], link)
            if follow:
                self._describe(got, target, "@", out, names, tuple(c for c in inner if c not in follow), depth + 1)

    def _tell_apart(self, keys: pd.Series, people: pd.Series, link: "Link") -> pd.Series:
        """Two customers (or employees) with the same name stay two: a name that more than one of them has gets
        their phone after it, or their number when there is no phone. A name nobody else has stays as it is."""
        tags = text_keys(keys)
        pairs = pd.DataFrame({"name": people, "key": tags}).dropna().drop_duplicates()
        many = pairs.groupby("name")["key"].nunique()
        shared = set(many[many > 1].index)
        if not shared:
            return people
        phone = self.col_of(link.target, "phone")
        if phone:
            phones = text_keys(self._lookup(keys.to_frame("k"), ["k"], link, {"phone": phone})["phone"])
            phones = phones.where(phones.astype(str).str.strip().ne("") & phones.notna())
            if phones.notna().any() and phones.groupby(tags).nunique().le(1).all():  # one phone for one person
                tags = phones.where(phones.notna(), "#" + tags.astype(str))
            else:
                tags = "#" + tags.astype(str)
        else:
            tags = "#" + tags.astype(str)
        which = people.isin(shared) & tags.notna() & keys.notna()
        return people.where(~which, people.astype(str) + " (" + tags.astype(str) + ")")

    def documents(self, candidate: Dict[str, Any]) -> Tuple[pd.DataFrame, Dict[str, str]]:
        """One row per sold item with everything known about it, in role names. Canceled rows are already gone."""
        lines, head, names = candidate["lines"], candidate["head"], {}
        self._buying = candidate["kind"] == "purchase"
        self._product = candidate["product"].target if candidate["product"] else self._product
        if lines is not None:
            frame = self._read(lines, self._useful(lines)).rename(columns=lambda c: f"L.{c}")
            if head:
                got = self._lookup(frame, [f"L.{c}" for c in head.columns], head, {f"H.{c}": c for c in self._useful(head.target)})
                frame = pd.concat([frame, got], axis=1)[got[f"H.{head.keys[0]}"].notna()].reset_index(drop=True)
        else:
            frame = self._read(head.target, self._useful(head.target)).rename(columns=lambda c: f"H.{c}")
        parts = [(t, p) for t, p in ((lines, "L."), (head.target if head else None, "H.")) if t is not None]

        out = pd.DataFrame(index=frame.index)
        for t, prefix in parts:
            linked = self.links(t)
            for role in _LINE_ROLES:
                c = self.col_of(t, role)
                if role == "product" and prefix == "L." and not c:
                    c = next((x for x in t.columns if role_of(x) == "name" and self._has_letters(t, x)), "")
                if not c or f"{prefix}{c}" not in frame or self._is_empty(t, c) or (c in linked and role != "invoice"):
                    continue  # a number that points to a name is read below
                if role in _NAMED_THINGS and self._is_number(t, c):
                    continue
                if prefix == "H." and lines is not None:
                    if role in ("cost", "profit", "qty", "unit_price", "product", "code"):
                        continue
                    if role in ("total", "net", "discount"):
                        role = f"head_{role}"
                if role not in out:
                    out[role], names[role] = frame[f"{prefix}{c}"], f"{t.name}.{c}"
        if head and head.keys:
            keys = [text_keys(frame[f"H.{k}"]).astype(str) for k in head.keys]
            out["__doc"] = keys[0] if len(keys) == 1 else keys[0].str.cat(keys[1:], sep="-")
            if "invoice" not in out:
                number = self._number_col(head)
                out["invoice"], names["invoice"] = frame[f"H.{number}"], f"{head.target.name}.{number}"
            elif out.groupby("invoice")["__doc"].nunique().max() > 1:
                out["invoice"] = out["__doc"]  # the same number in two branches is two invoices
        if head:
            self._describe(frame, head.target, "H.", out, names)
        if lines is not None:
            self._describe(frame, lines, "L.", out, names, skip=tuple(head.columns) if head else ())
        out.attrs["discount"] = names.get("discount", "")
        out["__kind"] = self._row_kinds(frame, parts)
        if candidate["kind"] != "sale":
            out["__kind"] = out["__kind"].where(out["__kind"] == "drop", candidate["kind"])
        self._settle_amounts(out, lines is not None)
        if candidate["kind"] == "sale" and "__doc" in out and not (out["__kind"] == "return").any():
            below_zero = pd.to_numeric(out["net"], errors="coerce").groupby(out["__doc"]).transform("sum") < 0
            if below_zero.mean() < 0.5:  # some programs write a return as an invoice with a negative value
                out.loc[below_zero & (out["__kind"] == "sale"), "__kind"] = "return"
        cut = (lines if lines is not None else head.target if head else None)
        if cut is not None and cut.rows > self.limit and "date" in out:
            # Only the newest rows were read. Keep whole days from the first complete one, and do not add the older
            # invoices without their items: every answer then covers the same days, and the user is told which
            days = pd.to_datetime(out["date"], errors="coerce").dt.normalize()
            first = days.min()
            if pd.notna(first):
                out = out[days > first].reset_index(drop=True)
                start = (first + pd.Timedelta(days=1)).date().isoformat()
                self.notes = [n for n in self.notes if cut.name not in n]
                self.notes.append(f"جدول {cut.name} فيه {cut.rows:,} سطر، أكثر من ذاكرة السيرفر، فانقرأت المبيعات من {start} لآخر يوم فيه."
                                  f" الأسئلة عن فترة أقدم ما إلها بيانات. (STOREAI_MAX_DB_ROWS بيرفع الحد إذا الذاكرة بتسمح)")
            return out[out["__kind"] != "drop"].reset_index(drop=True), names
        if lines is not None and head and head.keys:
            alone, _ = self.documents({"lines": None, "head": Link([], head.target, head.keys), "product": None, "kind": candidate["kind"]}) if head.target.rows > out["__doc"].nunique() else (None, None)
            if alone is not None and not alone.empty:
                alone = alone[~alone["__doc"].isin(set(out["__doc"])) & (pd.to_numeric(alone["net"], errors="coerce").fillna(0) != 0)]
                if 0 < len(alone) < out["__doc"].nunique():
                    out = pd.concat([out, alone[[c for c in alone if c in out]]], ignore_index=True)
                    self.notes.append(f"{len(alone):,} فاتورة ما إلها أصناف مسجلة، فانحسبت قيمتها بالمبيعات بدون اسم صنف.")
        return out[out["__kind"] != "drop"].reset_index(drop=True), names

    def _number_col(self, head: Link) -> str:
        """The invoice number that people use, when the key is an internal one."""
        t = head.target
        shown = [c for c in t.columns if c not in head.keys and set(full_words(c).split()) & {"number", "name", "ref", "رقم"} and c not in self.links(t)
                 and not self._is_guid(t, c) and role_of(c) not in ("phone", *_NAMED_THINGS[:3])]
        return next((c for c in shown if self.schema.is_unique(t, [c])), head.keys[0])

    def _row_kinds(self, frame: pd.DataFrame, parts: List[Tuple[Table, str]]) -> pd.Series:
        """sale, return, purchase or drop for every row: from document types, status columns and deleted marks."""
        kinds = pd.Series("sale", index=frame.index, dtype=object)

        def mark(values: pd.Series, meaning: Dict[Any, str]):
            found = values.map(meaning)
            for kind in ("purchase", "return", "drop"):  # a canceled return is canceled
                kinds[(found == kind) & (kinds != "drop")] = kind

        for t, prefix in parts:
            linked = self.links(t)
            for c in self._useful(t):
                if f"{prefix}{c}" not in frame:
                    continue
                values, words = frame[f"{prefix}{c}"], full_words(c)
                drop, back = bool(_FLAG_DROP.search(words)), bool(_FLAG_RETURN.search(words))
                if drop or back:
                    texts = values.dropna().map(lambda v: str(v).strip().lower())
                    if texts.isin(_YES_OR_NO).all():
                        yes = values.map(lambda v: str(v).strip().lower() in _YES)
                        kinds[yes & (kinds != "drop")] = "drop" if drop else "return"
                    continue
                if c in linked:
                    link = linked[c]
                    if link.target.rows > 60 or link.target.entity or link.target.is_document:
                        continue
                    other = self._read(link.target, self._useful(link.target))
                    texts = [x for x in other.columns if x != link.keys[0] and not self._is_number(link.target, x)]
                    meaning = {text_key(k): self._doc_kind(" ".join(str(v) for v in row)) for k, row in zip(other[link.keys[0]], other[texts].values)}
                    if {m for m in meaning.values() if m} - {"sale"}:
                        mark(text_keys(values), meaning)
                    continue
                options = self.schema.sample(t, c)
                if self._is_number(t, c):
                    if self.role(t, c) == "doc_type" and 2 <= len(options) <= 15:
                        self.notes.append(f"العمود {t.name}.{c} (نوع الحركة) أرقام بدون شرح لمعناها، فكل الأنواع انحسبت مبيعات. تأكد إن إجمالي المبيعات مطابق لبرنامجك.")
                elif 1 <= len(options) <= 15 and max(len(str(o)) for o in options) <= 40 and self.role(t, c) not in (*_NAMED_THINGS, "notes", "city", "date"):
                    meaning = {v: self._doc_kind(str(v)) for v in options}
                    if {m for m in meaning.values() if m} - {"sale"}:
                        mark(values, meaning)
        return kinds

    @staticmethod
    def _doc_kind(text: str) -> str:
        words = normalize_arabic(text)
        found = [kind for kind, rx in _DOC_KINDS if rx.search(words)]
        if "return" in found and "purchase" in found:
            return "drop"  # goods sent back to the supplier are neither sales nor purchases
        return found[0] if found else ""

    def _settle_amounts(self, out: pd.DataFrame, has_lines: bool) -> None:
        """What was really paid for every row. A discount on the whole invoice is shared between its items."""
        number = lambda role: pd.to_numeric(out[role], errors="coerce") if role in out else None  # noqa: E731
        qty, price, total, net, discount = (number(r) for r in ("qty", "unit_price", "total", "net", "discount"))
        if not has_lines:
            out["net"] = net if net is not None else total - discount.fillna(0) if discount is not None else total
            out.drop(columns=["total"], errors="ignore", inplace=True)
            return
        plain = qty * price if qty is not None and price is not None else None
        if discount is not None and plain is not None:
            percent = self._as_percent(out.attrs.get("discount", ""), discount, plain, net if net is not None else total)
            discount = plain * percent if percent is not None else discount
        value = next((v for v in (net, total, plain) if v is not None), pd.Series(0.0, index=out.index))
        value = value.fillna(plain if plain is not None else 0)
        if net is None and discount is not None and plain is not None and self._total_before_discount(total, plain, discount):
            value = value - discount.fillna(0)  # the row total was written before its own discount
        head_total, head_net, head_discount = (number(r) for r in ("head_total", "head_net", "head_discount"))
        target = head_net
        if target is None and head_total is not None:
            target = head_total - head_discount.fillna(0) if head_discount is not None else head_total
            if head_discount is not None and "__doc" in out:
                whole = value.groupby(out["__doc"]).transform("sum")
                cut = head_discount.fillna(0) > 0
                if cut.any() and ((head_total + head_discount - whole).abs() < 0.05)[cut].mean() > 0.8:
                    target = head_total  # this total is already after the discount
        if target is not None and "__doc" in out:
            whole = value.groupby(out["__doc"]).transform("sum")
            share = (target.abs() / whole.abs()).where(whole.abs() > 0.0001)
            if share.notna().any() and share.dropna().between(0, 1.35).mean() > 0.9 and share.median() > 0.5:
                value = value * share.fillna(1.0)
                if ((share - 1).abs() > 0.005).any():
                    self.notes.append("الخصم أو الضريبة المكتوبة على الفاتورة كاملة انقسمت على أصنافها، حتى تطلع المبيعات هي المبلغ المدفوع فعلاً.")
        if plain is not None:
            off = (plain.abs() - value.abs()).round(4)
            if (off > 0.005).any() and (off >= -0.005).mean() > 0.95:
                out["discount"] = off.clip(lower=0)
            elif "discount" in out:
                out.drop(columns=["discount"], inplace=True)
        out["net"] = value
        out.drop(columns=["total", "head_total", "head_net", "head_discount"], errors="ignore", inplace=True)
        if "cost" in out and price is not None and (number("cost") > price * 1.5)[qty.abs() > 1].mean() > 0.6:
            out["cost"] = number("cost") / qty.abs().where(qty != 0)  # the cost of the whole row, not of one piece
        if qty is not None and (qty < 0).mean() > 0.9:  # stock movements write what went out as negative
            out["qty"], out["net"] = -qty, out["net"].abs()

    @staticmethod
    def _total_before_discount(total: Optional[pd.Series], plain: pd.Series, discount: pd.Series) -> bool:
        """Whether a row's total is its price before its own discount, so the discount is still to be taken off.
        Only the rows that have a discount can tell: most rows have none, and their total is the price either way."""
        if total is None:
            return True
        cut = discount.fillna(0).abs() > 0.005
        if not cut.any():
            return False
        before = ((total - plain).abs() <= 0.01)[cut].mean()
        after = ((total - (plain - discount.fillna(0))).abs() <= 0.01)[cut].mean()
        return before > after

    @staticmethod
    def _as_percent(name: str, discount: pd.Series, plain: pd.Series, paid: Optional[pd.Series]) -> Optional[pd.Series]:
        """The discount as a share of the price when it is written as 0.1 or 10%, None when it is an amount of money."""
        cut = discount.fillna(0)
        some = (cut > 0) & (plain > 0)
        if not some.any():
            return None
        share = cut / 100 if cut.max() > 1 else cut
        if paid is not None and ((paid - plain).abs() > 0.01)[some].mean() > 0.5:  # the paid amount shows which one it is
            return share if ((plain * (1 - share) - paid).abs()[some]).median() < ((plain - cut - paid).abs()[some]).median() else None
        named = bool(re.search(r"percent|pct|rate|نسبه|٪|%", full_words(name.split(".")[-1])))
        return share if (named and cut.max() <= 100) or (cut.max() <= 1 and (cut[some] % 1 != 0).mean() > 0.9 and plain.median() > 2) else None

    # -------------------------------------------------------------- stock
    def items(self, product: Optional[Link]) -> Optional[ImportedTable]:
        """The item list with prices, and the quantity of every item when the program keeps it."""
        if product:
            table = product.target
            for _ in range(2):  # the name and the price may be kept one table further away
                inner = next((x for c, x in self.links(table).items() if (self._about(c) or x.target.entity) == "product" and not x.target.is_document), None)
                if inner and not (self.label_col(table) and self.col_of(table, "unit_price", "cost")):
                    table = inner.target
        else:
            options = [t for t in self.tables if not t.is_document and not t.has(DEAD_WORDS) and self.label_col(t)
                       and (t.entity == "product" or self.col_of(t, "stock")) and self.col_of(t, "unit_price", "cost", "stock", "qty")]
            table = max(options, key=lambda t: (t.entity == "product", t.rows), default=None)
        label = self.label_col(table) if table else ""
        if not label:
            return None
        frame = self._read(table, [*self._useful(table), label])
        out, names = pd.DataFrame({"product": frame[label]}), {"product": self.source_name(table, label)}
        linked, key = self.links(table), self.key_of(table)
        for role in ("code", "category", "dept", "brand", "unit_price", "cost", "min_level", "stock", "size", "color", "branch"):
            c = self.col_of(table, role) or (self.col_of(table, "qty") if role == "stock" else "")
            if not c or c in linked or c == label or (role == "code" and c == key and self._is_number(table, c)) or (role != "stock" and self._is_empty(table, c)):
                continue
            out[role], names[role] = frame[c], f"{table.name}.{c}"
        self._describe(frame.rename(columns=lambda c: f"P.{c}"), table, "P.", out, names)
        stock = self._stock_table(table)
        if stock:
            out = self._join_stock(out, names, frame, *stock)
        out = out[out["product"].notna()].reset_index(drop=True)
        result = self.table("الأصناف", out, names)
        result.kind = "stock" if "stock" in out else "items"
        return result

    def _stock_table(self, items: Table) -> Optional[Tuple[Table, List[Link]]]:
        """A table with the quantity of every item (and store) now. Movements have a date and an amount, so they are not it."""
        best = None
        for t in self.tables:
            qty = self.col_of(t, "stock", "qty")
            if t is items or t.is_document or t.has(DEAD_WORDS | OTHER_WORDS) or not qty or self.col_of(t, "total", "net"):
                continue
            for link in self.links(t).values():
                path = [link]
                if link.target is not items:
                    inner = next((x for x in self.links(link.target).values() if x.target is items), None)
                    if not inner or link.target.is_document:
                        continue
                    path.append(inner)
                score = 2 * t.has(STOCK_WORDS) + (self.role(t, qty) == "stock") - 3 * (t.rows > items.rows * 60)
                if best is None or score > best[0]:
                    best = (score, t, path)
        return (best[1], best[2]) if best and best[0] >= 0 else None

    def _join_stock(self, out: pd.DataFrame, names: Dict[str, str], frame: pd.DataFrame, t: Table, path: List[Link]) -> pd.DataFrame:
        stock = self._read(t, self._useful(t))
        qty, limit = self.col_of(t, "stock", "qty"), self.col_of(t, "min_level")
        if len(path) == 1:
            item = stock[path[0].columns[0]]
        else:
            item = self._lookup(stock, path[0].columns, path[0], {"k": path[1].columns[0]})["k"]
        rows, shown = pd.DataFrame({"__item": item.map(text_key), "stock": pd.to_numeric(stock[qty], errors="coerce").fillna(0)}), {}
        self._describe(stock.rename(columns=lambda c: f"S.{c}"), t, "S.", rows, shown, skip=(path[0].columns[0],))
        by = [c for c in ("branch",) if c in rows]
        how = {"stock": "sum"}
        if limit:
            rows["min_level"], names["min_level"], how["min_level"] = pd.to_numeric(stock[limit], errors="coerce"), f"{t.name}.{limit}", "max"
        rows = rows.groupby(["__item", *by], dropna=False, as_index=False).agg(how)
        base = out.drop(columns=[c for c in (*how, "branch") if c in out])
        base["__item"] = frame[path[-1].keys[0]].map(text_key)
        merged = base.merge(rows, on="__item", how="left").drop(columns="__item")
        merged["stock"] = merged["stock"].fillna(0)
        names["stock"] = f"{t.name}.{qty}"
        if by:
            names["branch"] = shown.get("branch", "")
            held = merged.groupby("branch", dropna=False)["stock"].transform(lambda s: s.abs().sum())
            if (held > 0).any():  # a store that never holds anything would look like a shortage of everything
                merged = merged[held > 0]
        return merged

    # ------------------------------------------------------------- result
    @staticmethod
    def table(name: str, out: pd.DataFrame, names: Dict[str, str]) -> ImportedTable:
        out = out[[c for c in out.columns if not c.startswith("__")]]
        result = build_table(name, out, [ROLE_NAMES.get(c, c) for c in out.columns], [c if c in ROLE_NAMES else "" for c in out.columns], [])
        for c in result.columns:
            c["original"] = names.get(c["role"]) or c["original"]
        return result

    @staticmethod
    def _tables_text(candidate: Dict[str, Any]) -> str:
        return " + ".join(x.name for x in (candidate["head"].target if candidate["head"] else None, candidate["lines"]) if x)

    def build(self) -> Optional[MappedDatabase]:
        candidates = self.candidates()
        tables: List[ImportedTable] = []
        sources: Dict[str, str] = {}
        sale = next((c for c in candidates if c["kind"] == "sale"), None)
        if sale:
            rows, names = self.documents(sale)
            sources["sales"] = self._tables_text(sale)
            sold, bought = rows[rows["__kind"].isin(("sale", "return"))], rows[rows["__kind"] == "purchase"]
            back = next((c for c in candidates if c["kind"] == "return" and (c["lines"] is None) == (sale["lines"] is None)), None)
            if back and not (rows["__kind"] == "return").any():
                returned, _ = self.documents(back)
                sold = pd.concat([sold, returned[[c for c in returned if c in sold]]])
                sources["returns"] = self._tables_text(back)
            if sold.empty or "date" not in sold or pd.to_numeric(sold["net"], errors="coerce").isna().all():
                sale = None
            else:
                tables.append(self._sales(sold.reset_index(drop=True), names))
                purchase = next((c for c in candidates if c["kind"] == "purchase" and c["lines"] is not None), None)
                if bought.empty and purchase:
                    bought, names = self.documents(purchase)
                    sources["purchases"] = self._tables_text(purchase)
                if not bought.empty and "date" in bought:
                    buys = self.table("المشتريات", bought.reset_index(drop=True).rename(columns={} if "supplier" in bought else {"customer": "supplier"}), names)
                    buys.kind = "purchases"
                    tables.append(buys)
        documents = {x for c in candidates if not (c is sale and sale["lines"] is None) for x in (c["lines"], c["head"].target if c["head"] else None) if x}
        items = self.items(sale["product"] if sale else None)
        if items is not None and (sale or (items.kind == "stock" and len(self.used) > 1)):  # one plain item table is already easy to ask
            tables.append(items)
        elif sale and (listed := item_list_from_sales(tables[0])):
            tables.append(listed)
        stock = next((c["name"] for c in items.columns if c["role"] == "stock"), None) if items is not None else None
        only_says_yes = stock is not None and set(pd.to_numeric(items.frame[stock], errors="coerce").dropna().unique()) <= {0, 1}  # cars that are free or not, rather than goods
        if tables:
            tables += self._other_tables(documents)
        elif (items is None or only_says_yes) and not any(t.has(SALE_WORDS - {"ticket", "tickets"}) or t.has(STOCK_WORDS) or t.entity == "product" for t in self.tables):  # a company that sells nothing: every table, with names in place of numbers
            tables = self._other_tables(set(), OTHER_TABLES * 2, self.limit)
        return MappedDatabase(tables, [(t.schema, t.name) for t in self.used], sources) if tables else None

    def _other_tables(self, documents: Set[Table], most: int = OTHER_TABLES, max_rows: int = OTHER_ROWS) -> List[ImportedTable]:
        """Customers, suppliers, employees, expenses... under their own names, so they can be asked about too."""
        out, shop, left = [], max_rows == OTHER_ROWS, self.limit
        for t in sorted(self.tables, key=lambda t: (not t.entity, t.rows)):
            if t in documents or not 0 < t.rows <= min(max_rows, left) or t.has(DEAD_WORDS if shop else DEAD_WORDS - {"log", "logs", "history"}) or (shop and t.entity in ("product", "category")) or len(out) >= most:
                continue
            left -= t.rows
            cols = [c for c in self._useful(t) if not is_secret(c) and not self._is_empty(t, c)]
            if not any(self.role(t, c) or not self._is_number(t, c) for c in cols):
                continue  # numbers that mean nothing to a person
            frame, origin = self._with_names(t, self._read(t, cols))
            frame = frame.astype(object).map(lambda v: v if v is None or isinstance(v, (int, float, str)) else str(v))
            table = build_table(re.sub(r"[^\w]", "_", t.name), frame, list(frame), [""] * frame.shape[1], [])
            table.kind = "other"
            for c in table.columns:
                c["original"] = origin.get(c["original"], c["original"])
            out.append(table)
        return out

    def _with_names(self, t: Table, frame: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[str, str]]:
        """The table with "department: Sales" where it only had "dept_id: 3", and what little else those rows tell."""
        out, origin, links = {}, {}, self.links(t)

        def add(name: str, values: pd.Series, source: str):
            if name.lower() not in {c.lower() for c in out} and values.notna().any():
                out[name], origin[name] = values, source

        for c in frame:
            link = links.get(c) if c != self.key_of(t) else None
            label = self.label_col(link.target) if link and len(link.columns) == 1 else ""
            if label and "+" not in label and not label.startswith("@") and link.target.rows > 10:
                known = [str(v) for v in self.schema.sample(link.target, label)]
                label = label if len(set(known)) > len(known) * 0.5 else ""  # the make of a car does not say which car
            if not label and not (link and len(link.columns) == 1 and link.target is not t):
                add(c, frame[c], f"{t.name}.{c}")
                continue
            target = link.target
            words, whole = _without_key_words(c), re.sub(r"[_\s]+", " ", target.name)
            if not words or (whole.lower().startswith(words.lower()) and len(whole) > len(words) + 2):  # "EngID" that leads to Engineers
                words = whole
            inner = {x: k for x, k in self.links(target).items() if len(k.columns) == 1 and k.target not in (t, target) and self.label_col(k.target)}
            few = [x for x in self._useful(target) if x not in inner and x not in (label, target.key) and not is_secret(x) and self._has_letters(target, x)
                   and len(set(map(str, self.schema.sample(target, x)))) <= 40 and not self._is_empty(target, x)][:4]
            if not label:  # a room has a number and a kind, no name
                add(c, frame[c], f"{t.name}.{c}")
                got = self._lookup(frame, [c], link, {**{f"={x}": x for x in few}, **{f"@{x}": x for x in inner}}) if few or inner else {}
                for x in few:
                    add(f"{words} {x}", got[f"={x}"], f"{target.name}.{x}")
                for x, k in inner.items():  # the client of the policy of a claim
                    add(_without_key_words(x) or k.target.name, self._lookup(got, [f"@{x}"], k, {"@name": self.label_col(k.target)})["@name"],
                        self.source_name(k.target, self.label_col(k.target)))
                continue
            got = self._lookup(frame, [c], link, {"@name": label, **{f"={x}": x for x in few}, **{f"@{x}": x for x in inner}})
            if got["@name"].isna().all():
                add(c, frame[c], f"{t.name}.{c}")
                continue
            about = [] if label.startswith("@") or "+" in label else full_words(label).split()
            itself = not about or set(about) & {"name", "title", "اسم", "عنوان", "description", "وصف"} or any(
                similarity(x, y) >= 0.85 for x in about for y in full_words(words).split())
            add(words if itself else f"{words} {label}", got["@name"], self.source_name(target, label))  # "Flight Dest", not the flight itself
            for x in few:
                add(f"{words} {x}", got[f"={x}"], f"{target.name}.{x}")
            for x, k in inner.items():
                names = self._lookup(got, [f"@{x}"], k, {"@name": self.label_col(k.target)})["@name"]
                add(f"{words} {_without_key_words(x) or k.target.name}", names, self.source_name(k.target, self.label_col(k.target)))
        return pd.DataFrame(out, index=frame.index), origin

    def _sales(self, sold: pd.DataFrame, names: Dict[str, str]) -> ImportedTable:
        minus = sold["__kind"] == "return"
        if minus.any():
            for role in ("qty", "net", "discount", "profit"):
                if role in sold:
                    values = pd.to_numeric(sold[role], errors="coerce")
                    sold[role] = values.where(~minus, -values.abs())
            if "invoice" in sold:  # a return is not one more invoice
                numbers = sold["invoice"].astype(object)
                sold["رقم_المرتجع"], sold["invoice"] = numbers.where(minus, None), numbers.where(~minus, None)
            self.notes.append(f"{int(minus.sum()):,} سطر مرتجع انطرح من المبيعات.")
        table = self.table("المبيعات", sold, names)
        table.kind = "sales"
        table.notes = list(dict.fromkeys(self.notes + table.notes))
        return table


def map_database(engine, overrides: Optional[Dict[str, str]] = None) -> Optional[MappedDatabase]:
    """The shop inside this database as clean tables, or None when there are no sales and no stock in it."""
    with Schema(engine) as schema:
        return DatabaseMapper(schema, overrides).build()


_STRUCTURES: "WeakKeyDictionary[Any, Schema]" = WeakKeyDictionary()


def database_fingerprint(engine, used: List[Tuple[Optional[str], str]]) -> Tuple:
    """Changes when a row is added, removed or edited in the used tables (all tables when none is given). Cheap to ask."""
    if engine not in _STRUCTURES:
        _STRUCTURES[engine] = Schema(engine)
    schema, out = _STRUCTURES[engine], []
    tables = [t for t in schema.tables if not used or (t.schema, t.name) in {tuple(u) for u in used}]
    with engine.connect() as conn:
        for t in tables[:60]:
            src = Schema._from(t)
            parts = [func.count()]
            if t.key and not _GUID_TYPE.search(t.types[t.key]):
                parts.append(func.max(src.c[t.key]))
            for c in t.columns if used else ():
                kind = t.types[c]
                if c != t.key and any(k in kind for k in ("INT", "REAL", "FLOAT", "DOUBLE", "NUMERIC", "DECIMAL", "MONEY")):
                    parts.append(func.sum(cast(src.c[c], Float)))
                elif any(k in kind for k in ("DATE", "TIME")) and "STAMP" not in kind:
                    parts.append(func.max(src.c[c]))
                elif re.search(r"CHAR\((?:\d|[1-5]\d)\)", kind):  # short texts, such as the state of an invoice
                    length = func.len if engine.dialect.name == "mssql" else func.length
                    parts.append(func.sum(length(src.c[c])))
            out.append((t.name, *[str(v) for v in conn.execute(select(*parts)).one()]))
    return tuple(out)
