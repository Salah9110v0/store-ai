"""Reasons and opinion. Causes are planted in the data, so the right answer is known; without one, none may be claimed."""
import json
from datetime import date, timedelta

import pandas as pd
import pytest

from backend.ai.llm_runtime import LLMRuntime
from backend.ai.opinion import judge
from backend.ai.reasons import Finding

LAST = date(2026, 6, 20)


def bridge_with(tmp_path, monkeypatch, name, frame, said=None):
    from backend.api_bridge import StoreAPIBridge

    monkeypatch.setenv("STORE_AI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(LLMRuntime, "find_gguf_model", lambda self: None)
    path = tmp_path / f"{name}.xlsx"
    frame.to_excel(path, index=False)
    bridge = StoreAPIBridge()
    bridge.update_data_source("excel", file_path=str(path))
    bridge.ai.analyst._ask = lambda messages, size, schema=None: json.dumps(said) if said else None
    return bridge


def sales(fewer=1.0, smaller=1.0, branch=None):
    """Six equal months of sales; in the last 30 days one branch (or all) sells fewer or smaller invoices."""
    rows, number = [], 0
    for back in range(180):
        day = LAST - timedelta(days=back)
        for shop in ("عمان", "إربد", "الزرقاء"):
            hit = back < 30 and branch in (None, shop)
            for k in range(round(10 * (fewer if hit else 1))):
                number += 1
                rows.append({"رقم الفاتورة": number, "التاريخ": day.isoformat(), "الفرع": shop, "الزبون": f"زبون {number % 40}", "الصنف": f"صنف {number % 5}",
                             "الكمية": 1, "المبلغ": round((20 + k % 3) * (smaller if hit else 1), 2)})
    return pd.DataFrame(rows)


def boxes(report):
    return "\n".join(a["title"] + "\n" + a["text"] for a in report["advisory_info"]["actions"])


def test_fewer_invoices_in_one_branch(tmp_path, monkeypatch):
    text = boxes(bridge_with(tmp_path, monkeypatch, "مبيعات", sales(fewer=0.4, branch="إربد")).ask_ai("ليش نزلت المبيعات آخر 30 يوم؟"))
    assert "الفواتير صارت أقل" in text and "من 900 لـ720" in text
    assert "فرع إربد لحاله نزل" in text and "ابدأ بفرع إربد" in text and "أقل من المعتاد" in text


def test_smaller_invoices_everywhere(tmp_path, monkeypatch):
    text = boxes(bridge_with(tmp_path, monkeypatch, "مبيعات", sales(smaller=0.5)).ask_ai("ليش نزلت المبيعات آخر 30 يوم؟"))
    assert "الفواتير صارت أصغر" in text and "عدد الفواتير نزل" not in text
    assert "النزول بكل الفروع" in text


def test_nothing_changed(tmp_path, monkeypatch):
    text = boxes(bridge_with(tmp_path, monkeypatch, "مبيعات", sales()).ask_ai("ليش نزلت المبيعات آخر 30 يوم؟"))
    assert "قريبة من المعتاد" in text and "لحاله نزل" not in text and "السبب الأكبر" not in text


def test_a_month_that_is_not_over_is_not_compared(tmp_path, monkeypatch):
    bridge = bridge_with(tmp_path, monkeypatch, "مبيعات", sales()[lambda f: f["التاريخ"] <= "2026-06-10"])
    text = boxes(bridge.ask_ai("ليش نزلت المبيعات هذا الشهر؟"))
    assert "آخر 30 يوم" in text and "قريبة من المعتاد" in text


LATE = {"about_data": True, "questions": ["عدد الشحنات Late"], "state_is_good": False, "verdict": "watch", "main_fact": 2, "actions": [1]}


def orders(late_city=None):
    rows = []
    for i in range(400):
        city = ["Amman", "Irbid", "Zarqa", "Aqaba"][i % 4]
        late = i % 10 < (7 if city == late_city else 2) if late_city else i // 4 % 5 == 0
        rows.append({"shipment_id": i, "ship_date": (LAST - timedelta(days=i % 120)).isoformat(), "city": city, "driver": ["Ali", "Omar", "Sami"][i // 4 % 3],
                     "shipment_status": "Late" if late else "Delivered", "weight_kg": 5 + i % 7})
    return pd.DataFrame(rows)


def test_where_a_state_is_more_common(tmp_path, monkeypatch):
    frame = orders("Irbid")
    report = bridge_with(tmp_path, monkeypatch, "shipments", frame, LATE).ask_ai("ليش في شحنات Late؟")
    share = (frame[frame.city == "Irbid"].shipment_status == "Late").mean() * 100
    rest = (frame[frame.city != "Irbid"].shipment_status == "Late").mean() * 100
    assert f"Irbid: {share:.0f}% مقابل {rest:.0f}% عند الباقي" in boxes(report)


def test_no_reason_is_invented(tmp_path, monkeypatch):
    text = boxes(bridge_with(tmp_path, monkeypatch, "shipments", orders(), LATE).ask_ai("ليش في شحنات Late؟"))
    assert "ما شفت سبب واحد واضح" in text and "أكثر بشكل واضح" not in text


def test_why_alone_is_about_the_question_before(tmp_path, monkeypatch):
    bridge = bridge_with(tmp_path, monkeypatch, "مبيعات", sales(fewer=0.4, branch="إربد"))
    bridge.ask_ai("مبيعات فرع إربد")
    text = boxes(bridge.ask_ai("ليش؟"))
    assert "الفواتير صارت أقل" in text and "من 300 لـ120" in text


def test_english(tmp_path, monkeypatch):
    text = boxes(bridge_with(tmp_path, monkeypatch, "مبيعات", sales(fewer=0.4, branch="إربد")).ask_ai("why did sales drop in the last 30 days?"))
    assert "There were fewer invoices: the number of invoices fell from 900 to 720" in text and "Start with" in text


FALL = [Finding("unusual", "أقل من المعتاد", bad=True), Finding("branch", "إربد نزل", bad=True, advice=["ابدأ بإربد"]), Finding("product", "صنف نزل", bad=True, advice=["شوف السعر"])]


def test_the_model_chooses_and_cannot_call_a_fall_good():
    asked = []
    said = judge(lambda m, size, schema: asked.append(schema) or json.dumps({"verdict": "good", "main_fact": 3, "actions": [2, 9]}), "كيف الوضع؟", FALL)
    assert asked[0]["properties"]["verdict"]["enum"] == ["watch", "act"] and asked[0]["properties"]["main_fact"]["enum"] == [2, 3]
    assert said["verdict"] == "act" and said["main"] is FALL[2] and said["advice"] == ["شوف السعر"]


@pytest.mark.parametrize("raw", [None, "كلام مش JSON", "{}"])
def test_without_a_usable_model_answer(raw):
    said = judge(lambda *a: raw, "كيف الوضع؟", FALL)
    assert said["main"] is FALL[1] and said["advice"][0] == "ابدأ بإربد" and not said["by_ai"]


def test_advice_for_a_good_state():
    found = [Finding("state_group", "Paid أكثر مع عمان", state="Paid", advice=["ابدأ بعمان"], if_good=["طبّق طريقة عمان على الباقي"])]
    said = judge(lambda *a: json.dumps({"state_is_good": True, "verdict": "good", "main_fact": 1, "actions": [1]}), "كيف الدفع؟", found)
    assert said["advice"] == ["طبّق طريقة عمان على الباقي"]
