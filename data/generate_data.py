import sqlite3
import random
from datetime import datetime, timedelta
import os

DB_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(DB_DIR, "pc_store.db")

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Enable foreign keys
    cursor.execute("PRAGMA foreign_keys = ON;")

    # Drop existing tables if regenerating
    cursor.executescript("""
    DROP TABLE IF EXISTS sale_items;
    DROP TABLE IF EXISTS sales;
    DROP TABLE IF EXISTS inventory;
    DROP TABLE IF EXISTS products;
    DROP TABLE IF EXISTS categories;
    DROP TABLE IF EXISTS customers;
    DROP TABLE IF EXISTS branches;

    -- 1. الفروع (Branches)
    CREATE TABLE branches (
        branch_id INTEGER PRIMARY KEY AUTOINCREMENT,
        branch_name TEXT NOT NULL UNIQUE,
        city TEXT NOT NULL,
        location TEXT NOT NULL,
        phone TEXT NOT NULL,
        manager_name TEXT NOT NULL
    );

    -- 2. التصنيفات (Categories)
    CREATE TABLE categories (
        category_id INTEGER PRIMARY KEY AUTOINCREMENT,
        category_name TEXT NOT NULL UNIQUE,
        description TEXT
    );

    -- 3. المنتجات (Products)
    CREATE TABLE products (
        product_id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_code TEXT NOT NULL UNIQUE,
        product_name TEXT NOT NULL,
        category_id INTEGER NOT NULL,
        brand TEXT NOT NULL,
        cost_price REAL NOT NULL,
        selling_price REAL NOT NULL,
        warranty_months INTEGER DEFAULT 12,
        specifications TEXT,
        FOREIGN KEY (category_id) REFERENCES categories (category_id)
    );

    -- 4. المخزون (Inventory)
    CREATE TABLE inventory (
        inventory_id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id INTEGER NOT NULL,
        branch_id INTEGER NOT NULL,
        quantity INTEGER NOT NULL DEFAULT 0,
        min_reorder_level INTEGER NOT NULL DEFAULT 5,
        last_restocked_date TEXT,
        FOREIGN KEY (product_id) REFERENCES products (product_id),
        FOREIGN KEY (branch_id) REFERENCES branches (branch_id),
        UNIQUE(product_id, branch_id)
    );

    -- 5. العملاء (Customers)
    CREATE TABLE customers (
        customer_id INTEGER PRIMARY KEY AUTOINCREMENT,
        customer_name TEXT NOT NULL,
        phone TEXT,
        city TEXT,
        customer_type TEXT DEFAULT 'فردي'
    );

    -- 6. فواتير المبيعات (Sales Transactions)
    CREATE TABLE sales (
        sale_id INTEGER PRIMARY KEY AUTOINCREMENT,
        invoice_number TEXT NOT NULL UNIQUE,
        branch_id INTEGER NOT NULL,
        customer_id INTEGER,
        sale_date TEXT NOT NULL,
        payment_method TEXT NOT NULL,
        total_amount REAL NOT NULL DEFAULT 0.0,
        discount REAL NOT NULL DEFAULT 0.0,
        net_amount REAL NOT NULL DEFAULT 0.0,
        notes TEXT,
        FOREIGN KEY (branch_id) REFERENCES branches (branch_id),
        FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
    );

    -- 7. تفاصيل الفاتورة (Sale Items)
    CREATE TABLE sale_items (
        item_id INTEGER PRIMARY KEY AUTOINCREMENT,
        sale_id INTEGER NOT NULL,
        product_id INTEGER NOT NULL,
        quantity INTEGER NOT NULL,
        unit_price REAL NOT NULL,
        subtotal REAL NOT NULL,
        FOREIGN KEY (sale_id) REFERENCES sales (sale_id) ON DELETE CASCADE,
        FOREIGN KEY (product_id) REFERENCES products (product_id)
    );

    -- فهارس لتحسين سرعة الاستعلامات والـ AI
    CREATE INDEX idx_products_category ON products(category_id);
    CREATE INDEX idx_inventory_lookup ON inventory(product_id, branch_id);
    CREATE INDEX idx_sales_date_branch ON sales(sale_date, branch_id);
    CREATE INDEX idx_sale_items_product ON sale_items(product_id);
    """)

    conn.commit()
    conn.close()
    print("Database tables created successfully.")

def populate_data():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # 1. إدخال الفروع الأربعة المحددة
    branches = [
        ("فرع عمان (الجاردنز)", "عمان", "شارع وصفي التل - بجانب جبري المركزي", "06-5601122", "م. أنس القضاة"),
        ("فرع العقبة", "العقبة", "شارع الكورنيش الأوسط - مجمع رغدان التجاري", "03-2015544", "م. عمر الخليل"),
        ("فرع إربد", "إربد", "شارع الجامعة - بالقرب من دوار القبة", "02-7208899", "أ. طارق الشناق"),
        ("فرع عمان (مرج الحمام)", "عمان", "دوار الشوابكة - شارع السلام مجمع النور", "06-5713344", "م. يوسف البدادوة")
    ]
    cursor.executemany("""
        INSERT INTO branches (branch_name, city, location, phone, manager_name)
        VALUES (?, ?, ?, ?, ?)
    """, branches)

    # 2. إدخال التصنيفات
    categories = [
        ("كروت شاشة (GPUs)", "كروت معالجة الرسوميات والألعاب والتصميم من NVIDIA و AMD"),
        ("معالجات (CPUs)", "معالجات الحواسيب المركزية من Intel و AMD Ryzen"),
        ("لوحات أم (Motherboards)", "اللوحات الأم لمختلف أجيال المعالجات"),
        ("ذواكر ورامات (RAM)", "ذواكر عشوائية DDR4 و DDR5 بسرعات وترددات متعددة"),
        ("وحدات تخزين وسرعة (Storage/SSD)", "أقراص M.2 NVMe SSD وسعات تخزين فائقة السرعة"),
        ("مزودات طاقة (Power Supplies)", "مزودات طاقة معتمدة 80 Plus Gold و Bronze"),
        ("كيسات وتبريد (Cases & Cooling)", "صناديق أجهزة الحواسيب والتبريد المائي والهوائي"),
        ("أجهزة بلايستيشن واكسسواراتها (PlayStation)", "أجهزة PS5 وملحقاتها وأذرع التحكم والألعاب"),
        ("أجهزة إكسبوكس واكسسواراتها (Xbox)", "أجهزة Xbox Series X/S وملحقاتها واشتراكاتها"),
        ("شاشات ألعاب (Gaming Monitors)", "شاشات بدقات 2K و 4K وترددات 144Hz إلى 240Hz"),
        ("ملحقات ألعاب وماوسات (Peripherals)", "ماوسات وكيبوردات ميكانيكية وسماعات ألعاب احترافية")
    ]
    cursor.executemany("""
        INSERT INTO categories (category_name, description) VALUES (?, ?)
    """, categories)

    # 3. إدخال قائمة المنتجات الواقعية والشاملة
    # (الرمز, الاسم, رقم التصنيف, الماركة, التكلفة JOD, البيع JOD, الكفالة بالأشهر, المواصفات)
    products_data = [
        # كروت شاشة (Category 1)
        ("GPU-4090", "كرت شاشة ASUS ROG Strix GeForce RTX 4090 24GB OC", 1, "ASUS", 1450.0, 1680.0, 24, "24GB GDDR6X, DLSS 3.5, 4K Gaming, PCIe 4.0"),
        ("GPU-4080S", "كرت شاشة MSI Gaming X Slim RTX 4080 Super 16GB", 1, "MSI", 820.0, 940.0, 24, "16GB GDDR6X, Tri Frozr 3, Ray Tracing"),
        ("GPU-4070TIS", "كرت شاشة Gigabyte RTX 4070 Ti Super Gaming OC 16GB", 1, "Gigabyte", 640.0, 730.0, 24, "16GB GDDR6X, 256-bit, Windforce 3X Cooling"),
        ("GPU-4070S", "كرت شاشة ZOTAC Gaming RTX 4070 Super Twin Edge 12GB", 1, "ZOTAC", 470.0, 535.0, 24, "12GB GDDR6X, Compact Dual Fan, IceStorm 2.0"),
        ("GPU-4060TI", "كرت شاشة ASUS Dual RTX 4060 Ti OC 8GB", 1, "ASUS", 310.0, 360.0, 24, "8GB GDDR6, Axial-tech Fan, Dual BIOS"),
        ("GPU-4060", "كرت شاشة MSI RTX 4060 Ventus 2X Black 8GB", 1, "MSI", 240.0, 280.0, 24, "8GB GDDR6, TORX Fan 4.0, Low Power Consumption"),
        ("GPU-7900XTX", "كرت شاشة Sapphire Nitro+ AMD Radeon RX 7900 XTX 24GB", 1, "Sapphire", 850.0, 980.0, 24, "24GB GDDR6, Vapor-X Cooling, ARGB"),
        ("GPU-7800XT", "كرت شاشة XFX Speedster QICK 319 Radeon RX 7800 XT 16GB", 1, "XFX", 430.0, 495.0, 24, "16GB GDDR6, 1440p Master, Triple Fan"),

        # معالجات (Category 2)
        ("CPU-14900K", "معالج Intel Core i9-14900K 24-Cores up to 6.0 GHz", 2, "Intel", 420.0, 480.0, 36, "24 Cores (8P + 16E), 32 Threads, LGA1700, Unlocked"),
        ("CPU-14700K", "معالج Intel Core i7-14700K 20-Cores up to 5.6 GHz", 2, "Intel", 310.0, 360.0, 36, "20 Cores (8P + 12E), 28 Threads, LGA1700"),
        ("CPU-14600K", "معالج Intel Core i5-14600K 14-Cores up to 5.3 GHz", 2, "Intel", 230.0, 270.0, 36, "14 Cores (6P + 8E), 20 Threads, LGA1700"),
        ("CPU-13400F", "معالج Intel Core i5-13400F 10-Cores up to 4.6 GHz", 2, "Intel", 150.0, 180.0, 36, "10 Cores (6P + 4E), 16 Threads, No iGPU, Box Cooler"),
        ("CPU-7800X3D", "معالج AMD Ryzen 7 7800X3D Gaming Processor 8-Cores", 2, "AMD", 320.0, 375.0, 36, "8 Cores, 16 Threads, 104MB 3D V-Cache, AM5"),
        ("CPU-7900X", "معالج AMD Ryzen 9 7900X 12-Cores up to 5.6 GHz", 2, "AMD", 340.0, 395.0, 36, "12 Cores, 24 Threads, AM5, PCIe 5.0 Support"),
        ("CPU-7600X", "معالج AMD Ryzen 5 7600X 6-Cores up to 5.3 GHz", 2, "AMD", 165.0, 195.0, 36, "6 Cores, 12 Threads, AM5, Excellent Budget Gaming"),
        ("CPU-5600X", "معالج AMD Ryzen 5 5600X 6-Cores AM4", 2, "AMD", 100.0, 125.0, 36, "6 Cores, 12 Threads, AM4 Socket, Wraith Stealth"),

        # لوحات أم (Category 3)
        ("MB-Z790A", "لوحة أم ASUS ROG Maximus Z790 Hero DDR5", 3, "ASUS", 460.0, 530.0, 36, "LGA1700, DDR5, Wi-Fi 6E, PCIe 5.0, Thunderbolt 4"),
        ("MB-Z790E", "لوحة أم Gigabyte Z790 AORUS Elite AX DDR5", 3, "Gigabyte", 210.0, 250.0, 36, "LGA1700, DDR5, 4x M.2, Wi-Fi 6E, 2.5GbE LAN"),
        ("MB-B760F", "لوحة أم MSI MAG B760 Tomahawk WIFI DDR5", 3, "MSI", 155.0, 185.0, 36, "LGA1700, DDR5, Wi-Fi 6E, Lightning Gen 5"),
        ("MB-B650T", "لوحة أم ASUS TUF Gaming B650-PLUS WIFI AM5", 3, "ASUS", 170.0, 205.0, 36, "AM5, DDR5, PCIe 5.0 M.2, 2.5Gb LAN, Aura Sync"),
        ("MB-B650E", "لوحة أم Gigabyte B650 AORUS Elite AX AM5", 3, "Gigabyte", 180.0, 215.0, 36, "AM5, DDR5, AMD EXPO Support, Wi-Fi 6E"),
        ("MB-B550M", "لوحة أم MSI B550M PRO-VDH WIFI DDR4 AM4", 3, "MSI", 75.0, 95.0, 24, "AM4, DDR4, Micro-ATX, Dual M.2, Wi-Fi"),

        # ذواكر ورامات (Category 4)
        ("RAM-D5-32-6000", "رامات Corsair Vengeance RGB 32GB (2x16GB) DDR5 6000MHz", 4, "Corsair", 95.0, 120.0, 60, "32GB Kit, CL30, Intel XMP & AMD EXPO, Black"),
        ("RAM-D5-64-6000", "رامات G.Skill Trident Z5 RGB 64GB (2x32GB) DDR5 6000MHz", 4, "G.Skill", 175.0, 220.0, 60, "64GB Kit, CL30, Extreme Performance Gaming/Workstation"),
        ("RAM-D5-32-5600", "رامات Kingston FURY Beast 32GB (2x16GB) DDR5 5600MHz", 4, "Kingston", 75.0, 95.0, 60, "32GB Kit, Low Profile Heatspreader, Plug & Play"),
        ("RAM-D4-16-3200", "رامات Corsair Vengeance LPX 16GB (2x8GB) DDR4 3200MHz", 4, "Corsair", 32.0, 42.0, 60, "16GB Kit, DDR4, Black Heatsink, XMP 2.0"),
        ("RAM-D4-32-3600", "رامات TeamGroup T-Force Delta RGB 32GB (2x16GB) DDR4 3600MHz", 4, "TeamGroup", 55.0, 70.0, 60, "32GB Kit, CL18, Full Frame RGB, White"),

        # وحدات تخزين وسرعة (Category 5)
        ("SSD-990PRO-2TB", "قرص تخزين Samsung 990 PRO 2TB NVMe M.2 SSD PCIe 4.0", 5, "Samsung", 135.0, 165.0, 60, "Up to 7450 MB/s Read, Heatsink, PS5 Compatible"),
        ("SSD-990PRO-1TB", "قرص تخزين Samsung 990 PRO 1TB NVMe M.2 SSD PCIe 4.0", 5, "Samsung", 78.0, 98.0, 60, "Up to 7450 MB/s Read, DRAM Cache"),
        ("SSD-SN850X-1TB", "قرص تخزين WD Black SN850X 1TB NVMe Gaming SSD", 5, "Western Digital", 68.0, 85.0, 60, "Up to 7300 MB/s Read, Game Mode 2.0"),
        ("SSD-NV2-1TB", "قرص تخزين Kingston NV2 1TB M.2 2280 NVMe SSD", 5, "Kingston", 42.0, 55.0, 36, "PCIe 4.0, Budget Friendly, Fast Boot Drive"),
        ("SSD-P3P-2TB", "قرص تخزين Crucial P3 Plus 2TB M.2 PCIe Gen4 NVMe", 5, "Crucial", 90.0, 115.0, 60, "Up to 5000 MB/s, High Capacity Gaming Drive"),
        ("HDD-4TB-WD", "هارد ديسك داخلي WD Blue 4TB 3.5-inch 5400 RPM SATA", 5, "Western Digital", 65.0, 80.0, 24, "Mass Storage for Backups and Games"),

        # مزودات طاقة (Category 6)
        ("PSU-1000W", "مزود طاقة Corsair RM1000x 1000W 80 Plus Gold Fully Modular", 6, "Corsair", 135.0, 165.0, 120, "1000 Watt, ATX 3.0 & PCIe 5.0 Ready, Zero RPM Mode"),
        ("PSU-850W", "مزود طاقة MSI MAG A850GL PCIE5 850W 80 Plus Gold", 6, "MSI", 95.0, 120.0, 84, "850 Watt, Native 16-pin connector for RTX 40 series"),
        ("PSU-750W", "مزود طاقة Cooler Master MWE 750W 80 Plus Bronze", 6, "Cooler Master", 52.0, 68.0, 60, "750 Watt, Flat Black Cables, 120mm HDB Fan"),
        ("PSU-650W", "مزود طاقة DeepCool PK650D 650W 80 Plus Bronze", 6, "DeepCool", 38.0, 49.0, 60, "650 Watt, Reliable Power for Mid-range PCs"),

        # كيسات وتبريد (Category 7)
        ("CASE-O11D", "كيس حاسوب Lian Li O11 Dynamic EVO RGB - أسود", 7, "Lian Li", 115.0, 145.0, 12, "Dual Chamber, Panoramic Glass, Support for 3x 360mm Rads"),
        ("CASE-H5F", "كيس حاسوب NZXT H5 Flow Compact Mid-Tower - أبيض", 7, "NZXT", 68.0, 85.0, 12, "Perforated Panels, Dedicated GPU Airflow Fan"),
        ("CASE-4000D", "كيس حاسوب Corsair 4000D Airflow Tempered Glass", 7, "Corsair", 72.0, 90.0, 12, "High Airflow Front Panel, Cable Routing System"),
        ("COOL-AIO-360", "مبرد مائي NZXT Kraken Elite 360 RGB LCD Liquid Cooler", 7, "NZXT", 190.0, 235.0, 60, "360mm Radiator, 2.36\" Wide-Angle LCD Display"),
        ("COOL-AIO-240", "مبرد مائي DeepCool LT520 240mm Multidimensional Infinity", 7, "DeepCool", 70.0, 90.0, 36, "Anti-leak Technology, FK120 High-Static Fans"),
        ("COOL-AIR-AK620", "مبرد هوائي DeepCool AK620 High-Performance Dual-Tower", 7, "DeepCool", 45.0, 58.0, 36, "260W TDP, 6 Heatpipes, Dual 120mm PWM Fans"),

        # أجهزة بلايستيشن (Category 8)
        ("PS5-SLIM-DISC", "جهاز سوني PlayStation 5 Slim 1TB النسخة الأقراص", 8, "Sony", 370.0, 415.0, 24, "1TB NVMe, Ultra HD Blu-ray Disc Drive, DualSense Controller"),
        ("PS5-SLIM-DIG", "جهاز سوني PlayStation 5 Slim 1TB النسخة الرقمية (Digital)", 8, "Sony", 320.0, 365.0, 24, "1TB NVMe, All Digital Gaming, Ultra-fast Loading"),
        ("PS5-CTRL-WHT", "يد تحكم لاسلكية Sony PlayStation 5 DualSense - أبيض", 8, "Sony", 48.0, 58.0, 12, "Haptic Feedback, Adaptive Triggers, Built-in Mic"),
        ("PS5-CTRL-MID", "يد تحكم لاسلكية Sony PlayStation 5 DualSense - Midnight Black", 8, "Sony", 48.0, 58.0, 12, "Matte Black Finish, Ergonomic Grip, Type-C Charging"),
        ("PS5-VR2", "نظارة الواقع الافتراضي Sony PlayStation VR2 + Sense Controllers", 8, "Sony", 420.0, 480.0, 24, "4K HDR OLED, Eye Tracking, Headset Feedback, 110 FoV"),
        ("PS5-HEADSET", "سماعة لاسلكية Sony Pulse 3D Wireless Headset لـ PS5", 8, "Sony", 65.0, 78.0, 12, "3D Audio Tuned, Dual Hidden Microphones, USB Adapter"),
        ("PS5-CHARG-STN", "قاعدة شحن أذرع Sony DualSense Charging Station", 8, "Sony", 19.0, 26.0, 12, "Charges two DualSense controllers simultaneously"),
        ("GAME-PS5-SM2", "لعبة Marvel's Spider-Man 2 - PS5 النسخة الفيزيائية", 8, "Sony", 42.0, 52.0, 0, "Exclusive Action Adventure Game, Full Arabic Subtitles"),
        ("GAME-PS5-GOW", "لعبة God of War Ragnarok - PS5", 8, "Sony", 35.0, 45.0, 0, "Award Winning Masterpiece, Arabic Voice & Subtitles"),

        # أجهزة إكسبوكس (Category 9)
        ("XBOX-SERIES-X", "جهاز مايكروسوفت Xbox Series X 1TB Console - أسود", 9, "Microsoft", 380.0, 430.0, 24, "12 Teraflops, True 4K Gaming, 1TB Custom SSD, Disc Drive"),
        ("XBOX-SERIES-S-512", "جهاز مايكروسوفت Xbox Series S 512GB - أبيض", 9, "Microsoft", 215.0, 255.0, 24, "Compact All-Digital, 120 FPS, Quick Resume"),
        ("XBOX-SERIES-S-1TB", "جهاز مايكروسوفت Xbox Series S 1TB Carbon Black Edition", 9, "Microsoft", 260.0, 295.0, 24, "1TB SSD, All-Digital, Sleek Carbon Black Finish"),
        ("XBOX-CTRL-BLK", "يد تحكم مايكروسوفت Xbox Wireless Controller - Carbon Black", 9, "Microsoft", 44.0, 54.0, 12, "Textured Grip, Hybrid D-pad, Bluetooth & Xbox Wireless"),
        ("XBOX-CTRL-RED", "يد تحكم مايكروسوفت Xbox Wireless Controller - Pulse Red", 9, "Microsoft", 46.0, 56.0, 12, "Vibrant Red Finish, 3.5mm Audio Jack"),
        ("XBOX-PASS-3M", "بطاقة اشتراك Xbox Game Pass Ultimate - 3 أشهر", 9, "Microsoft", 28.0, 34.0, 0, "Hundreds of high-quality games on PC, Console & Cloud"),
        ("XBOX-CARD-2TB", "كارت توسعة تخزين Seagate Storage Expansion Card 2TB لـ Xbox", 9, "Seagate", 190.0, 230.0, 36, "Seamless Xbox Velocity Architecture Integration"),

        # شاشات ألعاب (Category 10)
        ("MON-ASUS-27-2K", "شاشة ألعاب ASUS ROG Strix XG27AQMR 27\" 2K 300Hz Fast IPS", 10, "ASUS", 380.0, 450.0, 36, "2560x1440, 300Hz, 1ms GTG, DisplayHDR 600, G-SYNC"),
        ("MON-SAMS-27-CURV", "شاشة ألعاب منحنية Samsung Odyssey G5 27\" WQHD 165Hz 1000R", 10, "Samsung", 175.0, 215.0, 24, "2560x1440, 165Hz, 1ms, HDR10, AMD FreeSync Premium"),
        ("MON-BENQ-24-240", "شاشة ألعاب احترافية BenQ ZOWIE XL2546K 24.5\" 240Hz Esports", 10, "BenQ", 330.0, 390.0, 36, "DyAc+ Technology, 240Hz, XL Setting to Share, Shield"),
        ("MON-LG-32-4K", "شاشة ألعاب LG UltraGear 32GR93U-B 32\" 4K UHD 144Hz IPS", 10, "LG", 460.0, 540.0, 36, "3840x2160, 144Hz, 1ms, VESA DisplayHDR 400, HDMI 2.1"),
        ("MON-AOC-24-180", "شاشة ألعاب AOC 24G2SP 24\" FHD 165Hz Fast IPS", 10, "AOC", 110.0, 135.0, 24, "1920x1080, 165Hz, 1ms MPRT, Height Adjustable"),

        # ملحقات ألعاب وماوسات (Category 11)
        ("MOU-GPRO-X2", "ماوس ألعاب لاسلكي Logitech G PRO X SUPERLIGHT 2 - أسود", 11, "Logitech", 110.0, 135.0, 24, "60g Lightweight, HERO 2 Sensor, 32000 DPI, Lightforce"),
        ("MOU-G502-X", "ماوس ألعاب سلكي Logitech G502 HERO High Performance RGB", 11, "Logitech", 35.0, 45.0, 24, "25600 DPI HERO Sensor, 11 Programmable Buttons"),
        ("MOU-RAZ-DAV3", "ماوس ألعاب لاسلكي Razer DeathAdder V3 Pro Ultra-lightweight", 11, "Razer", 105.0, 130.0, 24, "63g Ergonomic, Focus Pro 30K Optical Sensor"),
        ("KEY-RAZ-BW4", "كيبورد ميكانيكي Razer BlackWidow V4 Pro Mechanical Gaming Keyboard", 11, "Razer", 150.0, 185.0, 24, "Yellow Switches, Command Dial, Underglow RGB, Wrist Rest"),
        ("KEY-STEEL-APEX", "كيبورد ميكانيكي SteelSeries Apex Pro TKL Adjustable Actuation", 11, "SteelSeries", 140.0, 175.0, 24, "OmniPoint 2.0 Switches, OLED Smart Display, PBT Keycaps"),
        ("KEY-RED-K552", "كيبورد ألعاب ميكانيكي Redragon K552 Kumara RGB Blue Switches", 11, "Redragon", 22.0, 30.0, 12, "Compact 87 Keys, Rainbow Backlit, Anti-Ghosting"),
        ("HEAD-HYPER-C2", "سماعة ألعاب HyperX Cloud II Gaming Headset 7.1 Surround - أحمر", 11, "HyperX", 52.0, 65.0, 24, "Memory Foam Ear Cushions, Durable Aluminum Frame"),
        ("HEAD-RAZ-BSV2", "سماعة ألعاب لاسلكية Razer BlackShark V2 Pro Wireless 2023", 11, "Razer", 130.0, 160.0, 24, "HyperClear Super Wideband Mic, TriForce Titanium 50mm"),
        ("PAD-STEEL-QCK", "ماوس باد ألعاب SteelSeries QcK Heavy XXL Gaming Mouse Pad", 11, "SteelSeries", 22.0, 30.0, 0, "Extra Thick Non-Slip Rubber Base, 900mm x 400mm")
    ]

    cursor.executemany("""
        INSERT INTO products (product_code, product_name, category_id, brand, cost_price, selling_price, warranty_months, specifications)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, products_data)

    # 4. إدخال المخزون وتوزيعه الواقعي على الفروع الأربعة
    # فرع 1: عمان (الجاردنز) -> المركز الرئيسي، كميات كبيرة ومتنوعة
    # فرع 2: العقبة -> كميات أقل لبعض القطع العالية وقطع مخلصة (Out of stock)
    # فرع 3: إربد -> تركيز على الفئات الاقتصادية والأجهزة المتوسطة
    # فرع 4: عمان (مرج الحمام) -> فرع جديد بحجم مخزون متوسط
    cursor.execute("SELECT product_id, product_code FROM products")
    all_products = cursor.fetchall()

    inventory_rows = []
    base_date = datetime.now()

    for prod_id, code in all_products:
        # فرع 1: الجاردنز (وفرة عالية)
        if "4090" in code or "14900" in code:
            q_gardens = random.randint(8, 15)
        elif "PS5" in code or "XBOX" in code:
            q_gardens = random.randint(25, 45)
        else:
            q_gardens = random.randint(15, 60)
        inventory_rows.append((prod_id, 1, q_gardens, 5, (base_date - timedelta(days=random.randint(1, 10))).strftime("%Y-%m-%d")))

        # فرع 2: العقبة (فرع بعيد، بعض القطع الفارهة غير متوفرة أو قليلة جداً)
        if "4090" in code or "7900XTX" in code or "VR2" in code:
            q_aqaba = random.choice([0, 1, 0, 2]) # غالباً نفد أو قليل
        elif "PS5-SLIM" in code:
            q_aqaba = random.randint(2, 6) # قليل جداً مقارنة بعمان
        elif "XBOX-SERIES-X" in code:
            q_aqaba = 0 # مثلاً منتهي تماماً بالعقبة لاختبار الـ AI
        else:
            q_aqaba = random.randint(2, 18)
        inventory_rows.append((prod_id, 2, q_aqaba, 4, (base_date - timedelta(days=random.randint(2, 25))).strftime("%Y-%m-%d")))

        # فرع 3: إربد (طلب عالي من طلاب الجامعات على كروت 4060 والشاشات والرامات)
        if "4060" in code or "13400" in code or "5600X" in code or "DDR4" in code:
            q_irbid = random.randint(18, 35)
        elif "4090" in code:
            q_irbid = random.choice([1, 2])
        elif "PS5" in code:
            q_irbid = random.randint(10, 20)
        else:
            q_irbid = random.randint(6, 25)
        inventory_rows.append((prod_id, 3, q_irbid, 5, (base_date - timedelta(days=random.randint(3, 15))).strftime("%Y-%m-%d")))

        # فرع 4: مرج الحمام (مخزون متوسط ومتوازن)
        if "4090" in code:
            q_marj = random.randint(2, 5)
        elif "PS5-SLIM-DISC" in code:
            q_marj = random.randint(12, 22)
        elif "XBOX" in code:
            q_marj = random.randint(5, 14)
        else:
            q_marj = random.randint(8, 30)
        inventory_rows.append((prod_id, 4, q_marj, 4, (base_date - timedelta(days=random.randint(1, 12))).strftime("%Y-%m-%d")))

    cursor.executemany("""
        INSERT INTO inventory (product_id, branch_id, quantity, min_reorder_level, last_restocked_date)
        VALUES (?, ?, ?, ?, ?)
    """, inventory_rows)

    # 5. توليد عملاء أردنيين واقعيين (أفراد وصالات ألعاب وشركات)
    first_names = ["محمد", "أحمد", "عبدالله", "عمر", "خالد", "زيد", "طارق", "سامر", "يوسف", "ليث", "حمزة", "إبراهيم", "رعد", "فيصل", "سند", "محمود", "كريم", "علي", "بشر", "جعفر"]
    family_names = ["المجالي", "العبادي", "العدوان", "الخصاونة", "الروسان", "الشناق", "الحديد", "الحنيطي", "القضاة", "المومني", "الرفاعي", "الزعبي", "النسور", "الفايز", "الشوابكة", "الكردي", "المصري", "العواملة", "الطراونة", "الحياري"]
    cities = ["عمان", "العقبة", "إربد", "عمان", "الزرقاء", "السلط", "مادبا"]

    cyber_cafes = [
        "صالة الأساطير للجيمنج (Legends Gaming Cafe)",
        "مركز أرينا الرياضات الإلكترونية (Arena Esports Hub)",
        "سايبر كلاود للألعاب (Cyber Cloud Zone)",
        "إنفينيتي جيمنج سنتر (Infinity Gaming)",
        "مقهى فيرتشوال ريالتيز (VR Zone)",
        "شركة التقنية الذكية للبرمجيات",
        "مكتب هندسي لتصميم الجرافيكس (Cad & Render)",
        "أكاديمية التدريب الرقمي"
    ]

    customers_data = []
    # عملاء أفراد
    for i in range(150):
        c_name = f"{random.choice(first_names)} {random.choice(family_names)}"
        phone_prefix = random.choice(["079", "078", "077"])
        c_phone = f"{phone_prefix}{random.randint(1000000, 9999999)}"
        c_city = random.choice(cities)
        customers_data.append((c_name, c_phone, c_city, "فردي"))

    # عملاء شركات وصالات ألعاب
    for cafe in cyber_cafes:
        phone_prefix = random.choice(["079", "078", "077"])
        c_phone = f"{phone_prefix}{random.randint(1000000, 9999999)}"
        c_city = random.choice(["عمان", "إربد", "العقبة"])
        customers_data.append((cafe, c_phone, c_city, "شركات وصالات"))

    cursor.executemany("""
        INSERT INTO customers (customer_name, phone, city, customer_type)
        VALUES (?, ?, ?, ?)
    """, customers_data)

    # 6. توليد آلاف الفواتير وحركات البيع الواقعية على مدار 365 يوماً (سنة كاملة)
    cursor.execute("SELECT customer_id, customer_type FROM customers")
    all_customers = cursor.fetchall()
    retail_custs = [c[0] for c in all_customers if c[1] == "فردي"]
    business_custs = [c[0] for c in all_customers if c[1] == "شركات وصالات"]

    cursor.execute("SELECT product_id, selling_price, category_id FROM products")
    products_price_map = {row[0]: (row[1], row[2]) for row in cursor.fetchall()}
    prod_ids = list(products_price_map.keys())

    payment_methods = ["كاش", "فيزا / ماستركارد", "كليك (CliQ)", "تقسيط (Tamara/بنكي)"]
    method_weights = [0.35, 0.35, 0.20, 0.10]

    # أوزان الفروع بالمبيعات (الجاردنز الأكثر مبيعاً يليه مرج الحمام وإربد ثم العقبة)
    branch_choices = [1, 2, 3, 4]
    branch_weights = [0.45, 0.12, 0.23, 0.20]

    start_date = datetime.now() - timedelta(days=365)
    total_sales_count = 5500 # عدد ضخم من الفواتير

    sales_inserts = []
    sale_items_inserts = []

    current_sale_id = 1
    for i in range(1, total_sales_count + 1):
        inv_number = f"INV-2024-{i:06d}"
        branch_id = random.choices(branch_choices, weights=branch_weights)[0]
        
        # اختيار التاريخ مع كثافة أكبر في نهاية الأسبوع والمواسم
        random_day = random.randint(0, 364)
        sale_time = start_date + timedelta(days=random_day, hours=random.randint(10, 22), minutes=random.randint(0, 59))
        sale_date_str = sale_time.strftime("%Y-%m-%d %H:%M:%S")

        is_business = random.random() < 0.08 # 8% فواتير صالات ألعاب أو شركات
        if is_business:
            customer_id = random.choice(business_custs)
            num_items = random.randint(3, 8)
        else:
            customer_id = random.choice(retail_custs)
            num_items = random.choices([1, 2, 3, 4], weights=[0.55, 0.28, 0.12, 0.05])[0]

        payment = random.choices(payment_methods, weights=method_weights)[0]

        # اختيار المنتجات لهذه الفاتورة
        chosen_prods = random.sample(prod_ids, num_items)
        subtotal_sum = 0.0

        for p_id in chosen_prods:
            price, cat_id = products_price_map[p_id]
            if is_business:
                qty = random.randint(2, 6) # الصالات تشتري بالكميات
            else:
                qty = 1 if price > 150 else random.randint(1, 2)
            
            line_total = price * qty
            subtotal_sum += line_total
            sale_items_inserts.append((current_sale_id, p_id, qty, price, line_total))

        # الخصم (عشوائي لبعض الفواتير الكبيرة)
        discount = 0.0
        if subtotal_sum > 400 and random.random() < 0.25:
            discount = round(subtotal_sum * random.choice([0.03, 0.05, 0.08]), 2)

        net_amount = round(subtotal_sum - discount, 2)
        notes = "فاتورة بيع مباشرة" if not is_business else "طلبية تجهيز صالة / شركة"

        sales_inserts.append((inv_number, branch_id, customer_id, sale_date_str, payment, subtotal_sum, discount, net_amount, notes))
        current_sale_id += 1

    # إدخال المبيعات والتفاصيل دفعات لتحسين الأداء
    cursor.executemany("""
        INSERT INTO sales (invoice_number, branch_id, customer_id, sale_date, payment_method, total_amount, discount, net_amount, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, sales_inserts)

    cursor.executemany("""
        INSERT INTO sale_items (sale_id, product_id, quantity, unit_price, subtotal)
        VALUES (?, ?, ?, ?, ?)
    """, sale_items_inserts)

    conn.commit()

    # تقرير ختامي بالإحصائيات
    cursor.execute("SELECT COUNT(*) FROM branches")
    b_count = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM products")
    p_count = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM inventory")
    inv_count = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM sales")
    s_count = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM sale_items")
    si_count = cursor.fetchone()[0]
    cursor.execute("SELECT SUM(net_amount) FROM sales")
    rev_sum = cursor.fetchone()[0]

    conn.close()

    print("==================================================")
    print("      قاعدة البيانات الضخمة للمتجر جاهزة بنجاح!      ")
    print("==================================================")
    print(f"عدد الفروع: {b_count}")
    print(f"عدد المنتجات: {p_count} منتج في كافة التصنيفات")
    print(f"سجلات المخزون عبر الفروع: {inv_count}")
    print(f"عدد الفواتير وحركات البيع: {s_count:,}")
    print(f"عدد المنتجات المباعة في الفواتير: {si_count:,}")
    print(f"إجمالي المبيعات السنوية المحققة: {rev_sum:,.2f} دينار أردني")
    print(f"مسار قاعدة البيانات: {DB_PATH}")

if __name__ == "__main__":
    init_db()
    populate_data()
