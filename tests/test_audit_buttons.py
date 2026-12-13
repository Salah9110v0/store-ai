"""Every question the audit radar sends to the chat must get an answer, and so must each item by its whole name."""
import json
import shutil

import pytest

from backend.ai.llm_runtime import LLMRuntime


@pytest.fixture(scope="module", params=["pc_store.db", "demo_store.xlsx"])
def shop(request, tmp_path_factory):
    from backend.api_bridge import StoreAPIBridge

    patch = pytest.MonkeyPatch()
    folder = tmp_path_factory.mktemp("audit")
    patch.setenv("STORE_AI_DATA_DIR", str(folder))
    patch.setattr(LLMRuntime, "find_gguf_model", lambda self: None)
    shutil.copy(f"data/{request.param}", folder / request.param)
    bridge = StoreAPIBridge()
    bridge.update_data_source("sqlite" if request.param.endswith("db") else "excel", file_path=str(folder / request.param))
    yield bridge
    patch.undo()


def test_radar_questions_are_answered(shop):
    alerts = shop.get_smart_audit()["alerts"]
    assert alerts
    for alert in alerts:
        report = shop.ask_ai(alert["suggested_question"])
        assert report["scenario"] != "no_answer", alert["suggested_question"]
        if alert["type"] != "sales_drop":
            assert alert["title"] in report["title"]


def test_change_in_formal_wording(shop):
    short, formal = (shop.ask_ai(q)["deep_analysis"] for q in ("ليش نزلت المبيعات آخر 7 أيام؟", "لماذا انخفضت المبيعات في الفترة الأخيرة مقارنة بالسابقة؟"))
    assert "%" in short and short == formal


def test_item_by_its_whole_name(shop):
    names = [v for v, _ in shop.ai.metrics._field_values("product")]
    for name in names[::9]:
        assert shop.ai.metrics.parse(f"كم ضايل من {name}؟")["filters"] == {"product": [name]}


def test_unknown_item_is_not_described(shop):
    assert shop.ask_ai("شو وضع الصنف غسالة صحون بوش؟")["scenario"] == "no_answer"
    assert json.dumps(shop.ask_ai("شو وضع المحل؟")["advisory_info"], ensure_ascii=False)
