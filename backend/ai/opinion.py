"""The AI's opinion about calculated findings.

The model judges: how serious it is, which finding explains it best, and what to do first. The sentences are written here.
Free text from Qwen3-4B was tried on five questions: it called a stock with 14 shortages "fine, it depends on the customers'
experience", while its choices among the same findings were sensible.
"""
import json
import re
from typing import Any, Callable, Dict, List, Optional

from backend.ai.reasons import Finding

VERDICTS = {
    "good": "الوضع منيح، كمّل على نفس الطريق.",
    "fine": "الوضع عادي، وما في إشي بيخوّف.",
    "watch": "الوضع بده متابعة، بس مش مستعجل.",
    "act": "الوضع بده تصرّف هلق، لا تأجّله.",
}
_SERIOUS = {"good": 0, "fine": 1, "watch": 2, "act": 3}
_QUIET = {"steady", "no_group", "share", "normal"}  # nothing happened, so nothing is urgent
_NOT_A_REASON = {"unusual", "share", "steady", "normal", "moved", "low", "still"}
_FROM_INSIDE = {"count_or_size", "branch", "employee", "category", "product", "ran_out", "customers", "rate_group", "state_group", "mover"}
OUTSIDE = "هاي الأسباب اللي بتبيّن من أرقامك. إشي برّا البيانات، مثل سعر المنافسين أو عطلة، إنت بتعرفه أكثر."


def _allowed(findings: List[Finding]) -> List[str]:
    """Verdicts the findings can carry, so a fall is never called good."""
    if all(f.code in _QUIET for f in findings):
        return ["fine", "watch"]
    if findings[0].code == "normal":
        return ["fine", "watch"]
    if any(f.bad for f in findings):
        return ["watch", "act"]
    return ["good", "fine", "watch"] if any(f.good for f in findings) else ["good", "fine", "watch", "act"]


def judge(ask: Callable[..., Optional[str]], question: str, findings: List[Finding]) -> Dict[str, Any]:
    """{"verdict", "main", "advice", "by_ai"}. Without a model the order of the findings decides."""
    allowed = _allowed(findings)
    reasons = [i for i, f in enumerate(findings) if f.code not in _NOT_A_REASON] or list(range(len(findings)))
    state = next((f.state for f in findings if f.state), "")
    options = list(dict.fromkeys(a for f in findings for a in f.advice))
    schema: Dict[str, Any] = {"type": "object", "properties": {}, "required": []}

    def wants(name: str, shape: Dict[str, Any]):
        schema["properties"][name] = shape
        schema["required"].append(name)

    if state:
        wants("state_is_good", {"type": "boolean"})
    wants("verdict", {"type": "string", "enum": allowed})
    wants("main_fact", {"type": "integer", "enum": [i + 1 for i in reasons]})
    if options:
        wants("actions", {"type": "array", "items": {"type": "integer", "enum": list(range(1, len(options) + 1))}, "minItems": 1, "maxItems": 3})
    raw = ask([
        {"role": "system", "content": "You are an experienced business consultant. Reply with JSON only."},
        {"role": "user", "content": f"""A manager asked: "{question}"
Facts calculated from the data:
{chr(10).join(f'{i + 1}. {f.text}' for i, f in enumerate(findings))}
{'Possible actions:' + chr(10) + chr(10).join(f'{i + 1}. {a}' for i, a in enumerate(options)) if options else ''}

Judge the situation.
{f'- state_is_good: is "{state}" something the business wants more of (such as paid, delivered) or not (such as cancelled, late)?' if state else ''}
- verdict: good, fine, watch (keep an eye on it) or act (needs action now).
- main_fact: the number of the fact that explains best why this is happening.
- actions: the numbers of the actions that would help most, the most useful first. Choose the ones that fit the main fact."""},
    ], 120, schema)
    try:
        said = json.loads(raw) if raw else {}
    except ValueError:
        said = {}
    if said.get("state_is_good"):
        for f in findings:
            f.advice = f.if_good if f.state else f.advice
    chosen = [options[i - 1] for i in dict.fromkeys(said.get("actions") or []) if isinstance(i, int) and 0 < i <= len(options)] or options
    still = [a for f in findings for a in f.advice]  # the advice for a bad state is dropped when the state is good
    main = said.get("main_fact")
    main = main - 1 if isinstance(main, int) and main - 1 in reasons else next((i for i in reasons if findings[i].bad), reasons[0])
    verdict = said.get("verdict")
    return {
        "verdict": verdict if verdict in allowed else max(allowed, key=_SERIOUS.get) if any(f.bad for f in findings) else allowed[0], "main": findings[main],
        "advice": ([a for a in chosen if a in still] or still)[:3], "by_ai": "verdict" in said,
    }


def as_cards(opinion: Dict[str, Any], findings: List[Finding]) -> List[Dict[str, str]]:
    """The opinion, the reasons and the advice as the boxes of an answer."""
    main = opinion["main"]
    lead = "ما شفت سبب واحد واضح" if main.code in ("no_group", "steady", "everywhere") else "أهم إشي بنظري" if main.code in _NOT_A_REASON else "أهم سبب بنظري"
    text = re.sub(r"^السبب الأكبر فواتير (\S+): ", r"الفواتير صارت \1، ", main.text)
    text = re.sub(r"^(?:مش كل \S+ مثل بعض|أكبر جزء من \S+ من \S+ واحد|ما في سبب واضح بالبيانات): ", "", text)
    cards = [{"type": "action", "title": "🧠 رأي الـAI" if opinion["by_ai"] else "🧠 الخلاصة", "text": f"{VERDICTS[opinion['verdict']]}\n{lead}: {text}"}]
    rest = [f for f in findings if f is not main]
    if rest:
        cards.append({"type": "warning" if any(f.bad for f in findings) else "tip", "title": "🔍 ليش؟ شو بتبيّن الأرقام", "text": "\n".join(f"• {f.text}" for f in rest)})
    if opinion["advice"]:
        cards.append({"type": "tip", "title": "✅ شو بنصحك تعمل", "text": "\n".join(f"{i + 1}. {a}." for i, a in enumerate(opinion["advice"]))})
    if any(f.code in _FROM_INSIDE for f in findings):
        cards[-1]["text"] += f"\n{OUTSIDE}"
    return cards
