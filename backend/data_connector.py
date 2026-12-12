import hashlib
import os
import re
import json
import sqlite3
import pandas as pd
from typing import Dict, Any, List, Tuple, Optional
import sqlalchemy
from sqlalchemy import create_engine, inspect, text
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
        r"PRAGMA|ATTACH|DETACH|VACUUM|EXEC|EXECUTE|REPLACE|MERGE|GRANT|REVOKE)\b"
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
    def __init__(self, config_path: Optional[str] = None):
        self.config_path = config_path or get_default_config_path()
        self.config: Dict[str, Any] = self.load_config()
        self.engine = None
        self.sqlite_conn = None
        self.last_file_mtime = 0
        self.cached_schema = ""
        self.temp_sqlite_db = None

        # الاتصال الأولي بالمصدر المحفوظ
        self.connect()

    def close(self):
        """إغلاق كافة اتصالات قاعدة البيانات وتحرير أقفال الملفات بأمان"""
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
                self.close()
                self.sqlite_conn = sqlite3.connect(path, check_same_thread=False)
                self.sqlite_conn.row_factory = sqlite3.Row
                self.engine = create_engine(f"sqlite:///{path.replace('\\', '/')}")
                self.last_file_mtime = os.path.getmtime(path)
                self.refresh_schema()
                return True, "تم الاتصال بنجاح بملف SQLite المحلي."

            elif source_type in ["excel", "csv"]:
                if not path or not os.path.exists(path):
                    return False, f"الملف المحلي غير موجود: {path}"
                
                # إنشاء قاعدة بيانات SQLite مؤقتة نظيفة لتشغيل استعلامات SQL بسرعة فائقة
                self.load_tabular_file_into_sql(path, source_type)
                self.last_file_mtime = os.path.getmtime(path)
                self.refresh_schema()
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

                    server_target = host
                    if "localhost" in host.lower() and "\\" not in host:
                        server_target = "localhost\\SQLEXPRESS"

                    if not user and not pwd:
                        odbc_conn_str = f"DRIVER={{{driver}}};SERVER={server_target};DATABASE={db};Trusted_Connection=yes;TrustServerCertificate=yes;"
                    else:
                        odbc_conn_str = f"DRIVER={{{driver}}};SERVER={server_target};DATABASE={db};UID={user};PWD={pwd};TrustServerCertificate=yes;"

                    params = urllib.parse.quote_plus(odbc_conn_str)
                    conn_str = f"mssql+pyodbc:///?odbc_connect={params}"
                elif source_type == "postgres":
                    port = port or 5432
                    conn_str = f"postgresql+psycopg2://{user}:{pwd}@{host}:{port}/{db}"
                elif source_type == "mysql":
                    port = port or 3306
                    conn_str = f"mysql+pymysql://{user}:{pwd}@{host}:{port}/{db}"
                
                self.engine = create_engine(conn_str)
                # فحص الاتصال
                with self.engine.connect() as test_conn:
                    test_conn.execute(text("SELECT 1"))
                
                self.refresh_schema()
                return True, f"تم الاتصال بنجاح بخادم {source_type.upper()} على {host}."

        except Exception as e:
            return False, f"فشل الاتصال بمصدر البيانات: {str(e)}"

        return False, "نوع مصدر بيانات غير مدعوم."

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
        abs_src = os.path.abspath(file_path)
        src_hash = hashlib.md5(abs_src.encode("utf-8")).hexdigest()[:12]
        cache_db_path = os.path.join(get_cache_dir(), f"store_cache_{src_hash}.db")

        # إغلاق أي اتصالات سابقة لحذف الملف القديم بأمان
        self.close()
        self.temp_sqlite_db = cache_db_path

        if os.path.exists(cache_db_path):
            try:
                os.remove(cache_db_path)
            except Exception:
                pass

        conn = sqlite3.connect(cache_db_path)
        
        ext = os.path.splitext(file_path)[1].lower()
        is_csv = (ext == ".csv") or (file_type == "csv" and ext not in [".xlsx", ".xls"])

        def clean_dataframe_columns(df_in):
            seen_cols = {}
            new_columns = []
            for col in df_in.columns:
                c = str(col).strip()
                c = re.sub(r'[^\w\s]', '_', c)
                c = re.sub(r'_+', '_', c).strip('_')
                if not c:
                    c = f"col_{len(new_columns)}"
                base_c = c
                count = 1
                while c in seen_cols:
                    count += 1
                    c = f"{base_c}_{count}"
                seen_cols[c] = True
                new_columns.append(c)

            df_cleaned = df_in.copy()
            df_cleaned.columns = new_columns

            # كشف وتوحيد أعمدة التواريخ إلى صيغة ISO القياسية (YYYY-MM-DD)
            # لتتمكن محركات SQL من الترتيب الزمني والفرز (ORDER BY DESC/ASC) بدقة فائقة
            for col in df_cleaned.columns:
                c_lower = str(col).lower()
                is_date_name = any(k in c_lower for k in [
                    "date", "time", "created", "updated", "release", "timestamp",
                    "تاريخ", "وقت", "انشاء", "اصدار", "نشر"
                ])
                series = df_cleaned[col]
                is_text_type = (str(series.dtype) in ['object', 'string', 'str']) or (hasattr(series.dtype, 'kind') and series.dtype.kind in ['O', 'S', 'U'])
                if isinstance(series, pd.Series) and is_text_type:
                    non_nulls = series.dropna()
                    if len(non_nulls) > 0 and (is_date_name or len(non_nulls) <= 2000):
                        try:
                            # فحص عينة للتأكد من أنها تواريخ مع تجنب تحذير dateutil
                            try:
                                sample_check = pd.to_datetime(non_nulls.iloc[:15], errors="coerce", format="mixed")
                            except TypeError:
                                sample_check = pd.to_datetime(non_nulls.iloc[:15], errors="coerce")
                            if sample_check.notna().sum() >= max(1, len(sample_check) // 2):
                                try:
                                    full_parsed = pd.to_datetime(series, errors="coerce", format="mixed")
                                except TypeError:
                                    full_parsed = pd.to_datetime(series, errors="coerce")
                                formatted = full_parsed.dt.strftime('%Y-%m-%d')
                                # وضع التواريخ القياسية، مع تعيين النصوص غير المؤرخة كـ None لمنع تصدرها ترتيب SQL
                                df_cleaned[col] = formatted.where(formatted.notna(), None)
                        except Exception:
                            pass

            return df_cleaned

        if is_csv:
            df = None
            for enc in ["utf-8-sig", "utf-8", "latin1", "cp1256", "iso-8859-1"]:
                try:
                    df = pd.read_csv(file_path, encoding=enc)
                    break
                except Exception:
                    continue
            if df is None:
                df = pd.read_csv(file_path, on_bad_lines='skip')
            
            df = clean_dataframe_columns(df)
            base_name = os.path.splitext(os.path.basename(file_path))[0]
            clean_name = re.sub(r"[^\w]", "_", base_name).strip("_").lower() or "data"
            df.to_sql(clean_name, conn, if_exists="replace", index=False)
        else:
            xls = pd.ExcelFile(file_path)
            for sheet_name in xls.sheet_names:
                df = pd.read_excel(xls, sheet_name=sheet_name)
                df = clean_dataframe_columns(df)
                clean_name = re.sub(r"[^\w]", "_", sheet_name).strip("_").lower() or "sheet1"
                df.to_sql(clean_name, conn, if_exists="replace", index=False)

        conn.commit()
        conn.close()

        self.sqlite_conn = sqlite3.connect(cache_db_path, check_same_thread=False)
        self.sqlite_conn.row_factory = sqlite3.Row
        self.engine = create_engine(f"sqlite:///{cache_db_path.replace('\\', '/')}")

    def check_and_sync_live_changes(self):
        """
        ميزة التأقلم الحي مع تغير البيانات:
        تفحص إذا طرأ أي تعديل أو حفظ في الملف وتقوم بإعادة القراءة فوراً
        """
        source_type = self.config.get("source_type", "sqlite")
        if source_type in ["sqlite", "excel", "csv"]:
            path = self.config.get("file_path", "")
            if os.path.exists(path):
                current_mtime = os.path.getmtime(path)
                if current_mtime > self.last_file_mtime:
                    print(f"🔄 تم رصد تحديث في ملف البيانات: {path} - جاري إعادة المزامنة الحية...")
                    self.connect()
                    self.last_file_mtime = current_mtime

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
                cols = inspector.get_columns(table)
                col_defs = [f"{c['name']} ({str(c['type'])})" for c in cols]
                schema_lines.append(f"\nجدول: {table}")
                schema_lines.append(f"  الأعمدة: {', '.join(col_defs)}")

                # أخذ عينة لفهم شكل البيانات الفعلي بما يتوافق مع لهجة قاعدة البيانات
                try:
                    dialect = getattr(self.engine.dialect, "name", "sqlite")
                    q_tbl = self._quote_identifier(table)
                    sample_sql = f"SELECT TOP 2 * FROM {q_tbl}" if dialect == "mssql" else f"SELECT * FROM {q_tbl} LIMIT 2"
                    res = conn.execute(text(sample_sql))
                    sample_rows = [dict(r._mapping) for r in res.fetchall()]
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
                        sample_rows = [dict(r._mapping) for r in res.fetchall()]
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

        try:
            with self.engine.connect() as conn:
                res = conn.execute(text(clean_query))
                columns = list(res.keys())
                rows = [dict(row._mapping) for row in res.fetchall()]
                return columns, rows, ""
        except Exception as e:
            return [], [], f"خطأ في تنفيذ استعلام SQL: {str(e)}"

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
        bad_tokens = ["id", "code", "sku", "category", "dept", "branch", "city", "store", "كود", "رمز", "تصنيف", "قسم", "فرع", "مدينة"]
        name_tokens = ["name", "title", "product", "item", "وصف", "اسم", "صنف", "منتج", "لعبة"]
        strict = next(
            (c for c in col_names if any(k in c.lower() for k in name_tokens) and not any(b in c.lower() for b in bad_tokens)),
            None,
        )
        if strict:
            return strict
        return next(
            (c for c in col_names if any(k in c.lower() for k in ["name", "title", "اسم", "صنف"]) and not any(b in c.lower() for b in ["branch", "category", "dept", "فرع", "قسم", "تصنيف"])),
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
            table_names = inspector.get_table_names()
            for t in table_names:
                cols = inspector.get_columns(t)
                col_names = [c["name"] for c in cols]

                # تخطي جداول الفواتير والطلبيات لأنها حركات بيع وليست أرصدة مستودع
                is_orders_tbl = any(k in t.lower() for k in ["order", "sale", "invoice", "طلب", "بيع", "فاتورة"]) or any(k in c.lower() for c in col_names for k in ["order_id", "sale_id", "invoice_id"])
                if is_orders_tbl:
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
        """حساب معدل السحب اليومي الحقيقي (إجمالي الكمية ÷ عدد أيام الفترة) والمدة التقديرية للنفاد"""
        velocity_map: Dict[str, float] = {}
        try:
            inspector = inspect(self.engine)
            table_names = inspector.get_table_names()
            lower_map = {t.lower(): t for t in table_names}

            # أ) الدعم التجميعي للمخطط العلائقي القياسي (sales + sale_items + products)
            if all(k in lower_map for k in ["sales", "sale_items", "products"]):
                s_tbl = self._quote_identifier(lower_map["sales"])
                si_tbl = self._quote_identifier(lower_map["sale_items"])
                p_tbl = self._quote_identifier(lower_map["products"])
                span_days = None
                _, d_rows, d_err = self.execute_query(f"SELECT MIN(sale_date) AS min_d, MAX(sale_date) AS max_d FROM {s_tbl}")
                if not d_err and d_rows:
                    span_days = self._compute_date_span_days(d_rows[0].get("min_d"), d_rows[0].get("max_d"))

                agg_sql = (
                    f"SELECT p.product_name AS k_name, p.product_code AS k_code, "
                    f"SUM(si.quantity) AS total_qty, COUNT(*) AS tx_cnt "
                    f"FROM {si_tbl} si "
                    f"JOIN {p_tbl} p ON si.product_id = p.product_id "
                    f"GROUP BY p.product_id, p.product_name, p.product_code"
                )
                _, rows, err = self.execute_query(agg_sql)
                if not err and rows:
                    for r in rows:
                        total_qty = float(r.get("total_qty", 0.0) or 0.0)
                        tx_cnt = float(r.get("tx_cnt", 1.0) or 1.0)
                        rate = (total_qty / span_days) if span_days else (total_qty / max(1.0, tx_cnt))
                        if rate > 0:
                            for key_field in ("k_name", "k_code"):
                                k_val = str(r.get(key_field, "") or "").strip().lower()
                                if k_val:
                                    velocity_map[k_val] = max(velocity_map.get(k_val, 0.0), rate)

            # ب) التجميع في المخطط المرن/المسطح (Excel / CSV / Single-table Sales)
            if not velocity_map:
                candidates = [t for t in table_names if any(k in t.lower() for k in ["sale", "order", "invoice", "مبيعات", "فواتير"])]
                for st in candidates:
                    cols = inspector.get_columns(st)
                    col_names = [c["name"] for c in cols]
                    name_col = self._pick_item_name_col(col_names)
                    code_col = next((c for c in col_names if any(k in c.lower() for k in ["code", "sku", "كود", "رمز"])), None)
                    qty_col = next((c for c in col_names if any(k in c.lower() for k in ["quantity", "qty", "الكمية", "كمية", "عدد"])), None)
                    date_col = next((c for c in col_names if any(k in c.lower() for k in ["date", "time", "created", "تاريخ", "وقت"])), None)

                    if not (qty_col and (name_col or code_col)):
                        continue

                    q_st = self._quote_identifier(st)
                    q_qty = self._quote_identifier(qty_col)
                    span_days = None
                    if date_col:
                        q_date = self._quote_identifier(date_col)
                        _, d_rows, d_err = self.execute_query(
                            f"SELECT MIN({q_date}) AS min_d, MAX({q_date}) AS max_d FROM {q_st} WHERE {q_date} IS NOT NULL"
                        )
                        if not d_err and d_rows:
                            span_days = self._compute_date_span_days(d_rows[0].get("min_d"), d_rows[0].get("max_d"))

                    sel_parts = []
                    grp_parts = []
                    if name_col:
                        qn = self._quote_identifier(name_col)
                        sel_parts.append(f"{qn} AS k_name")
                        grp_parts.append(qn)
                    if code_col:
                        qc = self._quote_identifier(code_col)
                        sel_parts.append(f"{qc} AS k_code")
                        grp_parts.append(qc)

                    sql = (
                        f"SELECT {', '.join(sel_parts)}, SUM({q_qty}) AS total_qty, COUNT(*) AS tx_cnt "
                        f"FROM {q_st} GROUP BY {', '.join(grp_parts)}"
                    )
                    _, rows, err = self.execute_query(sql)
                    if not err and rows:
                        for r in rows:
                            total_qty = float(r.get("total_qty", 0.0) or 0.0)
                            tx_cnt = float(r.get("tx_cnt", 1.0) or 1.0)
                            rate = (total_qty / span_days) if span_days else (total_qty / max(1.0, tx_cnt))
                            if rate > 0:
                                for key_field in ("k_name", "k_code"):
                                    k_val = str(r.get(key_field, "") or "").strip().lower()
                                    if k_val:
                                        velocity_map[k_val] = max(velocity_map.get(k_val, 0.0), rate)
                        if velocity_map:
                            break
        except Exception:
            pass

        for it in items:
            q = float(it.get("quantity", 0) or 0)
            min_lvl = float(it.get("min_reorder_level", 5) or 5)
            name_key = str(it.get("product_name", "")).strip().lower()
            code_key = str(it.get("product_code", "")).strip().lower()

            daily_burn = velocity_map.get(name_key) or velocity_map.get(code_key)
            if not daily_burn or daily_burn <= 0:
                daily_burn = max(round(min_lvl / 7.0, 1), 0.5)

            if q <= 0:
                est_days = 0
                urgency = "out"
                badge = "نفد بالكامل (0 يوم)"
            else:
                est_days = round(q / daily_burn, 1)
                if est_days <= 1:
                    urgency = "critical"
                    badge = "متبقي نحو يوم واحد ⚠️"
                elif est_days <= 3:
                    urgency = "critical"
                    badge = f"متبقي نحو {int(est_days)} أيام"
                elif est_days <= 7:
                    urgency = "warning"
                    badge = f"متبقي نحو {int(est_days)} أيام"
                else:
                    urgency = "caution"
                    badge = f"متبقي {int(est_days)} يوم"

            it["estimated_days"] = est_days
            it["daily_burn_rate"] = round(daily_burn, 2)
            it["urgency_level"] = urgency
            it["urgency_badge"] = badge

        return items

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
            table_names = inspector.get_table_names()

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
