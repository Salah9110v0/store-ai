"""Reads CSV files of any size in parts, straight into a database on the disk.

Opening a large file at once needs many times its size in memory: Windows then uses the disk instead, and the whole
computer stops answering. Here only one part is in memory at a time. How the file is written (header, meaning of the
columns, order of day and month) is decided once from samples of the whole file, and every part is read that way.

A log of what visitors did on a web shop (view, cart, purchase) is not a sales table: most of its rows sold nothing.
Its purchases become the sales, and the rest is kept as daily counts for every item.
"""
import csv
import os
import re
import shutil
import sqlite3
import time
import warnings
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

import numpy as np
import pandas as pd

from backend.arabic_text import normalize_arabic
from backend.summaries import MIN_BYTES, SummaryBuilder
from backend.table_importer import (
    ENCODINGS, ROLE_NAMES, ImportedTable, _clean_name, _clean_text, _drop_report_rows, _is_empty, _parse_dates, build_table, clean_table, header_words,
    item_list_from_sales, name_tables, names_from_codes, role_of, separator)

LARGE_FILE = 60 * 1024 * 1024  # above this a CSV file is read in parts
PART_ROWS = 250_000
HEAD_BYTES, SLICE_BYTES, SLICES = 3 * 1024 * 1024, 64 * 1024, 48
FORMAT = 2  # of the saved copy: a higher number makes the program read the files again

Progress = Callable[[float, int], None]  # (part of the file that is done, rows read)

# What a visitor did, and the column that counts it
_EVENTS = [
    ("buy", "مرات_الشراء", r"purchased?|buy|bought|ordered|order|sale|sold|transaction|شراء|اشتري|بيع|تم شراء"),
    ("refund", "المرتجعات", r"refund(?:ed)?|return(?:ed)?|ارجاع|مرتجع"),
    ("look", "الحذف_من_السلة", r"remove ?from ?cart|(?:remove|delete) ?cart|cart ?remove|حذف من (?:ال)?سله"),
    ("look", "الإضافات_للسلة", r"(?:add ?to ?)?(?:cart|basket)(?: ?add)?|(?:اضافه (?:الي|ل) ?)?(?:ال)?سله|اضافه للسله"),
    ("look", "المشاهدات", r"(?:page |product |item )?views?(?: item)?|viewed|impression|visit|مشاهده|مشاهدات|زياره"),
    ("look", "النقرات", r"clicks?|clicked|نقره|نقر"),
    ("look", "المفضلة", r"wish ?list|favou?rites?|(?:add ?to ?)wish ?list|مفضله|اعجاب"),
    ("look", "مرات_البحث", r"search(?:ed)?|بحث"),
]
ACTIVITY = "نشاط_الأصناف"


class ImportCancelled(Exception):
    """The user stopped the reading."""


def event_of(value: Any) -> Tuple[str, str]:
    """("buy", column that counts it) for "purchase". ("", "") for a word that is not something a visitor does."""
    words = re.sub(r"[\W_]+", " ", normalize_arabic(str(value or "")).lower()).strip()
    return next(((kind, name) for kind, name, pattern in _EVENTS if re.fullmatch(pattern, words)), ("", ""))


# -------------------------------------------------------------------- the file
class CsvFile:
    def __init__(self, path: str):
        self.path, self.size = path, os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(HEAD_BYTES)
            self.slices = []
            for i in range(1, SLICES + 1 if self.size > HEAD_BYTES * 4 else 0):
                f.seek(HEAD_BYTES + (self.size - HEAD_BYTES - SLICE_BYTES) * i // SLICES)
                self.slices.append(f.read(SLICE_BYTES))
        if re.search(rb"<table|<html", head[:5000], re.IGNORECASE):
            raise ValueError("هذا الملف صفحة ويب محفوظة باسم CSV. افتحه ببرنامج Excel واحفظه بصيغة xlsx ثم جرّب مرة ثانية.")
        self.wide = head[:2] in (b"\xff\xfe", b"\xfe\xff")
        self.encoding = "utf-16" if self.wide else self._encoding([head, *self.slices])
        lines = self._lines(head, first=True)
        self.skip = 1 if lines and re.match(r"^sep=.$", lines[0].strip()) else 0
        lines = lines[self.skip:]
        self.sep = separator([line for line in lines[:200] if line.strip()])
        self.head = [r for r in csv.reader(lines, delimiter=self.sep) if r]
        self.width = max((len(r) for r in self.head), default=0)
        self.bad_lines = 0

    @staticmethod
    def _encoding(pieces: List[bytes]) -> str:
        for encoding in ENCODINGS[:-1]:
            try:
                for i, piece in enumerate(pieces):  # a slice may start or end inside a letter
                    (piece.partition(b"\n")[2] if i else piece).rpartition(b"\n")[0].decode(encoding)
                return encoding
            except UnicodeDecodeError:
                continue
        return ENCODINGS[-1]

    def _lines(self, data: bytes, first: bool = False) -> List[str]:
        whole = first and len(data) >= self.size
        text = data.decode(self.encoding, errors="ignore")
        if not whole:
            text = text[:text.rfind("\n") + 1]
        return (text if first else text.partition("\n")[2]).splitlines()

    def sample(self) -> pd.DataFrame:
        """The beginning of the file and rows from all over it, without reading the rest."""
        rows = list(self.head)
        if not self.wide:
            for piece in self.slices:
                rows += [r for r in csv.reader(self._lines(piece), delimiter=self.sep) if len(r) == len(self.head[-1])]
        return pd.DataFrame([r + [None] * (self.width - len(r)) for r in rows], dtype=object)

    def parts(self, rows: int) -> Iterator[Tuple[pd.DataFrame, float]]:
        """(rows as text, how much of the file is behind us)."""
        with open(self.path, "rb") as f, warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            for part in pd.read_csv(f, sep=self.sep, header=None, names=range(self.width), index_col=False, dtype=object, na_filter=False, encoding=self.encoding,
                                    encoding_errors="replace", chunksize=rows, skiprows=self.skip, on_bad_lines="warn"):
                self.bad_lines += sum(str(w.message).count("Skipping line") for w in seen)
                del seen[:]
                yield part.reset_index(drop=True), min(f.tell() / self.size, 1.0)


_SEPARATED = re.compile(r"(?:^|\x01)\s|\s(?:\x01|$)")


def _clean_column(series: pd.Series) -> pd.Series:
    """_clean_text for a whole column. A column without spaces around its words has only its empty cells to change."""
    text = "\x01".join(series)
    if text.isascii() and (len(text.split(None, 1)) < 2 and not text[-1:].isspace() and not text[:1].isspace() or not _SEPARATED.search(text)):
        return series.where(series != "", None)
    return _by_value(series, _clean_text)


def _by_value(series: pd.Series, change: Callable[[Any], Any]) -> pd.Series:
    """Changes every different value once. The rows of a large table repeat the same few words."""
    codes, values = pd.factorize(series, use_na_sentinel=False)
    out = np.empty(len(values), dtype=object)
    for i, value in enumerate(values):
        out[i] = change(value)
    return pd.Series(out[codes], index=series.index, dtype=object)


# ------------------------------------------------------------------- the disk
class _Writer:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path)
        for pragma in ("journal_mode=OFF", "synchronous=OFF", "locking_mode=EXCLUSIVE", "cache_size=-100000"):
            self.conn.execute(f"PRAGMA {pragma}")
        self.columns: Dict[str, List[str]] = {}
        self.summaries: Optional[Tuple[SummaryBuilder, ImportedTable]] = None

    def add(self, name: str, frame: pd.DataFrame) -> None:
        if name not in self.columns:
            self.columns[name] = list(frame.columns)
            kinds = {c: "REAL" if frame[c].dtype.kind == "f" else "INTEGER" if frame[c].dtype.kind in "iu" else "TEXT" for c in frame.columns}
            self.conn.execute(f"CREATE TABLE {_q(name)} ({', '.join(f'{_q(c)} {k}' for c, k in kinds.items())})")
        columns = self.columns[name]
        values = []
        for c in columns:
            series = frame[c] if c in frame.columns else pd.Series(None, index=frame.index, dtype=object)
            values.append(series.astype(object).where(series.notna(), None).tolist())
        self.conn.executemany(f"INSERT INTO {_q(name)} VALUES ({', '.join('?' * len(columns))})", zip(*values))

    def run(self, sql: str) -> int:
        return self.conn.execute(sql).rowcount

    def count(self, name: str) -> int:
        return self.conn.execute(f"SELECT COUNT(*) FROM {_q(name)}").fetchone()[0]


def _q(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


# ---------------------------------------------------------------- a visitor log
class EventLog:
    """Where the columns of a visitor log are, or None when the file is something else."""

    def __init__(self, header: List[Any], roles: Dict[str, int], events: Dict[str, Tuple[str, str]]):
        self.header, self.at, self.events = header, roles, events

    @classmethod
    def find(cls, raw: pd.DataFrame, overrides: Dict[str, str]) -> Optional["EventLog"]:
        if len(raw) < 3 or raw.shape[1] < 3:
            return None
        header, body = [str(v or "").strip() for v in raw.iloc[0]], raw.iloc[1:]
        at: Dict[str, int] = {}
        for i in range(raw.shape[1]):
            values = {str(v).strip() for v in body.iloc[:, i].dropna().unique()[:60]} - {""}
            known = {v: event_of(v) for v in values}
            kinds = {k for k, _ in known.values()}
            if 2 <= len(values) <= 30 and {"buy", "look"} <= kinds:
                at["event"], events = i, known
                break
        if "event" not in at:
            return None
        words = [header_words(h) for h in header]
        names = {
            "customer": r"(?:user|customer|visitor|client|buyer|زبون|عميل|مستخدم|زائر)(?: (?:id|no|name))?|(?:رقم|كود|اسم) (?:زبون|عميل|مستخدم|زائر)",
            "invoice": r"(?:(?:user|visitor|customer) )?session(?: id)?|(?:رقم )?جلسه|(?:order|transaction|invoice) ?(?:id|no|number)?",
            "category": r"(?:item |product )?category(?: (?:code|name|path))?|تصنيف|فئه",
        }
        for i, h in enumerate(header):
            role = overrides.get(h) or next((r for r, pattern in names.items() if re.fullmatch(pattern, words[i])), "") or role_of(h)
            if i != at["event"] and role in ROLE_NAMES and role not in at:
                at[role] = i
        if "date" not in at:
            at = {("date" if r == "time" else r): i for r, i in at.items()}
        if "date" not in at or not {"code", "product"} & set(at) or not {"unit_price", "total", "net"} & set(at):
            return None
        if _parse_dates(body.iloc[:3000, at["date"]].map(_clean_text), True)[0] is None:
            return None
        return cls(header, at, events)


class _EventImport:
    """Turns the parts of a visitor log into sales, daily counts for every item, and the list of items."""

    def __init__(self, log: EventLog, out: _Writer):
        self.log, self.out, self.at = log, out, log.at
        self.refunds = any(kind == "refund" for kind, _ in log.events.values())
        self.roles = [next((r for r, i in log.at.items() if i == c), "") for c in range(len(log.header))]
        self.roles = [("doc_type" if self.refunds else "") if r == "event" else r for r in self.roles]
        self.by_visit = "invoice" in log.at and bool(re.search("session|جلسه", header_words(log.header[log.at["invoice"]])))
        self.key = "code" if "code" in log.at else "product"
        self.items: Dict[str, int] = {}  # what identifies an item -> its place in the lists below
        self.seen: List[str] = []  # when its details were last written
        self.details: List[Tuple[Any, ...]] = []
        self.days: Dict[str, int] = {}
        self.actions: Dict[str, int] = {}
        self.keys, self.counts, self.waiting = [], [], 0
        self.fixed: Dict[str, Any] = {"in_parts": self.refunds}
        self.dates: Dict[str, bool] = {}
        self.sales: Optional[ImportedTable] = None
        self.notes: List[str] = []
        self.total = self.bought = 0

    DETAILS = ("product", "category", "dept", "brand", "unit_price")

    def add(self, part: pd.DataFrame) -> None:
        date = part[self.at["date"]]
        iso = len(date) and date.iloc[0][4:5] == "-" and date.str.match(r"\d{4}-\d\d-\d\d").all()
        if not iso:
            parsed = _parse_dates(date.map(_clean_text), True, self.dates)[0]
            date = parsed if parsed is not None else pd.Series(None, index=part.index, dtype=object)
        day, item = date.str.slice(0, 10), part[self.at[self.key]]
        codes, values = pd.factorize(part[self.at["event"]])
        found = [event_of(v) for v in values]
        names = [name or _clean_name(str(v).strip(), 0, set()) for v, (_, name) in zip(values, found)]
        usable = (day.notna() & (item.str.strip() != "") & (part[self.at["event"]].str.strip() != "")).to_numpy()
        self.total += len(part)

        item_at, item_values = pd.factorize(item)
        for v in item_values:
            if v not in self.items:
                self.items[v] = len(self.items)
                self.seen.append("")
                self.details.append(())
        ids = np.fromiter((self.items[v] for v in item_values), dtype=np.int64, count=len(item_values))
        day_at, day_values = pd.factorize(day)
        days = np.array([self.days.setdefault(d, len(self.days)) for d in day_values] + [0], dtype=np.int64)
        actions = np.array([self.actions.setdefault(n, len(self.actions)) for n in names], dtype=np.int64)
        keys = (ids[item_at] << 24 | days[day_at] << 6 | actions[codes])[usable]
        keys, counts = np.unique(keys, return_counts=True)
        self.keys.append(keys)
        self.counts.append(counts)
        self.waiting += len(keys)
        if self.waiting > 6_000_000:
            self._join_counts()

        last = np.zeros(len(item_values), dtype=np.int64)
        last[item_at] = np.arange(len(part))  # the later row wins
        when = date.iloc[last].fillna("").tolist()
        columns = [part[self.at[r]].iloc[last].tolist() if r in self.at else [None] * len(last) for r in self.DETAILS]
        for place, moment, row in zip(ids.tolist(), when, zip(*columns)):
            if moment >= self.seen[place]:
                self.seen[place], self.details[place] = moment, row

        sold = np.array([kind in ("buy", "refund") for kind, _ in found])[codes] & usable
        if sold.any():
            self._add_sales(part[sold].reset_index(drop=True))

    def _join_counts(self) -> None:
        keys, place = np.unique(np.concatenate(self.keys), return_inverse=True)
        counts = np.bincount(place, weights=np.concatenate(self.counts)).astype(np.int64)
        self.keys, self.counts, self.waiting = [keys], [counts], 0

    def _add_sales(self, rows: pd.DataFrame) -> None:
        body = rows.apply(lambda c: _by_value(c, _clean_text))
        header, roles = list(self.log.header), list(self.roles)
        if not {"qty", "total", "net"} & set(roles):  # one purchase is one piece
            body[body.shape[1]], header, roles = 1, header + ["الكمية"], roles + ["qty"]
        keep = [i for i, r in enumerate(roles) if i != self.at["event"] or r]
        notes: List[str] = []
        table = build_table("المبيعات", body.iloc[:, keep], [header[i] for i in keep], [roles[i] for i in keep], notes, self.fixed)
        self.notes += notes
        self.bought += len(table.frame)
        self.sales = self.sales or table
        self.out.add("_sold", table.frame)

    # ------------------------------------------------------------------ the end
    def finish(self) -> List[ImportedTable]:
        if self.sales is None or self.sales.kind != "sales":
            raise ValueError("الملف سجل زيارات بس ما فيه ولا عملية شراء.")
        details = pd.DataFrame(self.details, columns=list(self.DETAILS), dtype=object).map(_clean_text)
        codes = pd.Series(list(self.items), dtype=object).map(_clean_text)
        path = details["category"].dropna()
        dotted = len(path) and path.astype(str).str.fullmatch(r"[^\s.]+(?:\.[^\s.]+)+").mean() > 0.7
        if dotted and details["dept"].isna().all():  # "electronics.audio.headphone"
            details["dept"] = details["category"].map(lambda v: None if _is_empty(v) else str(v).split(".")[0])
        named = "product" in self.at
        if not named:
            kind = details["category"].map(lambda v: "" if _is_empty(v) else re.sub(r"[_\W]+", " ", str(v).split(".")[-1]).strip())
            details["product"] = [" ".join(str(w) for w in (b, k, c) if not _is_empty(w)) for b, k, c in zip(details["brand"], kind, codes)]
        price = pd.to_numeric(details["unit_price"], errors="coerce")
        price = price.where(price > 0)  # a log writes 0 for an item that has no price
        items = pd.DataFrame({"code": codes if self.key == "code" else None, "product": details["product"], "dept": details["dept"], "category": details["category"],
                              "brand": details["brand"], "price": price}).dropna(axis=1, how="all")
        label = {**ROLE_NAMES, **{c["role"]: c["name"] for c in self.sales.columns if c["role"]}, "price": "سعر_البيع"}  # "brand" stays "brand"
        items.columns = [label[c] for c in items.columns]
        about = [c for c in items.columns if c != "سعر_البيع"]
        self.out.add("_items", items.assign(_key=codes))

        # the sales take the name and the category of the item, so one item never has two names
        own = [c for c in self.sales.frame.columns if c not in about]
        self.out.run('CREATE UNIQUE INDEX "_by_key" ON "_items" ("_key")')
        visits, invoice = "", label["invoice"]
        shown = {c: f"s.{_q(c)}" for c in own}
        if self.by_visit:  # the long code of a visit becomes a short number, in the order of time
            self.out.run('CREATE TABLE "_visits" ("number" INTEGER PRIMARY KEY, "visit" TEXT)')
            self.out.run(f'INSERT INTO "_visits" ("visit") SELECT {_q(invoice)} FROM "_sold" WHERE {_q(invoice)} IS NOT NULL GROUP BY {_q(invoice)} ORDER BY MIN({_q(label["date"])}), {_q(invoice)}')
            self.out.run('CREATE UNIQUE INDEX "_by_visit" ON "_visits" ("visit")')
            visits, shown[invoice] = f'LEFT JOIN "_visits" v ON v."visit" = s.{_q(invoice)}', f'v."number" AS {_q(invoice)}'
        picked = ", ".join([shown[c] for c in own[:2]] + [f"i.{_q(c)}" for c in about] + [shown[c] for c in own[2:]])
        self.out.run(f'CREATE TABLE "المبيعات" AS SELECT {picked} FROM "_sold" s JOIN "_items" i ON i."_key" = s.{_q(label[self.key])} {visits} ORDER BY s.{_q(label["date"])}')
        self.out.run(f'CREATE TABLE "قائمة_الأصناف" AS SELECT {", ".join(_q(c) for c in items.columns)} FROM "_items"')
        self._write_activity(items[[c for c in about if c != label["code"] or len(about) == 1]])  # the name already tells the items apart
        for name in ("_sold", "_items", *(["_visits"] if visits else [])):
            self.out.run(f"DROP TABLE {_q(name)}")

        described = {c["name"]: c for c in self.sales.columns}
        sales = ImportedTable("المبيعات", pd.DataFrame(), "sales", [], currency=self.sales.currency, rows=self.out.count("المبيعات"))
        sales.columns = [described.get(c) or {"original": c, "role": next((r for r, n in label.items() if n == c), ""), "name": c} for c in [*own[:2], *about, *own[2:]]]
        sales.notes = _joined_notes([
            f"الملف سجل لحركة زوار الموقع وفيه {self.total:,} سطر، والمبيعات محسوبة من {self.bought:,} عملية شراء بس.",
            *(["الملف ما فيه كمية، فكل عملية شراء محسوبة قطعة وحدة."] if not {"qty", "total", "net"} & set(self.roles) else []),
            *(["كل اللي انشرى بنفس الزيارة محسوب فاتورة وحدة، وأرقام الفواتير متسلسلة من عندي."] if self.by_visit else []),
            *(["الملف ما فيه أسماء أصناف، فالاسم مركّب من الماركة والتصنيف ورقم الصنف."] if not named else []),
            *(n for n in self.notes if "الكمية × السعر" not in n)])
        goods = ImportedTable("قائمة_الأصناف", pd.DataFrame(), "items", rows=len(items), notes=["كل الأصناف اللي ظهرت بالملف مع آخر سعر لكل صنف، حتى اللي ما انباع منها إشي."])
        activity = ImportedTable(ACTIVITY, pd.DataFrame(), "activity", rows=self.out.count(ACTIVITY), notes=["المشاهدات والإضافات للسلة محفوظة كمجموع يومي لكل صنف."])
        return [sales, goods, activity]

    def _write_activity(self, items: pd.DataFrame) -> None:
        self._join_counts()
        keys, counts = self.keys[0], self.counts[0]
        pair, action = keys >> 6, keys & 63
        pairs, place = np.unique(pair, return_inverse=True)
        days = np.array(list(self.days), dtype=object)
        order = np.argsort(days[pairs & 0x3FFFF].astype(str), kind="stable")
        table = np.zeros((len(pairs), len(self.actions)), dtype=np.int64)
        table[place, action] = counts
        columns = {c: items[c].to_numpy(dtype=object) for c in items.columns}
        for start in range(0, len(pairs), PART_ROWS):
            rows = order[start:start + PART_ROWS]
            which = pairs[rows] >> 18
            frame = pd.DataFrame({"التاريخ": days[pairs[rows] & 0x3FFFF], **{c: v[which] for c, v in columns.items()}})
            self.out.add(ACTIVITY, frame.assign(**{name: table[rows, i] for name, i in self.actions.items()}))


# ------------------------------------------------------------------ everything
def _joined_notes(notes: List[str]) -> List[str]:
    """The same note from many parts, once, with its count added up."""
    out: Dict[str, List[int]] = {}
    first: Dict[str, str] = {}
    for note in notes:
        counted = note.startswith("انحذف") or re.match(r"^\d+ سطر", note)
        key = re.sub(r"\d+", "#", note, count=1) if counted else note
        first.setdefault(key, note)
        out.setdefault(key, []).extend([int(re.search(r"\d+", note)[0])] if counted else [])
    return [re.sub(r"\d+", str(sum(out[k])), n, count=1) if out[k] else n for k, n in first.items()]


def reads_in_parts(path: str) -> bool:
    """A file too large for the memory, or a visitor log of any size."""
    if os.path.getsize(path) > LARGE_FILE:
        return True
    with open(path, "rb") as f:
        head = f.read(65536).lower()
    return any(w in head for w in (b"purchase", b"transaction", b"order", b"buy", "شراء".encode(), "شراء".encode("cp1256"))) and _event_log(CsvFile(path), {}) is not None


def _event_log(source: CsvFile, overrides: Dict[str, str]) -> Optional[EventLog]:
    raw = source.sample()
    return None if raw.empty else EventLog.find(raw, overrides)


def import_in_parts(path: str, out_path: str, overrides: Optional[Dict[str, str]] = None, progress: Optional[Progress] = None) -> List[ImportedTable]:
    """Writes the file to a new database and returns what its tables are. The frames stay empty: the rows are on the disk."""
    tell = progress or (lambda done, rows: None)
    source, overrides = CsvFile(path), overrides or {}
    if not source.head:
        raise ValueError("الملف فاضي أو ما فيه جدول بيانات.")
    log = _event_log(source, overrides)
    needed = source.size * (0.3 if log else 1.4)
    if shutil.disk_usage(os.path.dirname(os.path.abspath(out_path))).free < needed:
        raise ValueError(f"المساحة الفاضية بالقرص ما بتكفي. الملف بيحتاج حوالي {max(needed / 1024 ** 3, 0.1):.1f} غيغا.")
    out = _Writer(out_path)
    try:
        tables = _read_events(source, log, out, tell) if log else _read_rows(source, path, overrides, out, tell)
        if source.bad_lines:
            tables[0].notes.append(f"{source.bad_lines} سطر مكتوب غلط بالملف، فما انقرأ.")
        _add_indexes(out, tables)
        out.conn.commit()
        if out.summaries:
            builder, table = out.summaries
            builder.write(sums_path(out_path), table.row_count, table.name)
        return tables
    finally:
        out.conn.close()


def sums_path(copy: str) -> str:
    return copy[:-3] + ".sums"


def _summaries_for(table: ImportedTable) -> SummaryBuilder:
    frame, role = table.frame, {c["name"]: c["role"] for c in table.columns}
    date = next((c for c, r in role.items() if r == "date"), "") or next(
        (c for c in frame.columns if frame[c].dtype.kind not in "iufb" and frame[c].dropna().head(50).astype(str).str.match(r"^\d{4}-\d\d-\d\d").all() and frame[c].notna().any()), "")
    texts = [c for c in frame.columns if c != date and frame[c].dtype.kind not in "iuf"]
    first = ["branch", "product", "category", "dept", "customer", "brand", "payment", "employee", "city"]
    names = sorted(texts, key=lambda c: first.index(role.get(c)) if role.get(c) in first else len(first))
    numbers = [c for c in frame.columns if frame[c].dtype.kind in "if" and role.get(c) not in ("invoice", "code")]
    numbers = [c for c in numbers if role.get(c) or not (re.search(r"(?:^|_)(?:id|no|nbr|number|رقم|كود)$", c.lower()) or frame[c].nunique() > len(frame) * 0.95)]
    return SummaryBuilder(table.name, frame, date, names, sorted(numbers, key=lambda c: not role.get(c))[:8])


def _read_events(source: CsvFile, log: EventLog, out: _Writer, tell: Progress) -> List[ImportedTable]:
    work = _EventImport(log, out)
    for i, (part, done) in enumerate(source.parts(PART_ROWS * 2)):
        work.add(part.iloc[1:].reset_index(drop=True) if i == 0 else part)
        tell(done * 0.9, work.total)
    tables = work.finish()
    tell(0.97, work.total)
    return tables


def _read_rows(source: CsvFile, path: str, overrides: Dict[str, str], out: _Writer, tell: Progress) -> List[ImportedTable]:
    fixed: Dict[str, Any] = {"in_parts": True}
    table = clean_table(source.sample(), os.path.splitext(os.path.basename(path))[0], overrides, fixed)
    if table is not None and (named := names_from_codes([table], overrides)):
        fixed = {"in_parts": True}
        table = clean_table(source.sample(), table.name, {**overrides, **named}, fixed)
    if table is None:
        raise ValueError("الملف فاضي أو ما فيه جدول بيانات.")
    name, columns, header, roles = table.name, list(table.frame.columns), fixed["header"], fixed["roles"]
    described, notes = table.columns, [n for n in table.notes if not re.match(r"^\d+ سطر|^انحذف", n)]
    first_row = [_clean_text(h) for h in header]
    sums = _summaries_for(table) if source.size >= MIN_BYTES else None
    waiting, done, rows, started = None, 0.0, 0, all(h is None for h in first_row)

    def write(part: pd.DataFrame, ends_here: bool) -> int:
        new: List[str] = []
        body = part.apply(_clean_column)
        body = body.dropna(how="all").reset_index(drop=True)
        if body.empty:
            return 0
        body = _drop_report_rows(body, header, roles, new, ends_here).reset_index(drop=True)
        read = build_table(name, body, header, roles, new, fixed)
        notes.extend(n for n in new if re.match(r"^\d+ سطر|^انحذف", n))
        frame = read.frame.reindex(columns=columns)
        out.add("_rows", frame)
        if sums:
            sums.add(frame)
        return len(read.frame)

    for part, seen in source.parts(PART_ROWS):
        part = part[fixed["cells"]]
        if not started:  # everything above the header, and the header itself
            match = np.logical_and.reduce([(part[c].map(_clean_text) == h).to_numpy() for c, h in zip(fixed["cells"], first_row) if h is not None])
            if match[:1000].any():
                part = part.iloc[int(np.argmax(match)) + 1:].reset_index(drop=True)
            started = True
        if waiting is not None:
            rows += write(waiting, False)
            tell(done * 0.93, rows)
        waiting, done = part, seen
    rows += write(waiting, True) if waiting is not None else 0
    tell(0.94, rows)
    if not rows:
        raise ValueError("الملف فاضي أو ما فيه جدول بيانات.")
    result = ImportedTable(name, pd.DataFrame(), table.kind, described, _joined_notes(notes), table.currency, rows)
    out.summaries = (sums, result) if sums else None
    tables = [result]
    items = item_list_from_sales(table) if table.kind == "sales" else None
    if items:
        tables.append(items)
    name_tables(tables)
    out.run(f'ALTER TABLE "_rows" RENAME TO {_q(result.name)}')
    if items:
        items.rows = _write_items(out, result, items)
    return tables


def _write_items(out: _Writer, sales: ImportedTable, items: ImportedTable) -> int:
    """The last price of every item. In SQLite the other columns of MAX come from the row that holds it."""
    col = {c["role"]: c["name"] for c in sales.columns if c["role"]}
    picked = ", ".join(_q(col["unit_price"]) + ' AS "سعر_البيع"' if c == "سعر_البيع" else _q(c) for c in items.frame.columns)
    out.run(f'CREATE TABLE "_last" AS SELECT {picked}, MAX({_q(col["date"])}) AS "_at" FROM {_q(sales.name)} WHERE {_q(col["product"])} IS NOT NULL '
            f'AND {_q(col["unit_price"])} IS NOT NULL GROUP BY {_q(col["product"])}')
    out.run(f'CREATE TABLE {_q(items.name)} AS SELECT {", ".join(_q(c) for c in items.frame.columns)} FROM "_last"')
    out.run('DROP TABLE "_last"')
    return out.count(items.name)


def _add_indexes(out: _Writer, tables: List[ImportedTable]) -> None:
    for t in tables:
        for c in [c["name"] for c in t.columns if c["role"] in ("date", "invoice")] + (["التاريخ"] if t.kind == "activity" else []):
            out.run(f"CREATE INDEX {_q(f'ix_{t.name}_{c}')} ON {_q(t.name)} ({_q(c)})")
