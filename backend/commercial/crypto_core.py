import hashlib
import hmac

_LICENSE_SALT_PARTS = ("StoreAI", "Commercial", "2026", "HMAC", "V1")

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


def _signing_secret() -> bytes:
    raw = "|".join(_LICENSE_SALT_PARTS) + "::JordanRetailAI"
    return hashlib.sha256(raw.encode("utf-8")).digest()


def compute_hwid_digest(node_name: str, machine_arch: str, mac_node: str, machine_guid: str) -> str:
    """حساب بصمة الجهاز الحتمية بصيغة XXXX-XXXX-XXXX-XXXX"""
    parts = [node_name or "host", machine_arch or "arch", mac_node]
    if machine_guid:
        parts.append(machine_guid)
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest().upper()
    return f"{digest[:4]}-{digest[4:8]}-{digest[8:12]}-{digest[12:16]}"


def generate_license_key_core(hwid: str, plan: str) -> str:
    """توليد مفتاح تفعيل تجاري موقّع بـ HMAC-SHA256"""
    clean_hwid = (hwid or "").strip().upper()
    clean_plan = (plan or "PRO").strip().upper()[:4] or "PRO"
    msg = f"{clean_hwid}|{clean_plan}".encode("utf-8")
    sig = hmac.new(_signing_secret(), msg, hashlib.sha256).hexdigest().upper()
    return f"STAI-{clean_plan}-{sig[:4]}-{sig[4:8]}-{sig[8:12]}-{sig[12:16]}"


def verify_license_key_core(hwid: str, key: str) -> bool:
    """التحقق بالزمن الثابت من صحة مفتاح التفعيل مقابل بصمة الجهاز"""
    cleaned = (key or "").strip().upper()
    parts = cleaned.split("-")
    if len(parts) != 6 or parts[0] != "STAI" or not parts[1]:
        return False
    expected = generate_license_key_core(hwid, parts[1])
    return hmac.compare_digest(cleaned.encode("utf-8"), expected.encode("utf-8"))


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
