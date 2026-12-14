"""A chain whose file holds pieces only: no prices, and branches and items that are known by their number."""
import csv
import json
import random
from collections import Counter

import pytest

from backend.ai_engine import StoreAIEngine
from backend.commercial.analytics import CommercialAnalytics
from backend.data_connector import UniversalDataConnector


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    folder, r, rows = tmp_path_factory.mktemp("chain"), random.Random(2), []
    for i in range(6000):
        rows.append([i, f"2017-{i * 6 // 6000 + 1:02d}-{r.randint(1, 28):02d}", r.choices([3, 44, 45], [2, 5, 3])[0], r.choice([100100, 100200, 100300, 100400]), r.choice([1, 2, 3, 4, -1 if i % 9 == 0 else 5]),
                     r.choice(["True", "False"])])
    with open(folder / "train.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([["id", "date", "store_nbr", "item_nbr", "unit_sales", "onpromotion"], *rows])
    with open(folder / "config.json", "w", encoding="utf-8") as f:
        json.dump({"source_type": "csv", "file_path": str(folder / "train.csv")}, f)
    db = UniversalDataConnector(config_path=str(folder / "config.json"))
    ai = StoreAIEngine(db)
    ai._get_llama = lambda: None
    yield db, ai, rows
    db.engine.dispose()


def said(answer):
    return " ".join([answer.get("deep_analysis") or "", str((answer.get("advisory_info") or {}).get("summary") or ""), json.dumps(answer.get("advisory_info") or {}, ensure_ascii=False)])


def by(rows, column):
    out = Counter()
    for row in rows:
        out[row[column]] += row[4]
    return out


def test_numbers_of_branches_and_items_are_names(chain):
    db, _, rows = chain
    roles = {c["original"]: c["role"] for c in db.imported_tables[0]["columns"]}
    assert (roles["store_nbr"], roles["item_nbr"], roles["unit_sales"]) == ("branch", "product", "qty")
    assert db.imported_tables[0]["kind"] == "sales"
    kinds = db.execute_query(f"SELECT typeof([الفرع]) AS a, typeof([اسم_الصنف]) AS b FROM [{db.imported_tables[0]['name']}] LIMIT 1")[1][0]
    assert list(kinds.values()) == ["text", "text"]


@pytest.mark.parametrize("question, column", [("شو أكثر فرع مبيعاً؟", 2), ("شو أكثر صنف مبيعاً؟", 3), ("which branch sold the most?", 2)])
def test_best_by_pieces(chain, question, column):
    _, ai, rows = chain
    name, pieces = by(rows, column).most_common(1)[0]
    answer = ai.process_manager_request(question)
    assert str(name) in said(answer) and f"{pieces:,}" in said(answer)


def test_total_is_in_pieces_and_never_in_money(chain):
    _, ai, rows = chain
    answer = ai.process_manager_request("كم مجموع المبيعات؟")
    assert f"{sum(r[4] for r in rows):,}" in said(answer) and "القطع المباعة" in said(answer) and "دينار" not in said(answer)


@pytest.mark.parametrize("question", ["كم ربحنا؟", "how much profit did we make?", "كم صافي الربح؟"])
def test_profit_is_explained_not_invented(chain, question):
    answer = chain[1].process_manager_request(question)
    text = said(answer)
    assert "سعر" in text or "أسعار" in text or "price" in text, text
    assert not answer.get("table_rows")


def test_returned_pieces(chain):
    _, ai, rows = chain
    back = [r for r in rows if r[4] < 0]
    assert f"{len(back):,}" in said(ai.process_manager_request("كم قطعة رجعت؟"))


def test_period_comparison_counts_pieces(chain):
    db, _, rows = chain
    found = CommercialAnalytics().compute_period_comparison(db)
    assert found["has_comparison"] and found["unit"] == "قطعة" and found["has_invoices"] is False


def test_items_that_did_not_sell_in_a_period(tmp_path):
    """Only sales are known, so these are the items that sold before. The model once answered with the items that did sell."""
    rows = [["date", "store_nbr", "item_nbr", "unit_sales"]]
    for day in range(1, 29):
        for month in (1, 2, 3):
            rows += [[f"2017-{month:02d}-{day:02d}", 44 + day % 2, item, 2] for item in (501, 502, 503, 504) if not (item == 503 and month == 2) and not (item == 504 and month > 1)]
    with open(tmp_path / "s.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)
    with open(tmp_path / "config.json", "w", encoding="utf-8") as f:
        json.dump({"source_type": "csv", "file_path": str(tmp_path / "s.csv")}, f)
    db = UniversalDataConnector(config_path=str(tmp_path / "config.json"))
    ai = StoreAIEngine(db)
    ai._get_llama = lambda: None
    for question, names in (("شو الأصناف اللي ما انباعت بشهر 2؟", {"503", "504"}), ("الأصناف اللي ما انباعت بشهر 3", {"504"}), ("which items did not sell in February?", {"503", "504"}), ("شو الأصناف اللي ما انباعت؟", {"504"})):
        answer = ai.process_manager_request(question)
        assert {r["product_name"] for r in answer["data"]} == names, question
    assert f"{2 * 4:,}" in said(ai.process_manager_request("كم مبيعات يوم 2/1/2017؟"))
    assert f"{2 * 4:,}" in said(ai.process_manager_request("sales on January 2, 2017"))
    english = said(ai.process_manager_request("compare sales of January and February"))
    assert not [c for c in english if "\u0621" <= c <= "\u064a"], english
    db.engine.dispose()


@pytest.mark.parametrize("text, result", [
    ("مبيعات يوم 1/4/2017", "مبيعات يوم 2017-04-01"), ("مبيعات يوم ١-٤-٢٠١٧", "مبيعات يوم 2017-04-01"), ("مبيعات 12/25/2016", "مبيعات 2016-12-25"), ("مبيعات يوم 15/6", "مبيعات يوم 2017-06-15"),
    ("مبيعات يوم 20/11", "مبيعات يوم 2016-11-20"), ("1 نيسان 2017", "2017-04-01"), ("sales on April 1st, 2017", "sales on 2017-04-01"), ("من 1/3/2017 إلى 15/3/2017", "من 2017-03-01 إلى 2017-03-15"),
    ("ماسورة 1/2 انش", "ماسورة 1/2 انش"), ("مبيعات نيسان 2017", "مبيعات نيسان 2017"), ("قارن شهر 5 و 6", "قارن شهر 5 و 6"), ("31/2/2017", "31/2/2017"), ("2017-04-01", "2017-04-01")])
def test_written_dates(text, result):
    from datetime import date

    from backend.arabic_text import with_iso_dates
    assert with_iso_dates(text, date(2017, 8, 15)) == result


@pytest.mark.parametrize("sql, meant", [
    ("SELECT SUM(q) FROM t WHERE [p] = 'True' OR [p] LIKE '%True%' AND [b] = '44'", "SELECT SUM(q) FROM t WHERE ([p] = 'True' OR [p] LIKE '%True%') AND [b] = '44'"),
    ("SELECT SUM(q) FROM t WHERE [b] = '44' AND name LIKE '%x%' OR kind LIKE '%x%'", "SELECT SUM(q) FROM t WHERE [b] = '44' AND (name LIKE '%x%' OR kind LIKE '%x%')"),
    ("SELECT 1 FROM t WHERE a = 'x' AND b = 'y' OR a = 'z' AND b = 'w'", "SELECT 1 FROM t WHERE a = 'x' AND b = 'y' OR a = 'z' AND b = 'w'"),
    ("SELECT 1 FROM t WHERE a = 'x' OR a = 'y'", "SELECT 1 FROM t WHERE a = 'x' OR a = 'y'")])
def test_or_and_and_from_the_model(chain, sql, meant):
    assert chain[1].sql_builder.sanitize_sql_for_execution(sql, "sqlite") == meant


@pytest.mark.parametrize("question, keep", [
    ("كم قطعة بعنا بالعروض؟", lambda r: r[5] == "True"), ("كم مبيعات العروض بفرع 44؟", lambda r: r[5] == "True" and r[2] == 44), ("كم بعنا بدون عروض؟", lambda r: r[5] == "False"),
    ("مبيعات العروض بشهر 3", lambda r: r[5] == "True" and r[1][5:7] == "03"), ("how many units did we sell on promotion?", lambda r: r[5] == "True"),
    ("how many units did we sell without promotion in store 3?", lambda r: r[5] == "False" and r[2] == 3)])
def test_sales_on_promotion_are_calculated_here(chain, question, keep):
    _, ai, rows = chain
    answer = ai.process_manager_request(question)
    assert f"{sum(r[4] for r in rows if keep(r)):,}" in said(answer), said(answer)


def test_promotion_by_branch(chain):
    _, ai, rows = chain
    answer = ai.process_manager_request("مبيعات العروض حسب الفرع")
    best, pieces = by([r for r in rows if r[5] == "True"], 2).most_common(1)[0]
    assert f"فرع {best} ({pieces:,})" in said(answer)


@pytest.mark.parametrize("question", ["المبيعات حسب الشهر", "شو أكثر صنف مبيعاً؟", "شو بتنصحني؟", "شو أكثر فرع مبيعاً؟"])
def test_suggested_questions_can_be_answered(chain, question):
    _, ai, _ = chain
    offered = ai.process_manager_request(question)["suggested_questions"]
    assert offered and "كشف النواقص" not in offered
    for other in offered:
        assert ai.process_manager_request(other)["scenario"] != "no_answer", other


@pytest.mark.parametrize("question", ["مبيعات فرع 7", "مبيعات فرع 7 كل شهر", "كم بعنا بفرع رقم 100?", "sales of branch 7"])
def test_a_branch_that_does_not_exist_is_said_so(chain, question):
    """The 7 was once looked for in the names of the items, and their sales were shown as the branch's."""
    answer = chain[1].process_manager_request(question)
    assert answer["scenario"] == "no_answer" and any(w in said(answer) for w in ("ما لقيت فرع", "There is no branch")), said(answer)


def test_names_of_the_demo_store_with_numbers(tmp_path):
    from backend.app_paths import get_app_root
    with open(tmp_path / "config.json", "w", encoding="utf-8") as f:
        json.dump({"source_type": "excel", "file_path": get_app_root() + "/data/demo_store.xlsx"}, f)
    db = UniversalDataConnector(config_path=str(tmp_path / "config.json"))
    ai = StoreAIEngine(db)
    ai._get_llama = lambda: None
    for question in ("مبيعات فرع 3", "sales of branch 3", "مبيعات فرع 3 كل شهر", "مبيعات زبون 5"):
        assert ai.process_manager_request(question)["scenario"] == "no_answer", question
    assert "3 قطع" in said(ai.process_manager_request("مبيعات طقم 3 قطع"))
    db.engine.dispose()
