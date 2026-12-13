"""Questions about companies that are not shops, answered without the model from names and values alone."""
import json
import sqlite3

import pytest

import company_databases
import company_more
import company_more2
import company_more3
import company_more4
import company_more5
import company_shapes
from backend.ai.table_query import TableQueryEngine
from backend.ai_engine import StoreAIEngine
from backend.data_connector import UniversalDataConnector

MORE = {**company_more.DATA, **company_more2.DATA, **company_more3.DATA, **company_more4.DATA, **company_more5.DATA}
FILES = [(name, q, want) for name, (_, _, questions) in company_shapes.COMPANIES.items() for q, want in questions]
BASES = [(name, q, want) for name, (_, questions) in company_databases.DATABASES.items() for q, want in questions if want is not None]


@pytest.fixture(scope="module")
def engines(tmp_path_factory):
    folder, made = tmp_path_factory.mktemp("companies"), {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("STORE_AI_DATA_DIR", str(folder / "data"))

        def open_one(name, kind):
            if (name, kind) not in made:
                path = str(folder / f"{name}.{'xlsx' if kind == 'excel' else 'db'}")
                more = MORE.get(name)
                if kind == "excel" and more is not None:
                    more.to_excel(path, index=False)
                elif kind == "excel":
                    company_shapes.write(name, path)
                else:
                    con = sqlite3.connect(path)
                    for table, frame in (more or company_databases.DATABASES[name][0]).items():
                        frame.to_sql(table, con, index=False)
                    con.close()
                config = folder / f"{name}_{kind}.json"
                config.write_text(json.dumps({"source_type": kind, "file_path": path}), encoding="utf-8")
                made[name, kind] = TableQueryEngine(UniversalDataConnector(str(config)))
            return made[name, kind]

        yield open_one
        for engine in made.values():
            engine.db.close()


@pytest.mark.parametrize("name,question,expected", FILES)
def test_one_sheet(engines, name, question, expected):
    answer = engines(name, "excel").answer(question)
    assert answer and company_shapes.is_right(expected, answer["rows"]), answer and answer["summary"]


@pytest.mark.parametrize("name,question,expected", BASES)
def test_linked_tables(engines, name, question, expected):
    answer = engines(name, "sqlite").answer(question)
    assert answer and company_shapes.is_right(expected, answer["rows"]), answer and answer["summary"]


@pytest.mark.parametrize("name,question,expected", company_more.Q + company_more2.Q + company_more3.Q + company_more4.Q + company_more5.Q)
def test_companies_met_later(engines, name, question, expected):
    kind = "sqlite" if isinstance(MORE[name], dict) else "excel"
    answer = engines(name, kind).answer(question)
    assert answer and company_shapes.is_right(expected, answer["rows"]), answer and answer["summary"]


@pytest.mark.parametrize("name,question", [
    ("workshop", "أكثر عطل مكلف"), ("workshop", "كم سيارة بي ام دخلت؟"), ("workshop", "كم مصروف البنزين؟"), ("charity", "كم وصلنا تبرعات عينية؟"),
    ("charity", "مين أكثر واحد تطوع؟"), ("library", "كم كتاب ضاع؟"), ("library", "كم كتاب بالإنجليزي؟"), ("hotel", "كم ضيف من إيطاليا؟"),
    ("helpdesk", "أكثر قسم بيفتح تذاكر"), ("helpdesk", "كم تذكرة عن السيرفر؟"), ("calls", "كم مكالمة زعل فيها الزبون؟"), ("farm", "كم شجرة عنا؟"),
    ("farm", "كم كيلو تفاح قطفنا؟"), ("bakery", "كم كعك بعنا؟"), ("insurance", "كم بوليصة سفر؟"), ("training", "أكثر دورة عليها إقبال"),
    ("hotel", "أكثر غرفة فيها مشاكل"), ("hotel", "كم غرفة فيها مسبح؟")])
def test_missing_things_are_not_guessed(engines, name, question):
    kind = "sqlite" if isinstance(MORE[name], dict) else "excel"
    answer = engines(name, kind).answer(question)
    assert answer is None, answer["summary"]


def test_model_sql_with_a_value_that_is_not_stored(engines):
    engine = engines("workshop", "excel")
    table = engine.tables()[0].name
    assert engine.model_sql_problem(f"SELECT COUNT(*) FROM [{table}] WHERE [نوع السيارة] = 'سليم'")
    assert engine.model_sql_problem(f"SELECT COUNT(*) FROM [{table}] WHERE [الفني] IN ('سليم', 'فادي')")
    assert not engine.model_sql_problem(f"SELECT COUNT(*) FROM [{table}] WHERE [الفني] = 'سليم' AND [حالة الأمر] LIKE '%قطع%'")


@pytest.mark.parametrize("question", ["كم موظف متزوج؟", "كم موظف بفرع العقبة؟", "ليش الموظفين زعلانين؟", "كم موظف أعزب بقسم الصيانة؟", "رواتب سنة الجاي"])
def test_a_word_that_is_not_in_the_data_stops_the_answer(engines, question):
    assert engines("hr", "excel").answer(question) is None


def test_follow_up_and_denial(engines):
    engine, hr = engines("hr", "excel"), company_shapes.HR
    first = engine.answer("كم موظف بقسم الصيانة؟")
    second = engine.answer("والمحاسبة؟", first["spec"])
    assert list(second["rows"][0].values())[0] == (hr["القسم"] == "المحاسبة").sum()
    others = engine.answer("كم موظف مش بقسم الصيانة؟")
    assert list(others["rows"][0].values())[0] == (hr["القسم"] != "الصيانة").sum()


def test_home_page_of_any_company(engines):
    for name in company_shapes.COMPANIES:
        engine = engines(name, "excel")
        assert len(engine.overview()) == 4
        assert len(engine.example_questions()) >= 4


def test_chat_uses_the_general_engine(engines):
    ai = StoreAIEngine(engines("clinic", "sqlite").db)
    ai.runtime.find_gguf_model = lambda: None
    report = ai.process_manager_request("كم مريض من إربد؟")
    assert report["answered_by"] == "metric" and "ما قدرت" not in report["title"]
