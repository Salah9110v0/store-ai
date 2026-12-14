import os
import sys
import tempfile


def get_app_root() -> str:
    """إرجاع المسار الجذري للتطبيق (للقراءة فقط: الويب والنماذج والبيانات النموذجية)"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_user_data_dir() -> str:
    """إرجاع مجلد بيانات المستخدم القابل للكتابة (config / sessions / profile)"""
    env_dir = os.environ.get("STORE_AI_DATA_DIR", "").strip()
    if env_dir:
        os.makedirs(env_dir, exist_ok=True)
        return env_dir

    if getattr(sys, "frozen", False):
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        path = os.path.join(base, "StoreAI")
        os.makedirs(path, exist_ok=True)
        return path

    dev_data = os.path.join(get_app_root(), "data")
    try:
        os.makedirs(dev_data, exist_ok=True)
        if os.access(dev_data, os.W_OK):
            return dev_data
    except OSError:
        pass

    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    fallback = os.path.join(base, "StoreAI")
    os.makedirs(fallback, exist_ok=True)
    return fallback


def get_cache_dir() -> str:
    """إرجاع مجلد الكاش المؤقت المعزول لقواعد البيانات المؤقتة (بعيداً عن مجلدات المستخدم)"""
    env_cache = os.environ.get("STORE_AI_CACHE_DIR", "").strip()
    if env_cache:
        os.makedirs(env_cache, exist_ok=True)
        return env_cache

    if os.environ.get("STORE_AI_DATA_DIR", "").strip() or getattr(sys, "frozen", False):
        cache_dir = os.path.join(get_user_data_dir(), "cache")
    else:
        cache_dir = os.path.join(tempfile.gettempdir(), "StoreAI_cache")

    os.makedirs(cache_dir, exist_ok=True)
    return cache_dir


def get_large_cache_dir(source: str) -> str:
    """مكان نسخة الملف الكبير: بجانب الملف إذا كان على قرص غير قرص ويندوز، حتى ما يتعب قرص النظام ويعبّي"""
    default = get_cache_dir()
    drive = os.path.splitdrive(os.path.abspath(source))[0].lower()
    system = os.environ.get("SystemDrive", "C:").lower()
    if os.environ.get("STORE_AI_CACHE_DIR", "").strip() or len(drive) != 2 or drive == system:
        return default
    folder = os.path.join(os.path.dirname(os.path.abspath(source)), "StoreAI_cache")
    try:
        os.makedirs(folder, exist_ok=True)
        probe = os.path.join(folder, ".write")
        with open(probe, "w"):
            pass
        os.remove(probe)
        return folder
    except OSError:
        return default  # فلاشة للقراءة فقط مثلاً


def get_default_config_path() -> str:
    """المسار الافتراضي لملف config.json القابل للكتابة"""
    if os.environ.get("STORE_AI_DATA_DIR", "").strip() or getattr(sys, "frozen", False):
        return os.path.join(get_user_data_dir(), "config.json")
    return os.path.join(get_app_root(), "config.json")


def get_default_sessions_path() -> str:
    """المسار الافتراضي لسجل المحادثات chat_sessions.json"""
    return os.path.join(get_user_data_dir(), "chat_sessions.json")


def get_default_profile_path() -> str:
    """المسار الافتراضي لملف توصيف قاعدة البيانات data_profile.json"""
    return os.path.join(get_user_data_dir(), "data_profile.json")


def configure_utf8_streams() -> None:
    """Force UTF-8 stdout/stderr encoding with replacement to prevent Windows charmap crashes."""
    import io

    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is None:
            try:
                setattr(sys, stream_name, open(os.devnull, "w", encoding="utf-8", errors="replace"))
            except Exception:
                pass
            continue
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
            elif hasattr(stream, "buffer"):
                setattr(sys, stream_name, io.TextIOWrapper(stream.buffer, encoding="utf-8", errors="replace"))
        except Exception:
            try:
                setattr(sys, stream_name, open(os.devnull, "w", encoding="utf-8", errors="replace"))
            except Exception:
                pass
