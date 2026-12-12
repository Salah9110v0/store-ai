"""Advice built only from facts in the connected data (no cost or profit figures)."""
from typing import Any, Dict, List, Optional

from backend.ai.intent_analyzer import normalize_arabic

ADVICE_WORDS = [normalize_arabic(w) for w in (
    "نصيحة", "انصحني", "تنصحني", "بتنصحني", "خطة", "استراتيجية", "شو اعمل", "شو اسوي", "كيف ازيد", "كيف احسن",
    "كيف انشط", "حل مشكلة", "شو لازم اعمل", "وضع المحل", "وضع المتجر",
)]


GREETING_REPLY = "أهلاً وسهلاً. أنا بجاوب من أرقام محلك: المبيعات، الأرباح، المخزون، الزبائن والنواقص."
_GREETINGS = {normalize_arabic(w) for w in "مرحبا مراحب اهلا اهلين هلا هاي السلام سلام عليكم صباح مساء الخير النور كيفك كيف حالك شكرا يسلمو مشكور يعطيك العافيه".split()}


def is_greeting(prompt: str) -> bool:
    words = [w.strip("؟?!.,،") for w in normalize_arabic(prompt).split()]
    return bool(words) and all(w in _GREETINGS for w in words)


def is_advice_question(prompt: str) -> bool:
    norm = normalize_arabic(prompt)
    return any(w in norm for w in ADVICE_WORDS)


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
    return {"actions": actions, "sql": ";\n\n".join(sqls),
            "summary": "هذه أهم النقاط من أرقامك الفعلية. القرار لك، لأن البيانات لا تحتوي أسباب التغيّر."}
