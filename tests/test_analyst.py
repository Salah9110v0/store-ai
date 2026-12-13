"""Open questions: the model only chooses what to calculate, so a fake model is enough to test everything after it."""
import json
import shutil
import sqlite3

import pytest

import company_more
from backend.ai.analyst import is_open
from backend.ai.llm_runtime import LLMRuntime


def bridge_for(tmp_path, monkeypatch, source, planned, about=True):
    from backend.api_bridge import StoreAPIBridge

    monkeypatch.setenv("STORE_AI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(LLMRuntime, "find_gguf_model", lambda self: None)
    path = tmp_path / "data.db"
    if source == "shop":
        shutil.copy("data/pc_store.db", path)
    else:
        with sqlite3.connect(path) as c:
            for name, frame in company_more.DATA["hotel"].items():
                frame.to_sql(name, c, index=False)
        c.close()
    bridge = StoreAPIBridge()
    bridge.update_data_source("sqlite", file_path=str(path))
    seen = []
    bridge.ai.analyst._ask = lambda messages, size, schema=None: seen.append(messages) or json.dumps({"about_data": about, "questions": planned})
    bridge.seen = seen
    return bridge


def test_open_question_about_a_shop(tmp_path, monkeypatch):
    bridge = bridge_for(tmp_path, monkeypatch, "shop", ["قارن مبيعات هذا الشهر بالشهر الماضي", "أفضل 5 فروع", "أقل 5 فروع", "كلام مش مفهوم"])
    report = bridge.ask_ai("كيف وضع المبيعات ؟")
    assert report["answered_by"] == "ai"
    # half of November is never compared with all of October
    assert "نزلت 26.0%" in report["advisory_info"]["summary"] and "آخر 30 يوم" in report["advisory_info"]["summary"]
    assert sum("حسب الفرع" in a["title"] for a in report["advisory_info"]["actions"]) == 1  # the best five and worst five of four branches are the same list


def test_the_state_asked_about_stays_in_every_result(tmp_path, monkeypatch):
    bridge = bridge_for(tmp_path, monkeypatch, "hotel", ["عدد حجوزات حسب نوع غرفة", "عدد حجوزات حسب الشهر"])
    report = bridge.ask_ai("في مشكلة بالإلغاءات؟")
    info = report["advisory_info"]
    assert all("Cancelled" in text for text in [info["summary"], *(a["title"] for a in info["actions"] if "حسب" in a["title"])])
    cancelled = int((company_more.res.booking_status == "Cancelled").sum())
    assert f"المجموع {cancelled}." in info["summary"]


def test_a_name_nobody_mentioned_is_removed(tmp_path, monkeypatch):
    bridge = bridge_for(tmp_path, monkeypatch, "hotel", ["عدد حجوزات Cancelled حسب نوع غرفة"])
    assert "المجموع 350." in bridge.ask_ai("كيف وضع الحجوزات؟")["advisory_info"]["summary"]


def test_other_subjects_are_refused(tmp_path, monkeypatch):
    bridge = bridge_for(tmp_path, monkeypatch, "shop", ["أفضل 5 فروع"], about=False)
    assert bridge.ask_ai("كيف صحة عمي؟")["scenario"] == "no_answer"
    assert bridge.ask_ai("كيف الطقس اليوم؟")["scenario"] == "no_answer" and len(bridge.seen) == 1


def test_profit_stays_hidden_when_locked(tmp_path, monkeypatch):
    bridge = bridge_for(tmp_path, monkeypatch, "shop", ["أفضل 5 فروع", "ارباح كل فرع"])
    monkeypatch.setattr(bridge.privacy, "is_locked", lambda: True)
    report = bridge.ask_ai("كيف وضع الفروع؟")
    assert report["answered_by"] == "ai" and not any(w in str(report) for w in ("ربح", "أرباح", "cost"))  # the rest is still answered
    bridge = bridge_for(tmp_path, monkeypatch, "shop", ["ارباح كل فرع"])
    monkeypatch.setattr(bridge.privacy, "is_locked", lambda: True)
    assert bridge.ask_ai("كيف وضع الفروع؟")["scenario"] == "privacy_locked"


@pytest.mark.parametrize("question, opened", [
    ("كيف وضع المبيعات؟", True), ("حللي الشغل", True), ("how is business going?", True), ("كم مبيعات كل فرع؟", False), ("أغلى صنف", False), ("how many orders are late?", False),
])
def test_is_open(question, opened):
    assert is_open(question) is opened
