import os
import json
import re
from datetime import datetime
from typing import List, Dict, Any, Optional
from backend.app_paths import get_default_sessions_path

MAX_STORED_DATA_ROWS = 50


def _trim_payload_for_storage(payload: Optional[Dict[str, Any]], max_rows: int = MAX_STORED_DATA_ROWS) -> Optional[Dict[str, Any]]:
    """تقليص الصفوف المكررة والبيانات الضخمة عند الحفظ لمنع تضخم ملف الجلسات"""
    if payload is None or not isinstance(payload, dict):
        return payload
    stored = dict(payload)

    data = stored.get("data")
    if isinstance(data, list) and len(data) > max_rows:
        stored.setdefault("original_row_count", len(data))
        stored["data"] = data[:max_rows]
        stored["data_truncated"] = True

    table_rows = stored.get("table_rows")
    if isinstance(table_rows, list) and len(table_rows) > max_rows:
        stored.setdefault("original_row_count", len(table_rows))
        stored["table_rows"] = table_rows[:max_rows]
        stored["table_truncated"] = True

    chart_data = stored.get("chart_data")
    if isinstance(chart_data, dict):
        chart_copy = dict(chart_data)
        if isinstance(chart_copy.get("labels"), list) and len(chart_copy["labels"]) > max_rows:
            chart_copy["labels"] = chart_copy["labels"][:max_rows]
        if isinstance(chart_copy.get("data"), list) and len(chart_copy["data"]) > max_rows:
            chart_copy["data"] = chart_copy["data"][:max_rows]
        stored["chart_data"] = chart_copy

    return stored


class ChatSessionManager:
    """
    مدير جلسات المحادثة وحفظ السجلات محلياً:
    - حفظ واسترجاع الجلسات المتعددة كلياً
    - التسمية التلقائية الذكية بناءً على أول سؤال
    - دعم التبديل السلس بين المحادثات السابقة
    - حذف جلسة محددة أو مسح السجل بالكامل
    """
    def __init__(self, storage_path: Optional[str] = None):
        self.storage_path = storage_path or get_default_sessions_path()
        self.sessions: List[Dict[str, Any]] = []
        self.active_session_id: Optional[str] = None
        self.load_sessions()

    def load_sessions(self):
        """تحميل الجلسات من ملف JSON المحلي أو إنشاء جلسة أولى"""
        if os.path.exists(self.storage_path):
            try:
                with open(self.storage_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.sessions = data.get("sessions", [])
                    self.active_session_id = data.get("active_session_id", None)
            except Exception as e:
                print(f"Note loading chat sessions: {e}")
                self.sessions = []
                self.active_session_id = None

        if not self.sessions:
            self.create_new_session("جلسة العمل الافتراضية")

        if not self.active_session_id or not any(s["id"] == self.active_session_id for s in self.sessions):
            self.active_session_id = self.sessions[0]["id"]

    def save_sessions(self):
        """حفظ كافة الجلسات والسجل في الملف المحلي"""
        os.makedirs(os.path.dirname(self.storage_path), exist_ok=True)
        payload = {
            "active_session_id": self.active_session_id,
            "sessions": self.sessions
        }
        try:
            with open(self.storage_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"Error saving chat sessions: {e}")

    def create_new_session(self, title: str = "محادثة جديدة") -> str:
        """إنشاء جلسة محادثة جديدة وتفعيلها"""
        now = datetime.now()
        session_id = f"session_{now.strftime('%Y%m%d_%H%M%S_%f')[:18]}"
        session_obj = {
            "id": session_id,
            "title": title,
            "created_at": now.strftime("%Y-%m-%d %H:%M"),
            "updated_at": now.strftime("%Y-%m-%d %H:%M"),
            "messages": []
        }
        # إدراج الجلسة الجديدة في بداية القائمة
        self.sessions.insert(0, session_obj)
        self.active_session_id = session_id
        self.save_sessions()
        return session_id

    def get_all_sessions(self) -> List[Dict[str, Any]]:
        """إرجاع ملخص بكافة الجلسات مرتبة من الأحدث إلى الأقدم"""
        summary = []
        for s in self.sessions:
            summary.append({
                "id": s["id"],
                "title": s.get("title", "محادثة بدون عنوان"),
                "created_at": s.get("created_at", ""),
                "updated_at": s.get("updated_at", ""),
                "message_count": len(s.get("messages", [])),
                "is_active": (s["id"] == self.active_session_id)
            })
        return summary

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """الحصول على تفاصيل ورسائل جلسة معينة"""
        for s in self.sessions:
            if s["id"] == session_id:
                return s
        return None

    def get_active_session(self) -> Optional[Dict[str, Any]]:
        """الحصول على الجلسة النشطة حالياً"""
        return self.get_session(self.active_session_id)

    def set_active_session(self, session_id: str) -> bool:
        """تغيير الجلسة النشطة"""
        if any(s["id"] == session_id for s in self.sessions):
            self.active_session_id = session_id
            self.save_sessions()
            return True
        return False

    def auto_generate_title(self, prompt: str) -> str:
        """توليد عنوان ذكي ومختصر للجلسة مستوحى من نص السؤال لأي مجال بيانات"""
        p = prompt.strip()
        clean = re.sub(r'[؟?!\.,،]', '', p).strip()

        if any(k in clean for k in ["اكثر مبيعا", "أكثر مبيعا", "بعناه اكثر", "بعناه أكثر", "توب", "افضل صنف", "أفضل صنف", "احسن صنف", "أحسن صنف"]):
            return "تقرير الأكثر مبيعاً"
        if any(k in clean for k in ["نواقص", "ناقص", "نفاد"]):
            return "كشف النواقص وحد الأمان"
        if any(k in clean for k in ["جرد", "كامل", "شامل"]) and len(clean.split()) <= 5:
            return "تقرير جرد شامل"
        if any(k in clean for k in ["فروع", "الفروع"]) and len(clean.split()) <= 5:
            return "تحليل وأداء الفروع"
        if any(k in clean for k in ["اقسام", "أقسام", "تصنيفات"]) and len(clean.split()) <= 5:
            return "تحليل الأقسام والتصنيفات"

        words = clean.split()
        if len(words) > 4:
            return " ".join(words[:4]) + "..."
        return clean or "استفسار إداري"

    def add_message(self, session_id: str, sender: str, text: str = "", payload: Optional[Dict[str, Any]] = None):
        """إضافة رسالة (من المدير أو من الذكاء الاصطناعي) إلى الجلسة المحددة"""
        sess = self.get_session(session_id)
        if not sess:
            return

        now = datetime.now()
        time_str = now.strftime("%H:%M")

        msg = {
            "sender": sender, # 'user' or 'ai' or 'system'
            "text": text,
            "payload": _trim_payload_for_storage(payload),
            "timestamp": time_str
        }
        sess["messages"].append(msg)
        sess["updated_at"] = now.strftime("%Y-%m-%d %H:%M")

        # تسمية الجلسة تلقائياً إذا كانت ما تزال بالاسم الافتراضي وكان المرسل هو المستخدم
        if sender == "user" and sess.get("title") in ["محادثة جديدة", "جلسة العمل الافتراضية", ""]:
            sess["title"] = self.auto_generate_title(text)

        self.save_sessions()

    def delete_session(self, session_id: str) -> bool:
        """حذف جلسة محادثة معينة"""
        self.sessions = [s for s in self.sessions if s["id"] != session_id]
        if self.active_session_id == session_id:
            if self.sessions:
                self.active_session_id = self.sessions[0]["id"]
            else:
                self.create_new_session("محادثة جديدة")
        self.save_sessions()
        return True

    def clear_all_sessions(self):
        """مسح كافة الجلسات والبدء بجلسة فارغة جديدة"""
        self.sessions = []
        self.create_new_session("محادثة جديدة")
        self.save_sessions()
