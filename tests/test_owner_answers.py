"""What a shop owner asks every day, answered from the code and not the model: the summary of the day, what to
order, where money is lost, a discount for slow stock, and next month. The numbers were checked by hand with
pandas on data/fashion_store.xlsx."""
import os

import pytest

from backend.api_bridge import StoreAPIBridge

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_AI_DATA_DIR", str(tmp_path))
    b = StoreAPIBridge()
    b.ai._get_llama = lambda: None
    assert b.update_data_source("excel", file_path=os.path.join(ROOT, "data", "fashion_store.xlsx"))["success"]
    yield b
    b.dc.close()


def said(bridge, question):
    r = bridge.ask_ai(question)
    return r.get("payload") or r


def test_the_owners_questions_are_answered(bridge):
    assert said(bridge, "كم ربحت هالشهر؟")["scenario"] != "no_answer"
    forecast = said(bridge, "توقع مبيعات الشهر الجاي")
    assert forecast["title"].startswith("توقع مبيعات") and "تقدير" in str(forecast)
    assert said(bridge, "شو لازم أطلب هالأسبوع؟")["title"] == "قائمة الشراء"
    assert "12,521.00" in str(said(bridge, "وين عم بخسر مصاري؟"))  # money frozen in stock that did not sell for 30 days
    clearance = said(bridge, "قديش أعمل خصم على الفساتين الراكدة؟")
    assert "فستان أطفال تول" in str(clearance) and "19.50" in str(clearance)


def test_the_day_is_summed_up_before_any_question(bridge):
    brief = bridge.get_daily_brief()
    assert brief["title"] == "ملخص اليوم" and "1,951.50" in str(brief) and brief["questions"]


def test_nothing_to_order_is_said_plainly(bridge, monkeypatch):
    monkeypatch.setattr(bridge, "get_reorder_po", lambda coverage_days=14: {"items": [], "coverage_days": coverage_days})
    for export in (bridge.export_reorder_po_excel, bridge.export_reorder_po_pdf):
        got = export(14)
        assert got["success"] and got["nothing"] and "ما في إشي لازم تطلبه" in got["message"]


def test_a_cost_stays_hidden_while_the_pin_is_locked(bridge):
    assert bridge.setup_privacy_pin("4321")["success"]
    bridge.lock_privacy_pin()
    assert "سعر التكلفة" not in str(said(bridge, "قديش أعمل خصم على الفساتين الراكدة؟"))


def test_the_template_is_saved_ready_to_fill(bridge, tmp_path, monkeypatch):
    import openpyxl
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    opened = []
    monkeypatch.setattr(bridge, "_open_file_safe", opened.append)
    got = bridge.save_store_template()
    assert got["success"] and opened == [got["file_path"]] and got["file_path"].startswith(str(tmp_path))
    sheets = openpyxl.load_workbook(got["file_path"]).sheetnames
    assert len(sheets) >= 1
