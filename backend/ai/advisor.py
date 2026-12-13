"""Advice built only from facts in the connected data (no cost or profit figures)."""
import re
from typing import Any, Dict, List, Optional

from backend.ai.english import item_question
from backend.ai.intent_analyzer import normalize_arabic

ADVICE_WORDS = [normalize_arabic(w) for w in (
    "نصيحة", "انصحني", "تنصحني", "بتنصحني", "خطة", "استراتيجية", "شو اعمل", "شو اسوي", "كيف ازيد", "كيف احسن",
    "كيف انشط", "حل مشكلة", "شو لازم اعمل", "وضع المحل", "وضع المتجر",
    "ملخص تنفيذي", "ملخصا تنفيذيا", "ملخص شامل", "ملخص عام",
)]


GREETING_REPLY = "أهلاً وسهلاً. أنا بجاوب من أرقام محلك: المبيعات، الأرباح، المخزون، الزبائن والنواقص."
_GREETINGS = {normalize_arabic(w) for w in "مرحبا مراحب اهلا اهلين هلا هاي السلام سلام عليكم صباح مساء الخير النور كيفك كيف حالك شكرا يسلمو مشكور يعطيك العافيه".split()}


def is_greeting(prompt: str) -> bool:
    words = [w.strip("؟?!.,،") for w in normalize_arabic(prompt).split()]
    return bool(words) and all(w in _GREETINGS for w in words)


def is_advice_question(prompt: str) -> bool:
    norm = normalize_arabic(prompt)
    return any(w in norm for w in ADVICE_WORDS) or bool(re.search(r"\b(?:advi[sc]e|recommend\w*|suggest\w*)\b", prompt, re.I))


# "شو وضع الصنف كذا؟": everything the data says about one item
_ABOUT_ITEM = re.compile(
    r"^\s*(?:شو وضع|ما وضع|كيف وضع|حلل(?:لي)?(?: وضع)?|(?:حلل|شو) هامش ربح|كيف نصرف (?:المخزون الراكد من)?|كيف (?:اصرف|أصرف|نبيع|ابيع|أبيع)|اقترح خطة تصفية وعروض ل?"
    r"|(?:متى|متي|ايمتى|إيمتى|امتى) (?:ال)?[اآ]خر (?:بيع|مرة انباع|مره انباع|مرة بعنا|مره بعنا)(?: ل| من)?)\s*(?:ال|لل)?(?:صنف|منتج)?\s+(?P<name>.{3,}?)\s*[؟?]?\s*$")


def build_item_report(db: Any, metrics: Any, prompt: str, currency: str = "") -> Optional[Dict[str, Any]]:
    """Stock, sales and last sale of the one item the question names, with the choices they leave open."""
    prompt = item_question(prompt)
    asked = _ABOUT_ITEM.match(prompt)
    if not asked:
        return None
    name, sqls = asked["name"], []

    def ask(question: str) -> Optional[Dict[str, Any]]:
        answer = metrics.answer(question, currency=currency)
        if not answer or len(answer["spec"]["filters"].get("product", [])) != 1 and answer["spec"]["metric"] != "lookup":
            return None
        sqls.append(answer["sql"])
        return answer

    card = ask(f"سعر {name}")
    if not card or len(card["rows"]) != 1:
        return None
    name = card["rows"][0]["product_name"]
    number = lambda answer: (answer["rows"][0][answer["main"]] or 0) if answer and answer["rows"] else 0  # noqa: E731
    stock = ask(f"كم ضايل من {name}")
    total, month = ask(f"كم قطعة انباع من {name}"), ask(f"كم قطعة انباع من {name} آخر 30 يوم")
    days = ask(f"كم قطعة انباع من {name} كل يوم") if number(total) else None
    last = max((str(r[days["columns"][0][0]]) for r in days["rows"]), default="") if days else ""
    places = ask(f"كم قطعة انباع من {name} كل فرع") if number(total) else None
    left, sold = number(stock), number(month)
    actions = [{"type": "tip", "title": "📋 الوضع الحالي", "text": card["summary"]}]
    if total:
        actions.append({"type": "tip", "title": "🧾 المبيعات", "text": f"انباع منه {number(total):,} قطعة بكل الفترة المسجلة، منها {sold:,} بآخر 30 يوم." + (f" آخر بيع كان {last}." if last else "")})
    if stock and total and left > 0:
        if sold:
            months = left / sold
            pace = f"على سرعة بيع آخر 30 يوم، الكمية بتكفي حوالي {months:,.1f} شهر." if months >= 1 else f"على سرعة بيع آخر 30 يوم، الكمية بتكفي حوالي {months * 30:,.0f} يوم."
            slow = months > 6
        else:
            pace, slow = f"ما انباع منه إشي بآخر 30 يوم، وضايل {left:,} قطعة.", True
        actions.append({"type": "warning" if slow else "tip", "title": "⏳ سرعة التصريف", "text": pace})
        if slow:
            rows = sorted((r for r in places["rows"] if r[places["main"]]), key=lambda r: -r[places["main"]]) if places else []
            best = f" أكثر فرع باعه هو {rows[0][places['columns'][0][0]]} ({rows[0][places['main']]:,} قطعة)، فممكن تنقل الكمية إله." if len(rows) > 1 else ""
            actions.append({"type": "action", "title": "💡 خيارات", "text": f"لا تطلب كمية جديدة هلأ.{best} وإذا بدك تعمل عرض، راجع سعر التكلفة قبل ما تنزّل السعر."})
    if "هامش" in prompt and (profit := ask(f"هامش ربح {name}")) and profit["rows"]:
        actions.append({"type": "tip", "title": "💰 الربح", "text": profit["summary"]})
    return {"actions": actions, "sql": ";\n\n".join(dict.fromkeys(sqls)), "title": f"وضع الصنف: {name}",
            "summary": "هذه أرقام الصنف من بياناتك. القرار إلك، لأن البيانات ما فيها سبب بطء البيع أو سرعته."}


def build_advice(db: Any, metrics: Any, currency: str = "") -> Optional[Dict[str, Any]]:
    """Return the facts worth acting on: sales change, shortages, unsold items and best seller."""
    actions: List[Dict[str, str]] = []
    sqls: List[str] = []

    trend = metrics.answer("لماذا انخفضت المبيعات", currency=currency)
    if trend and not trend["empty"]:
        dropped = "انخفضت" in trend["summary"]
        actions.append({
            "type": "warning" if dropped else "tip",
            "title": "⚠️ المبيعات نزلت" if dropped else "📈 المبيعات طلعت",
            "text": trend["summary"],
        })
        sqls.append(trend["sql"])

    low = db.check_low_stock()
    if low:
        urgent = [i for i in low if i.get("urgency_level") in ("out", "critical")]
        pick = urgent or low
        names = "، ".join(f"{i['product_name']} ({i['branch_name']}: {i['quantity']})" for i in pick[:3])
        head = f"{len(urgent)} بند نفد أو متوقع ينفد خلال 3 أيام" if urgent else f"{len(low)} بند وصل حد إعادة الطلب"
        actions.append({"type": "action", "title": "📦 بضاعة بدها طلب", "text": f"{head}. ابدأ بـ: {names}."})

    unsold = metrics.answer("الأصناف التي ما انباعت آخر 30 يوم", currency=currency)
    if unsold and unsold["rows"]:
        actions.append({"type": "warning", "title": "🧊 بضاعة راكدة", "text": unsold["summary"]})
        sqls.append(unsold["sql"])

    best = metrics.answer("أكثر صنف مبيعاً آخر 30 يوم", currency=currency)
    if best and not best["empty"]:
        actions.append({"type": "tip", "title": "⭐ الأكثر طلباً", "text": best["summary"]})
        sqls.append(best["sql"])

    if not actions:
        return None
    return {"actions": actions, "answers": [trend] if trend and not trend["empty"] else [], "sql": ";\n\n".join(sqls),
            "summary": "هذه أهم النقاط من أرقامك الفعلية."}
