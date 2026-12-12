import re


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
