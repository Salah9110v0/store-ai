# Store AI

An offline assistant for shop owners. Connect your sales (an Excel file, a CSV, or the database of your cash-register
program) and ask in your own words, in Arabic or English: *how much did I sell this week, what should I order,
where am I losing money, how much discount on slow stock*. Every number is worked out from your own data, on your
own computer. Nothing is sent anywhere.

[العربي بالأسفل](#بالعربي)

- **Answers you can check.** The common questions of a shop are answered by code, not guessed by the model, and each
  answer shows the SQL it came from. When a question names something your data does not have, it says so.
- **A summary of the day** when you open it: yesterday against the same day last week, the month so far, the best
  sellers, what runs out this week, and the stock that stopped selling.
- **Restocking**: how many days each item lasts at its selling pace, per branch, and a purchase order as Excel or PDF.
- **Smart audit**: items sold at or below cost, money frozen in stock that does not move, a sudden drop in sales.
- **Charts and reports**: monthly sales, best sellers, categories, a one-click executive PDF in Arabic (right to left).
- **Any shop's data**: it reads files and databases whatever their column names, in Arabic or English, and never
  writes to your database. SQL Server, PostgreSQL, MySQL and SQLite are supported.
- **A manager's PIN** hides cost and profit from whoever else uses the computer.
- **Big data**: tested on a made-up supermarket of 2.57 million sold rows, where every answer matched SQL written
  by hand and the summary of the day takes a few seconds.

## Run it

Developed and tested on **Windows 10/11** with Python 3.11 or newer. The window uses Microsoft Edge WebView2, which
Windows already has.

```powershell
git clone <this repository>
cd <the cloned folder>
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

The language model is not in the repository (2.5 GB). Download
[Qwen3-4B-GGUF](https://huggingface.co/Qwen/Qwen3-4B-GGUF) into `models/`:

```powershell
pip install -U huggingface_hub
hf download Qwen/Qwen3-4B-GGUF Qwen3-4B-Q4_K_M.gguf --local-dir models
```

Then start it:

```powershell
python main.py
```

Without the model the calculated answers, charts, restocking and reports all work; only free questions the code
does not know need the model. With an NVIDIA card the model runs on it through Vulkan when `llama-cpp-python` was
built with GPU support; `STORE_AI_GPU_LAYERS=0` forces the processor, `STORE_AI_N_CTX` sets the context size.

### Try it without your own data

- In the settings, **Try sample data** loads `data/demo_store.xlsx`. `data/` also has a computer store
  (`pc_store.db`) and a clothes shop (`fashion_store.xlsx`).
- To test with a big database, make one of any size:
  ```powershell
  python scripts/make_test_store.py D:\data\store.db              # about 2.5 million sold rows
  python scripts/make_test_store.py small.db --scale 0.05         # a quick small one
  ```
- No sales file of your own yet? **Save the template** under the file picker gives an Excel file with the columns
  the program knows.

## Tests

```powershell
python -m pytest
node --check web_ui/js/app.js
```

The language model is switched off in the tests, so they give the same result every time.

## Build the Windows installer

```powershell
python -m PyInstaller --noconfirm StoreAI.spec
"C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer.iss
```

The installer takes the model from `models\qwen3-4b.gguf`, so rename the downloaded file to that name first. The
installer in `dist_installer\` carries the model, so it works without the internet.

## How it is built

```text
backend/
  ai/
    metric_query.py       answers about sales, profit and stock, worked out without the model
    owner_answers.py      the summary of the day, what to order, money lost, discounts, forecasts
    table_query.py        answers from any table of any business, without the model
    sql_builder.py        the model's SQL, checked to be read-only and to filter only on what was asked
    llm_runtime.py        the local GGUF model (llama-cpp-python), on the graphics card when there is one
  database_mapper.py      understands the database of any shop program and copies it with clear names
  table_importer.py       cleans Excel and CSV files and recognises their columns
  data_connector.py       files, SQLite and database servers; restocking and selling pace
  commercial/             audit, period comparison, purchase orders, branding, the manager's PIN
  api_bridge.py           what the window calls (PyWebView), and Excel/PDF/PNG exports
web_ui/                   the window: HTML, CSS and JavaScript, all local
scripts/make_test_store.py  a made-up supermarket of any size
tests/                    pytest
main.py                   starts the program
```

Settings, chats and copies of your data are kept in `%LOCALAPPDATA%\StoreAI` (in `data\` when run from source).

## License

MIT, see [LICENSE](LICENSE). Chart.js, the Cairo font and the Qwen3 model have their own licenses, listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

---

<div dir="rtl">

## بالعربي

**Store AI** مساعد لصاحب المحل بيشتغل على جهازك بدون إنترنت. بتربط مبيعاتك (ملف Excel أو CSV، أو قاعدة بيانات برنامج الكاشير) وبتسأل بكلامك، بالعربي أو الإنجليزي: *كم بعت هالأسبوع؟ شو لازم أطلب؟ وين عم بخسر مصاري؟ قديش أعمل خصم على الراكد؟* وكل رقم بينحسب من بياناتك نفسها، على جهازك، وما بيطلع منه إشي.

### شو بيعمل
- **أجوبة بتقدر تتأكد منها:** الأسئلة المعروفة بالمحلات بيحسبها الكود مش النموذج، وكل جواب معه استعلام الـ SQL اللي انحسب منه. وإذا سألت عن إشي مش موجود ببياناتك بيحكيلك هيك بصراحة، بدل ما يخمّن.
- **ملخص اليوم** أول ما تفتح البرنامج: آخر يوم مقارنة بنفس اليوم الأسبوع الماضي، والشهر لحد هلأ، وأكثر إشي انباع، وشو رح يخلص هالأسبوع، والبضاعة الواقفة.
- **النواقص وأوامر الشراء:** قديش بيكفي كل صنف على سرعة بيعه بكل فرع، وأمر شراء جاهز Excel أو PDF.
- **رادار التدقيق:** أصناف بتنباع بخسارة أو بلا ربح، ومصاري مجمّدة ببضاعة واقفة، ونزول مفاجئ بالمبيعات.
- **رسوم وتقارير:** المبيعات كل شهر، وأكثر الأصناف، والتصنيفات، وتقرير تنفيذي PDF بالعربي بكبسة.
- **بيانات أي محل:** بيقرأ الملفات والقواعد مهما كانت أسماء أعمدتها، وما بيكتب إشي بقاعدة بياناتك. وبيدعم SQL Server وPostgreSQL وMySQL وSQLite.
- **رمز المدير (PIN)** بيخفي التكلفة والربح عن أي حدا تاني بيستعمل الجهاز.
- **بيانات كبيرة:** جرّبناه على سوبرماركت وهمي فيه 2.57 مليون سطر بيع، وكل الأجوبة طابقت حساب يدوي بـ SQL، وملخص اليوم بياخد كم ثانية.

### التشغيل
على ويندوز 10 أو 11 مع بايثون 3.11 أو أحدث:

```powershell
pip install -r requirements.txt
pip install -U huggingface_hub
hf download Qwen/Qwen3-4B-GGUF Qwen3-4B-Q4_K_M.gguf --local-dir models
python main.py
```

النموذج (2.5 غيغا) مش موجود بالمستودع، والأمر التالت بينزّله لمجلد `models`. بدونه كل الأجوبة المحسوبة والرسوم والنواقص والتقارير بتشتغل، بس الأسئلة الحرة اللي الكود ما بيعرفها بتحتاجه.

لتجرّبه بدون بياناتك: من الإعدادات اختار **تجربة بيانات نموذجية**. ولتجرّبه على قاعدة كبيرة: `python scripts/make_test_store.py D:\data\store.db`.

### اختصارات الكيبورد

| الاختصار | الوظيفة |
| :--- | :--- |
| `Ctrl + K` | الكتابة بالشات |
| `Ctrl + 2` | الرسوم البيانية |
| `Ctrl + 3` | النواقص وإعادة الطلب |
| `Ctrl + Shift + R` | تحديث البيانات |
| `Ctrl + N` | محادثة جديدة |
| `Ctrl + ,` | الإعدادات |

بتقدر تغيّرها من الإعدادات.

### الرخصة
MIT، شوف ملف [LICENSE](LICENSE). وChart.js وخط Cairo ونموذج Qwen3 إلهم رخصهم الخاصة، مذكورة بـ [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

</div>
