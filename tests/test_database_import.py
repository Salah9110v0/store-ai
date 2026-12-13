"""The same small shop in the databases of different programs must give the same numbers."""
import json
import sqlite3
import time

import pytest

import db_shapes as shop
from backend.ai.metric_query import MetricQueryEngine
from backend.data_connector import UniversalDataConnector

TRUTH = shop.TRUTH


@pytest.fixture
def connect(tmp_path):
    made = []

    def _connect(write, name="shop.db"):
        path = tmp_path / name
        write(str(path))
        config = tmp_path / "config.json"
        config.write_text(json.dumps({"source_type": "sqlite", "file_path": str(path)}), encoding="utf-8")
        made.append(UniversalDataConnector(str(config)))
        made[-1].FILE_CHECK_SECONDS = 0
        return made[-1]

    yield _connect
    for dc in made:
        dc.close()


def number(engine, question):
    answer = engine.answer(question, None, "")
    assert answer, question
    return [v for v in answer["rows"][0].values() if isinstance(v, (int, float))][0]


def by_name(engine, question):
    answer = engine.answer(question, None, "")
    assert answer, question
    rows = [list(r.values()) for r in answer["rows"]]
    return {r[0]: round(next(v for v in r[1:] if isinstance(v, float)), 2) for r in rows}


@pytest.mark.parametrize("layout", shop.SHOPS)
def test_every_layout_gives_the_same_numbers(connect, layout):
    dc = connect(shop.SHOPS[layout])
    engine = MetricQueryEngine(dc)
    assert number(engine, "كم إجمالي المبيعات؟") == pytest.approx(TRUTH["sales"], abs=0.02)
    assert number(engine, "كم مبيعات شهر 6؟") == pytest.approx(TRUTH["june"], abs=0.02)
    assert number(engine, "كم عدد الفواتير؟") == TRUTH["invoices"]
    assert number(engine, "كم قطعة بعنا؟") == TRUTH["units"]
    assert number(engine, "كم ربحنا؟") == pytest.approx(TRUTH["profit"], abs=0.05)
    assert TRUTH["top_item"] in engine.answer("شو أكثر صنف مبيعاً؟", None, "")["rows"][0].values()
    assert by_name(engine, "مبيعات كل زبون") == pytest.approx(TRUTH["customer"], abs=0.02)
    assert by_name(engine, "مبيعات كل تصنيف") == pytest.approx(TRUTH["group"], abs=0.02)
    if layout != "odoo_like":
        assert by_name(engine, "مبيعات كل فرع") == pytest.approx(TRUTH["branch"], abs=0.02)
    if layout != "one_bill_table":
        assert by_name(engine, "مبيعات كل موظف") == pytest.approx(TRUTH["employee"], abs=0.02)
    low = {i["product_name"] for i in dc.check_low_stock()}
    assert {"سكر 1كغ", "رز بسمتي 5كغ"} == low
    assert number(engine, "كم باقي شاي ليبتون؟") == 75


@pytest.mark.parametrize("layout", shop.WELL_KNOWN)
def test_well_known_designs(connect, layout):
    engine = MetricQueryEngine(connect(shop.WELL_KNOWN[layout]))
    assert number(engine, "كم إجمالي المبيعات؟") == pytest.approx(shop.WELL_KNOWN_SALES[layout], abs=0.1)
    assert number(engine, "كم عدد الفواتير؟") == TRUTH["invoices"]
    assert set(by_name(engine, "مبيعات كل زبون")) == set(shop.CUSTOMERS)
    if layout != "sakila":
        sold = shop.sl.groupby("item")["qty"].sum()
        assert shop.ITEMS.set_index("id")["name"][sold.idxmax()] in engine.answer("شو أكثر صنف مبيعاً؟", None, "")["rows"][0].values()


def test_one_flat_table_with_program_names(connect):
    engine = MetricQueryEngine(connect(shop.one_flat_table))
    expected = round(float(shop.HEADS[shop.HEADS["kind"] == "sale"]["net"].sum()), 2)
    assert number(engine, "كم إجمالي المبيعات؟") == pytest.approx(expected, abs=0.05)
    assert "زبون" not in str(engine.answer("شو أكثر صنف مبيعاً؟", None, "")["rows"][0])


def test_a_new_sale_is_seen_without_reconnecting(connect):
    dc = connect(shop.english)
    engine = MetricQueryEngine(dc)
    before, version = number(engine, "كم إجمالي المبيعات؟"), dc.data_version
    time.sleep(0.02)
    con = sqlite3.connect(dc.config["file_path"])
    con.execute("INSERT INTO SalesInvoices VALUES (99999, '2026-07-01', 1, 1, 1, 1, 100, 0, 100)")
    con.execute("INSERT INTO SalesInvoiceDetails VALUES (99999, 99999, 1, 10, 10, 100)")
    con.commit()
    con.close()
    assert number(engine, "كم إجمالي المبيعات؟") == pytest.approx(before + 100, abs=0.01)
    assert dc.data_version > version


def test_a_program_that_writes_beside_the_database_is_seen(connect):
    """WAL: new sales are in shop.db-wal, and the database file itself does not change."""
    dc = connect(lambda p: shop.save(p, {"sales_invoices": shop.pick(shop.HEADS[shop.HEADS["kind"] == "sale"], id="id", date="date", customer="customer", total="net")}, journal="WAL"))
    engine = MetricQueryEngine(dc)
    before = number(engine, "كم إجمالي المبيعات؟")
    con = sqlite3.connect(dc.config["file_path"])
    con.execute("INSERT INTO sales_invoices VALUES (99999, '2026-07-01', 1, 50)")
    con.commit()
    assert number(engine, "كم إجمالي المبيعات؟") == pytest.approx(before + 50, abs=0.01)
    con.close()


def test_the_source_is_never_written_and_passwords_are_not_copied(connect):
    dc = connect(shop.english)
    with pytest.raises(Exception):
        with dc.source_engine.begin() as conn:
            conn.exec_driver_sql("DELETE FROM Items")
    assert "Password" not in dc.get_schema()


def test_a_database_that_is_not_a_shop_gets_names_in_place_of_numbers(connect):
    dc = connect(shop.hr)
    assert {t["kind"] for t in dc.imported_tables} == {"other"} and set(dc.get_table_names()) == {"departments", "employees"}