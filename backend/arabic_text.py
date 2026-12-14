import re
from datetime import date
from typing import Optional


def normalize_arabic(text: str) -> str:
    """توحيد الحروف العربية وإزالة التشكيل للتطابق الدلالي الدقيق"""
    if not text:
        return ""
    t = text.strip()
    t = re.sub(r"[\u064B-\u065F\u0670]", "", t)
    t = re.sub(r"[إأآٱ]", "ا", t)
    t = re.sub(r"ى", "ي", t)
    t = re.sub(r"ة", "ه", t)
    t = re.sub(r"ـ", "", t)
    return t.lower()


_MONTHS = ("يناير|كانون الثاني|january|jan", "فبراير|شباط|february|feb", "مارس|اذار|march|mar", "ابريل|نيسان|april|apr", "مايو|ايار|may", "يونيو|حزيران|june|jun", "يوليو|تموز|july|jul",
           "اغسطس|اب|august|aug", "سبتمبر|ايلول|september|sep", "اكتوبر|تشرين الاول|october|oct", "نوفمبر|تشرين الثاني|november|nov", "ديسمبر|كانون الاول|december|dec")
_MONTH = "|".join(sorted((n.replace("ا", "[اأإآ]") for names in _MONTHS for n in names.split("|")), key=len, reverse=True))
_YEAR = r"(?:\s*,?\s*(?:سن[ةه] |عام )?(20\d\d))?(?!\d)"
_ONE_DAY = r"(?:يوم|بتاريخ|تاريخ|on)\s+"


def with_iso_dates(text: str, latest: Optional[date] = None) -> str:
    """"1/4/2017" و"1 نيسان 2017" و"April 1, 2017" بالصيغة التي تفهمها المحركات: 2017-04-01. اليوم قبل الشهر، وبدون سنة يؤخذ آخر تاريخ في البيانات"""
    def month_of(name: str) -> int:
        name = re.sub("[أإآ]", "ا", name.lower())
        return next(i for i, names in enumerate(_MONTHS, 1) if name in names.split("|"))

    def written(whole: str, lead: Optional[str], day: int, month: int, year: Optional[str]) -> str:
        if not year and not (lead and latest):
            return whole  # "15/6" وحدها ممكن تكون أي شي
        if month > 12 >= day:
            day, month = month, day
        try:
            found = date(int(year) if year else latest.year, month, day)
            if not year and found > latest:
                found = date(latest.year - 1, month, day)
        except ValueError:
            return whole
        return f"{lead or ''}{found.isoformat()}"

    text = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    text = re.sub(rf"\b({_ONE_DAY})?(?<![\d/.-])(\d{{1,2}})\s?[/.-]\s?(\d{{1,2}})(?:\s?[/.-]\s?(20\d\d))?(?![\d/]|[.-]\d)",
                  lambda m: written(m[0], m[1], int(m[2]), int(m[3]), m[4]), text, flags=re.IGNORECASE)
    text = re.sub(rf"\b({_ONE_DAY})?(?:the )?(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:من |of |شهر )*({_MONTH})\b{_YEAR}",
                  lambda m: written(m[0], m[1], int(m[2]), month_of(m[3]), m[4]), text, flags=re.IGNORECASE)
    return re.sub(rf"\b({_ONE_DAY})?({_MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?![\d/.-]){_YEAR}",
                  lambda m: written(m[0], m[1], int(m[3]), month_of(m[2]), m[4]) if re.search("[a-z]", m[2], re.IGNORECASE) else m[0], text, flags=re.IGNORECASE)
