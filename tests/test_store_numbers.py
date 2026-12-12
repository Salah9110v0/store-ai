"""Known answers from data/pc_store.db, plus the rules for locked, unknown and follow-up questions.

The language model is switched off in every test here, so the results are repeatable.
"""
import json
import os
import shutil
import sqlite3

import pytest

from backend.ai.llm_runtime import LLMRuntime
from backend.ai_engine import StoreAIEngine
from backend.api_bridge import StoreAPIBridge
from backend.commercial.security import PrivacyPinManager
from backend.data_connector import UniversalDataConnector, validate_read_only_sql

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PC_STORE = os.path.join(ROOT_DIR, "data", "pc_store.db")


def truth(sql):
    conn = sqlite3.connect(f"file:{PC_STORE}?mode=ro", uri=True)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_AI_DATA_DIR", str(tmp_path))
    cfg = tmp_path / "source.json"
    cfg.write_text(json.dumps({"source_type": "sqlite", "file_path": PC_STORE}), encoding="utf-8")
    dc = UniversalDataConnector(config_path=str(cfg))
    ai = StoreAIEngine(dc)
    ai._get_llama = lambda: None
    yield ai
    dc.close()


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_AI_DATA_DIR", str(tmp_path))
    db_copy = tmp_path / "pc_store.db"
    shutil.copy(PC_STORE, db_copy)
    b = StoreAPIBridge()
    b.ai._get_llama = lambda: None
    assert b.update_data_source("sqlite", file_path=str(db_copy))["success"]
    yield b
    b.dc.close()


def first_value(report):
    return float(next(v for v in report["data"][0].values() if isinstance(v, (int, float))))


@pytest.mark.parametrize("question, expected", [
    ("كم عدد العملاء؟", 158),
    ("كم صنف كروت شاشة عنا؟", 8),
    ("كم إجمالي الخصومات؟", 50743.94),
    ("كم مبيعات آخر 7 أيام؟", 63514.82),
    ("كم عدد فواتير فرع العقبة؟", 663),
])
def test_known_answers(engine, question, expected):
    report = engine.process_manager_request(question)
    assert report["answered_by"] == "metric"
    assert first_value(report) == pytest.approx(expected, abs=0.01)


def test_branch_filter_is_applied(engine):
    report = engine.process_manager_request("كم مبيعات فرع إربد؟")
    expected = truth("SELECT SUM(net_amount) FROM sales s JOIN branches b USING(branch_id) WHERE b.branch_name = 'فرع إربد'")[0][0]
    assert first_value(report) == pytest.approx(expected, abs=0.01)


def test_unknown_questions_say_so_instead_of_showing_rows(engine):
    for question in ("شو الطقس اليوم؟", "كم ضريبة دفعنا؟", "كم رح نبيع الشهر الجاي؟", "كم مبيعات فرع المفرق؟"):
        report = engine.process_manager_request(question)
        assert report["scenario"] == "no_answer", question
        assert not report["data"], question


def test_follow_up_context_is_separate_for_each_chat(engine):
    engine.set_session("a")
    engine.process_manager_request("كم مبيعات فرع إربد شهر 5؟")
    engine.set_session("b")
    assert engine.last_metric_spec is None
    engine.set_session("a")
    report = engine.process_manager_request("طب وفرع العقبة؟")
    expected = truth(
        "SELECT SUM(net_amount) FROM sales s JOIN branches b USING(branch_id) "
        "WHERE b.branch_name = 'فرع العقبة' AND substr(sale_date, 1, 7) = '2026-05'")[0][0]
    assert first_value(report) == pytest.approx(expected, abs=0.01)


def test_order_by_clause_is_not_broken_by_the_sanitizer(engine):
    sql = engine._sanitize_sql_for_execution("SELECT s.sale_id FROM sales s ORDER BY s.sale_date DESC LIMIT 1")
    _, rows, error = engine.db.execute_query(sql)
    assert not error
    assert rows[0]["sale_id"] == truth("SELECT sale_id FROM sales ORDER BY sale_date DESC LIMIT 1")[0][0]


def test_charts_show_latest_months_real_names_and_chat_totals(bridge):
    charts = bridge.get_charts_data()
    months = truth("SELECT substr(sale_date, 1, 7) m, SUM(net_amount) FROM sales GROUP BY m ORDER BY m")[-12:]
    assert [label[:7] for label in charts["sales_trend"]["labels"]] == [m for m, _ in months]
    assert charts["sales_trend"]["labels"][-1] == "2026-11 (حتى يوم 15)"
    assert charts["sales_trend"]["data"] == pytest.approx([v for _, v in months], abs=0.01)
    assert not any(label.isdigit() for label in charts["top_products"]["labels"])
    assert sum(charts["categories"]["data"]) == pytest.approx(truth("SELECT SUM(subtotal) FROM sale_items")[0][0], abs=0.1)


def test_branch_chart_is_grouped_by_branch(engine):
    chart = engine.generate_custom_chart("مبيعات الفروع")
    assert set(chart["labels"]) == {n for (n,) in truth("SELECT branch_name FROM branches")}


def test_home_page_cards(engine):
    cards = engine.profile_database(force_refresh=True)["kpi_cards"]
    assert cards[0]["value"] == pytest.approx(truth("SELECT SUM(net_amount) FROM sales")[0][0], abs=0.01)
    assert cards[1]["value"] == truth("SELECT COUNT(*) FROM sales")[0][0]


def test_burn_rate_is_per_branch(tmp_path):
    db_path = tmp_path / "branches.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE stock (product_name TEXT, branch_name TEXT, quantity INTEGER, min_reorder_level INTEGER)")
    conn.execute("CREATE TABLE sales (product_name TEXT, branch_name TEXT, quantity INTEGER, sale_date TEXT)")
    conn.executemany("INSERT INTO stock VALUES (?, ?, ?, 5)", [("قميص", "عمان", 4), ("قميص", "إربد", 4)])
    conn.executemany("INSERT INTO sales VALUES (?, ?, ?, ?)", [
        ("قميص", "عمان", 10, "2026-01-01"), ("قميص", "عمان", 10, "2026-01-10"), ("حذاء", "إربد", 1, "2026-01-05")])
    conn.commit()
    conn.close()
    cfg = tmp_path / "c.json"
    cfg.write_text(json.dumps({"source_type": "sqlite", "file_path": str(db_path)}), encoding="utf-8")
    dc = UniversalDataConnector(config_path=str(cfg))
    try:
        items = {i["branch_name"]: i for i in dc.check_low_stock()}
    finally:
        dc.close()
    assert items["عمان"]["daily_burn_rate"] == 2.0
    assert items["عمان"]["estimated_days"] == 2.0
    assert items["إربد"]["estimated_days"] is None
    assert items["إربد"]["urgency_badge"] == "لا يوجد سحب"


COST_QUESTIONS = ["كم ربحنا الشهر الماضي؟", "كم هامش الربح لكل قسم؟", "كم قيمة المخزون؟"]


def test_pin_hides_cost_answers_everywhere(bridge):
    session_id = bridge.sm.active_session_id
    bridge.setup_privacy_pin("2580")
    open_reports = [bridge.ask_ai(q, session_id) for q in COST_QUESTIONS]
    assert all(r["scenario"] != "privacy_locked" and r["data"] for r in open_reports)

    bridge.lock_privacy_pin()
    for question in COST_QUESTIONS:
        report = bridge.ask_ai(question, session_id)
        assert report["scenario"] == "privacy_locked", question
        assert not report["data"] and not report["sql"], question
    assert bridge.generate_custom_chart("ارباح كل فرع")["success"] is False
    assert bridge.generate_custom_chart("مبيعات كل فرع")["success"] is True
    assert first_value(bridge.ask_ai("كم مبيعات آخر 7 أيام؟", session_id)) == pytest.approx(63514.82, abs=0.01)

    saved = [m["payload"] for m in bridge.switch_session(session_id)["messages"] if m.get("payload")]
    assert [p["scenario"] for p in saved[:3]] == ["privacy_locked"] * 3

    bridge.unlock_privacy_pin("2580")
    saved = [m["payload"] for m in bridge.switch_session(session_id)["messages"] if m.get("payload")]
    assert all(p["data"] for p in saved[:3])


@pytest.mark.parametrize("sql, sensitive", [
    ("SELECT product_name FROM products", False),
    ("SELECT COUNT(*) FROM products", False),
    ("SELECT quantity * 2 FROM inventory", False),
    ("SELECT * FROM branches", False),
    ("SELECT * FROM products", True),
    ("SELECT p.* FROM products p", True),
    ("SELECT selling_price - COST_PRICE AS x FROM products", True),
    ("SELECT x FROM (SELECT [cost_price] AS x FROM products)", True),
    ("SELECT product_name FROM products WHERE product_name = 'low cost'", False),
])
def test_sensitive_sql_detection(sql, sensitive):
    tables = {"products": ["product_name", "cost_price"], "branches": ["branch_name"], "inventory": ["quantity"]}
    assert PrivacyPinManager.sql_reads_sensitive(sql, tables) is sensitive


@pytest.mark.parametrize("sql, allowed", [
    ("SELECT REPLACE(name, 'a', 'b') FROM t", True),
    ("SELECT 'go into' AS x", True),
    ("REPLACE INTO t VALUES (1)", False),
    ("WITH a AS (SELECT 1) REPLACE INTO t SELECT 1", False),
    ("SELECT * INTO copy FROM t", False),
])
def test_read_only_guard(sql, allowed):
    assert bool(validate_read_only_sql(sql)[0]) is allowed


JOIN_CUSTOMERS = "FROM sales s JOIN customers c USING(customer_id)"


@pytest.mark.parametrize("question, sql", [
    ("مبيعاتنا لزباين عمان قديش؟", f"SELECT SUM(s.net_amount) {JOIN_CUSTOMERS} WHERE c.city = 'عمان'"),
    ("كم اشترت الشركات من عنا؟", f"SELECT SUM(s.net_amount) {JOIN_CUSTOMERS} WHERE c.customer_type = 'شركات وصالات'"),
    ("كم فاتورة ما عليها خصم؟", "SELECT COUNT(*) FROM sales WHERE discount = 0"),
    ("كم فاتورة عليها خصم؟", "SELECT COUNT(*) FROM sales WHERE discount > 0"),
    ("كم ماركة عنا؟", "SELECT COUNT(DISTINCT brand) FROM products"),
    ("قديش قيمة البضاعة بسعر البيع؟", "SELECT SUM(i.quantity * p.selling_price) FROM inventory i JOIN products p USING(product_id)"),
    ("كم زبون عمل أكثر من 40 فاتورة؟", "SELECT COUNT(*) FROM (SELECT 1 FROM sales GROUP BY customer_id HAVING COUNT(*) > 40)"),
    ("كم زبون رجع اشترى أكثر من مرة؟", "SELECT COUNT(*) FROM (SELECT 1 FROM sales GROUP BY customer_id HAVING COUNT(*) > 1)"),
    ("كم زبون ما اشترى بشهر 11؟", "SELECT COUNT(*) FROM customers WHERE customer_id NOT IN (SELECT customer_id FROM sales WHERE sale_date LIKE '2026-11%')"),
    ("شو متوسط عدد القطع بالفاتورة؟", "SELECT SUM(quantity) * 1.0 / COUNT(DISTINCT sale_id) FROM sale_items"),
    ("شو متوسط سعر المعالجات عنا؟", "SELECT AVG(selling_price) FROM products WHERE category_id = 2"),
    ("كم نسبة الفواتير اللي اندفعت كاش؟", "SELECT SUM(payment_method = 'كاش') * 100.0 / COUNT(*) FROM sales"),
    ("شو أكبر خصم عملناه على فاتورة وحدة؟", "SELECT MAX(discount) FROM sales"),
    ("كم فاتورة عليها خصم أكثر من 100؟", "SELECT COUNT(*) FROM sales WHERE discount > 100"),
    ("متوسط عدد الفواتير باليوم", "SELECT ROUND(COUNT(*) * 1.0 / COUNT(DISTINCT substr(sale_date, 1, 10)), 2) FROM sales"),
    ("كيف كانت مبيعاتنا بالصيف، شهر 7؟", "SELECT SUM(net_amount) FROM sales WHERE sale_date LIKE '2026-07%'"),
])
def test_questions_once_misread(engine, question, sql):
    report = engine.process_manager_request(question)
    assert report["answered_by"] == "metric"
    assert first_value(report) == pytest.approx(truth(sql)[0][0], abs=0.01)


@pytest.mark.parametrize("question", [
    "كم زبون اشترى أكثر من منتج؟",
    "كم زبون ما رجع اشترى من عنا؟",
    "كم كرت شاشة بذاكرة 16GB عنا؟",
    "كم لون عنا؟",
])
def test_metrics_leave_unclear_questions_to_the_model(engine, question):
    assert engine.metrics.answer(question) is None


def test_best_margin_per_piece(engine):
    report = engine.process_manager_request("شو الصنف اللي بنربح فيه أكثر بالقطعة الوحدة؟")
    best = truth("SELECT product_name FROM products ORDER BY selling_price - cost_price DESC LIMIT 1")[0][0]
    assert report["data"][0]["product_name"] == best


def test_sizes_and_colours_of_a_clothes_sheet(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_AI_DATA_DIR", str(tmp_path))
    cfg = tmp_path / "source.json"
    cfg.write_text(json.dumps({"source_type": "excel", "file_path": os.path.join(ROOT_DIR, "data", "demo_store.xlsx")}), encoding="utf-8")
    dc = UniversalDataConnector(config_path=str(cfg))
    try:
        ai = StoreAIEngine(dc)
        ai._get_llama = lambda: None
        assert first_value(ai.process_manager_request("كم لون عنا؟")) == 27
        assert first_value(ai.process_manager_request("كم تصنيف عنا بالقسم الرجالي؟")) == 9
        assert ai.process_manager_request("شو أكثر مقاس موجود بالمخزون؟")["data"][0]["المقاس"] == "M"
        assert ai.process_manager_request("شو أكثر مقاس مبيعاً؟")["data"][0]["المقاس"] == "M"
    finally:
        dc.close()


@pytest.mark.parametrize("model, sent, shown", [
    ("qwen3-4b.gguf", "سؤال /no_think", "SELECT 1"),
    ("qwen2.5-3b.gguf", "سؤال", "<think>\n\n</think>\n\nSELECT 1"),
])
def test_qwen3_answers_without_reasoning_text(model, sent, shown):
    seen = {}

    class FakeLlama:
        def create_chat_completion(self, **kwargs):
            seen.update(kwargs)
            return {"choices": [{"message": {"content": "<think>\n\n</think>\n\nSELECT 1"}}]}

    runtime = LLMRuntime()
    runtime.model_path = model
    messages = [{"role": "user", "content": "سؤال"}]
    reply = runtime.safe_chat_completion(FakeLlama(), messages=messages)
    assert seen["messages"][0]["content"] == sent
    assert reply["choices"][0]["message"]["content"] == shown
    assert messages[0]["content"] == "سؤال"
