"""Hundreds of generated wordings: an answer must match hand-written SQL, or the question must be left to the model."""
import json
import os
import random

import pandas as pd
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from backend.ai.metric_query import MetricQueryEngine
from backend.data_connector import UniversalDataConnector
from wording_cases import PC_STORE, build, verdict

DEMO = os.path.join(os.path.dirname(PC_STORE), "demo_store.xlsx")


def connect(folder, kind, path):
    cfg = folder / "source.json"
    cfg.write_text(json.dumps({"source_type": kind, "file_path": str(path)}), encoding="utf-8")
    return UniversalDataConnector(config_path=str(cfg))


@pytest.fixture(scope="module")
def metrics(tmp_path_factory):
    dc = connect(tmp_path_factory.mktemp("wordings"), "sqlite", PC_STORE)
    yield MetricQueryEngine(dc)
    dc.close()


@st.composite
def cases(draw):
    return build(lambda options: draw(st.sampled_from(options)))


@settings(max_examples=400, deadline=None, derandomize=True, database=None, suppress_health_check=[HealthCheck.too_slow])
@given(case=cases())
def test_no_wording_gets_a_wrong_answer(metrics, case):
    answer = metrics.answer(case.question, None, "")
    assert verdict(case, answer) != "wrong", f"{case.question} | expected {case.expected} | got {answer['summary']}"


def test_most_wordings_are_answered(metrics):
    """Without this, an engine that never answers would pass the test above."""
    rnd = random.Random(5)
    sample = [c for c in (build(rnd.choice) for _ in range(400)) if c.compare != "refuse"]
    right = sum(verdict(c, metrics.answer(c.question, None, "")) == "right" for c in sample)
    assert right / len(sample) > 0.95


@pytest.mark.parametrize("question, sql", [
    ("كم فاتورة أكثر من 500 وأقل من 1000؟", "SELECT COUNT(*) FROM sales WHERE net_amount > 500 AND net_amount < 1000"),
    ("كم مبيعات ما عدا إربد والعقبة؟", "SELECT SUM(net_amount) FROM sales WHERE branch_id NOT IN (2, 3)"),
    ("كم فاتورة فيها خصم بأكثر من 20 دينار بالعقبة؟", "SELECT COUNT(*) FROM sales WHERE discount > 20 AND branch_id = 2"),
    ("مبيعاتنا بالنص الثاني من شهر 8", "SELECT SUM(net_amount) FROM sales WHERE sale_date >= '2026-08-16' AND sale_date < '2026-09-01'"),
    ("قديش بعنا من أول شهر 9 لآخر شهر 10؟", "SELECT SUM(net_amount) FROM sales WHERE sale_date >= '2026-09-01' AND sale_date < '2026-11-01'"),
    ("كم بعنا من 2026-11-10؟", "SELECT SUM(net_amount) FROM sales WHERE sale_date >= '2026-11-10'"),
])
def test_limits_exclusions_and_ranges(metrics, question, sql):
    answer = metrics.answer(question, None, "")
    _, rows, _ = metrics.db.execute_query(sql)
    assert answer["rows"][0][answer["main"]] == pytest.approx(next(iter(rows[0].values())), abs=0.01)


@pytest.mark.parametrize("question", [
    "كم متوسط الخصم باليوم؟",  # used to answer with average sales
    "إجمالي المبيعات 5 و 6",  # a bare number is not a product
    "كم بعنا ما عدا المرتجع",
])
def test_unclear_questions_are_not_guessed(metrics, question):
    assert metrics.answer(question, None, "") is None


def test_invoice_written_over_several_rows(tmp_path):
    """A sheet often has one row per item: limits and the biggest invoice must use the whole invoice."""
    sheets = pd.read_excel(DEMO, sheet_name=None)
    sales = sheets["سجل_فواتير_المبيعات"]
    sales["رقم_الفاتورة"] = [f"A-{i // 3:05d}" for i in range(len(sales))]
    for col in ("تاريخ_البيع", "الفرع", "طريقة_الدفع"):
        sales[col] = sales.groupby("رقم_الفاتورة")[col].transform("first")
    path = tmp_path / "rows.xlsx"
    with pd.ExcelWriter(path) as writer:
        for name, sheet in sheets.items():
            sheet.to_excel(writer, sheet_name=name, index=False)
    totals = sales.groupby("رقم_الفاتورة")["إجمالي_المبلغ"].sum()
    dc = connect(tmp_path, "excel", path)
    try:
        engine = MetricQueryEngine(dc)
        counted = engine.answer("كم فاتورة أكثر من 200 دينار؟", None, "")
        assert counted["rows"][0][counted["main"]] == int((totals > 200).sum())
        top = engine.answer("أعلى فاتورة عنا؟", None, "")["rows"][0]
        assert top["قيمة_الفاتورة"] == totals.max() and top["رقم_الفاتورة"] == totals.idxmax()
    finally:
        dc.close()


def test_customers_with_the_same_name_are_not_merged(metrics):
    answer = metrics.answer("مين أكثر زبون فواتير؟", None, "")
    _, rows, _ = metrics.db.execute_query("SELECT COUNT(*) AS n FROM sales GROUP BY customer_id ORDER BY n DESC LIMIT 1")
    assert answer["rows"][0][answer["main"]] == rows[0]["n"]


@pytest.mark.parametrize("question", ["كم فاتورة غير مدفوعة؟", "كم مبيعات التوصيل؟", "كم بعنا بالعيد؟", "كم الطلبات الملغية؟"])
def test_missing_information_is_said_plainly(metrics, question):
    assert metrics.answer(question, None, "") is None
    assert metrics.missing_data_note(question)


@pytest.mark.parametrize("sql, question, accepted", [
    ("SELECT SUM(net_amount) FROM sales", "كم ربحنا من الجملة؟", False),  # sales presented as profit
    ("SELECT COUNT(*) FROM sales WHERE payment_method NOT LIKE '%مدفوع%'", "كم فاتورة مش مدفوعة؟", False),  # no such stored value
    ("SELECT SUM(net_amount) FROM sales", "كم بعنا بالمهرجان؟", False),  # drops the condition
    ("SELECT COUNT(*) FROM sales", "كم مبيعات الفروع؟", False),  # counts instead of adding
    ("SELECT SUM(net_amount) FROM sales WHERE payment_method = 'كاش'", "كم مبيعات الكاش؟", True),
])
def test_model_queries_that_miss_the_question_are_rejected(metrics, sql, question, accepted):
    metrics.answer("كم مبيعاتنا؟", None, "")
    assert (metrics.model_sql_problem(sql, question, question) == "") is accepted
