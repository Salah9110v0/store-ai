"""The name shown beside the logo until the user types their own, in Arabic and English.

The language model used to pick it and once called a clothes shop a furniture shop, so nothing is guessed here. A kind of shop is named
only when most of its products say so, and other data is named after its own tables.
"""
import re
from typing import Any, List, Optional, Set, Tuple

from backend.arabic_text import normalize_arabic

NO_DATA = ("لوحة البيانات", "Data dashboard")
SHOP, STOCK = ("نظام إدارة المبيعات", "Sales Management"), ("نظام إدارة المخزون", "Stock Management")
MOST = 0.5  # of the products

# A word of four letters or more also stands for what starts with it: "قميص" and "قميصين", "shirt" and "shirts"
KINDS = [
    ("نظام إدارة محل الملابس", "Clothing Store",
     "هودي هوديات بنطلون بناطيل بنطال جينز جينزات قميص قمصان تيشيرت بلوزه بلايز بلوفر فستان فساتين تنوره تنانير بدله بدلات جاكيت جواكيت معطف معاطف كارديجان كنزه عبايه عبايات "
     "حجاب شال بيجاما بيجامه جوارب حذاء احذيه سنيكرز صندل حقيبه حقائب حزام ملابس "
     "hoodie shirt tshirt jeans pants trousers dress skirt blouse jacket coat sweater cardigan suit abaya scarf pajama socks shoe sneaker sandal boot handbag"),
    ("نظام إدارة محل الإلكترونيات", "Electronics Store",
     "لابتوب كمبيوتر حاسوب معالج معالجات كيبورد ماوس هارد راوتر سماعه سماعات شاحن شواحن موبايل جوال تابلت طابعه لوحه_ام كرت_شاشه كروت_شاشه شاشه_العاب بلايستيشن اكسبوكس بروسيسور رام "
     "laptop computer desktop gpu cpu ssd hdd nvme ram monitor keyboard mouse headset headphone earbud console playstation ps4 ps5 xbox nintendo phone smartphone tablet charger router printer "
     "usb hdmi rtx gtx geforce radeon ryzen intel motherboard gaming iphone ipad macbook galaxy"),
    ("نظام إدارة السوبرماركت", "Grocery Store",
     "حليب خبز ارز رز سكر زيت شاي قهوه جبنه لبن لبنه عصير بسكوت شيبس مياه بيض دجاج لحمه طحين معكرونه شوربه تونه عدس حمص ملح زبده شوكولاته مناديل سائل_جلي مسحوق_غسيل "
     "milk bread rice sugar oil tea coffee cheese yogurt juice biscuit chips water egg eggs chicken meat flour pasta tuna salt butter chocolate tissue detergent"),
    ("نظام إدارة الصيدلية", "Pharmacy",
     "اقراص كبسول كبسولات تحاميل مرهم قطره شراب_سعال فيتامين بنادول مسكن مضاد_حيوي ضماد كمامه "
     "tablet tablets tabs capsule capsules caps syrup ointment suppository vitamin panadol paracetamol ibuprofen amoxicillin antibiotic mg ml bandage"),
    ("نظام إدارة المطعم", "Restaurant",
     "برغر برجر بيتزا شاورما ساندويش ساندويتش فلافل كباب مشاوي منسف مقلوبه كبسه وجبه سلطه بطاطا_مقليه كريب لاتيه كابتشينو اسبريسو "
     "burger pizza shawarma sandwich falafel kebab grill meal salad fries wrap crepe latte cappuccino espresso"),
    ("نظام إدارة محل الأثاث", "Furniture Store",
     "كنبه كنبات كنب طاوله طاولات كرسي كراسي سرير خزانه خزائن مكتبه فرشه مرتبه سجاده سجاد ستاره ستائر تسريحه "
     "sofa couch table chair armchair bed wardrobe desk mattress carpet rug curtain dresser bookshelf cabinet"),
    ("نظام إدارة محل مواد البناء", "Building Supplies",
     "اسمنت دهان طلاء برغي براغي مسمار مسامير مفك شاكوش مطرقه دريل انبوب مواسير ماسوره حنفيه بلاط رمل سلك كهرباء "
     "cement paint screw nail screwdriver hammer drill pipe faucet tile sand wire plywood brick"),
    ("نظام إدارة المكتبة", "Bookstore and Stationery",
     "كتاب كتب روايه دفتر دفاتر قلم اقلام ممحاه مسطره قرطاسيه كراسه ملف_اوراق book novel notebook pen pencil eraser ruler stationery marker stapler"),
    ("نظام إدارة محل التجميل والعطور", "Beauty and Perfume Store",
     "عطر عطور شامبو بلسم مكياج ماسكارا كونسيلر سيروم غسول احمر_شفاه طلاء_اظافر واقي_شمس perfume cologne shampoo conditioner makeup mascara lipstick foundation serum cleanser sunscreen"),
    ("نظام إدارة محل قطع السيارات", "Auto Parts Store",
     "بريك بريكات فحمات بواجي اطار اطارات رديتر كلتش زيت_محرك فلتر_زيت فلتر_هواء بطاريه_سياره مساعدات brake tire tyre radiator clutch spark_plug engine_oil oil_filter air_filter alternator bumper shock"),
]


def _words(text: str) -> List[str]:
    return [re.sub(r"^ال(?=\w{3})", "", w) for w in re.findall(r"[^\W\d_]+\d*", normalize_arabic(text))]


_KIND_WORDS = [[(w.split("_"), len(w) >= 4) for w in words.split()] for _, _, words in KINDS]


def _says(words: List[str], sign: List[str], prefix: bool) -> bool:
    """The words of a sign one after the other. A long word also matches what starts with it."""
    for i in range(len(words) - len(sign) + 1):
        if all(a == b or prefix and len(b) >= 4 and a.startswith(b) for a, b in zip(words[i:], sign)):
            return True
    return False


def shop_kind(products: List[str]) -> Optional[Tuple[str, str]]:
    """What a shop sells, when most of its products say so and no other kind comes near."""
    named = [w for w in map(_words, dict.fromkeys(products)) if w]
    if len(named) < 3:
        return None
    share = sorted(((sum(any(_says(p, *sign) for sign in signs) for p in named) / len(named), i) for i, signs in enumerate(_KIND_WORDS)), reverse=True)
    return KINDS[share[0][1]][:2] if share[0][0] >= MOST and share[1][0] <= share[0][0] / 2 else None


def _with_al(label: str, typed: str) -> str:
    """"مواعيد" as "المواعيد" and "مصاريف مشروع" as "مصاريف المشروع". A name the user wrote in Arabic with two words stays as it is."""
    words = label.split()
    if any(w.startswith("ال") or not re.match("[\u0621-\u064a]", w) for w in words) or len(words) > 1 and label == typed:
        return label
    return " ".join([*words[:-1], "ال" + words[-1]])


def system_name(metrics: Any, any_table: Any) -> Tuple[str, str]:
    """(Arabic name, English name) of the connected data."""
    try:
        if metrics.overview():
            products = metrics.names("product")
            return shop_kind(products) or shop_kind(metrics.names("category")) or (SHOP if metrics.latest_date() else STOCK)
        tables = any_table.largest_tables(2)
    except Exception:
        return NO_DATA
    arabic = [_with_al(t.title, t.name_text) for t in tables if not _unnamed(t.name_text)]
    english = [t.name_text.title() for t in tables if not _unnamed(t.name_text)]
    return (f"لوحة {' و'.join(arabic)}" if arabic else NO_DATA[0],
            f"{' and '.join(english)} dashboard" if english and not re.search("[\u0600-\u06ff]", "".join(english)) else NO_DATA[1])


_PLAIN: Set[str] = {"sheet", "ورقه", "data", "بيانات", "table", "جدول", "export", "tbl", "book", "report", "تقرير"}


def _unnamed(name: str) -> bool:
    """"Sheet1" says nothing about the data."""
    return all(re.sub(r"\d+$", "", w) in _PLAIN for w in _words(name))
