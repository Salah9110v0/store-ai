"""The language of the interface, and what the user picked for how it looks.

The whole program works in Arabic. When the user picks English, every answer of the bridge is turned into English here,
on its way to the page: only the texts the program wrote (titles, notices, labels), never a value of the user's data.
Questions and their answers are not touched: an answer follows the language of its question (backend/ai/english.py).
"""
import functools
import inspect
import json
import os
import re
import threading
from typing import Any, Callable, Dict, Iterable, Optional

from backend.ai.english import ARABIC, SUGGESTED, isolated, text_to_english
from backend.app_paths import get_user_data_dir

# Keys that hold a text of the program
TEXT_KEYS = {"message", "error", "label", "kind_label", "type_label", "text", "badge", "detail", "title", "unit", "formatted_value", "currency_symbol", "summary",
             "metric_name", "urgency_badge", "suggested_question", "suggested_questions", "suggested_charts", "notes", "total_revenue", "total_invoices", "total_stock", "low_stock_count", "system_title", "effective_title", "watermark_text", "sync_error", "reference_label"}
# Keys that hold the user's data, except for a few words the program puts in an empty place
NAME_KEYS = {"branch_name", "category_name", "product_name", "labels"}
SKIPPED = {"sql", "sql_query", "company_name", "subtitle", "raw", "profile", "columns"}
NOT_WRAPPED = {"set_window", "ask_ai", "get_sessions", "switch_session", "new_session", "delete_session", "clear_all_sessions", "export_pdf", "get_ui_settings", "save_ui_settings"}

PLACES = {"الفرع الرئيسي": "Main branch", "عام": "General", "صنف": "Item", "منتج": "Item", "أخرى": "Other", "غير محدد": "Not set"}

EXACT = {
    **SUGGESTED, **PLACES,
    # figures of the home page
    "لوحة إدارة المتجر الذكية": "Store dashboard", "مساعد المدير الذكي": "Store AI", "AI Store Manager | مساعد المدير الذكي": "Store AI",
    "صافي المبيعات": "Net sales", "عدد الفواتير": "Invoices", "المخزون الحالي": "Units in stock", "بنود وصلت حد النواقص": "Items running low", "بنود منخفضة المخزون": "Items running low", "عدد الأصناف": "Items", "عدد الزبائن": "Customers", "القطع المباعة": "Units sold",
    "آخر 7 أيام مقارنة بالسابق": "Last 7 days", "آخر 30 يوم مقارنة بالسابق": "Last 30 days", "آخر 7 أيام مقارنة بالأسبوع السابق": "Last 7 days", "آخر 30 يوم مقارنة بالشهر السابق": "Last 30 days",
    "إجمالي الإيرادات": "Total revenue", "عدد حركات البيع": "Sales made", "إجمالي القطع في المستودعات": "Units in stock", "أصناف وصلت حد النفاد": "Items running low",
    "عدد الأعمدة المتاحة": "Columns", "عدد الجداول المكتشفة": "Tables", "عدد الحقول النشطة": "Fields",
    "فاتورة": "invoices", "قطعة": "units", "صنف منخفض": "low items", "حركة": "sales", "سجل": "records", "بند": "items", "عمود": "columns", "جدول": "tables", "فئة": "groups", "حقل": "fields",
    # source of the data
    "ملف Excel": "Excel file", "قاعدة SQLite": "SQLite database", "ملف CSV": "CSV file", "لا يوجد مصدر": "No source",
    "مبيعات": "Sales", "ملخص مبيعات يومي": "Daily sales summary", "أصناف ومخزون": "Items and stock", "أصناف مأخوذة من المبيعات": "Items taken from sales", "مشتريات أو مصاريف": "Purchases or expenses",
    "مشاهدات وسلة": "Views and carts", "وقفت قراءة الملف.": "Reading the file was stopped.",
    "الملف ما فيه كمية، فكل عملية شراء محسوبة قطعة وحدة.": "The file has no quantity, so every purchase counts as one unit.",
    "كل اللي انشرى بنفس الزيارة محسوب فاتورة وحدة، وأرقام الفواتير متسلسلة من عندي.": "Everything bought in one visit counts as one invoice. The app numbered the invoices itself.",
    "الملف ما فيه أسماء أصناف، فالاسم مركّب من الماركة والتصنيف ورقم الصنف.": "The file has no item names, so each name is made of the brand, the category and the item number.",
    "كل الأصناف اللي ظهرت بالملف مع آخر سعر لكل صنف، حتى اللي ما انباع منها إشي.": "Every item in the file with its latest price, including items that never sold.",
    "المشاهدات والإضافات للسلة محفوظة كمجموع يومي لكل صنف.": "Views and cart additions are kept as a daily total for every item.",
    "الملف فاضي أو ما فيه جدول بيانات.": "The file is empty or holds no table.", "الملف سجل زيارات بس ما فيه ولا عملية شراء.": "The file is a log of visits without a single purchase.",
    "بيانات إضافية": "Other data", "بيانات عامة": "General data",
    "بدون تحديد": "Not set", "رقم الفاتورة": "Invoice number", "تاريخ البيع": "Sale date", "الوقت": "Time", "العميل": "Customer", "اسم الصنف": "Item name", "كود الصنف": "Item code", "التصنيف": "Category",
    "القسم": "Department", "الماركة": "Brand", "الفرع": "Branch", "طريقة الدفع": "Payment method", "الكمية المباعة": "Quantity sold", "سعر الوحدة": "Unit price", "إجمالي السطر": "Line total",
    "الصافي بعد الخصم": "Net after discount", "الخصم": "Discount", "سعر التكلفة": "Cost price", "الربح": "Profit", "الكمية بالمخزون": "Quantity in stock", "حد الطلب": "Reorder level",
    "نوع الحركة (بيع / مرتجع)": "Type (sale / return)", "الموظف": "Employee", "المورد": "Supplier", "المدينة": "City", "المقاس": "Size", "اللون": "Colour", "عدد الفواتير (ملخص يومي)": "Number of invoices (daily summary)",
    "ملف البيانات النموذجية غير متوفر": "The sample data file was not found.", "لم يتم تحديد مصدر بيانات بعد.": "No data source has been chosen yet.", "لم يتم تحديد مسار ملف SQLite.": "No SQLite file was chosen.",
    "تم الاتصال بنجاح بملف SQLite المحلي.": "Connected to the SQLite file.", "نوع مصدر بيانات غير مدعوم.": "This kind of data source is not supported.", "لا يوجد اتصال نشط بقاعدة البيانات حالياً.": "No database is connected.",
    "البيانات المربوطة شكلها معروف للبرنامج، وما بتحتاج تصحيح.": "The app already knows the layout of this data, so there is nothing to correct.",
    "افتح وضع المدير برمز الـ PIN حتى تغيّر معاني الأعمدة.": "Unlock with the manager PIN to change column meanings.",
    "التواريخ انقرأت على أساس اليوم أولاً ثم الشهر (مثال: 03/05 = 3 أيار).": "Dates were read with the day first, then the month (03/05 is 3 May).",
    "قيمة الفاتورة مكررة على كل سطر، فالمبيعات محسوبة من الكمية × السعر.": "The invoice value is repeated on every row, so sales are calculated from quantity × price.",
    "ما في عمود إجمالي، فانحسب من الكمية × السعر.": "There is no total column, so it is calculated from quantity × price.",
    "في صفحة بتكرر بيانات غيرها، فما انحسبت مرتين.": "One sheet repeats the data of others, so it was not counted twice.",
    # low stock
    "نفد بالكامل (0 يوم)": "Out of stock", "لا يوجد سحب": "No sales", "لا توجد بيانات سحب": "No sales data", "متبقي نحو يوم واحد ⚠️": "About 1 day left",
    "لا توجد أصناف منخفضة لتوليد أمر شراء لها.": "There are no low items to order.",
    # audit
    "تسعير خاسر 🚨": "Priced at a loss", "بدون هامش ربح ⚠️": "No profit margin", "راكد كلياً 📦": "Not selling", "بطء تصريف ⏳": "Selling slowly", "انخفاض المبيعات الأسبوعية عن الأسبوع السابق": "Sales fell from the week before",
    "تفاصيل التكلفة والربحية مخفية — افتح وضع المدير لعرضها.": "Cost and profit details are hidden. Unlock with the manager PIN to see them.",
    "ليش نزلت المبيعات آخر 7 أيام؟": "Why did sales drop in the last 7 days?",
    "لا تتوفر أعمدة تاريخ بيع ومبلغ كافية لحساب المقارنة الدورية.": "The data has no sale date and amount to compare periods.",
    # charts
    "لا توجد قاعدة بيانات متصلة.": "No database is connected.", "ما في عمود تاريخ بالبيانات": "The data has no date column",
    "ما قدرت أفهم الرسم المطلوب. جرّب مثلاً: مبيعات كل فرع، أو المبيعات حسب الشهر.": "This chart request was not clear. Try: sales by branch, or sales by month.",
    "هذا الرسم بيعتمد على التكلفة أو الأرباح، وهي مخفية بوضع الموظف. افتح وضع المدير برمز الـ PIN.": "This chart uses cost or profit, which are hidden. Unlock with the manager PIN.",
    # name and logo
    "تم حفظ هوية الشركة والشعار بنجاح.": "Name and logo saved.", "ملف الشعار المحدد غير موجود.": "The logo file was not found.", "صيغة الشعار غير مدعومة. يرجى اختيار صورة PNG أو JPG.": "Choose a PNG or JPG image for the logo.",
    # licence and lock
    "نسخة تطوير بدون تفعيل": "Development copy, no licence needed", "انتهت الفترة التجريبية": "The trial period has ended",
    "صيغة مفتاح التفعيل غير صحيحة (المتوقع: STAI-PLAN-XXXX-XXXX-XXXX-XXXX).": "The key should look like this: STAI-PLAN-XXXX-XXXX-XXXX-XXXX.", "مفتاح التفعيل غير مطابق لبصمة هذا الجهاز أو غير صالح.": "This key does not belong to this computer.",
    "وضع الموظف (التكلفة مخفية)": "Locked: cost and profit are hidden", "وضع المدير مفتوح": "Unlocked: cost and profit are visible", "القفل غير مفعل": "No PIN set",
    "يجب أن يتكون رمز PIN من 4 إلى 8 أرقام فقط.": "The PIN must be 4 to 8 digits.", "رمز PIN الحالي غير صحيح.": "The current PIN is not correct.", "تم تفعيل رمز حماية بيانات التكلفة والربحية بنجاح.": "PIN saved. Cost and profit can now be locked.",
    "رمز PIN غير صحيح.": "This PIN is not correct.", "تم فتح وضع المدير لعرض التكاليف والأرباح.": "Unlocked. Cost and profit are visible.", "تم قفل بيانات التكلفة وهوامش الربح.": "Locked. Cost and profit are hidden.",
    "يرجى إدخال رمز PIN الصحيح لإلغاء القفل.": "Type the correct PIN to remove the lock.", "تم إيقاف قفل خصوصية المدير.": "Lock removed.", "تعذر فحص المحرك": "The AI could not be tested.",
    # reports and files
    "نموذج بيانات المحل": "shop data template", "نموذج": "template", "ما لقيت الملف النموذجي مع البرنامج.": "The template file is missing from the program.", "ما قدرت أحفظ الملف.": "The file could not be saved.", "تقرير إداري": "Report", "تقرير": "report", "جدول_بيانات": "table", "تنفيذي": "executive", "التقرير التنفيذي الدوري الشامل": "Executive report", "التقرير_التنفيذي_الدوري": "report",
    "الملخص التنفيذي وأبرز المؤشرات": "Summary and key figures", "ملاحظة: وضع خصوصية المدير مفعل؛ أرقام التكلفة والأرباح مخفية في هذا المستند.": "Note: the manager lock is on, so costs and profits are hidden in this document.",
    "مقارنة الأداء الدوري": "Compared with the period before", "الأسبوع الأخير vs السابق": "Last 7 days", "آخر 30 يوم vs السابق": "Last 30 days", "الفترة": "Period", "الفترة الحالية": "Now", "الفترة السابقة": "Before", "نسبة التغير": "Change",
    "أعلى الأصناف حركةً ومبيعاً": "Best-selling items", "الاسم": "Name", "الصنف": "Item", "الكود": "Code", "الإجمالي / الكمية": "Total", "أهم تنبيهات رادار التدقيق الذكي": "Main audit findings", "مخفي بوضع الموظف": "Hidden by the manager lock",
    "التنبيه": "Finding", "الصنف / البند": "Item", "التفاصيل المالية": "Details", "أولويات إعادة التوريد (تغطية 14 يوم)": "What to order first (for 14 days)", "المتبقي": "Left", "طلب مقترح": "Order", "التكلفة التقديرية": "Estimated cost",
    "الرصيد": "In stock", "الرصيد الحالي": "In stock", "السحب اليومي": "Sold per day", "كمية الطلب المقترحة": "Quantity to order", "الكمية المطلوبة": "Quantity to order", "تكلفة الوحدة": "Unit cost", "إجمالي الصنف": "Item total", "الإجمالي التقديري": "Estimated total",
    "لم يتم العثور على خط عربي متوافق على النظام.": "No suitable font was found on this computer.", "رادار التدقيق الذكي: لا توجد مخاطر تسعير خاسر أو تنبيهات حرجة حالياً.": "Audit: nothing is priced at a loss and there are no critical findings.",
    "النص المدخل فارغ": "Type a question first.",
}

_P = r"([\s\S]*?)"
PATTERNS = [(re.compile(p), e) for p, e in [
    (r"نظام إدارة وتحليل (.*)", r"\1 dashboard"),
    (r"إجمالي السجلات \((.*)\)", r"Records (\1)"), (r"التصنيفات الفريدة \((.*)\)", r"Different values of \1"), (r"أعلى قيمة في (.*)", r"Highest \1"), (r"مؤشر (\d)", r"Figure \1"), (r"(.+): العدد", r"Number of \1 values"),
    (r"(\d{4}-\d\d) \(حتى يوم (\d+)\)", r"\1 (to day \2)"),
    (r"الملف سجل لحركة زوار الموقع وفيه ([\d,]+) سطر، والمبيعات محسوبة من ([\d,]+) عملية شراء بس\.", r"The file is a log of what visitors did, with \1 rows. Sales are calculated from its \2 purchases only."),
    (r"(\d+) سطر مكتوب غلط بالملف، فما انقرأ\.", r"\1 broken rows in the file were not read."),
    (r"الملف سليم وحجمه ([\d.]+) غيغا\. قراءته أول مرة ممكن تاخذ عدة دقائق\.", r"The file is fine. It is \1 GB, so reading it the first time may take several minutes."),
    (r"(?:فشل الاتصال بمصدر البيانات: )?المساحة الفاضية بالقرص ما بتكفي\. الملف بيحتاج حوالي ([\d.]+) غيغا\.", r"There is not enough free space on the disk. The file needs about \1 GB."),
    (r"تم تصدير أول ([\d,]+) صف من ([\d,]+) إلى: (.*)", r"The first \1 of \2 rows were exported to: \3"),
    (r"متبقي (?:نحو )?(\d+) (?:أيام|يوم)", r"About \1 days left"),
    (r"سعر البيع \((.*?)\) مقابل التكلفة \((.*?)\) \| الفرق: (.*)", r"Selling price \1, cost \2, difference \3"),
    (r"رصيد (\d+) قطعة بلا (?:سحب حديث|مبيعات حديثة) — يجمد (.*)", r"\1 units in stock with no recent sales, holding \2"),
    (r"تراجع مبيعات (\S+)% 📉", r"Sales down \1%"), (r"الأسبوع الأخير (.*?) مقابل (.*)", r"\1 in the last week against \2 the week before"),
    (r"شو هامش ربح الصنف (.*?)؟?", r"What is the profit margin of \1?"), (r"شو وضع الصنف (.*?)؟?", r"How is \1 doing?"),
    (r"الأعلى (.*?): (\S+)\.(?: وبعده (.*?): ([\d,.]+?)(?:، يعني الأول أعلى بـ(\S+) \((\S+)%\))?\.)?",
     lambda m: f"Highest is {isolated(m[1])}: {m[2]}." + (f" Next is {isolated(m[3])}: {m[4]}" + (f", so the first is {m[5]} higher ({m[6]}%)." if m[5] else ".") if m[3] else "")),
    (r"تعذر استخراج بيانات الرسم: لا توجد نتائج مطابقة", "No matching data for this chart."), (r"تعذر استخراج بيانات الرسم: (.*)", r"The chart could not be drawn: \1"),
    (r"مرخص \((.*)\)", r"Licensed (\1)"), (r"نسخة تجريبية \((\d+) يوم متبقي\)", r"Trial copy (\1 days left)"), (r"تم تفعيل النسخة التجارية بنجاح \((.*)\)\.", r"Licence activated (\1)."),
    (r"الملف المحلي غير موجود: (.*)|ملف قاعدة البيانات غير موجود: (.*)", lambda m: f"The file was not found: {m[1] or m[2]}"),
    (r"تم تحميل ملف الـ (\S+) وتحويله لقاعدة بيانات نشطة بنجاح\.", r"The \1 file was loaded."), (r"تم الاتصال بنجاح بخادم (\S+) على (.*)\.", r"Connected to \1 on \2."),
    (rf"فشل الاتصال بمصدر البيانات: {_P}", r"The data source could not be connected: \1"), (rf"فشل اختبار الاتصال: {_P}", r"The connection test failed: \1"), (r"ما قدرت أوصل لقاعدة البيانات: (.*)", r"The database could not be reached: \1"),
    (r"الاتصال بالملف النشط سليم \(تم اكتشاف (\d+) جدول\)\.", r"The connection works, \1 tables found."), (r"انربطت البيانات وصارت جاهزة: (.*)", r"Connected and ready: \1"),
    (r"انحفظ الملف النموذجي: (.*)\. عبّيه بمبيعاتك واربطه من هون\.", r"The template was saved: \1. Fill it with your sales and link it here."),
    (r"ما في إشي لازم تطلبه هلأ: كل الأصناف بتكفي أكثر من (\d+) يوم على سرعة بيعها\.", r"Nothing needs ordering now: every item lasts more than \1 days at its selling pace."),
    (r"الذكاء الاصطناعي شغال، وجاوب خلال (\S+) ثانية\.", r"The AI is working. It answered in \1 seconds."), (r"الذكاء الاصطناعي مش شغال.*", "The AI model is not running. Calculations still work, but free questions do not."), (r"تعذر تشغيل المحرك: (.*)", r"The AI could not start: \1"),
    (r"🟢 محلي(?: مدمج)?: (.*?) نشط عبر (\S+)(?: \[(.*)\])?", lambda m: f"{m[1]} is running on this computer" + (f" ({m[3]})" if m[3] else "")), (r"⚡ المحرك الذاتي المدمج.*", "Calculations only: no AI model was found in the models folder"),
    (r"الجدول '(.*)' غير موجود أو غير مصرح (?:باستعراضه|بتصديره)\.", r"The table '\1' was not found."), (r"تعذر قراءة بيانات الجدول: (.*)", r"The table could not be read: \1"),
    (r"تم تصدير كامل الجدول \((\d+) صف\) إلى: (.*)", r"\1 rows saved to Downloads: \2"), (r"تم (?:تصدير التقرير(?: بصيغة PDF)? بنجاح إلى|إنشاء التقرير التنفيذي الدوري بنجاح): (.*)", r"Saved to Downloads: \1"),
    (r"فشل (?:تصدير الإكسل|تصدير الجدول إلى Excel|تصدير ملف PDF|إنشاء التقرير التنفيذي): (.*)", r"The file could not be exported: \1"), (r"تعذر حفظ (?:ملف الشعار|إعدادات الهوية): (.*)", r"The name and logo could not be saved: \1"),
    (r"(?:تم حفظ|انحفظ)(?: صورة)? الرسم.*: (.*)", r"Chart saved: \1"),
    (r"امر_شراء_توريد_(\d+)_يوم", r"purchase_order_\1_days"), (r"أمر شراء موردين \(تغطية (\d+) يوم\)", r"Purchase order (\1 days)"),
    (r"طلب شراء توريدي لتغطية (\d+) يوم \| عدد الأصناف: (\S+) \| إجمالي الوحدات: (\S+) \| التكلفة التقديرية: (.*)", r"Order for \1 days. Items: \2. Units: \3. Estimated cost: \4"),
    (r"الأداء الأسبوعي حتى (\S+): (نمو|انخفاض) بنسبة (\S+)% \((.*?) مقابل (.*?) للأسبوع السابق\)\.", lambda m: f"Week to {m[1]}: sales {'up' if m[2] == 'نمو' else 'down'} {m[3].strip('+-')}% ({m[4]} against {m[5]} the week before)."),
    (r"الأداء الشهري \(30 يوم\): (نمو|تراجع) بنسبة (\S+)% \((\S+) حركة بيع\)\.", lambda m: f"Last 30 days: sales {'up' if m[1] == 'نمو' else 'down'} {m[2].strip('+-')}% ({m[3]} invoices)."),
    (r"رادار التدقيق رصد (\S+) ملاحظة \((\S+) حرجة\)(?:، بقيمة مخزون بطيء الحركة تبلغ (.*?))?\.", lambda m: f"Audit: {m[1]} findings, {m[2]} of them critical" + (f", {m[3]} held in slow goods." if m[3] else ".")),
    (r"خطة التوريد العاجلة \(تغطية 14 يوم\): (\S+) صنف تحتاج طلب إجمالي (\S+) وحدة(?: بتكلفة توريد تقديرية (.*?))?\.", lambda m: f"To order for 14 days: {m[2]} units of {m[1]} items" + (f", costing about {m[3]}." if m[3] else ".")),
    (r"انتجاهل (\d+) سطر فوق الجدول \(عنوان التقرير\)\.", r"\1 rows above the table were skipped (report title)."), (r"انحذف (\d+) من (.*) حتى ما تنحسب مع البيانات\.", r"\1 rows were left out so they are not counted (totals or repeated headers)."),
    (r"أسماء بعض الأعمدة مش واضحة، فعرفت معناها من محتواها: (.*)\. تأكد منها\.", r"Some column names are unclear, so their meaning was taken from their content: \1. Please check them."),
    (r"(\S+) سطر مرتجع انطرح من المبيعات\.", r"\1 returned rows were subtracted from sales."), (r"(\S+) سطر ملغي ما انحسب\.", r"\1 cancelled rows were not counted."),
    (r"انجمعت (\d+) صفحات مبيعات بنفس الأعمدة بجدول واحد \((.*)\)\.", r"\1 sales sheets with the same columns were joined into one table (\2)."), (r"الجدول (.*) كبير جداً، فانقرأ منه آخر (\S+) سطر\.", r"The table \1 is very large, so its last \2 rows were read."),
    (r"(\S+) فاتورة ما إلها أصناف مسجلة، فانحسبت قيمتها بالمبيعات بدون اسم صنف\.", r"\1 invoices have no recorded items, so their value is in sales without an item name."),
    (r"العمود (\S+) \(نوع الحركة\) أرقام بدون شرح لمعناها.*", r"The column \1 (type) holds numbers with no explanation, so every type was counted as a sale. Please check the total sales."),
    (r"الخصم أو الضريبة المكتوبة على الفاتورة.*", "A discount or tax written on the whole invoice was shared between its items, so sales are the amount really paid."),
]]


def ui_english(text: Any, names: Optional[Dict[str, str]] = None, stored: Iterable[str] = ()) -> Any:
    """One text of the program in English. A text that is not known keeps the stored names and changes the rest."""
    if not isinstance(text, str) or not ARABIC.search(text):
        return text
    clean = text.strip()
    if clean in EXACT:
        return EXACT[clean]
    figures = re.fullmatch(r"ملخص المؤشرات العامة: (.*)\.", clean)
    if figures:
        return "Key figures: " + ", ".join(": ".join(ui_english(part, names) for part in item.split(": ", 1)) for item in figures[1].split(" | ")) + "."
    for pattern, english in PATTERNS:
        match = pattern.fullmatch(clean)
        if match:
            out = english(match) if callable(english) else match.expand(english)
            for label in sorted(names or {}, key=len, reverse=True):
                out = re.sub(rf"(?<!\w){re.escape(label)}(?!\w)", names[label], out)
            return money_to_english(out)
    connected = re.fullmatch(r"(.*?) \(تم اكتشاف (\d+) جدول\)\.", clean)
    if connected:
        return f"{ui_english(connected[1])} {connected[2]} tables found."
    amount = re.fullmatch(r"(-?[\d,.]+|••••) (.+)", clean)  # 343 فاتورة
    if amount and amount[2] in EXACT:
        return f"{amount[1]} {EXACT[amount[2]]}"
    return money_to_english(text_to_english(clean, names, stored))


def money_to_english(text: str) -> str:
    return re.sub(r"د\.أ(?!\w)", "JOD", re.sub(r"ر\.س(?!\w)", "SAR", text))


def response_to_english(value: Any, names: Optional[Dict[str, str]] = None, key: str = "") -> Any:
    """An answer of the bridge with the texts of the program in English and the data as it is."""
    if key in SKIPPED:
        return value
    if isinstance(value, dict):
        if key == "branding" or "effective_title" in value:  # the name the user typed is never translated
            own = {k for k, typed in (("effective_title", value.get("company_name")), ("watermark_text", value.get("is_customized"))) if typed}
            return {k: v if k in own else response_to_english(v, names, k) for k, v in value.items()}
        return {k: response_to_english(v, names, k) for k, v in value.items()}
    if isinstance(value, list):
        return [response_to_english(v, names, key) for v in value]
    if not isinstance(value, str):
        return value
    if key in NAME_KEYS:
        return PLACES.get(value) or re.sub(r"\(حتى يوم (\d+)\)$", r"(to day \1)", value)
    return ui_english(value, names) if key in TEXT_KEYS else value


_depth = threading.local()


def in_ui_language(cls):
    """Every public method of the bridge answers in the language of the interface. A method called by another one is left in Arabic."""

    def wrap(method: Callable) -> Callable:
        @functools.wraps(method)
        def call(self, *args, **kwargs):
            _depth.value = getattr(_depth, "value", 0) + 1
            try:
                result = method(self, *args, **kwargs)
            finally:
                _depth.value -= 1
            if _depth.value or self.language != "en":
                return result
            return response_to_english(result, self.data_names(), "suggested_charts" if method.__name__ == "get_chart_suggestions" else "")
        call.__signature__ = inspect.signature(method)
        return call

    for name, member in list(vars(cls).items()):
        if inspect.isfunction(member) and not name.startswith("_") and name not in NOT_WRAPPED and name != "data_names":
            setattr(cls, name, wrap(member))
    return cls


class UiSettings:
    """Language, theme and shortcuts, kept in a file because the window forgets its own storage when it closes."""

    def __init__(self, data_dir: Optional[str] = None):
        self.path = os.path.join(data_dir or get_user_data_dir(), "ui_settings.json")
        self.data: Dict[str, Any] = {}
        try:
            with open(self.path, encoding="utf-8") as f:
                self.data = self._clean(json.load(f))
        except (OSError, ValueError):
            pass

    @staticmethod
    def _clean(values: Any) -> Dict[str, Any]:
        values = values if isinstance(values, dict) else {}
        allowed = {"language": ("ar", "en"), "theme": ("light", "dark")}
        out = {k: values[k] for k, options in allowed.items() if values.get(k) in options}
        if isinstance(values.get("shortcuts"), dict) and len(json.dumps(values["shortcuts"])) < 5000:
            out["shortcuts"] = values["shortcuts"]
        return out

    @property
    def language(self) -> str:
        return self.data.get("language", "ar")

    def save(self, values: Dict[str, Any]) -> Dict[str, Any]:
        self.data = {**self.data, **self._clean(values)}
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        return self.data
