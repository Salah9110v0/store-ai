"""The name beside the logo is taken from the data and never guessed."""
import shutil
import sqlite3
from pathlib import Path

import pytest

from backend.ai.llm_runtime import LLMRuntime
from backend.ai.system_name import shop_kind
from backend.api_bridge import StoreAPIBridge
from tests.company_databases import DATABASES

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_AI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(LLMRuntime, "find_gguf_model", lambda self: None)
    return StoreAPIBridge()


@pytest.mark.parametrize("products, english", [
    (["بنادول اكسترا 500mg أقراص", "فيتامين سي فوار", "مرهم للحروق", "كمامة طبية"], "Pharmacy"),
    (["حليب كامل الدسم", "أرز بسمتي 5 كيلو", "سكر أبيض", "شاي أحمر", "مناديل ورقية"], "Grocery Store"),
    (["شاورما دجاج", "برجر لحم", "بيتزا مارغريتا", "سلطة سيزر", "كابتشينو"], "Restaurant"),
    (["كنبة زاوية 3 مقاعد", "طاولة سفرة خشب", "كرسي مكتب", "خزانة ملابس"], "Furniture Store"),
    (["Leather Sofa", "Dining Table", "Office Chair", "King Bed"], "Furniture Store"),
    (["قميص قطن", "فستان سهرة", "حذاء رياضي", "جاكيت جلد"], "Clothing Store"),
    (["Samsung Galaxy S24", "iPhone 15", "USB-C Charger", "Wireless Mouse"], "Electronics Store"),
    (["قلم حبر أزرق", "دفتر 100 ورقة", "ممحاة", "كتاب رياضيات"], "Bookstore and Stationery"),
])
def test_kind_of_shop_from_its_products(products, english):
    assert shop_kind(products)[1] == english


@pytest.mark.parametrize("products", [
    ["قميص", "حليب", "لابتوب", "كنبة", "قلم", "عطر"],  # sells a bit of everything
    ["صنف 1", "صنف 2", "صنف 3", "صنف 4"], ["A-100", "A-200", "A-300"], ["قميص", "بنطلون"], [],
])
def test_no_kind_when_the_products_do_not_say(products):
    assert shop_kind(products) is None


def test_the_model_is_not_asked_for_the_name_of_a_shop(bridge, tmp_path, monkeypatch):
    shutil.copy(ROOT / "data" / "demo_store.xlsx", tmp_path / "x.xlsx")
    monkeypatch.setattr(bridge.ai.profiler, "_query_llm_profile", lambda *a: pytest.fail("the model was asked"))
    monkeypatch.setattr(bridge.ai.profiler, "_get_llama_fn", lambda: object())
    assert bridge.update_data_source("excel", file_path=str(tmp_path / "x.xlsx"))["success"]
    assert bridge.get_kpis()["system_title"] == "نظام إدارة محل الملابس"
    bridge.save_ui_settings({"language": "en"})
    assert bridge.get_kpis()["system_title"] == "Clothing Store"


@pytest.mark.parametrize("name, arabic, english", [
    ("clinic", "لوحة المواعيد والمرضى", "Appointments and Patients dashboard"),
    ("projects", "لوحة مصاريف المشروع والمشاريع", "Project Expenses and Projects dashboard"),
])
def test_other_data_is_named_after_its_tables(bridge, tmp_path, name, arabic, english):
    con = sqlite3.connect(tmp_path / "x.db")
    for table, frame in DATABASES[name][0].items():
        frame.to_sql(table, con, index=False)
    con.close()
    bridge.update_data_source("sqlite", file_path=str(tmp_path / "x.db"))
    profile = bridge.get_kpis()["raw"]
    assert (profile["system_title"], profile["system_subtitle"]) == (arabic, english)
