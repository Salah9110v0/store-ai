"""A supermarket database the way shop programs keep it (scripts/make_test_store.py, small here), asked like an owner
asks, with every answer compared with SQL written by hand on the original tables.

It has what made the program wrong before: a discount on some rows of an invoice, customers and employees with the same
name, sales with no customer written, branches in different cities, and more rows than the memory allows."""
import importlib.util
import json
import os
import sqlite3

import pytest

from backend.ai.metric_query import MetricQueryEngine
from backend.data_connector import UniversalDataConnector

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("make_test_store", os.path.join(ROOT, "scripts", "make_test_store.py"))
make_test_store = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_test_store)

LINES = ("invoice_items it JOIN invoices v ON v.invoice_id = it.invoice_id JOIN products p ON p.product_id = it.product_id "
         "JOIN categories c ON c.category_id = p.category_id JOIN branches b ON b.branch_id = v.branch_id")


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    folder = tmp_path_factory.mktemp("bigstore")
    path = str(folder / "store.db")
    make_test_store.build(path, scale=0.03)
    return path


def _connect(store, folder, monkeypatch, limit=None):
    monkeypatch.setenv("STORE_AI_DATA_DIR", str(folder / "app"))
    if limit:
        monkeypatch.setenv("STOREAI_MAX_DB_ROWS", str(limit))
    (folder / "config.json").write_text(json.dumps({"source_type": "sqlite", "file_path": store}), encoding="utf-8")
    dc = UniversalDataConnector(config_path=str(folder / "config.json"))
    assert dc.engine is not None
    return dc


@pytest.fixture
def engine(store, tmp_path, monkeypatch):
    dc = _connect(store, tmp_path, monkeypatch)
    yield MetricQueryEngine(dc), sqlite3.connect(f"file:{store}?mode=ro", uri=True)
    dc.close()


def _table(engine, question, label):
    answer = engine.answer(question, None, "")
    return {str(r[next(iter(r))]): r[label] for r in answer["rows"]}


def test_a_discount_on_one_row_stays_on_that_row(engine):
    """line_total is after the row's own discount: it was taken off again, then the invoice total spread the
    difference over the invoice's other items, so each item, category and brand was a little wrong"""
    metrics, db = engine
    want = dict(db.execute(f"SELECT c.category_name, ROUND(SUM(it.line_total), 2) FROM {LINES} GROUP BY 1").fetchall())
    got = _table(metrics, "مبيعات كل تصنيف", "إجمالي_المبيعات")
    assert got.keys() == want.keys() and all(got[k] == pytest.approx(want[k], abs=0.01) for k in want)
    discount = db.execute("SELECT SUM(discount) FROM invoice_items").fetchone()[0]
    assert next(iter(metrics.answer("كم الخصومات؟", None, "")["rows"][0].values())) == pytest.approx(discount, abs=0.01)


def test_two_customers_with_one_name_are_two_customers(engine):
    metrics, db = engine
    bought = db.execute("SELECT COUNT(DISTINCT customer_id) FROM invoices").fetchone()[0]
    assert next(iter(metrics.answer("كم عدد الزبائن؟", None, "")["rows"][0].values())) == bought
    top = metrics.answer("مين أكثر 5 زباين شراء؟", None, "")["rows"]
    assert len(top) == 5 and all(r["customer_name"] for r in top)  # the sales nobody wrote a customer for are not a customer
    best = db.execute("SELECT v.customer_id, SUM(it.line_total) s FROM invoice_items it JOIN invoices v USING(invoice_id) "
                      "WHERE v.customer_id IS NOT NULL GROUP BY 1 ORDER BY s DESC LIMIT 1").fetchone()
    assert top[0]["إجمالي_المبيعات"] == pytest.approx(best[1], abs=0.01)


def test_the_city_of_a_sale_is_its_branch_city(engine):
    metrics, db = engine
    want = dict(db.execute(f"SELECT b.city, ROUND(SUM(it.line_total), 2) FROM {LINES} GROUP BY 1").fetchall())
    got = _table(metrics, "مبيعات كل مدينة", "إجمالي_المبيعات")
    assert got.keys() == want.keys() and all(got[k] == pytest.approx(want[k], abs=0.01) for k in want)


def test_more_rows_than_the_memory_allows_are_cut_at_a_whole_day(store, tmp_path, monkeypatch):
    """Only the newest rows are read then. Before, the older invoices came back with their totals and no items,
    so a quarter of the sales had no item, category or quantity and every answer by item was off"""
    dc = _connect(store, tmp_path, monkeypatch, limit=20_000)
    try:
        conn = dc.sqlite_conn
        rows, empty, first = conn.execute('SELECT COUNT(*), SUM("اسم_الصنف" IS NULL), MIN(substr("تاريخ_البيع", 1, 10)) FROM "المبيعات"').fetchone()
        assert 0 < rows <= 20_000 and empty == 0
        db = sqlite3.connect(f"file:{store}?mode=ro", uri=True)
        want = db.execute("SELECT ROUND(SUM(line_total), 2) FROM invoice_items it JOIN invoices v USING(invoice_id) WHERE v.invoice_date >= ?", (first,)).fetchone()[0]
        assert conn.execute('SELECT ROUND(SUM("صافي_المبلغ"), 2) FROM "المبيعات"').fetchone()[0] == pytest.approx(want, abs=0.05)
        assert any(first in n and "ذاكرة" in n for t in dc.imported_tables for n in t.get("notes", []))
    finally:
        dc.close()


def test_the_audit_finds_the_items_that_stopped_selling_however_many_rows(store, tmp_path, monkeypatch):
    """The audit read every sold row into Python to find the last sale of each item: many minutes on a few million
    rows, and the rows stopped at the query limit, so items that did sell looked frozen. The database now gives the
    last sale of every item."""
    from backend.commercial.analytics import CommercialAnalytics
    monkeypatch.setattr("backend.data_connector.MAX_ROWS", 500)  # far fewer than the sold rows
    dc = _connect(store, tmp_path, monkeypatch)
    try:
        db = sqlite3.connect(f"file:{store}?mode=ro", uri=True)
        end = db.execute("SELECT MAX(invoice_date) FROM invoices").fetchone()[0][:10]
        want = db.execute(f"""SELECT COUNT(*) FROM (SELECT p.product_name FROM stock s JOIN products p USING(product_id) GROUP BY 1
            HAVING SUM(s.quantity) > 0 AND p.product_name NOT IN (SELECT p2.product_name FROM invoice_items i JOIN invoices v USING(invoice_id)
            JOIN products p2 USING(product_id) WHERE v.invoice_date >= date('{end}', '-30 day')))""").fetchone()[0]
        audit = CommercialAnalytics().run_smart_audit(dc)
        assert want > 0 and audit["summary"]["dead_stock_count"] == want
    finally:
        dc.close()


def test_what_every_screen_needs_is_worked_out_once_until_the_data_changes(store, tmp_path, monkeypatch):
    from backend.commercial.analytics import CommercialAnalytics
    dc = _connect(store, tmp_path, monkeypatch)
    try:
        sold = dc._load_item_sales()
        assert sold["total"] and dc._load_item_sales() is sold
        dc.data_version += 1  # what a new copy of the data does
        assert dc._load_item_sales() is not sold

        audit = CommercialAnalytics()
        first = audit.run_smart_audit(dc)
        first["summary"]["frozen_capital"] = "••••"  # the PIN lock masks what it is given
        again = audit.run_smart_audit(dc)
        assert again["summary"]["frozen_capital"] != "••••" and again["summary"] == audit.run_smart_audit(dc)["summary"]
    finally:
        dc.close()


def test_the_sales_copy_has_its_dates_in_an_index(store, tmp_path, monkeypatch):
    dc = _connect(store, tmp_path, monkeypatch)
    try:
        assert dc.sqlite_conn.execute('SELECT COUNT(*) FROM "المبيعات"').fetchone()[0] > 50_000
        plan = " ".join(str(r[-1]) for r in dc.sqlite_conn.execute(
            'EXPLAIN QUERY PLAN SELECT SUM("صافي_المبلغ") FROM "المبيعات" WHERE "تاريخ_البيع" >= \'2026-12-01\''))
        assert "USING INDEX" in plan
    finally:
        dc.close()


def test_many_customer_names_are_matched_in_memory_as_the_database_would(store, tmp_path, monkeypatch):
    """Thousands of customers live on the sales rows. Every question looked through all those rows for its words;
    the names are now read once and matched in memory, with the same answer"""
    import backend.ai.metric_query as mq
    monkeypatch.setattr(mq, "MAX_NAMES", 100)  # this small store then has "too many" customers, as a big one has
    dc = _connect(store, tmp_path, monkeypatch)
    try:
        def found(kept):
            monkeypatch.setattr(mq, "MOST_KEPT_NAMES", kept)
            engine, out = MetricQueryEngine(dc), {}
            for q in ("كم اشترى محمد العمري؟", "مبيعات سارة الخطيب", "شو اشترت هبه الزعبي", "كم مبيعات آخر 7 أيام؟"):
                engine._look_up_names(q)
                out[q] = sorted(v for v, _ in engine._values.get("customer", []))
            return out, engine
        by_database, _ = found(0)
        in_memory, engine = found(200_000)
        assert "customer" in engine._wide and engine._every_name["customer"]
        assert in_memory == by_database and in_memory["مبيعات سارة الخطيب"]
    finally:
        dc.close()


def test_the_summary_counts_every_slow_item_not_only_the_listed_ones(store, tmp_path, monkeypatch):
    """The audit lists its 20 most important alerts; the summary of the day said "clear 20 items" when there were more"""
    from backend.ai.owner_answers import OwnerAnswers, _items
    from backend.commercial.analytics import CommercialAnalytics
    dc = _connect(store, tmp_path, monkeypatch)
    try:
        audit = CommercialAnalytics()
        count = audit.run_smart_audit(dc)["summary"]["dead_stock_count"]
        assert count > 20  # more than the audit lists
        bridge = type("Bridge", (), {"dc": dc, "ai": None, "commercial": audit, "privacy": None})()
        dead, _, found = OwnerAnswers(bridge)._dead_stock()
        assert len(dead) <= 20 and OwnerAnswers._how_many(dead, found) == count
        leaks = OwnerAnswers(bridge).leaks("", lambda ar, en: ar)
        assert any(_items(count) in a["text"] for a in leaks["actions"])
    finally:
        dc.close()
