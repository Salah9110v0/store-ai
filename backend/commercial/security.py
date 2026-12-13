import json
import os
import re
from functools import lru_cache
import platform
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from backend.app_paths import get_user_data_dir

try:
    from backend.commercial.crypto_core_rs import (
        compute_hwid_digest,
        generate_license_key_core,
        verify_license_key_core,
        hash_pin_core,
        verify_pin_core,
        is_sensitive_column_core,
    )
    CRYPTO_BACKEND = "rust_native"
except ImportError:
    from backend.commercial.crypto_core import (
        compute_hwid_digest,
        generate_license_key_core,
        verify_license_key_core,
        hash_pin_core,
        verify_pin_core,
        is_sensitive_column_core,
    )
    CRYPTO_BACKEND = "python_fallback"


DEFAULT_TRIAL_DAYS = 14
LICENSE_REQUIRED = False  # off while the app is being developed; True brings back the trial and the activation key


class LicenseManager:
    """نظام ترخيص تجاري أوفلاين مرتبط ببصمة الجهاز (HWID) مع فترة تجريبية"""

    def __init__(self, data_dir: Optional[str] = None, trial_days: int = DEFAULT_TRIAL_DAYS):
        self.data_dir = data_dir or get_user_data_dir()
        os.makedirs(self.data_dir, exist_ok=True)
        self.license_path = os.path.join(self.data_dir, "license.json")
        self.trial_days = max(1, int(trial_days))

    @staticmethod
    def get_machine_hwid() -> str:
        """حساب بصمة الجهاز الحتمية لربط الترخيص بالجهاز دون إنترنت"""
        guid_val = ""
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
                guid, _ = winreg.QueryValueEx(key, "MachineGuid")
                if guid:
                    guid_val = str(guid)
        except Exception:
            pass
        return compute_hwid_digest(
            platform.node() or "host",
            platform.machine() or "arch",
            str(uuid.getnode()),
            guid_val,
        )

    @staticmethod
    def generate_license_key(hwid: str, plan: str = "PRO") -> str:
        """توليد مفتاح تفعيل صالح لجهاز العميل (للمطور عند تسليم النسخة)"""
        return generate_license_key_core(str(hwid or ""), str(plan or "PRO"))

    @classmethod
    def verify_license_key(cls, hwid: str, key: str) -> Dict[str, Any]:
        """التحقق الرياضي الأوفلاين من صحة مفتاح التفعيل عبر نواة Rust المجمّعة"""
        cleaned = (key or "").strip().upper()
        parts = cleaned.split("-")
        if len(parts) != 6 or parts[0] != "STAI" or not parts[1]:
            return {"valid": False, "error": "صيغة مفتاح التفعيل غير صحيحة (المتوقع: STAI-PLAN-XXXX-XXXX-XXXX-XXXX)."}
        if not verify_license_key_core(str(hwid or ""), cleaned):
            return {"valid": False, "error": "مفتاح التفعيل غير مطابق لبصمة هذا الجهاز أو غير صالح."}
        return {"valid": True, "plan": parts[1], "key": cleaned}

    def _load_or_init_record(self) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        if os.path.exists(self.license_path):
            try:
                with open(self.license_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and data.get("trial_started_at"):
                    return data
            except Exception:
                pass
        record = {
            "trial_started_at": now.isoformat(),
            "license_key": "",
            "customer_name": "",
            "plan": "TRIAL",
            "activated_at": "",
        }
        self._save_record(record)
        return record

    def _save_record(self, record: Dict[str, Any]) -> None:
        with open(self.license_path, "w", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False, indent=2)

    def get_status(self) -> Dict[str, Any]:
        """إرجاع حالة الترخيص الحالية وبصمة الجهاز والأيام المتبقية"""
        hwid = self.get_machine_hwid()
        rec = self._load_or_init_record()
        saved_key = str(rec.get("license_key") or "").strip()

        if saved_key:
            check = self.verify_license_key(hwid, saved_key)
            if check["valid"]:
                return {
                    "hwid": hwid,
                    "status": "activated",
                    "is_active": True,
                    "is_activated": True,
                    "plan": check["plan"],
                    "customer_name": rec.get("customer_name", ""),
                    "trial_days_left": 0,
                    "label": f"مرخص ({check['plan']})",
                    "color": "#30D158",
                }

        if not LICENSE_REQUIRED:
            return {
                "hwid": hwid,
                "status": "open",
                "is_active": True,
                "is_activated": False,
                "plan": "DEV",
                "customer_name": rec.get("customer_name", ""),
                "trial_days_left": 0,
                "label": "نسخة تطوير بدون تفعيل",
                "color": "#30D158",
            }

        try:
            started = datetime.fromisoformat(rec["trial_started_at"])
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
        except Exception:
            started = datetime.now(timezone.utc)

        elapsed_days = max(0, (datetime.now(timezone.utc) - started).days)
        days_left = max(0, self.trial_days - elapsed_days)
        is_trial_active = days_left > 0

        return {
            "hwid": hwid,
            "status": "trial" if is_trial_active else "expired",
            "is_active": is_trial_active,
            "is_activated": False,
            "plan": "TRIAL",
            "customer_name": rec.get("customer_name", ""),
            "trial_days_left": days_left,
            "label": f"نسخة تجريبية ({days_left} يوم متبقي)" if is_trial_active else "انتهت الفترة التجريبية",
            "color": "#0A84FF" if is_trial_active else "#FF453A",
        }

    def activate(self, license_key: str, customer_name: str = "") -> Dict[str, Any]:
        """تفعيل النسخة بمفتاح العميل وحفظها محلياً"""
        hwid = self.get_machine_hwid()
        check = self.verify_license_key(hwid, license_key)
        if not check["valid"]:
            return {"success": False, "error": check["error"], "hwid": hwid}

        rec = self._load_or_init_record()
        rec["license_key"] = check["key"]
        rec["plan"] = check["plan"]
        rec["customer_name"] = str(customer_name or "").strip()[:80]
        rec["activated_at"] = datetime.now(timezone.utc).isoformat()
        self._save_record(rec)
        status = self.get_status()
        status["success"] = True
        status["message"] = f"تم تفعيل النسخة التجارية بنجاح ({check['plan']})."
        return status


_SENSITIVE_WORDS = re.compile(r"\b(?:cost|profit|margin|wholesale|salary|salaries|wages?|payroll|(?:purchase|buy|buying) price|bas(?:ic|e) sales|(?:ال)?(?:راتب|رواتب|اجور|معاش|معاشات))\b")


@lru_cache(maxsize=20000)
def _short_name_is_sensitive(name: str) -> bool:
    """Cost, profit and pay columns under the shortened names of other programs."""
    if len(name) > 80:  # a whole query, its columns are looked up one by one
        return False
    from backend.table_importer import full_words
    return bool(_SENSITIVE_WORDS.search(full_words(name)))


class PrivacyPinManager:
    """وضع خصوصية المدير (PIN) لإخفاء أسعار التكلفة وهوامش الربح عن الموظفين"""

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

    def __init__(self, data_dir: Optional[str] = None):
        self.data_dir = data_dir or get_user_data_dir()
        os.makedirs(self.data_dir, exist_ok=True)
        self.pin_path = os.path.join(self.data_dir, "privacy_pin.json")
        self._unlocked_in_session = False

    @staticmethod
    def _hash_pin(pin: str, salt_hex: str) -> str:
        return hash_pin_core(str(pin or ""), str(salt_hex or ""))

    def _load(self) -> Dict[str, Any]:
        if os.path.exists(self.pin_path):
            try:
                with open(self.pin_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {"enabled": False, "salt": "", "hash": ""}

    def _save(self, payload: Dict[str, Any]) -> None:
        with open(self.pin_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

    def get_status(self) -> Dict[str, Any]:
        cfg = self._load()
        enabled = bool(cfg.get("enabled") and cfg.get("hash"))
        locked = enabled and not self._unlocked_in_session
        return {
            "enabled": enabled,
            "locked": locked,
            "unlocked": not locked,
            "label": "وضع الموظف (التكلفة مخفية)" if locked else ("وضع المدير مفتوح" if enabled else "القفل غير مفعل"),
        }

    def is_locked(self) -> bool:
        return self.get_status()["locked"]

    def setup_pin(self, new_pin: str, current_pin: str = "") -> Dict[str, Any]:
        clean = str(new_pin or "").strip()
        if not clean.isdigit() or not (4 <= len(clean) <= 8):
            return {"success": False, "error": "يجب أن يتكون رمز PIN من 4 إلى 8 أرقام فقط."}

        cfg = self._load()
        if cfg.get("enabled") and cfg.get("hash") and not self._unlocked_in_session:
            if not self._verify_raw(cfg, str(current_pin or "").strip()):
                return {"success": False, "error": "رمز PIN الحالي غير صحيح."}

        salt_hex = secrets.token_hex(16)
        self._save({
            "enabled": True,
            "salt": salt_hex,
            "hash": self._hash_pin(clean, salt_hex),
        })
        self._unlocked_in_session = True
        res = self.get_status()
        res["success"] = True
        res["message"] = "تم تفعيل رمز حماية بيانات التكلفة والربحية بنجاح."
        return res

    @classmethod
    def _verify_raw(cls, cfg: Dict[str, Any], pin: str) -> bool:
        if not cfg.get("hash") or not cfg.get("salt"):
            return False
        return verify_pin_core(str(pin or ""), str(cfg["salt"]), str(cfg["hash"]))

    def unlock(self, pin: str) -> Dict[str, Any]:
        cfg = self._load()
        if not cfg.get("enabled"):
            self._unlocked_in_session = True
            res = self.get_status()
            res["success"] = True
            return res
        if not self._verify_raw(cfg, str(pin or "").strip()):
            return {"success": False, "error": "رمز PIN غير صحيح.", **self.get_status()}
        self._unlocked_in_session = True
        res = self.get_status()
        res["success"] = True
        res["message"] = "تم فتح وضع المدير لعرض التكاليف والأرباح."
        return res

    def lock(self) -> Dict[str, Any]:
        self._unlocked_in_session = False
        res = self.get_status()
        res["success"] = True
        res["message"] = "تم قفل بيانات التكلفة وهوامش الربح."
        return res

    def disable_pin(self, current_pin: str) -> Dict[str, Any]:
        cfg = self._load()
        if cfg.get("enabled") and not self._verify_raw(cfg, str(current_pin or "").strip()):
            return {"success": False, "error": "يرجى إدخال رمز PIN الصحيح لإلغاء القفل."}
        self._save({"enabled": False, "salt": "", "hash": ""})
        self._unlocked_in_session = False
        res = self.get_status()
        res["success"] = True
        res["message"] = "تم إيقاف قفل خصوصية المدير."
        return res

    # تسميات إضافية شائعة في جداول المحلات لا يغطيها الفحص الأساسي
    EXTRA_SENSITIVE_TOKENS = ("ربح", "أرباح", "ارباح", "كلفة", "كلفه", "رأس_المال", "سعر_الشراء", "سعر الشراء", "purchase_price", "buy_price", "wholesale")

    @classmethod
    def is_sensitive_column(cls, col_name: str) -> bool:
        low = str(col_name or "").strip().lower()
        return is_sensitive_column_core(low) or any(tok in low for tok in cls.EXTRA_SENSITIVE_TOKENS) or _short_name_is_sensitive(low if " " in low else str(col_name))

    @classmethod
    def sql_reads_sensitive(cls, sql: str, tables: Dict[str, List[str]]) -> bool:
        """هل يقرأ الاستعلام عمود تكلفة أو ربح، ولو داخل عملية حسابية أو عبر SELECT *؟

        tables: اسم كل جدول وأعمدته. إذا لم يُعرف الجدول المقصود بـ * نعتبره حساساً.
        """
        text = re.sub(r"'(?:''|[^'])*'", "''", str(sql or "")).lower()
        if cls.is_sensitive_column(text):
            return True
        used = [cols for name, cols in tables.items() if str(name).lower() in text]
        if any(cls.is_sensitive_column(c) and re.search(rf"(?<!\w){re.escape(str(c).lower())}(?!\w)", text) for cols in used for c in cols):
            return True  # names such as CstPrc or BasicSal
        if not re.search(r"(?:\bselect|\bdistinct|\ball|\btop\s*\(?\d+\)?|,|\.)\s*\*", text):
            return False
        return not used or any(cls.is_sensitive_column(c) for cols in used for c in cols)

    def mask_low_stock_items(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not self.is_locked():
            return items
        masked = []
        for it in items:
            copy_it = dict(it)
            for k in list(copy_it.keys()):
                if self.is_sensitive_column(k):
                    copy_it[k] = "••••"
            masked.append(copy_it)
        return masked

    def mask_table_response(self, columns: List[str], rows: List[List[Any]]) -> tuple:
        if not self.is_locked():
            return columns, rows
        sens_idx = {idx for idx, c in enumerate(columns) if self.is_sensitive_column(c)}
        if not sens_idx:
            return columns, rows
        masked_rows = []
        for row in rows:
            new_row = ["••••" if idx in sens_idx else val for idx, val in enumerate(row)]
            masked_rows.append(new_row)
        return columns, masked_rows
