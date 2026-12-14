# -*- mode: python ; coding: utf-8 -*-
import sys
import os
from PyInstaller.utils.hooks import collect_dynamic_libs

block_cipher = None
app_dir = os.path.dirname(os.path.abspath(SPEC))
llama_binaries = collect_dynamic_libs("llama_cpp")
# The AI engine does not load at all where vulkan-1.dll is missing (a PC without a graphics driver). With it, it runs on the processor.
vulkan_loader = os.path.join(os.environ["SystemRoot"], "System32", "vulkan-1.dll")
if os.path.exists(vulkan_loader):
    llama_binaries.append((vulkan_loader, os.path.join("llama_cpp", "lib")))

added_files = [
    (os.path.join(app_dir, "web_ui"), "web_ui"),
    (os.path.join(app_dir, "data", "demo_store.xlsx"), "data"),
]

hidden_imports = [
    "webview",
    "webview.platforms.winforms",
    "webview.platforms.edgechromium",
    "clr",
    "llama_cpp",
    "pandas",
    "openpyxl",
    "openpyxl.cell._writer",
    "sqlalchemy",
    "sqlite3",
    "pyodbc",
    "requests",
    "fpdf",
    "fpdf.fonts",
    "arabic_reshaper",
    "bidi",
    "bidi.algorithm",
    "uharfbuzz",
    "fontTools",
    "PIL",
    "PIL.Image",
    "backend.ai",
    "backend.ai.llm_runtime",
    "backend.ai.intent_analyzer",
    "backend.ai.schema_profiler",
    "backend.ai.sql_builder",
    "backend.ai.chart_advisor",
    "backend.ai.report_formatter",
    "backend.ai.metric_query",
    "backend.ai.table_query",
    "backend.ai.translations",
    "backend.ai.english",
    "backend.ai.system_name",
    "backend.ai.english_labels",
    "backend.ui_language",
    "backend.database_mapper",
    "backend.table_importer",
    "backend.large_files",
    "backend.summaries",
    "backend.arabic_text",
    "backend.lexicon",
    "psycopg2",
    "pymysql",
    "cryptography",
    "backend.commercial",
    "backend.commercial.branding",
    "backend.commercial.analytics",
    "backend.commercial.security",
    "backend.commercial.crypto_core_rs",
    "backend.commercial.crypto_core_rs._native",
]

a = Analysis(
    [os.path.join(app_dir, "main.py")],
    pathex=[app_dir],
    binaries=llama_binaries,
    datas=added_files,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "backend.commercial.crypto_core",
        "test_qwen",
        "torch",
        "torchvision",
        "torchaudio",
        "scipy",
        "numba",
        "llvmlite",
        "matplotlib",
        "IPython",
        "notebook",
        "pytest",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='StoreAI',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(app_dir, "web_ui", "assets", "app_icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='StoreAI',
)
