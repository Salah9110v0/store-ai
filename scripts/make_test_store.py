"""
A large made-up supermarket in Jordan, to test Store AI on a database the size of a real chain:
8 branches, about 230 products, 25,000 customers and three years of invoices (about 2 million lines).

It holds what real data holds: a product name used twice, products that stopped selling, new products,
a branch that opened late, Ramadan and Eid, busy weekends, discounts, walk-in customers, and stock that
ran low. Every number comes from a fixed seed, so the same file is made every time.

    python scripts/make_test_store.py D:/data/store.db            (about 2 million lines)
    python scripts/make_test_store.py small.db --scale 0.05       (a quick small one)
"""
import argparse
import datetime as dt
import math
import os
import random
import sqlite3
import time

BRANCHES = [  # name, city, size, opened
    ("الجاردنز", "عمان", 1.4, "2018-03-01"), ("خلدا", "عمان", 1.2, "2019-06-15"), ("الصويفية", "عمان", 1.0, "2020-09-01"),
    ("إربد - شارع الجامعة", "إربد", 1.1, "2017-01-10"), ("الزرقاء الجديدة", "الزرقاء", 0.9, "2021-02-01"),
    ("العقبة", "العقبة", 0.7, "2022-05-20"), ("السلط", "السلط", 0.6, "2021-11-11"), ("مادبا", "مادبا", 0.8, "2025-07-01"),
]
CATEGORIES = {  # category: (products as name and price, brands, summer factor)
    "ألبان وأجبان": ([("حليب طويل الأجل 1 لتر", 0.95), ("حليب طازج 2 لتر", 1.85), ("لبنة 500 غرام", 1.6), ("جبنة بيضاء 500 غرام", 2.4),
                      ("لبن رايب 1 كيلو", 1.1), ("جبنة شرائح 200 غرام", 1.75), ("زبدة 200 غرام", 1.9), ("قشطة 170 غرام", 0.85)],
                     ["المراعي", "نادك", "حمودة", "الصافي", "بيرينيه"], 1.0),
    "خضار وفواكه": ([("بندورة 1 كيلو", 0.6), ("خيار 1 كيلو", 0.55), ("بطاطا 1 كيلو", 0.45), ("بصل 1 كيلو", 0.4), ("موز 1 كيلو", 0.95),
                     ("تفاح أحمر 1 كيلو", 1.25), ("برتقال 1 كيلو", 0.75), ("ليمون 1 كيلو", 0.9), ("بطيخ 1 كيلو", 0.35)],
                    ["محلي", "مستورد"], 1.15),
    "لحوم ودواجن": ([("دجاج كامل 1 كيلو", 2.1), ("صدر دجاج 1 كيلو", 3.6), ("لحمة عجل مفرومة 1 كيلو", 7.5), ("نقانق 400 غرام", 1.9),
                     ("مرتديلا 250 غرام", 1.2), ("بيض 30 حبة", 3.2)], ["الوطنية", "سنابل", "الدواجن العربية"], 0.95),
    "مخبوزات": ([("خبز عربي كيس", 0.35), ("خبز توست", 0.85), ("كعك بالسمسم", 0.5), ("كرواسون 6 حبات", 1.4)], ["مخبز المدينة", "لوزين", "النعيمات"], 1.0),
    "مشروبات": ([("مياه 1.5 لتر", 0.3), ("مياه 6 × 1.5 لتر", 1.5), ("كولا 2.25 لتر", 0.9), ("عصير برتقال 1 لتر", 1.1), ("شاي 100 كيس", 1.95),
                 ("قهوة عربية 250 غرام", 3.5), ("نسكافيه 200 غرام", 5.25), ("مشروب طاقة 250 مل", 0.95)],
                ["أكوا مينيرال", "نستله", "ربيع", "الكبوس", "حيدر", "ليبتون"], 1.35),
    "سناكات وحلويات": ([("شيبس 75 غرام", 0.35), ("شوكولاتة 50 غرام", 0.45), ("بسكويت 12 حبة", 0.85), ("مكسرات مشكلة 250 غرام", 3.25),
                        ("علكة", 0.25), ("كيك صغير", 0.3)], ["ليز", "جالاكسي", "تيفاني", "المحمصة", "كيت كات"], 1.05),
    "معلبات": ([("تونا 160 غرام", 1.05), ("فول مدمس 400 غرام", 0.55), ("حمص حب 400 غرام", 0.5), ("ذرة حلوة 340 غرام", 0.75),
                ("معجون بندورة 135 غرام", 0.35), ("سردين 125 غرام", 0.65)], ["قودي", "الكسيح", "أمريكانا", "هاينز"], 0.9),
    "حبوب وبقوليات": ([("رز بسمتي 5 كيلو", 6.75), ("رز مصري 1 كيلو", 1.1), ("سكر 2 كيلو", 1.3), ("طحين 5 كيلو", 3.25), ("عدس 1 كيلو", 1.35),
                       ("معكرونة 500 غرام", 0.55), ("برغل 1 كيلو", 0.95)], ["أبو كاس", "الضحى", "المطاحن الحديثة", "بريتي"], 0.85),
    "زيوت وسمن": ([("زيت دوار الشمس 1.8 لتر", 2.4), ("زيت زيتون 1 لتر", 6.5), ("سمن نباتي 1 كيلو", 2.2), ("زيت ذرة 1.5 لتر", 2.15)],
                  ["عافية", "كريستال", "الأصيل", "زيت الشمال"], 0.9),
    "منظفات": ([("مسحوق غسيل 3 كيلو", 4.75), ("سائل جلي 1 لتر", 1.15), ("كلور 2 لتر", 0.95), ("معطر أرضيات 1 لتر", 1.1), ("محارم 10 علب", 2.5)],
               ["تايد", "فيري", "كلوركس", "فاين", "برسيل"], 1.0),
    "عناية شخصية": ([("شامبو 400 مل", 2.6), ("معجون أسنان 100 مل", 1.25), ("صابون 4 حبات", 1.4), ("مزيل عرق", 2.95), ("حفاضات أطفال 40 حبة", 7.5)],
                    ["هيد آند شولدرز", "سيجنال", "لوكس", "ريكسونا", "بامبرز"], 1.0),
    "أدوات منزلية": ([("أكياس نفايات 30 حبة", 1.0), ("ورق ألمنيوم 10 متر", 1.35), ("بطاريات AA 4 حبات", 1.95), ("كاسات بلاستيك 50 حبة", 0.9)],
                     ["سنو", "دوراسيل", "فالكون"], 1.0),
}
FIRST = ["محمد", "أحمد", "خالد", "عمر", "يوسف", "علي", "حسن", "إبراهيم", "سامي", "زيد", "ليث", "مراد", "فادي", "رامي", "طارق",
         "سارة", "رنا", "لينا", "هبة", "دانا", "نور", "ريم", "آية", "مريم", "رغد", "سلمى", "هيا", "جنى", "تالا", "بشرى"]
LAST = ["العمري", "الخطيب", "الزعبي", "الحوراني", "النسور", "المجالي", "الطراونة", "العبادي", "الرواشدة", "الشوبكي", "القضاة",
        "البطاينة", "الخصاونة", "العزام", "الشرع", "الفايز", "الدباس", "حداد", "نصار", "عبيدات", "الرفاعي", "الكركي"]
PAYMENTS = [("نقدي", 0.52), ("بطاقة", 0.30), ("كليك", 0.12), ("محفظة إلكترونية", 0.06)]
RAMADAN = [("2024-03-11", "2024-04-09"), ("2025-03-01", "2025-03-30"), ("2026-02-18", "2026-03-19")]
EID = ["2024-04-10", "2024-06-16", "2025-03-31", "2025-06-06", "2026-03-20", "2026-05-27"]

SCHEMA = """
CREATE TABLE branches (branch_id INTEGER PRIMARY KEY, branch_name TEXT NOT NULL, city TEXT NOT NULL, opened_on TEXT);
CREATE TABLE categories (category_id INTEGER PRIMARY KEY, category_name TEXT NOT NULL);
CREATE TABLE products (product_id INTEGER PRIMARY KEY, sku TEXT NOT NULL, product_name TEXT NOT NULL,
    category_id INTEGER REFERENCES categories(category_id), brand TEXT, cost_price REAL, sell_price REAL, is_active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE customers (customer_id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, phone TEXT, city TEXT, joined_on TEXT);
CREATE TABLE employees (employee_id INTEGER PRIMARY KEY, employee_name TEXT NOT NULL, branch_id INTEGER REFERENCES branches(branch_id), job TEXT);
CREATE TABLE invoices (invoice_id INTEGER PRIMARY KEY, invoice_no TEXT NOT NULL, invoice_date TEXT NOT NULL,
    branch_id INTEGER REFERENCES branches(branch_id), customer_id INTEGER REFERENCES customers(customer_id),
    employee_id INTEGER REFERENCES employees(employee_id), payment_method TEXT, total_amount REAL);
CREATE TABLE invoice_items (line_id INTEGER PRIMARY KEY, invoice_id INTEGER REFERENCES invoices(invoice_id),
    product_id INTEGER REFERENCES products(product_id), quantity INTEGER, unit_price REAL, discount REAL, line_total REAL);
CREATE TABLE stock (branch_id INTEGER REFERENCES branches(branch_id), product_id INTEGER REFERENCES products(product_id),
    quantity INTEGER, min_quantity INTEGER, PRIMARY KEY (branch_id, product_id));
"""


def day_factor(day: dt.date) -> float:
    """How busy a day is: weekends, Ramadan evenings, the days before Eid, summer and slow growth"""
    f = {4: 1.3, 5: 1.25, 3: 1.15}.get(day.weekday(), 1.0)  # Friday, Saturday, Thursday
    text = day.isoformat()
    if any(a <= text <= b for a, b in RAMADAN):
        f *= 1.35
    for eid in EID:
        gap = (dt.date.fromisoformat(eid) - day).days
        if 0 <= gap <= 3:
            f *= 1.6
    f *= 1 + 0.08 * (day - dt.date(2024, 1, 1)).days / 365  # 8% a year
    f *= 1 + 0.06 * math.sin((day.timetuple().tm_yday - 100) / 365 * 2 * math.pi)  # a little more in summer
    return f


def build(path: str, scale: float = 1.0, seed: int = 2026, start: str = "2024-01-01", end: str = "2026-12-15") -> dict:
    rnd = random.Random(seed)
    if os.path.exists(path):
        os.remove(path)
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=OFF")
    db.execute("PRAGMA synchronous=OFF")
    db.executescript(SCHEMA)

    db.executemany("INSERT INTO branches VALUES (?, ?, ?, ?)", [(i + 1, n, c, o) for i, (n, c, _, o) in enumerate(BRANCHES)])
    cats = list(CATEGORIES)
    db.executemany("INSERT INTO categories VALUES (?, ?)", [(i + 1, c) for i, c in enumerate(cats)])

    # products: each base product in a few brands, a weight for how much it sells, and when it sold
    first, last = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    products = []  # (id, name, cat index, sell, cost, weight, from, to, brand)
    pid = 0
    for ci, cat in enumerate(cats):
        items, brands, _ = CATEGORIES[cat]
        for base, price in items:
            for brand in rnd.sample(brands, min(len(brands), rnd.randint(2, 4))):
                pid += 1
                sell = round(price * rnd.uniform(0.85, 1.3), 2)
                cost = round(sell * rnd.uniform(0.62, 0.86), 3)
                name = f"{base.split(' ', 1)[0]} {brand} {base.split(' ', 1)[1]}" if " " in base else f"{base} {brand}"
                products.append([pid, name, ci, sell, cost, rnd.paretovariate(1.3), first, last, brand])
    # stopped selling: some long ago, some in the last two months
    for p in rnd.sample(products, 40):
        p[7] = first + dt.timedelta(days=rnd.randint(200, (last - first).days - 10))
    # new: some started this year
    for p in rnd.sample([p for p in products if p[7] == last], 25):
        p[6] = dt.date(2026, 1, 1) + dt.timedelta(days=rnd.randint(0, 300))
    # the same name on two products (another supplier with its own code), as real lists have
    for p in rnd.sample(products, 20):
        pid += 1
        twin = [pid, p[1], p[2], round(p[3] * rnd.uniform(0.95, 1.05), 2), round(p[4] * rnd.uniform(0.95, 1.05), 3), p[5] * 0.4, p[6], p[7], p[8]]
        products.append(twin)
    db.executemany("INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [
        (p[0], f"625{rnd.randint(10 ** 9, 10 ** 10 - 1)}", p[1], p[2] + 1, p[8], p[4], p[3], 1 if p[7] == last else 0) for p in products])

    cities = [c for _, c, _, _ in BRANCHES]
    n_customers = max(200, int(25000 * scale))
    db.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?)", [
        (i, f"{rnd.choice(FIRST)} {rnd.choice(LAST)}", f"07{rnd.choice('789')}{rnd.randint(1000000, 9999999)}", rnd.choice(cities),
         (first - dt.timedelta(days=rnd.randint(0, 900)) + dt.timedelta(days=rnd.randint(0, 1000))).isoformat())
        for i in range(1, n_customers + 1)])
    by_city = {}
    for cid, city in db.execute("SELECT customer_id, city FROM customers"):
        by_city.setdefault(city, []).append(cid)

    employees, eid = {}, 0
    rows = []
    for b in range(1, len(BRANCHES) + 1):
        for _ in range(rnd.randint(4, 8)):
            eid += 1
            rows.append((eid, f"{rnd.choice(FIRST)} {rnd.choice(LAST)}", b, "كاشير"))
            employees.setdefault(b, []).append(eid)
    db.executemany("INSERT INTO employees VALUES (?, ?, ?, ?)", rows)

    summer = [CATEGORIES[c][2] for c in cats]
    pay_names, pay_weights = zip(*PAYMENTS)
    invoice_id = line_id = 0
    sold_units = {}
    day = first
    while day <= last:
        live = [p for p in products if p[6] <= day <= p[7]]
        hot = (5 <= day.month <= 9)
        weights = [p[5] * (summer[p[2]] if hot else 1.0) for p in live]
        cum, total = [], 0.0
        for w in weights:
            total += w
            cum.append(total)
        f = day_factor(day)
        invoices, lines = [], []
        for b, (_name, city, size, opened) in enumerate(BRANCHES, start=1):
            if day.isoformat() < opened:
                continue
            count = int(rnd.gauss(70 * size * f, 6) * scale)
            for _ in range(max(0, count)):
                invoice_id += 1
                hour = rnd.choices(range(8, 24), weights=[2, 3, 4, 4, 5, 5, 4, 4, 5, 7, 9, 10, 10, 8, 5, 3])[0]
                when = f"{day.isoformat()} {hour:02d}:{rnd.randint(0, 59):02d}:{rnd.randint(0, 59):02d}"
                customer = rnd.choice(by_city.get(city) or [None]) if rnd.random() < 0.55 else None
                total_amount = 0.0
                for _ in range(min(12, max(1, int(rnd.expovariate(1 / 3.2)) + 1))):
                    k = _bisect(cum, rnd.random() * total)
                    p = live[k]
                    qty = rnd.choices((1, 2, 3, 4, 6), weights=(60, 22, 9, 5, 4))[0]
                    price = round(p[3] * (1.04 if day >= dt.date(2025, 7, 1) else 1.0), 2)  # a price rise in July 2025
                    discount = round(qty * price * rnd.choice((0.05, 0.1, 0.15)), 2) if rnd.random() < 0.06 else 0.0
                    total_line = round(qty * price - discount, 2)
                    line_id += 1
                    lines.append((line_id, invoice_id, p[0], qty, price, discount, total_line))
                    total_amount += total_line
                    sold_units[(b, p[0])] = sold_units.get((b, p[0]), 0) + qty
                invoices.append((invoice_id, f"INV-{day.year}-{invoice_id:07d}", when, b, customer,
                                 rnd.choice(employees[b]), rnd.choices(pay_names, weights=pay_weights)[0], round(total_amount, 2)))
        db.executemany("INSERT INTO invoices VALUES (?, ?, ?, ?, ?, ?, ?, ?)", invoices)
        db.executemany("INSERT INTO invoice_items VALUES (?, ?, ?, ?, ?, ?, ?)", lines)
        day += dt.timedelta(days=1)

    # stock now: about two weeks of what each branch sells, some ran low or out, stopped products keep some left over
    days = (last - first).days or 1
    stock = []
    for b, (_n, _c, _s, opened) in enumerate(BRANCHES, start=1):
        for p in products:
            per_day = sold_units.get((b, p[0]), 0) / days
            minimum = max(5, int(per_day * 7))
            if p[7] < last:
                qty = rnd.choice((0, 0, rnd.randint(3, 60)))
            elif rnd.random() < 0.06:
                qty = 0
            elif rnd.random() < 0.12:
                qty = rnd.randint(1, minimum)
            else:
                qty = int(per_day * rnd.uniform(8, 30)) + rnd.randint(5, 40)
            stock.append((b, p[0], qty, minimum))
    db.executemany("INSERT INTO stock VALUES (?, ?, ?, ?)", stock)

    db.executescript("""
        CREATE INDEX idx_invoices_date ON invoices(invoice_date);
        CREATE INDEX idx_invoices_branch ON invoices(branch_id);
        CREATE INDEX idx_items_invoice ON invoice_items(invoice_id);
        CREATE INDEX idx_items_product ON invoice_items(product_id);""")
    db.commit()
    counts = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("products", "customers", "invoices", "invoice_items", "stock")}
    db.execute("VACUUM")
    db.close()
    return counts


def _bisect(cum, x):
    lo, hi = 0, len(cum) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if cum[mid] < x:
            lo = mid + 1
        else:
            hi = mid
    return lo


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("path")
    ap.add_argument("--scale", type=float, default=1.0, help="1 is about 2 million lines; 0.05 is a quick small file")
    a = ap.parse_args()
    started = time.time()
    print(build(a.path, a.scale), f"{time.time() - started:.0f} s, {os.path.getsize(a.path) / 1024 ** 2:.0f} MB")
