"""Data of companies that are not shops, with questions whose right answers are computed here."""
import random
import sqlite3

import pandas as pd


def _hr():
    rnd = random.Random(3)
    depts = ["المحاسبة", "الصيانة", "تكنولوجيا المعلومات", "المبيعات"]
    names = ["أحمد", "سارة", "محمد", "ليلى", "خالد", "رنا", "يوسف", "هبة", "عمر", "دينا"]
    last = ["الخطيب", "العلي", "حداد", "النجار", "الزعبي", "قاسم"]
    rows = [(i, f"{names[i % 10]} {last[i % 6]}", depts[rnd.randrange(4)], rnd.choice([420, 550, 700, 900, 1300]), f"{rnd.randint(2016, 2025)}-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}",
             rnd.choice(["عمان", "إربد", "الزرقاء"]), rnd.randint(0, 21)) for i in range(1, 91)]
    return pd.DataFrame(rows, columns=["رقم الموظف", "اسم الموظف", "القسم", "الراتب", "تاريخ التعيين", "المدينة", "أيام الإجازة"])


HR = _hr()


def _clinic():
    rnd, rows = random.Random(4), []
    doctors, kinds = ["د. سامر", "د. لينا", "د. باسم"], ["كشف", "مراجعة", "أشعة", "تحليل"]
    for i in range(400):
        kind = rnd.choice(kinds)
        rows.append((i + 1, f"2026-{rnd.randint(1, 6):02d}-{rnd.randint(1, 28):02d}", f"مريض {rnd.randint(1, 120)}", rnd.choice(doctors), kind, {"كشف": 20, "مراجعة": 10, "أشعة": 35, "تحليل": 15}[kind], rnd.choice(["تم", "تم", "تم", "لم يحضر"])))
    return pd.DataFrame(rows, columns=["رقم الموعد", "تاريخ الموعد", "اسم المريض", "الطبيب", "نوع الزيارة", "الرسوم", "الحالة"])


CLINIC = _clinic()


def _school():
    rnd = random.Random(5)
    rows = [(f"طالب {i}", rnd.choice(["الصف السابع", "الصف الثامن", "الصف التاسع"]), rnd.choice(["ذكر", "أنثى"]), s, rnd.randint(35, 100)) for i in range(1, 101) for s in ("رياضيات", "علوم", "لغة عربية")]
    return pd.DataFrame(rows, columns=["اسم الطالب", "الصف", "الجنس", "المادة", "العلامة"])


SCHOOL = _school()


def _shipments():
    rnd, rows = random.Random(6), []
    for i in range(300):
        rows.append((f"SH-{1000 + i}", f"2026-{rnd.randint(1, 6):02d}-{rnd.randint(1, 28):02d}", rnd.choice(["Amman", "Irbid", "Aqaba", "Zarqa"]), rnd.choice(["Ali", "Samer", "Nour"]),
                     round(rnd.uniform(1, 80), 1), rnd.choice([3, 5, 8, 12]), rnd.choice(["Delivered", "Delivered", "Late", "Returned"])))
    return pd.DataFrame(rows, columns=["Shipment ID", "Ship Date", "Destination", "Driver", "Weight (kg)", "Shipping Fee", "Delivery Status"])


SHIPMENTS = _shipments()


def _rent():
    rnd = random.Random(7)
    rows = [(f"شقة {i}", rnd.choice(["الجبيهة", "خلدا", "طبربور"]), rnd.randint(1, 4), rnd.choice([60, 90, 120, 150]), rnd.choice([180, 250, 320, 450]), rnd.choice(["مؤجرة", "مؤجرة", "فارغة"]), f"2026-{rnd.randint(1, 12):02d}-01") for i in range(1, 61)]
    return pd.DataFrame(rows, columns=["العقار", "المنطقة", "عدد الغرف", "المساحة", "الإيجار الشهري", "الحالة", "تاريخ انتهاء العقد"])


RENT = _rent()


def _expenses():
    rnd = random.Random(8)
    rows = [(f"2026-{rnd.randint(1, 6):02d}-{rnd.randint(1, 28):02d}", rnd.choice(["رواتب", "كهرباء", "إيجار", "صيانة", "قرطاسية"]), rnd.randint(10, 900), rnd.choice(["نقدي", "تحويل بنكي"]), rnd.choice(["مشروع الجسر", "مشروع المدرسة", "الإدارة"])) for _ in range(250)]
    return pd.DataFrame(rows, columns=["التاريخ", "بند المصروف", "المبلغ", "طريقة الدفع", "المشروع"])


EXPENSES = _expenses()
_day = lambda f, c: f[c].str.slice(0, 7)  # noqa: E731

COMPANIES = {
    "hr": (HR, "الموظفين", [
        ("كم موظف عندي؟", 90),
        ("كم عدد الموظفين بقسم الصيانة؟", int((HR["القسم"] == "الصيانة").sum())),
        ("كم مجموع الرواتب؟", int(HR["الراتب"].sum())),
        ("شو متوسط الراتب؟", round(HR["الراتب"].mean(), 2)),
        ("متوسط الراتب حسب القسم", HR.groupby("القسم")["الراتب"].mean().round(2).to_dict()),
        ("مجموع رواتب قسم المحاسبة", int(HR[HR["القسم"] == "المحاسبة"]["الراتب"].sum())),
        ("كم موظف بكل مدينة؟", HR["المدينة"].value_counts().to_dict()),
        ("كم موظف راتبه أكثر من 800؟", int((HR["الراتب"] > 800).sum())),
        ("كم موظف تعين سنة 2024؟", int(HR["تاريخ التعيين"].str.startswith("2024").sum())),
        ("أي قسم فيه أكثر موظفين؟", HR["القسم"].value_counts().idxmax()),
        ("مين أقدم موظف؟", HR.sort_values("تاريخ التعيين")["اسم الموظف"].iloc[0]),
        ("كم مجموع أيام الإجازة لموظفين إربد؟", int(HR[HR["المدينة"] == "إربد"]["أيام الإجازة"].sum())),
    ]),
    "clinic": (CLINIC, "المواعيد", [
        ("كم موعد عندي؟", 400),
        ("كم موعد كان بشهر 3؟", int((_day(CLINIC, "تاريخ الموعد") == "2026-03").sum())),
        ("مجموع الرسوم", int(CLINIC["الرسوم"].sum())),
        ("مجموع الرسوم لكل طبيب", CLINIC.groupby("الطبيب")["الرسوم"].sum().to_dict()),
        ("كم مريض ما حضر؟", int((CLINIC["الحالة"] == "لم يحضر").sum())),
        ("عدد المواعيد حسب نوع الزيارة", CLINIC["نوع الزيارة"].value_counts().to_dict()),
        ("مين أكثر طبيب عليه مواعيد؟", CLINIC["الطبيب"].value_counts().idxmax()),
        ("كم مريض مختلف زار العيادة؟", int(CLINIC["اسم المريض"].nunique())),
        ("رسوم د. لينا بشهر 5", int(CLINIC[(CLINIC["الطبيب"] == "د. لينا") & (_day(CLINIC, "تاريخ الموعد") == "2026-05")]["الرسوم"].sum())),
        ("الرسوم حسب الشهر", CLINIC.groupby(_day(CLINIC, "تاريخ الموعد"))["الرسوم"].sum().to_dict()),
    ]),
    "school": (SCHOOL, "العلامات", [
        ("كم طالب عندي؟", 100),
        ("متوسط العلامات حسب المادة", SCHOOL.groupby("المادة")["العلامة"].mean().round(2).to_dict()),
        ("متوسط علامة الرياضيات", round(SCHOOL[SCHOOL["المادة"] == "رياضيات"]["العلامة"].mean(), 2)),
        ("أعلى علامة بالعلوم", int(SCHOOL[SCHOOL["المادة"] == "علوم"]["العلامة"].max())),
        ("كم طالب بالصف الثامن؟", int(SCHOOL[SCHOOL["الصف"] == "الصف الثامن"]["اسم الطالب"].nunique())),
        ("كم علامة أقل من 50؟", int((SCHOOL["العلامة"] < 50).sum())),
        ("متوسط العلامات للإناث", round(SCHOOL[SCHOOL["الجنس"] == "أنثى"]["العلامة"].mean(), 2)),
    ]),
    "shipments": (SHIPMENTS, "Shipments", [
        ("كم شحنة عندي؟", 300),
        ("كم شحنة راحت على العقبة؟", int((SHIPMENTS["Destination"] == "Aqaba").sum())),
        ("كم شحنة متأخرة؟", int((SHIPMENTS["Delivery Status"] == "Late").sum())),
        ("مجموع الوزن لكل سائق", SHIPMENTS.groupby("Driver")["Weight (kg)"].sum().round(2).to_dict()),
        ("مجموع رسوم الشحن بشهر 4", int(SHIPMENTS[_day(SHIPMENTS, "Ship Date") == "2026-04"]["Shipping Fee"].sum())),
        ("متوسط وزن الشحنة", round(SHIPMENTS["Weight (kg)"].mean(), 2)),
        ("مين أكثر سائق وصّل شحنات؟", SHIPMENTS["Driver"].value_counts().idxmax()),
        ("عدد الشحنات حسب الحالة", SHIPMENTS["Delivery Status"].value_counts().to_dict()),
    ]),
    "rent": (RENT, "العقارات", [
        ("كم شقة فارغة؟", int((RENT["الحالة"] == "فارغة").sum())),
        ("كم مجموع الإيجارات الشهرية للشقق المؤجرة؟", int(RENT[RENT["الحالة"] == "مؤجرة"]["الإيجار الشهري"].sum())),
        ("متوسط الإيجار بكل منطقة", RENT.groupby("المنطقة")["الإيجار الشهري"].mean().round(2).to_dict()),
        ("كم شقة بخلدا؟", int((RENT["المنطقة"] == "خلدا").sum())),
        ("كم شقة فيها 3 غرف؟", int((RENT["عدد الغرف"] == 3).sum())),
        ("كم عقد بينتهي بشهر 9؟", int((_day(RENT, "تاريخ انتهاء العقد") == "2026-09").sum())),
        ("أكبر مساحة", int(RENT["المساحة"].max())),
    ]),
    "expenses": (EXPENSES, "المصاريف", [
        ("كم مجموع المصاريف؟", int(EXPENSES["المبلغ"].sum())),
        ("مجموع المصاريف حسب البند", EXPENSES.groupby("بند المصروف")["المبلغ"].sum().to_dict()),
        ("كم صرفنا على الكهرباء؟", int(EXPENSES[EXPENSES["بند المصروف"] == "كهرباء"]["المبلغ"].sum())),
        ("مصاريف مشروع الجسر بشهر 2", int(EXPENSES[(EXPENSES["المشروع"] == "مشروع الجسر") & (_day(EXPENSES, "التاريخ") == "2026-02")]["المبلغ"].sum())),
        ("أكثر بند صرفنا عليه", EXPENSES.groupby("بند المصروف")["المبلغ"].sum().idxmax()),
        ("المصاريف حسب الشهر", EXPENSES.groupby(_day(EXPENSES, "التاريخ"))["المبلغ"].sum().to_dict()),
        ("قارن مصاريف شهر 5 مع شهر 6", {m: int(EXPENSES[_day(EXPENSES, "التاريخ") == f"2026-0{m}"]["المبلغ"].sum()) for m in (5, 6)}),
    ]),
}


def write(name, path):
    frame, sheet, _ = COMPANIES[name]
    if path.endswith(".db"):
        con = sqlite3.connect(path)
        frame.to_sql(sheet, con, index=False)
        con.close()
    else:
        frame.to_excel(path, index=False, sheet_name=sheet)


def is_right(expected, rows) -> bool:
    """rows: list of dicts, as the app returns them."""
    if isinstance(expected, tuple):  # ("rows", 56): a list of that length
        return len(rows) == expected[1]
    cells = [v for r in rows for v in r.values()]

    def near(a, b):
        try:
            return abs(float(str(a).replace(",", "")) - float(b)) <= 0.011 * max(1, abs(float(b)) * 0.01)
        except (TypeError, ValueError):
            return False

    if isinstance(expected, dict):
        return len(rows) <= len(expected) + 1 and all(any((str(k) in " ".join(str(v) for v in r.values()) or isinstance(k, int)) and any(near(v, want) for v in r.values()) for r in rows) for k, want in expected.items())
    if isinstance(expected, str):
        return bool(rows) and str(expected) in " ".join(str(v) for v in rows[0].values())
    return len(rows) == 1 and any(near(v, expected) for v in cells)
