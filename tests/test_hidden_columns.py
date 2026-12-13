"""Pay, cost and password columns of any company, under whatever names its program gives them."""
import json
import sqlite3

import pytest

from backend.commercial.security import PrivacyPinManager
from backend.database_mapper import is_secret


@pytest.mark.parametrize("name", ["CstPrc", "BasicSal", "emp_salary", "الراتب", "راتب_الموظف", "TotProfit", "PurPrc", "avgcost"])
def test_sensitive_names(name):
    assert PrivacyPinManager.is_sensitive_column(name)


@pytest.mark.parametrize("name", ["SalesTotal", "sale_price", "الصنف", "CustName", "المبلغ", "basalt", "shipping"])
def test_ordinary_names(name):
    assert not PrivacyPinManager.is_sensitive_column(name) and not is_secret(name)


@pytest.mark.parametrize("name", ["UserPassword", "Usr_Pwd", "pwd", "كلمة_المرور", "الرقم_السري", "pin_code"])
def test_secret_names(name):
    assert is_secret(name)


def test_sql_with_short_cost_name():
    tables = {"STOCK": ["ITMCD", "CstPrc"]}
    assert PrivacyPinManager.sql_reads_sensitive("SELECT SUM(CstPrc) AS v FROM STOCK", tables)
    assert not PrivacyPinManager.sql_reads_sensitive("SELECT ITMCD FROM STOCK", tables)


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_AI_DATA_DIR", str(tmp_path / "data"))
    from backend.ai.llm_runtime import LLMRuntime
    from backend.api_bridge import StoreAPIBridge
    monkeypatch.setattr(LLMRuntime, "find_gguf_model", lambda self: None)
    path = str(tmp_path / "company.db")
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE employees (id INTEGER PRIMARY KEY, name TEXT, department TEXT, salary REAL, password TEXT)")
    con.executemany("INSERT INTO employees VALUES (?,?,?,?,?)", [(i, f"Name {i}", ("IT", "HR", "Sales")[i % 3], 400 + i * 7.25, f"top-{i}") for i in range(1, 41)])
    con.commit()
    con.close()
    b = StoreAPIBridge()
    assert b.update_data_source("sqlite", file_path=path)["success"]
    yield b
    b.dc.close()


def test_passwords_never_leave_the_database(bridge):
    for table in bridge.get_explorer_tables():
        assert "top-" not in json.dumps(bridge.get_table_data(table), ensure_ascii=False, default=str)
    assert "top-" not in bridge.dc.get_schema()
    assert "top-" not in json.dumps(bridge.dc.get_discovered_tables(), ensure_ascii=False, default=str)


def test_lock_hides_pay_everywhere(bridge):
    total = sum(400 + i * 7.25 for i in range(1, 41))
    shown = f"{total:,.2f}"
    question = "كم مجموع الرواتب؟"
    assert shown in json.dumps(bridge.ask_ai(question), ensure_ascii=False, default=str)
    assert shown in json.dumps(bridge.get_kpis(), ensure_ascii=False, default=str)
    assert "رات" in bridge.get_charts_data()["categories"]["title"]
    assert bridge.setup_privacy_pin("2580")["success"]
    bridge.lock_privacy_pin()
    assert bridge.ask_ai(question)["scenario"] == "privacy_locked"
    assert shown not in json.dumps(bridge.get_kpis(), ensure_ascii=False, default=str)
    assert "رات" not in bridge.get_charts_data()["categories"]["title"]
    assert bridge.ask_ai("كم موظف عنا؟")["scenario"] != "privacy_locked"
