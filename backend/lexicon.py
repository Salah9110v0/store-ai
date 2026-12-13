"""Words for the same thing in Arabic and English, so a question matches data written in either language."""
import re
from functools import lru_cache
from typing import Dict, FrozenSet, List, Set

from backend.arabic_text import normalize_arabic

# one group per line: every word in it means the same thing in a table or a question
_GROUPS = """
موظف موظفين عامل عمال كادر employee staff worker personnel emp
راتب رواتب معاش معاشات اجر اجور salary salaries wage pay payroll
قسم اقسام دائره دوائر department dept division section
وظيفه وظائف مسمي منصب job position title role occupation
مدير مدراء مسؤول manager supervisor head
مهندس مهندسين مهندسه engineer
مدرب مدربين مدربه كابتن trainer coach
فني فنيين technician
تخصص تخصصات اختصاص specialty speciality specialization major
ميزانيه ميزانيات موازنه budget
طريقه طرق وسيله method way mode
سبب اسباب reason
مصدر source
ضمان كفاله warranty
تامين insurance
حادث حوادث accident incident
مخالفه مخالفات violation fine
وقود بنزين ديزل fuel
لاعب لاعبين player
فريق فرق team
مباراه مباريات match game
سرير اسره bed
عمليه عمليات operation surgery
فحص فحوصات تحليل تحاليل test exam lab
اجازه اجازات عطله leave vacation holiday absence
تعيين توظيف التحاق مباشره hire hired hiring join joined joining
عمر سن اعمار age
ميلاد مولد birth born dob
جنس gender sex
ذكر ذكور رجل رجال male m
انثي اناث بنت بنات نساء female f
مدينه مدن محافظه محافظات city town governorate
منطقه مناطق حي region area zone district
دوله دول بلد بلدان country nation
عنوان عناوين address location
هاتف تلفون جوال موبايل phone mobile tel
زبون زبائن زباين عميل عملاء customer client buyer
مريض مرضي patient
طبيب اطباء طبيبه دكتور دكتوره دكاتره د doctor dr physician
موعد مواعيد حجز حجوزات appointment
حجز حجوزات موعد مواعيد booking reservation
زياره زيارات visit
تشخيص diagnosis
علاج دواء ادويه treatment medicine drug
طالب طلاب طلبه طالبه تلميذ تلاميذ student pupil learner
معلم معلمين معلمه مدرس مدرسين استاذ اساتذه teacher instructor tutor
صف صفوف شعبه class grade classroom
ماده مواد مساق مساقات كورس دوره دورات subject course
علامه علامات درجه درجات نتيجه نتائج mark score result gpa
رياضيات math maths mathematics
علوم science
مدرسه مدارس جامعه جامعات school college university
شحنه شحنات شحن shipping ship طرد طرود shipment parcel package delivery consignment
سائق سواق سواقين سائقين شوفير driver courier
سياره سيارات مركبه مركبات شاحنه شاحنات vehicle car truck
وجهه وجهات destination dest
وزن اوزان weight kg
مسافه distance km
رسوم رسم اجره اجور fee charge
مبلغ مبالغ قيمه amount value sum
سعر اسعار ثمن price rate
تكلفه كلفه تكاليف cost
مجموع اجمالي total
مصروف مصاريف مصروفات نفقه نفقات expense spending expenditure
ايراد ايرادات دخل revenue income
ربح ارباح مربح profit earning
خصم خصومات تخفيض discount
ضريبه ضرائب tax vat
رصيد ارصده balance
دين ديون ذمه ذمم debt due outstanding
دفعه دفعات دفع سداد payment installment
مسدد مسدده مدفوع مدفوعه paid settled
بند بنود line
صنف اصناف منتج منتجات سلعه product item article
كميه كميات عدد quantity qty count
مشروع مشاريع project
عقد عقود contract agreement lease
مستاجر مستاجرين tenant renter lessee
مالك ملاك صاحب owner landlord
شقه شقق عقار عقارات وحده وحدات apartment flat property unit estate
غرفه غرف room bedroom
مساحه مساحات area size sqm
ايجار ايجارات اجار rent rental
قاعه قاعات hall room
طابق طوابق دور floor
بدايه بدء بلش بدا start begin started opening
نهايه انتهاء ينتهي خلص بيخلص end expiry expire finish deadline
انجاز اكتمال تسليم completion delivered
حاله وضع status state condition
نوع انواع type kind
فئه فئات تصنيف تصنيفات category group
اولويه priority
مورد موردين مزود supplier vendor provider
فاتوره فواتير invoice bill
طلب طلبات طلبيه طلبيات order request
تذكره تذاكر شكوي شكاوي بلاغ ticket complaint issue case
مهمه مهام task todo
ساعه ساعات hour
دقيقه دقائق minute min mins
يوم ايام day
مده فتره duration period
فرع فروع معرض branch store shop outlet
مستودع مستودعات مخزن warehouse depot
بنك بنوك bank
حساب حسابات account
قضيه قضايا lawsuit case
محامي محامين محاميه lawyer attorney
محكمه محاكم court
اله الات ماكينه ماكينات جهاز اجهزه machine equipment device
صيانه maintenance repair
عطل اعطال fault failure breakdown
انتاج انتجنا انتجت انتج ينتج بينتج منتجه production output produced
تالف هالك عيوب defect scrap damaged waste
رحله رحلات trip flight journey
مسافر مسافرين راكب ركاب passenger traveler
فندق فنادق hotel
ضيف ضيوف نزيل نزلاء guest
ليله ليالي night
عضو اعضاء مشترك مشتركين member subscriber
اشتراك اشتراكات عضويه subscription membership plan
باقه باقات خطه package plan
تبرع تبرعات donation gift
متبرع متبرعين donor
كتاب كتب book
مولف كاتب author writer
لغه لغات language
سنه سنوات عام year
ماركه ماركات براند brand make
موديل طراز model
لون الوان color colour
تقييم تقييمات rating review
نسبه percent percentage ratio
خبره experience
مؤهل شهاده degree qualification education
ملاحظه ملاحظات note comment remark
بريد ايميل email mail
متاخر متاخره متاخرات تاخر تاخير late delayed overdue delay
راجع مرجع مرتجع مرتجعه مرتجعات ارجاع رجع رجعت returned return
مسلم مسلمه توصلت واصله وصل وصلت تسليم انسلم delivered
ملغي ملغيه ملغاه الغاء انلغت انلغي cancelled canceled cancel
مكتمل مكتمله منجز منجزه مخلص خالص completed complete done finished closed
معلق معلقه قيد انتظار منتظر pending waiting hold
مفتوح مفتوحه open
مغلق مغلقه مسكر مسكره closed
نشط نشطه فعال فعاله شغال شغاله active enabled
موقوف موقوفه متوقف متوقفه معطل inactive suspended stopped disabled
جديد جديده new
مستعمل مستعمله used
مدفوع مدفوعه paid
مؤجر مؤجره ماجور rented leased occupied
فارغ فارغه فاضي فاضيه شاغر شاغره متاح متاحه متوفر متوفره vacant empty available
مقبول مقبوله موافق accepted approved
مرفوض مرفوضه rejected refused declined
ناجح ناجحين نجح passed pass
راسب راسبين رسب failed fail
عاجل عاجله مستعجل مستعجله urgent high
متوسطه medium
نقدي كاش نقدا cash
بطاقه فيزا card visa credit
تحويل transfer
عمان amman
اربد irbid
زرقاء الزرقا zarqa
عقبه aqaba
سلط salt
مادبا madaba
كرك karak
جرش jerash
عجلون ajloun
مفرق mafraq
معان maan
طفيله tafilah
قدس jerusalem
رام_الله ramallah
نابلس nablus
خليل hebron
غزه gaza
بيروت beirut
دمشق damascus
بغداد baghdad
قاهره cairo
رياض riyadh
جده jeddah
دبي dubai
ابوظبي dhabi
دوحه doha
كويت kuwait
مسقط muscat
منامه manama
اردن jordan
فلسطين palestine
سوريا syria
عراق iraq
لبنان lebanon
مصر egypt
سعوديه saudi ksa
امارات uae emirates
قطر qatar
جنسيه جنسيات nationality citizenship
قرض قروض سلفه loan advance
اعاره اعارات استعاره استعار انعار يستعير borrow borrowing lending checkout
غرامه غرامات fine penalty
مقعد مقاعد كرسي seat
وثيقه وثائق بوليصه policy
مطالبه مطالبات claim
محصول محاصيل crop
حصاد قطاف قطف قطفه قطفنا حصد حصدنا harvest
ري ريها سقايه irrigation
دونم دنم dunum
حقل حقول field
مزرعه مزارع farm
حيوان حيوانات animal livestock
ورديه ورديات مناوبه مناوبات shift
اضافي overtime
لقاح لقاحات تطعيم تطعيمات vaccine vaccination
جرعه جرعات dose dosage
ايداع ايداعات deposit
سحب سحوبات withdrawal
فائده فوائد interest
متبقي باقي ضايل remaining remainder
باص باصات حافله حافلات bus
مسار مسارات خط خطوط route
عداد ممشي mileage odometer meter
لوحه plate
طول ارتفاع height length
حراره temperature
ضغط pressure
دم blood
ممرض ممرضه ممرضين nurse
عياده عيادات clinic
حمله حملات campaign
مكالمه مكالمات اتصال call
وكيل وكلاء مندوب مندوبين agent representative
موظف موظفين agent operator cashier
محلوله انحلت انحل حل محلول resolved solved fixed
استفسار استفسارات inquiry enquiry query
طلب طلبات طلبيه توصيله توصيلات توصيل delivery
قناه قنوات channel
متطوع متطوعين volunteer
فعاليه فعاليات حدث event
طابعه طابعات printer
ثانيه ثواني second seconds
شنطه شنط حقيبه حقائب bag baggage luggage
بزنس business
معلن معلنين advertiser
اعلان اعلانات دعايه advertisement advert ad ads
سياحي economy
كيا kia
تويوتا toyota
هيونداي هونداي hyundai
مرسيدس mercedes benz
نيسان nissan
فورد ford
هوندا honda
مازدا mazda
مبرمج مبرمجين مطور مطورين developer programmer
اجتماع اجتماعات meeting
خطا اخطاء bug error mistake
ميزه مزايا feature
ضرر اضرار تلف damage
خدش خدوش scratch
تاجير تاجرت تاجر استئجار استاجر يستاجر بيستاجر ايجار ايجارات rental
شبكه شبكات انترنت network internet
برنامج برامج برمجيات software application show program programme
عالي عاليه مرتفع مرتفعه high
قسط اقساط premium installment
بوليصه بوالص وثيقه تامين policy insurance
سكر سكرها سكروها تسكر انقفل اغلق closed
مشكله مشاكل ticket issue problem
استهلاك مستهلك consumption usage
حضور دوام attendance
اصل اصول asset
تفتيش inspection
رخصه رخص license licence
بنايه بنايات عماره عمارات مبني building
ارض اراضي land plot
كهرباء electricity electric
ماء مياه water
سرعه speed
مخاطره مخاطر risk
خطوره severity
وجبه وجبات meal
طبق اطباق dish
طاوله طاولات table
وصفه وصفات recipe prescription
مختبر مختبرات laboratory
حرج حرجه critical
منخفض منخفضه low
احمر حمراء red
ازرق زرقاء blue
اسود سوداء black
ابيض بيضاء white
اخضر خضراء green
المانيا germany german
فرنسا france french
تركيا turkey turkish
بريطانيا uk britain british
امريكا usa america american
ايطاليا italy italian
اسبانيا spain spanish
هند india indian
صين china chinese
سودان sudan
يمن yemen
ليبيا libya
تونس tunisia
جزائر algeria
مغرب morocco
جناح اجنحه سويت suite
مفرده سنجل single
مزدوجه دبل double
احد sunday
اثنين monday
ثلاثاء tuesday
اربعاء wednesday
خميس thursday
جمعه friday
سبت saturday
"""
# what kind of number a column holds, told by its name
MONEY = set("""راتب معاش اجر رسوم رسم مبلغ قيمه سعر ثمن تكلفه كلفه مصروف ايراد دخل ربح خصم ضريبه رصيد دين ايجار دفعه تبرع ميزانيه
    salary wage pay fee charge amount price cost expense revenue income profit discount tax balance debt rent payment donation budget paid value fare premium tuition""".split())
# adding these up says nothing, so a question without "total" gets the average
RATES = set("""سعر عمر سن علامه درجه نسبه معدل تقييم حراره ضغط سرعه خبره price age score mark grade gpa rate rating percent percentage ratio temperature speed experience""".split())
PREFIXES = ("وال", "بال", "فال", "كال", "هال", "عال", "ولل", "لل", "ال", "وب", "ول", "و", "ف", "ب", "ل")
SUFFIXES = ("يات", "ات", "يه", "ين", "ون", "تنا", "نا", "هم", "ها", "كم", "ه", "ي", "ت", "وا", "و")
_ARABIC = re.compile(r"[؀-ۿ]")


def is_arabic(word: str) -> bool:
    return bool(_ARABIC.search(word))


def _english_stem(word: str) -> str:
    for end, new in (("ies", "y"), ("sses", "ss"), ("xes", "x"), ("ches", "ch"), ("shes", "sh")):
        if word.endswith(end) and len(word) > len(end) + 1:
            return word[: -len(end)] + new
    return word[:-1] if word.endswith("s") and not word.endswith("ss") and len(word) > 3 else word


@lru_cache(maxsize=50_000)
def forms(word: str) -> FrozenSet[str]:
    """The word without what Arabic attaches to it: "بالأقسام" gives "اقسام"; English plurals give the singular."""
    word = normalize_arabic(word)
    if not is_arabic(word):
        return frozenset({word, _english_stem(word)})
    out = {word} | {word[len(p):] for p in PREFIXES if word.startswith(p) and (len(word) - len(p) >= 2 + (len(p) == 1) or word[len(p):] in ("حي", "خط", "صف", "سن"))}
    out |= {f[: -len(s)] for f in list(out) for s in SUFFIXES if f.endswith(s) and len(f) - len(s) >= 3}
    out |= {f[:-1] + "ه" for f in list(out) if f.endswith("ت") and len(f) >= 4 and f + "ها" in word + " " + word[1:]}  # "أولويتها" is "أولوية"
    return frozenset(out)


@lru_cache(maxsize=50_000)
def skeletons(word: str) -> FrozenSet[str]:
    """Consonants only, so broken plurals and verbs meet their noun: مواعيد = موعد، بينتهي = انتهاء."""
    word = normalize_arabic(word)
    if not is_arabic(word):
        return frozenset()
    starts = set(forms(word))
    starts |= {f[1:] for f in list(starts) if f[0] in "يتن" and len(f) >= 5}
    roots = {f[1:] for f in starts if (f[0] == "ت" and len(f) == 5 and f[3] == "ي") or (f[0] == "م" and len(f) == 4)}  # توزيع = وزع، محصل = تحصيل
    starts |= roots
    out = set()
    for f in starts:
        bare = re.sub(r"[اويءئؤ]", "", f)
        bare = re.sub(r"(.)\1", r"\1", bare)
        if len(bare) >= 3 or (len(bare) == 2 and (len(f) <= 4)):
            out.add(bare)
    return frozenset(out)


_GROUP_WORDS = [line.split() for line in _GROUPS.strip().splitlines()]
_SPELLING = {"مرضي": "مرضى", "انثي": "أنثى", "شكوي": "شكوى", "مبلغ": "المبلغ", "اسم": "الاسم"}
_LABEL_WORDS = {"name": "الاسم", "date": "تاريخ", "type": "نوع", "id": "رقم", "no": "رقم", "number": "رقم", "kg": "كغم", "code": "كود", "of": "", "the": ""}


def arabic_label(text: str) -> str:
    """"Shipping Fee" as "رسوم شحن", for screens in Arabic. Text with a word that is not known stays as it is."""
    words = [w for w in word_list(text)]
    if not words or any(is_arabic(w) for w in words):
        return text
    out = []
    for w in words:
        if w in _LABEL_WORDS:
            out.append(_LABEL_WORDS[w])
            continue
        group = min(meanings(w), default=None)
        if group is None:
            return text
        arabic = [g for g in _GROUP_WORDS[group] if is_arabic(g) and "_" not in g]
        plural = w != _english_stem(w) and len(arabic) > 1
        word = arabic[1 if plural else 0]
        word = re.sub(r"^ا(?=\w\wا\w$)", "أ", word) if plural else word  # أقسام، أطباء
        out.append(_SPELLING.get(word) if word in _SPELLING and len(words) == 1 or word in ("مرضي", "انثي", "شكوي") else re.sub(r"ه$", "ة", word))
    said = [w for w in reversed(out) if w]
    said = ["اسم" if w == "الاسم" and len(said) > 1 else w for w in said]  # "agent name"
    return " ".join(w for i, w in enumerate(said) if i == 0 or w != said[i - 1])  # "room room type"


_MEANING: Dict[str, Set[int]] = {}
for _number, _line in enumerate(_GROUPS.strip().splitlines()):
    for _word in _line.split():
        _MEANING.setdefault(normalize_arabic(_word).replace("_", " "), set()).add(_number)


@lru_cache(maxsize=50_000)
def meanings(word: str) -> FrozenSet[int]:
    """Numbers of the groups the word belongs to. The closest form wins, so "الرسوم" is never read as another word."""
    for form in sorted(forms(word), key=len, reverse=True):
        if form in _MEANING:
            return frozenset(_MEANING[form])
    return frozenset()


def similarity(asked: str, stored: str) -> float:
    """How surely two words mean the same thing: 1 the same word, 0 nothing in common."""
    a, b = forms(asked), forms(stored)
    if normalize_arabic(asked) == normalize_arabic(stored):
        return 1.0
    known, other = meanings(asked), meanings(stored)
    if known and other and not known & other:
        return 0.0  # both are known words, and they mean different things: "جنسية" is not "جنس"
    if a & b:
        return 0.95
    if known & other:
        return 0.85
    common = skeletons(asked) & skeletons(stored)
    return 0.0 if not common else 0.75 if max(map(len, common)) >= 3 else 0.6 if min(a, key=len)[-1:] == min(b, key=len)[-1:] else 0.0


def is_any(word: str, group: Set[str]) -> bool:
    return bool(forms(word) & group) or any(meanings(g) & meanings(word) for g in group if meanings(word))


def word_list(text: str) -> List[str]:
    text = normalize_arabic(str(text)).translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    text = re.sub(r"(?<=\d)[,،٬](?=\d{3}(?!\d))", "", text)
    text = re.sub(r"(?<=[؀-ۿ])(?=[a-z0-9])|(?<=[a-z0-9])(?=[؀-ۿ])", " ", text)
    return [t for t in re.sub(r"[^\w\s.]|\.(?!\d)|(?<!\d)\.", " ", text).replace("_", " ").split() if t]
