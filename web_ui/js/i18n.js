/**
 * The interface in Arabic and English.
 * The page is written in Arabic, and the Arabic text itself is the key: t('الإعدادات') gives it back in Arabic
 * or looks up its English here. tests/test_ui_language.py fails when a text has no English.
 */
(function () {
  'use strict';

  const ENGLISH = {
    // Side rail
    'القائمة الرئيسية': 'Main menu',
    'لوحة إدارة المتجر': 'Store dashboard',
    'الشاشات': 'Screens',
    'اسأل بياناتك': 'Ask your data',
    'الرسوم البيانية': 'Charts',
    'النواقص والشراء': 'Restock',
    'جداول البيانات': 'Data tables',
    'ملاحظات التدقيق': 'Audit findings',
    'التقرير التنفيذي PDF': 'Executive report PDF',
    'قفل التكلفة والأرباح': 'Lock cost and profit',
    'التكلفة والأرباح مقفولة': 'Cost and profit locked',
    'الإعدادات': 'Settings',
    'تحديث البيانات': 'Update data',
    'تحديث البيانات الآن': 'Update the data now',
    'بقرأ البيانات الجديدة...': 'Reading new data...',
    'آخر تحديث {time}': 'Updated {time}',
    'لغة البرنامج': 'App language',
    'تبديل الوضع الفاتح والغامق': 'Switch between light and dark',
    'أهم الأرقام': 'Key figures',
    'المبيعات': 'Sales',
    'الفواتير': 'Invoices',
    'المخزون': 'Stock',
    'النواقص': 'Low stock',

    // Chat
    'محادثة جديدة': 'New chat',
    'جلسة العمل الافتراضية': 'New chat',
    'المحادثات السابقة': 'Past chats',
    'سؤالك': 'Your question',
    'اكتب سؤالك، مثل: {question}': 'Type a question, such as: {question}',
    'مثل: {question}': 'Such as: {question}',
    'اكتب سؤالك، مثل: كم مبيعات آخر 7 أيام؟': 'Type a question, such as: sales in the last 7 days',
    'إرسال السؤال': 'Send question',
    'إغلاق': 'Close',
    'مسح كل المحادثات': 'Delete all chats',
    'مسح كل المحادثات؟': 'Delete all chats?',
    'رح تنمسح كل المحادثات السابقة، وما بترجع.': 'All past chats will be deleted. This cannot be undone.',
    'مسح الكل': 'Delete all',
    'انمسحت كل المحادثات.': 'All chats deleted.',
    'شو بدك تعرف من بياناتك؟': 'What do you want to know?',
    'اسأل بكلامك، والجواب بينحسب من بياناتك على هذا الجهاز.': 'Ask in your own words. Answers are calculated from your data, on this computer.',
    'بحسب الجواب من بياناتك...': 'Working out the answer from your data...',
    'صار خطأ: {error}': 'Something went wrong: {error}',
    'الجواب': 'Answer',
    'من بياناتك': 'From your data',
    'حفظ الجواب PDF': 'Save the answer as PDF',
    'عدد السطور: {n}': 'Rows: {n}',
    'عدد السطور {n}': '{n} rows',
    'جدول الجواب': 'Answer table',
    'كيف انحسب الجواب (SQL)': 'How this was calculated (SQL)',
    'تقرير': 'Report',
    'ما في محادثات سابقة.': 'No past chats yet.',
    '{date}، عدد الرسائل {n}': '{date}, {n} messages',
    'حذف المحادثة': 'Delete chat',
    'تقرير الأكثر مبيعاً': 'Best sellers',
    'كشف النواقص وحد الأمان': 'Low stock list',
    'تقرير جرد شامل': 'Full stock list',
    'تحليل وأداء الفروع': 'Branch results',
    'تحليل الأقسام والتصنيفات': 'Departments and categories',
    'استفسار إداري': 'Question',

    // Charts
    'شو بدك ترسم؟': 'What should I draw?',
    'مثل: قارن مبيعات الفروع، أو المبيعات حسب الشهر': 'Such as: compare sales by branch, or sales by month',
    'ارسم': 'Draw',
    'لحظة...': 'One moment...',
    'الرسم المطلوب': 'Your chart',
    'اكتب شو بدك ترسم أول.': 'Type what to draw first.',
    'ما قدرت أرسم هذا الطلب.': 'This could not be drawn. Try: sales by branch.',
    'حفظ الرسم كصورة PNG': 'Save the chart as a PNG image',
    'حفظ كصورة': 'Save image',
    'آخر 7 أيام': 'Last 7 days',
    'آخر 30 يوم': 'Last 30 days',
    'نفس الفترة اللي قبلها': 'Same as before',
    'زادت {n}%': 'up {n}%',
    'نزلت {n}%': 'down {n}%',
    'الفترة اللي قبلها {previous}': '{previous} in the period before',
    'الفترة اللي قبلها {previous}، وعدد الفواتير {now} مقابل {before}': '{previous} in the period before, {now} invoices against {before}',
    'المبيعات كل شهر': 'Sales by month',
    'تحديث': 'Refresh',
    'الأصناف الأكثر مبيعاً': 'Best-selling items',
    'القطع المباعة': 'Units sold',
    'المبيعات حسب القسم': 'Sales by category',
    'المبيعات حسب الفرع': 'Sales by branch',
    'القيمة': 'Value',
    'المؤشر': 'Figure',

    // Restock
    'اطلب بضاعة بتكفي': 'Order enough for',
    '7 أيام': '7 days',
    '14 يوم': '14 days',
    '30 يوم': '30 days',
    '60 يوم': '60 days',
    'أمر الشراء Excel': 'Purchase order Excel',
    'أمر الشراء PDF': 'Purchase order PDF',
    'لازم تطلب {units} قطعة من {items} صنف، بتكلفة تقريباً {cost}': 'Order {units} units of {items} items, costing about {cost}',
    'لازم تطلب {units} قطعة من {items} صنف': 'Order {units} units of {items} items',
    'بحث في النواقص': 'Search low stock',
    'ابحث بالاسم أو الكود أو الفرع': 'Search by name, code or branch',
    'كشف النواقص': 'Low stock list',
    'كشف النواقص Excel': 'Low stock list Excel',
    'جدول النواقص': 'Low stock table',
    'الحالة': 'Status',
    'الصنف': 'Item',
    'الفرع': 'Branch',
    'قطعة': 'units',
    'القسم': 'Category',
    'الرصيد': 'In stock',
    'متى بيخلص': 'Runs out',
    'حد الأمان': 'Safety level',
    'اطلب': 'Order',
    'سعر التكلفة': 'Cost price',
    'خلص': 'Out of stock',
    'قرّب يخلص': 'Running low',
    'لا توجد بيانات سحب': 'No sales data',
    'ما في صنف بهذا الاسم بين النواقص.': 'No low-stock item matches this search.',
    'ما في نواقص: كل الأصناف فوق حد الأمان.': 'Nothing to reorder: every item is above its safety level.',

    // Tables
    'الجدول': 'Table',
    'بيانات الجدول': 'Table data',
    'تصدير الجدول Excel': 'Export table Excel',
    'السابق': 'Previous',
    'التالي': 'Next',
    'صفحة {page} من {pages}': 'Page {page} of {pages}',
    'ما في جداول': 'No tables',
    'الجدول فاضي.': 'This table is empty.',
    'ما قدرت أصدّر الملف.': 'The file could not be exported.',

    // Settings: data
    'أقسام الإعدادات': 'Settings sections',
    'مصدر البيانات': 'Data source',
    'الذكاء الاصطناعي': 'AI',
    'اسم الشركة والشعار': 'Name and logo',
    'اختصارات الكيبورد': 'Keyboard shortcuts',
    'الترخيص': 'Licence',
    'أهلاً! خلّينا نربط بياناتك': 'Welcome! Let’s connect your data',
    'اختار ملف Excel فيه مبيعاتك، أو قاعدة بيانات برنامج الكاشير. ما عندك ملف جاهز؟ احفظ الملف النموذجي وعبّيه، أو جرّب بيانات محل نموذجية.': 'Choose an Excel file with your sales, or the database of your cash-register program. No file ready? Save the template and fill it in, or try a sample shop.',
    'شو لازم يكون بالملف؟': 'What should the file have?',
    'ورقة للمبيعات، كل سطر بيعة: التاريخ، واسم الصنف، والكمية، والسعر أو المبلغ. والفرع ورقم الفاتورة إذا موجودين.': 'A sheet of sales, one sale a row: the date, the item, the quantity, and the price or amount. The branch and invoice number if you have them.',
    'ورقة للأصناف إذا بدك تعرف الربح والنواقص: اسم الصنف، وسعر التكلفة، وسعر البيع، والكمية الموجودة.': 'A sheet of items, to see profit and restocking: the item, its cost, its price and the quantity in stock.',
    'أسماء الأعمدة بأي لغة. البرنامج بيعرفها لحاله، وبتقدر تصلّحها بعد الربط.': 'Column names in any language. The program recognises them, and you can correct them after linking.',
    'أغلب برامج الكاشير بتصدّر تقرير المبيعات Excel أو CSV من صفحة التقارير.': 'Most cash-register programs export a sales report as Excel or CSV from their reports page.',
    'احفظ الملف النموذجي': 'Save the template',
    'ما قدرت أحفظ الملف.': 'The file could not be saved.',
    'المصدر الحالي': 'Connected to',
    'نوع المصدر': 'Source type',
    'ملف Excel': 'Excel file',
    'ملف CSV': 'CSV file',
    'ملف SQLite': 'SQLite file',
    'سيرفر بيانات': 'Database server',
    'الملف': 'File',
    'اختيار ملف': 'Choose file',
    'إعدادات جاهزة': 'Presets',
    'SQL Server على هذا الجهاز': 'SQL Server on this computer',
    'SQL Server على الشبكة': 'SQL Server on the network',
    'لبرامج المحاسبة اللي على نفس الجهاز. اترك اسم المستخدم وكلمة المرور فاضيين.': 'For accounting software on this computer. Leave the user name and password empty.',
    'حط عنوان جهاز المحاسبة بدل 192.168.1.100، وتأكد إنه TCP/IP شغال والمنفذ 1433 مفتوح.': 'Replace 192.168.1.100 with the address of the accounting computer. TCP/IP must be on and port 1433 open.',
    'المنفذ المعتاد 5432. تأكد من العنوان واسم قاعدة البيانات.': 'The usual port is 5432. Check the address and the database name.',
    'المنفذ المعتاد 3306. تأكد من العنوان واسم قاعدة البيانات.': 'The usual port is 3306. Check the address and the database name.',
    'نوع السيرفر': 'Server type',
    'المنفذ': 'Port',
    'عنوان السيرفر': 'Server address',
    'اسم قاعدة البيانات': 'Database name',
    'اسم المستخدم': 'User name',
    'كلمة المرور': 'Password',
    'مع حساب Windows اترك اسم المستخدم وكلمة المرور فاضيين.': 'With a Windows account, leave the user name and password empty.',
    'ربط البيانات': 'Connect data',
    'فحص الاتصال': 'Test connection',
    'بفحص الاتصال...': 'Testing the connection...',
    'تجربة بيانات نموذجية': 'Try sample data',
    'اختر الملف أول.': 'Choose a file first.',
    'اكتب اسم قاعدة البيانات أول.': 'Type the database name first.',
    'ما قدرت أربط هذا المصدر.': 'This source could not be connected.',
    'بقرأ بياناتك...': 'Reading your data...',
    'بقرأ بياناتك من جديد...': 'Reading your data again...',
    'إلغاء القراءة': 'Stop reading',
    'ملف كبير: انقرأ {done}% ({rows} سطر).': 'Large file: {done}% read ({rows} rows).',
    'باقي أقل من دقيقة.': 'Less than a minute left.',
    'باقي حوالي دقيقتين.': 'About 2 minutes left.',
    'باقي حوالي {n} دقائق.': 'About {n} minutes left.',
    'الذكاء الاصطناعي بيتعرّف على الجداول. ممكن ياخذ دقيقة.': 'The AI is getting to know the tables. This may take a minute.',
    'بفتح البيانات النموذجية...': 'Opening the sample data...',
    'البيانات النموذجية جاهزة.': 'The sample data is ready.',
    'ما قدرت أفتح البيانات النموذجية.': 'The sample data could not be opened.',
    'كيف فهم البرنامج بياناتك؟': 'How did the app read your data?',
    'هاي الأعمدة زي ما هي عندك، وجنبها معناها عند البرنامج. إذا في إشي غلط غيّره واحفظ.': 'Your columns, each next to what the app takes it for. Change any that is wrong, then save.',
    '{kind}، عدد السطور {n}': '{kind}, {n} rows',
    'حفظ معاني الأعمدة': 'Save column meanings',
    'انحفظت معاني الأعمدة وانقرأت البيانات من جديد.': 'Column meanings saved and the data was read again.',
    'ما قدرت أحفظ معاني الأعمدة.': 'The column meanings could not be saved.',

    // Settings: the rest
    'الذكاء الاصطناعي بيشتغل على جهازك بدون إنترنت، وبياناتك ما بتطلع منه.': 'The AI runs on your computer without the internet, and your data never leaves it.',
    'فحص السرعة': 'Test speed',
    'ما قدرت أفحص الذكاء الاصطناعي.': 'The AI could not be tested.',
    'الاسم والشعار بيظهروا بالقائمة الجانبية وتقارير PDF والرسوم المحفوظة.': 'The name and logo appear in the side menu, PDF reports and saved charts.',
    'اسم الشركة أو المحل': 'Company or shop name',
    'مثل: شركة الأفق للتجارة': 'Such as: Horizon Trading Co.',
    'سطر تحت الاسم': 'Line under the name',
    'النص على الصور المحفوظة': 'Text on saved images',
    'إذا فاضي بينكتب اسم الشركة': 'If empty, the company name is used',
    'اختيار شعار': 'Choose logo',
    'في شعار محفوظ': 'A logo is saved',
    'ما في شعار محفوظ': 'No logo saved',
    'الشعار الجديد: {name}. اضغط حفظ.': 'New logo: {name}. Press save.',
    'حفظ الاسم والشعار': 'Save name and logo',
    'ما قدرت أحفظ الاسم والشعار.': 'The name and logo could not be saved.',
    'رجوع للأصل': 'Restore original',
    'رجع الاسم والشعار الأصلي.': 'Original name and logo restored.',
    'تشغيل اختصارات الكيبورد': 'Use keyboard shortcuts',
    'كتابة سؤال': 'Type a question',
    'فتح الرسوم البيانية': 'Open charts',
    'فتح النواقص': 'Open restock',
    'فتح الإعدادات': 'Open settings',
    'تغيير': 'Change',
    'اضغط الأزرار الجديدة، أو Esc للإلغاء': 'Press the new keys, or Esc to cancel',
    'هذا الاختصار مستخدم لإشي ثاني. اختر أزرار ثانية.': 'This shortcut is already in use. Choose other keys.',
    'رجوع للاختصارات الأصلية': 'Restore original shortcuts',
    'رجعت الاختصارات الأصلية.': 'Original shortcuts restored.',
    'رقم هذا الجهاز:': 'This computer’s number:',
    'رقم هذا الجهاز: {id}': 'This computer’s number: {id}',
    'نسخ رقم الجهاز': 'Copy number',
    'انتسخ رقم الجهاز.': 'Number copied.',
    'اسم العميل': 'Customer name',
    'مفتاح التفعيل': 'Licence key',
    'تفعيل الترخيص': 'Activate licence',
    'المفتاح مش صحيح.': 'This key is not valid.',

    // Dialogs and notices
    'إشعارات البرنامج': 'Notifications',
    'تأكيد': 'Confirm',
    'إلغاء': 'Cancel',
    'فحص من جديد': 'Check again',
    'كل الملاحظات': 'Findings',
    'خطيرة': 'Critical',
    'تحذير': 'Warnings',
    'فلوس واقفة ببضاعة ما بتنباع': 'Money held in goods that do not sell',
    'النوع': 'Type',
    'البند': 'Item',
    'التفاصيل': 'Details',
    'تحليل': 'Analysis',
    'تنبيه': 'Notice',
    'شوف التحليل': 'See analysis',
    'ما في ملاحظات: ما لقينا تسعير خاسر ولا بضاعة واقفة.': 'No findings: nothing is priced at a loss and no goods are stuck.',
    'بجهّز التقرير...': 'Preparing the report...',
    'لما يكون مقفول، الموظف ما بيشوف التكلفة ولا الأرباح ولا الرواتب بأي شاشة.': 'While locked, staff cannot see costs, profits or salaries on any screen.',
    'رمز المدير': 'Manager PIN',
    'رمز المدير (من 4 إلى 8 أرقام)': 'Manager PIN (4 to 8 digits)',
    'حفظ الرمز': 'Save PIN',
    'فتح القفل': 'Unlock',
    'قفل الآن': 'Lock now',
    'إلغاء القفل نهائياً': 'Remove lock',
    'اكتب رمز المدير أول.': 'Type the manager PIN first.',
    'الرمز مش صحيح.': 'This PIN is not correct.'
  };

  const ARABIC = /[؀-ۿ]/;
  const texts = [];  // [node, attribute or null, Arabic]

  function t(arabic, values) {
    let text = I18N.lang === 'en' ? ENGLISH[arabic] ?? arabic : arabic;
    for (const [name, value] of Object.entries(values || {})) text = text.replaceAll(`{${name}}`, value);
    return text;
  }

  // The fixed texts of the page, remembered once in Arabic
  function collect(root) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      if (ARABIC.test(node.data) && !node.parentElement.closest('script, [translate="no"]')) texts.push([node, null, node.data.trim().replace(/\s+/g, ' ')]);
    }
    root.querySelectorAll('[title], [aria-label], [placeholder]').forEach(el => {
      for (const name of ['title', 'aria-label', 'placeholder']) {
        const value = el.getAttribute(name);
        if (value && ARABIC.test(value)) texts.push([el, name, value]);
      }
    });
  }

  function set(lang) {
    I18N.lang = lang === 'en' ? 'en' : 'ar';
    document.documentElement.lang = I18N.lang;
    document.documentElement.dir = I18N.lang === 'en' ? 'ltr' : 'rtl';
    try { localStorage.setItem('store_ai_lang', I18N.lang); } catch (_) {}
    texts.forEach(([node, attribute, arabic]) => {
      if (attribute) node.setAttribute(attribute, t(arabic));
      else node.data = t(arabic);
    });
    document.querySelectorAll('.lang-btn').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.lang === I18N.lang)));
  }

  const I18N = window.I18N = { lang: 'ar', t, set };
  collect(document.body);
  set(document.documentElement.lang);
})();
