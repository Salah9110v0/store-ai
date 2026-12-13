import hashlib
import os
import re
import json
import sqlite3
import threading
import time
import pandas as pd
from typing import Dict, Any, List, Tuple, Optional
import sqlalchemy
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import OperationalError
from backend.database_mapper import database_fingerprint, is_secret, map_database
from backend.table_importer import ImportedTable, import_file
from backend.app_paths import get_app_root, get_cache_dir, get_default_config_path

CONFIG_FILE = get_default_config_path()
DEFAULT_SQLITE_PATH = os.path.join(get_app_root(), "data", "pc_store.db")


def escape_sql_literal(val: Any) -> str:
    """هروب علامة الاقتباس المفردة داخل القيم النصية لمنع كسر صياغة SQL أو الحقن"""
    if val is None:
        return ""
    return str(val).replace("'", "''")


def _strip_sql_literals_and_identifiers(sql: str) -> str:
    """استبدال النصوص والأسماء المحاطة قبل الفحص الأمني لتجنب الإنذار الكاذب أو الالتفاف"""
    masked = re.sub(r"'(?:''|[^'])*'", "''", sql)
    masked = re.sub(r'"(?:""|[^"])*"', '""', masked)
    masked = re.sub(r"\[[^\]]*\]", "[]", masked)
    return masked


def validate_read_only_sql(query: str) -> Tuple[str, str]:
    """التحقق الصارم من أن الاستعلام للقراءة فقط (SELECT أو WITH ... SELECT) وخالٍ من تعدد الجمل والحقن"""
    if not query or not str(query).strip():
        return "", "خطأ أمان: الاستعلام فارغ."

    clean_query = str(query).strip()
    if clean_query.endswith(";"):
        clean_query = clean_query[:-1].strip()

    masked = _strip_sql_literals_and_identifiers(clean_query)

    if "--" in masked or "/*" in masked or "*/" in masked:
        return "", "خطأ أمان: غير مسموح باستخدام التعليقات أو الرموز المخفية داخل الاستعلام."

    if ";" in masked:
        return "", "خطأ أمان: غير مسموح بتنفيذ عدة استعلامات (Multi-Statement) في طلب واحد."

    if not re.match(r"^(SELECT|WITH)\b", masked, re.IGNORECASE):
        return "", "خطأ أمان: يسمح فقط باستعلامات القراءة (SELECT / WITH) لحماية البيانات من التعديل أو الحذف."

    forbidden_pattern = (
        r"\b(DROP|DELETE|INSERT|UPDATE|ALTER|CREATE|TRUNCATE|"
        r"PRAGMA|ATTACH|DETACH|VACUUM|EXEC|EXECUTE|REPLACE(?!\s*\()|INTO|MERGE|GRANT|REVOKE)\b"
    )
    m_bad = re.search(forbidden_pattern, masked, re.IGNORECASE)
    if m_bad:
        return "", f"خطأ أمان: تم حظر الأمر لاحتوائه على تعليمة غير مسموحة ({m_bad.group(1).upper()})."

    return clean_query, ""


class UniversalDataConnector:
    """
    محرك الربط الشامل بمصادر البيانات المتعددة:
    - يدعم: SQLite (.db/.sqlite), Excel (.xlsx/.xls), CSV (.csv)
    - يدعم خوادم قواعد البيانات: Microsoft SQL Server, PostgreSQL, MySQL
    - استكشاف تلقائي ذكي للمخطط (Auto-Schema Discovery)
    - استخراج المؤشرات والمخزون والنواقص تلقائياً لأي جدول مهما كان تصميمه
    - مراقبة التغيرات اللحظية في البيانات (Live Auto-Sync)
    """
    SERVER_CHECK_SECONDS = 10  # كل كم ثانية يُسأل الخادم إذا تغيّرت بياناته
    FILE_CHECK_SECONDS = 1
    QUICK_SYNC_SECONDS = 4  # قراءة أطول من هيك تصير بالخلفية حتى ما يوقف البرنامج

    def __init__(self, config_path: Optional[str] = None):
        self.reset_state(config_path or get_default_config_path())
        self.config = self.load_config()

        # الاتصال الأولي بالمصدر المحفوظ
        self.connect()

    def reset_state(self, config_path: str = "", config: Optional[Dict[str, Any]] = None):
        """الحالة الفارغة قبل أي اتصال"""
        self.config_path = config_path
        self.config: Dict[str, Any] = config or {}
        self.engine = None  # ما تُنفَّذ عليه الأسئلة: المصدر نفسه أو النسخة المحلية المرتبة منه
        self.source_engine = None  # قاعدة بيانات المستخدم، للقراءة فقط
        self.sqlite_conn = None
        self.last_file_mtime = 0
        self.cached_schema = ""
        self.temp_sqlite_db = None
        self.imported_tables: List[Dict[str, Any]] = []
        self.sources: Dict[str, str] = {}
        self.data_version = 0  # يزيد كلما تغيّرت البيانات، وتعتمد عليه كل الحسابات المحفوظة
        self.synced_at = 0.0
        self.sync_error = ""
        self._stamp: Any = None
        self._used_tables: List[Any] = []
        self._load_seconds = 0.0
        self._checked_at = 0.0
        self._lock = threading.RLock()
        self._worker: Optional[threading.Thread] = None

    def close(self):
        """إغلاق كافة اتصالات قاعدة البيانات وتحرير أقفال الملفات بأمان"""
        if self.source_engine is not None and self.source_engine is not self.engine:
            try:
                self.source_engine.dispose()
            except Exception:
                pass
        self.source_engine = None
        self._close_answers()

    def _close_answers(self):
        if self.sqlite_conn:
            try:
                self.sqlite_conn.close()
            except Exception:
                pass
            self.sqlite_conn = None
        if self.engine:
            try:
                self.engine.dispose()
            except Exception:
                pass
            self.engine = None

    def load_config(self) -> Dict[str, Any]:
        """تحميل إعدادات الاتصال أو إنشاء إعدادات افتراضية آمنة"""
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass

        has_default_sqlite = os.path.exists(DEFAULT_SQLITE_PATH)
        default_cfg = {
            "source_type": "sqlite" if has_default_sqlite else "",
            "file_path": DEFAULT_SQLITE_PATH if has_default_sqlite else "",
            "cloud_config": {
                "db_type": "sqlserver",
                "host": "localhost",
                "port": 1433,
                "database": "",
                "username": "",
                "password": ""
            }
        }
        self.save_config(default_cfg)
        return default_cfg

    def save_config(self, cfg: Dict[str, Any]):
        """حفظ الإعدادات في ملف config.json"""
        self.config = cfg
        parent_dir = os.path.dirname(os.path.abspath(self.config_path))
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)

    def connect(self) -> Tuple[bool, str]:
        """إنشاء الاتصال بمصدر البيانات النشط مع الكشف التلقائي عن نوع الملف"""
        started = time.time()
        with self._lock:
            result = self._connect()
            self._load_seconds = time.time() - started
            return result

    def _connect(self) -> Tuple[bool, str]:
        source_type = self.config.get("source_type", "sqlite")
        path = self.config.get("file_path", "")
        
        # كشف تلقائي فائق الدقة لنوع الملف من الامتداد الحقيقي لتفادي أي خطأ
        if path and os.path.exists(path):
            ext = os.path.splitext(path)[1].lower()
            if ext == ".csv":
                source_type = "csv"
            elif ext in [".xlsx", ".xls"]:
                source_type = "excel"
            elif ext in [".db", ".sqlite", ".sqlite3"]:
                source_type = "sqlite"

        if not source_type:
            return False, "لم يتم تحديد مصدر بيانات بعد."
        
        try:
            if source_type == "sqlite":
                if not path:
                    return False, "لم يتم تحديد مسار ملف SQLite."
                if not os.path.exists(path):
                    return False, f"ملف قاعدة البيانات غير موجود: {path}"
                engine = self._sqlite_engine(path)
                self._open_database(engine, path)
                return True, "تم الاتصال بنجاح بملف SQLite المحلي."

            elif source_type in ["excel", "csv"]:
                if not path or not os.path.exists(path):
                    return False, f"الملف المحلي غير موجود: {path}"
                
                # إنشاء قاعدة بيانات SQLite مؤقتة نظيفة لتشغيل استعلامات SQL بسرعة فائقة
                stamp = self._file_stamp(path)
                self.load_tabular_file_into_sql(path, source_type)
                self._stamp = stamp
                self._after_load(path)
                return True, f"تم تحميل ملف الـ {source_type.upper()} وتحويله لقاعدة بيانات نشطة بنجاح."

            elif source_type in ["sqlserver", "postgres", "mysql"]:
                c = self.config.get("cloud_config", {})
                host = c.get("host", "localhost")
                port = c.get("port")
                db = c.get("database", "StoreDB")
                user = c.get("username", "")
                pwd = c.get("password", "")

                if source_type == "sqlserver":
                    import urllib.parse
                    driver = "ODBC Driver 18 for SQL Server"
                    try:
                        import pyodbc
                        installed = pyodbc.drivers()
                        if "ODBC Driver 18 for SQL Server" in installed:
                            driver = "ODBC Driver 18 for SQL Server"
                        elif "ODBC Driver 17 for SQL Server" in installed:
                            driver = "ODBC Driver 17 for SQL Server"
                        elif "SQL Server" in installed:
                            driver = "SQL Server"
                    except Exception:
                        pass

                    # "host\instance" يجد منفذه بنفسه، وغيره يتصل بالمنفذ المكتوب
                    server_target = host if "\\" in host or not port or int(port) == 1433 else f"{host},{port}"
                    if host.lower() in ("localhost", ".", "(local)", "127.0.0.1") and server_target == host:
                        server_target = self._local_sql_server(driver, host)

                    if not user and not pwd:
                        odbc_conn_str = f"DRIVER={{{driver}}};SERVER={server_target};DATABASE={db};Trusted_Connection=yes;TrustServerCertificate=yes;"
                    else:
                        odbc_conn_str = f"DRIVER={{{driver}}};SERVER={server_target};DATABASE={db};UID={user};PWD={{{str(pwd).replace('}', '}}')}}};TrustServerCertificate=yes;"

                    params = urllib.parse.quote_plus(odbc_conn_str)
                    conn_str = f"mssql+pyodbc:///?odbc_connect={params}"
                elif source_type == "postgres":
                    port = port or 5432
                    conn_str = URL.create("postgresql+psycopg2", user or None, pwd or None, host, int(port), db)
                elif source_type == "mysql":
                    port = port or 3306
                    conn_str = URL.create("mysql+pymysql", user or None, pwd or None, host, int(port), db, query={"charset": "utf8mb4"})
                
                engine = create_engine(conn_str, pool_pre_ping=True, pool_recycle=900)
                # فحص الاتصال
                with engine.connect() as test_conn:
                    test_conn.execute(text("SELECT 1"))
                
                self._open_database(engine)
                return True, f"تم الاتصال بنجاح بخادم {source_type.upper()} على {host}."

        except Exception as e:
            return False, f"فشل الاتصال بمصدر البيانات: {str(e)}"

        return False, "نوع مصدر بيانات غير مدعوم."

    @staticmethod
    def _local_sql_server(driver: str, host: str) -> str:
        """على نفس الجهاز: الخادم الافتراضي، أو نسخة Express إذا كانت هي المثبتة"""
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Microsoft SQL Server\Instance Names\SQL") as key:
                names = [winreg.EnumValue(key, i)[0] for i in range(winreg.QueryInfoKey(key)[1])]
            if names and "MSSQLSERVER" not in names:
                return f"{host}\\{'SQLEXPRESS' if 'SQLEXPRESS' in names else names[0]}"
        except (ImportError, OSError):
            pass
        return host

    @staticmethod
    def _sqlite_engine(path: str, read_only: bool = True):
        """قاعدة المستخدم تُفتح للقراءة فقط حتى لا يتأثر برنامجه"""
        full = os.path.abspath(path).replace("\\", "/")
        if read_only:
            from urllib.parse import quote
            engine = create_engine(f"sqlite:///file:{quote(full)}?mode=ro&uri=true")
            try:
                with engine.connect() as conn:
                    conn.execute(text("SELECT name FROM sqlite_master LIMIT 1"))
                return engine
            except Exception:
                engine.dispose()  # ملف WAL على قرص لا يسمح بالفتح للقراءة فقط
        return create_engine(f"sqlite:///{full}")

    def _open_database(self, engine, path: str = ""):
        """يفهم قاعدة البيانات ويجهّز ما تُنفَّذ عليه الأسئلة: القاعدة نفسها إذا كان شكلها معروفاً، أو نسخة محلية مرتبة"""
        stamp = self._file_stamp(path) if path else None
        mapped = None
        if not self._is_known_layout(engine):
            try:
                mapped = map_database(engine, self._column_roles())
            except OperationalError:
                raise  # القاعدة مقفولة أو مقطوعة الآن، وليست قاعدة غير مفهومة
            except Exception as e:
                print(f"[StoreAI] database map note: {type(e).__name__}: {e}")
        self.close()
        self.source_engine = engine
        if mapped:
            self._used_tables = mapped.used
            self.sources = mapped.sources
            self._publish(mapped.tables)
        else:
            self.engine, self._used_tables, self.imported_tables, self.sources = engine, [], [], {}
            if path:
                self.sqlite_conn = sqlite3.connect(path, check_same_thread=False)
                self.sqlite_conn.row_factory = sqlite3.Row
        self._stamp = stamp if path else database_fingerprint(engine, self._used_tables)
        self._after_load(path)

    @staticmethod
    def _is_known_layout(engine) -> bool:
        names = {t.lower() for t in inspect(engine).get_table_names()}
        return {"sales", "sale_items", "products", "inventory", "branches"} <= names

    def source_key(self) -> str:
        """اسم ثابت للمصدر المربوط، تُحفظ تحته تصحيحات المستخدم لمعاني الأعمدة"""
        path = self.config.get("file_path", "")
        if self.config.get("source_type") in ("sqlserver", "postgres", "mysql"):
            c = self.config.get("cloud_config") or {}
            return f"{self.config['source_type']}://{c.get('host', '')}/{c.get('database', '')}"
        return os.path.abspath(path) if path else ""

    def _column_roles(self) -> Dict[str, str]:
        return ((self.config or {}).get("column_roles") or {}).get(self.source_key()) or {}

    @staticmethod
    def _file_stamp(path: str) -> Any:
        """يتغير مع أي حفظ، حتى لو كان البرنامج الثاني يكتب بملف WAL بجانب القاعدة"""
        stamp = []
        for p in (path, f"{path}-wal"):
            try:
                st = os.stat(p)
                stamp.append((st.st_mtime_ns, st.st_size))
            except OSError:
                stamp.append(None)
        return tuple(stamp)

    def _after_load(self, path: str = ""):
        self.last_file_mtime = os.path.getmtime(path) if path else 0
        self.refresh_schema()
        self.data_version += 1
        self.synced_at = self._checked_at = time.time()
        self.sync_error = ""

    def _publish(self, tables: List[ImportedTable]):
        """يكتب الجداول المرتبة بملف جديد ثم ينتقل إليه، فالأسئلة الجارية لا ترى نسخة ناقصة"""
        key = hashlib.md5((self.source_key() or self.config_path or "probe").encode("utf-8")).hexdigest()[:12]
        folder = get_cache_dir()
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"store_cache_{key}_{time.time_ns()}.db")
        conn = sqlite3.connect(path)
        for t in tables:
            t.frame.to_sql(t.name, conn, if_exists="replace", index=False)
        conn.commit()
        conn.close()
        self._close_answers()
        self.temp_sqlite_db = path
        self.imported_tables = [
            {"name": t.name, "kind": t.kind, "rows": len(t.frame), "columns": t.columns, "notes": t.notes, "currency": t.currency} for t in tables
        ]
        self.sqlite_conn = sqlite3.connect(path, check_same_thread=False)
        self.sqlite_conn.row_factory = sqlite3.Row
        self.engine = self._sqlite_engine(path)
        for old in os.listdir(folder):
            if old.startswith(f"store_cache_{key}") and old != os.path.basename(path):
                try:
                    os.remove(os.path.join(folder, old))
                except OSError:
                    pass  # لسا مفتوحة لسؤال شغال، وتنحذف بالمرة الجاي

    def get_connection(self):
        """إرجاع اتصال مباشر متوافق مع pandas و sqlite"""
        if self.sqlite_conn:
            return self.sqlite_conn
        elif self.engine:
            return self.engine.raw_connection()
        return None

    def _quote_identifier(self, ident: str) -> str:
        """إحاطة أسماء الجداول والأعمدة بأقواس آمنة حسب نوع قاعدة البيانات النشطة"""
        dialect = getattr(self.engine.dialect, "name", "sqlite") if self.engine else "sqlite"
        if dialect in ("sqlite", "mssql"):
            safe = str(ident).replace("]", "]]")
            return f"[{safe}]"
        if dialect == "mysql":
            safe = str(ident).replace("`", "``")
            return f"`{safe}`"
        safe = str(ident).replace('"', '""')
        return f'"{safe}"'

    def load_tabular_file_into_sql(self, file_path: str, file_type: str = "auto"):
        """تحويل ملفات Excel أو CSV تلقائياً إلى قاعدة بيانات SQLite معزولة داخل مجلد الكاش"""
        ext = os.path.splitext(file_path)[1].lower()
        is_csv = (ext == ".csv") or (file_type == "csv" and ext not in [".xlsx", ".xls"])
        # القراءة قبل إغلاق الاتصال الحالي: إذا الملف معطوب أو مفتوح ببرنامج ثاني تبقى البيانات السابقة شغالة
        tables = import_file(file_path, is_csv, self._column_roles())
        if self.source_engine is not None and self.source_engine is not self.engine:
            self.source_engine.dispose()
        self.source_engine, self.sources, self._used_tables = None, {}, []
        self._publish(tables)

    def analysis_tables(self) -> List[str]:
        """الجداول التي تُحسب منها المبيعات والمخزون: المعروفة بعد الترتيب، أو كل الجداول"""
        known = [t["name"] for kind in ("sales", "daily", "stock", "items") for t in getattr(self, "imported_tables", []) if t["kind"] == kind]
        return known or inspect(self.engine).get_table_names()

    def _import_kind(self, table: str) -> str:
        return next((t["kind"] for t in getattr(self, "imported_tables", []) if t["name"] == table), "")

    def is_daily_summary(self, table: str) -> bool:
        """ملخص مبيعات: سطر لكل يوم وليس لكل فاتورة"""
        return self._import_kind(table) == "daily"

    def is_sales_only(self) -> bool:
        """الملف المستورد فيه مبيعات بدون جدول مخزون"""
        kinds = {t["kind"] for t in getattr(self, "imported_tables", [])}
        return bool(kinds & {"sales", "daily"}) and "stock" not in kinds

    def is_shop_stock(self) -> bool:
        """الملف المستورد فيه جدول أصناف أو مخزون"""
        return any(t["kind"] == "stock" for t in getattr(self, "imported_tables", []))

    def is_movement_table(self, table: str) -> bool:
        """جدول مشتريات أو مصاريف: حركات وليست مخزوناً ولا مبيعات"""
        return self._import_kind(table) == "purchases"

    def check_and_sync_live_changes(self) -> bool:
        """يفحص إذا تغيّرت البيانات عند المستخدم (بيع جديد، بضاعة جديدة، ملف جديد) ويعيد قراءتها.

        القراءة السريعة تتم قبل الجواب. إذا كانت البيانات كبيرة تتم بالخلفية ويبقى الجواب على آخر نسخة جاهزة.
        """
        if self.engine is None or (self._worker and self._worker.is_alive()):
            return False
        is_server = self.config.get("source_type") in ("sqlserver", "postgres", "mysql")
        if time.time() - self._checked_at < (self.SERVER_CHECK_SECONDS if is_server else self.FILE_CHECK_SECONDS):
            return False
        with self._lock:
            self._checked_at = time.time()
            stamp = self._source_stamp()
            if stamp is None or stamp == self._stamp:
                return False
            if not self._used_tables and not self.imported_tables:  # الأسئلة تُنفَّذ على المصدر مباشرة
                self._stamp = stamp
                self._after_load(self.config.get("file_path", "") if not is_server else "")
                return True
            if self._load_seconds > self.QUICK_SYNC_SECONDS:
                self._worker = threading.Thread(target=self._reload, daemon=True)
                self._worker.start()
                return False
            return self._reload()

    def reload(self) -> bool:
        """قراءة كاملة من جديد بطلب من المستخدم"""
        return self._reload()

    def _source_stamp(self) -> Any:
        """بصمة البيانات الحالية. None إذا المصدر غير متاح الآن (الملف ينحفظ، أو الشبكة مقطوعة)"""
        path = self.config.get("file_path", "")
        if self.config.get("source_type") in ("sqlserver", "postgres", "mysql"):
            try:
                return database_fingerprint(self.source_engine, self._used_tables)
            except Exception as e:
                self.sync_error = f"ما قدرت أوصل لقاعدة البيانات: {type(e).__name__}"
                return None
        return self._file_stamp(path) if path and os.path.exists(path) else None

    def _reload(self) -> bool:
        ok, message = self.connect()
        if not ok:
            self.sync_error = message  # تبقى آخر نسخة صحيحة، والمحاولة تتكرر بالفحص الجاي
        return ok

    def sync_state(self) -> Dict[str, Any]:
        """رقم نسخة البيانات ووقتها، لتعرف الشاشة متى تحدّث نفسها"""
        return {
            "version": self.data_version,
            "synced_at": self.synced_at,
            "syncing": bool(self._worker and self._worker.is_alive()),
            "error": self.sync_error,
        }

    def stamp_key(self) -> str:
        """بصمة قصيرة للبيانات الحالية، تصلح لمعرفة إذا كان شيء محفوظ بالقرص لسا صحيحاً"""
        return hashlib.md5(repr(self._stamp).encode("utf-8")).hexdigest()

    def refresh_schema(self):
        """
        مستكشف المخطط التلقائي (Auto-Schema Discovery):
        يقرأ أي قاعدة بيانات أو ملف جديد ويفهم أسماء الجداول والأعمدة وعينات البيانات
        لتزويدها لنموذج الذكاء الاصطناعي دون الحاجة لتثبيت أسماء الجداول في الكود!
        """
        if not self.engine:
            return

        inspector = inspect(self.engine)
        table_names = inspector.get_table_names()

        schema_lines = ["=== مخطط قاعدة البيانات المكتشف تلقائياً (Discovered Database Schema) ==="]

        with self.engine.connect() as conn:
            for table in table_names:
                cols = [c for c in inspector.get_columns(table) if not is_secret(c["name"])]
                col_defs = [f"{c['name']} ({str(c['type'])})" for c in cols]
                schema_lines.append(f"\nجدول: {table}")
                schema_lines.append(f"  الأعمدة: {', '.join(col_defs)}")

                # أخذ عينة لفهم شكل البيانات الفعلي بما يتوافق مع لهجة قاعدة البيانات
                try:
                    dialect = getattr(self.engine.dialect, "name", "sqlite")
                    q_tbl = self._quote_identifier(table)
                    sample_sql = f"SELECT TOP 2 * FROM {q_tbl}" if dialect == "mssql" else f"SELECT * FROM {q_tbl} LIMIT 2"
                    res = conn.execute(text(sample_sql))
                    sample_rows = [{k: v for k, v in r._mapping.items() if not is_secret(k)} for r in res.fetchall()]
                    if sample_rows:
                        sample_str = json.dumps(sample_rows[:2], ensure_ascii=False, default=str)
                        schema_lines.append(f"  عينة بيانات: {sample_str[:200]}...")
                except Exception:
                    pass

        self.cached_schema = "\n".join(schema_lines)

    def get_schema(self) -> str:
        """إرجاع المخطط المكتشف حالياً"""
        self.check_and_sync_live_changes()
        return self.cached_schema

    def get_table_names(self) -> List[str]:
        """إرجاع قائمة بأسماء الجداول المتاحة في قاعدة البيانات النشطة"""
        try:
            self.check_and_sync_live_changes()
            inspector = inspect(self.engine)
            return inspector.get_table_names()
        except Exception:
            return []

    def get_discovered_tables(self) -> List[Dict[str, Any]]:
        """إرجاع تفاصيل كل جدول: الاسم، عدد الصفوف، وأسماء الأعمدة وعينات البيانات"""
        if not self.engine:
            return []
        self.check_and_sync_live_changes()
        tables_info = []
        try:
            inspector = inspect(self.engine)
            for t in inspector.get_table_names():
                cols = [c["name"] for c in inspector.get_columns(t)]
                col_types = {c["name"]: str(c["type"]) for c in inspector.get_columns(t)}
                sample_rows = []
                with self.engine.connect() as conn:
                    q_t = self._quote_identifier(t)
                    dialect = getattr(self.engine.dialect, "name", "sqlite")
                    cnt_res = conn.execute(text(f"SELECT COUNT(*) FROM {q_t}")).fetchone()
                    row_count = cnt_res[0] if cnt_res else 0
                    try:
                        s_sql = f"SELECT TOP 3 * FROM {q_t}" if dialect == "mssql" else f"SELECT * FROM {q_t} LIMIT 3"
                        res = conn.execute(text(s_sql))
                        sample_rows = [{k: "••••" if is_secret(k) else v for k, v in r._mapping.items()} for r in res.fetchall()]
                    except Exception:
                        pass
                tables_info.append({
                    "name": t,
                    "row_count": row_count,
                    "columns": cols,
                    "column_types": col_types,
                    "sample_rows": sample_rows
                })
        except Exception as e:
            print("Discover tables note:", e)
        return tables_info

    def execute_query(self, query: str) -> Tuple[List[str], List[Dict[str, Any]], str]:
        """
        تنفيذ استعلام SQL مباشر على مصدر البيانات النشط مع فحص الأمان
        والتأكد من قراءة أحدث البيانات الحية 100%
        """
        self.check_and_sync_live_changes()
        if not self.engine:
            return [], [], "لا يوجد اتصال نشط بقاعدة البيانات حالياً."

        clean_query, sec_err = validate_read_only_sql(query)
        if sec_err:
            return [], [], sec_err

        # موائمة صيغة LIMIT إلى TOP لقواعد بيانات Microsoft SQL Server
        if self.engine and getattr(self.engine.dialect, "name", "") == "mssql":
            m_limit = re.search(r'\s+LIMIT\s+(\d+)\s*;?$', clean_query, re.IGNORECASE)
            if m_limit and not re.search(r'\bOFFSET\s+\d+\s+ROWS\b', clean_query, re.IGNORECASE):
                limit_num = m_limit.group(1)
                base = clean_query[:m_limit.start()].strip()
                if re.match(r'^SELECT\s+DISTINCT\b', base, re.IGNORECASE):
                    clean_query = re.sub(r'^SELECT\s+DISTINCT\b', f'SELECT DISTINCT TOP {limit_num}', base, count=1, flags=re.IGNORECASE)
                elif re.match(r'^SELECT\b', base, re.IGNORECASE):
                    clean_query = re.sub(r'^SELECT\b', f'SELECT TOP {limit_num}', base, count=1, flags=re.IGNORECASE)

        for attempt in range(2):
            engine = self.engine
            try:
                with engine.connect() as conn:
                    res = conn.execute(text(re.sub(r"(?<!:):(?=\w)", r"\\:", clean_query)))
                    columns = list(res.keys())
                    rows = [dict(row._mapping) for row in res.fetchall()]
                    for name in filter(is_secret, columns):  # كلمات السر لا تظهر بأي شاشة
                        for row in rows:
                            row[name] = "••••"
                    return columns, rows, ""
            except Exception as e:
                if attempt or engine is self.engine:  # إذا تبدّلت النسخة أثناء السؤال نعيده على الجديدة
                    return [], [], f"خطأ في تنفيذ استعلام SQL: {str(e)}"
        return [], [], "لا يوجد اتصال نشط بقاعدة البيانات حالياً."

    def get_low_stock_threshold_rule(self, col_names: List[str], qty_col: str) -> str:
        """توحيد قاعدة حد النواقص بين المحادثة ولوحة المؤشرات وتبويب النواقص"""
        reorder_col = next((c for c in col_names if any(k in c.lower() for k in ["reorder", "min", "أمان", "حد"])), None)
        q_qty = self._quote_identifier(qty_col)
        if reorder_col:
            q_reorder = self._quote_identifier(reorder_col)
            return f"{q_qty} <= {q_reorder}"
        return f"{q_qty} <= 5"

    @staticmethod
    def _pick_item_name_col(col_names: List[str]) -> Optional[str]:
        """اختيار عمود اسم الصنف بدقة دون الخلط مع الكود أو اسم الفرع أو التصنيف"""
        people = ["cust", "client", "employee", "cashier", "supplier", "عميل", "زبون", "موظف", "بائع", "كاشير", "مورد"]
        bad_tokens = ["id", "code", "sku", "category", "dept", "branch", "city", "store", "كود", "رمز", "تصنيف", "قسم", "فرع", "مدينة"] + people
        name_tokens = ["name", "title", "product", "item", "وصف", "اسم", "صنف", "منتج", "لعبة"]
        strict = next(
            (c for c in col_names if any(k in c.lower() for k in name_tokens) and not any(b in c.lower() for b in bad_tokens)),
            None,
        )
        if strict:
            return strict
        return next(
            (c for c in col_names if any(k in c.lower() for k in ["name", "title", "اسم", "صنف"]) and not any(b in c.lower() for b in ["branch", "category", "dept", "فرع", "قسم", "تصنيف"] + people)),
            None,
        )

    def check_low_stock(self, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        """كشف النواقص والقطع التي أوشكت على النفاد في مصدر البيانات الحالي (يدعم أي جدول وأي أسماء أعمدة)"""
        if not self.engine:
            return []
        dialect = getattr(self.engine.dialect, "name", "sqlite")

        # 1. إذا كانت الجداول القياسية موجودة (pc_store.db)
        try:
            inspector = inspect(self.engine)
            tables = [t.lower() for t in inspector.get_table_names()]
            if all(t in tables for t in ["inventory", "products", "branches"]):
                prod_cols = {c["name"].lower(): c["name"] for c in inspector.get_columns("products")}
                cost_sel = f", p.{self._quote_identifier(prod_cols['cost_price'])} AS cost_price" if "cost_price" in prod_cols else ""
                price_sel = f", p.{self._quote_identifier(prod_cols['selling_price'])} AS selling_price" if "selling_price" in prod_cols else ""
                top_clause = f"TOP {int(limit)} " if (limit is not None and dialect == "mssql") else ""
                limit_clause = f" LIMIT {int(limit)}" if (limit is not None and dialect != "mssql") else ""
                sql = f"""
                SELECT {top_clause}
                    b.branch_name,
                    p.product_code,
                    p.product_name,
                    c.category_name,
                    i.quantity,
                    i.min_reorder_level{cost_sel}{price_sel}
                FROM inventory i
                JOIN products p ON i.product_id = p.product_id
                JOIN categories c ON p.category_id = c.category_id
                JOIN branches b ON i.branch_id = b.branch_id
                WHERE i.quantity <= i.min_reorder_level
                ORDER BY i.quantity ASC, b.branch_name{limit_clause}
                """
                cols, rows, err = self.execute_query(sql)
                if not err and rows:
                    return self._enrich_stock_depletion(rows)
        except Exception:
            pass

        # 2. التكيف التلقائي مع أي جدول مخزون يحتوي على عمود كمية/رصيد (Dynamic Schema)
        try:
            inspector = inspect(self.engine)
            table_names = self.analysis_tables()
            for t in table_names:
                cols = inspector.get_columns(t)
                col_names = [c["name"] for c in cols]

                # تخطي جداول الفواتير والطلبيات لأنها حركات بيع وليست أرصدة مستودع
                is_orders_tbl = any(k in t.lower() for k in ["order", "sale", "invoice", "طلب", "بيع", "فاتورة"]) or any(k in c.lower() for c in col_names for k in ["order_id", "sale_id", "invoice_id"])
                if is_orders_tbl or self._import_kind(t) in ("sales", "daily", "purchases", "items", "other"):
                    continue

                qty_col = next((c for c in col_names if any(k in c.lower() for k in ["stock", "quantity", "qty", "كمية", "مخزون", "الرصيد"])), None)
                if not qty_col:
                    continue

                name_col = self._pick_item_name_col(col_names)
                code_col = next((c for c in col_names if any(k in c.lower() for k in ["code", "sku", "كود", "رمز"])), None) or next((c for c in col_names if c.lower().endswith("id")), None)
                branch_col = next((c for c in col_names if any(k in c.lower() for k in ["branch", "city", "store", "location", "فرع", "مدينة"])), None)
                cat_col = next((c for c in col_names if any(k in c.lower() for k in ["category", "dept", "type", "تصنيف", "قسم", "نوع"])), None)
                reorder_col = next((c for c in col_names if any(k in c.lower() for k in ["reorder", "min", "أمان", "حد"])), None)
                cost_col = next((c for c in col_names if any(k in c.lower() for k in ["cost_price", "unit_cost", "cost", "تكلفة"])), None)
                price_col = next((c for c in col_names if any(k in c.lower() for k in ["selling_price", "unit_price", "price", "سعر_البيع", "سعر"]) and c != cost_col), None)

                q_tbl = self._quote_identifier(t)
                q_qty = self._quote_identifier(qty_col)
                condition = self.get_low_stock_threshold_rule(col_names, qty_col)
                top_clause = f"TOP {int(limit)} " if (limit is not None and dialect == "mssql") else ""
                limit_clause = f" LIMIT {int(limit)}" if (limit is not None and dialect != "mssql") else ""
                query = f"SELECT {top_clause}* FROM {q_tbl} WHERE {condition} ORDER BY {q_qty} ASC{limit_clause}"

                cols, raw_rows, err = self.execute_query(query)
                if not err and raw_rows:
                    normalized = []
                    for r in raw_rows:
                        q_val = int(r.get(qty_col, 0) or 0)
                        min_val = int(r.get(reorder_col, 5) or 5) if reorder_col else 5
                        item_dict = {
                            "branch_name": str(r.get(branch_col, "الفرع الرئيسي") if branch_col else "الفرع الرئيسي"),
                            "product_code": str(r.get(code_col, "SKU-001") if code_col else "SKU"),
                            "product_name": str(r.get(name_col, "منتج") if name_col else "صنف"),
                            "category_name": str(r.get(cat_col, "عام") if cat_col else "عام"),
                            "quantity": q_val,
                            "min_reorder_level": min_val
                        }
                        if cost_col and r.get(cost_col) is not None:
                            try:
                                item_dict["cost_price"] = round(float(r.get(cost_col)), 2)
                            except (TypeError, ValueError):
                                pass
                        if price_col and r.get(price_col) is not None:
                            try:
                                item_dict["selling_price"] = round(float(r.get(price_col)), 2)
                            except (TypeError, ValueError):
                                pass
                        normalized.append(item_dict)
                    return self._enrich_stock_depletion(normalized)
        except Exception as e:
            print(f"Adaptive low stock note: {e}")

        return []

    @staticmethod
    def _compute_date_span_days(min_val: Any, max_val: Any) -> Optional[float]:
        """حساب المدى الزمني بالأيام بين أول وآخر تاريخ بيع بدقة"""
        if not min_val or not max_val:
            return None
        try:
            d1 = pd.to_datetime(min_val, errors="coerce")
            d2 = pd.to_datetime(max_val, errors="coerce")
            if pd.isna(d1) or pd.isna(d2):
                return None
            days = abs((d2.normalize() - d1.normalize()).days) + 1
            return float(max(1, days))
        except Exception:
            return None

    def _enrich_stock_depletion(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """معدل السحب اليومي لكل صنف في فرعه (الكمية المباعة ÷ أيام الفترة) والمدة التقديرية للنفاد.

        بدون تواريخ بيع لا يُحسب معدل، والصنف الذي لم يُبع في الفرع يظهر "لا يوجد سحب" بدل رقم تقديري.
        """
        sales = self._load_item_sales()
        for it in items:
            q = float(it.get("quantity", 0) or 0)
            rate = self._item_daily_rate(it, sales)

            if q <= 0:
                est_days: Optional[float] = 0
                urgency, badge = "out", "نفد بالكامل (0 يوم)"
            elif not rate:
                est_days = None
                urgency, badge = "caution", "لا يوجد سحب" if rate == 0 else "لا توجد بيانات سحب"
            else:
                est_days = round(q / rate, 1)
                if est_days <= 1:
                    urgency, badge = "critical", "متبقي نحو يوم واحد ⚠️"
                elif est_days <= 3:
                    urgency, badge = "critical", f"متبقي نحو {int(est_days)} أيام"
                elif est_days <= 7:
                    urgency, badge = "warning", f"متبقي نحو {int(est_days)} أيام"
                else:
                    urgency, badge = "caution", f"متبقي {int(est_days)} يوم"

            it["estimated_days"] = est_days
            it["daily_burn_rate"] = None if rate is None else round(rate, 3 if rate < 0.1 else 2)
            it["urgency_level"] = urgency
            it["urgency_badge"] = badge

        return items

    @staticmethod
    def _item_daily_rate(item: Dict[str, Any], sales: Dict[str, Any]) -> Optional[float]:
        """None: no dated sales to compute from. 0: the item was not sold (in its branch)."""
        if not sales:
            return None
        clean = lambda v: str(v or "").strip().lower()  # noqa: E731
        name, code, branch = clean(item.get("product_name")), clean(item.get("product_code")), clean(item.get("branch_name"))
        key = next((k for k in ((name, code), ("", code), (name, "")) if any(k) and k in sales["total"]), None)
        if key is None:
            return 0.0
        if branch in sales["branches"]:
            return sales["by_branch"].get((key, branch), 0.0) / sales["days"]
        return sales["total"][key] / sales["days"]

    def _load_item_sales(self) -> Dict[str, Any]:
        """Units sold per item and per (item, branch) over the recorded sales period; empty when it cannot be computed."""
        try:
            inspector = inspect(self.engine)
            table_names = self.analysis_tables() if not self._is_known_layout(self.engine) else inspector.get_table_names()
        except Exception:
            return {}
        lower_map = {t.lower(): t for t in table_names}
        q = self._quote_identifier

        def collect(select_items: str, date_sql: str) -> Dict[str, Any]:
            _, d_rows, d_err = self.execute_query(date_sql)
            days = self._compute_date_span_days(d_rows[0].get("min_d"), d_rows[0].get("max_d")) if not d_err and d_rows else None
            _, rows, err = self.execute_query(select_items)
            if err or not rows or not days:
                return {}
            out: Dict[str, Any] = {"days": days, "total": {}, "by_branch": {}, "branches": set()}
            for r in rows:
                qty = float(r.get("total_qty") or 0)
                name, code, branch = (str(r.get(k) or "").strip().lower() for k in ("k_name", "k_code", "k_branch"))
                if branch:
                    out["branches"].add(branch)
                for key in {(name, code), ("", code), (name, "")} - {("", "")}:
                    out["total"][key] = out["total"].get(key, 0.0) + qty
                    if branch:
                        out["by_branch"][(key, branch)] = out["by_branch"].get((key, branch), 0.0) + qty
            return out

        # أ) المخطط العلائقي القياسي (sales + sale_items + products)
        if all(k in lower_map for k in ["sales", "sale_items", "products"]):
            s_tbl, si_tbl, p_tbl = (q(lower_map[k]) for k in ("sales", "sale_items", "products"))
            sales_cols = {c["name"].lower() for c in inspector.get_columns(lower_map["sales"])}
            branch_sel = branch_join = branch_grp = ""
            if "branches" in lower_map and "branch_id" in sales_cols:
                branch_sel, branch_grp = ", b.branch_name AS k_branch", ", b.branch_name"
                branch_join = f" JOIN {s_tbl} s ON s.sale_id = si.sale_id JOIN {q(lower_map['branches'])} b ON b.branch_id = s.branch_id"
            result = collect(
                f"SELECT p.product_name AS k_name, p.product_code AS k_code{branch_sel}, SUM(si.quantity) AS total_qty "
                f"FROM {si_tbl} si JOIN {p_tbl} p ON si.product_id = p.product_id{branch_join} "
                f"GROUP BY p.product_name, p.product_code{branch_grp}",
                f"SELECT MIN(sale_date) AS min_d, MAX(sale_date) AS max_d FROM {s_tbl}",
            )
            if result:
                return result

        # ب) المخطط المسطح (Excel / CSV / جدول مبيعات واحد)
        for st in table_names:
            if not any(k in st.lower() for k in ["sale", "order", "invoice", "مبيعات", "فواتير"]):
                continue
            col_names = [c["name"] for c in inspector.get_columns(st)]
            find = lambda keys: next((c for c in col_names if any(k in c.lower() for k in keys)), None)  # noqa: E731
            parts = {
                "k_name": self._pick_item_name_col(col_names),
                "k_code": find(["code", "sku", "كود", "رمز"]),
                "k_branch": find(["branch", "store", "فرع"]),
            }
            qty_col = find(["quantity", "qty", "الكمية", "كمية", "عدد"])
            date_col = find(["date", "time", "created", "تاريخ", "وقت"])
            if not (qty_col and date_col and (parts["k_name"] or parts["k_code"])):
                continue
            used = {alias: q(col) for alias, col in parts.items() if col}
            result = collect(
                f"SELECT {', '.join(f'{col} AS {alias}' for alias, col in used.items())}, SUM({q(qty_col)}) AS total_qty "
                f"FROM {q(st)} GROUP BY {', '.join(used.values())}",
                f"SELECT MIN({q(date_col)}) AS min_d, MAX({q(date_col)}) AS max_d FROM {q(st)} WHERE {q(date_col)} IS NOT NULL",
            )
            if result:
                return result
        return {}

    def get_summary_kpis(self) -> Dict[str, Any]:
        """جلب المؤشرات التنفيذية بمرونة وذكاء فائق حسب الجداول المكتشفة أياً كان تصميمها"""
        self.check_and_sync_live_changes()
        kpis = {
            "total_revenue": 0.0,
            "total_invoices": 0,
            "total_items_in_stock": 0,
            "low_stock_count": 0
        }

        try:
            inspector = inspect(self.engine)
            table_names = self.analysis_tables()

            with self.engine.connect() as conn:
                # 1. فحص الإيرادات والفواتير / المبيعات
                # استبعاد جداول البنود الفرعية (مثل sale_items, order_items) واختيار جدول الفواتير الرئيسي أولاً
                candidates = [t for t in table_names if any(k in t.lower() for k in ["sale", "order", "invoice", "مبيعات", "فواتير", "طلبات"])]
                sales_tbl = next((t for t in candidates if not any(bad in t.lower() for bad in ["item", "detail", "بنود", "عناصر", "تفاصيل"])), None)
                if not sales_tbl and candidates:
                    sales_tbl = candidates[0]

                if sales_tbl:
                    cols = inspector.get_columns(sales_tbl)
                    col_names = [c["name"] for c in cols]
                    
                    # عدد الحركات / الفواتير
                    c_res = conn.execute(text(f"SELECT COUNT(*) FROM [{sales_tbl}]")).fetchone()
                    kpis["total_invoices"] = int(c_res[0] or 0) if c_res else 0

                    # عمود الإيراد أو المبلغ: نفضل صافي المبلغ أولاً net_amount ثم total_amount
                    amt_col = next((c for c in col_names if any(k == c.lower() for k in ["net_amount", "net", "صافي", "الصافي"])), None)
                    if not amt_col:
                        amt_col = next((c for c in col_names if any(k in c.lower() for k in ["net", "total_amount", "total", "amount", "subtotal", "مبلغ", "إجمالي"])), None)
                    if not amt_col:
                        amt_col = next((c for c in col_names if any(k in c.lower() for k in ["price", "سعر"])), None)

                    if amt_col:
                        rev_res = conn.execute(text(f"SELECT SUM([{amt_col}]) FROM [{sales_tbl}]")).fetchone()
                        kpis["total_revenue"] = float(rev_res[0] or 0.0) if rev_res else 0.0

                # 2. فحص المخزون والكميات عبر كافة الجداول
                for t in table_names:
                    # نتجنب كافة جداول المبيعات والطلبيات (الفواتير والبنود) عند احتساب رصيد المستودع إذا وجد أكثر من جدول
                    is_sales_related = any(k in t.lower() for k in ["sale", "order", "invoice", "مبيعات", "فواتير", "طلبات"])
                    if is_sales_related and len(table_names) > 1:
                        continue
                    
                    cols = inspector.get_columns(t)
                    col_names = [c["name"] for c in cols]
                    qty_col = next((c for c in col_names if any(k in c.lower() for k in ["stock", "quantity", "qty", "مخزون", "الكمية", "كمية", "رصيد"])), None)
                    if qty_col:
                        q_t = self._quote_identifier(t)
                        q_qty = self._quote_identifier(qty_col)
                        inv_res = conn.execute(text(f"SELECT SUM({q_qty}) FROM {q_t}")).fetchone()
                        val = int(inv_res[0] or 0) if inv_res else 0
                        kpis["total_items_in_stock"] += val

                        # فحص النواقص بالقاعدة الموحدة
                        low_cond = self.get_low_stock_threshold_rule(col_names, qty_col)
                        low_res = conn.execute(text(f"SELECT COUNT(*) FROM {q_t} WHERE {low_cond}")).fetchone()
                        kpis["low_stock_count"] += int(low_res[0] or 0) if low_res else 0

                # إذا لم نجد مبيعات في جدول منفصل وكان لدينا جدول منتجات بأسعار ومخزون
                if kpis["total_revenue"] == 0.0:
                    for t in table_names:
                        cols = inspector.get_columns(t)
                        price_col = next((c["name"] for c in cols if any(k in c["name"].lower() for k in ["price", "selling_price", "cost", "سعر"])), None)
                        qty_col = next((c["name"] for c in cols if any(k in c["name"].lower() for k in ["stock", "quantity", "qty", "كمية"])), None)
                        if price_col and qty_col:
                            val_res = conn.execute(text(f"SELECT SUM([{price_col}] * [{qty_col}]) FROM [{t}]")).fetchone()
                            kpis["total_revenue"] = float(val_res[0] or 0.0) if val_res else 0.0
                            break

        except Exception as e:
            print(f"KPI auto-detection note: {e}")

        return kpis

if __name__ == "__main__":
    conn = UniversalDataConnector()
    print("Source Type:", conn.config.get("source_type"))
    print("Discovered Tables:", conn.get_table_names())
    print("KPIs:", conn.get_summary_kpis())
    print("Low Stock Count:", len(conn.check_low_stock()))
