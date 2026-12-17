"""
The questions a shop owner asks every day, answered as advice from the shop's own numbers:
what to order, a forecast of next month, where money is lost, how much to discount slow stock,
and a summary of the day. Every number comes from the connected data; an estimate says it is one.
"""
import calendar
import math
import re
import statistics
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.arabic_text import normalize_arabic

Advice = Dict[str, Any]

# On normalized Arabic (أ إ آ → ا, ة → ه, ى → ي)
_REORDER = re.compile(r"\b(?:اطلب|نطلب|اوصي|نوصي)\b|\b(?:لازم|بدي|بلزم|محتاج|احتاج|نحتاج|بدنا|لازمني) (?:اشتري|نشتري|اجيب|نجيب|اعبي|نعبي)\b"
                      r"|\b(?:قائمه|قايمه|طلبيه|طلبيات|فاتوره) (?:ال)?(?:شراء|طلب|مشتريات|موردين|المورد)\b|\bشو (?:ناقصني|ناقصنا|الناقص|خالص)\b"
                      r"|\bwhat (?:should|do) (?:i|we) (?:order|buy|reorder|restock)\b|\b(?:purchase|reorder) (?:list|order)\b", re.I)
_FORECAST = re.compile(r"\b(?:توقع|متوقع|توقعات|بتوقع|تتوقع|توقعلي|تنبا|تنبؤ|forecast|predict\w*|projection)\b"
                       r"|\bكم (?:رح|راح|بدي|بدنا|ح) (?:ابيع|نبيع|نعمل|اعمل|نجيب)\b|\bhow much will (?:i|we) sell\b", re.I)
_NEXT = re.compile(r"\b(?:الجاي|الياي|القادم|المقبل|الجايه|القادمه|next|coming)\b", re.I)
_LEAKS = re.compile(r"\b(?:بخسر|نخسر|عم بخسر|خسران|خسرانين|بتخسرني|يخسرني|هدر|ضايعه|ضايعات|مجمد|مجمده|مجمدات|نازف|بتنزف)\b"
                    r"|\bوين (?:راحت|بتروح|عم تروح) (?:المصاري|الفلوس|المصريات)\b|\blosing money\b|\bwhere (?:am i|are we|is my money) losing\b|\bfrozen (?:money|capital|stock)\b", re.I)
_CLEARANCE = re.compile(r"\b(?:خصم|خصومات|تخفيض|تنزيلات|تصفيه|عرض|عروض|اصرف|نصرف|اصرفه|اتخلص)\b.*\b(?:راكد|راكده|الراكد|الراكده|مكدس|مكدسه|بايت|بايته|ما بتنباع|ما بينباع|ما انباعت|ما انباع|قديم|القديمه)\b"
                        r"|\b(?:راكد|الراكد|الراكده|مكدس|ما بتنباع)\b.*\b(?:خصم|تخفيض|عرض|اصرف|نصرف|تصفيه)\b"
                        r"|\b(?:discount|clearance|markdown)\b.*\b(?:slow|dead|old|stale|not selling)\b", re.I)
_BRIEF = re.compile(r"\b(?:ملخص|موجز|خلاصه|تقرير|ملخصي)\s+(?:ال)?(?:يوم|يومي|امبارح|مبارح|الصبح|الصباح|اليوم)\b"
                    r"|\bشو (?:صار|الاخبار|الوضع|في جديد) (?:اليوم|امبارح|مبارح)\b|\bكيف (?:الوضع|الشغل|المبيعات|كان) (?:اليوم|امبارح|مبارح)\b"
                    r"|\b(?:daily|today'?s|morning) (?:summary|brief|report)\b|\bhow (?:was|is) (?:today|yesterday)\b", re.I)


# Words of a discount question that name no item
_GENERIC = {normalize_arabic(w) for w in """خصم خصوم تخفيض تنزيل تصفيه عرض عروض راكد راكده مكدس بايت قديم قديمه قديش كيف لازم اعمل نعمل اسوي
    بضاعه اصناف صنف منتج منتجات مخزون الي اللي على عشان حتى اصرف نصرف اتخلص بتنباع بينباع انباعت انباع discount clearance slow dead stock items""".split()}


# Broken plurals of shop goods, to their singular as item names use it
_SINGULAR = {normalize_arabic(p): normalize_arabic(s) for p, s in (
    ("فسات", "فستان"), ("قمص", "قميص"), ("بناطيل", "بنطلون"), ("احذيه", "حذاء"), ("جواكيت", "جاكيت"), ("بلايز", "بلوز"), ("كنز", "كنزه"),
    ("شنط", "شنطه"), ("جزم", "جزمه"), ("تنانير", "تنوره"), ("قبعات", "قبعه"), ("اطقم", "طقم"), ("معاطف", "معطف"), ("صنادل", "صندل"), ("جوارب", "جراب"))}


def _ltr(value: Any) -> str:
    """A date inside Arabic text, kept in its own order (2026-11-16, not 16-11-2026)"""
    return f"\u2066{value.isoformat() if hasattr(value, 'isoformat') else value}\u2069"


def _items(n: int) -> str:
    """صنف واحد، صنفين، 3 أصناف، 11 صنف"""
    return "صنف واحد" if n == 1 else "صنفين" if n == 2 else f"{n} أصناف" if n <= 10 else f"{n} صنف"


def _round5(value: float) -> int:
    return int(5 * round(value / 5))


class OwnerAnswers:
    """Answers that join several computed results into one piece of advice. None when the question is not one of them"""

    def __init__(self, bridge: Any):
        self.b = bridge

    # ---------- helpers ----------
    def _en(self, prompt: str) -> bool:
        return not re.search(r"[؀-ۿ]", prompt or "") and bool(re.search(r"[A-Za-z]{2,}", prompt or ""))

    def _locked(self) -> bool:
        try:
            return bool(self.b.privacy.is_locked())
        except Exception:
            return False

    def _ask(self, question: str, currency: str) -> Optional[Dict[str, Any]]:
        try:
            return self.b.ai.metrics.answer(question, currency=currency)
        except Exception:
            return None

    def _value(self, question: str, currency: str) -> Optional[float]:
        answer = self._ask(question, currency)
        if not answer or not answer.get("rows") or not answer.get("main"):
            return None
        value = answer["rows"][0].get(answer["main"])
        return float(value) if isinstance(value, (int, float)) else None

    def _latest(self) -> Optional[date]:
        try:
            latest = self.b.ai.metrics.latest_date()
            return date.fromisoformat(str(latest)[:10]) if latest else None
        except Exception:
            return None

    @staticmethod
    def _money(value: float, currency: str) -> str:
        return f"{value:,.2f} {currency}".strip()

    @staticmethod
    def _about(value: float, currency: str) -> str:
        """An estimate is not shown to the fils: it would look more exact than it is"""
        step = 100 if value >= 5000 else 10
        return f"{round(value / step) * step:,.0f} {currency}".strip()

    def answer(self, prompt: str, currency: str = "") -> Optional[Advice]:
        text = normalize_arabic(prompt or "")
        en = self._en(prompt)
        L: Callable[[str, str], str] = (lambda ar, english: english) if en else (lambda ar, english: ar)  # noqa: E731
        try:
            if _BRIEF.search(text):
                return self.daily_brief(currency, L)
            if _CLEARANCE.search(text):
                return self.clearance(text, currency, L)
            if _REORDER.search(text):
                return self.reorder(text, currency, L)
            if _LEAKS.search(text):
                return self.leaks(currency, L)
            if _FORECAST.search(text) or (_NEXT.search(text) and re.search(r"\b(?:كم|قديش|how much)\b", text)):
                return self.forecast(text, currency, L)
        except Exception as e:  # an answer of this kind failing must never stop the normal answers
            print(f"[StoreAI] owner answer note: {type(e).__name__}: {e}")
        return None

    # ---------- what to order ----------
    def reorder(self, text: str, currency: str, L) -> Optional[Advice]:
        days = 7 if re.search(r"\b(?:اسبوع|هالاسبوع|الاسبوع|week)\b", text) else 30 if re.search(r"\b(?:شهر|هالشهر|month)\b", text) else 14
        if re.search(r"\b(?:اسبوعين|two weeks)\b", text):
            days = 14
        po = self.b.commercial.build_reorder_po(self.b.dc, days)
        items = sorted(po.get("items") or [], key=lambda r: float(r.get("estimated_days") or 0))
        if not items:
            low = len(self.b.dc.check_low_stock() or [])
            under = L(f" عندك {_items(low)} تحت الحد الأدنى، بس بيكفوا أكثر من {days} يوم لأنها بتنباع ببطء، فطلبها هلأ بيجمّد مصاري.",
                      f" {low} items are under their minimum, but they sell slowly and last more than {days} days, so ordering now would freeze money.") if low else ""
            return {"title": L("قائمة الشراء", "Purchase list"), "sql": "", "actions": [],
                    "summary": L(f"ما في إشي لازم تطلبه هلأ: كل الأصناف بتكفي أكثر من {days} يوم على سرعة بيعها.",
                                 f"Nothing needs ordering now: every item lasts more than {days} days at its selling pace.") + under}
        cost = po.get("estimated_total_cost")
        cost_text = "" if self._locked() or not isinstance(cost, (int, float)) or not cost else L(f"، وتكلفتها تقريباً {self._money(cost, currency)}", f", costing about {self._money(cost, currency)}")
        summary = L(f"لتغطي {days} يوم، اطلب {_items(len(items))} ({po.get('total_units_to_order', 0):,} قطعة){cost_text}.",
                    f"To cover {days} days, order {len(items)} items ({po.get('total_units_to_order', 0):,} pieces){cost_text}.")
        actions = []
        for it in items[:8]:
            left = float(it.get("estimated_days") or 0)
            when = L("ما انباع بهالفرع، بس تحت الحد الأدنى", "not sold in this branch, but under its minimum") if not it.get("daily_burn_rate") else (
                L(f"بيخلص خلال {left:,.0f} يوم", f"runs out in {left:,.0f} days") if left >= 1 else L("خلص أو رح يخلص اليوم", "out of stock or runs out today"))
            actions.append({"type": "warning" if left < 7 else "action",
                            "title": f"🛒 {it.get('product_name')}",
                            "text": L(f"{it.get('branch_name')}: عندك {it.get('current_qty', 0):,}، {when}. اطلب {it.get('suggested_order_qty', 0):,} قطعة.",
                                      f"{it.get('branch_name')}: you have {it.get('current_qty', 0):,}, {when}. Order {it.get('suggested_order_qty', 0):,}.")})
        actions.append({"type": "tip", "title": L("📄 القائمة كاملة", "📄 The whole list"),
                        "text": L("بصفحة «النواقص والشراء»، ومنها بتنزّلها Excel أو PDF وبتبعتها للمورد.",
                                  "On the Restock page, where you can download it as Excel or PDF for your supplier.")})
        return {"title": L(f"شو تطلب لـ {days} يوم", f"What to order for {days} days"), "summary": summary, "actions": actions, "sql": ""}

    # ---------- next month ----------
    def forecast(self, text: str, currency: str, L) -> Optional[Advice]:
        latest = self._latest()
        if latest and re.search(r"\b(?:اسبوع|الاسبوع|week)\b", text):
            return self.forecast_week(latest, currency, L)
        months = self._ask("صافي المبيعات كل شهر", currency)
        if not latest or not months or not months.get("rows") or not months.get("main"):
            return None
        series = {str(r[months["columns"][0][0]])[:7]: float(r[months["main"]] or 0) for r in months["rows"]}
        current = latest.strftime("%Y-%m")
        days_in = calendar.monthrange(latest.year, latest.month)[1]
        full = [m for m in sorted(series) if m < current]
        if len(full) < 3:
            return {"title": L("توقع المبيعات", "Sales forecast"), "sql": "", "actions": [],
                    "summary": L("بحتاج 3 شهور كاملة من المبيعات على الأقل حتى أقدّر الشهر الجاي.", "I need at least 3 full months of sales to estimate next month.")}
        recent = [series[m] for m in full[-3:]]
        base = sum(recent) / 3
        nxt = date(latest.year + (latest.month == 12), latest.month % 12 + 1, 1)
        key, why = nxt.strftime("%Y-%m"), L("معدل آخر 3 شهور كاملة", "the average of the last 3 full months")
        last_year = f"{nxt.year - 1}-{nxt.month:02d}"
        before = [f"{(nxt.year - 1) if nxt.month > k else nxt.year - 2}-{(nxt.month - k - 1) % 12 + 1:02d}" for k in (1, 2, 3)]
        if last_year in series and all(m in series for m in before) and sum(series[m] for m in before):
            season = series[last_year] / (sum(series[m] for m in before) / 3)
            base *= season
            why += L(f"، مع تعديل الموسم: السنة الماضية كان هالشهر {'أعلى' if season >= 1 else 'أقل'} من اللي قبله بـ {abs(season - 1) * 100:.0f}%",
                     f", adjusted for the season: last year this month was {abs(season - 1) * 100:.0f}% {'above' if season >= 1 else 'below'} the months before it")
        spread = statistics.pstdev([series[m] for m in full[-6:]]) / (sum(series[m] for m in full[-6:]) / len(full[-6:])) if len(full) >= 2 else 0.1
        spread = min(max(spread, 0.08), 0.35)
        low, high = base * (1 - spread), base * (1 + spread)
        actions = [{"type": "tip", "title": L("🧮 كيف حسبته", "🧮 How it was worked out"),
                    "text": L(f"من {why}. آخر 3 شهور: " + "، ".join(f"{_ltr(m)}: {self._money(series[m], currency)}" for m in full[-3:]) + ".",
                              f"From {why}. Last 3 months: " + ", ".join(f"{m} = {self._money(series[m], currency)}" for m in full[-3:]) + ".")}]
        if current in series and latest.day < days_in:
            pace = series[current] / latest.day * days_in
            actions.append({"type": "tip", "title": L("📅 الشهر الحالي", "📅 This month"),
                            "text": L(f"بعت لحد {_ltr(latest)} {self._money(series[current], currency)} بـ {latest.day} يوم. إذا كمّلت بنفس السرعة بيوصل الشهر لحوالي {self._about(pace, currency)}.",
                                      f"Up to {latest.isoformat()} you sold {self._money(series[current], currency)} in {latest.day} days. At the same pace the month ends near {self._about(pace, currency)}.")})
        actions.append({"type": "warning", "title": L("⚠️ تقدير، مش وعد", "⚠️ An estimate, not a promise"),
                        "text": L("عرض، أو عطلة، أو بضاعة ناقصة بتغيّر الرقم. استعمله للتخطيط: كم تطلب بضاعة، وكم موظف بدك.",
                                  "An offer, a holiday or missing stock change the number. Use it to plan stock and staff.")})
        return {"title": L(f"توقع مبيعات {_ltr(key)}", f"Sales forecast for {key}"), "sql": months.get("sql", ""), "actions": actions,
                "summary": L(f"تقديري لمبيعات {_ltr(key)}: حوالي {self._about(base, currency)}، يعني غالباً بين {self._about(low, currency)} و{self._about(high, currency)}.",
                             f"My estimate for {key}: about {self._about(base, currency)}, most likely between {self._about(low, currency)} and {self._about(high, currency)}.")}

    def forecast_week(self, latest: date, currency: str, L) -> Optional[Advice]:
        days = self._ask("صافي المبيعات كل يوم آخر 28 يوم", currency)
        if not days or not days.get("rows") or not days.get("main"):
            return None
        sold = {str(r[days["columns"][0][0]])[:10]: float(r[days["main"]] or 0) for r in days["rows"]}
        weeks = [sum(sold.get((latest - timedelta(days=7 * w + d)).isoformat(), 0) for d in range(7)) for w in range(4)]
        if not any(weeks):
            return None
        base = sum(weeks) / 4
        return {"title": L("توقع مبيعات الأسبوع الجاي", "Sales forecast for next week"), "sql": days.get("sql", ""),
                "summary": L(f"تقديري للأسبوع الجاي: حوالي {self._about(base, currency)}، يعني غالباً بين {self._about(min(weeks), currency)} و{self._about(max(weeks), currency)}.",
                             f"My estimate for next week: about {self._about(base, currency)}, most likely between {self._about(min(weeks), currency)} and {self._about(max(weeks), currency)}."),
                "actions": [{"type": "tip", "title": L("🧮 كيف حسبته", "🧮 How it was worked out"),
                             "text": L("من آخر 4 أسابيع: " + "، ".join(self._money(w, currency) for w in reversed(weeks)) + ".", "From the last 4 weeks: " + ", ".join(self._money(w, currency) for w in reversed(weeks)) + ".")},
                            {"type": "warning", "title": L("⚠️ تقدير، مش وعد", "⚠️ An estimate, not a promise"),
                             "text": L("عرض، أو عطلة، أو بضاعة ناقصة بتغيّر الرقم.", "An offer, a holiday or missing stock change the number.")}]}

    # ---------- where money is lost ----------
    def _dead_stock(self) -> Tuple[List[Dict[str, Any]], float, Dict[str, Any]]:
        audit = self.b.commercial.run_smart_audit(self.b.dc, self.b.ai)
        dead = sorted((a for a in audit.get("alerts", []) if a.get("type") == "dead_stock"), key=lambda a: -float(a.get("impact_value") or 0))
        return dead, float((audit.get("summary") or {}).get("frozen_capital") or 0), audit

    @staticmethod
    def _how_many(dead: List[Dict[str, Any]], audit: Dict[str, Any]) -> int:
        """All the slow items: the audit lists only its 20 most important alerts"""
        return max(len(dead), int((audit.get("summary") or {}).get("dead_stock_count") or 0))

    def leaks(self, currency: str, L) -> Optional[Advice]:
        dead, frozen, audit = self._dead_stock()
        count = self._how_many(dead, audit)
        locked = self._locked()
        actions = []
        if dead:
            top = "، ".join(f"{a['title']}" for a in dead[:3])
            money = "" if locked else L(f"، فيها {self._money(frozen, currency)} من رأس مالك", f", holding {self._money(frozen, currency)} of your money")
            actions.append({"type": "warning", "title": L("📦 بضاعة واقفة", "📦 Stock that does not move"),
                            "text": L(f"{_items(count)} عليها مخزون وما انباعت آخر 30 يوم{money}. أكبرها: {top}.",
                                      f"{count} items have stock and no sale in 30 days{money}. The largest: {top}.")})
        losing = [a for a in audit.get("alerts", []) if a.get("type") == "pricing_loss"]
        if losing and not locked:
            actions.append({"type": "warning", "title": L("🏷️ بتبيع بخسارة", "🏷️ Sold at a loss"),
                            "text": L(f"{_items(len(losing))}، سعر بيعها أقل من تكلفته أو مثلها، مثل {losing[0]['title']}.", f"{len(losing)} items sell at or below cost, like {losing[0]['title']}.")})
        latest = self._latest()
        if latest:
            now_from, before_from, before_to = latest - timedelta(days=29), latest - timedelta(days=59), latest - timedelta(days=30)
            now = self._ask(f"صافي المبيعات كل تصنيف من {now_from.isoformat()} إلى {latest.isoformat()}", currency)
            was = self._ask(f"صافي المبيعات كل تصنيف من {before_from.isoformat()} إلى {before_to.isoformat()}", currency)
            if now and was and now.get("rows") and was.get("rows"):
                name, main = now["columns"][0][0], now["main"]
                old = {str(r[name]): float(r[main] or 0) for r in was["rows"]}
                new = {str(r[name]): float(r[main] or 0) for r in now["rows"]}
                drops = sorted(((g, v - new.get(g, 0)) for g, v in old.items()), key=lambda d: -d[1])
                drops = [(g, d) for g, d in drops if d > 0 and old[g] and d / old[g] >= 0.15][:3]
                if drops:
                    actions.append({"type": "warning", "title": L("📉 مبيعات نازلة", "📉 Falling sales"),
                                    "text": L("آخر 30 يوم مقارنة بالـ 30 اللي قبلها: " + "، ".join(f"{g} نزل {self._money(d, currency)} ({d / old[g] * 100:.0f}%)" for g, d in drops) + ".",
                                              "Last 30 days against the 30 before: " + ", ".join(f"{g} down {self._money(d, currency)} ({d / old[g] * 100:.0f}%)" for g, d in drops) + ".")})
        if not actions:
            return {"title": L("وين بتخسر مصاري", "Where money is lost"), "sql": "", "actions": [],
                    "summary": L("ما لقيت ببياناتك بضاعة واقفة ولا بيع بخسارة ولا تصنيف نازل بشكل واضح.", "Your data shows no frozen stock, no sale at a loss and no clearly falling category.")}
        actions.append({"type": "action", "title": L("💡 شو تعمل", "💡 What to do"),
                        "text": L("لا تطلب من الأصناف الواقفة. اسأل «قديش أعمل خصم على الراكد؟» عشان تعرف تصرّفها بدون ما تخسر.",
                                  "Do not reorder the items that do not move. Ask \"how much discount on slow stock?\" to clear them without a loss.")})
        return {"title": L("وين بتخسر مصاري", "Where money is lost"), "sql": "", "actions": actions,
                "summary": L("هاي الأماكن اللي مصاريك فيها واقفة أو نازلة، من أرقامك.", "These are the places where your money is stuck or falling, from your numbers.")}

    # ---------- discount on slow stock ----------
    def _card(self, name: str, currency: str) -> Tuple[Optional[float], Optional[float], str]:
        """Price, cost and group of one item"""
        card = self._ask(f"هامش ربح {name}", currency) or self._ask(f"سعر {name}", currency)  # the margin card also has the cost
        if not card or len(card.get("rows") or []) != 1:
            return None, None, ""
        row = card["rows"][0]
        price = next((row[k] for k in row if ("سعر_البيع" in k or k in ("selling_price", "price")) and isinstance(row[k], (int, float))), None)
        cost = next((row[k] for k in row if ("تكلف" in k or "cost" in k.lower()) and isinstance(row[k], (int, float))), None)
        group = " ".join(str(row[k]) for k in row if any(w in k for w in ("التصنيف", "القسم", "category", "dept")))
        return price, cost, group

    def clearance(self, text: str, currency: str, L) -> Optional[Advice]:
        dead, _, _ = self._dead_stock()
        words = [w[2:] if w.startswith("ال") else w for w in re.findall(r"\w+", text) if len(w) > 3]
        stems = {re.sub(r"(?:ات|ين|ون)$", "", w) for w in words}
        stems -= _GENERIC
        stems |= {_SINGULAR[s] for s in stems if s in _SINGULAR}
        cards = {a["title"]: self._card(a["title"], currency) for a in dead[:40]}
        named = [a for a in dead[:40] if any(len(s) >= 3 and s in normalize_arabic(f"{a['title']} {cards[a['title']][2]}") for s in stems)]
        items = (named or dead)[:6]
        missing = L(f"ما لقيت أصناف راكدة باسم «{' '.join(sorted(stems))}». ", f"No slow item is called \"{' '.join(sorted(stems))}\". ") if stems and not named and items else ""
        if not items:
            return {"title": L("خصم على الراكد", "Discount on slow stock"), "sql": "", "actions": [],
                    "summary": L("ما لقيت أصناف عليها مخزون وما انباعت آخر 30 يوم، فما في داعي لخصم.", "No item with stock went unsold in 30 days, so no discount is needed.")}
        locked, actions = self._locked(), []
        for a in items:
            stock = int(re.search(r"(\d[\d,]*)", a.get("detail", "")).group(1).replace(",", "")) if re.search(r"\d", a.get("detail", "")) else 0
            price, cost, _ = cards.get(a["title"]) or self._card(a["title"], currency)
            never = a.get("severity") == "critical"
            if price and cost and price > cost and not locked:
                margin = (price - cost) / price
                off = max(10, min(_round5(margin * 100 * (0.7 if never else 0.5)), 50))
                while off > 10 and price * (1 - off / 100) < cost * 1.05:
                    off -= 5
                new = price * (1 - off / 100)
                text_ = L(f"سعره {self._money(price, currency)} وتكلفته {self._money(cost, currency)}. اقتراحي خصم {off}%: بيصير {self._money(new, currency)}، وبتضل رابح {self._money(new - cost, currency)} بالقطعة."
                          + (f" لو انباعت الـ {stock:,} قطعة بترجعلك {self._money(new * stock, currency)}." if stock else ""),
                          f"Price {self._money(price, currency)}, cost {self._money(cost, currency)}. I suggest {off}% off: {self._money(new, currency)}, still {self._money(new - cost, currency)} profit a piece."
                          + (f" Selling the {stock:,} pieces brings back {self._money(new * stock, currency)}." if stock else ""))
            else:
                off = 25 if never else 15
                text_ = L(f"جرّب خصم {off}%{'، وراجع التكلفة قبل' if not locked else ''}. " + (f"عندك {stock:,} قطعة." if stock else ""),
                          f"Try {off}% off{', checking the cost first' if not locked else ''}. " + (f"You have {stock:,} pieces." if stock else ""))
            actions.append({"type": "action", "title": f"🏷️ {a['title']}", "text": text_})
        actions.append({"type": "tip", "title": L("💡 قبل الخصم", "💡 Before a discount"),
                        "text": L("انقل البضاعة للفرع اللي بيبيعها أكثر، أو اعرضها مع صنف بينباع (قطعتين بسعر). إذا ما تحركت خلال أسبوعين، زيد الخصم 10%.",
                                  "Move the stock to the branch that sells it best, or bundle it with an item that sells. If nothing moves in two weeks, add 10%.")})
        return {"title": L("خصم على الأصناف الراكدة", "Discount on slow stock"), "sql": "", "actions": actions,
                "summary": missing + L(f"هاي {_items(len(items))} عليها مخزون وما انباعت آخر 30 يوم، مع خصم بيصرّفها وبتضل رابح فيها.",
                                       f"These {len(items)} items have stock and no sale in 30 days, each with a discount that clears it at a profit.")}

    # ---------- the day ----------
    def daily_brief(self, currency: str, L) -> Optional[Advice]:
        latest = self._latest()
        if not latest:
            return None
        actions: List[Dict[str, str]] = []
        day, week_ago = self._value(f"صافي المبيعات يوم {latest.isoformat()}", currency), self._value(f"صافي المبيعات يوم {(latest - timedelta(days=7)).isoformat()}", currency)
        if day is not None:
            versus = ""
            if week_ago:
                change = (day - week_ago) / week_ago * 100
                versus = L(f"، {'أعلى' if change >= 0 else 'أقل'} بـ {abs(change):.0f}% من نفس اليوم الأسبوع الماضي ({self._money(week_ago, currency)})",
                           f", {abs(change):.0f}% {'above' if change >= 0 else 'below'} the same day last week ({self._money(week_ago, currency)})")
            actions.append({"type": "tip" if not week_ago or day >= week_ago else "warning", "title": L(f"🧾 آخر يوم ({_ltr(latest)})", f"🧾 Last day ({latest.isoformat()})"),
                            "text": L(f"بعت {self._money(day, currency)}{versus}.", f"You sold {self._money(day, currency)}{versus}.")})
        first = latest.replace(day=1)
        before_first = (first - timedelta(days=1)).replace(day=1)
        before_last = before_first.replace(day=min(latest.day, calendar.monthrange(before_first.year, before_first.month)[1]))
        month, last_month = self._value(f"صافي المبيعات من {first.isoformat()} إلى {latest.isoformat()}", currency), self._value(f"صافي المبيعات من {before_first.isoformat()} إلى {before_last.isoformat()}", currency)
        if month is not None:
            versus = ""
            if last_month:
                change = (month - last_month) / last_month * 100
                versus = L(f"، {'أعلى' if change >= 0 else 'أقل'} بـ {abs(change):.0f}% من نفس الأيام الشهر الماضي", f", {abs(change):.0f}% {'above' if change >= 0 else 'below'} the same days last month")
            actions.append({"type": "tip" if not last_month or month >= last_month else "warning", "title": L("📅 هالشهر لحد هلأ", "📅 This month so far"),
                            "text": L(f"{self._money(month, currency)} بـ {latest.day} يوم{versus}.", f"{self._money(month, currency)} in {latest.day} days{versus}.")})
        top = self._ask(f"أكثر 3 أصناف مبيعاً يوم {latest.isoformat()}", currency)
        if top and top.get("rows"):
            name = top["columns"][0][0]
            actions.append({"type": "tip", "title": L("⭐ أكثر إشي انباع", "⭐ Best sellers"), "text": L("، ", ", ").join(str(r[name]) for r in top["rows"][:3])})
        todo = []
        try:
            po = self.b.commercial.build_reorder_po(self.b.dc, 7)
            urgent = [r for r in po.get("items") or [] if float(r.get("estimated_days") or 0) < 7]
            if urgent:
                todo.append(L(f"اطلب {_items(len(urgent))} رح يخلصوا خلال أسبوع (اسأل «شو لازم أطلب هالأسبوع؟»)", f"order {len(urgent)} items that run out within a week (ask \"what should I order this week?\")"))
        except Exception:
            pass
        try:
            dead, frozen, audit = self._dead_stock()
            if dead:
                count = self._how_many(dead, audit)
                money = "" if self._locked() else L(f" فيها {self._money(frozen, currency)}", f" holding {self._money(frozen, currency)}")
                todo.append(L(f"صرّف {_items(count)} واقفة{money} (اسأل «قديش أعمل خصم على الراكد؟»)", f"clear {count} slow items{money} (ask \"how much discount on slow stock?\")"))
        except Exception:
            pass
        if todo:
            actions.append({"type": "action", "title": L("✅ شو تعمل اليوم", "✅ What to do today"), "text": L("؛ ".join(todo) + ".", "; ".join(todo) + ".")})
        if not actions:
            return None
        return {"title": L("ملخص اليوم", "Today's summary"), "sql": "", "actions": actions,
                "summary": L(f"هذا وضع محلك لحد آخر يوم ببياناتك ({_ltr(latest)}).", f"Your shop up to the last day in your data ({latest.isoformat()}).")}
