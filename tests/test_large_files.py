"""A file that does not fit in memory is read in parts. The result must be what reading it at once would give."""
import csv
import json
import os
import random
import sqlite3
from datetime import date, timedelta

import pandas as pd
import pytest

from backend import large_files
from backend.ai.metric_query import MetricQueryEngine
from backend.ai.table_query import TableQueryEngine
from backend.data_connector import TOO_SLOW, UniversalDataConnector
from backend.large_files import ImportCancelled, event_of, import_in_parts, reads_in_parts
from backend.table_importer import import_file


def write(path, rows, sep=",", encoding="utf-8"):
    with open(path, "w", newline="", encoding=encoding) as f:
        csv.writer(f, delimiter=sep).writerows(rows)
    return str(path)


def connect(path, config=None):
    settings = os.path.splitext(path)[0] + "_config.json"
    with open(settings, "w", encoding="utf-8") as f:
        json.dump(config or {"source_type": "csv", "file_path": path}, f)
    return UniversalDataConnector(config_path=settings)


def shop_rows(n=3000, style="%d/%m/%Y"):
    """Early dates have days up to 12 only, so the order of day and month is known from later rows."""
    r, rows = random.Random(5), [["Invoice", "Date", "Branch", "Item", "Quantity", "Unit Price", "Total", "Customer"]]
    items = {f"Item {i:03d}": round(r.uniform(1, 90), 2) for i in range(40)}
    for i in range(n):
        item, qty = r.choice(list(items)), r.randint(1, 6)
        day = date(2025, 1, 1) + timedelta(days=i * 200 // n)
        rows.append([f"INV-{i // 3}", day.strftime(style), r.choice(["Amman", "Irbid"]), item, qty, items[item], f"{qty * items[item]:,.2f}", r.choice(["Sara", "Omar", ""])])
    return rows


def in_parts(tmp_path, path, monkeypatch, size=400, roles=None):
    monkeypatch.setattr(large_files, "PART_ROWS", size)
    out = str(tmp_path / f"out_{size}.db")
    tables = import_in_parts(path, out, roles)
    with sqlite3.connect(out) as conn:
        return tables, {t.name: pd.read_sql_query(f'SELECT * FROM "{t.name}"', conn) for t in tables}


@pytest.mark.parametrize("style", ["%d/%m/%Y", "%m/%d/%Y", "%Y-%m-%d"])
def test_parts_give_the_same_tables_as_reading_at_once(tmp_path, monkeypatch, style):
    path = write(tmp_path / "sales.csv", shop_rows(style=style))
    whole = import_file(path, True)
    tables, frames = in_parts(tmp_path, path, monkeypatch)
    assert [(t.name, t.kind, t.row_count) for t in tables] == [(t.name, t.kind, len(t.frame)) for t in whole]
    for t in whole:
        ours = frames[t.name][list(t.frame.columns)]
        by = list(t.frame.columns)
        a = t.frame.astype(object).where(t.frame.notna(), None).map(str).sort_values(by).reset_index(drop=True)
        b = ours.astype(object).where(ours.notna(), None).map(str).sort_values(by).reset_index(drop=True)
        same = [c for c in by if not a[c].equals(b[c])]
        assert not same, (t.name, same, a[same].head(3), b[same].head(3))


def test_total_row_at_the_end_is_not_a_sale(tmp_path, monkeypatch):
    rows = shop_rows(1200)
    total = sum(float(r[6].replace(",", "")) for r in rows[1:])
    rows.append(["Total", "", "", "", "", "", f"{total:,.2f}", ""])
    tables, frames = in_parts(tmp_path, write(tmp_path / "s.csv", rows), monkeypatch)
    assert len(frames[tables[0].name]) == 1200


def test_other_separator_and_arabic_file(tmp_path, monkeypatch):
    rows = [["رقم الفاتورة", "التاريخ", "الصنف", "الكمية", "السعر", "الإجمالي"]] + [[i, f"2025-03-{i % 28 + 1:02d}", "قميص" if i % 2 else "حذاء", 2, 5, 10] for i in range(900)]
    tables, frames = in_parts(tmp_path, write(tmp_path / "مبيعات.csv", rows, ";", "cp1256"), monkeypatch)
    sales = frames[tables[0].name]
    assert tables[0].kind == "sales" and len(sales) == 900
    assert set(sales["اسم_الصنف"]) == {"قميص", "حذاء"}


# ------------------------------------------------------------- the log of a web shop
def log_rows(n=4000):
    r, rows = random.Random(9), [["event_time", "event_type", "product_id", "category_code", "brand", "price", "user_id", "user_session"]]
    for i in range(n):
        p = r.randint(1, 30)
        event = "view" if p > 25 else r.choices(["view", "cart", "purchase"], [80, 12, 8])[0]  # 26 to 30 are never bought
        rows.append([f"2025-{4 + i * 2 // n:02d}-{i * 56 // n % 28 + 1:02d} 1{i % 10}:20:00 UTC", event, 1000 + p, "" if p % 7 == 0 else f"electronics.kind{p % 4}",
                     "" if p % 5 == 0 else f"maker{p % 3}", f"{p * 1.5:.2f}", 500 + i % 90, f"s-{i // 4}"])
    return rows


@pytest.fixture
def web_shop(tmp_path, monkeypatch):
    rows = log_rows()
    path = write(tmp_path / "events.csv", rows)
    monkeypatch.setattr("backend.data_connector.get_large_cache_dir", lambda source: str(tmp_path))
    db = connect(path)
    yield db, rows[1:], path
    db.engine.dispose()


def test_visitor_log_becomes_sales_and_daily_counts(web_shop):
    db, rows, path = web_shop
    bought = [r for r in rows if r[1] == "purchase"]
    assert reads_in_parts(path)
    count = lambda sql: db.execute_query(sql)[1][0]  # noqa: E731
    sold = count('SELECT COUNT(*) AS n, ROUND(SUM("إجمالي_المبلغ"), 2) AS money, COUNT(DISTINCT "رقم_الفاتورة") AS bills FROM "المبيعات"')
    assert (sold["n"], sold["money"], sold["bills"]) == (len(bought), round(sum(float(r[5]) for r in bought), 2), len({r[7] for r in bought}))
    seen = count('SELECT SUM("المشاهدات") AS v, SUM("الإضافات_للسلة") AS c, SUM("مرات_الشراء") AS b FROM "نشاط_الأصناف"')
    assert [seen[k] for k in "vcb"] == [sum(r[1] == e for r in rows) for e in ("view", "cart", "purchase")]


def test_items_without_brand_or_category_have_clean_names(web_shop):
    names = [r["n"] for r in web_shop[0].execute_query('SELECT DISTINCT "اسم_الصنف" AS n FROM "نشاط_الأصناف"')[1]]
    assert len(names) == 30 and not [n for n in names if "nan" in n.split() or "None" in n.split()]


def test_questions_about_visits(web_shop):
    db, rows, _ = web_shop
    shop, tables = MetricQueryEngine(db), TableQueryEngine(db)
    ask = lambda q: shop.answer(q) or tables.answer(q)  # noqa: E731
    views, buys = (sum(r[1] == e for r in rows) for e in ("view", "purchase"))
    assert f"{round(100 * buys / views, 2)}" in ask("كم معدل التحويل؟")["summary"]
    assert "5." in ask("كم صنف ما انباع منه ولا قطعة؟")["summary"]
    assert {r["product_name"].split()[-1] for r in ask("شو الأصناف اللي إلها مشاهدات كثير بس ما انباعت؟")["rows"]} == {"1026", "1027", "1028", "1029", "1030"}
    maker = sum(r[1] == "view" and r[4] == "maker1" and r[0] < "2025-05" for r in rows)
    assert f"{maker:,}" in ask("مشاهدات maker1 بشهر 4")["summary"]
    best = ask("أكثر ماركة مشاهدات")["summary"]
    assert best.startswith("maker") and "None" not in best


def test_event_words():
    assert [event_of(w)[0] for w in ("purchase", "Add to cart", "page_view", "remove_from_cart", "شراء", "Amman", "")] == ["buy", "look", "look", "look", "buy", "", ""]


# ------------------------------------------------------------- the program around it
def test_saved_copy_is_used_again_until_the_file_changes(tmp_path, monkeypatch, web_shop):
    db, rows, path = web_shop
    calls = []
    real = large_files.import_in_parts
    monkeypatch.setattr("backend.data_connector.import_in_parts", lambda *a, **k: calls.append(1) or real(*a, **k))
    again = connect(path)
    assert not calls and again.execute_query('SELECT COUNT(*) AS n FROM "المبيعات"')[1]
    again.engine.dispose()
    write(path, [["event_time", "event_type", "product_id", "category_code", "brand", "price", "user_id", "user_session"]] + rows + rows[:400])
    newer = connect(path)  # opens with what is saved, then reads the new file
    assert not calls and newer.execute_query('SELECT COUNT(*) AS n FROM "المبيعات"')[1]
    newer._checked_at = newer._read_at = 0
    newer.check_and_sync_live_changes()
    if newer._worker:
        newer._worker.join(60)
    assert calls and newer.execute_query('SELECT SUM("المشاهدات") AS v FROM "نشاط_الأصناف"')[1][0]["v"] == sum(r[1] == "view" for r in rows + rows[:400])
    newer.engine.dispose()


def test_cancel_leaves_nothing_behind(tmp_path, monkeypatch):
    monkeypatch.setattr(large_files, "PART_ROWS", 200)
    monkeypatch.setattr("backend.data_connector.get_large_cache_dir", lambda source: str(tmp_path / "copies"))
    (tmp_path / "copies").mkdir()
    db = connect(write(tmp_path / "shop.csv", shop_rows(30)))
    db.config = {"source_type": "csv", "file_path": write(tmp_path / "events.csv", log_rows())}
    monkeypatch.setattr(type(db._cancelled), "clear", lambda self: self.set())
    with pytest.raises(ImportCancelled):
        db._load_in_parts(db.config["file_path"])
    assert not list((tmp_path / "copies").iterdir()) and db.load_progress() == {"active": False}


def test_a_query_that_never_ends_is_stopped(web_shop):
    endless = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT MAX(i) AS m FROM n"
    assert web_shop[0].execute_query(endless, seconds=1)[2] == TOO_SLOW


def test_names_are_found_among_very_many(web_shop, monkeypatch):
    monkeypatch.setattr("backend.ai.metric_query.MAX_NAMES", 12)
    db, rows, _ = web_shop
    answer = MetricQueryEngine(db).answer("كم بعنا من 1024؟")
    assert str(sum(r[1] == "purchase" and r[2] == 1024 for r in rows)) in answer["summary"]
