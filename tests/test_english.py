"""English questions about a shop and about another company, with answers in English."""
import re
import shutil

import pytest

from backend.ai.english import is_english, question_to_arabic, text_to_english
from backend.ai.llm_runtime import LLMRuntime


@pytest.fixture(scope="module")
def shop(tmp_path_factory):
    from backend.api_bridge import StoreAPIBridge

    patch = pytest.MonkeyPatch()
    folder = tmp_path_factory.mktemp("english")
    patch.setenv("STORE_AI_DATA_DIR", str(folder))
    patch.setattr(LLMRuntime, "find_gguf_model", lambda self: None)
    shutil.copy("data/pc_store.db", folder / "shop.db")
    bridge = StoreAPIBridge()
    bridge.update_data_source("sqlite", file_path=str(folder / "shop.db"))
    yield bridge
    patch.undo()


@pytest.mark.parametrize("question, number", [
    ("What are the total sales?", "4,629,174.06"), ("How many customers do we have?", "158"), ("sales in the last 7 days", "63,514.82"),
    ("how many invoices do we have?", "5,500"), ("total discounts", "50,743.94"), ("how many invoices in Aqaba branch?", "663"),
])
def test_shop_answers_in_english(shop, question, number):
    report = shop.ask_ai(question)
    assert number in report["deep_analysis"] and report["language"] == "en"
    assert not re.search("[\u0600-\u06ff]", report["title"].replace("فرع العقبة", ""))


def test_low_stock_in_english(shop):
    report = shop.ask_ai("which products are low in stock?")
    assert report["scenario"] == "low_stock" and report["table_rows"]


def test_arabic_question_keeps_arabic_answer(shop):
    report = shop.ask_ai("كم زبون عنا؟")
    assert "عدد الزبائن" in report["deep_analysis"] and "language" not in report


def test_stored_names_are_not_translated():
    assert text_to_english("الأعلى في صافي المبيعات: فرع المبيعات (5 د.أ).", stored=["فرع المبيعات"]) == "Highest net sales: \u2068فرع المبيعات\u2069 (5 JOD)."


def test_language_of_a_question():
    assert is_english("total sales by branch") and not is_english("كم سعر RTX 4090 GPU") and question_to_arabic("total sales by branch") == "مبيعات حسب فرع"
