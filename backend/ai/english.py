"""English questions and answers on top of the Arabic engines.

The shop engine was built and measured in Arabic, so an English question is first rewritten in its words and the
finished answer is turned into English afterwards. Names stored in the data are never translated.
"""
import re
from typing import Any, Dict, Iterable, List, Optional

from backend.ai.english_labels import LABELS, UNITS

ARABIC = re.compile(r"[؀-ۿ]")


_ENGLISH_START = re.compile(r"\s*(?:what|which|who|how|why|when|where|is|are|do|does|did|show|list|give|tell|compare|total|average|sum|number|count|sales|profit|revenue|draw|plot|top|best|worst|highest|"
                            r"lowest|most|least|stock|price|find|can|could|should)\b", re.IGNORECASE)


def is_english(text: str, interface: str = "ar") -> bool:
    """The language of a question. A question that starts in English may hold Arabic names, and one without any words follows the interface."""
    latin, arabic = len(re.findall(r"[A-Za-z]{2,}", text or "")), len(re.findall(r"[؀-ۿ]{2,}", text or ""))
    if arabic:
        return bool(_ENGLISH_START.match(text))
    return interface == "en" or latin > 1 or (latin == 1 and len(text.split()) == 1)


# ---------------------------------------------------------------- the question
_N = r"(\d+)"
_THINGS = {  # singular, plural
    r"products?|items?|goods|articles?": ("صنف", "اصناف"), r"customers?|clients?|buyers?|shoppers?": ("زبون", "زباين"),
    r"branch(?:es)?|stores?|shops?|locations?": ("فرع", "فروع"), r"categor(?:y|ies)": ("تصنيف", "تصنيفات"), r"departments?|sections?": ("قسم", "اقسام"),
    r"brands?|makes?": ("ماركه", "ماركات"), r"cit(?:y|ies)": ("مدينه", "مدن"), r"payment (?:methods?|types?)|methods? of payment": ("طريقه دفع", "طرق دفع"),
    r"months?": ("شهر", "شهور"), r"week ?days?|days? of the week": ("يوم اسبوع", "ايام اسبوع"), r"days?": ("يوم", "ايام"), r"hours?": ("ساعه", "ساعات"),
    r"sizes?": ("مقاس", "مقاسات"), r"colou?rs?": ("لون", "الوان"), r"employees?|cashiers?|sales ?(?:men|man|persons?|people|reps?)|sellers?": ("موظف", "موظفين"),
    r"invoices?|receipts?|bills?|orders?|transactions?": ("فاتوره", "فواتير"),
}
_THING = "(" + "|".join(k for k in _THINGS) + ")"


def _thing(word: str, plural: bool = False) -> str:
    return next((v[plural] for k, v in _THINGS.items() if re.fullmatch(k, word)), word)


def _rules():
    t1 = lambda m: _thing(m[1])  # noqa: E731
    return [
        # who and what comes first
        (rf"\b(?:which|what) (?:are|is) (?:the |our |my )?top {_N} {_THING}", lambda m: f"اكثر {m[1]} {_thing(m[2], True)} مبيعا"),
        (rf"\b(?:top|best) {_N} (?:selling )?{_THING}(?: by (?:sales|revenue))?", lambda m: f"اكثر {m[1]} {_thing(m[2], True)} مبيعا"),
        (rf"\b(?:best|top)[- ]?(?:selling|sold|seller) ?{_THING}?", lambda m: f"اكثر {_thing(m[1] or 'product')} مبيعا"),
        (r"\b(?:best|top) ?sellers?\b", "اكثر صنف مبيعا"),
        (rf"\b(?:worst|least|slowest)[- ]?(?:selling|sold) {_THING}", lambda m: f"اقل {t1(m)} مبيعا"),
        (rf"\b(?:which|what) {_THING} (?:sells|sold|has sold|is selling|makes|made|generates|generated|brings|brought)(?: in)? (?:the )?(most|least|best|worst|more|highest|lowest)(?: sales| revenue| money)?",
         lambda m: f"{'اقل' if m[2] in ('least', 'worst', 'lowest') else 'اكثر'} {t1(m)} مبيعا"),
        (rf"\b(?:which|what) {_THING} (?:has|have|had) (?:the )?(most|least|highest|lowest|fewest|best) (sales|revenue|profits?|invoices|orders|customers|stock|discounts?)",
         lambda m: f"{'اقل' if m[2] in ('least', 'lowest', 'fewest') else 'اكثر'} {t1(m)} {_measure(m[3])}"),
        (r"\bwho (?:buys|bought|spends|spent|purchases|purchased|is buying|paid|pays)(?: us)? (?:the )?(most|least|more)",
         lambda m: f"مين {'اقل' if m[1] == 'least' else 'اكثر'} زبون اشترى"),
        (r"\b(?:best|top|biggest) (?:customer|client|buyer)s?\b", "افضل زبون"),
        (rf"\b(?:most expensive|dearest|highest[- ]priced|priciest) {_THING}", lambda m: f"اغلى {t1(m)}"),
        (rf"\b(?:cheapest|least expensive|lowest[- ]priced) {_THING}", lambda m: f"ارخص {t1(m)}"),
        (r"\b(?:most used|most common|most popular) payment (?:method|type)", "اكثر طريقه دفع مستخدمه"),
        (r"\b(?:largest|biggest|highest) (?:invoice|order|sale|receipt|bill)\b", "اعلى فاتوره"),
        (r"\b(?:smallest|lowest) (?:invoice|order|sale|receipt|bill)\b", "اقل فاتوره"),
        (r"\b(?:last|latest|most recent) (?:invoice|order|sale|receipt|bill)\b", "اخر فاتوره"),
        (r"\b(?:best|highest) (day|month|hour)(?: for sales| of sales| in sales)?", lambda m: f"اكثر {_thing(m[1])} مبيعا"),
        (r"\b(?:worst|lowest) (day|month|hour)(?: for sales| of sales| in sales)?", lambda m: f"اقل {_thing(m[1])} مبيعا"),
        # stock
        (r"\b(?:which |what |list |show )?(?:products?|items?)? ?(?:that |which )?(?:are |is )?(?:low (?:in|on) stock|low stock|running (?:low|out)|almost (?:out|finished)|need(?:s|ed)? (?:re-?ordering|restocking))(?: (?:products?|items?))?", "كشف النواقص"),
        (r"\bout of stock(?: (?:products?|items?))?", "خلصت من المخزون"),
        (r"\b(?:stock|inventory) value\b|\bvalue of (?:the |our )?(?:stock|inventory)\b", "قيمه المخزون"),
        (rf"\b(?:which |what )?{_THING} (?:that )?(?:did not|didn't|didnt|have not|haven't|never) (?:sell|sold|been sold)", lambda m: f"{_thing(m[1], True)} اللي ما انباعت"),
        (r"\bunsold (?:products?|items?)", "اصناف اللي ما انباعت"),
        (rf"\b(?:which |what )?(?:{_THING} )?(?:that )?(?:are |were |was |got )?(?:viewed|seen|clicked|views?|added to (?:the )?cart)(?: a lot| the most| many times)? (?:but|and) (?:were |was |are )?(?:never|not|nobody) (?:been )?(?:bought|purchased|sold)(?: them)?",
         "اصناف اللي ما انباعت"),
        (r"\bhow many (.+?) (?:are |do we have )?(?:left|in stock|remaining|available)\b", r"كم \1 بالمخزون"),
        # how much and how many
        (r"\bhow many (?:units|pieces|quantities)(?: of)?", "كم قطعه"),
        (r"\bhow many times\b", "كم مره"),
        (rf"\b(?:how many|number of|count of|count) (?:different |the |our )?{_THING}", lambda m: f"كم {t1(m)}"),
        (r"\bhow much (?:money )?(?:did we|have we|do we) (?:make|made|earn|earned|sell|sold)", "كم مبيعات"),
        (r"\bhow much (?:did we|have we) (?:profit|gain)\b", "كم ربحنا"),
        (r"\b(?:did|do|have|does) (?:we|i|you|they) (?:make|made|earn|earned)\b", " "),
        (r"\bhow much (?:did|has|have) (.+?) (?:spent|spend|buy|bought|paid|pay)\b", r"كم اشترى \1"),
        (r"\bhow much (?:does|is|are) (?:the |an? )?(.+?)(?: cost)?$", r"كم سعر \1"),
        (r"\b(?:average|avg|mean) (?:invoice|order|basket|receipt|bill|transaction)(?: value| size| amount| total)?", "متوسط قيمه الفاتوره"),
        (r"\b(?:profit margin|margin)\b", "هامش الربح"),
        (r"\b(?:average|avg|mean) (?:daily|sales per day)(?: sales)?", "متوسط مبيعات يوميه"),
        (r"\b(?:average|avg|mean)\b", "متوسط"),
        (r"\b(?:net |gross |total |overall |our |all )*(?:sales|revenue|turnover|income)\b", "مبيعات"),
        (r"\b(?:net |gross |total |our )*(?:profits?|earnings)\b", "ارباح"),
        (r"\b(?:total |our )*discounts?\b", "خصومات"),
        (r"\b(?:stock|inventory)\b", "مخزون"),
        (r"\bpercent(?:age)?(?: of)?\b|\bshare(?: of)?\b", "نسبه"),
        (r"\b(?:price|cost) of\b", "سعر"), (r"\bprices?\b", "سعر"),
        (r"\b(?:compare|comparison of|comparing)\b", "قارن"), (r"\b(?:versus|vs\.?|compared (?:to|with)|against)\b", "مع"),
        (r"\bwhy (?:did|are|have|is) ", "ليش "), (r"\b(?:drop(?:ped)?|fall(?:en|ing)?|fell|decreas(?:e|ed|ing)|go(?:ne)? down|went down|declin(?:e|ed|ing))\b", "نزلت"),
        (r"\b(?:increas(?:e|ed|ing)|ris(?:e|en|ing)|rose|gr(?:ew|ow|own|owing)|go(?:ne)? up|went up)\b", "زادت"),
        (r"\b(?:paid )?(?:in |by |with )?cash\b", "كاش"), (r"\b(?:paid )?(?:by |with )?(?:credit )?(?:card|visa)\b", "فيزا"),
        (rf"\b(?:by|per|for each|for every|for all|each|every|in each|in every|broken down by) {_THING}", lambda m: f"حسب {t1(m)}"),
        (r"\bdaily\b", "حسب اليوم"), (r"\bmonthly\b", "حسب الشهر"),
        (r"\b(?:more than|over|above|greater than|at least) (?=\d)", "اكثر من "), (r"\b(?:less than|under|below|fewer than|at most) (?=\d)", "اقل من "),
        (r"\b(?:most|highest|best|largest|biggest|top)\b", "اكثر"), (r"\b(?:least|lowest|worst|smallest|fewest)\b", "اقل"),
        (r"\bexcept(?: for)?\b|\bexcluding\b|\bother than\b", "غير"),
        (rf"\b(\w+) (branch|store|department|category)\b", lambda m: f"{_thing(m[2])} {m[1]}"),
        (rf"\b{_THING}\b", t1),
        (r"\b(?:sold|sell)\b", "انباع"), (r"\b(?:bought|purchased|buy)\b", "اشترى"),
    ]


def _measure(word: str) -> str:
    return {"sales": "مبيعا", "revenue": "مبيعا", "invoices": "فواتير", "orders": "فواتير", "customers": "زباين", "stock": "مخزون"}.get(
        word, "ارباح" if word.startswith("profit") else "خصم" if word.startswith("discount") else word)


_CITIES = {"amman": "عمان", "irbid": "اربد", "aqaba": "العقبه", "zarqa": "الزرقاء", "salt": "السلط", "madaba": "مادبا", "karak": "الكرك", "jerash": "جرش", "ajloun": "عجلون",
           "mafraq": "المفرق", "maan": "معان", "tafilah": "الطفيله", "abdali": "العبدلي", "gardens": "الجاردنز", "sweifieh": "الصويفيه", "men's": "رجالي", "women's": "نسائي", "kids": "اطفال"}
_IDLE = re.compile(r"\b(?:the|an?|of|our|my|us|we|i|do|does|did|is|are|was|were|be|been|have|has|had|there|please|can|could|you|show|tell|give|me|list|get|find|what(?:'s)?|which|who|that|"
                   r"in|on|at|to|for|from|with|and|its?|this|these|those|total|all|many|much|how|right now|currently|so far|any|by|made|make|came|come)\b")


_WEEKDAYS = {"sunday": "الاحد", "monday": "الاثنين", "tuesday": "الثلاثاء", "wednesday": "الاربعاء", "thursday": "الخميس", "friday": "الجمعه", "saturday": "السبت"}
_GOODS = {  # tried only when the English word is not found in the data
    r"graphics? cards?|gpus?|video cards?": "كرت شاشه", r"monitors?|screens?|displays?": "شاشه", r"laptops?|notebooks?": "لابتوب", r"keyboards?": "كيبورد", r"mouses?|mice": "ماوس",
    r"headsets?|headphones?": "سماعه", r"processors?|cpus?": "معالج", r"motherboards?": "لوحه ام", r"power supply|power supplies|psus?": "مزود طاقه", r"printers?": "طابعه",
    r"t-?shirts?": "تيشيرت", r"shirts?": "قميص", r"shoes?": "حذاء", r"dress(?:es)?": "فستان", r"pants|trousers|jeans": "بنطلون", r"jackets?": "جاكيت", r"bags?": "شنطه",
    r"black": "اسود", r"white": "ابيض", r"red": "احمر", r"blue": "ازرق", r"green": "اخضر", r"companies|corporate": "شركات", r"individuals?": "افراد",
}


def question_to_arabic(prompt: str, goods: bool = False) -> str:
    """The question in the words of the shop engine. What has no Arabic word, such as a brand, stays as it is."""
    from backend.ai.table_query import arabic_periods

    text = re.sub(r"\s+", " ", re.sub(r"[?!,;]", " ", prompt.lower().replace("’", "'"))).strip()
    text = re.sub(r"\b(?:this|the current) (month|week|year)\b", lambda m: {"month": "هذا الشهر", "week": "هذا الاسبوع", "year": "هذه السنه"}[m[1]], text)
    text = re.sub(r"\b(?:last|previous|past) (month|week|year)\b", lambda m: {"month": "الشهر الماضي", "week": "الاسبوع الماضي", "year": "السنه الماضيه"}[m[1]], text)
    text = re.sub(r"\btoday\b", "اليوم", re.sub(r"\byesterday\b", "امبارح", text))
    text = re.sub(r"\b(?:from|between) (\d{4}-\d\d?-\d\d?) (?:to|and|until|till) (\d{4}-\d\d?-\d\d?)", r"من \1 الى \2", text)
    for english, arabic in _WEEKDAYS.items():
        text = re.sub(rf"\b(?:on )?{english}s?\b", f"يوم {arabic}", text)
    for english, arabic in (_GOODS if goods else {}).items():
        text = re.sub(rf"\b(?:{english})\b", arabic, text)
    for pattern, arabic in _rules()[:10]:
        text = re.sub(pattern, arabic, text)
    text = arabic_periods(text)
    for pattern, arabic in _rules()[10:]:
        text = re.sub(pattern, arabic, text)
    for english, arabic in _CITIES.items():
        text = re.sub(rf"\b{re.escape(english)}\b", arabic, text)
    words = re.sub(r"\s+", " ", _IDLE.sub(" ", text)).strip()
    return words or prompt


def item_question(prompt: str) -> str:
    """"How is X doing?" as the Arabic question about one item, anything else as it is."""
    asked = re.fullmatch(r"\s*how (?:is|are) (.+?) doing\W*", prompt, re.IGNORECASE)
    margin = re.fullmatch(r"\s*what(?:'s| is) the profit margin (?:of|on|for) (.+?)[\s?.]*", prompt, re.IGNORECASE)
    return f"شو وضع الصنف {asked[1]}" if asked else f"شو هامش ربح الصنف {margin[1]}" if margin else prompt


# ---------------------------------------------------------------- the answer
_MONTHS = "January February March April May June July August September October November December".split()


def _month(m) -> str:
    return f"{_MONTHS[int(m[1]) - 1]}{' ' + m[2] if m[2] else ''}" if 1 <= int(m[1]) <= 12 else m[0]


# Arabic text of the app -> English, tried in this order. "§" stands for anything that came from the data.
_MOVED = {"نزل": "fell", "زاد": "rose"}
_LINK = {"": " ", "و": ", and ", "بينما": ", while "}
_GROUPS = {"الفروع": "branches", "التصنيفات": "categories", "الموظفين": "employees", "الأصناف": "items", "فرع": "branch", "تصنيف": "category", "موظف": "employee", "صنف": "item"}


def _span(text: str) -> str:
    days = re.search(r"\d+", text)
    return f"last {days[0]} days" if days else "period asked about"


# names of columns and cards as a whole, the longest first
_WHOLE = [(rf"{re.escape(a)}(?!\w)", LABELS[a]) for a in sorted(LABELS, key=len, reverse=True)] + [(rf"(?<=\d ){re.escape(a)}(?!\w)", UNITS[a]) for a in sorted(UNITS, key=len, reverse=True)]

_PHRASES = [
    # the AI's opinion, the reasons and the advice
    (r"🧠 رأي الـAI", "🧠 The AI's opinion"), (r"🧠 الخلاصة", "🧠 In short"), (r"🔍 ليش؟ شو بتبيّن الأرقام", "🔍 Why? What the numbers show"), (r"✅ شو بنصحك تعمل", "✅ What I advise"), (r"🔍 السبب من الأرقام", "🔍 The reason from the numbers"),
    (r"الوضع منيح، كمّل على نفس الطريق\.", "Things are going well, keep going."), (r"الوضع عادي، وما في إشي بيخوّف\.", "Things look normal, nothing to worry about."),
    (r"الوضع بده متابعة، بس مش مستعجل\.", "Keep an eye on this, but it is not urgent."), (r"الوضع بده تصرّف هلق، لا تأجّله\.", "This needs action now, do not put it off."),
    (r"هاي الأسباب اللي بتبيّن من أرقامك\. إشي برّا البيانات، مثل سعر المنافسين أو عطلة، إنت بتعرفه أكثر\.", "These are the reasons your numbers show. Things outside the data, such as competitors' prices or a holiday, you know better."),
    (r"ما شفت سبب واحد واضح: ", "I see no single clear reason: "), (r"أهم سبب بنظري: ", "The main reason, as I see it: "), (r"أهم إشي بنظري: ", "The main thing, as I see it: "),
    (r"مبيعات (آخر \d+ \S+|هالفترة) \((.*?)\) قريبة من المعتاد: متوسط كل (\d+) \S+ قبلها كان (.*?)\.(?= |$|\n)", lambda m: f"Sales in the {_span(m[1])} ({m[2]}) are close to normal: the average of every {m[3]} days before was {m[4]}."),
    (r"مبيعات (آخر \d+ \S+|هالفترة) \((.*?)\) (أقل|أعلى) من المعتاد بـ(\S+%): متوسط كل (\d+) \S+ قبلها كان (.*?)\.(?= |$|\n)", lambda m: f"Sales in the {_span(m[1])} ({m[2]}) are {m[4]} {'below' if m[3] == 'أقل' else 'above'} normal: the average of every {m[5]} days before was {m[6]}."),
    (r"وبالـ(\d+) \S+ اللي قبلها مباشرة كانت ", r"In the \1 days just before they were "), (r"يعني الفترة اللي قبلها كانت أعلى من العادي، وجزء من النزول رجوع للطبيعي\.", "So the period before was above normal, and part of the fall is a return to normal."),
    (r"السبب الأكبر فواتير أصغر: ", "Mostly smaller invoices:"), (r"السبب الأكبر فواتير أكبر: ", "Mostly larger invoices:"), (r"السبب الأكبر فواتير أقل: ", "Mostly fewer invoices:"), (r"السبب الأكبر فواتير أكثر: ", "Mostly more invoices:"),
    (r"الفواتير صارت أصغر، ", "Invoices became smaller:"), (r"الفواتير صارت أكبر، ", "Invoices became larger:"), (r"الفواتير صارت أقل، ", "There were fewer invoices:"), (r"الفواتير صارت أكثر، ", "There were more invoices:"),
    (r"النزول من الجهتين: ", "Both fell:"), (r"الزيادة من الجهتين: ", "Both rose:"),
    (r"،? ?(و|بينما )?عدد الفواتير (نزل|زاد) من (\S+) لـ(\S+?)(?=[.،\s]|$)", lambda m: f"{_LINK[(m[1] or '').strip()]}the number of invoices {_MOVED[m[2]]} from {m[3]} to {m[4]}"),
    (r"،? ?(و|بينما )?متوسط الفاتورة (نزل|زاد) من ([\d.,]+ \S+) لـ([\d.,]+ \S+?)(?=\.?(?:\s|$)|،)", lambda m: f"{_LINK[(m[1] or '').strip()]}the average invoice {_MOVED[m[2]]} from {m[3]} to {m[4]}"),
    (r"\((\d+)% من (?:النزول|الزيادة)\)", r"(\1% of the change)"),
    (r"مش كل (الفروع|التصنيفات|الموظفين|الأصناف) مثل بعض: ", lambda m: f"Not all {_GROUPS[m[1]]} are the same: "), (r"أكبر جزء من (النزول|الزيادة) من (فرع|تصنيف|موظف|صنف) واحد: ", lambda m: f"Most of the {'fall' if m[1] == 'النزول' else 'rise'} comes from one {_GROUPS[m[2]]}: "),
    (r"(النزول|الزيادة) بكل (الفروع|التصنيفات|الموظفين|الأصناف)، وأكثر إشي: ", lambda m: f"All {_GROUPS[m[2]]} {'fell' if m[1] == 'النزول' else 'rose'}, most of all: "),
    (r" لحاله (نزل|زاد) ", lambda m: f" alone {_MOVED[m[1]]} by "), (r"(?<=most of all: )(.*?) (نزل|زاد) (?=\d)", lambda m: f"{m[1]} {_MOVED[m[2]]} by "), (r"، بينما ([^،.\n]*?(?:\([^)\n]*\))?[^،.\n]*?) (نزل|زاد) (?=\d)", lambda m: f", while {m[1]} {_MOVED[m[2]]} by "),
    (r"أكثر (أصناف|صنف) نزل بيعها: ", "Items that fell most: "), (r"أكثر (أصناف|صنف) زاد بيعها: ", "Items that rose most: "), (r"(?<=\S) صار (?=\d)", " → "),
    (r"اطلب (.*?) ل(فرع .*?)، لأنه من أكثر الأصناف اللي نزل بيعها وهو مخلّص", r"Order \1 for \2: it is one of the items that fell most, and it ran out"), (r"اطلب (.*?)، لأنه من أكثر الأصناف اللي نزل بيعها وهو مخلّص", r"Order \1: it is one of the items that fell most, and it ran out"),
    (r"وممكن جزء من السبب نقص بضاعة: ", "A shortage may be part of the reason: "), (r" مخلّص ب(?=\S)", " ran out in "), (r" مخلّص(?=[.،])", " ran out"),
    (r"(زبون كبير|\d+ زباين كبار|\d+ زبون كبير) (?:اشترى|اشتروا) بالفترة اللي قبلها وما (?:اشترى|اشتروا) (?:آخر (\d+) \S+?|هالفترة): ", lambda m: f"{(re.match(r'[0-9]+', m[1]) or ['One'])[0]} large customer(s) bought in the period before and not in the {'last ' + m[2] + ' days' if m[2] else 'one asked about'}: "), (r"\. مجموعهم ", ". Together "),
    (r"(\d+) بند وصل حد إعادة الطلب، وأولهم: ", r"\1 items reached the reorder level, first of all: "), (r"في بضاعة واقفة: ", "Some goods are not moving: "),
    (r"(\S.*?) نسبتها (\d+%) \((\S+) من (\S+)\)\.", r"\1 is \2 (\3 of \4)."), (r" أكثر بشكل واضح مع ", " is clearly more common with "), (r" أقل بشكل واضح مع ", " is clearly less common with "), (r" مقابل (\S+) عند الباقي\.", r" against \1 for the rest."),
    (r"ما في سبب واضح بالبيانات: ", "The data shows no clear reason: "), (r"نسبة (.*?) متقاربة بكل (.*?)\.", r"the share of \1 is about the same for every \2."), (r"(\S[^.\n]*?) متقارب بكل (.*?)، فما في جهة واحدة هي السبب\.", r"\1 is about the same for every \2, so no single group is the reason."),
    (r"متوسط (.*?) مع (.*?) (أعلى|أقل): ", lambda m: f"The average {m[1]} with {m[2]} is {'higher' if m[3] == 'أعلى' else 'lower'}: "), (r"أوضح فرق بـ(.*?) عند (.*?): متوسط ", r"The clearest difference in \1 is \2: average "),
    (r"عدد (.*?) بآخر (\d+) يوم (\S+?)، وبالـ\d+ يوم اللي قبلها (\S+?): الفرق صغير وممكن يكون عادي\.", r"number of \1 in the last \2 days \3, and in the \2 days before \4: the difference is small and may be normal."),
    (r"عدد (.*?) (نزل|زاد) (\S+%): من (\S+) لـ(\S+) بآخر (\d+) يوم مقارنة بالـ\d+ يوم اللي قبلها\.", lambda m: f"number of {m[1]} {_MOVED[m[2]]} {m[3]}: from {m[4]} to {m[5]} in the last {m[6]} days compared with the {m[6]} days before."),
    (r"أكثر إشي (نزل|زاد) هو (.*?): من (\S+) لـ(\S+?)\.", lambda m: f"What {_MOVED[m[1]]} most is {m[2]}: from {m[3]} to {m[4]}."), (r"(النزول|الزيادة) موزّع على الكل، مش من (.*?) واحد\.", lambda m: f"The {'fall' if m[1] == 'النزول' else 'rise'} is spread over everything, not from one {m[2]}."),
    (r"لا تاخذ قرار كبير بسبب هالتغيّر لحاله، راقب الشهر الجاي", "Do not make a big decision because of this change alone, watch next month"), (r"رجّع حركة البيع: عرض قصير أو رسالة للزباين اللي ما اشتروا من شهر", "Bring sales back: a short offer or a message to customers who have not bought for a month"),
    (r"كبّر الفاتورة: عروض على قطعتين مع بعض أو إضافة مع كل قطعة غالية", "Make invoices larger: offers on two items together or an extra with every expensive item"), (r"ابدأ ب(.*?): اسأل المسؤول هناك شو تغيّر \(دوام، موظفين، بضاعة، عروض\)", r"Start with \1: ask the manager there what changed (hours, staff, goods, offers)"),
    (r"احكي مع (.*?) وشوف شو تغيّر عنده", r"Talk to \1 and see what changed"), (r"راجع أسعار وعروض (.*?) مقارنة بالسوق", r"Check the prices and offers of \1 against the market"), (r"شوف سعر (.*?) ومكان عرضه، لأنه أكثر صنف خسرت من بيعه", r"Check the price and the display of \1, the item you lost most sales on"),
    (r"اطلب (.*?) أول إشي", r"Order \1 first"), (r"اعمل عرض على البضاعة الواقفة بدل ما تطلب منها كمان", "Put the goods that are not moving on offer instead of ordering more"),
    (r"اتصل ب(.*?) واسأل ليش ما رجعو?ا?", r"Call \1 and ask why they did not come back"), (r"ابدأ ب(.*?)، لأن (.*?) (أكثر|أقل) عندها", lambda m: f"Start with {m[1]}, because {m[2]} is {'more' if m[3] == 'أكثر' else 'less'} common there"), (r"شوف شو المختلف ب(.*?) وطبّقه على الباقي", r"See what is different about \1 and use it for the rest"),
    (r"سجّل سبب (.*?) بعمود لحاله، هيك بنعرف السبب الحقيقي", r"Record the reason for \1 in its own column, then the real reason will be known"), (r"انتبه للحالات اللي (.*?) فيها (عالي|قليل)، لأن (.*?) معها أكثر", lambda m: f"Watch the cases where {m[1]} is {'high' if m[2] == 'عالي' else 'low'}, because {m[3]} is more common there"),
    (r"ابدأ ب(.*?)، لأنه أكثر إشي بينزّل (.*?)(?=\.|$)", r"Start with \1, it pulls \2 down the most"), (r"شوف شو تغيّر مع (.*?) بهالفترة", r"See what changed with \1 in this period"), (r"\(من (?=\d{4}-)", "("), (r"، والأقل ", ", lowest "), (r"هذه أهم النقاط من أرقامك الفعلية\.", "These are the main points from your real numbers."),
    (r"(.{3,40}?) نزلت( \S+%)?: كانت (.*?) (?:بالفترة اللي قبلها|ب(?=\S))(.*?)، وصارت (.*?) ب(.*?)(?=\.(?:\s|$))", lambda m: f"{m[1]} fell{m[2] or ''}: {m[3]} in {m[4] or 'the period before'}, then {m[5]} in {m[6]}"),
    (r"(.{3,40}?) طلعت( \S+%)?: كانت (.*?) (?:بالفترة اللي قبلها|ب(?=\S))(.*?)، وصارت (.*?) ب(.*?)(?=\.(?:\s|$))", lambda m: f"{m[1]} rose{m[2] or ''}: {m[3]} in {m[4] or 'the period before'}, then {m[5]} in {m[6]}"),
    (r"أكبر نزول كان من ", "The biggest drop was in "), (r"أكبر زيادة كان من ", "The biggest rise was in "),
    (r"أعلى شهر (.*?)، وآخر شهر مكتمل (.*?)، واللي قبله ", r"best month \1, last complete month \2, the month before it "),
    (r"انتبه: بيانات الفترة الأقدم بتبلش من (\S+?)، فهي مش كاملة\.", r"Note: the data of the earlier period starts on \1, so it is not complete."),
    (r"وضع الصنف: ", "How it is doing: "), (r"هذه أرقام الصنف من بياناتك\. القرار إلك، لأن البيانات ما فيها سبب بطء البيع أو سرعته\.", "These are the item's numbers from your data. The decision is yours: the data does not say why it sells slowly or fast."),
    (r"📋 الوضع الحالي", "📋 Now"), (r"🧾 المبيعات(?=$)", "🧾 Sales"), (r"⏳ سرعة التصريف", "⏳ How fast it sells"), (r"💡 خيارات", "💡 Options"), (r"💰 الربح(?=$)", "💰 Profit"),
    (r"انباع منه (\S+) قطعة بكل الفترة المسجلة، منها (\S+) بآخر 30 يوم\.", r"\1 units were sold over all recorded data, \2 of them in the last 30 days."), (r"آخر بيع كان (\S+?)\.", r"The last sale was on \1."),
    (r"على سرعة بيع آخر 30 يوم، الكمية بتكفي حوالي (\S+) (شهر|يوم)\.", lambda m: f"At the pace of the last 30 days, the stock lasts about {m[1]} {'months' if m[2] == 'شهر' else 'days'}."),
    (r"ما انباع منه إشي بآخر 30 يوم، وضايل (\S+) قطعة\.", r"Nothing was sold in the last 30 days, and \1 units are left."), (r"لا تطلب كمية جديدة هلأ\.", "Do not order more now."),
    (r"أكثر فرع باعه هو (.*?) \((\S+) قطعة\)، فممكن تنقل الكمية إله\.", r"The branch that sold most is \1 (\2 units), so the stock could be moved there."), (r"وإذا بدك تعمل عرض، راجع سعر التكلفة قبل ما تنزّل السعر\.", "If you plan an offer, check the cost price before lowering the price."),
    (r"نصائح مبنية على أرقام المحل", "Advice from your numbers"), (r"تحليل السؤال من بياناتك", "Analysis from your data"), (r"أقرب أرقام لسؤالك", "The closest numbers to your question"),
    (r"ما قدرت أجاوب على سؤالك بالضبط\. هاي أقرب أرقام من بياناتك:", "I could not answer your question exactly. These are the closest numbers in your data:"),
    (r"تحليل الـAI", "AI analysis"), (r"الـAI فهم السؤال، والأرقام محسوبة", "understood by AI, numbers calculated"), (r"📉 التغيّر", "📉 Change"), (r"📈 التغيّر", "📈 Change"), (r"المجموع (?=\d)", "Total "),
    (r"بند وصل حد إعادة الطلب أو نزل تحته\. القائمة مرتبة من الأقل كمية\.", "items reached the reorder level or went below it, the lowest quantity first."),
    # whole sentences
    (r"ما قدرت أفهم السؤال بشكل كافٍ لأعطيك رقماً موثوقاً، فما رح أخمّن\.", "I did not understand the question well enough to give a number you can rely on, so I will not guess."),
    (r"ما فهمت شو المطلوب من بيانات المحل، فما رح أخمّن\.", "I did not understand what you need from the data, so I will not guess."),
    (r"بحثت في البيانات وما لقيت سجلات تطابق سؤالك\. تأكد من اسم الفرع أو الصنف أو التاريخ\.", "I searched the data and found no records that match. Please check the name or the date."),
    (r"ما قدرت أربط \"(.*?)\" بأي معلومة في بياناتك، فما رح أخمّن\.", r'I could not link "\1" to anything in your data, so I will not guess.'),
    (r"ما قدرت أجاوب على هذا السؤال", "I could not answer this question"),
    (r"جرّب صيغة مثل: (.*?) أو: ", r"Try something like: \1 or: "),
    (r"هذا سؤال عن المستقبل، وأنا أحسب من المبيعات المسجلة فقط وما بتوقع أرقام قادمة\.", "This is about the future. I only calculate from recorded sales and do not predict numbers."),
    (r"ما لقيت (?:فرع|branch) (\d+) ببياناتك\. الموجود عندك مثلاً: ", r"There is no branch \1 in your data. What there is, for example: "), (r"ما لقيت (?:زبون|عميل|customer) (\d+) ببياناتك\. الموجود عندك مثلاً: ", r"There is no customer \1 in your data. What there is, for example: "),
    (r"ما لقيت (?:موظف|employee) (\d+) ببياناتك\. الموجود عندك مثلاً: ", r"There is no employee \1 in your data. What there is, for example: "), (r"ما لقيت \S+ (\d+) ببياناتك\. الموجود عندك مثلاً: ", r"There is no number \1 in your data. What there is, for example: "),
    (r"بياناتك المتصلة ما فيها معلومات عن (.*?)، فما بقدر أجاوب على هذا السؤال منها\.", r"Your data has no information about \1, so I cannot answer this from it."),
    (r"ما بعرف تواريخ المناسبات\. اكتب الفترة بالتاريخ(?:، مثل: كم مبيعاتنا من (\S+) إلى ([^\s.]+))?\.?", r"I do not know the dates of holidays. Please write the period as dates, such as: sales from \1 to \2."),
    (r"بياناتك فيها تاريخ البيع بدون الساعة، فما بقدر أفصل الصبح عن المسا\.", "Your data has the sale date without the time, so I cannot separate morning from evening."),
    (r"البيانات اللي ربطتها فيها مبيعات بس، وما لقيت فيها كميات المخزون\.[^\n]*", "The data you connected has sales only, with no stock quantities. Add a sheet or table of items with their quantities."),
    (r"بياناتك ما فيها سعر التكلفة لكل صنف، فما بقدر أحسب الربح\.[^\n]*", "Your data has no cost price per item, so I cannot calculate profit. Add a cost price column to the items or the sales."),
    (r"البيانات اللي ربطتها فيها مخزون بس، وما لقيت فيها حركة مبيعات\.[^\n]*", "The data you connected has stock only, with no sales. Connect the sales data (date and quantity or amount)."),
    (r"البيانات اللي ربطتها ملخص يومي: فيها مجموع كل يوم، وما فيها تفاصيل الأصناف أو الزبائن\.", "The data you connected is a daily summary. It has no details of items or customers."),
    (r"جدول المبيعات اللي ربطته ما فيه أسماء الأصناف، فما بقدر أعرف شو انباع\.", "The sales table has no item names, so I cannot tell what was sold."),
    (r"جدول المبيعات اللي ربطته ما فيه عمود كمية، فما بقدر أعد القطع\.", "The sales table has no quantity column, so I cannot count units."),
    (r"ما لقيت (\S+(?: \S+)?) \"(.*?)\" في بياناتك\. الموجود: ", r'I did not find \1 "\2" in your data. Available: '),
    (r"هذه مقارنة أرقام تبيّن أين حصل التغيّر، أما السبب فيحتاج مراجعتك\.", "These numbers show where the change happened. The reason behind it needs your own review."),
    (r"انتبه: الفترة الأخيرة غير مكتملة، فالبيانات تنتهي في (\S+?)\.", r"Note: the last period is incomplete, the data ends on \1."),
    (r"انتبه: عندك أكثر من زبون باسم (.*?)، والرقم لهم مع بعض\.", r"Note: you have more than one customer named \1, and this number covers them together."),
    (r"الربح هنا هو المبيعات ناقص تكلفة البضاعة، دون المصاريف الأخرى\.", "Profit here is sales minus the cost of goods, without other expenses."),
    (r"ومحسوب قبل خصم الفاتورة\.", "It is calculated before invoice discounts."),
    (r"آخر تاريخ بيع في البيانات هو (\S+?)\.", r"The last sale date in the data is \1."),
    (r"أكبر تأثير من (.*?) بفرق ", r"The biggest effect came from \1 with a difference of "),
    (r"كل الأصناف(?: المسجلة بالمبيعات| التي عليها مخزون)? انباع منها شيء", "Every item had at least one sale"),
    (r"نسبة (?:purchases|مرات الشراء) (?:of|من) (?:views|المشاهدات) %", "conversion rate, purchases as % of views"), (r"نسبة (.+?) (?:of|من) (.+?) %", r"\1 as % of \2"),
    (r"القطع المرتجعة(.*?): ([\d,.]+)، على ([\d,]+) مرة \(السطور اللي كميتها بالسالب\)", r"Returned units\1: \2, in \3 rows (those with a quantity below zero)"),
    (r"بياناتك فيها عدد القطع المباعة بس، بدون أسعار، فما بقدر أحسب مبالغ أو أرباح\. ضيف عمود السعر حتى أقدر\.", "Your data only has the number of units sold, without prices, so I cannot work out amounts or profit. Add a price column and I can."),
    (r"عدد الأصناف اللي انشافت وما انباع منها إشي(.*?): ([\d,]+)\. أكثر صنف منها: (.*?) \(", r"Items that were viewed and never bought\1: \2. The most viewed of them: \3 ("),
    (r"عدد الأصناف اللي كانت تنباع وما انباعت(.*?): ([\d,]+)، أهمها: (.*?) \(آخر بيع ", r"Items that used to sell and did not sell\1: \2, first of them: \3 (last sale "),
    (r"عدد الأصناف التي عليها مخزون ولم تُبع(.*?): (\d+)، أعلاها مخزوناً: ", r"Items in stock that did not sell\1: \2, with the most stock: "),
    (r"عدد الأصناف المطابقة: (\d+)، مرتبة من الأعلى سعراً إلى الأقل\.", r"Matching items: \1, sorted from the highest price to the lowest."),
    (r"ما في ترتيب رقم (\d+)(.*?): عدد النتائج (\d+) فقط\.", r"There is no place number \1\2: only \3 results."),
    (r"الترتيب رقم (\d+) من الأقل في ", r"Number \1 from the lowest in "), (r"الترتيب رقم (\d+) من الأعلى في ", r"Number \1 from the highest in "),
    (r"عدد الفواتير المعروضة(.*?): (.*?) بمجموع ", r"Invoices shown\1: \2 with a total of "),
    (r"(أعلى|أقل) خصم على فاتورة(.*?): (.*?) على الفاتورة رقم (.*?) بتاريخ ", lambda m: f"{'Highest' if m[1] == 'أعلى' else 'Lowest'} discount on an invoice{m[2]}: {m[3]} on invoice {m[4]} dated "),
    (r"(أعلى|أقل|آخر) فاتورة(.*?): رقم (.*?) بتاريخ (.*?) بقيمة ", lambda m: f"{ {'أعلى': 'Largest', 'أقل': 'Smallest', 'آخر': 'Last'}[m[1]]} invoice{m[2]}: number {m[3]} dated {m[4]} worth "),
    (r"(انخفضت|ارتفعت) المبيعات (\S+): من (.*?) خلال (.*?) إلى (.*?) خلال ", lambda m: f"Sales {'fell' if m[1] == 'انخفضت' else 'rose'} {m[2]}: from {m[3]} in {m[4]} to {m[5]} in "),
    (r"ما في سجلات بجدول (.*?) تطابق السؤال", r"No records in \1 match the question"), (r"لا توجد سجلات", "No records"),
    (r"النسبة (\S+)%(.*?): (\S+) من أصل ", r"Share \1%\2: \3 out of "),
    (r"عدد النتائج (\d+) أو أكثر", r"\1 or more results"), (r"عدد النتائج (\d+)", r"\1 results"), (r"عدد النتائج", "Results"),
    (r" \(من (\S+) سجل بجدول (.*?)\)", r" (out of \1 records in \2)"),
    (r"، يعني زاد (\S+)%", r", up \1%"), (r"، يعني نقص (\S+)%", r", down \1%"),
    (r" متساويين: (.*?) لكل واحد", r" are tied: \1 each"),
    (r": الأعلى (.*?)، والأقل ", r": highest \1, lowest "),
    (r"(^|\. )الأعلى في ", r"\1Highest "), (r"(^|\. )الأقل في ", r"\1Lowest "), (r"\. يليه ", ". Next is "),
    (r"^أعلى سعر(?=[ :])", "Highest price"), (r"^أقل سعر(?=[ :])", "Lowest price"), (r"^أعلى هامش ربح", "Highest profit margin"), (r"^أقل هامش ربح", "Lowest profit margin"),
    (r" - زبون رقم ", " - customer number "), (r"الفاتورة رقم ", "invoice number "),
    # periods
    (r"النصف الأول من ", "first half of "), (r"النصف الثاني من ", "second half of "),
    (r"(?:الربع|ربع) (الأول|الثاني|الثالث|الرابع) من سنة (\d{4})", lambda m: f"{ {'الأول': 'first', 'الثاني': 'second', 'الثالث': 'third', 'الرابع': 'fourth'}[m[1]]} quarter of {m[2]}"),
    (r"شهر (\d{1,2})(?:/(\d{4}))?(?!\d)", _month), (r"سنة (\d{4}) حتى آخر تاريخ", r"\1 to date"), (r"سنة (\d{4})", r"\1"),
    (r"آخر يوم بيع مسجل", "the last recorded sales day"), (r"اليوم السابق لآخر يوم مسجل", "the day before the last recorded day"), (r"آخر يومين", "the last 2 days"), (r"آخر أسبوعين", "the last 2 weeks"),
    (r"آخر (\d+) (?:أيام|يوم) من ", r"the last \1 days of "), (r"أول (\d+) (?:أيام|يوم) من ", r"the first \1 days of "),
    (r"آخر (\d+) (?:أيام|يوم)", r"the last \1 days"), (r"آخر (\d+) أسابيع", r"the last \1 weeks"),
    (r"الأسبوع السابق(?: لها| له)?|الأسبوع الماضي", "the previous week"),
    (r"\(من (\d{4}-\S+) إلى (\d{4}-[\d-]+)\)", r"(\1 to \2)"), (r"من (\d{4}-\S+) إلى (\d{4}-[\d-]+)", r"\1 to \2"),
    (r"قبل (?=\d{4})", "before "), (r"بعد (?=\d{4})", "after "),
    (r"الساعة من (\S+) إلى (\S+)", r"\1 to \2"),
    # conditions
    (r" لكل الفترة المسجلة", " over all recorded data"), (r" خلال ", " in "), (r"^خلال ", "In "), (r" ضمن العروض", " on promotion"), (r" ضمن المبيعات اللي بدون عروض", " not on promotion"), (r"المبيعات اللي بدون عروض", "not on promotion"), (r"(?<!\w)العروض(?!\w)", "on promotion"), (r" ضمن ", " for "), (r"باستثناء ", "except "), (r"ما عدا ", "not "),
    (r"غير مسجل لسا", "not recorded yet"), (r"غير مسجل", "not recorded"), (r"(?<=: )مسجل", "recorded"),
    (r"(?:بقيمة )?بين (\S+) و ?(\d\S*)", r"between \1 and \2"), (r"بقيمة أكثر من ", "above "), (r"بقيمة أقل من ", "below "), (r"بقيمة ", "worth "), (r"بفرق ", "a difference of "),
    (r"الذين اشتروا أكثر من مرتين", "who bought more than twice"), (r"الذين اشتروا أكثر من مرة", "who bought more than once"), (r"الذين اشتروا أكثر من (\d+) مرات", r"who bought more than \1 times"),
    (r"أكثر من (\d+) مرات شراء", r"more than \1 purchases"), (r"الذين لم يشتروا", "who did not buy"), (r"لم يشتروا", "did not buy"), (r"الذين كان أول شراء مسجل لهم", "whose first recorded purchase was"), (r"أول شراء", "first purchase"),
    (r"بدون خصم", "without a discount"), (r"عليها خصم", "with a discount"), (r"خصمها أكثر من ", "with a discount above "), (r"خصمها أقل من ", "with a discount below "),
    (r"على الأقل ", "at least "), (r"على الأكثر ", "at most "), (r"أكثر من ", "more than "), (r"أقل من ", "less than "),
    (r"،? و(?=\d+ غيرها)", " and "), (r"(\d+) غيرها", r"\1 more"), (r"مقارنة بـ", "compared with"),
    # labels
    *_WHOLE,
    (r"التاريخ", "date"), (r"اسم المنتج(?: / القطعة)?", "item name"), (r"اسم الفرع", "branch name"), (r"قيمة الفاتورة", "invoice value"), (r"حد إعادة الطلب", "reorder level"), (r"الكمية المتوفرة", "available quantity"), (r"الكمية", "quantity"),
    (r"إجمالي الكمية / المخزون", "total quantity"), (r"عدد الأصناف المشمولة", "number of items"), (r"متوسط سعر الصنف", "average item price"), (r"الفروع والمواقع المشمولة", "branches covered"), (r"مواقع", "locations"), (r"صنفاً", "items"),
    (r"كشف تنبيهات النواقص وإعادة التوريد \(Reorder Alerts\)", "Low stock report"),(r"تقرير جاهز من البيانات", "ready report from the data"), (r"السعر", "price"), (r"الكل", "all"),
    (r"صافي المبيعات", "net sales"), (r"إجمالي المبيعات", "total sales"), (r"المبيعات \(قبل الخصم\)|المبيعات قبل الخصم", "sales before discount"), (r"عدد الفواتير", "number of invoices"),
    (r"عدد القطع المباعة|القطع المباعة", "units sold"), (r"متوسط القطع المباعة يومياً", "average units sold per day"), (r"متوسط القطع المباعة شهرياً", "average units sold per month"),
    (r"متوسط عدد الفواتير يومياً", "average invoices per day"), (r"متوسط عدد الفواتير شهرياً", "average invoices per month"), (r"متوسط عدد القطع بالفاتورة", "average units per invoice"), (r"عدد القطع فيها", "its units"),
    (r"متوسط الفاتورة", "average invoice"), (r"متوسط المبيعات اليومية", "average daily sales"), (r"متوسط المبيعات الشهرية", "average monthly sales"), (r"متوسط الربح اليومي", "average daily profit"),
    (r"متوسط الربح الشهري", "average monthly profit"), (r"متوسط سعر البيع", "average selling price"), (r"إجمالي الخصومات", "total discounts"), (r"الربح الإجمالي", "gross profit"),
    (r"هامش الربح", "profit margin"), (r"هوامش الربح", "profit margins"), (r"نسبة الربح", "profit rate"), (r"عدد الزبائن", "number of customers"), (r"عدد الأصناف فيها", "its number of items"), (r"عدد الأصناف", "number of items"),
    (r"المخزون الحالي", "current stock"), (r"قيمة المخزون بسعر التكلفة", "stock value at cost price"), (r"قيمة المخزون بسعر البيع", "stock value at selling price"), (r"عدد الموظفين", "number of employees"),
    (r"عدد الفروع", "number of branches"), (r"عدد الأقسام", "number of departments"), (r"عدد التصنيفات", "number of categories"), (r"عدد الماركات", "number of brands"), (r"عدد المقاسات", "number of sizes"),
    (r"عدد الألوان", "number of colors"), (r"الأرخص سعراً", "cheapest"), (r"الأغلى سعراً", "most expensive"), (r"السعر والتوفر", "price and availability"), (r"أصناف لم تُبع", "items not sold"),
    (r"أقل الفواتير قيمة", "smallest invoices"), (r"أعلى الفواتير قيمة", "largest invoices"), (r"آخر الفواتير", "latest invoices"), (r"قائمة الفواتير", "invoices"), (r"أقل الخصومات على فاتورة", "lowest invoice discounts"),
    (r"أعلى الخصومات على فاتورة", "highest invoice discounts"), (r"مجموع المعروض", "total shown"), (r"الإجمالي - الكل|الإجمالي", "total"), (r"سعر البيع", "selling price"), (r"سعر التكلفة", "cost price"),
    (r"قائمة ", "List of "), (r" حسب ", " by "), (r"يوم الأسبوع", "weekday"), (r"نوع الزبون", "customer type"), (r"مدينة الزبون", "customer city"), (r"طريقة الدفع", "payment method"), (r"رقم الفاتورة", "invoice number"),
    (r"رقم الهاتف", "phone number"), (r"رقم الزبون", "customer number"), (r"تاريخ البيع", "sale date"), (r"آخر بيع", "last sale"), (r"النتيجة المباشرة", "Direct result"), (r"محسوب مباشرة من البيانات", "calculated directly from the data"),
    (r"لا يوجد جواب", "no answer"), (r"العدد بدون تكرار", "different values"), (r"النسبة", "share"), (r"من أصل", "out of"), (r"مجموع ", "total "), (r"متوسط ", "average "), (r"أعلى ", "highest "), (r"أقل ", "lowest "),
    (r"عدد ", "number of "), (r"العدد \((.*?)\)", r"number of \1"), (r"العدد", "Count"), (r"باليوم", "per day"), (r"بالشهر", "per month"), (r"بالسنة", "per year"),
    (r"الكفالة", "warranty"), (r"المدير", "manager"), (r"المواصفات", "specifications"), (r"الموقع", "location"), (r"الموظف", "employee"), (r"القسم", "department"), (r"التصنيف", "category"), (r"الصنف", "item"), (r"الزبون", "customer"),
    (r"الماركة", "brand"), (r"المدينة", "city"), (r"الشهر", "month"), (r"اليوم", "day"), (r"السنة", "year"), (r"الساعة", "hour"), (r"المقاس", "size"), (r"اللون", "color"), (r"الفترة السابقة", "previous period"),
    (r"الفترة الحالية", "current period"), (r"الفترة", "period"), (r"الفرع", "branch"), (r"الفرق", "difference"), (r"القيمة", "value"), (r"الخصم", "discount"), (r"المخزون", "stock"), (r"الربح", "profit"), (r"المبيعات", "sales"),
    (r"الفواتير", "invoices"), (r"الفاتورة", "invoice"), (r"الزبائن", "customers"), (r"الأصناف", "items"), (r"الأعلى", "highest"), (r"الأقل", "lowest"), (r"(?<!\w)نعم(?!\w)", "yes"), (r"(?<!\w)لا(?!\w)", "no"), (r" قطعة", " units"),
    (r"د\.أ|دينار", "JOD"), (r"ر\.س", "SAR"), (r"د\.إ", "AED"), (r"ج\.م", "EGP"), (r"سجل", "records"),
    (r" إلى ", " to "), (r" من ", " of "), (r"(?<=§)\s+و(?=§)", " and "), (r"، ?و(?=[§\d\sA-Za-z])", ", and "), (r"،", ","), (r"؛", ";"), (r"؟", "?"),
]
_COMPILED = [(re.compile(rf"(?<!\w)(?:{a})" if ARABIC.match(a) else a), b) for a, b in _PHRASES]  # never from the middle of a word
_MARK = re.compile(r"§(\d+)§")


def isolated(name: str) -> str:
    """An Arabic name inside an English line, marked so that the numbers beside it keep their place on the screen."""
    return f"\u2068{name}\u2069" if ARABIC.search(name) else name


_KINDS = {"فرع": "branch", "صنف": "item", "تصنيف": "category", "قسم": "department", "موظف": "employee"}


def text_to_english(text: Any, names: Optional[Dict[str, str]] = None, stored: Iterable[str] = ()) -> Any:
    """One text of the app in English. `names` are column and table names, `stored` are values of the data: both are left alone."""
    if not isinstance(text, str) or not ARABIC.search(text):
        return text
    kept: List[str] = []

    def keep(value: str) -> str:
        kept.append(value)
        return f"§{len(kept) - 1}§"

    text = re.sub(r"(?<!\w)(فرع|صنف|تصنيف|قسم|موظف) (\d+)(?!\w)", lambda m: f"{_KINDS[m[1]]} {m[2]}", text)
    shown = {**{v: v for v in stored if v and ARABIC.search(v)}, **(names or {})}
    for arabic in sorted(shown, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(arabic)}(?!\w)", lambda m, s=shown[arabic]: keep(s), text)
    for pattern, english in _COMPILED:
        text = pattern.sub(english, text)
    text = text.replace("،", ",").replace("؟", "?")
    for _ in range(3):  # a kept text may sit inside another
        alone = bool(_MARK.fullmatch(text))
        text = _MARK.sub(lambda m: kept[int(m[1])] if alone else isolated(kept[int(m[1])]), text)
    text = re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m[1] + m[2].upper(), text)
    text = re.sub(r"\b([a-z]{3,}) \1\b", r"\1", text, flags=re.IGNORECASE)  # the total of "total amount"
    return re.sub(r"[ \t]{2,}", " ", text).strip()


# Arabic questions the app suggests, in English
SUGGESTED = {
    "قارن مبيعات هالشهر مع الشهر الماضي": "Compare sales of this month with last month", "قارن مبيعات هذا الشهر بالشهر السابق": "Compare sales of this month with last month",
    "ليش نزلت المبيعات؟": "Why did sales drop?", "شو أكثر صنف مبيعاً؟": "What is the best selling product?", "كم عدد الأصناف بكل قسم؟": "How many products by department?",
    "مبيعات كل فرع": "Sales by branch", "أقل صنف مبيعاً": "What is the least selling product?", "شو الأصناف اللي ما انباعت آخر 30 يوم؟": "Which products did not sell in the last 30 days?",
    "كشف النواقص": "Which products are low in stock?", "مبيعات كل قسم": "Sales by department", "أعلى فاتورة عنا": "What is the largest invoice?", "تقرير جرد شامل": "Show all stock", "شو بتنصحني؟": "What do you advise?", "المبيعات حسب الشهر": "Sales by month", "أكثر الأصناف مبيعاً": "Best selling products", "المبيعات حسب طريقة الدفع": "Sales by payment method", "المبيعات حسب يوم الأسبوع": "Sales by weekday", "كم متوسط قيمة الفاتورة؟": "What is the average invoice value?", "مبيعات كل شهر": "Sales by month",
    "شو أكثر صنف مبيعاً آخر 30 يوم؟": "Best selling product in the last 30 days", "قيمة المخزون": "Stock value", "كم ربحنا الشهر الماضي؟": "What was our profit last month?",
    "ارباح كل فرع": "Profit by branch", "شو أكثر يوم بعنا فيه؟": "What was the best day for sales?", "كم مبيعات آخر 7 أيام؟": "Sales in the last 7 days",
}


def _suggest(text: str) -> str:
    for arabic, english in SUGGESTED.items():
        text = text.replace(arabic, english)
    return text


def report_to_english(report: Dict[str, Any], names: Dict[str, str], stored: Iterable[str]) -> Dict[str, Any]:
    """The report of a chat answer in English; the rows and the SQL stay as they are."""
    report = {**report, "deep_analysis": _suggest(report.get("deep_analysis") or ""), "suggested_questions": [SUGGESTED.get(q, q) for q in report.get("suggested_questions") or []]}
    stored = set(stored) | {str(v) for row in report.get("data") or [] for k, v in row.items() if k != "الفترة" and isinstance(v, str) and len(v) > 1}

    def walk(value: Any, key: str = "") -> Any:
        if key in ("data", "sql", "sql_query", "prompt", "scenario", "format_type", "answered_by", "color"):
            return value
        if isinstance(value, dict):
            return {k: walk(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [walk(v) for v in value]
        return text_to_english(value, names, stored)

    out = walk(report)
    out["language"] = "en"
    return out
