"""Databases of companies that are not shops, several linked tables each, with right answers computed by pandas."""
import random

import pandas as pd

ARABIC = ["أحمد علي", "سارة حسن", "محمد عودة", "ليلى ناصر", "خالد سالم", "رنا عيسى", "يوسف بدر", "هبة كمال", "عمر زيدان", "دينا فارس", "طارق حمدان", "منى صالح"]


def _pick(rnd, frame, key="id"):
    return frame[key].iloc[rnd.randrange(len(frame))]


def _clinic_db():
    """English names, lookup tables for everything."""
    rnd = random.Random(21)
    spec = pd.DataFrame({"id": [1, 2, 3], "name": ["Cardiology", "Dental", "Pediatrics"]})
    doctors = pd.DataFrame({"id": range(1, 7), "full_name": ["Dr. Omar Haddad", "Dr. Lina Saleh", "Dr. Sami Nasser", "Dr. Rana Aziz", "Dr. Fadi Khoury", "Dr. Huda Qasem"], "specialty_id": [1, 1, 2, 2, 3, 3]})
    patients = pd.DataFrame({"id": range(1, 61), "full_name": [f"{a} {i}" for i, a in zip(range(1, 61), ARABIC * 5)], "gender": [rnd.choice(["Male", "Female"]) for _ in range(60)],
                             "city": [rnd.choice(["Amman", "Irbid", "Zarqa"]) for _ in range(60)], "birth_date": [f"{rnd.randint(1950, 2020)}-{rnd.randint(1, 12):02d}-11" for _ in range(60)]})
    status = pd.DataFrame({"id": [1, 2, 3], "name": ["Completed", "Cancelled", "No show"]})
    visits = pd.DataFrame([(i, int(_pick(rnd, patients)), int(_pick(rnd, doctors)), f"2026-{rnd.randint(1, 6):02d}-{rnd.randint(1, 28):02d}", rnd.choice([1, 1, 1, 2, 3]), rnd.choice([15, 20, 30, 45])) for i in range(1, 501)],
                          columns=["id", "patient_id", "doctor_id", "appointment_date", "status_id", "fee"])
    tables = {"specialties": spec, "doctors": doctors, "patients": patients, "appointment_status": status, "appointments": visits}
    v = visits.merge(doctors.rename(columns={"id": "doctor_id", "full_name": "doctor"}), on="doctor_id").merge(spec.rename(columns={"id": "specialty_id", "name": "specialty"}), on="specialty_id")
    v = v.merge(patients.rename(columns={"id": "patient_id", "full_name": "patient"}), on="patient_id").merge(status.rename(columns={"id": "status_id", "name": "status"}), on="status_id")
    month = v["appointment_date"].str[:7]
    return tables, [
        ("كم مريض عندي؟", 60),
        ("كم طبيب عندي؟", 6),
        ("كم موعد عندي؟", 500),
        ("مجموع الرسوم لكل طبيب", v.groupby("doctor")["fee"].sum().to_dict()),
        ("عدد المواعيد حسب الحالة", v["status"].value_counts().to_dict()),
        ("كم موعد ملغي؟", int((v["status"] == "Cancelled").sum())),
        ("مين أكثر طبيب عليه مواعيد؟", v["doctor"].value_counts().idxmax()),
        ("كم موعد كان بشهر 3؟", int((month == "2026-03").sum())),
        ("كم مريض من إربد؟", int((patients["city"] == "Irbid").sum())),
        ("كم عدد المرضى الإناث؟", int((patients["gender"] == "Female").sum())),
        ("عدد المواعيد لكل تخصص", v["specialty"].value_counts().to_dict()),
        ("مجموع الرسوم حسب الشهر", v.groupby(month)["fee"].sum().to_dict()),
    ]


def _hr_db():
    """Arabic names, the program writes numbers instead of words."""
    rnd = random.Random(22)
    deps = pd.DataFrame({"رقم_القسم": [1, 2, 3, 4], "اسم_القسم": ["المحاسبة", "الإنتاج", "الصيانة", "الموارد البشرية"]})
    people = pd.DataFrame([(i, f"{ARABIC[i % 12]} {i}", rnd.randint(1, 4), rnd.choice([350, 480, 600, 850, 1200]), f"{rnd.randint(2015, 2025)}-{rnd.randint(1, 12):02d}-05", rnd.choice(["ذكر", "أنثى"])) for i in range(1, 81)],
                          columns=["رقم_الموظف", "اسم_الموظف", "رقم_القسم", "الراتب_الاساسي", "تاريخ_التعيين", "الجنس"])
    leaves = pd.DataFrame([(i, rnd.randint(1, 80), rnd.choice(["سنوية", "مرضية", "بدون راتب"]), f"2026-{rnd.randint(1, 6):02d}-{rnd.randint(1, 28):02d}", rnd.randint(1, 10)) for i in range(1, 201)],
                          columns=["رقم_الاجازة", "رقم_الموظف", "نوع_الاجازة", "تاريخ_البداية", "عدد_الايام"])
    days = pd.DataFrame([(i, rnd.randint(1, 80), f"2026-{rnd.randint(5, 6):02d}-{rnd.randint(1, 28):02d}", rnd.choice([0, 0, 0, 10, 25, 60])) for i in range(1, 1201)], columns=["رقم_الحركة", "رقم_الموظف", "تاريخ_الدوام", "دقائق_التأخير"])
    p = people.merge(deps, on="رقم_القسم")
    lv, d = leaves.merge(p, on="رقم_الموظف"), days.merge(p, on="رقم_الموظف")
    return {"الاقسام": deps, "الموظفين": people, "الاجازات": leaves, "الدوام": days}, [
        ("كم موظف عندي؟", 80),
        ("كم موظف بقسم الإنتاج؟", int((p["اسم_القسم"] == "الإنتاج").sum())),
        ("متوسط الراتب لكل قسم", p.groupby("اسم_القسم")["الراتب_الاساسي"].mean().round(2).to_dict()),
        ("مجموع رواتب الصيانة", int(p[p["اسم_القسم"] == "الصيانة"]["الراتب_الاساسي"].sum())),
        ("كم إجازة مرضية بشهر 4؟", int(((lv["نوع_الاجازة"] == "مرضية") & lv["تاريخ_البداية"].str.startswith("2026-04")).sum())),
        ("مجموع أيام الإجازات حسب نوع الإجازة", lv.groupby("نوع_الاجازة")["عدد_الايام"].sum().to_dict()),
        ("مين أكثر موظف أخذ إجازات؟", None),
        ("مجموع دقائق التأخير لكل قسم", d.groupby("اسم_القسم")["دقائق_التأخير"].sum().to_dict()),
        ("كم موظفة عندي؟", int((p["الجنس"] == "أنثى").sum())),
        ("مين أعلى راتب بقسم المحاسبة؟", int(p[p["اسم_القسم"] == "المحاسبة"]["الراتب_الاساسي"].max())),
        ("كم موظف راتبه أقل من 500؟", int((p["الراتب_الاساسي"] < 500).sum())),
        ("عدد الإجازات حسب القسم", lv["اسم_القسم"].value_counts().to_dict()),
    ]


def _projects_db():
    """Construction company, abbreviated names without declared links."""
    rnd = random.Random(23)
    cust = pd.DataFrame({"ClientID": [1, 2, 3, 4], "ClientName": ["وزارة الأشغال", "شركة النور", "بلدية الزرقاء", "مجموعة الخليج"]})
    eng = pd.DataFrame({"EngID": [1, 2, 3], "EngName": ["م. سعيد", "م. نادر", "م. ريم"]})
    proj = pd.DataFrame([(i, f"مشروع {n}", rnd.randint(1, 4), rnd.randint(1, 3), rnd.choice([50000, 120000, 300000, 75000]), rnd.choice(["قيد التنفيذ", "منتهي", "متوقف"]), f"2025-{i:02d}-01", f"2026-{i:02d}-15")
                         for i, n in enumerate(["الجسر", "المدرسة", "المستشفى", "الطريق", "المول", "الحديقة", "المسبح", "البرج", "المصنع", "النفق", "الملعب", "المسجد"], 1)],
                        columns=["ProjID", "ProjName", "ClientID", "EngID", "Budget", "Status", "StartDate", "EndDate"])
    exp = pd.DataFrame([(i, rnd.randint(1, 12), rnd.choice(["مواد", "عمالة", "نقل", "معدات"]), f"2026-{rnd.randint(1, 6):02d}-{rnd.randint(1, 28):02d}", rnd.randint(100, 5000)) for i in range(1, 401)], columns=["ExpID", "ProjID", "ExpType", "ExpDate", "Amount"])
    p = proj.merge(cust, on="ClientID").merge(eng, on="EngID")
    e = exp.merge(p, on="ProjID")
    return {"Clients": cust, "Engineers": eng, "Projects": proj, "ProjExpenses": exp}, [
        ("كم مشروع عندي؟", 12),
        ("كم مشروع قيد التنفيذ؟", int((proj["Status"] == "قيد التنفيذ").sum())),
        ("مجموع الميزانيات", int(proj["Budget"].sum())),
        ("مجموع المصاريف لكل مشروع", e.groupby("ProjName")["Amount"].sum().to_dict()),
        ("كم صرفنا على مشروع الجسر؟", int(e[e["ProjName"] == "مشروع الجسر"]["Amount"].sum())),
        ("كم صرفنا على المواد بشهر 2؟", int(e[(e["ExpType"] == "مواد") & e["ExpDate"].str.startswith("2026-02")]["Amount"].sum())),
        ("كم مشروع لكل مهندس؟", p["EngName"].value_counts().to_dict()),
        ("شو المشاريع المتوقفة؟", None),
        ("مجموع ميزانية مشاريع بلدية الزرقاء", int(p[p["ClientName"] == "بلدية الزرقاء"]["Budget"].sum())),
        ("مين أكثر مهندس عنده مشاريع؟", None),
        ("أكبر ميزانية", int(proj["Budget"].max())),
    ]


def _gym_db():
    rnd = random.Random(24)
    plans = pd.DataFrame({"plan_id": [1, 2, 3], "plan_name": ["شهري", "ثلاثة أشهر", "سنوي"], "price": [25, 65, 220]})
    trainers = pd.DataFrame({"trainer_id": [1, 2, 3], "trainer_name": ["كابتن زيد", "كابتن مها", "كابتن رامي"]})
    members = pd.DataFrame([(i, f"{ARABIC[i % 12]} {i}", rnd.choice(["07900", "07800"]) + str(10000 + i), rnd.randint(1, 3), rnd.randint(1, 3), f"2026-{rnd.randint(1, 6):02d}-{rnd.randint(1, 28):02d}", rnd.choice(["active", "active", "expired"]), rnd.randint(16, 60)) for i in range(1, 151)],
                           columns=["member_id", "member_name", "phone", "plan_id", "trainer_id", "join_date", "status", "age"])
    pays = pd.DataFrame([(i, rnd.randint(1, 150), f"2026-{rnd.randint(1, 6):02d}-{rnd.randint(1, 28):02d}", rnd.choice([25, 65, 220]), rnd.choice(["cash", "card"])) for i in range(1, 301)], columns=["payment_id", "member_id", "payment_date", "amount", "method"])
    m = members.merge(plans, on="plan_id").merge(trainers, on="trainer_id")
    return {"plans": plans, "trainers": trainers, "members": members, "payments": pays}, [
        ("كم مشترك عندي؟", 150),
        ("كم مشترك فعال؟", int((m["status"] == "active").sum())),
        ("عدد المشتركين لكل مدرب", m["trainer_name"].value_counts().to_dict()),
        ("كم مشترك بالاشتراك السنوي؟", int((m["plan_name"] == "سنوي").sum())),
        ("متوسط أعمار المشتركين", round(m["age"].mean(), 2)),
        ("مجموع الدفعات بشهر 5", int(pays[pays["payment_date"].str.startswith("2026-05")]["amount"].sum())),
        ("مجموع الدفعات حسب طريقة الدفع", pays.groupby("method")["amount"].sum().to_dict()),
        ("كم مشترك جديد سجل بشهر 6؟", int(m["join_date"].str.startswith("2026-06").sum())),
        ("كم مشترك عمره أكبر من 40؟", int((m["age"] > 40).sum())),
    ]


DATABASES = {"clinic": _clinic_db(), "hr": _hr_db(), "projects": _projects_db(), "gym": _gym_db()}
