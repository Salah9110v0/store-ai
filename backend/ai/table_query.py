"""Answers questions about any table: employees, appointments, contracts, shipments, expenses...

Nothing here knows the business. Each table is described by its own column names and stored values, the
question is matched against that description word by word, and SQL is built from what matched. A word that
matches nothing stops the engine, so it never answers half of a question.
"""
import re
from functools import lru_cache
import time
from collections import Counter
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import inspect

from backend.lexicon import MONEY, PREFIXES, RATES, arabic_label, forms, is_any, is_arabic, meanings, similarity, word_list
from backend.ai.metric_query import NUMBER_WORDS, ROUND_NUMBERS, STOPWORDS, MetricQueryEngine, _parse_iso, _Period
from backend.arabic_text import normalize_arabic
from backend.table_importer import _SHORT_WORDS
from backend.ai.schema_profiler import format_limit_query, get_sql_dialect

SHORT_NAMES = {**{k: v for k, v in _SHORT_WORDS.items() if k not in ("sal", "min", "max", "mat", "art", "str", "ret")},
               "dlv": "delivery", "dlvr": "delivery", "drv": "driver", "cod": "cash", "proj": "project", "eng": "engineer", "mgr": "manager", "appt": "appointment",
               "pat": "patient", "doc": "doctor", "stat": "status", "sts": "status", "dur": "duration", "yr": "year", "mth": "month", "acc": "account", "acct": "account",
               "veh": "vehicle", "loc": "location", "lvl": "level", "pct": "percent", "perc": "percent", "wt": "weight", "dob": "birth", "cntr": "country", "cty": "city"}
YES, NO = set("yes true y 1 نعم اه صح t".split()), set("no false n 0 لا كلا f".split())
MAX_VALUES = 10_000  # distinct values kept per column
MAX_LIST = 200
NAME_WORDS = set("اسم name title عنوان".split())
ID_WORDS = set("رقم كود رمز معرف id no number code num key ref مسلسل تسلسل سيريال serial".split())
DATE_WORDS = set("تاريخ date يوم day وقت time".split())
PLAIN_WORDS = NAME_WORDS | ID_WORDS | DATE_WORDS | set("نوع type kind of the عدد kg jod usd دينار شهري شهريه monthly سنوي annual yearly".split())

SUM = set("مجموع اجمالي جمع total sum overall altogether".split())
AVG = set("متوسط معدل وسطي average avg mean".split())
COUNT = set("كم عدد قديش اديش many count".split())
HIGH = set("انشط اشطر اكثر اعلي اكبر افضل احسن most highest largest biggest top best max maximum greatest".split())
LOW = set("اقل ادني اصغر اسوا اضعف least lowest smallest fewest min minimum worst bottom".split())
_PRICES = "سعر مبلغ ايجار رسوم تكلفه"
# adjective -> (words of the number it speaks about, or "" for the date; True when the largest comes first)
ADJECTIVES = {
    "اقدم": ("", False), "oldest": ("", False), "earliest": ("", False), "احدث": ("", True), "اجدد": ("", True), "اخر": ("", True),
    "latest": ("", True), "newest": ("", True), "اغلي": (_PRICES, True), "ارخص": (_PRICES, False), "expensive": (_PRICES, True),
    "cheapest": (_PRICES, False), "اثقل": ("وزن", True), "اخف": ("وزن", False), "heaviest": ("وزن", True), "lightest": ("وزن", False),
    "ابعد": ("مسافه", True), "اطول": ("مده مسافه", True), "اقصر": ("مده مسافه", False), "longest": ("مده مسافه", True),
}
GROUP = set("حسب بحسب لكل بكل كل اي باي per each every by which".split())
NOT = set("ما مش مو لم غير بدون not isn didn without never لا".split())
LIST = set("مين شو ايش اسماء اسامي قائمه لائحه اعرض اعرضلي ورجيني فرجيني اعطيني هات جيب who what list show display names وين where متي when".split())
PEOPLE = set("موظف عامل طالب تلميذ مريض عميل زبون معلم مدرس طبيب مشترك عضو مهندس لاعب مدرب ضيف مستاجر".split())
SHARE = set("نسبه percent percentage share".split())
PAY = set("""دخلت دخلتنا يدفع تدفع ندفع يصرف نصرف صرف صرفنا صرفت صرفوا دفع دفعنا دفعت دفعوا انصرف اندفع كلف كلفنا كلفتنا قبض قبضنا حصلنا دخلنا
    spent spend pay paid collected earned""".split())
SOLD = set("باع بعنا بعت باعوا انباع انباعت نبيع بنبيع مبيعات بيع sold sell sales".split())
INCOME = set("ايراد ايرادات دخل مدخول عائد عوائد revenue income turnover".split())
RECEIVED = set("وصلنا اجانا جمعنا لمينا وصلتنا اجتنا".split())  # money when nothing else in the question arrives
COMPARE = set("بين قارن قارنلي مقارنه الفرق فرق مقابل compare versus vs difference between".split())
UNITS = {"كيلو": "kg وزن weight كيلو كغم كغ", "كغم": "kg وزن weight كيلو كغم كغ", "طن": "طن ton tons", "لتر": "لتر liter litre", "ساعه": "ساعه ساعات hour hours",
         "دقيقه": "دقيقه دقائق minute minutes min", "متر": "متر meter م2 sqm مساحه"}
GENERIC = set("قيمه مبلغ مجموع كميه عدد value amount total quantity count sum number".split())  # "قيمة التبرع" is simply the donation
OPPOSITES = {"مفتوح": "مغلق", "open": "مغلق", "مغلق": "مفتوح", "closed": "مفتوح", "موقوف": "نشط", "inactive": "نشط", "راسب": "ناجح", "غايب": "حضور", "فارغ": "مؤجر"}
ORDINALS = {w: n for n, names in enumerate(("اول اولي first", "ثاني ثانيه second", "ثالث ثالثه third", "رابع رابعه fourth", "خامس خامسه fifth", "سادس سادسه sixth",
                                            "سابع سابعه seventh", "ثامن ثامنه eighth", "تاسع تاسعه ninth", "عاشر عاشره tenth"), 1) for w in names.split()}
TIME_GROUPS = {"شهر": 7, "شهري": 7, "شهريا": 7, "شهور": 7, "month": 7, "monthly": 7, "سنه": 4, "سنوي": 4, "سنويا": 4, "year": 4,
               "yearly": 4, "يوم": 10, "يومي": 10, "يوميا": 10, "day": 10, "daily": 10}
FILLER = STOPWORDS | set(
    """مطلوب مطلوبه مره مرات استعملنا استخدمنا استهلكنا لسا لسه لساته لساتها لساتهم هسا زار زاروا راح راحت راحوا وصل وصلت وصلوا اجا اجت اجوا صار صارت عليه عليهم عليها فيه فيها فيهم اله الها الهم معه معها معهم
    عند عنده عندها تسجل تسجلت انعمل اشتغل يعمل يشتغل موجود موجوده موجودين المسجلين مسجلين حاليا الكل جميع بشكل مقدار سجل سجلات
    عياده مدرسه شركه مستشفي مكتب معهد جامعه مصنع مطعم فندق نادي جمعيه clinic school company hospital office factory restaurant
    كيلو كغم كغ غرام متر قرش kilo kilos meter
    اعطي اعطت اعطوا اعطينا درس درست قدمنا سوي سوت سووا
    استقبل استقبلنا استلمنا سجلنا نفذ نفذنا رد ردت ردوا جاوب عالج تعامل باشر اجرينا
    اخذ اخذت اخذوا ياخذ قدم قدمت قدموا استلم سافر اشترك التحق انضم took take taken
    حدود هناك يوجد طلع كانوا يكون تكون بكون بتكون بيكون الذين اللاتي واحده وحده شخص اشخاص حدا تبع تبعت تاع حق منهم بلغ بلغت هلا
    اذا لما وقت شركتنا مؤسسه the a an is are was were do does did have has had we our us i my me in on at of for to from with and or
    get got gets there please can you tell give all any that this those these been be it its they them their about how""".split())

_NUMBER_NAMES = {**{k: v for k, v in NUMBER_WORDS.items() if v > 2}, **ROUND_NUMBERS}
_NUM = r"(\d+(?:\.\d+)?|" + "|".join(sorted(_NUMBER_NAMES, key=len, reverse=True)) + r")"
_LIMITS = [
    ("between", rf"(?:بين|ما بين|between) {_NUM} (?:و|ل|الي|and|to) ?{_NUM}"),
    (">", rf"(?:اكثر|اكبر|اعلي|ازيد|يزيد|تزيد|more|greater|higher) (?:من|عن|than) {_NUM}"),
    (">", rf"(?:فوق|يتجاوز|تتجاوز|over|above|exceeding) (?:ال ?)?{_NUM}"),
    ("<", rf"(?:اقل|اصغر|less|lower|fewer) (?:من|عن|than) {_NUM}"),
    ("<", rf"(?:تحت|under|below) (?:ال ?)?{_NUM}"),
    (">=", rf"(?:علي الاقل|at least) {_NUM}"),
    (">=", rf"{_NUM} (?:واكثر|وطالع|وفوق|فما فوق|او اكثر|or more)"),
    ("<=", rf"(?:علي الاكثر|at most) {_NUM}"),
    ("<=", rf"{_NUM} (?:واقل|ونازل|وتحت|فما دون|او اقل|or less)"),
    ("=", rf"(?:يساوي|تساوي|بيساوي|equals?) {_NUM}"),
]


_VISITS = [(r"\b(?:page |product )?(?:views?|viewed|seen)\b", "المشاهدات"), (r"\b(?:add(?:ed|itions)? to (?:the )?(?:cart|basket)|cart additions|carts?)\b", "الإضافات للسلة"),
           (r"انضاف\w*( \w+)? (?:لل|عال|بال)سلة", r"الإضافات للسلة \1"), (r"\b(?:انشاف\w*|ينشاف|بينشاف)\b", "مشاهدات"), (r"\bclicks?\b", "النقرات"),
           (r"\b(?:products?|items?)\b", "صنف"), (r"\bbrands?\b", "ماركة"), (r"\bcategor(?:y|ies)\b", "تصنيف"), (r"\bdepartments?\b", "قسم")]


class _Column:
    def __init__(self, name: str):
        self.name = name
        self.words = word_list(_full(name))
        self.label = arabic_label(_full(name))
        self.core = [w for w in self.words if not forms(w) & PLAIN_WORDS] or self.words
        self.kind = "text"  # text, number, date, id
        self.distinct = 0
        self.values: List[Tuple[str, List[str]]] = []
        self.synonyms: Set[str] = set()
        self.yes_no: Dict[str, str] = {}  # {"yes": stored text, "no": stored text} for a column that only says so
        self.blanks = 0  # rows where nothing is written
        self.borrowed = False  # came from a linked table, such as the city of the patient of an appointment

    def has(self, group: Set[str]) -> bool:
        return any(is_any(w, group) for w in self.words)

    @property
    def money(self) -> bool:
        return self.kind == "number" and (self.has(MONEY) or bool({"jod", "jd", "usd", "sar", "دينار"} & set(self.words))) and not any(forms(w) & {"نسبه", "percent", "عدد", "count"} for w in self.words)

    @property
    def rate(self) -> bool:
        return self.has(RATES)

    @property
    def is_name(self) -> bool:
        return any(forms(w) & NAME_WORDS for w in self.words)

    def match(self, word: str) -> float:
        """How surely a question word speaks about this column."""
        best = max((similarity(word, w) for w in self.core), default=0.0)
        return max(best, max((similarity(word, s) * 0.95 for s in self.synonyms), default=0.0))


class _Table:
    """What one table holds, learned from its names and values."""

    def __init__(self, name: str, columns: List[_Column], rows: int):
        self.name, self.columns, self.rows = name, columns, rows
        self.name_text = _full(name)
        self.title = arabic_label(self.name_text)
        texts = [c for c in columns if c.kind == "text"]
        unique = [c for c in texts if c.distinct >= rows * 0.95 and rows]
        named = [c for c in texts if c.is_name]
        # the column that says who or what a row is about
        self.label: Optional[_Column] = next((c for c in named if c in unique), None) or next(iter(unique), None) or max(
            named, key=lambda c: c.distinct, default=None)
        self.row_is_label = self.label in unique
        self.id = next((c for c in columns if c.kind == "id" and c.distinct >= rows * 0.95), None)
        # What one row is called. "appointment status" holds states and "مصاريف المشاريع" holds expenses.
        words = [w for w in word_list(self.name_text) if not w.isdigit()]
        head = words[:1] if words and is_arabic(words[0]) else words[-1:]
        self.nouns = {w: 1.0 if w in head else 0.6 for w in words}
        for c in [self.id] + ([self.label] if self.row_is_label and not self.label.borrowed else []):
            named = [w for w in c.core if not forms(w) & PLAIN_WORDS] if c else []
            self.nouns.update({w: max(0.95 if len(named) == 1 else 0.6, self.nouns.get(w, 0)) for w in named})
        if re.fullmatch(r"(?:sheet|ورقه|data|table|export|tbl)?\d*", normalize_arabic("".join(words))):  # an unnamed sheet: "تاريخ التوزيع" says what a row is
            when = next((c for c in columns if c.kind == "date"), None)
            self.nouns.update({w: max(0.9, self.nouns.get(w, 0)) for w in (when.core if when else []) if not forms(w) & PLAIN_WORDS
                               and not any(is_any(w, set(c.words)) for c in columns if c is not when)})
        about = [w for w in words] + [w for c in columns for w in c.words]
        self.spends = any(is_any(w, {"مصروف", "راتب", "تكلفه", "مورد"}) for w in about)  # money going out, never to be called income
        self.synonyms: Set[str] = set()
        for c in columns:  # "ProjName" in Projects
            c.synonyms |= {n for n in self.nouns for w in c.core if 3 <= len(w) < len(n) and n.startswith(w) and not is_arabic(w)}

    def row_noun(self, word: str) -> float:
        best = max((similarity(word, n) * weight for n, weight in self.nouns.items()), default=0.0)
        return max(best, max((similarity(word, s) * 0.95 for s in self.synonyms), default=0.0))

    def of(self, kind: str) -> List[_Column]:
        return [c for c in self.columns if c.kind == kind]


class _Question:
    """The words of one question with the part each of them plays for one table."""

    def __init__(self, words: List[str]):
        self.words = words
        self.role: List[Optional[Tuple[str, Any]]] = [None] * len(words)
        self.filters: Dict[str, List[str]] = {}
        self.periods: List[_Period] = []
        self.date: Optional[_Column] = None
        self.marks: List[Tuple[str, float, float]] = []
        self.did: Set[str] = set()
        self.rank: Optional[Tuple[bool, int]] = None
        self.adjective = ""
        self.score = 0.0

    def is_free(self, i: int) -> bool:
        return 0 <= i < len(self.words) and self.role[i] is None

    def kinds(self, kind: str) -> List[Tuple[int, Any]]:
        return [(i, r[1]) for i, r in enumerate(self.role) if r and r[0] == kind]


def self_total(table: _Table) -> Optional[_Column]:
    """The money column of a table that names it in general words, so it holds the cost as much as anything."""
    return next((c for c in table.of("number") if c.money and all(is_any(w, GENERIC) or forms(w) & PLAIN_WORDS for w in c.words)), None)


def plain_measure(label: str) -> str:
    """"مبلغ مجموع" is "مبلغ" once the word before it already says a total."""
    return re.sub(r"^(?:ال)?(?:مجموع|اجمالي|إجمالي) (?=\S)|(?<=\S) (?:ال)?(?:مجموع|اجمالي|إجمالي)$", "", label)


class TableQueryEngine:
    def __init__(self, db: Any, skip_fn=None, dictionary_fn=None):
        self.db = db
        self._skip = skip_fn or (lambda: set())
        self._dictionary = dictionary_fn or (lambda: {})
        self._key: Any = None
        self._loaded_at = 0.0
        self._tables: List[_Table] = []

    # -------------------------------------------------------------- learning the tables
    def tables(self) -> List[_Table]:
        words = self._dictionary() or {}
        key = (id(self.db.engine), self.db.data_version, id(words))
        if key != self._key or (not self.db.imported_tables and time.time() - self._loaded_at > 300):
            self._key, self._loaded_at = key, time.time()
            self.dialect, self.q = get_sql_dialect(self.db), self.db._quote_identifier
            self._tables = self._learn(words)
        return self._tables

    def model_sql_problem(self, sql: str, prompt: str = "") -> str:
        """A query of the model that filters by something that is not stored there, or that nobody asked for."""
        columns: Dict[str, List[_Column]] = {}
        asked = word_list(prompt)
        for t in self.tables():
            if re.search(rf"(?<!\w){re.escape(t.name.lower())}(?!\w)", sql.lower()):
                dates = t.of("date")
                if prompt and dates and self._take_periods(t, " ".join(asked))[1] and not any(d.name.lower() in sql.lower() for d in dates):
                    return f"The question names a period of time: filter {dates[0].name} by it."
                for c in t.columns:
                    columns.setdefault(c.name.lower(), []).append(c)
        name = r"(?:\[([^\]]+)\]|\"([^\"]+)\"|`([^`]+)`|(\w+))"
        for *names, values in re.findall(name + r"\s*(?:NOT\s+)?(?:LIKE|=|<>|!=|IN)\s*(\(?\s*N?'[^)]*?'(?:\s*,\s*N?'[^']*')*)", sql, re.I):
            found = columns.get(next(filter(None, names)).lower(), [])
            if not found or any(c.kind != "text" or c.distinct > MAX_VALUES for c in found):
                continue
            for value in re.findall(r"'((?:[^']|'')*)'", values):
                wanted = normalize_arabic(value.replace("%", " ").replace("_", " ")).strip()
                if asked and wanted and not self._was_asked(asked, found, wanted):
                    return f"The question never mentions {found[0].name} = '{value}'. Remove this condition."
                if wanted and not any(wanted in normalize_arabic(v.replace("_", " ")) for c in found for v, _ in c.values):
                    return f"No stored {found[0].name} contains '{value}', so this filter means nothing. Use a column that really holds it, or another condition."
        for *names, value in re.findall(name + r"\s*(?:>=|<=|<>|!=|=|>|<)\s*(\d+(?:\.\d+)?)(?![\w'])", sql) if asked else []:
            found = columns.get(next(filter(None, names)).lower(), [])
            if float(value) == 0 and not any(c.yes_no for c in found):
                continue  # "خلص" is a quantity of zero
            if found and not any(c.match(w) >= 0.6 for c in found for w in asked) and f"{float(value):g}" not in {str(NUMBER_WORDS.get(w, w)) for w in asked}:
                return f"The question never mentions {found[0].name}. Remove this condition."
        return ""

    @staticmethod
    def _was_asked(asked: List[str], columns: List[_Column], value: str) -> bool:
        tokens = word_list(value)
        return any(max(similarity(w, t), _same_name(w, t)) >= 0.6 for w in asked for t in tokens) or any(
            max(similarity(w, t), 0) >= 0.6 for c in columns for v, words in c.values if normalize_arabic(v) == value for t in words for w in asked)

    def original_names(self) -> Dict[str, str]:
        """Arabic label -> the name in the data, for answers in English."""
        out: Dict[str, str] = {}
        for label, name in [(t.title, t.name_text) for t in self.tables()] + [(c.label, _full(c.name)) for t in self._tables for c in t.columns]:
            if label != name:
                for shown in (label, re.sub(r"(?<!\w)ال", "", label)):  # "وضع عضو" beside "وضع العضو"
                    out.setdefault(shown, name if name.isupper() else name.lower())
        return out

    def foreign_texts(self) -> List[str]:
        """Names and values that may need an Arabic word."""
        out = []
        for t in self.tables():
            out.append(t.name_text)
            for c in t.columns:
                if not c.borrowed:
                    out.append(_full(c.name))
                    out += [v for v, _ in c.values] if c.distinct <= 30 and not c.is_name and c is not t.label else []
        return out

    def covers_everything(self) -> bool:
        """No sales and no stock in this data, so the reports made for shops have nothing to say about it."""
        kinds = {t["kind"] for t in self.db.imported_tables}
        return bool(kinds) and not kinds & {"sales", "daily", "stock", "items"}

    def _learn(self, words: Dict[str, Any]) -> List[_Table]:
        from backend.database_mapper import is_secret

        skip, out, insp = {s.lower() for s in self._skip()}, [], inspect(self.db.engine)
        origin = {(t["name"], c["name"]): str(c["original"]).partition(".")[0] for t in self.db.imported_tables for c in t["columns"] if "." in str(c["original"])}
        for name in insp.get_table_names()[:60]:
            names = [c["name"] for c in insp.get_columns(name) if not is_secret(c["name"])][:80]
            if name.lower() in skip or not names:
                continue
            _, sample, err = self.db.execute_query(format_limit_query(f"SELECT {', '.join(map(self.q, names))} FROM {self.q(name)}", 400, self.dialect))
            counts = ", ".join(["COUNT(*) AS n"] + [f"COUNT(DISTINCT {self.q(n)}) AS d{i}, COUNT({self.q(n)}) AS f{i}" for i, n in enumerate(names)])
            _, stats, failed = self.db.execute_query(f"SELECT {counts} FROM {self.q(name)}")
            if err or failed or not sample:
                continue
            rows, columns = int(stats[0]["n"]), []
            for i, n in enumerate(names):
                found = [r[n] for r in sample if r.get(n) not in (None, "")]
                if not found:
                    continue
                c = _Column(n)
                c.distinct, c.kind, c.blanks = int(stats[0][f"d{i}"]), self._kind(c, found), rows - int(stats[0][f"f{i}"])
                if c.kind == "text" and c.distinct <= MAX_VALUES:
                    _, values, err = self.db.execute_query(f"SELECT DISTINCT {self.q(n)} AS v FROM {self.q(name)} WHERE {self.q(n)} IS NOT NULL")
                    c.values = [] if err else [(str(v["v"]), word_list(v["v"])) for v in values if 0 < len(str(v["v"]).strip()) <= 80]
                said = {str(v).strip().lower(): str(v) for v in found}
                if c.distinct <= 2 and len(said) <= 2 and all(v in YES | NO for v in said) and c.kind in ("text", "number"):
                    c.yes_no = {"yes" if k in YES else "no": v for k, v in said.items()}
                    c.kind, c.values = "text", []
                c.borrowed = (name, n) in origin and re.sub(r"\W", "_", origin[name, n]) != name
                c.synonyms = _translated(words, _full(n))
                shared = Counter(w for _, tokens in c.values for w in set(tokens) if len(w) > 2 and not w.isdigit())
                c.synonyms |= {w for w, times in shared.items() if times >= 4 and times > len(c.values) * 0.6 and w not in NOT}  # "مشروع" in "مشروع الجسر"
                stored = {v for v, _ in c.values}
                if c.distinct <= 30 and not c.is_name:
                    c.values += [(v, word_list(o)) for v in stored for o in words.get(v.strip().lower(), [])]
                columns.append(c)
            table = _Table(name, columns, rows)
            table.synonyms = {w for arabic in words.get(table.name_text.lower(), []) for w in word_list(arabic)[:1]}  # the thing itself comes first
            out.append(table)
        return out

    @staticmethod
    def _kind(c: _Column, found: List[Any]) -> str:
        if all(isinstance(v, (date, datetime)) or _parse_iso(v) for v in found):
            return "date"
        named_id = any(forms(w) & ID_WORDS for w in c.words) and not any(forms(w) & {"عدد", "كميه", "count"} for w in c.words)
        if any(isinstance(v, str) for v in found):
            return "id" if named_id and sum(any(ch.isdigit() for ch in str(v)) for v in found) > len(found) * 0.9 else "text"
        return "id" if named_id or c.has({"هاتف"}) else "number"

    # -------------------------------------------------------------- reading the question
    def answer(self, prompt: str, last: Optional[Dict[str, Any]] = None, currency: str = "") -> Optional[Dict[str, Any]]:
        """Return sql/columns/rows/summary for the question, or None when a part of it is not understood."""
        if any(t["kind"] == "activity" for t in self.db.imported_tables):
            for english, arabic in _VISITS:
                prompt = re.sub(english, arabic, prompt, flags=re.IGNORECASE)
            prompt = re.sub(r"(?:ال)?(?:معدل|نسبة|نسبه) (?:ال)?تحويل|conversion(?: rate)?", "نسبة الشراء من المشاهدات", prompt, flags=re.IGNORECASE)
        prompt = re.sub(r"^\W*(?:(?:what is|what's|show)\s+)?(?:the\s+)?(?:total\s+)?number of\b", "count", prompt, flags=re.IGNORECASE)
        try:
            found = [s for t in self.tables() if (s := self._parse(t, prompt))]
            if not found and last and last.get("table"):
                table = next((t for t in self._tables if t.name == last["table"]), None)
                changed = self._follow_up(table, prompt, last) if table else None
                found = [changed] if changed else []
            for spec in sorted(found, key=lambda s: (-round(s["score"], 1), -s["rows"])):
                done = self._run(spec, currency)
                if done:
                    return done
        except Exception as e:
            print(f"[StoreAI] table engine note: {type(e).__name__}: {e}")
        return None

    def _parse(self, table: _Table, prompt: str) -> Optional[Dict[str, Any]]:
        text, periods, date_col = self._take_periods(table, " ".join(word_list(prompt)))
        text, marks = self._take_limits(text)
        if not text.split() and not periods:
            return None
        words: List[str] = []
        for w in text.split():  # "غرفتين" is two of what a number column counts
            one = re.fullmatch(r"(.{2,})(?:تين|ين)", w)
            itself = any(normalize_arabic(x) == re.sub("^ال", "", w) for c in table.columns for x in c.words) or w.startswith("ال")
            two = one and not (words and (words[-1].isdigit() or words[-1] in NUMBER_WORDS)) and not itself and next((b for b in (one[1] + "ه", one[1]) if any(c.match(b) >= 0.85 for c in table.of("number"))), "")
            words += ["2", two] if two and not table.row_noun(w) >= 0.85 else [w]
        q = _Question(words)
        q.periods, q.date, q.marks = periods, date_col, marks
        self._read_values(table, q)
        return self._interpret(table, q) if self._read_columns(table, q) and self._read_actions(table, q) else None

    def _take_periods(self, table: _Table, text: str) -> Tuple[str, List[_Period], Optional[_Column]]:
        """Period words, read against the date column the question means ("انتهى"، "تعيّن"), or the first one."""
        dates, words = table.of("date"), text.split()
        if not dates:
            return text, [], None
        col = max(dates, key=lambda c: (max((c.match(w) for w in words), default=0) if c.core != c.words else 0, -dates.index(c)))
        _, rows, err = self.db.execute_query(f"SELECT MIN({self.q(col.name)}) AS a, MAX({self.q(col.name)}) AS b FROM {self.q(table.name)}")
        first, final = (None, None) if err else (_parse_iso(rows[0]["a"]), _parse_iso(rows[0]["b"]))
        if not first or not final:
            return text, [], col
        today = date.today()
        ref = today if first <= today < final else final
        left, periods = MetricQueryEngine._take_periods(SimpleNamespace(_max_date=ref, _min_date=first), arabic_periods(text))
        fixed = []
        for p in periods:
            if p["start"] > final or p["end"] <= first:  # "شهر 9" without a year, when the data only has the next one
                near = [m for step in (1, -1) if (m := _shift_year(p, step)) and m["start"] <= final and m["end"] > first]
                p = near[0] if near else p
            fixed.append(p)
        return left, fixed, col

    @staticmethod
    def _take_limits(text: str) -> Tuple[str, List[Tuple[str, float, float]]]:
        """"أكثر من 800" becomes a mark that stays in its place, so the column beside it can be found."""
        found: List[Tuple[str, float, float]] = []
        for op, pattern in _LIMITS:
            def build(m, op=op):
                a, b = (float(_NUMBER_NAMES.get(x) or x) for x in (m.group(1), m.group(m.lastindex)))
                found.append((op, min(a, b), max(a, b)))
                return f" §{len(found) - 1} "
            text = re.sub(rf"(?<!\w){pattern}(?!\w)", build, text)
        return text, found

    def _read_values(self, table: _Table, q: _Question):
        """Stored values named in the question, longest first: "الصف الثامن"، "د. لينا"، "ما حضر"."""
        words, n = q.words, len(q.words)
        busy = SUM | AVG | COUNT | HIGH | LOW | GROUP | COMPARE | SHARE | set(ADJECTIVES) | STOPWORDS
        for i, w in enumerate(words):
            if w.startswith("§"):
                q.role[i] = ("mark", q.marks[int(w[1:])])
        for size in range(min(5, n), 0, -1):
            for start in range(n - size + 1):
                span = words[start:start + size]
                if not all(q.is_free(i) for i in range(start, start + size)):
                    continue
                if size == 1 and (len(span[0]) < 2 or span[0].isdigit() or (forms(span[0]) & busy and not span[0].startswith("ال"))):
                    continue
                best, best_key = None, (0.0, 0)
                for c in table.columns:
                    hit = self._value_hit(table, q, c, span, start)
                    if hit and (hit[2], -c.distinct) > best_key:
                        best, best_key = (c, *hit), (hit[2], -c.distinct)
                if not best:
                    continue
                c, values, negated, strength = best
                for i in range(start, start + size):
                    q.role[i] = ("value", c)
                before = start - 1
                while q.is_free(before) and (c.match(words[before]) >= 0.85 or (negated and forms(words[before]) & NOT)):  # "قسم" in "مش بقسم الصيانة"
                    q.role[before] = ("part", c)
                    q.score += 1
                    before -= 1
                kept = q.filters.setdefault(("!" if negated == 2 else "") + c.name, [])
                kept += [v for v in values if v not in kept]
                q.score += 2 * min(strength, 1) * size - 0.3 * c.borrowed

    @staticmethod
    def _value_hit(table: _Table, q: _Question, c: _Column, span: List[str], start: int) -> Optional[Tuple[List[str], int, float]]:
        """(values, negated, strength). negated: 1 the stored value itself is a denial, 2 everything but the value."""
        asked = [w for w in span if w not in NOT]
        if not asked or not c.values or span[-1] in NOT:
            return None
        found = []
        for value, tokens in c.values:
            positive = [t for t in tokens if t not in NOT]
            if len(positive) >= len(asked):
                s = _phrase(asked, positive, c.distinct <= 40 and not c.is_name)
                if s:
                    found.append((s + 0.05 * (len(asked) == len(positive)) - 0.1 * (len(asked) < len(positive)), value, len(positive) < len(tokens)))
        if not found:
            return None
        top = max(s for s, *_ in found)
        found = [f for f in found if f[0] >= top - 0.02]
        named = start > 0 and q.is_free(start - 1) and c.match(q.words[start - 1]) >= 0.85
        denies = any(forms(w) & NOT for w in q.words[max(0, start - 1 - named):start + len(span)])
        negated = 0
        if denies:
            negated = 1 if any(d for *_, d in found) else 2
        values = list(dict.fromkeys(v for _, v, d in found if d == (negated == 1)))
        if not values or len(values) > 60 or (len(span) == 1 and max((similarity(span[0], s) for s in c.synonyms), default=0) >= 0.95):
            return None
        partial = all(len([t for t in tokens if t not in NOT]) > 1 for v, tokens in c.values if v in values)  # one word of "قيد التوصيل"
        if len(span) == 1 and not (named and top >= 0.85) and max([x.match(span[0]) for x in table.columns] + [table.row_noun(span[0])]) >= top - 0.15 * partial:
            return None  # the word is the name of a column or of the rows, not a value
        return values, negated, top + 0.3 * named

    @staticmethod
    def _read_columns(table: _Table, q: _Question) -> bool:
        words, n = q.words, len(q.words)
        action = SUM | AVG | COUNT | HIGH | LOW | GROUP | NOT
        for c in (c for c in table.columns if c.yes_no):  # "كم مكالمة ما انحلت؟" over a column that says Yes or No
            i = next((i for i, w in enumerate(words) if q.is_free(i) and c.match(w) >= 0.75 and table.row_noun(w) < 0.85), None)
            other = i is None
            if other:  # "لسا مفتوحة" over "is closed"
                i = next((i for i, w in enumerate(words) if q.is_free(i) and any(is_any(w, {k}) and c.match(v) >= 0.75 for k, v in OPPOSITES.items())), None)
            if i is None or any(forms(w) & GROUP for w in words[max(0, i - 1):i]):
                continue
            denied = i > 0 and q.is_free(i - 1) and bool(forms(words[i - 1]) & NOT)
            q.role[i] = ("value", c)
            if i and q.is_free(i - 1) and forms(words[i - 1]) & {"مشترك", "عنده", "معه", "مسجل"} and words[i].startswith(("ب", "ال", "فيه")):
                q.role[i - 1] = ("filler", None)  # "مشترك بالباص"
            q.score += 2
            if denied:
                q.role[i - 1] = ("part", c)
            q.filters[c.name] = [c.yes_no.get("no" if denied != other else "yes", "-")]
        for i, w in enumerate(words):
            if not q.is_free(i) or w.isdigit() or (forms(w) & action and not w.startswith(("ال", "بال", "لل"))):
                continue
            if w in PAY and not (i and q.role[i - 1] and q.role[i - 1][0] == "column"):
                continue
            best, best_key = None, (0.0, False, 0)
            amount = any(c.kind == "number" and c.match(w) >= 0.75 for c in table.columns)
            its = amount and w.endswith(("ه", "ها")) and any(forms(x) & (HIGH | LOW) for x in words) and not any(
                normalize_arabic(x) == w for c in table.columns for x in c.core)  # "أي خط إنتاجه أعلى"
            for c in table.columns:
                s = c.match(w)
                if s < 0.6:
                    continue
                beside = sum(1 for j in (i - 1, i + 1) if 0 <= j < n and (
                    q.role[j] == ("column", c) or (q.role[j] is None and max((similarity(words[j], x) for x in c.words), default=0) >= 0.85)))
                if its and c.kind != "number":
                    continue
                if c.kind == "number" and len(c.core) > 1:  # "رسوم الدورة" is meant only when the fees are mentioned
                    head = c.core[0] if is_arabic(c.core[0]) else c.core[-1]
                    if not is_any(head, GENERIC) and s < 1.0 + (head != c.core[0]) and similarity(w, head) < 0.6 and not any(similarity(x, head) >= 0.6 for x in words) and any(
                            o.kind == "text" and len(o.core) == 1 and o.match(w) >= s for o in table.columns):
                        s -= 0.3
                if amount and c.kind != "number" and c is not table.label and s <= 1 and not (
                        any(is_any(x, DATE_WORDS) for x in words) if c.kind == "date" else beside or c.core == [c.core[0]]) and not any(
                        c.match(x) >= 0.6 and max((similarity(x, y) for y in c.core), default=0) >= 0.85 for j, x in enumerate(words) if j != i):
                    s -= 0.4  # "الإنتاج" is the quantity made before it is the line or the date of making it
                key = (round(s, 2) + 0.2 * beside, c.kind == "number", -len(c.core))
                if key > best_key:
                    best, best_key = c, key
            row = table.row_noun(w)
            names_row = best is None or best is table.id or (best is table.label and table.row_is_label)
            whole = best is not None and all(max(similarity(x, w) for x in words) >= 0.85 for w in best.core)
            if whole and best.kind == "number" and best_key[0] >= 0.85 and not any(forms(x) & COUNT for x in words):
                names_row = False  # "متوسط العلامات" from a table called العلامات
                row = min(row, best_key[0])
            woman = re.fullmatch(r"(.{3,})(?:ه|ات)", normalize_arabic(w))
            if woman and forms(woman[1]) & PEOPLE and max(row, best_key[0]) >= 0.85:  # "كم موظفة"
                c, value = next(((c, v) for c in table.columns if c.has({"جنس"}) for v, t in c.values if any(is_any(x, {"انثي"}) for x in t)), (None, ""))
                if c is None:
                    return False
                q.filters[c.name] = [value]
            elif best is not None and row >= 0.85 and (not whole or (best.kind in ("date", "id") and best_key[0] <= row + 0.01)):
                names_row = True  # "الموعد" alone is the appointment and not its date
            if row >= 0.5 and (names_row or row > best_key[0] + 0.01):
                q.role[i] = ("row", None)
                q.score += 2 * row
            elif best is not None:
                q.role[i] = ("column", best)
                q.score += 1.5 * min(best_key[0], 1) - 0.3 * best.borrowed
                if best.kind == "date" and best.blanks and not q.periods and not w.startswith("ال") and not any(is_any(x, DATE_WORDS | {"متي"}) for x in words):
                    denied = i > 0 and q.is_free(i - 1) and bool(forms(words[i - 1]) & NOT)  # "لسا ما رجع"
                    q.role[i] = ("value", best)
                    q.filters["?" + best.name] = ["" if denied else "1"]
                    if denied:
                        q.role[i - 1] = ("part", best)
                        q.score += 1
        for i, w in enumerate(words):  # "أيام" in "أيام الإجازة"، "الشهري" in "الإيجار الشهري"
            near = [q.role[j][1] for j in (i - 1, i + 1) if 0 <= j < n and q.role[j] and q.role[j][0] == "column"]
            whole = next((c for c in near if any(similarity(w, x) >= 0.85 for x in c.words)), None)
            if q.is_free(i) and whole is not None:
                q.role[i] = ("part", whole)
        return True

    @staticmethod
    def _read_actions(table: _Table, q: _Question) -> bool:
        """The words that say what to do. False when a word means nothing here."""
        has_money = any(c.money for c in table.columns)
        for i, w in enumerate(q.words):
            if not q.is_free(i):
                continue
            f, act = forms(w), ""
            if (f & SOLD and not has_money) or (w in PAY and not has_money and not any(c.kind == "number" for _, c in q.kinds("column"))):
                return False  # goods made or moved, but nothing about selling them
            if f & SHARE:
                act = "share"
            elif f & set(UNITS) and i and forms(q.words[i - 1]) & COUNT and (unit := next((c for c in table.of("number") if any(
                    forms(x) & set(UNITS[next(u for u in f if u in UNITS)].split()) for x in c.words)), None)):
                q.role[i] = ("column", unit)  # "كم كيلو قطفنا؟"
                q.role[i - 1] = ("do", "sum")
                q.did.add("sum")
                q.did.discard("count")
            elif f & SUM:
                act = "sum"
            elif f & AVG:
                act = "avg"
            elif f & HIGH or f & LOW:
                act, q.rank = "rank", (bool(f & HIGH), i)
            elif f & set(ADJECTIVES):
                act, q.adjective = "adjective", next(x for x in f if x in ADJECTIVES)
            elif f & GROUP:
                act = "group"
            elif f & COMPARE:
                act = "compare"
            elif f & COUNT:
                act = "count"
            elif f & LIST:
                act = "list"
            elif f & set(TIME_GROUPS) and q.date:
                q.role[i] = ("time", next(TIME_GROUPS[x] for x in sorted(f, key=len, reverse=True) if x in TIME_GROUPS))
            elif f & PAY and has_money:
                act = "pay"
            elif f & SOLD and q.kinds("row") and not f & {"مبيعات", "sales"}:
                q.role[i] = ("filler", None)  # "كم تذكرة بعنا؟"
            elif f & (SOLD | INCOME) and has_money and not table.spends:
                act = "pay"
            elif f & {"سنه", "سنين", "سنوات", "years", "year"} and i and q.words[i - 1].isdigit():
                q.role[i] = ("filler", None)  # "عمره 4 سنين"
            elif f & {"تكلفه", "كلفه", "مبلغ", "قيمه", "مصاري", "فلوس", "cost", "amount", "money"} and (total := self_total(table)):
                q.role[i] = ("column", total)  # a total that is only called "الإجمالي"
            elif f & {"مصاري", "فلوس", "money"} and any(c.money for _, c in q.kinds("column")):
                q.role[i] = ("filler", None)  # "كم حصل حمزة مصاري؟"
            elif f & PAY and any(c.kind == "number" for _, c in q.kinds("column")):
                q.role[i] = ("filler", None)  # "كم ساعة صرفت سارة؟"
            elif w in RECEIVED and has_money and not q.kinds("row"):
                act = "pay"
            elif w == "واحد" and any(forms(x) & (HIGH | LOW | COUNT) for x in q.words[max(0, i - 1):i]):
                q.role[i] = ("filler", None)  # "مين أكثر واحد تبرع"
            elif q.rank and i > q.rank[1] + 1 and re.fullmatch(r"(?:بي|بت|ان|ين)\w{2,}", w) and q.role[i - 1] and q.role[i - 1][0] in ("column", "row", "part"):
                q.role[i] = ("filler", None)  # "أكثر عطل بيجينا", "أكثر كتاب انعار": how often it happens
            elif w.isdigit() or w in NUMBER_WORDS:
                q.role[i] = ("number", int(NUMBER_WORDS.get(w) or w))
            elif f & set(ORDINALS) and any(0 <= j < len(q.role) and q.role[j] and q.role[j][0] == "column" and q.role[j][1].kind == "number" for j in (i - 1, i + 1)):
                q.role[i] = ("number", next(ORDINALS[x] for x in f if x in ORDINALS))  # "الطابق الثاني"
            elif f & {"مختلف", "different", "distinct", "unique"}:
                act = "different"
            elif f & {"جديد", "جداد", "new"} and q.periods:
                q.role[i] = ("filler", None)  # "مشترك جديد بشهر 6"
            elif (f & (FILLER | NAME_WORDS | {"رقم"}) and not f & NOT) or len(w) == 1 or (len(w) == 2 and w[0] in "وبل"):
                q.role[i] = ("filler", None)
            else:
                return False
            if act:
                q.role[i] = ("do", act)
                q.did.add(act)
        unit = next((i for i, c in q.kinds("value") if i and c.has({"وحده", "unit"}) and forms(q.words[i - 1]) & COUNT), None)
        amount = next((c for c in table.of("number") if c.has({"كميه"})), None)
        if unit is not None and amount is not None and not any(c.kind == "number" for _, c in q.kinds("column")):  # "كم طن" with "طن" written beside each quantity
            q.role[unit - 1] = ("column", amount)
            q.did.discard("count")
            q.did.add("sum")
        if q.rank:  # "top 3 products by views": what to order by, not a group
            for i, c in q.kinds("column"):
                if c.kind == "number" and i and q.role[i - 1] == ("do", "group"):
                    q.role[i - 1] = ("filler", None)
            if not any(r == ("do", "group") for r in q.role):
                q.did.discard("group")
        if "count" not in q.did and has_money and any(is_any(q.words[i], MONEY) for i, _ in q.kinds("row")):
            q.did.add("pay")  # "المصاريف حسب الشهر" asks for the money, "عدد المصاريف" for the rows
        return True

    # -------------------------------------------------------------- from words to one calculation
    def _interpret(self, table: _Table, q: _Question) -> Optional[Dict[str, Any]]:
        mentions = q.kinds("column")
        columns = list(dict.fromkeys(c for _, c in mentions))
        numbers = table.of("number")
        rows_named = bool(q.kinds("row"))
        limits: List[Tuple[str, str, float, float]] = []
        top_n = 0

        for i, (op, a, b) in q.kinds("mark"):
            near = sorted((abs(i - j), c.name) for j, c in mentions if c.kind == "number")
            name = near[0][1] if near else numbers[0].name if len(numbers) == 1 else ""
            if not name:
                return None
            limits.append((name, op, a, b))
            q.score += bool(near)
        for i, value in q.kinds("number"):
            if i and q.role[i - 1] in (("do", "rank"), ("do", "adjective")):
                top_n = value
                continue
            near = [c for step in (1, 2, -1, -2) for j, c in mentions if j == i + step and c.kind in ("number", "id")]
            if not near:
                return None
            limits.append((near[0].name, "=", value, value))
        limited = {name for name, *_ in limits}
        if "count" in q.did and limits and not rows_named and len(columns) == 1:
            rows_named = True  # "كم علامة أقل من 50؟"

        groups = self._groups(table, q)
        if groups is None:
            return None
        times = q.kinds("time")
        per = 0
        if times and groups == [times[0][1]] and ("do", "group") not in q.role:
            if "avg" in q.did:
                groups, per = [], times[0][1]  # "متوسط المصروف الشهري" is one number: the total over the months
            elif any(c.kind == "number" and c.has({"راتب", "ايجار"}) for c in columns):
                groups = []  # salaries are monthly already
        grouped = {g.name for g in groups if isinstance(g, _Column)}
        measures = [c for c in columns if c.kind == "number" and c.name not in limited | grouped]
        others = [c for c in columns if c.kind != "number" and c.name not in grouped]
        over = measures.pop() if len(measures) == 2 and "share" in q.did and not q.rank else None  # "نسبة الشراء من المشاهدات"
        if len(measures) > 1 or (q.periods and not q.date):
            return None
        measure = measures[0] if measures else None
        agg = "SUM" if "sum" in q.did else "AVG" if "avg" in q.did else ""
        if measure is None and (agg or "pay" in q.did):
            measure = self._main_amount(table) or (numbers[0] if len(numbers) == 1 and "pay" not in q.did else None)
            if agg == "SUM" and rows_named and "pay" not in q.did and not any(c.money for c in numbers):
                measure, agg = None, ""  # "مجموع الموظفين" counts them
                q.did.add("count")
            elif measure is None or measure.name in limited:
                return None
            elif "pay" in q.did:  # money that went out or came in, rather than a budget or a price
                q.score += 1.0 * (measure.has({"مبلغ", "مجموع"}) or max(table.row_noun(w) for w in ("مصروف", "دفعه")) >= 0.85)
        default = "" if measure is None else "AVG" if measure.rate and not ("pay" in q.did and measure.money and measure not in measures) else "SUM"
        spec: Dict[str, Any] = {
            "table": table.name, "rows": table.rows, "score": q.score, "filters": q.filters, "limits": limits, "periods": q.periods,
            "date": q.date.name if q.date else "", "groups": [g.name if isinstance(g, _Column) else g for g in groups],
            "measure": measure.name if measure else "", "agg": agg or default, "distinct": "", "order": "", "down": True, "top_n": top_n,
            "kind": "number", "show": [c.name for c in others], "metric": "table", "per": per,
        }
        if over is not None:
            return {**spec, "agg": "SUM", "over": over.name, "top_n": 15 if groups else 0, "score": q.score + 1}
        several = next((k for k, v in q.filters.items() if len(v) > 1 and k[0] not in "!?"), "")

        if q.adjective:
            return self._first_rows(table, q, spec, measure, others)
        if q.rank:
            return self._ranked(table, q, spec, measure, agg, groups, others, rows_named)
        if "share" in q.did:
            return None if measure or groups or not (q.filters or limits) else {**spec, "kind": "share"}
        if not groups and several and ("compare" in q.did or measure):
            spec["groups"] = [several]  # two names side by side are shown apart, never mixed
        by_time = bool(spec["groups"]) and isinstance(spec["groups"][0], int)
        if measure is not None:
            about_one = table.label is not None and table.label.name in q.filters
            if about_one and not (agg or q.did & {"count", "pay"} or groups or q.periods):
                return {**spec, "kind": "rows", "show": [measure.name] + spec["show"], "top_n": MAX_LIST}
            return {**spec, "order": "" if by_time else "value"}
        spec.update(agg="COUNT", order="" if by_time else "value")
        counted = next((c for c in others if c.kind == "text"), None)
        if q.did & {"count", "different"}:
            if counted is None and not (rows_named or groups or q.filters or limits or q.periods):
                return None
            return {**spec, "distinct": counted.name if counted else ""}
        if groups or "compare" in q.did:
            enough = spec["groups"] or len(q.periods) == 2
            return spec if enough and (rows_named or "compare" in q.did) else None
        narrowed = bool(q.filters or limits or q.periods)
        if "list" in q.did and counted is not None and not narrowed and counted is not table.label:
            return {**spec, "groups": [counted.name]}  # "شو الأقسام اللي عندي؟"
        if not (rows_named or others) or not (narrowed or "list" in q.did):
            return None  # a name or a column alone asks for nothing
        return {**spec, "kind": "rows", "order": "", "top_n": MAX_LIST}

    @staticmethod
    def _groups(table: _Table, q: _Question) -> Optional[List[Any]]:
        """Columns, or a number of date characters (7 a month), that the answer is split by."""
        found: List[Any] = []
        for i, _ in [x for x in q.kinds("do") if x[1] == "group"]:
            after = next(((j, q.role[j]) for j in range(i + 1, min(len(q.role), i + 4)) if q.role[j] and q.role[j][0] in ("column", "row", "time")), None)
            if not after:
                continue
            kind, what = after[1]
            if kind == "column" and (what.kind == "text" or (what.kind == "number" and what.distinct <= 40 and not forms(q.words[i]) & {"كل"})):
                found.append(what)
            elif kind == "time":
                found.append(what)
            elif kind == "row" and table.row_is_label:
                found.append(table.label)
            elif not forms(q.words[i]) & {"كل", "اي"}:
                return None
        times = q.kinds("time")
        if not found and times:
            if len(q.periods) == 2:
                return []
            if q.periods and not any(w in TIME_GROUPS and len(w) > 4 for w in q.words):
                return []
            found.append(times[0][1])
        return list(dict.fromkeys(found))[:2]

    @staticmethod
    def _first_rows(table, q, spec, measure, others) -> Optional[Dict[str, Any]]:
        """"مين أقدم موظف؟"، "أغلى شقة"."""
        about, down = ADJECTIVES[q.adjective]
        if about:
            order = measure or next((c for c in table.of("number") if c.has(set(about.split()))), None)
        else:
            order = None if measure and not measure.has({"سنه", "موديل"}) else next((c for c in others if c.kind == "date"), q.date) or next(
                (c for c in table.of("number") if c.has({"سنه", "موديل"})), None)
        if order is None or spec["groups"]:
            return None
        return {**spec, "kind": "rows", "order": order.name, "down": down, "top_n": spec["top_n"] or 1, "measure": ""}

    @staticmethod
    def _ranked(table, q, spec, measure, agg, groups, others, rows_named) -> Optional[Dict[str, Any]]:
        """"أكثر قسم رواتب"، "أعلى راتب"، "أي مدينة فيها أكثر موظفين"."""
        down, at = q.rank
        if forms(q.words[at]) & {"اكبر", "اصغر", "largest", "biggest", "smallest"} and measure is None and not groups:
            size = next((c for c in table.of("number") if c.has({"مساحه", "حجم", "size", "مبلغ"})), None)
            itself = others == [table.label] and table.row_is_label
            if size is None or not (rows_named or itself) or (others and not itself):
                return None if not others or itself else {**spec, "groups": [others[0].name], "agg": "COUNT", "order": "value", "down": down, "top_n": spec["top_n"] or 1, "show": []}
            return {**spec, "score": spec["score"] + 1, "kind": "rows", "order": size.name, "down": down, "top_n": spec["top_n"] or 1, "measure": ""}
        target = next((r for r in q.role[at + 1:] if r and r[0] in ("column", "row")), None)
        about = target[1] if target and target[0] == "column" else None
        spec = {**spec, "order": "value", "down": down}
        one = spec["top_n"] or 1
        if groups:
            if about is not None and about.kind == "number" and not agg:
                asks_which = any(forms(w) & {"اي", "مين", "which"} for w in q.words)
                if not about.rate and not about.has({"راتب", "ايجار"}) and (asks_which or forms(q.words[at]) & {"اكثر", "اقل", "most", "least"}):
                    return {**spec, "agg": "SUM", "top_n": one}  # "أي حقل جاب أكثر إيراد" is about all of it together
                return {**spec, "agg": "MAX" if down else "MIN", "top_n": one if asks_which else 0}
            return {**spec, "agg": spec["agg"] or "COUNT", "top_n": one}
        doer = next((c for j, c in q.kinds("column") if j < at and c.kind == "text" and c is not about), None)
        if about is not None and about.kind == "text" and doer is not None and measure is None:
            return {**spec, "groups": [doer.name], "agg": "COUNT", "top_n": one, "show": []}  # "مين المدرب اللي أعطى أكثر دورات؟"
        if about is not None and (about.kind == "text" or (about.kind == "id" and about is not table.id)) and not (about is table.label and table.row_is_label):
            return {**spec, "groups": [about.name], "agg": spec["agg"] or "COUNT", "top_n": one, "show": []}
        who = next((c for c in others if c.kind == "text"), None)
        if measure is not None and not agg and who is not None and about is measure and not (who is table.label and table.row_is_label) and not measure.has({"راتب", "ايجار"}):
            return {**spec, "groups": [who.name], "agg": "AVG" if measure.rate else "SUM", "top_n": one, "show": []}  # "مين المشرف اللي عنده أقل تالف"
        if measure is not None and not agg and not measure.rate and forms(q.words[at]) & {"اكثر", "اقل", "most", "least"} and any(
                forms(w) & {"مين", "who"} for w in q.words) and table.label is not None and not table.row_is_label:
            return {**spec, "groups": [table.label.name], "agg": "SUM", "top_n": one, "show": []}  # all they gave, not one gift
        if measure is not None:
            return None if agg else {**spec, "kind": "rows", "order": measure.name, "top_n": one, "measure": ""}
        split = next((c for c in others if c.kind == "text"), None)
        return {**spec, "groups": [split.name], "agg": "COUNT", "top_n": one, "show": []} if rows_named and split is not None else None

    @staticmethod
    def _main_amount(table: _Table) -> Optional[_Column]:
        money = [c for c in table.of("number") if c.money]
        totals = [c for c in money if c.has({"مجموع", "مبلغ"})]
        return next(iter(totals or [c for c in money if not c.rate] or money), None)

    def _follow_up(self, table: _Table, prompt: str, last: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """"وشهر 4؟"، "والصيانة؟" after an answer: the same question with that part changed."""
        text, periods, date_col = self._take_periods(table, " ".join(word_list(prompt)))
        q = _Question(text.split())
        if len(q.words) > 6:
            return None
        self._read_values(table, q)
        groups = last["groups"]
        for i, w in enumerate(q.words):
            if not q.is_free(i) or forms(w) & (FILLER | GROUP) or table.row_noun(w) >= 0.85:
                continue
            column = next((c for c in table.of("text") if c.match(w) >= 0.85), None)
            if column is None or not i or not forms(q.words[i - 1]) & GROUP:
                return None
            groups = [column.name]
        if not (periods or q.filters or groups != last["groups"]):
            return None
        replaced = {k.lstrip("!") for k in q.filters}
        filters = {**{k: v for k, v in last["filters"].items() if k.lstrip("!") not in replaced}, **q.filters}
        return {**last, "filters": filters, "groups": groups, "periods": periods or last["periods"], "date": date_col.name if periods and date_col else last["date"]}

    # -------------------------------------------------------------- SQL and the answer
    def _literal(self, value: Any) -> str:
        text = str(value).replace("'", "''")
        return f"N'{text}'" if self.dialect == "mssql" else f"'{text}'"

    def _date_start(self, expr: str, size: int) -> str:
        if self.dialect == "mssql":
            return f"CONVERT(varchar({size}), {expr}, 120)"
        if self.dialect == "postgresql":
            return f"to_char({expr}, '{'YYYY-MM-DD'[:size]}')"
        return f"LEFT({expr}, {size})" if self.dialect == "mysql" else f"substr({expr}, 1, {size})"

    def _where(self, spec: Dict[str, Any], period: Optional[_Period]) -> str:
        parts = []
        for key, values in spec["filters"].items():
            if key.startswith("?"):
                parts.append(f"{self.q(key[1:])} IS {'NOT ' if values[0] else ''}NULL")
                continue
            col, inside = self.q(key.lstrip("!")), ", ".join(self._literal(v) for v in values)
            parts.append(f"({col} IS NULL OR {col} NOT IN ({inside}))" if key.startswith("!") else f"{col} IN ({inside})")
        for name, op, a, b in spec["limits"]:
            parts.append(f"{self.q(name)} BETWEEN {a:g} AND {b:g}" if op == "between" else f"{self.q(name)} {op} {a:.15g}")
        if period:
            parts.append(f"{self.q(spec['date'])} >= '{period['start']}' AND {self.q(spec['date'])} < '{period['end']}'")
        return " AND ".join(parts) or "1=1"

    def _run(self, spec: Dict[str, Any], currency: str) -> Optional[Dict[str, Any]]:
        table = next(t for t in self._tables if t.name == spec["table"])
        col = {c.name: c for c in table.columns}
        if len(spec["periods"]) > 2 or (len(spec["periods"]) == 2 and (spec["groups"] or spec["kind"] != "number")):
            return None
        build = {"rows": self._rows_sql, "share": self._share_sql}.get(spec["kind"], self._number_sql)
        first = spec["groups"] and spec["top_n"] == 1
        sql, columns, main = build(table, {**spec, "top_n": 10} if first else spec, col)
        _, rows, err = self.db.execute_query(sql)
        if first:
            rows = [r for r in rows if r[main] == rows[0][main]]  # more than one when they share the first place
        if err:
            print(f"[StoreAI] table query note: {err}")
            return None
        rows = [MetricQueryEngine._clean_row(r, columns) for r in rows]
        empty = not rows or all(r.get(main) is None for r in rows)
        if len({label for _, label, _ in columns}) == len(columns) and spec["kind"] != "rows":  # readable names in saved chats and exports
            rows = [{label: r[a] for a, label, _ in columns} for r in rows]
            main = next(label for a, label, _ in columns if a == main)
            columns = [(label, label, kind) for _, label, kind in columns]
        scope = self._scope(table, spec, col)
        title = f"قائمة {table.title}" if spec["kind"] == "rows" else next(label for a, label, _ in columns if a == main)
        if spec["kind"] == "rows" and spec["order"]:
            title = f"{table.title} حسب {col[spec['order']].label}"
        elif spec["groups"]:
            title += " حسب " + " و".join(label for _, label, _ in columns[:len(spec["groups"])])
        return {
            "spec": {**spec, "dim": "rows" if spec["kind"] == "rows" else spec["groups"][0] if spec["groups"] else None},
            "sql": sql, "columns": columns, "rows": [] if empty else rows, "empty": empty, "main": main, "scenario": "custom_dynamic",
            "title": title + (f" - {scope}" if scope else ""), "cards": [],
            "summary": self._summary(table, spec, columns, rows, main, f" ({scope})" if scope else "", currency, empty),
        }

    def _rows_sql(self, table, spec, col):
        """A list: the name first, then what was asked about, then the rest while it fits."""
        names = [c.name for c in (table.label, None if table.row_is_label else table.id) if c is not None]
        names += [spec["order"]] + spec["show"] + [k.lstrip("!?") for k in spec["filters"]] + [c for c, *_ in spec["limits"]]
        names += [spec["date"]] if spec["periods"] else []
        names += [] if spec["show"] else [c.name for c in table.columns]
        names = list(dict.fromkeys(n for n in names if n))[:9]
        where = self._where(spec, spec["periods"][0] if spec["periods"] else None)
        order = ""
        if spec["order"]:
            where += f" AND {self.q(spec['order'])} IS NOT NULL"
            order = f" ORDER BY {self.q(spec['order'])} {'DESC' if spec['down'] else 'ASC'}"
        sql = format_limit_query(f"SELECT {', '.join(map(self.q, names))} FROM {self.q(table.name)} WHERE {where}{order}", spec["top_n"], self.dialect)
        columns = [(n, col[n].label, "money" if col[n].money else "count" if col[n].kind == "number" else "text") for n in names]
        return sql, columns, spec["order"] or next((c for c in spec["show"] if c in names), names[0])

    def _share_sql(self, table, spec, col):
        part = f"SUM(CASE WHEN {self._where(spec, None)} THEN 1 ELSE 0 END)"
        inside = self._where({**spec, "filters": {}, "limits": []}, spec["periods"][0] if spec["periods"] else None)
        sql = f"SELECT ROUND(100.0 * {part} / NULLIF(COUNT(*), 0), 1) AS value, {part} AS part, COUNT(*) AS whole FROM {self.q(table.name)} WHERE {inside}"
        return sql, [("value", "النسبة %", "count"), ("part", "العدد", "count"), ("whole", "من أصل", "count")], "value"

    def _number_sql(self, table, spec, col):
        base, rows_label = self.q(table.name), f"العدد ({table.title})"
        extra = ", COUNT(*) AS n"
        if spec["measure"]:
            measure = col[spec["measure"]]
            value, kind = f"{spec['agg']}({self.q(measure.name)})", "money" if measure.money else "count"
            label = {"SUM": "مجموع", "AVG": "متوسط", "MAX": "أعلى", "MIN": "أقل"}[spec["agg"]] + f" {plain_measure(measure.label)}"
        elif spec["distinct"]:
            value, kind, label = f"COUNT(DISTINCT {self.q(spec['distinct'])})", "count", f"{col[spec['distinct']].label}: العدد بدون تكرار"
        else:
            value, kind, label, extra = "COUNT(*)", "count", rows_label, ""
        if spec.get("over"):
            part, whole = f"SUM({self.q(spec['measure'])})", f"SUM({self.q(spec['over'])})"
            value, kind, label = f"ROUND(100.0 * {part} / NULLIF({whole}, 0), 2)", "count", f"نسبة {col[spec['measure']].label} من {col[spec['over']].label} %"
            extra = f", {part} AS part, {whole} AS whole"
        if spec.get("per"):
            unit = spec["per"]
            whole = f"SUM({self.q(spec['measure'])})" if spec["measure"] else "COUNT(*)"
            value = f"1.0 * {whole} / NULLIF(COUNT(DISTINCT {self._date_start(self.q(spec['date']), unit)}), 0)"
            label = f"متوسط {col[spec['measure']].label if spec['measure'] else table.title} {'باليوم' if unit == 10 else 'بالشهر' if unit == 7 else 'بالسنة'}"
        columns = [("value", label, kind)] + ([("n", rows_label, "count")] if extra else [])
        if spec.get("over"):
            columns[1:] = [("part", col[spec["measure"]].label, "count"), ("whole", col[spec["over"]].label, "count")]
        if len(spec["periods"]) == 2:
            sql = " UNION ALL ".join(
                f"SELECT {i} AS ord, {self._literal(p['label'])} AS g0, {value} AS value{extra} FROM {base} WHERE {self._where(spec, p)}"
                for i, p in enumerate(spec["periods"])) + " ORDER BY ord"
            return sql, [("g0", "الفترة", "text")] + columns, "value"
        where = self._where(spec, spec["periods"][0] if spec["periods"] else None)
        groups = [(self._date_start(self.q(spec["date"]), g), {4: "السنة", 7: "الشهر", 10: "اليوم"}[g]) if isinstance(g, int) else (self.q(g), col[g].label)
                  for g in spec["groups"]]
        if any(isinstance(g, int) for g in spec["groups"]):
            where += f" AND {self.q(spec['date'])} IS NOT NULL"
        if spec["top_n"]:  # rows that have no brand are not the best brand
            where += "".join(f" AND {expr} IS NOT NULL" for (expr, _), g in zip(groups, spec["groups"]) if not isinstance(g, int))
        picked = "".join(f"{expr} AS g{i}, " for i, (expr, _) in enumerate(groups))
        sql = f"SELECT {picked}{value} AS value{extra} FROM {base} WHERE {where}"
        if groups:
            order = f"{value} {'DESC' if spec['down'] else 'ASC'}" if spec["order"] else groups[0][0]
            if spec.get("over") and not any(isinstance(g, int) for g in spec["groups"]):
                order = f"{whole} DESC"  # a name seen once and bought once is not the best one
            sql = format_limit_query(f"{sql} GROUP BY {', '.join(expr for expr, _ in groups)} ORDER BY {order}", spec["top_n"] or 200, self.dialect)
        return sql, [(f"g{i}", label, "text") for i, (_, label) in enumerate(groups)] + columns, "value"

    @staticmethod
    def _scope(table: _Table, spec: Dict[str, Any], col: Dict[str, _Column]) -> str:
        parts = []
        for key, values in spec["filters"].items():
            if key.startswith("?"):
                parts.append(f"{col[key[1:]].label}: {'مسجل' if values[0] else 'غير مسجل لسا'}")
                continue
            said = {v: "نعم" if k == "yes" else "لا" for k, v in col[key.lstrip("!")].yes_no.items()}
            values = [said.get(v, v) for v in values]
            shown = "، ".join(values[:4]) + (f" و{len(values) - 4} غيرها" if len(values) > 4 else "")
            parts.append(f"{col[key.lstrip('!')].label}: {'ما عدا ' if key.startswith('!') else ''}{shown}")
        words = {">": "أكثر من ", "<": "أقل من ", ">=": "على الأقل ", "<=": "على الأكثر ", "=": ""}
        for name, op, a, b in spec["limits"]:
            parts.append(f"{col[name].label} " + (f"بين {a:,g} و {b:,g}" if op == "between" else f"{words[op]}{a:,.15g}"))
        if len(spec["periods"]) == 1:
            parts.append((f"{col[spec['date']].label}: " if len(table.of("date")) > 1 else "") + spec["periods"][0].text)
        return " - ".join(parts)

    @staticmethod
    def _summary(table, spec, columns, rows, main, where, currency, empty) -> str:
        if empty:
            return f"ما في سجلات بجدول {table.title} تطابق السؤال{where}."
        kinds = {a: kind for a, _, kind in columns}
        label = next(text for a, text, _ in columns if a == main)
        show = lambda r: MetricQueryEngine.format_value(r[main], kinds[main], currency)  # noqa: E731
        name = columns[0][0]
        if spec["kind"] == "share":
            _, part, whole = rows[0].values()
            return f"النسبة {rows[0][main]}%{where}: {part:,} من أصل {whole:,}."
        if spec["kind"] == "rows" and not spec["order"]:
            if len(rows) == 1:
                return f"{rows[0][name]}" + "".join(f"، {text}: {MetricQueryEngine.format_value(rows[0][a], kind, currency)}" for a, text, kind in columns[1:5]) + "."
            return f"عدد النتائج {len(rows)}{' أو أكثر' if len(rows) >= spec['top_n'] else ''}{where}."
        if main == name:
            times = rows[0].get(f"العدد ({table.title})") if spec["distinct"] else None
            more = f" (من {times:,} سجل بجدول {table.title})" if times and times != rows[0][main] else ""  # 48 books in 80 loans
            return f"{label}{where}: {show(rows[0])}{more}."
        if len(spec["periods"]) == 2:
            a, b = (float(r[main] or 0) for r in rows)
            change = f"، يعني {'زاد' if b > a else 'نقص'} {abs(b - a) * 100 / a:.1f}%" if a and a != b else ""
            return f"{label}: {rows[0][name]} {show(rows[0])}، و{rows[1][name]} {show(rows[1])}{change}."
        if spec["groups"] and spec["top_n"] == 1 and len(rows) > 1:
            return f"{' و'.join(str(r[name]) for r in rows[:5])} متساويين: {label} {show(rows[0])} لكل واحد{where}."
        if spec["kind"] == "rows" or spec["top_n"] == 1 or len(rows) == 1:
            return f"{rows[0][name]}: {label} {show(rows[0])}{where}."
        named = [r for r in rows if r[main] is not None and r[name] is not None]  # rows without a category are in the table, not the best one
        ranked = sorted(named or [{**r, name: "غير محدد"} for r in rows if r[main] is not None], key=lambda r: float(r[main]))
        return f"{label}{where}: الأعلى {ranked[-1][name]} ({show(ranked[-1])})، والأقل {ranked[0][name]} ({show(ranked[0])})."

    # -------------------------------------------------------------- for the first screen
    def _main_table(self) -> Optional[_Table]:
        useful = [t for t in self.tables() if t.rows >= 5]
        return max(useful, key=lambda t: (bool(t.of("number")), bool(t.of("text")), t.rows), default=None)

    def largest_tables(self, n: int) -> List[_Table]:
        """The table this data is about, then the ones with the most rows."""
        main = self._main_table()
        return [main, *sorted((t for t in self._tables if t is not main and t.rows >= 5), key=lambda t: -t.rows)][:n] if main else []

    def overview(self, currency: str = "") -> List[Dict[str, Any]]:
        """Headline figures for the home page: the rows of the largest tables and their main amount."""
        try:
            table = self._main_table()
            if table is None:
                return []
            count = lambda t: {"title": f"عدد {t.title}", "sql": f"SELECT COUNT(*) FROM {self.q(t.name)}", "unit": "سجل", "icon": "icon-stock"}  # noqa: E731
            cards = [count(table)]
            for c in sorted((c for c in table.of("number") if c.money or not any(forms(w) & {"عدد", "count", "number"} for w in c.words)), key=lambda c: (not c.money, c.rate))[:2]:
                agg, word = ("AVG", "متوسط") if c.rate else ("SUM", "مجموع")
                cards.append({"title": f"{word} {plain_measure(c.label)}", "sql": f"SELECT ROUND({agg}({self.q(c.name)}), 2) FROM {self.q(table.name)}",
                              "unit": currency if c.money else "", "icon": "icon-revenue" if c.money else "icon-chart"})
            cards += [count(t) for t in self.largest_tables(5 - len(cards))[1:]]
            for c in sorted((c for c in table.of("text") if 2 <= c.distinct <= 60), key=lambda c: c.distinct):
                if len(cards) < 4:
                    cards.append({"title": f"{c.label}: العدد", "sql": f"SELECT COUNT(DISTINCT {self.q(c.name)}) FROM {self.q(table.name)}", "unit": "", "icon": "icon-chart"})
            return cards[:4]
        except Exception as e:
            print(f"[StoreAI] table overview note: {type(e).__name__}: {e}")
            return []

    def charts(self, hidden: Callable[[str], bool] = lambda name: False) -> Optional[Dict[str, Any]]:
        """The three charts of the first page for data without sales: over time, by name, and by group."""
        table = self._main_table()
        if table is None:
            return None
        amount = next(iter(sorted((c for c in table.of("number") if not hidden(c.name) and (c.money or not any(forms(w) & {"عدد", "count", "number"} for w in c.words))), key=lambda c: (not c.money, c.rate))), None)
        word = "" if amount is None else "متوسط" if amount.rate else "مجموع"
        measure = f"{word} {plain_measure(amount.label)}" if amount else f"عدد {table.title}"
        value = f"ROUND({'AVG' if amount.rate else 'SUM'}({self.q(amount.name)}), 2)" if amount else "COUNT(*)"

        def chart(expr: str, title: str, order: str, limit: int) -> Dict[str, Any]:
            sql = f"SELECT {expr} AS label, {value} AS v FROM {self.q(table.name)} WHERE {expr} IS NOT NULL GROUP BY {expr} ORDER BY {order}"
            _, rows, err = self.db.execute_query(format_limit_query(sql, limit, self.dialect))
            rows = [] if err else [r for r in rows if r["v"] is not None]
            return {"labels": [str(r["label"])[:24] for r in rows], "data": [float(r["v"]) for r in rows], "title": title}

        blank = {"labels": [], "data": [], "title": ""}
        dates = table.of("date")
        trend = chart(self._date_start(self.q(dates[0].name), 7), f"{measure} حسب الشهر", "label DESC", 12) if dates else {**blank, "title": "ما في عمود تاريخ بالبيانات"}
        trend["labels"].reverse()
        trend["data"].reverse()
        groups = sorted((c for c in table.of("text") if 2 <= c.distinct <= 40 and c is not table.label), key=lambda c: (c.borrowed, c.distinct))
        wide = next((c for c in ([table.label] if table.label else []) + groups[::-1] if c.distinct > 6), None) or next(iter(groups[1:2]), None)
        split = next((c for c in groups if c is not wide), None)
        return {
            "sales_trend": trend,
            "top_products": chart(self.q(wide.name), f"الأعلى: {measure} حسب {wide.label}", "v DESC", 6) if wide else blank,
            "categories": chart(self.q(split.name), f"{measure} حسب {split.label}", "v DESC", 6) if split else blank,
        }

    def example_questions(self) -> List[str]:
        """Questions this data can answer, built from its own names. Each one is tried first."""
        table = self._main_table()
        if table is None:
            return []
        groups = [c for c in table.of("text") if 2 <= c.distinct <= 40 and c is not table.label]
        numbers = [c for c in table.of("number") if c.money] or table.of("number")
        out = [f"عدد {table.title} حسب {g.label}" for g in groups[:2]]
        if numbers:
            word = "متوسط" if numbers[0].rate else "مجموع"
            out[:0] = [f"{word} {plain_measure(numbers[0].label)}"]
            out += [f"{word} {plain_measure(numbers[0].label)} حسب {g.label}" for g in groups[:2]] + [f"أعلى {re.sub('^ال', '', numbers[0].label)}"]
            out += [f"{word} {plain_measure(numbers[0].label)} حسب الشهر"] if table.of("date") else []
        def answers(q: str) -> bool:
            found = self.answer(q)  # a count must count the rows of this table, not those of a linked one
            return bool(found) and (not q.startswith("عدد ") or any(alias == found["main"] and label == f"العدد ({table.title})" for alias, label, _ in found["columns"]))
        return [q for q in dict.fromkeys(out) if answers(q)][:6]


def _translated(words: Dict[str, List[str]], text: str) -> Set[str]:
    return {w for arabic in words.get(text.lower(), []) for w in word_list(arabic) if len(w) > 2 and not forms(w) & PLAIN_WORDS}


def _spaced(name: str) -> str:
    """"DlvDrvName" as "Dlv Drv Name"."""
    return re.sub(r"\s+", " ", re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name).replace("_", " ")).strip()


def _full(name: str) -> str:
    """The name with its shortened words written out: "Dlv Amt" is "delivery amount"."""
    return " ".join(SHORT_NAMES.get(w.lower(), w) for w in _spaced(name).split())


def _same_name(asked: str, stored: str) -> float:
    """Names only take a prefix: "لأحمد" is "أحمد", but "عمره" is an age and not "عمر"."""
    a, b = normalize_arabic(asked), normalize_arabic(stored)
    if a == b:
        return 1.0
    if is_arabic(a) != is_arabic(b):
        return _sounds_like(*((a, b) if is_arabic(a) else (b, a)))
    return 0.95 if a.endswith(b) and a[: -len(b)] in PREFIXES and len(b) > 2 else 0.95 if b == f"ال{a}" else 0.0


_SOUNDS = [("sh", "ش"), ("kh", "خ"), ("gh", "غ"), ("th", "ث"), ("dh", "ذ"), ("ch", "ش"), ("ph", "ف"), ("ck", "ك")]
_LETTERS = {"b": "ب", "p": "ب", "t": "ت", "j": "ج", "g": "ج", "h": "ه", "d": "د", "r": "ر", "z": "ز", "s": "س", "f": "ف", "v": "ف", "q": "ق", "k": "ك", "c": "ك", "l": "ل", "m": "م", "n": "ن", "x": "كس"}
_NEAR = str.maketrans("حطصضظذقغثة", "هتسدزدكجته")


@lru_cache(maxsize=50_000)
def _sounds_like(arabic: str, latin: str) -> float:
    """"ليث" and "Laith": the same consonants in the same order, and the same opening."""
    for pair, letter in _SOUNDS:
        latin = latin.replace(pair, letter)
    opening = "ا" if latin[:1] in "aeiou" else "ي" if latin[:1] == "y" else "و" if latin[:1] == "w" else ""
    b = re.sub(r"(.)\1+", r"\1", "".join(_LETTERS.get(ch, ch) for ch in latin if ch not in "aeiouwy'-")).translate(_NEAR)
    best = 0.0
    for f in [arabic] + [arabic[len(p):] for p in PREFIXES if arabic.startswith(p) and len(arabic) - len(p) >= 3]:
        a = re.sub(r"(.)\1+", r"\1", re.sub("[اويءئؤعىآأإ]", "", f)).translate(_NEAR)
        if meanings(f) or f in FILLER:
            continue  # a word of the language, not a name written as it sounds
        a, c = (x[:-1] if x.endswith("ه") and len(x) > 2 else x for x in (a, b))  # ساره، Sarah
        if len(a) >= 2 and a == c and opening == ("ا" if f[0] in "اعأإآ" else f[0] if f[0] in "يو" else ""):
            best = max(best, 0.9 if len(a) > 2 else 0.8)
    return best


def _phrase(asked: List[str], stored: List[str], small: bool) -> float:
    """The asked words, in order, found side by side in the stored value. Long lists need the same word, not a similar one."""
    best = 0.0
    for at in range(len(stored) - len(asked) + 1):
        marks = [max(similarity(a, s), _same_name(a, s) if is_arabic(a) != is_arabic(s) else 0) if small else _same_name(a, s) for a, s in zip(asked, stored[at:])]
        if min(marks) >= 0.75:
            best = max(best, sum(marks) / len(marks))
    return best


def _shift_year(p: _Period, step: int) -> Optional[_Period]:
    if not re.fullmatch(r"\d{4}-\d{2}", p["key"]):
        return None
    start, end = p["start"].replace(year=p["start"].year + step), p["end"].replace(year=p["end"].year + step)
    return _Period(start, end, f"شهر {start.month}/{start.year}", f"{start.year}-{start.month:02d}")


_ENGLISH_MONTHS = "january february march april may june july august september october november december".split()
_ENGLISH_PERIODS = [
    (r"last (\d+) days?", r"اخر \1 يوم"), (r"last (\d+) weeks?", r"اخر \1 اسبوع"), (r"last (\d+) months?", r"اخر \1 شهر"),
    (r"(?:last|previous) month", "الشهر الماضي"), (r"(?:last|previous) week", "الاسبوع الماضي"), (r"(?:last|previous) year", "السنه الماضيه"),
    (r"this month", "هذا الشهر"), (r"this week", "هذا الاسبوع"), (r"this year", "هذه السنه"), (r"today", "اليوم"), (r"yesterday", "امس"),
    (r"(?:in |during |of )(20\d\d)", r"سنه \1"),
]


def arabic_periods(text: str) -> str:
    """English period words in the form the period reader knows."""
    for number, name in enumerate(_ENGLISH_MONTHS, 1):
        # "may" alone is usually the verb
        text = re.sub(r"\b(?:in|of|during) may\b" if name == "may" else rf"\b(?:in |of |during )?(?:{name}|{name[:3]})\b", f"شهر {number}", text)
    year = r"(?:سنه |عام |year )?(20\d\d)(?! \d)"
    text = re.sub(rf"\b(?:من|بين|from|between) {year} (?:الي|حتي|و|ل|to|and) ?{year}", r"من \1 1 1 الي \2 12 31", text)
    text = re.sub(rf"\b(?:بعد|after) {year}", lambda m: f"من {int(m[1]) + 1} 1 1", text)
    text = re.sub(rf"\b(?:قبل|before) {year}", r"قبل \1 1 1", text)
    text = re.sub(rf"\b(?:من|منذ|since) {year}", r"من \1 1 1", text)
    for pattern, arabic in _ENGLISH_PERIODS:
        text = re.sub(rf"\b{pattern}\b", arabic, text)
    return text
