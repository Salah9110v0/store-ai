"""Every file here holds the same small shop, written the way different shop programs export it."""
import datetime as dt
import json
import random

import pandas as pd
import pytest

from backend.ai.metric_query import MetricQueryEngine
from backend.commercial.analytics import CommercialAnalytics
from backend.data_connector import UniversalDataConnector
from backend.table_importer import ROLE_LABELS, ROLE_NAMES, import_file, role_of

ITEMS = [("حليب نيدو 900غ", "ألبان", 4.25, 5.5), ("رز بسمتي 5كغ", "حبوب", 6, 7.75), ("سكر 1كغ", "حبوب", .5, .65),
         ("شاي ليبتون", "مشروبات", 2, 2.9), ("زيت ذرة 1.8ل", "زيوت", 3.1, 4), ("قهوة العميد", "مشروبات", 3.5, 4.75)]
HEADERS = ["رقم الفاتورة", "تاريخ الفاتورة", "اسم العميل", "اسم الصنف", "المجموعة", "الكمية", "سعر الوحدة", "الإجمالي"]
TO_ARABIC = str.maketrans("0123456789.", "٠١٢٣٤٥٦٧٨٩٫")


def _shop() -> pd.DataFrame:
    rnd, rows, number, day = random.Random(5), [], 1000, dt.date(2026, 1, 3)
    while day <= dt.date(2026, 6, 28):
        for _ in range(2):
            number += 1
            customer = rnd.choice(["أحمد علي", "سارة خليل", "زبون نقدي"])
            for name, group, _cost, price in rnd.sample(ITEMS, rnd.randint(1, 3)):
                qty = rnd.randint(1, 5)
                rows.append((number, day, customer, name, group, qty, price, round(qty * price, 2)))
        day += dt.timedelta(days=2)
    return pd.DataFrame(rows, columns=HEADERS)


SHOP = _shop()
TRUTH = {
    "كم إجمالي المبيعات؟": round(SHOP["الإجمالي"].sum(), 2),
    "كم عدد الفواتير؟": SHOP["رقم الفاتورة"].nunique(),
    "كم قطعة بعنا؟": SHOP["الكمية"].sum(),
    "كم مبيعات شهر 6؟": round(SHOP[SHOP["تاريخ الفاتورة"] >= dt.date(2026, 6, 1)]["الإجمالي"].sum(), 2),
}
TOP_ITEM = SHOP.groupby("اسم الصنف")["الكمية"].sum().idxmax()
DAY_FIRST = SHOP.assign(**{"تاريخ الفاتورة": [d.strftime("%d/%m/%Y") for d in SHOP["تاريخ الفاتورة"]]})


def _renamed(*names, frame=SHOP):
    return frame.set_axis(list(names), axis=1)


def _excel(sheet="المبيعات", frame=SHOP):
    return lambda p: frame.to_excel(p, index=False, sheet_name=sheet)


def _title_rows(path):
    with pd.ExcelWriter(path) as w:
        SHOP.to_excel(w, index=False, sheet_name="تقرير", startrow=4)
        w.sheets["تقرير"]["A1"], w.sheets["تقرير"]["A2"] = "سوبر ماركت النور", "من 01/01/2026 الى 30/06/2026"


def _total_row(path):
    total = pd.DataFrame([["الإجمالي"] + [None] * 4 + [SHOP["الكمية"].sum(), None, SHOP["الإجمالي"].sum()]], columns=HEADERS)
    pd.concat([SHOP, total]).to_excel(path, index=False)


def _repeated_header(path):
    middle = pd.DataFrame([HEADERS], columns=HEADERS)
    pd.concat([SHOP[:100], middle, SHOP[100:]]).to_excel(path, index=False)


def _months(path, everything=False):
    month = pd.to_datetime(SHOP["تاريخ الفاتورة"]).dt.month
    with pd.ExcelWriter(path) as w:
        if everything:
            SHOP.to_excel(w, index=False, sheet_name="الكل")
        for m in range(1, 7):
            SHOP[month == m].to_excel(w, index=False, sheet_name=f"شهر {m}")


def _invoice_total_on_every_row(path):
    frame = SHOP.assign(**{"إجمالي الفاتورة": SHOP.groupby("رقم الفاتورة")["الإجمالي"].transform("sum")})
    frame.drop(columns="الإجمالي").to_excel(path, index=False)


def _with_purchases(path):
    with pd.ExcelWriter(path) as w:
        SHOP.assign(**{"الكمية": 99}).rename(columns={"اسم العميل": "المورد"}).to_excel(w, index=False, sheet_name="المشتريات")
        SHOP.to_excel(w, index=False, sheet_name="المبيعات")


def _arabic_digits(path):
    SHOP.assign(**{
        "الكمية": [str(q).translate(TO_ARABIC) for q in SHOP["الكمية"]],
        "الإجمالي": [f"{t:.2f}".translate(TO_ARABIC) for t in SHOP["الإجمالي"]],
        "تاريخ الفاتورة": [d.strftime("%Y/%m/%d").translate(TO_ARABIC) for d in SHOP["تاريخ الفاتورة"]],
    }).to_excel(path, index=False)


FILES = {
    "plain.xlsx": _excel("حركة المبيعات"),
    "sheet1.xlsx": _excel("Sheet1"),
    "day_first.xlsx": _excel(frame=DAY_FIRST),
    "title_rows.xlsx": _title_rows,
    "total_row.xlsx": _total_row,
    "repeated_header.xlsx": _repeated_header,
    "money_text.xlsx": _excel(frame=SHOP.assign(**{c: [f"{v:,.2f} د.أ" for v in SHOP[c]] for c in ("سعر الوحدة", "الإجمالي")})),
    "arabic_digits.xlsx": _arabic_digits,
    "cp1256.csv": lambda p: DAY_FIRST.to_csv(p, index=False, encoding="cp1256"),
    "semicolon.csv": lambda p: DAY_FIRST.to_csv(p, index=False, encoding="utf-8-sig", sep=";"),
    "decimal_comma.csv": lambda p: DAY_FIRST.to_csv(p, index=False, encoding="utf-8", sep=";", decimal=","),
    "tabs.csv": lambda p: _renamed("Invoice No", "Date", "Customer", "Item", "Category", "Qty", "Price", "Total", frame=DAY_FIRST).to_csv(p, index=False, sep="\t"),
    "english.xlsx": _excel("Sales Report", _renamed("Invoice No", "Date", "Customer", "Description", "Group", "Qty", "Price", "Line Total")),
    "other_words.xlsx": _excel("ورقة1", _renamed("رقم السند", "التاريخ", "الزبون", "البيان", "الصنف الرئيسي", "العدد", "السعر", "القيمة")),
    "months.xlsx": _months,
    "months_and_all.xlsx": lambda p: _months(p, everything=True),
    "invoice_total.xlsx": _invoice_total_on_every_row,
    "no_total.xlsx": _excel(frame=SHOP.drop(columns="الإجمالي")),
    "with_purchases.xlsx": _with_purchases,
}


@pytest.fixture
def connect(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_AI_DATA_DIR", str(tmp_path / "app"))
    opened = []

    def _connect(write, name="shop.xlsx", roles=None):
        path = tmp_path / name
        write(path)
        cfg = {"source_type": "csv" if name.endswith("csv") else "excel", "file_path": str(path)}
        if roles:
            cfg["column_roles"] = {str(path): roles}
        (tmp_path / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        opened.append(UniversalDataConnector(config_path=str(tmp_path / "config.json")))
        assert opened[-1].engine is not None, opened[-1].connect()[1]
        return opened[-1]

    yield _connect
    for dc in opened:
        dc.close()


def number(dc, question):
    answer = MetricQueryEngine(dc).answer(question, None, "")
    return answer["rows"][0][answer["main"]] if answer and answer["rows"] else None


@pytest.mark.parametrize("name", FILES)
def test_same_numbers_from_every_kind_of_file(connect, name):
    dc = connect(FILES[name], name)
    engine = MetricQueryEngine(dc)
    for question, truth in TRUTH.items():
        answer = engine.answer(question, None, "")
        assert answer, question
        assert answer["rows"][0][answer["main"]] == pytest.approx(truth), question
    top = engine.answer("شو أكثر صنف مبيعاً؟", None, "")["rows"][0]
    assert TOP_ITEM in top.values()
    assert CommercialAnalytics().compute_period_comparison(dc)["reference_date"] == str(SHOP["تاريخ الفاتورة"].max())


def test_returns_are_subtracted_and_cancelled_rows_ignored(connect):
    sales = SHOP.assign(**{"نوع الفاتورة": "بيع"})
    back = sales.sample(12, random_state=1).assign(**{"نوع الفاتورة": "مرتجع", "رقم الفاتورة": range(7000, 7012)})
    void = sales.sample(5, random_state=2).assign(**{"نوع الفاتورة": "ملغي", "رقم الفاتورة": range(8000, 8005)})
    dc = connect(_excel(frame=pd.concat([sales, back, void])))
    assert number(dc, "كم إجمالي المبيعات؟") == pytest.approx(TRUTH["كم إجمالي المبيعات؟"] - back["الإجمالي"].sum())
    assert number(dc, "كم قطعة بعنا؟") == TRUTH["كم قطعة بعنا؟"] - back["الكمية"].sum()
    assert number(dc, "كم عدد الفواتير؟") == TRUTH["كم عدد الفواتير؟"]
    assert len(dc.imported_tables[0]["notes"]) == 2


def test_cost_from_the_item_list_gives_profit_and_shortages(connect):
    stock = pd.DataFrame([(f"00{i + 1}", n, c, cost, price, [40, 3, 0, 25, 8, 60][i], 5) for i, (n, c, cost, price) in enumerate(ITEMS)],
                         columns=["رقم المادة", "اسم المادة", "المجموعة", "سعر التكلفة", "سعر البيع", "الرصيد الحالي", "حد الطلب"])

    def write(path):
        with pd.ExcelWriter(path) as w:
            SHOP.to_excel(w, index=False, sheet_name="فواتير")
            stock.to_excel(w, index=False, sheet_name="المواد")

    dc = connect(write)
    cost = SHOP["اسم الصنف"].map({n: c for n, _, c, _ in ITEMS}) * SHOP["الكمية"]
    assert number(dc, "كم ربحنا؟") == pytest.approx((SHOP["الإجمالي"] - cost).sum(), abs=0.01)
    assert number(dc, "كم المخزون؟") == 136
    low = dc.check_low_stock()
    assert {i["product_name"] for i in low} == {"رز بسمتي 5كغ", "سكر 1كغ"} and {i["product_code"] for i in low} == {"002", "003"}
    assert next(i for i in low if i["quantity"] == 3)["daily_burn_rate"] > 0


def test_stock_file_does_not_pretend_to_have_sales(connect):
    stock = pd.DataFrame([(n, 5.0, 10) for n, *_ in ITEMS], columns=["اسم المادة", "السعر", "الكمية"])
    engine = MetricQueryEngine(connect(_excel("جرد", stock)))
    assert engine.answer("شو أكثر صنف مبيعاً؟", None, "") is None
    assert "مخزون بس" in engine.missing_data_note("شو أكثر صنف مبيعاً؟")
    assert [c["title"] for c in engine.overview("")] == ["المخزون الحالي", "عدد الأصناف", "قيمة المخزون بسعر البيع", "بنود وصلت حد النواقص"]


def test_an_item_listed_twice_does_not_count_its_sales_twice(tmp_path, monkeypatch):
    """A database of invoices whose product list has one name more than once (one song on three albums, one shirt
    in two sizes): the items that stopped selling show their sales counted once. Chinook showed The Trooper five
    times bigger than it sold, because every sale met each of the five rows of its name."""
    import sqlite3
    monkeypatch.setenv("STORE_AI_DATA_DIR", str(tmp_path / "app"))
    path = tmp_path / "music.db"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE Genre (GenreId INTEGER PRIMARY KEY, Name TEXT);
        CREATE TABLE Track (TrackId INTEGER PRIMARY KEY, Name TEXT, GenreId INTEGER REFERENCES Genre(GenreId), UnitPrice NUMERIC);
        CREATE TABLE Customer (CustomerId INTEGER PRIMARY KEY, FirstName TEXT, LastName TEXT, City TEXT);
        CREATE TABLE Invoice (InvoiceId INTEGER PRIMARY KEY, CustomerId INTEGER REFERENCES Customer(CustomerId), InvoiceDate TEXT, Total NUMERIC);
        CREATE TABLE InvoiceLine (InvoiceLineId INTEGER PRIMARY KEY, InvoiceId INTEGER REFERENCES Invoice(InvoiceId),
                                  TrackId INTEGER REFERENCES Track(TrackId), UnitPrice NUMERIC, Quantity INTEGER);
        INSERT INTO Genre VALUES (1, 'Rock'), (2, 'Jazz');
        INSERT INTO Track VALUES (1, 'The Trooper', 1, 0.99), (2, 'The Trooper', 1, 0.99), (3, 'The Trooper', 2, 0.99),
                                 (4, 'Blue Train', 2, 0.99), (5, 'Walkabout', 1, 1.99);
        INSERT INTO Customer VALUES (1, 'Ana', 'Silva', 'Lisbon'), (2, 'Tom', 'Ray', 'Paris');""")
    day, invoice, line = dt.date(2025, 1, 1), 0, 0
    while day <= dt.date(2025, 12, 31):
        invoice += 1
        db.execute("INSERT INTO Invoice VALUES (?, ?, ?, 0)", (invoice, 1 + invoice % 2, f"{day} 00:00:00"))
        for track in ([1, 4, 5] if day < dt.date(2025, 10, 1) else [4, 5]):  # The Trooper stops in October
            line += 1
            db.execute("INSERT INTO InvoiceLine VALUES (?, ?, ?, ?, 1)", (line, invoice, track, 1.99 if track == 5 else 0.99))
        day += dt.timedelta(days=5)
    db.commit()
    sold = db.execute("SELECT SUM(UnitPrice * Quantity) FROM InvoiceLine WHERE TrackId = 1").fetchone()[0]
    db.close()
    (tmp_path / "config.json").write_text(json.dumps({"source_type": "sqlite", "file_path": str(path)}), encoding="utf-8")
    dc = UniversalDataConnector(config_path=str(tmp_path / "config.json"))
    try:
        rows = MetricQueryEngine(dc).answer("شو الأصناف اللي ما انباعت آخر 30 يوم؟", None, "")["rows"]
        assert [r["product_name"] for r in rows] == ["The Trooper"]
        assert rows[0]["إجمالي_المبيعات"] == pytest.approx(sold, abs=0.01)
    finally:
        dc.close()


def test_sales_without_an_item_list_still_know_prices_and_stopped_items(connect):
    stopped = SHOP[~((SHOP["اسم الصنف"] == "شاي ليبتون") & (SHOP["تاريخ الفاتورة"] > dt.date(2026, 4, 30)))]
    dc = connect(_excel(frame=stopped))
    engine = MetricQueryEngine(dc)
    assert 2.9 in engine.answer("كم سعر شاي ليبتون؟", None, "")["rows"][0].values()
    rows = engine.answer("شو الأصناف اللي ما انباعت آخر 30 يوم؟", None, "")["rows"]
    assert [r["product_name"] for r in rows] == ["شاي ليبتون"]
    assert "ما لقيت فيها كميات المخزون" in engine.missing_data_note("كشف النواقص")
    assert "سعر التكلفة" in engine.missing_data_note("كم ربحنا؟")
    assert dc.check_low_stock() == [] and "كشف النواقص" not in engine.example_questions()


@pytest.mark.parametrize("names", [["F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8"], None])
def test_columns_without_useful_names_are_understood_from_their_values(connect, names):
    """"F1", "F2"... or no header row at all."""
    def write(path):
        frame = SHOP.set_axis(names, axis=1) if names else SHOP
        frame.to_excel(path, index=False, header=bool(names), sheet_name="Sheet1")

    dc = connect(write)
    for question, expected in TRUTH.items():
        assert number(dc, question) == pytest.approx(expected, abs=0.01), question
    roles = {c["role"] for c in dc.imported_tables[0]["columns"]}
    assert {"invoice", "date", "customer", "product", "category", "qty", "unit_price", "total"} <= roles
    assert any("تأكد منها" in n for n in dc.imported_tables[0]["notes"])


def test_daily_summary_counts_the_written_invoices(connect):
    daily = SHOP.groupby("تاريخ الفاتورة").agg(n=("رقم الفاتورة", "nunique"), s=("الإجمالي", "sum")).reset_index().set_axis(["اليوم", "عدد الفواتير", "المبيعات"], axis=1)
    engine = MetricQueryEngine(connect(_excel("ملخص", daily)))
    for question in ("كم إجمالي المبيعات؟", "كم عدد الفواتير؟", "كم مبيعات شهر 6؟"):
        answer = engine.answer(question, None, "")
        assert answer["rows"][0][answer["main"]] == pytest.approx(TRUTH[question])


def test_employee_sales_and_hour(connect):
    people = ["ليلى", "عمر"]
    frame = SHOP.assign(**{"اسم البائع": [people[n % 2] for n in SHOP["رقم الفاتورة"]], "الوقت": [dt.time(9 + n % 12, 30) for n in SHOP["رقم الفاتورة"]]})
    engine = MetricQueryEngine(connect(_excel(frame=frame)))
    best = engine.answer("مين أكثر موظف باع؟", None, "")["rows"][0]
    assert frame.groupby("اسم البائع")["الإجمالي"].sum().idxmax() in best.values()
    assert "hour" in engine._load().sales["fields"]


def test_user_choice_of_a_column_wins(connect):
    frame = SHOP.rename(columns={"اسم الصنف": "خانة 4"})
    assert MetricQueryEngine(connect(_excel(frame=frame))).answer("شو أكثر صنف مبيعاً؟", None, "") is None
    dc = connect(_excel(frame=frame), roles={"خانة 4": "product"})
    assert TOP_ITEM in MetricQueryEngine(dc).answer("شو أكثر صنف مبيعاً؟", None, "")["rows"][0].values()


def test_currency_written_in_the_file(tmp_path):
    for header, value, symbol in (("السعر", "5.50 د.أ", "د.أ"), ("Price (SAR)", 5.5, "ر.س"), ("السعر", 5.5, "")):
        path = tmp_path / "c.xlsx"
        pd.DataFrame({"اسم الصنف": ["شاي"], header: [value], "الكمية": [1]}).to_excel(path, index=False)
        table = import_file(str(path))[0]
        assert table.currency == symbol and table.frame["سعر_البيع"][0] == 5.5


def test_codes_and_phones_are_not_changed(tmp_path):
    path = tmp_path / "items.csv"
    path.write_text("كود الصنف,اسم الصنف,هاتف,السعر,الكمية\n00123,M-5,0791234567,\"1,250.50\",3\n00124,2024,0781234567,(12.5),4\n", encoding="utf-8")
    row = import_file(str(path), True)[0].frame.iloc[0]
    assert list(row) == ["00123", "M-5", "0791234567", 1250.5, 3]


def test_broken_file_keeps_the_working_data(connect, tmp_path):
    dc = connect(FILES["plain.xlsx"])
    dc.config = {"source_type": "excel", "file_path": str(tmp_path / "bad.xlsx")}
    (tmp_path / "bad.xlsx").write_bytes(b"PK\x03\x04 not a workbook")
    assert dc.connect()[0] is False
    assert dc.execute_query("SELECT COUNT(*) AS n FROM [حركة_المبيعات]")[1][0]["n"] == len(SHOP)


def test_other_data_keeps_its_own_names(tmp_path):
    path = tmp_path / "cities.csv"
    path.write_text("City,Population,Area km2\nAmman,4000000,1680\nIrbid,2000000,1572\n", encoding="utf-8")
    table = import_file(str(path), True)[0]
    assert table.kind == "" and list(table.frame.columns) == ["City", "Population", "Area km2"]


@pytest.mark.parametrize("header, role", [
    ("صافي المبيعات", "net"), ("الإجمالي بعد الخصم", "net"), ("المبلغ (دينار)", "total"), ("سعر الشراء", "cost"), ("UnitPrice", "unit_price"),
    ("InvoiceNo", "invoice"), ("الكمية المتوفرة", "stock"), ("تاريخ الانتهاء", ""), ("رقم الهاتف", ""), ("كمية مباعة", "qty"), ("باركود", "code"),
    ("اسم المستخدم", "employee"), ("نوع الدفع", "payment"), ("المستودع", "branch"), ("ضريبة المبيعات", "tax"), ("عدد الفواتير", "invoice_count"),
])
def test_headers(header, role):
    assert role_of(header) == role


def test_every_role_has_a_label():
    assert set(ROLE_NAMES) == set(ROLE_LABELS) - {""}
