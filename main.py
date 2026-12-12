"""
نظام إدارة المتاجر الذكي - نقطة الانطلاق الرئيسية (AI Store Manager)
الواجهة الحديثة السلسة بتصميم Apple macOS Sequoia / iPadOS Fluid Dark
مدعومة بـ PyWebView (Chromium WebView2) ومحركات الذكاء الاصطناعي المحلية 100%
"""
import sys
import os
import subprocess
import urllib.request

# إضافة المسار الحالي لمسارات بايثون
if getattr(sys, 'frozen', False):
    current_dir = os.path.dirname(os.path.abspath(sys.executable))
else:
    current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, current_dir)

from backend.app_paths import configure_utf8_streams

configure_utf8_streams()

def ensure_ai_engine():
    """التحقق التلقائي من توفر نموذج Qwen 2.5 (3B) المدمج أو خادم Ollama المحلي"""
    models_dir = os.path.join(current_dir, "models")
    if os.path.exists(models_dir):
        gguf_files = [f for f in os.listdir(models_dir) if f.endswith(".gguf") and os.path.getsize(os.path.join(models_dir, f)) > 1000000]
        if gguf_files:
            print(f"🟢 محرك الذكاء الاصطناعي المدمج جاهز: {gguf_files[0]} عبر Llama-CPP (بدون Ollama).")
            return

    # إذا لم يكن ملف GGUF موجوداً، يتم فحص Ollama كخيار بديل
    try:
        req = urllib.request.urlopen("http://localhost:11434/", timeout=1)
        if req.status == 200:
            print("🟢 سيرفر الذكاء الاصطناعي المحلي (Ollama) متصل كخيار احتياطي.")
            return
    except Exception:
        pass

    ollama_path = os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
    if os.path.exists(ollama_path):
        print("⚡ تشغيل خادم Ollama الاحتياطي في الخلفية...")
        try:
            subprocess.Popen([ollama_path, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            print(f"تنبيه تشغيل الخادم: {e}")
    else:
        print("⚡ يعمل التطبيق حالياً عبر المحرك الذاتي فائق السرعة (Native Local Engine).")

def _show_startup_error(title: str, message: str):
    """عرض رسالة خطأ واضحة عبر نافذة نظام أصلية دون تعطل غير معالج"""
    print(f"[StoreAI Startup Error] {title}: {message}")
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(title, message)
        root.destroy()
    except Exception:
        pass


def main():
    print("=" * 70)
    print("🚀 جاري تشغيل تطبيق مساعد المدير الذكي (AI Store Manager)...")
    print("✨ الواجهة الحديثة السلسة فائقة السرعة بتصميم Apple Fluid Dark")
    print("📍 نظام الربط الشامل بمراكز البيانات والذكاء الاصطناعي المحلي 100%")
    print("=" * 70)

    # التحقق من محرك الذكاء الاصطناعي (المدمج أولاً ثم Ollama)
    ensure_ai_engine()

    # خيار تشغيل واجهة Tkinter القديمة في حال تمرير المعامل --legacy
    if "--legacy" in sys.argv or "--tkinter" in sys.argv:
        try:
            from gui.app import StoreManagerApp
            print("ℹ️ تشغيل الواجهة الكلاسيكية (Tkinter)...")
            app = StoreManagerApp()
            app.mainloop()
        except ImportError:
            _show_startup_error(
                "الوضع الكلاسيكي غير متاح",
                "تم اعتماد الواجهة الحديثة (PyWebView) فقط وإزالة واجهة Tkinter القديمة (--legacy).\nيرجى تشغيل التطبيق بدون معامل --legacy."
            )
        return

    # تشغيل الواجهة الحديثة PyWebView
    try:
        import webview
        from backend.api_bridge import StoreAPIBridge
        configure_utf8_streams()

        bridge = StoreAPIBridge()
        html_candidates = [
            os.path.join(current_dir, "web_ui", "index.html"),
            os.path.join(current_dir, "_internal", "web_ui", "index.html"),
            os.path.join(getattr(sys, '_MEIPASS', ''), "web_ui", "index.html") if getattr(sys, 'frozen', False) else ""
        ]
        html_file = next((h for h in html_candidates if h and os.path.exists(h)), html_candidates[0])

        # إنشاء النافذة الحديثة (تبدأ في وضع ملء الشاشة Maximized افتراضياً)
        window = webview.create_window(
            title="نظام إدارة المتاجر الذكي | مساعد المدير العام بالذكاء الاصطناعي (AI Store Manager)",
            url=html_file,
            js_api=bridge,
            width=1440,
            height=900,
            min_size=(1080, 700),
            background_color="#080a0f",
            easy_drag=True,
            maximized=True
        )
        bridge.set_window(window)

        # بدء تشغيل محرك العرض
        webview.start(debug=False)

    except Exception as e:
        print(f"⚠️ تعذر تشغيل الواجهة الحديثة WebView2: {e}")
        try:
            from gui.app import StoreManagerApp
            app = StoreManagerApp()
            app.mainloop()
        except ImportError:
            _show_startup_error(
                "تعذر تشغيل واجهة التطبيق",
                f"تعذر تشغيل محرك العرض الحديث WebView2:\n{e}\n\nيرجى التأكد من تثبيت Microsoft Edge WebView2 Runtime ثم إعادة المحاولة."
            )

if __name__ == "__main__":
    main()
