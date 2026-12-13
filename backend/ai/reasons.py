"""Why a number is what it is, as far as the data itself can say.

Every finding is calculated and tested against chance: the fall comes from fewer invoices or from smaller ones, from which
branch, item or customer, and whether the goods ran out; a state such as "cancelled" is more common in which group. When
nothing stands out, that is the finding. What happened outside the data (prices, a competitor, the weather) is never claimed.
"""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from math import sqrt
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.ai.metric_query import MetricQueryEngine
from backend.lexicon import is_any

MANY = {"branch": "الفروع", "category": "التصنيفات", "employee": "الموظفين", "product": "الأصناف"}
ONE = {"branch": "فرع", "category": "تصنيف", "employee": "موظف", "product": "صنف"}
STATES = {"حاله", "وضع", "status", "state", "outcome", "result"}
QUALITY = {"تقييم", "رضا", "rating", "score", "satisfaction", "علامه"}
CLEAR = 3.0  # how many standard errors a difference needs; dozens of groups are compared, so 2 would find patterns in noise
MIN_ROWS = 10


@dataclass
class Finding:
    code: str
    text: str
    bad: bool = False
    advice: List[str] = field(default_factory=list)  # what can be done about it, most useful first
    good: bool = False
    state: str = ""  # the stored value the finding is about, when only its meaning says whether more of it is bad
    if_good: List[str] = field(default_factory=list)  # the advice when that value is something good, such as "paid"


def _num(v: Any) -> float:
    return float(v or 0)


def _percent(new: float, old: float) -> str:
    return f"{abs(new - old) * 100 / old:,.0f}%" if old else ""


class Reasons:
    def __init__(self, metrics: Any, any_table: Any, hidden: Callable[[str], bool] = lambda name: False):
        self.metrics, self.any_table, self.hidden = metrics, any_table, hidden
        self.sqls: List[str] = []

    def find(self, answers: List[Dict[str, Any]], currency: str = "") -> List[Finding]:
        """The reasons behind the calculated answers. Empty when the data cannot say anything."""
        self.sqls = []
        self._currency = currency
        try:
            specs = [a["spec"] for a in answers]
            if any(s.get("table") for s in specs):
                return self._of_table(max((s for s in specs if s.get("table")), key=lambda s: (len(s["filters"]), s.get("agg") == "AVG")))
            about = {s["metric"] for s in specs}
            found = self._of_sales(specs) if about & {"revenue", "profit", "invoices", "avg_invoice", "units", "customers", "invoice_list", "discount"} else []
            return found or (self._of_stock() if about & {"stock", "stock_value", "stock_value_sale", "products", "unsold"} else [])
        except Exception as e:
            print(f"[StoreAI] reasons note: {type(e).__name__}: {e}")
            return []

    def _rows(self, db: Any, sql: str) -> List[Dict[str, Any]]:
        _, rows, error = db.execute_query(sql)
        if error:
            print(f"[StoreAI] reasons note: {error}")
            return []
        self.sqls.append(sql)
        return rows

    def _money(self, v: float) -> str:
        return MetricQueryEngine.format_value(round(v, 2), "money", self._currency)

    # -------------------------------------------------------------- a shop: what moved the sales
    def _of_sales(self, specs: List[Dict[str, Any]]) -> List[Finding]:
        src, last = self.metrics._load(), self.metrics.latest_date()
        sales = src.sales
        if not sales or not sales.get("date") or not last:
            return []
        pair = next((s for s in specs if len(s["periods"]) == 2 and s["periods"][0]["end"] == s["periods"][1]["start"]), None)
        if pair:
            (a, b), first = pair["periods"], self.metrics._min_date
            even = abs((a["end"] - a["start"]).days - (b["end"] - b["start"]).days) <= 3 and b["end"] <= last + timedelta(days=1) and (not first or a["start"] >= first)
            if not even:  # half a month against a whole one, or a year that was never recorded in full
                specs, pair = [{**pair, "periods": []}] + [s for s in specs if s is not pair], None
        # the branch or item every answer is about
        filters = dict(pair["filters"]) if pair else {k: v for k, v in specs[0]["filters"].items() if all(s["filters"].get(k) == v for s in specs)}
        self._branches = filters.get("branch") or []
        end = pair["periods"][1]["end"] if pair else last + timedelta(days=1)
        start = pair["periods"][1]["start"] if pair else end - timedelta(days=30)
        before = pair["periods"][0]["start"] if pair else start - (end - start)
        spec = {**specs[0], "filters": filters, "exclude": (pair or specs[0]).get("exclude") or {}, "periods": [], "threshold": None, "discounted": ""}
        days = (end - start).days
        length = f"{days} يوم" if days > 10 else f"{days} أيام"
        when = f"آخر {length}"
        if end <= last:
            when = "هالفترة"

        def split(name: str) -> List[Dict[str, Any]]:
            expr, alias = sales["fields"].get(name, ("", "")) if name else ("", "")
            items = alias in sales["item_aliases"] or any(sales["fields"][f][1] in sales["item_aliases"] for f in filters if f in sales["fields"])
            measures = sales["item_measures" if items else "sale_measures"]
            total, t_alias = measures["revenue"]
            inner, needed = total[4:-1], {alias, t_alias}
            where = self.metrics._where(sales, spec, {"start": before, "end": end}, needed)
            if where is None or not total.startswith("SUM("):
                return []
            d, key = sales["date"], sales["invoice"] or ""
            now, old = f"{d} >= '{start}'", f"{d} < '{start}'"
            count = (lambda c: f"COUNT(DISTINCT CASE WHEN {c} THEN {key} END)") if key else (lambda c: f"SUM(CASE WHEN {c} THEN 1 ELSE 0 END)")  # noqa: E731
            return self._rows(self.metrics.db, (
                f"SELECT {expr + ' AS name, ' if expr else ''}SUM(CASE WHEN {old} THEN {inner} ELSE 0 END) AS old, SUM(CASE WHEN {now} THEN {inner} ELSE 0 END) AS new, "
                f"{count(old)} AS n_old, {count(now)} AS n_new FROM {sales['base']}{self.metrics._joins(sales, needed)}{where}"
                + (f" GROUP BY {expr}" if expr else "")))

        whole = next(iter(split("")), None)
        if not whole or not _num(whole["old"]) or not _num(whole["new"]):
            return []
        old, new, n_old, n_new = (_num(whole[k]) for k in ("old", "new", "n_old", "n_new"))
        fell = new < old
        previous = "" if pair else f" وبالـ{length} اللي قبلها مباشرة كانت {self._money(old)}."
        out: List[Finding] = []
        usual = self._usual(sales, spec, start, days)
        if usual:
            mean, spread, n = usual
            if abs(new - mean) <= max(spread, mean * 0.05):
                out.append(Finding("normal", f"مبيعات {when} ({self._money(new)}) قريبة من المعتاد: متوسط كل {length} قبلها كان {self._money(mean)}.{previous}"
                                   + (f" يعني الفترة اللي قبلها كانت أعلى من العادي، وجزء من النزول رجوع للطبيعي." if fell and old > mean + spread else ""),
                                   advice=["لا تاخذ قرار كبير بسبب هالتغيّر لحاله، راقب الشهر الجاي"]))
            else:
                low = new < mean
                out.append(Finding("unusual", f"مبيعات {when} ({self._money(new)}) {'أقل' if low else 'أعلى'} من المعتاد بـ{_percent(new, mean)}: متوسط كل {length} قبلها كان {self._money(mean)}.{previous}", bad=low, good=not low))
        calm = bool(out) and out[0].code == "normal"
        fair = old * days / (start - before).days  # May has a day more than June
        if abs(new - fair) < fair * (0.1 if calm else 0.05):
            return out
        if n_old and n_new and sales.get("invoice") and not sales.get("daily"):
            a_old, a_new = old / n_old, new / n_new
            by_count, by_size = (n_new - n_old) * a_old, n_new * (a_new - a_old)
            same = by_count * by_size >= 0
            part = abs(by_count) / (abs(by_count) + abs(by_size)) if by_count or by_size else 0
            counts = f"عدد الفواتير {'نزل' if n_new < n_old else 'زاد'} من {n_old:,.0f} لـ{n_new:,.0f}"
            sizes = f"متوسط الفاتورة {'نزل' if a_new < a_old else 'زاد'} من {self._money(a_old)} لـ{self._money(a_new)}"
            fewer = "فواتير أقل" if fell else "فواتير أكثر"
            smaller = "فواتير أصغر" if fell else "فواتير أكبر"
            if same and 0.35 < part < 0.65:
                text = f"{'النزول' if fell else 'الزيادة'} من الجهتين: {counts}، و{sizes}."
            elif (by_count < 0) == fell and (part >= 0.5 or not same):
                text = f"السبب الأكبر {fewer}: {counts}" + (f"، بينما {sizes}." if not same else f" ({part * 100:.0f}% من {'النزول' if fell else 'الزيادة'}).")
            else:
                text = f"السبب الأكبر {smaller}: {sizes}" + (f"، بينما {counts}." if not same else ".")
            main_count = text.startswith("السبب الأكبر فواتير أقل") or text.startswith("النزول من الجهتين")
            out.append(Finding("count_or_size", text, bad=fell, good=not fell, advice=(
                ["رجّع حركة البيع: عرض قصير أو رسالة للزباين اللي ما اشتروا من شهر"] if fell and main_count else ["كبّر الفاتورة: عروض على قطعتين مع بعض أو إضافة مع كل قطعة غالية"] if fell else [])))
        gap = new - old
        for dim in ("branch", "employee", "category", "product"):
            if dim not in sales["fields"] or dim in filters:
                continue
            rows = [r for r in split(dim) if r["name"] is not None]
            if len(rows) < 2:
                continue
            found = self._mover(rows, dim, gap, fell)
            if found:
                out.append(found)
        if fell and "customer" in sales["fields"] and "customer" not in filters and not self.metrics._shared_names():
            gone = sorted((r for r in split("customer") if r["name"] is not None and not _num(r["n_new"]) and _num(r["old"]) >= max(-gap * 0.05, 1)), key=lambda r: -_num(r["old"]))
            if gone:
                lost = sum(_num(r["old"]) for r in gone)
                names = "، ".join(f"{r['name']} ({self._money(_num(r['old']))})" for r in gone[:3])
                one = len(gone) == 1
                out.append(Finding("customers", f"{'زبون كبير' if one else f'{len(gone)} زباين كبار' if len(gone) < 11 else f'{len(gone)} زبون كبير'} {'اشترى' if one else 'اشتروا'} بالفترة اللي قبلها وما {'اشترى' if one else 'اشتروا'} {when}: {names}. مجموعهم {self._money(lost)}.",
                                   bad=True, advice=[f"اتصل ب{' و'.join(str(r['name']) for r in gone[:2])} واسأل ليش ما رجعوا" if not one else f"اتصل ب{gone[0]['name']} واسأل ليش ما رجع"]))
        for f in out[1:] if calm else []:  # nothing to repair in a normal month
            f.advice, f.bad = [], False
        return out

    def _usual(self, sales: Dict[str, Any], spec: Dict[str, Any], start: date, days: int) -> Optional[Tuple[float, float, int]]:
        """Mean and spread of the same length of time before `start`, to know whether this period is out of the ordinary."""
        first, windows = self.metrics._min_date, []
        for i in range(1, 7):
            a, b = start - timedelta(days=days * i), start - timedelta(days=days * (i - 1))
            if not first or a < first:
                break
            items = any(sales["fields"][f][1] in sales["item_aliases"] for f in spec["filters"] if f in sales["fields"])
            total, alias = sales["item_measures" if items else "sale_measures"]["revenue"]
            needed = {alias}
            where = self.metrics._where(sales, spec, {"start": a, "end": b}, needed)
            if where is None:
                return None
            _, rows, error = self.metrics.db.execute_query(f"SELECT {total} AS v FROM {sales['base']}{self.metrics._joins(sales, needed)}{where}")
            if not error and rows:
                windows.append(_num(rows[0]["v"]))
        if len(windows) < 3:
            return None
        mean = sum(windows) / len(windows)
        return mean, sqrt(sum((w - mean) ** 2 for w in windows) / (len(windows) - 1)), len(windows)

    def _mover(self, rows: List[Dict[str, Any]], dim: str, gap: float, fell: bool) -> Optional[Finding]:
        """The branch, section or item behind the change, or that it is the same everywhere."""
        change = lambda r: _num(r["new"]) - _num(r["old"])  # noqa: E731
        ranked = sorted(rows, key=change, reverse=not fell)
        top = ranked[0]
        share = change(top) / gap if gap else 0
        many = len(rows) > 12
        if share < (0.08 if many else 0.3):
            return None
        against = [r for r in ranked if change(r) * gap < 0 and abs(change(r)) > abs(gap) * 0.1]
        show = lambda r: f"{self._name(r['name'], dim)} ({self._money(_num(r['old']))} ← {self._money(_num(r['new']))})".replace("←", "صار")  # noqa: E731
        verb = "النزول" if fell else "الزيادة"
        if many:
            picked = [r for r in ranked[:3] if change(r) / gap >= 0.05]
            text = f"أكثر {ONE[dim] if len(picked) == 1 else MANY[dim][2:]} {'نزل بيعها' if fell else 'زاد بيعها'}: {'، '.join(show(r) for r in picked)}."
            gone = self._ran_out([str(r["name"]) for r in picked]) if dim == "product" and fell else []
            if gone:
                return Finding("ran_out", f"{text} وممكن جزء من السبب نقص بضاعة: {'، '.join(f'{n} مخلّص ب{b}' if b else f'{n} مخلّص' for n, b in gone)}.", bad=True,
                               advice=[f"اطلب {gone[0][0]}" + (f" ل{gone[0][1]}" if gone[0][1] else "") + "، لأنه من أكثر الأصناف اللي نزل بيعها وهو مخلّص"])
            return Finding(dim, text, bad=fell, good=not fell, advice=[f"شوف سعر {picked[0]['name']} ومكان عرضه، لأنه أكثر صنف خسرت من بيعه"] if fell and dim == "product" else [])
        half = len([r for r in rows if change(r) * gap > 0])
        head = f"{self._name(top['name'], dim)} لحاله {'نزل' if fell else 'زاد'} {self._money(abs(change(top)))}" + (f" ({_percent(_num(top['new']), _num(top['old']))})" if _num(top["old"]) else "")
        if against:
            text = f"مش كل {MANY[dim]} مثل بعض: {head}، بينما {self._name(against[-1]['name'], dim)} {'زاد' if fell else 'نزل'} {self._money(abs(change(against[-1])))}."
        else:
            text = f"أكبر جزء من {verb} من {ONE[dim]} واحد: {head}." if half < len(rows) or share >= 0.5 else f"{verb} بكل {MANY[dim]}، وأكثر إشي: {head.replace(' لحاله', '')}."
        advice = {"branch": [f"ابدأ ب{self._name(top['name'], dim)}: اسأل المسؤول هناك شو تغيّر (دوام، موظفين، بضاعة، عروض)"], "employee": [f"احكي مع {top['name']} وشوف شو تغيّر عنده"],
                  "category": [f"راجع أسعار وعروض {top['name']} مقارنة بالسوق"]}.get(dim, [])
        return Finding(dim, text, bad=fell, good=not fell, advice=advice if fell else [])

    @staticmethod
    def _name(name: Any, dim: str) -> str:
        text = str(name)
        return text if dim != "branch" or re.match(r"فرع|branch", text, re.I) else f"فرع {text}"

    def _ran_out(self, names: List[str]) -> List[Tuple[str, str]]:
        """Which of these items have nothing left, and in which branch."""
        seen = {}
        for i in self.metrics.db.check_low_stock():
            if i["product_name"] in names and not _num(i["quantity"]) and (not self._branches or i["branch_name"] in self._branches):
                seen.setdefault(i["product_name"], self._name(i["branch_name"], "branch") if i.get("branch_name") not in (None, "", "-") else "")
        return list(seen.items())

    def _of_stock(self) -> List[Finding]:
        out, low = [], self.metrics.db.check_low_stock()
        if low:
            urgent = [i for i in low if i.get("urgency_level") in ("out", "critical")] or low
            names = "، ".join(f"{i['product_name']} ({i['quantity']})" for i in urgent[:3])
            out.append(Finding("low", f"{len(low)} بند وصل حد إعادة الطلب، وأولهم: {names}.", bad=True, advice=[f"اطلب {urgent[0]['product_name']} أول إشي"]))
        still = self.metrics.answer("الأصناف التي ما انباعت آخر 30 يوم", currency=self._currency)
        if still and still["rows"]:
            self.sqls.append(still["sql"])
            out.append(Finding("still", f"في بضاعة واقفة: {still['summary']}", bad=True, advice=["اعمل عرض على البضاعة الواقفة بدل ما تطلب منها كمان"]))
        return out

    # -------------------------------------------------------------- any other table
    def _of_table(self, spec: Dict[str, Any]) -> List[Finding]:
        engine = self.any_table
        table = next(t for t in engine.tables() if t.name == spec["table"])
        groups = [c for c in table.of("text") if 2 <= c.distinct <= 12 and not self.hidden(c.name) and c.name not in {k.lstrip("!?") for k in spec["filters"]}]
        measure = next((c for c in table.columns if c.name == spec.get("measure")), None)
        if measure is not None and (self.hidden(measure.name) or measure.kind != "number"):
            measure = None
        state = next(((k, v) for k, v in spec["filters"].items() if not k.startswith(("!", "?")) and len(v) == 1), None)
        out: List[Finding] = []
        if state:
            column = next((c for c in table.columns if c.name == state[0]), None)
            if column is not None and column.distinct <= 12:
                out += self._share_of_state(table, spec, column, state[1][0], groups)
        else:
            rate = measure if measure is not None and measure.rate else None
            rate = rate or next((c for c in table.of("number") if c.rate and c.has(QUALITY) and not self.hidden(c.name)), None)
            if rate is not None:
                out += self._differences(table, spec, rate, groups)
            states: List[Finding] = []
            for c in groups:  # an overall question should still hear that suites are cancelled more
                if c.has(STATES) or c.yes_no:
                    for value in list(dict.fromkeys(v for v, _ in c.values))[:6]:
                        states += [f for f in self._share_of_state(table, spec, c, value, [g for g in groups if g is not c], 4.0) if f.code == "state_group"]
            out += sorted(states, key=lambda f: "أكثر بشكل" not in f.text)[:1]  # "fewer confirmed" says the same as "more cancelled"
        out += self._over_time(table, spec, None if state else measure, groups)
        return out

    def _share_of_state(self, table, spec, column, value: str, groups, clear: float = CLEAR) -> List[Finding]:
        """Where a state such as "cancelled" is more common than elsewhere."""
        engine, q = self.any_table, self.any_table.q
        rest = {**spec, "filters": {k: v for k, v in spec["filters"].items() if k != column.name}}
        where, hit = engine._where(rest, None), f"SUM(CASE WHEN {q(column.name)} = {engine._literal(value)} THEN 1 ELSE 0 END)"
        whole = next(iter(self._rows(engine.db, f"SELECT COUNT(*) AS n, {hit} AS k FROM {q(table.name)} WHERE {where}")), None)
        if not whole or not _num(whole["n"]) or not 0 < _num(whole["k"]) < _num(whole["n"]):
            return []
        n, k = _num(whole["n"]), _num(whole["k"])
        p = k / n
        out = [Finding("share", f"{self._said(column, value)} نسبتها {p * 100:.0f}% ({k:,.0f} من {n:,.0f}).", state=self._said(column, value))]
        best = None
        for c in groups:
            for r in self._rows(engine.db, f"SELECT {q(c.name)} AS name, COUNT(*) AS n, {hit} AS k FROM {q(table.name)} WHERE {where} AND {q(c.name)} IS NOT NULL GROUP BY {q(c.name)}"):
                m, j = _num(r["n"]), _num(r["k"])
                if m < MIN_ROWS or n - m < MIN_ROWS:
                    continue
                other = (k - j) / (n - m)
                z = (j / m - other) / sqrt(p * (1 - p) * (1 / m + 1 / (n - m)))
                if abs(z) >= clear and (best is None or abs(z) > abs(best[0])):
                    best = (z, c, r["name"], j / m, other)
        numbers = self._number_gap(table, spec, rest, column, value)
        value = self._said(column, value)
        if best:
            z, c, name, here, other = best
            more, learn = z > 0, f"شوف شو المختلف ب«{c.label} {name}» وطبّقه على الباقي"
            out.append(Finding("state_group", f"{value} {'أكثر' if more else 'أقل'} بشكل واضح مع {c.label} {name}: {here * 100:.0f}% مقابل {other * 100:.0f}% عند الباقي.", state=value,
                               advice=[f"ابدأ ب«{c.label} {name}»، لأن {value} أكثر عندها" if more else learn], if_good=[learn if more else f"ابدأ ب«{c.label} {name}»، لأن {value} أقل عندها"]))
        if numbers:
            out.append(numbers)
        if not best and not numbers and groups:
            out.append(Finding("no_group", f"ما في سبب واضح بالبيانات: نسبة {value} متقاربة بكل {'، '.join(c.label for c in groups[:3])}.",
                               state=value, advice=[f"سجّل سبب {value} بعمود لحاله، هيك بنعرف السبب الحقيقي"]))
        return out

    @staticmethod
    def _said(column: Any, value: str) -> str:
        """"No" alone says nothing: "محلولة: لا"."""
        word = next((k for k, v in column.yes_no.items() if v == value), "") or {"yes": "yes", "no": "no", "نعم": "yes", "لا": "no"}.get(str(value).lower(), "")
        return f"\"{column.label}: {'نعم' if word == 'yes' else 'لا'}\"" if word else value

    def _number_gap(self, table, spec, rest, column, value: str) -> Optional[Finding]:
        """"The cancelled ones were booked 40 days ahead, the others 12"."""
        engine, q = self.any_table, self.any_table.q
        best = None
        for c in table.of("number")[:6]:
            if self.hidden(c.name):
                continue
            x = f"1.0 * {q(c.name)}"
            rows = self._rows(engine.db, f"SELECT CASE WHEN {q(column.name)} = {engine._literal(value)} THEN 1 ELSE 0 END AS hit, COUNT(*) AS n, AVG({x}) AS m, AVG({x} * {x}) AS s "
                                         f"FROM {q(table.name)} WHERE {engine._where(rest, None)} AND {q(c.name)} IS NOT NULL GROUP BY CASE WHEN {q(column.name)} = {engine._literal(value)} THEN 1 ELSE 0 END")
            both = {int(r["hit"]): r for r in rows}
            z = self._apart(both.get(1), both.get(0))
            if abs(z) >= CLEAR and (best is None or abs(z) > abs(best[0])):
                best = (z, c, _num(both[1]["m"]), _num(both[0]["m"]))
        if not best or not best[2]:  # an amount of zero is what cancelling does, not why it happened
            return None
        z, c, here, other = best
        value = self._said(column, value)
        return Finding("state_number", f"متوسط {c.label} مع {value} {'أعلى' if z > 0 else 'أقل'}: {here:,.1f} مقابل {other:,.1f} عند الباقي.", state=value, advice=[f"انتبه للحالات اللي {c.label} فيها {'عالي' if z > 0 else 'قليل'}، لأن {value} معها أكثر"])

    @staticmethod
    def _apart(a: Optional[Dict[str, Any]], b: Optional[Dict[str, Any]]) -> float:
        """Difference of two means in standard errors."""
        if not a or not b or min(_num(a["n"]), _num(b["n"])) < MIN_ROWS:
            return 0.0
        error = sum(max(_num(r["s"]) - _num(r["m"]) ** 2, 0) / _num(r["n"]) for r in (a, b))
        return (_num(a["m"]) - _num(b["m"])) / sqrt(error) if error > 0 else 0.0

    def _differences(self, table, spec, rate, groups) -> List[Finding]:
        """Which group pulls an average such as the rating down."""
        engine, q = self.any_table, self.any_table.q
        x, where, best = f"1.0 * {q(rate.name)}", engine._where(spec, None), None
        for c in groups:
            rows = [r for r in self._rows(engine.db, f"SELECT {q(c.name)} AS name, COUNT(*) AS n, AVG({x}) AS m, AVG({x} * {x}) AS s FROM {q(table.name)} WHERE {where} "
                                                     f"AND {q(rate.name)} IS NOT NULL AND {q(c.name)} IS NOT NULL GROUP BY {q(c.name)}") if _num(r["n"]) >= MIN_ROWS]
            for r in rows if len(rows) > 1 else []:
                others = [o for o in rows if o is not r]
                n = sum(_num(o["n"]) for o in others)
                rest = {"n": n, "m": sum(_num(o["m"]) * _num(o["n"]) for o in others) / n, "s": sum(_num(o["s"]) * _num(o["n"]) for o in others) / n}
                z = self._apart(r, rest)
                if abs(z) >= CLEAR and (best is None or abs(z) > abs(best[0])):
                    best = (z, c, r["name"], _num(r["m"]), rest["m"])
        if not best:
            return [Finding("no_group", f"{rate.label} متقارب بكل {'، '.join(c.label for c in groups[:3])}، فما في جهة واحدة هي السبب.")] if groups else []
        z, c, name, here, other = best
        if not rate.has(QUALITY):  # a high price is not a good or a bad thing by itself
            return [Finding("rate_group", f"أوضح فرق بـ{rate.label} عند {c.label} {name}: متوسط {here:,.1f} مقابل {other:,.1f} عند الباقي.")]
        return [Finding("rate_group", f"أوضح فرق بـ{rate.label} عند {c.label} {name}: متوسط {here:,.1f} مقابل {other:,.1f} عند الباقي.", bad=z < 0, good=z > 0,
                        advice=[f"ابدأ ب«{c.label} {name}»، لأنه أكثر إشي بينزّل {rate.label}" if z < 0 else f"شوف شو المختلف ب«{c.label} {name}» وطبّقه على الباقي"])]

    def _over_time(self, table, spec, measure, groups) -> List[Finding]:
        """The last month against the one before, and what moved."""
        engine, q = self.any_table, self.any_table.q
        when = next((c for c in table.of("date") if c.name == spec.get("date")), None) or next(iter(table.of("date")), None)
        if when is None:
            return []
        base = {**spec, "date": when.name}
        where = engine._where(base, None)
        d = engine._date_start(q(when.name), 10)
        top = next(iter(self._rows(engine.db, f"SELECT MAX({d}) AS mx, MIN({d}) AS mn FROM {q(table.name)} WHERE {where} AND {d} <= '{date.today()}'")), None)
        try:
            last, first = date.fromisoformat(str(top["mx"])[:10]), date.fromisoformat(str(top["mn"])[:10])
        except (TypeError, ValueError):
            return []
        for days in (30, 90):
            end, start = last + timedelta(days=1), last + timedelta(days=1 - days)
            before = start - timedelta(days=days)
            if before < first:
                return []
            count = f"SUM(CASE WHEN {d} >= '{start}' THEN 1 ELSE 0 END) AS new, SUM(CASE WHEN {d} < '{start}' THEN 1 ELSE 0 END) AS old"
            tail = f"FROM {q(table.name)} WHERE {where} AND {d} >= '{before}' AND {d} < '{end}'"
            whole = next(iter(self._rows(engine.db, f"SELECT {count} {tail}")), None)
            old, new = _num((whole or {}).get("old")), _num((whole or {}).get("new"))
            if old + new >= 20:
                break
        else:
            return []
        key = next((k for k in spec["filters"] if not k.startswith(("!", "?"))), "") if len(spec["filters"]) == 1 else ""
        what = self._said(next(c for c in table.columns if c.name == key), spec["filters"][key][0]) if key else ""
        what = f"عدد {table.title}" + (f" ({what})" if what else "")
        z = (new - old) / sqrt(new + old)
        if abs(z) < 2 or not old:
            return [Finding("steady", f"{what} بآخر {days} يوم {new:,.0f}، وبالـ{days} يوم اللي قبلها {old:,.0f}: الفرق صغير وممكن يكون عادي.")]
        fell = new < old
        out = [Finding("moved", f"{what} {'نزل' if fell else 'زاد'} {_percent(new, old)}: من {old:,.0f} لـ{new:,.0f} بآخر {days} يوم مقارنة بالـ{days} يوم اللي قبلها.",)]
        best = None
        for c in groups:
            rows = self._rows(engine.db, f"SELECT {q(c.name)} AS name, {count} {tail} AND {q(c.name)} IS NOT NULL GROUP BY {q(c.name)}")
            for r in rows if len(rows) > 1 else []:
                a, b = _num(r["old"]), _num(r["new"])
                # more than its usual part of the change
                expected = a * new / old
                gap = (b - expected) / sqrt(max(expected, 1) * (1 + new / old))
                if (b - a) * (new - old) > 0 and (b - expected) * (new - old) > 0 and abs(gap) >= 2.5 and (best is None or abs(gap) > best[0]):
                    best = (abs(gap), c, r["name"], a, b)
        if best:
            _, c, name, a, b = best
            out.append(Finding("mover", f"أكثر إشي {'نزل' if fell else 'زاد'} هو {c.label} {name}: من {a:,.0f} لـ{b:,.0f}.",
                               advice=[f"شوف شو تغيّر مع {c.label} {name} بهالفترة"]))
        elif groups:
            out.append(Finding("everywhere", f"{'النزول' if fell else 'الزيادة'} موزّع على الكل، مش من {groups[0].label} واحد."))
        return out
