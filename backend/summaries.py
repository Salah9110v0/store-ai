"""Ready totals of a very large table, so that a question does not read a hundred million rows again.

While the file is read, the totals of every day and shop, every month and item, and so on are added up beside the table.
A query that only needs such totals is answered from them: `rewrite` changes it when it is certain that the answer stays
the same, and otherwise returns None, so the query runs on the table itself.
"""
import itertools
import json
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

MIN_BYTES = 300 * 1024 * 1024  # of the file: below this the table itself answers fast enough
FEW, MANY = 400, 300_000  # different names in a column that is grouped with the others, and in one that is grouped alone
MAX_ROWS = 2_000_000  # of one summary
ROWS, MARK = "n§", "§"  # § never appears in a name that came from a file
_DAY = re.compile(r"^\d{4}-\d\d-\d\d")


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


# ------------------------------------------------------------------- building
class _Codes:
    """Every different value of a column as a number."""

    def __init__(self):
        self.known: Dict[Any, int] = {}

    def of(self, series: pd.Series) -> np.ndarray:
        codes, values = pd.factorize(series, use_na_sentinel=False)
        values = [None if v is None or v != v else v for v in values]
        return np.array([self.known.setdefault(v, len(self.known)) for v in values], dtype=np.int64)[codes]


class _Totals:
    """One summary: the sums for every combination of a few columns."""

    def __init__(self, date: str, dims: Tuple[str, ...]):
        self.date, self.dims = date, dims  # date: "day", "month" or ""
        self.waiting: List[Tuple[np.ndarray, np.ndarray]] = []
        self.size, self.dropped = 0, False

    def add(self, keys: np.ndarray, values: np.ndarray) -> None:
        self.waiting.append(self._together(keys, values))
        self.size += len(self.waiting[-1][0])
        if len(self.waiting) > 40 or self.size > 2 * MAX_ROWS:
            self.settle()

    @staticmethod
    def _together(keys: np.ndarray, values: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        unique, place = np.unique(keys, return_inverse=True)
        return unique, np.vstack([np.bincount(place, weights=v, minlength=len(unique)) for v in values])

    def settle(self) -> None:
        if len(self.waiting) > 1:
            self.waiting = [self._together(np.concatenate([k for k, _ in self.waiting]), np.hstack([v for _, v in self.waiting]))]
        self.size = len(self.waiting[0][0]) if self.waiting else 0


class SummaryBuilder:
    def __init__(self, table: str, sample: pd.DataFrame, date: str, names: List[str], measures: List[str]):
        """names: columns that hold names, the most important first. measures: columns that are added up."""
        self.table, self.date, self.measures = table, date, measures
        different = {c: sample[c].nunique() for c in names}
        few = [c for c in names if 1 <= different[c] <= FEW][:6]
        many = [c for c in names if FEW < different[c] <= MANY and different[c] < len(sample) * 0.6][:2]
        self.days = date and sample[date].dropna().map(lambda v: bool(_DAY.match(str(v)))).all()
        self.has_time = bool(self.days and sample[date].dropna().map(lambda v: len(str(v)) > 10).any())
        day, month = ("day", "month") if self.days else ("", "")
        wanted = [(day, (c,)) for c in few] + [(month, (c,)) for c in many] + [(day, pair) for pair in itertools.combinations(few[:4], 2)]
        wanted += [("", (a, b)) for a in many for b in few[:3]] + ([("day", ())] if self.days else [])
        self.totals = [_Totals(d, dims) for d, dims in dict.fromkeys(wanted)]
        self.codes = {c: _Codes() for c in [*few, *many, "day", "month"]}

    def add(self, frame: pd.DataFrame) -> None:
        """One part of the table, with the values as they are written to it."""
        if frame.empty or not self.totals:
            return
        values = [np.ones(len(frame))]
        for c in self.measures:
            numbers = pd.to_numeric(frame[c], errors="coerce").to_numpy(dtype="float64")
            known = ~np.isnan(numbers)
            values += [np.where(known, numbers, 0.0), known.astype("float64")]
        values = np.vstack(values)
        codes: Dict[str, np.ndarray] = {}

        def code(column: str) -> np.ndarray:
            if column not in codes:
                if column in ("day", "month"):
                    place, dates = pd.factorize(frame[self.date], use_na_sentinel=False)
                    short = pd.Series([None if not isinstance(v, str) else v[:10] if column == "day" else v[:7] + "-01" for v in dates], dtype=object)
                    codes[column] = self.codes[column].of(short)[place]
                else:
                    codes[column] = self.codes[column].of(frame[column])
            return codes[column]

        for t in self.totals:
            if t.dropped:
                continue
            key = np.zeros(len(frame), dtype=np.int64)
            for column in ([t.date] if t.date else []) + list(t.dims):
                key = (key << 21) | code(column)
            t.add(key, values)
            if t.size > MAX_ROWS:
                t.settle()
            if t.size > MAX_ROWS:
                self._reduce(t)
        for column, seen in self.codes.items():
            if len(seen.known) >= 1 << 21:  # more names than the sample showed
                for t in self.totals:
                    t.dropped |= column in (t.date, *t.dims)

    def _reduce(self, t: _Totals) -> None:
        """Totals of every day that became too many are kept for every month instead."""
        if t.date != "day":
            t.dropped, t.waiting = True, []
            return
        t.settle()
        place, (keys, values) = 21 * len(t.dims), t.waiting[0]
        months = self.codes["month"].of(pd.Series([d and d[:7] + "-01" for d in self.codes["day"].known], dtype=object))
        t.date, t.waiting = "month", [t._together((months[keys >> place] << place) | (keys & ((1 << place) - 1)), values)]
        t.settle()

    def write(self, path: str, rows: int, table: str) -> int:
        """Saves the summaries that are much smaller than the table. Returns how many."""
        about = []
        with sqlite3.connect(path) as conn:
            conn.execute("PRAGMA journal_mode=OFF")
            conn.execute("PRAGMA synchronous=OFF")
            for i, t in enumerate(self.totals):
                if t.dropped:
                    continue
                t.settle()
                if t.date == "day" and t.size > rows / 8:
                    self._reduce(t)
                if not t.waiting or t.size > rows / 8:
                    continue
                keys, values = t.waiting[0]
                columns = ([t.date] if t.date else []) + list(t.dims)
                data: Dict[str, List[Any]] = {}
                for place, column in enumerate(reversed(columns)):
                    names = np.array(list(self.codes[column].known), dtype=object)
                    data[self.date if column in ("day", "month") else column] = names[(keys >> (21 * place)) & ((1 << 21) - 1)].tolist()
                data[ROWS] = values[0].astype("int64").tolist()
                for j, c in enumerate(self.measures):
                    data[c + MARK], data[f"{c}{MARK}{ROWS}"] = values[1 + 2 * j].tolist(), values[2 + 2 * j].astype("int64").tolist()
                # a sum over no value at all is empty, not zero
                for c in self.measures:
                    data[c + MARK] = [v if k else None for v, k in zip(data[c + MARK], data[f"{c}{MARK}{ROWS}"])]
                conn.execute(f"CREATE TABLE {_q(f's{i}')} ({', '.join(_q(c) for c in data)})")
                conn.executemany(f"INSERT INTO {_q(f's{i}')} VALUES ({', '.join('?' * len(data))})", zip(*data.values()))
                about.append({"name": f"s{i}", "date": t.date, "dims": list(t.dims), "rows": t.size})
                t.waiting = []
            conn.execute("CREATE TABLE about (text TEXT)")
            conn.execute("INSERT INTO about VALUES (?)", (json.dumps(
                {"table": table, "date": self.date, "has_time": self.has_time, "measures": self.measures, "summaries": about}, ensure_ascii=False),))
        conn.close()
        return len(about)


# -------------------------------------------------------------------- reading
_AGGREGATE = re.compile(r"\b(SUM|AVG|COUNT|MIN|MAX|TOTAL|GROUP_CONCAT)\s*\(", re.IGNORECASE)
_TOO_MUCH = re.compile(r"\bJOIN\b|\bOVER\b|\bWITH\b|\bINTERSECT\b|\bEXCEPT\b|\(\s*SELECT\b|\bSELECT\s+\*|\.\s*\*|,\s*\*|\browid\b|[\"`]", re.IGNORECASE)


class _Unsure(Exception):
    """The query needs the table itself."""


class Summaries:
    """The saved summaries of one table. `path` is attached to every connection under the name `sums`."""

    def __init__(self, path: str, columns: Dict[str, List[str]]):
        self.path = path
        conn = sqlite3.connect(path)
        try:
            self.about = json.loads(conn.execute("SELECT text FROM about").fetchone()[0])
        finally:
            conn.close()
        self.columns = {c.lower(): c for c in columns.get(self.about["table"], [])}
        self.others = {t.lower() for t in columns} - {self.about["table"].lower()}
        self.about["summaries"].sort(key=lambda s: s["rows"])

    def rewrite(self, query: str) -> Optional[str]:
        """The same question over the smallest summary that can answer it, or None."""
        literals: List[str] = []

        def keep(m) -> str:
            literals.append(m[0])
            return f"«{len(literals) - 1}»"

        text = re.sub(r"'(?:[^']|'')*'", keep, query.strip().rstrip(";"))
        table = re.escape(self.about["table"])
        if _TOO_MUCH.search(text) or "--" in text or "/*" in text:
            return None
        parts = re.split(r"\bUNION\s+ALL\b", text, flags=re.IGNORECASE)
        source = re.compile(rf"\bFROM\s+(?:\[{table}\]|{table}(?!\w))(?:\s+(?:AS\s+)?(?!WHERE\b|GROUP\b|ORDER\b|LIMIT\b|HAVING\b)(\w+))?", re.IGNORECASE)
        try:
            read = [_Select(self, part, source, literals) for part in parts]
        except _Unsure:
            return None
        out = []
        for part in read:
            best = next((s for s in self.about["summaries"] if part.dims <= {d.lower() for d in s["dims"]} and part.grain <= {"": 0, "month": 1, "day": 2}[s["date"]]), None)
            if best is None:
                return None
            out.append(part.over(best["name"]))
        return re.sub(r"«(\d+)»", lambda m: literals[int(m[1])], " UNION ALL ".join(out))


class _Select:
    """One SELECT, taken apart just enough to know that it only adds up what a summary holds."""

    def __init__(self, about: Summaries, text: str, source: "re.Pattern", literals: List[str]):
        self.about, self.literals = about, literals
        found = source.findall(text)
        if len(found) != 1 or len(re.findall(r"\bFROM\b", text, re.IGNORECASE)) != 1:
            raise _Unsure
        self.source, self.alias = source, found[0]
        self.dims: set = set()
        self.grain = 0  # 0: the date does not matter, 1: months, 2: days
        self.aliases = {a.lower() for a in re.findall(r"\bAS\s+\[([^\]]+)\]", text, re.IGNORECASE)} | {a.lower() for a in re.findall(r"\bAS\s+(\w+)", text, re.IGNORECASE)}
        measures = {m.lower() for m in about.about["measures"]}
        if self.aliases & set(about.columns) & measures:
            raise _Unsure  # ORDER BY [الكمية] may mean the column or its total
        self.measures = measures
        head = re.split(r"\bFROM\b", text, flags=re.IGNORECASE)[0]
        if not (_AGGREGATE.search(head) or re.match(r"\s*SELECT\s+DISTINCT\b", head, re.IGNORECASE) or re.search(r"\bGROUP\s+BY\b", text, re.IGNORECASE)):
            raise _Unsure  # a list of rows
        if any(_AGGREGATE.search(item) and not re.search(r"\bAS\s+\S+\s*$", item, re.IGNORECASE) for item in _items(head)):
            raise _Unsure  # its column would be named after the changed text
        self.text = self._aggregates(text)

    def over(self, summary: str) -> str:
        return self.source.sub(lambda m: f"FROM sums.{_bracket(summary)}" + (f" {m[1]}" if m[1] else ""), self.text)

    def _aggregates(self, text: str) -> str:
        out, outside, at = [], [], 0
        while m := _AGGREGATE.search(text, at):
            depth, end = 1, m.end()
            while depth and end < len(text):
                depth += {"(": 1, ")": -1}.get(text[end], 0)
                end += 1
            if depth:
                raise _Unsure
            out += [text[at:m.start()], self._aggregate(m[1].upper(), text[m.end():end - 1].strip())]
            outside.append(text[at:m.start()])
            at = end
        out.append(text[at:])
        self._names_only(" ".join([*outside, text[at:]]))
        return "".join(out)

    def _column(self, text: str) -> str:
        """The name of the column when the text is exactly one column."""
        m = re.fullmatch(r"(?:(\w+)\s*\.\s*)?(?:\[([^\]]+)\]|(\w+))", text.strip())
        name = (m[2] or m[3]).lower() if m else ""
        return name if name in self.about.columns and (not m[1] or m[1].lower() == self.alias.lower()) else ""

    def _ref(self, name: str) -> str:
        return (f"{self.alias}." if self.alias else "") + _bracket(name)

    def _aggregate(self, what: str, inner: str) -> str:
        real = lambda c: self.about.columns[c]  # noqa: E731
        if what == "COUNT" and inner in ("*", "1"):
            return f"COALESCE(SUM({self._ref(ROWS)}), 0)"
        case = re.fullmatch(r"CASE\s+WHEN\s+(.+?)\s+THEN\s+(\S+(?:\s*\.\s*\S+)?)\s+(?:ELSE\s+0\s+)?END", inner, re.IGNORECASE | re.DOTALL)
        if what == "SUM" and case and not re.search(r"\b(?:CASE|WHEN|THEN|ELSE)\b", case[1], re.IGNORECASE):
            self._names_only(case[1])
            column, zero = self._column(case[2]), " ELSE 0" if re.search(r"\bELSE\s+0\s+END$", inner, re.IGNORECASE) else ""
            if case[2] != "1" and column not in self.measures:
                raise _Unsure
            return f"SUM(CASE WHEN {case[1]} THEN {self._ref(ROWS if case[2] == '1' else real(column) + MARK)}{zero} END)"
        column = self._column(inner)
        if column in self.measures and what in ("SUM", "AVG", "COUNT"):
            total, count = f"SUM({self._ref(real(column) + MARK)})", f"SUM({self._ref(f'{real(column)}{MARK}{ROWS}')})"
            return {"SUM": total, "AVG": f"({total} * 1.0 / NULLIF({count}, 0))", "COUNT": f"COALESCE({count}, 0)"}[what]
        distinct = re.match(r"DISTINCT\s+(.+)$", inner, re.IGNORECASE | re.DOTALL)
        if what in ("MIN", "MAX") or (what == "COUNT" and distinct):
            self._names_only(distinct[1] if distinct else inner)
            return f"{what}({inner})"
        if what == "COUNT" and column:
            self._names_only(inner)
            return f"COALESCE(SUM(CASE WHEN {inner} IS NOT NULL THEN {self._ref(ROWS)} ELSE 0 END), 0)"
        raise _Unsure

    def _names_only(self, text: str) -> None:
        """Notes which names and dates are used. Anything else about the rows needs the table itself."""
        about = self.about.about
        text = self.source.sub(" ", text)
        text = re.sub(r"\bAS\s+(?:\[[^\]]+\]|\w+)", " ", text, flags=re.IGNORECASE)
        date = about["date"]
        if date:
            d = rf"(?:\w+\s*\.\s*)?(?:\[{re.escape(date)}\]|(?<![\w\[]){re.escape(date)}(?![\w\]]))"

            def grain(level: int) -> str:
                self.grain = max(self.grain, level)
                return " "

            def compared(m) -> str:
                value = self.literals[int(m[2])][1:-1]
                if not re.fullmatch(r"\d{4}-\d\d-\d\d", value) or (about["has_time"] and m[1] not in (">=", "<")):
                    raise _Unsure
                return grain(1 if value.endswith("-01") and m[1] in (">=", "<") else 2)

            text = re.sub(rf"\bsubstr\s*\(\s*{d}\s*,\s*1\s*,\s*(4|7|10)\s*\)", lambda m: grain(2 if m[1] == "10" else 1), text, flags=re.IGNORECASE)
            text = re.sub(rf"\bstrftime\s*\(\s*«(\d+)»\s*,\s*{d}\s*\)", lambda m: grain(
                2 if re.fullmatch(r"'(?:%[YmdwWj]|[-/ ])+'", self.literals[int(m[1])]) else self._stop()), text, flags=re.IGNORECASE)
            text = re.sub(rf"{d}\s+IS\s+(?:NOT\s+)?NULL", lambda m: grain(1), text, flags=re.IGNORECASE)
            text = re.sub(rf"{d}\s*(>=|<=|<>|!=|=|<|>)\s*«(\d+)»", compared, text)
            if re.search(d, text):
                if about["has_time"]:
                    raise _Unsure
                grain(2)
                text = re.sub(d, " ", text)
        for name in re.findall(r"\[([^\]]+)\]", text) + re.findall(r"(?<![\w«\[])[^\W\d]\w*", re.sub(r"\[[^\]]+\]", " ", text)):
            low = name.lower()
            if low in self.about.columns:
                if low in self.measures:
                    raise _Unsure
                self.dims.add(low)
            elif low in self.about.others:
                raise _Unsure

    @staticmethod
    def _stop() -> int:
        raise _Unsure


def _items(text: str) -> List[str]:
    """The text between the commas that are not inside parentheses."""
    out, depth, start = [], 0, 0
    for i, c in enumerate(text):
        depth += {"(": 1, ")": -1}.get(c, 0)
        if c == "," and not depth:
            out.append(text[start:i])
            start = i + 1
    return [*out, text[start:]]


def _bracket(name: str) -> str:
    return f"[{name}]"
