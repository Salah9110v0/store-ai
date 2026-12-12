import base64
import json
import mimetypes
import os
import shutil
from typing import Any, Dict, Optional

from backend.app_paths import get_app_root, get_user_data_dir


DEFAULT_COMPANY_NAME = "لوحة إدارة المتجر الذكية"
DEFAULT_SUBTITLE = "Store AI Executive Assistant"
ALLOWED_LOGO_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


class BrandingManager:
    """إدارة الهوية التجارية للعميل (الاسم والشعار المخصص في الواجهة والتقارير)"""

    def __init__(self, data_dir: Optional[str] = None):
        self.data_dir = data_dir or get_user_data_dir()
        os.makedirs(self.data_dir, exist_ok=True)
        self.config_path = os.path.join(self.data_dir, "branding.json")

    def _default_logo_path(self) -> str:
        candidates = [
            os.path.join(get_app_root(), "web_ui", "assets", "app_icon.png"),
            os.path.join(get_app_root(), "_internal", "web_ui", "assets", "app_icon.png"),
        ]
        return next((p for p in candidates if os.path.exists(p)), "")

    def get_branding(self) -> Dict[str, Any]:
        """استرجاع إعدادات الهوية التجارية مع رابط Data URL آمن للواجهة"""
        data: Dict[str, Any] = {
            "company_name": "",
            "subtitle": "",
            "logo_path": "",
            "watermark_text": "",
        }
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    data.update({k: str(loaded.get(k, "") or "") for k in data})
            except Exception:
                pass

        logo_path = data.get("logo_path", "")
        has_custom_logo = bool(logo_path and os.path.exists(logo_path))
        effective_logo = logo_path if has_custom_logo else self._default_logo_path()
        logo_data_url = self._encode_image_data_url(logo_path) if has_custom_logo else ""

        company_name = data["company_name"].strip()
        subtitle = data["subtitle"].strip()
        watermark = data["watermark_text"].strip() or (company_name or "AI Store Manager | مساعد المدير الذكي")

        return {
            "company_name": company_name,
            "subtitle": subtitle,
            "effective_title": company_name or DEFAULT_COMPANY_NAME,
            "effective_subtitle": subtitle or DEFAULT_SUBTITLE,
            "logo_path": logo_path if has_custom_logo else "",
            "effective_logo_path": effective_logo,
            "has_custom_logo": has_custom_logo,
            "logo_data_url": logo_data_url,
            "watermark_text": watermark,
            "is_customized": bool(company_name or subtitle or has_custom_logo or data["watermark_text"].strip()),
        }

    def save_branding(
        self,
        company_name: str = "",
        subtitle: str = "",
        logo_source_path: Optional[str] = None,
        watermark_text: str = "",
        clear_logo: bool = False,
    ) -> Dict[str, Any]:
        """حفظ اسم الشركة ونسخ شعار العميل إلى مجلد بيانات التطبيق الآمن"""
        current = self.get_branding()
        saved_logo = "" if clear_logo else current.get("logo_path", "")

        if logo_source_path:
            src = str(logo_source_path).strip()
            if not os.path.exists(src):
                return {"success": False, "error": "ملف الشعار المحدد غير موجود."}
            ext = os.path.splitext(src)[1].lower()
            if ext not in ALLOWED_LOGO_EXTS:
                return {"success": False, "error": "صيغة الشعار غير مدعومة. يرجى اختيار صورة PNG أو JPG."}
            target_ext = ".png" if ext in (".webp", ".bmp") else ext
            dest_path = os.path.join(self.data_dir, f"custom_brand_logo{target_ext}")
            try:
                if ext in (".webp", ".bmp"):
                    from PIL import Image
                    with Image.open(src) as img:
                        img.convert("RGBA").save(dest_path, format="PNG")
                else:
                    if os.path.abspath(src) != os.path.abspath(dest_path):
                        shutil.copy2(src, dest_path)
                # حذف أي شعار سابق بامتداد مختلف
                for old_ext in (".png", ".jpg", ".jpeg"):
                    old_candidate = os.path.join(self.data_dir, f"custom_brand_logo{old_ext}")
                    if old_candidate != dest_path and os.path.exists(old_candidate):
                        try:
                            os.remove(old_candidate)
                        except OSError:
                            pass
                saved_logo = dest_path
            except Exception as e:
                return {"success": False, "error": f"تعذر حفظ ملف الشعار: {str(e)}"}

        if clear_logo and current.get("logo_path") and os.path.exists(current["logo_path"]):
            try:
                os.remove(current["logo_path"])
            except OSError:
                pass

        payload = {
            "company_name": str(company_name or "").strip()[:80],
            "subtitle": str(subtitle or "").strip()[:100],
            "logo_path": saved_logo,
            "watermark_text": str(watermark_text or "").strip()[:90],
        }
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except Exception as e:
            return {"success": False, "error": f"تعذر حفظ إعدادات الهوية: {str(e)}"}

        res = self.get_branding()
        res["success"] = True
        res["message"] = "تم حفظ هوية الشركة والشعار بنجاح."
        return res

    def reset_branding(self) -> Dict[str, Any]:
        """إعادة الهوية التجارية إلى الوضع الافتراضي"""
        return self.save_branding(company_name="", subtitle="", watermark_text="", clear_logo=True)

    @staticmethod
    def _encode_image_data_url(path: str) -> str:
        if not path or not os.path.exists(path):
            return ""
        try:
            mime, _ = mimetypes.guess_type(path)
            if not mime or not mime.startswith("image/"):
                mime = "image/png"
            with open(path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("ascii")
            return f"data:{mime};base64,{b64}"
        except Exception:
            return ""
