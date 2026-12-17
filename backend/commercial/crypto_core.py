"""The manager's PIN (PBKDF2-HMAC-SHA256) and the words that mark a cost or profit column."""
import hashlib
import hmac

SENSITIVE_COL_TOKENS = (
    "cost_price",
    "cost",
    "unit_cost",
    "margin",
    "profit",
    "gross_profit",
    "net_profit",
    "تكلفة",
    "رأس المال",
    "الربح",
    "هامش",
)


def hash_pin_core(pin: str, salt_hex: str) -> str:
    """تشفير رمز PIN باستخدام PBKDF2-HMAC-SHA256 بمئة ألف دورة"""
    try:
        salt_bytes = bytes.fromhex((salt_hex or "").strip())
    except ValueError:
        return ""
    dk = hashlib.pbkdf2_hmac("sha256", (pin or "").encode("utf-8"), salt_bytes, 100_000)
    return dk.hex()


def verify_pin_core(pin: str, salt_hex: str, expected_hex: str) -> bool:
    """التحقق من تطابق رمز PIN المدخل مع البصمة المخزنة"""
    expected = (expected_hex or "").strip().lower()
    if not expected:
        return False
    candidate = hash_pin_core(pin, salt_hex)
    if not candidate:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def is_sensitive_column_core(col_name: str) -> bool:
    """تحديد ما إذا كان اسم العمود يحتوي على بيانات تكلفة أو ربح حساسة"""
    low = str(col_name or "").strip().lower()
    return any(tok in low for tok in SENSITIVE_COL_TOKENS)
