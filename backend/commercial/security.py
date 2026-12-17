"""The manager's PIN: hides cost and profit from whoever sits at the computer until it is typed."""
import json
import os
import re
import secrets
from functools import lru_cache
from typing import Any, Dict, List, Optional

from backend.app_paths import get_user_data_dir
from backend.commercial.crypto_core import hash_pin_core, is_sensitive_column_core, verify_pin_core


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
