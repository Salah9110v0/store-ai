"""The model as the analyst: it understands the question and decides what has to be calculated.

It writes no SQL, no numbers and no answer text. `plan` turns a free question into simple ones, the engines compute them,
and `fact_of` says each result in one sentence. Letting the model word the answer was tried with Qwen3-4B on 13 open
questions: the numbers were copied correctly, but their meaning was not ("149 customers are unhappy" for unresolved calls).
"""
import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.ai.opinion import as_cards, judge
from backend.ai.reasons import Reasons
from backend.ai.table_query import TableQueryEngine, plain_measure
from backend.lexicon import is_any, similarity, word_list

_PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "about_data": {"type": "boolean"},
        "questions": {"type": "array", "items": {"type": "string", "maxLength": 90}, "minItems": 0, "maxItems": 4},
    },
    "required": ["about_data", "questions"],
}


NOT_ADDED = {"طابق", "سنه", "عمر", "رقم"}  # numbers whose total means nothing


STAFF = {"موظف", "فريق", "staff", "team", "employee"}
WORKERS = {"موظف", "وكيل", "فني", "مبرمج", "سائق", "معلم", "طبيب", "مدرب", "مندوب", "بائع", "محاسب", "ممرض", "كاشير", "agent", "rep", "technician"}
_OUTSIDE = re.compile(r"(?<!\w)(?:ال)?(?:طقس|كاس العالم|كأس العالم|مباراه|مباراة|نكته|نكتة|رئيس الوزراء|weather|joke|football|news)(?!\w)", re.I)


class Analyst:
    def __init__(self, ask_model: Callable[..., Optional[str]], metrics: Any, any_table: Any, hidden: Callable[[str], bool] = lambda name: False):
        self._ask, self.metrics, self.any_table = ask_model, metrics, any_table
        self.reasons = Reasons(metrics, any_table, hidden)

    @staticmethod
    def subject(question: str, history: List[Dict[str, Any]]) -> str:
        """"ليش؟" alone is about the question before it."""
        return history[-1]["user"] if history and asks_why(question) and len(word_list(_WHY.sub(" ", question))) == 0 else question

    # -------------------------------------------------------------- what can be calculated
    def catalog(self) -> str:
        """What this data can be asked, in a few lines the model can copy from."""
        out: List[str] = []
        shop = not self.any_table.covers_everything()
        if shop:
            out += self._shop_lines()
        for table in sorted(self.any_table.tables(), key=lambda t: -t.rows)[:7]:
            name, lines = table.title, []
            numbers = [c for c in table.of("number") if not c.has(NOT_ADDED)][:5]
            groups = [c for c in table.of("text") if 2 <= c.distinct <= 60][:6]
            for c in numbers:
                lines.append(f"{'متوسط' if c.rate else 'مجموع'} {plain_measure(c.label)}")
            lines.append(f"عدد {name}")
            parts = [f"{c.label} ({'، '.join(v for v in dict.fromkeys(v for v, _ in c.values) if v)[:70]})" if 2 <= c.distinct <= 8 and c.values else c.label for c in groups]
            parts += ["الشهر"] if table.of("date") else []
            out.append(f"- جدول {name}: {'، '.join(lines)}." + (f" التقسيم بكلمة حسب: {'، '.join(parts)}" if parts else ""))
        return "\n".join(out)

    def _shop_lines(self) -> List[str]:
        try:
            src = self.metrics._load()
        except Exception:
            return []
        sales, stock, fields = src.sales, src.stock, set((src.sales or {}).get("fields", {}))
        names = {"branch": "فرع", "dept": "قسم", "category": "تصنيف", "product": "صنف", "customer": "زبون", "brand": "ماركة", "payment": "طريقة دفع", "employee": "موظف"}
        groups = [names[f] for f in names if f in fields]
        out = []
        if sales:
            words = ["مبيعات", "عدد الفواتير", "متوسط قيمة الفاتورة"] + (["ارباح", "هامش الربح"] if "profit" in sales.get("measures", {}) else [])
            words += ["خصومات"] if "discount" in sales.get("measures", {}) else []
            out.append(f"- المبيعات: {'، '.join(words)}. التقسيم: {'، '.join('كل ' + g for g in groups + ['شهر'])}")
            out.append("- الفترات: هذا الشهر، الشهر الماضي، آخر 7 أيام، آخر 30 يوم، هذه السنة")
            out.append("- أسئلة جاهزة تعمل: ليش نزلت المبيعات آخر 30 يوم؟ (مقارنة مع الـ30 يوم السابقة) | أكثر 5 أصناف مبيعاً آخر 30 يوم | أقل 5 أصناف مبيعاً | أفضل 5 زباين | أعلى فاتورة")
        if "stock" in (stock or {}).get("measures", {}):
            out.append("- المخزون: قيمة المخزون | المخزون حسب القسم | الأصناف اللي ما انباعت آخر 30 يوم")
        return out

    def _examples_with_values(self) -> List[str]:
        table = max(self.any_table.tables(), key=lambda t: t.rows, default=None)
        split = next((c for c in table.of("text") if 2 <= c.distinct <= 8 and c.values), None) if table else None
        return [f"عدد {table.title} {split.values[0][0]}"] + ([f"عدد {table.title} {split.values[0][0]} حسب الشهر"] if table.of("date") else []) if split else []

    def _hint(self, question: str) -> str:
        """"الموظفين" are the agents of a call center and the technicians of a workshop."""
        if not any(is_any(w, STAFF) for w in word_list(question)):
            return ""
        for table in sorted(self.any_table.tables(), key=lambda t: -t.rows):
            who = next((c for c in table.of("text") if c.distinct > 1 and c.has(WORKERS)), None)
            if who:
                return f'\nThe employees are in the column "{who.label}", so use "حسب {who.label}".'
        return ""

    # -------------------------------------------------------------- deciding what to calculate
    def plan(self, question: str, before: str = "") -> Optional[List[str]]:
        """Simple questions that together answer this one. None when the model is not there, [] when it is not about the data."""
        if _OUTSIDE.search(question):
            return []
        examples = [q for q in (self.metrics.example_questions() or self.any_table.example_questions()) if "جرد" not in q and "تنصح" not in q][:4]
        examples += self._examples_with_values()
        raw = self._ask([
            {"role": "system", "content": "You plan calculations for a business data assistant. Reply with JSON only."},
            {"role": "user", "content": f"""A calculator can answer only short Arabic questions built from this list:
{self.catalog()}
Examples it understands: {' | '.join(examples)}

{f'Previous question: {before}' if before else ''}
Manager's question: "{question}"{self._hint(question)}

Write 2 to 4 short Arabic questions for the calculator whose results together answer the manager's question.
Rules:
- Use only the words of the list above, in the same short style. One measure in each question.
- Keep every name, date and condition of the manager's question. Never add a name or condition of your own.
- When the question is about one state or kind (such as cancelled, late, paid), put that stored value after the thing counted, exactly as it is written in the brackets.
- For a general question ("how is it going") choose the main total, a comparison over time, and the best and worst group.
- about_data is true for every question about the business, its results, people, goods or problems, even a vague one such as "how is it going?" or "anything I should watch?". It is false only for something outside the business, such as the weather, sport, news or jokes; then questions is []."""},
        ], 220, _PLAN_SCHEMA)
        if raw is None:
            return None
        try:
            data = json.loads(raw)
            return [q.strip() for text in dict.fromkeys(data["questions"]) for q in text.split("|")[:1] if q.strip()][:4] if data.get("about_data") else []
        except (ValueError, KeyError, TypeError):
            return []

    def answer(self, question: str, before: str = "", currency: str = "", exact: bool = True) -> Optional[Dict[str, Any]]:
        answers = self.calculate(self.plan(question, before) or [], question, currency)
        if not answers:
            return None
        facts = sorted((fact_of(a, currency, self._last_day(a)) for a in answers), key=lambda f: "التغيّر" not in f[0])
        cards, sql = self.explain(question, answers, currency) if exact else ([], [])  # no opinion on numbers that only come close
        return {"facts": facts, "cards": cards, "sql": ";\n\n".join([a["sql"] for a in answers] + sql), "spec": answers[0]["spec"]}

    def explain(self, question: str, answers: List[Dict[str, Any]], currency: str = "") -> Tuple[List[Dict[str, str]], List[str]]:
        """The AI's opinion, the reasons and the advice for calculated answers, with the SQL the reasons came from."""
        findings = self.reasons.find(answers, currency)
        return (as_cards(judge(self._ask, question, findings), findings), list(self.reasons.sqls)) if findings else ([], [])

    def _last_day(self, answer: Dict[str, Any]) -> str:
        name, column = answer["spec"].get("table"), answer["spec"].get("date")
        if not name:
            return str(self.metrics.latest_date() or "")
        column = column or next((c.name for t in self.any_table.tables() if t.name == name for c in t.of("date")), None)
        _, rows, error = self.any_table.db.execute_query(f"SELECT MAX({self.any_table.q(column)}) AS d FROM {self.any_table.q(name)}") if column else ([], [], "no date")
        return "" if error or not rows else str(rows[0]["d"] or "")[:10]

    def _unasked(self, asked: str, answer: Dict[str, Any]) -> List[str]:
        """Names the model added to the planned question that the manager never mentioned."""
        table = next((t for t in self.any_table.tables() if t.name == answer["spec"].get("table")), None)
        if table is None:
            return []
        words = word_list(asked)
        return [v for key, values in answer["spec"]["filters"].items() if not key.startswith("?") for v in values
                if not TableQueryEngine._was_asked(words, [c for c in table.columns if c.name == key.lstrip("!")], str(v))]

    def _left_out(self, asked: str, answer: Dict[str, Any]) -> str:
        """The state the manager asked about ("الإلغاءات" is Cancelled) when the planned question counts everything."""
        spec = answer["spec"]
        table = next((t for t in self.any_table.tables() if t.name == spec.get("table")), None)
        for c in table.of("text") if table else []:
            if c.distinct > 12 or c.name in spec["groups"] or any(k.lstrip("!?") == c.name for k in spec["filters"]):
                continue
            for value in dict.fromkeys(v for v, _ in c.values):
                if any(similarity(w, t) >= 0.85 for t in word_list(value) for w in word_list(asked) if len(w) > 3 and not table.row_noun(w) >= 0.6):
                    return value
        return ""

    def calculate(self, questions: List[str], asked: str, currency: str = "") -> List[Dict[str, Any]]:
        """The engines' answers to the planned questions, each one once."""
        shop, out, seen = not self.any_table.covers_everything(), [], set()
        for question in questions:
            for text in dict.fromkeys((question, *simpler(question))):
                answer = (self.metrics.answer(text, currency=currency) if shop else None) or self.any_table.answer(text, None, currency)
                if answer and re.search("غير مكتملة|فهي مش كاملة", answer["summary"]) and len(answer["spec"]["periods"]) == 2:
                    # half a month against a whole one always looks like a fall
                    answer = self.metrics.answer("ليش نزلت المبيعات آخر 30 يوم؟", currency=currency) or answer
                if answer and (extra := self._unasked(asked, answer)):
                    for name in extra:
                        text = text.replace(name, " ")
                    answer = self.any_table.answer(text, None, currency)
                    answer = None if answer and self._unasked(asked, answer) else answer
                if answer and (value := self._left_out(asked, answer)):
                    head, by, rest = text.partition(" حسب ")
                    answer = self.any_table.answer(f"{head} {value}{by}{rest}", None, currency) or answer
                if answer:
                    rows = "|".join(sorted(str(list(r.values())) for r in answer["rows"]))  # "best 5 branches" and "worst 5 branches" of four branches
                    if not {answer["sql"], rows} & seen and not answer["empty"]:
                        seen |= {answer["sql"], rows}
                        out.append(answer)
                    break
        open_to_all = [a for a in out if not any(self.reasons.hidden(alias) or self.reasons.hidden(label) for alias, label, _ in a["columns"])]
        return open_to_all or out  # with the PIN on, the profit is left out instead of hiding the whole answer


def simpler(question: str) -> List[str]:
    """The same question without the period or second grouping the engines may not combine."""
    one = re.sub(r"\s*(?:حسب|في|خلال|ل)?\s*(?:كل شهر|هذا الشهر|هالشهر|الشهر الماضي|هذه السنة)(?:\s*(?:،|و|او|أو|مع|ب)\s*(?:كل شهر|هذا الشهر|الشهر الماضي|الشهر))*\s*$", "", question).strip()
    out = [f"{one} حسب الشهر"] if one != question and "حسب" not in one else [one]
    if question.count("حسب") > 1:
        out.append("حسب".join(question.split("حسب")[:2]).strip())
    return [q for q in out if q and q != question]


def fact_of(answer: Dict[str, Any], currency: str = "", last_day: str = "") -> Tuple[str, str]:
    """A computed answer as a heading and one short sentence."""
    from backend.ai.metric_query import MetricQueryEngine

    show = lambda v, kind: MetricQueryEngine.format_value(v, kind, currency)  # noqa: E731
    rows, columns, spec = answer["rows"], answer["columns"], answer["spec"]
    spoken = lambda v: MetricQueryEngine._spoken(v, str(spec.get("dim") or ""))  # noqa: E731
    dates = re.compile(r" ?\(من \d{4}-\S+ إلى \d{4}-[\d-]+\)")
    summary = dates.sub("", answer["summary"])
    heading = re.sub(r"^العدد \((.*?)\)", r"عدد \1", dates.sub("", answer["title"]).replace(" | ", " - "))  # with its conditions, or "cancelled only" would be lost
    periods = spec.get("periods") or []
    if len(periods) == 2:
        kinds = {a: k for a, _, k in columns}
        if "الفترة_الحالية" in kinds:
            old, new = (sum(float(r[c] or 0) for r in rows) for c in ("الفترة_السابقة", "الفترة_الحالية"))
            name, kind, label = columns[0][0], "money", "المبيعات"
        else:
            main = answer["main"]
            old, new, kind = float(rows[0][main] or 0), float(rows[1][main] or 0), kinds[main]
            name, label = "", next(text for a, text, _ in columns if a == main)
        after = periods[1]["label"].split(" (")[0]
        change = f" {abs(new - old) * 100 / old:,.1f}%" if old else ""
        before = "بالفترة اللي قبلها" if name else f"ب{periods[0]['label'].split(' (')[0]}"
        text = f"{label} {'نزلت' if new < old else 'طلعت'}{change}: كانت {show(round(old, 2), kind)} {before}، وصارت {show(round(new, 2), kind)} ب{after}."
        if name and len(rows) > 1 and new != old:
            worst = min(rows, key=lambda r: r["الفرق"]) if new < old else max(rows, key=lambda r: r["الفرق"])
            text += f" أكبر {'نزول' if new < old else 'زيادة'} كان من {spoken(worst[name])}: {show(abs(worst['الفرق']), kind)}."
        note = re.search(r"انتبه: .*?(?:\.|$)", answer["summary"])
        return "📉 التغيّر" if new < old else "📈 التغيّر", text + (f" {note[0]}" if note else "")
    main = answer.get("main")
    kind = next((k for a, _, k in columns if a == main), "text")
    grouped = len(rows) > 1 and main and columns[0][0] != main and kind != "text" and spec.get("kind") != "rows"
    if not grouped:
        return heading, summary
    name, label = columns[0][0], next(text for a, text, _ in columns if a == main)
    ranked = sorted((r for r in rows if r.get(main) is not None), key=lambda r: -float(r[main]))
    pair = lambda r: f"{spoken(r[name])} ({show(r[main], kind)})"  # noqa: E731
    if re.fullmatch(r"\d{4}-\d{2}", str(ranked[0][name])):
        months = sorted(ranked, key=lambda r: str(r[name]))
        if len(months) > 2 and last_day[:7] == months[-1][name] and last_day[8:10] < "28":
            months = months[:-1]  # the running month is not over yet
        best = max(months, key=lambda r: float(r[main]))
        text = f"أعلى شهر {pair(best)}، وآخر شهر مكتمل {pair(months[-1])}، واللي قبله {pair(months[-2])}." if len(months) > 1 else summary
        return heading, text
    if spec.get("top_n") or spec.get("ranked"):
        shown = ranked[::-1] if spec.get("low") or spec.get("down") is False else ranked
        text = f"{'الأقل' if spec.get('low') or spec.get('down') is False else 'الأعلى'}: {'، '.join(pair(r) for r in shown[:5])}."
    elif len(ranked) <= 5:
        text = f"{'، '.join(pair(r) for r in ranked)}."
    else:
        text = f"الأعلى {'، '.join(pair(r) for r in ranked[:3])}، والأقل {pair(ranked[-1])}."
    if len(rows) < 200 and not spec.get("top_n") and kind != "text" and label.startswith(("عدد", "العدد", "مجموع", "صافي", "إجمالي")) and "بدون تكرار" not in label:
        whole = sum(float(r[main]) for r in ranked)
        text = text[:-1] + f". المجموع {show(round(whole, 2) if kind == 'money' else int(whole) if whole == int(whole) else round(whole, 2), kind)}."
    return heading, text


_OPEN = re.compile(r"(?<!\w)(?:كيف|شو (?:رايك|رأيك|وضع|اخبار|أخبار|صار)|وضع|اداء|أداء|حلل|حللي|تحليل|قيم|قيملي|تقييم ل|مشكل\w*|[اأ]نتبه|مهمين|ملخص|لخص\w*|احكيلي عن|حكيلي عن|خبرني عن|وين)(?!\w)"
                   r"|\b(?:how (?:is|are|was|were|did|do)|what do you think|analy[sz]e|summar\w+|performance|overview|any (?:problems?|issues?)|tell me about)\b", re.I)


_WHY = re.compile(r"(?<!\w)(?:ليش|ليه|لماذا|لشو|شو (?:ال)?سبب|ما (?:ال)?سبب|اسباب|أسباب)(?!\w)|\b(?:why|reasons?)\b", re.I)


def asks_why(question: str) -> bool:
    return bool(_WHY.search(question))


def asks_opinion(question: str) -> bool:
    """"كيف وضع المخزون؟" wants a judgement, "كشف المخزون" the list."""
    return bool(re.search(r"(?<!\w)(?:كيف|رايك|رأيك|وضع|قيم|مشكل\w*)(?!\w)|\b(?:how is|what do you think)\b", question, re.I))


def is_open(question: str) -> bool:
    """A question without one right number: "كيف وضع المبيعات؟"."""
    return asks_why(question) or bool(_OPEN.search(question)) and not re.search(r"(?<!\w)(?:كم|قديش|عدد|how many|how much)(?!\w)", question, re.I)
