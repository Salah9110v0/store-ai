"""Column names, report titles and card labels of the Arabic engines, in English. They are replaced as whole texts, the longest first."""

LABELS = {
    # the log of a web shop
    "المشاهدات": "views", "الإضافات للسلة": "added to cart", "الحذف من السلة": "removed from cart", "مرات الشراء": "purchases", "النقرات": "clicks", "المفضلة": "favourites", "مرات البحث": "searches", "نشاط الأصناف": "item activity",
    # columns
    "اسم التصنيف": "category name", "التصنيف الفرعي": "subcategory", "القسم الرئيسي": "main department", "القسم / التصنيف": "department / category", "النوع / الفئة": "type / group", "الفرع / الموقع": "branch",
    "اسم الموديل / الصنف": "item name", "اسم الصنف / الموديل": "item name", "اسم اللعبة / العنصر": "name", "كود القطعة": "item code", "كود الصنف": "item code", "رمز القطعة": "item code",
    "رقم الطلب": "order number", "رقم المعرف": "ID", "رقم المتجر / الفرع": "branch number", "الكمية المطلوبة": "quantity ordered", "المبلغ الإجمالي": "total amount", "المجموع": "total", "سعر الوحدة": "unit price",
    "تاريخ ووقت البيع": "sale date and time", "تاريخ الإصدار": "release date", "متوسط السعر": "average price", "أدنى سعر": "lowest price", "أعلى سعر": "highest price", "متوسط الفاتورة": "average invoice",
    "متوسط العملية": "average sale", "متوسط قيمة العملية": "average sale", "عدد العمليات": "number of sales", "عدد الحركات والعمليات": "number of sales", "هامش الربح للقطعة": "profit per unit", "الكمية المتوفرة": "quantity in stock",
    "التقييمات الإيجابية": "positive ratings", "التقييمات السلبية": "negative ratings", "الوسيط لوقت اللعب": "median play time", "متوسط وقت اللعب (ساعات)": "average play time (hours)", "المنصات المدعومة": "platforms",
    "عدد المالكين": "number of owners", "عدد الزوار اليومي": "visitors per day", "مساحة المتجر": "store area", "مبيعات المتجر ($)": "store sales ($)", "البضائع المتوفرة": "goods in stock",
    "متوسط القطع المباعة يومياً": "average units sold per day", "متوسط القطع المباعة شهرياً": "average units sold per month", "متوسط عدد الفواتير يومياً": "average invoices per day",
    "متوسط عدد الفواتير شهرياً": "average invoices per month",
    # cards
    "إجمالي الكمية / المخزون": "total quantity", "إجمالي الكمية": "total quantity", "إجمالي المخزون": "total stock", "إجمالي رصيد المخزون": "total stock", "إجمالي القطع المباعة": "total units sold", "إجمالي الإيرادات": "total revenue",
    "إجمالي إيرادات الفروع": "total revenue of the branches", "إجمالي الأصناف المشمولة": "number of items", "إجمالي الفواتير": "number of invoices", "إجمالي القيمة": "total value", "إجمالي المبيعات المحصلة": "total sales",
    "إجمالي مبيعات الأقسام": "total sales of the departments", "إجمالي مبيعات القائمة": "total sales shown", "إجمالي مبيعات قائمة الصدارة": "total sales shown", "إيرادات القائمة": "sales shown", "إيرادات قائمة الصدارة": "sales shown",
    "عدد الأصناف المعروضة": "items shown", "عدد الأصناف المحللة": "items checked", "عدد الأقسام النشطة": "number of departments", "عدد السجلات المسترجعة": "records found", "عدد السجلات": "number of records",
    "عدد الفواتير المنفذة": "number of invoices", "الأقسام والتصنيفات": "departments and categories", "السعر والتوفر": "price and availability", "الصنف الأبرز": "first item", "الصنف الأعلى هامش ربح": "item with the highest margin",
    "القطع المباعة منه": "units sold of it", "إجمالي مبيعاته": "its total sales", "مبيعاته قبل ما يوقف": "its sales before it stopped", "الصنف الأكثر مبيعاً في المتجر": "best selling item", "الصنف الأكثر مبيعاً": "best selling item", "الصنف الأول": "first item", "الفرع الأعلى إيراداً": "branch with the highest sales", "أعلى فرع إيراداً": "branch with the highest sales",
    "الفرع الأول": "first branch", "القسم الأكثر مبيعاً وإيراداً": "department with the highest sales", "القسم الأول": "first department", "سعر الصنف الأول في القائمة": "price of the first item", "سعر الصنف الأول": "price of the first item",
    "مبيعات الصنف الأول": "sales of the first item", "طريقة الدفع الأكثر استخداماً": "most used payment method", "أعلى هامش ربح محقق": "highest profit margin", "متوسط هامش الربح للقائمة": "average profit margin",
    "متوسط سعر الصنف العام": "average item price", "نطاق التحليل": "covers", "نطاق العرض": "shows", "المنتجات المحددة": "chosen items", "الفرق بين": "difference between", "وفق تصنيف القيمة": "by value",
    "لا توجد مبيعات مسجلة": "no recorded sales", "غير محدد": "not set", "متوفر": "available",
    # titles
    "استعلام تحليلي مباشر من مركز البيانات": "Answer from the data", "تقرير استعلام مباشر من مركز البيانات": "Answer from the data", "استعلام كتبه النموذج - راجعه": "Query written by the AI, please check it",
    "جواب من النموذج - راجعه": "Answer by the AI, please check it", "مبني على أرقام محلك": "based on your numbers", "تقرير الأداء المالي والمبيعات والطلبيات": "Sales report",
    "تقرير الأصناف والمنتجات الأكثر مبيعاً وطلباً (Best Sellers)": "Best sellers", "تقرير الأيام الأكثر تحقيقاً للمبيعات والإيرادات": "Best days for sales", "تقرير الترتيب السعري للأصناف والمنتجات": "Items by price",
    "تقرير الجرد والتوفر الشامل للمخزون والأسعار": "Full stock list", "تقرير تحليل متوسط الأسعار وتوزيع المخزون بحسب الأقسام والتصنيفات": "Average prices and stock by department and category",
    "تقرير تحليل هوامش الربحية وصافي الأرباح السلعية": "Profit margins", "تقرير تحليل وسائل الدفع والمتحصلات المالية للفواتير": "Payment methods", "تقرير مبيعات وأرباح الأقسام الرئيسية والفرعية": "Sales by department",
    "تقرير توفر ومخزون": "Stock of", "مقارنة تحليلية لأداء الكيانات المحددة.": "Comparison of what you asked about.", "الفواتير الملغية": "cancelled invoices", "البيع أونلاين": "online sales", "الدفع المؤجل": "deferred payment",
    "الديون والذمم": "debts", "الموظفين والبائعين": "employees and sellers", "طرق الدفع": "payment methods", "الفترة السابقة": "the period before",
}
# a number and what it counts
UNITS = {"أصناف": "items", "أقسام": "departments", "تصنيفاً": "categories", "نتيجة": "results", "بنود": "items", "بند": "items", "حركة بيع": "sales", "حركة": "sales", "فاتورة": "invoices", "مرات": "times", "صنف": "items", "فروع": "branches"}
