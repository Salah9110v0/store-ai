"""The program in English: the fixed texts of the page, the answers of the bridge, and the exported files."""
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pandas as pd
import pytest

from backend.ai.llm_runtime import LLMRuntime
from backend.api_bridge import StoreAPIBridge
from backend.ui_language import SKIPPED, UiSettings, response_to_english, ui_english

ROOT = Path(__file__).resolve().parents[1]
ARABIC = re.compile("[؀-ۿ]")
DATA_KEYS = SKIPPED | {"branch_name", "category_name", "product_name", "labels", "rows", "data", "table_rows"}


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_AI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(LLMRuntime, "find_gguf_model", lambda self: None)
    shutil.copy(ROOT / "data" / "demo_store.xlsx", tmp_path / "shop.xlsx")
    bridge = StoreAPIBridge()
    monkeypatch.setattr(bridge, "_open_file_safe", lambda path: None)
    monkeypatch.setattr(bridge, "_resolve_export_path", lambda title, ext, prefix="": (f"{title}.{ext}", str(tmp_path / f"out.{ext}")))
    assert bridge.update_data_source("excel", file_path=str(tmp_path / "shop.xlsx"))["success"]
    return bridge


def program_texts(value, key=""):
    """The texts the program wrote, without the data of the shop"""
    if key in DATA_KEYS:
        return
    if isinstance(value, dict):
        for k, v in value.items():
            yield from program_texts(v, k)
    elif isinstance(value, list):
        for v in value:
            yield from program_texts(v, key)
    elif isinstance(value, str):
        yield value


def page_texts():
    found = []

    class Page(HTMLParser):
        skip = False

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            self.skip = tag == "script" or attrs.get("translate") == "no"
            found.extend(attrs[k] for k in ("title", "aria-label", "placeholder") if attrs.get(k))

        def handle_endtag(self, tag):
            self.skip = False

        def handle_data(self, data):
            if not self.skip:
                found.append(" ".join(data.split()))

    Page().feed((ROOT / "web_ui/index.html").read_text(encoding="utf-8"))
    code = (ROOT / "web_ui/js/app.js").read_text(encoding="utf-8")
    found += re.findall(r"\bt\('((?:[^'\\\n]|\\.)*)'", code)
    return {text for text in found if ARABIC.search(text)}


def test_every_text_of_the_page_has_english():
    script = ("global.document={querySelectorAll:()=>[],createTreeWalker:()=>({nextNode:()=>false}),documentElement:{},body:{querySelectorAll:()=>[]}};global.NodeFilter={};global.window=global;global.localStorage={getItem(){},setItem(){}};"
              "require(process.argv[1]);I18N.lang='en';let s='';process.stdin.on('data',d=>s+=d).on('end',()=>console.log(JSON.stringify(JSON.parse(s).filter(k=>I18N.t(k)===k))))")
    run = subprocess.run(["node", "-e", script, str(ROOT / "web_ui/js/i18n.js")], input=json.dumps(sorted(page_texts())), capture_output=True, text=True, encoding="utf-8")
    assert run.returncode == 0, run.stderr
    assert len(page_texts()) > 150 and json.loads(run.stdout) == []


def test_arabic_until_english_is_chosen(shop, tmp_path):
    assert shop.get_ui_settings().get("language", "ar") == "ar" and "إجمالي المبيعات" in str(shop.get_kpis())
    shop.save_ui_settings({"language": "en", "theme": "dark", "other": 1})
    assert UiSettings(str(tmp_path)).data == {"language": "en", "theme": "dark"}
    shop.save_ui_settings({"language": "xx"})
    assert shop.language == "en"


def test_screens_are_english(shop, tmp_path):
    shop.save_ui_settings({"language": "en"})
    stored = {str(value) for sheet in pd.read_excel(tmp_path / "shop.xlsx", sheet_name=None).values() for value in sheet.to_numpy().ravel()}
    for answer in (shop.get_kpis(), shop.get_smart_audit(), shop.get_chart_suggestions()):
        texts = list(program_texts(answer))
        left = [text for text in texts if ARABIC.search(text) and ARABIC.search(re.sub("|".join(re.escape(name) for name in sorted(stored, key=len, reverse=True) if name in text) or "$^", "", text))]
        assert left == []


def test_data_is_never_translated():
    answer = response_to_english({"title": "صافي المبيعات", "product_name": "قطعة", "rows": [["فاتورة"]], "company_name": "مبيعات"})
    assert answer == {"title": "Net sales", "product_name": "قطعة", "rows": [["فاتورة"]], "company_name": "مبيعات"}
    assert ui_english("343 فاتورة") == "343 invoices"


@pytest.mark.parametrize("language", ["ar", "en"])
def test_files_follow_the_language(shop, tmp_path, language):
    import openpyxl
    shop.save_ui_settings({"language": language})
    # 60 days: the demo shop sells slowly, so in 14 days nothing needs ordering
    assert shop.export_executive_brief_pdf()["success"] and shop.export_reorder_po_pdf(60)["success"]
    assert (tmp_path / "out.pdf").stat().st_size > 5000
    result = shop.export_reorder_po_excel(60)
    sheet = openpyxl.load_workbook(tmp_path / "out.xlsx").active
    arabic = language == "ar"
    assert all(bool(ARABIC.search(str(cell.value))) == arabic for cell in sheet[1])
    assert bool(sheet.sheet_view.rightToLeft) == arabic and bool(ARABIC.search(result["message"])) == arabic


def test_numbers_of_an_answer_are_numbers_in_excel(shop, tmp_path):
    import openpyxl
    assert shop.export_excel("t", ["Name", "Sales", "Count", "Code"], [["A", "41,096.50", "851", "0071"], ["B", "-3.00", "1,200", "12"]])["success"]
    sheet = openpyxl.load_workbook(tmp_path / "out.xlsx").active
    assert [c.value for c in sheet[2]] == ["A", 41096.5, 851, "0071"] and [c.value for c in sheet[3]] == ["B", -3, 1200, "12"]
