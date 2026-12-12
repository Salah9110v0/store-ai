import json
import os
import shutil
import tempfile

import pytest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Tests get their own data folder, set before any backend import, so they never read or write the
# real settings, chats, license or PIN on this machine.
_TEST_DATA_DIR = tempfile.mkdtemp(prefix="storeai_tests_")
os.environ["STORE_AI_DATA_DIR"] = _TEST_DATA_DIR

with open(os.path.join(_TEST_DATA_DIR, "config.json"), "w", encoding="utf-8") as _f:
    json.dump(
        {"source_type": "excel", "file_path": os.path.join(ROOT_DIR, "data", "demo_store.xlsx")},
        _f,
        ensure_ascii=False,
    )


@pytest.fixture(scope="session", autouse=True)
def isolate_runtime_files_and_gui_hooks():
    """Suppress os.startfile popups and remove the temporary data folder at the end."""
    orig_startfile = getattr(os, "startfile", None)
    if orig_startfile is not None:
        os.startfile = lambda *args, **kwargs: None
    try:
        yield
    finally:
        if orig_startfile is not None:
            os.startfile = orig_startfile
        shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)
