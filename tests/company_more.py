"""A hotel, a car workshop, a charity and a library, with questions checked by pandas.

The first run, before anything was changed for them, got 27 of these 37 right.
"""
import random

import pandas as pd
r=random.Random(2026)
days=pd.date_range("2025-09-01","2026-04-30")
# hotel, English database
rooms=pd.DataFrame([{"room_id":i,"room_no":100+i,"room_type":r.choice(["Single","Double","Suite"]),"floor":1+i%4,"nightly_rate":r.choice([35,50,90])} for i in range(1,31)])
guests=pd.DataFrame([{"guest_id":i,"full_name":f"Guest {i:03}","nationality":r.choice(["Jordan","Saudi Arabia","Germany","France"]),"passport_no":f"P{9000+i}"} for i in range(1,121)])
res=[]
for i in range(1,351):
    d=r.choice(days); n=r.randint(1,7); rm=r.randint(1,30)
    res.append({"reservation_id":i,"guest_id":r.randint(1,120),"room_id":rm,"check_in":str(d.date()),"check_out":str((d+pd.Timedelta(days=n)).date()),"nights":n,"total_amount":n*int(rooms.nightly_rate[rm-1]),"booking_status":r.choices(["Confirmed","Cancelled","No Show"],[8,2,1])[0]})
res=pd.DataFrame(res)
hj=res.merge(rooms,on="room_id").merge(guests,on="guest_id")
# car workshop, Arabic sheet
W=pd.DataFrame([{"رقم أمر العمل":500+i,"تاريخ الدخول":str(r.choice(days).date()),"رقم اللوحة":f"{r.randint(10,40)}-{r.randint(10000,99999)}","نوع السيارة":r.choice(["تويوتا","هيونداي","كيا","مرسيدس"]),"الفني":r.choice(["سليم","عماد","رائد"]),"نوع العطل":r.choice(["كهرباء","ميكانيك","دهان","غيار زيت"]),"أجرة اليد":r.randint(5,120),"قطع الغيار":r.randint(0,300),"حالة الأمر":r.choices(["جاهز","قيد التصليح","بانتظار قطع"],[6,2,1])[0]} for i in range(280)])
# charity, Arabic sheet
N=pd.DataFrame([{"رقم السند":i,"اسم المتبرع":f"متبرع {r.randint(1,70)}","تاريخ التبرع":str(r.choice(days).date()),"قيمة التبرع":r.choice([5,10,20,50,100,500]),"نوع التبرع":r.choice(["زكاة","صدقة","كفالة يتيم"]),"المحافظة":r.choice(["عمان","إربد","الكرك"])} for i in range(1,321)])
# library, Arabic database with links
bk=pd.DataFrame([{"رقم_الكتاب":i,"عنوان_الكتاب":f"كتاب {i}","المؤلف":f"مؤلف {r.randint(1,15)}","التصنيف":r.choice(["رواية","تاريخ","علوم","أطفال"]),"عدد_النسخ":r.randint(1,6)} for i in range(1,91)])
mb=pd.DataFrame([{"رقم_المشترك":i,"اسم_المشترك":f"مشترك {i}","نوع_الاشتراك":r.choice(["طالب","معلم","عام"])} for i in range(1,61)])
ln=[]
for i in range(1,401):
    d=r.choice(days); back=r.random()<.8
    ln.append({"رقم_الاعارة":i,"رقم_الكتاب":r.randint(1,90),"رقم_المشترك":r.randint(1,60),"تاريخ_الاعارة":str(d.date()),"تاريخ_الارجاع":str((d+pd.Timedelta(days=r.randint(2,30))).date()) if back else None,"الغرامة":r.choice([0,0,0,0.5,1,2])})
ln=pd.DataFrame(ln); lj=ln.merge(bk,on="رقم_الكتاب").merge(mb,on="رقم_المشترك")
DATA={"hotel":{"rooms":rooms,"guests":guests,"reservations":res},"library":{"الكتب":bk,"المشتركين":mb,"الاعارات":ln},"workshop":W,"charity":N}
m=lambda f,c,p: f[c].str.startswith(p)
Q=[
("hotel","كم حجز عنا؟",350),
("hotel","كم حجز ملغي؟",int((res.booking_status=="Cancelled").sum())),
("hotel","كم مجموع المبالغ بشهر 3؟",int(res[m(res,"check_in","2026-03")].total_amount.sum())),
("hotel","أكثر نوع غرف عليه حجوزات",hj.room_type.value_counts().idxmax()),
("hotel","كم ضيف من السعودية؟",int((guests.nationality=="Saudi Arabia").sum())),
("hotel","متوسط عدد الليالي للحجز",round(res.nights.mean(),2)),
("hotel","مجموع الحجوزات حسب الجنسية",hj.groupby("nationality").total_amount.sum().to_dict()),
("hotel","كم غرفة بالطابق الثاني؟",int((rooms.floor==2).sum())),
("hotel","مين أكثر ضيف دفع؟",hj.groupby("full_name").total_amount.sum().idxmax()),
("hotel","كم سويت عنا؟",int((rooms.room_type=="Suite").sum())),
("workshop","كم سيارة لسا قيد التصليح؟",int((W["حالة الأمر"]=="قيد التصليح").sum())),
("workshop","مجموع أجرة اليد لكل فني",W.groupby("الفني")["أجرة اليد"].sum().to_dict()),
("workshop","أكثر عطل بيجينا",W["نوع العطل"].value_counts().idxmax()),
("workshop","كم سيارة تويوتا دخلت بشهر 1؟",int(((W["نوع السيارة"]=="تويوتا")&m(W,"تاريخ الدخول","2026-01")).sum())),
("workshop","كم بعنا قطع غيار؟",int(W["قطع الغيار"].sum())),
("workshop","مين أشطر فني؟",W["الفني"].value_counts().idxmax()),
("workshop","متوسط أجرة اليد للكهرباء",round(W[W["نوع العطل"]=="كهرباء"]["أجرة اليد"].mean(),2)),
("workshop","كم أمر بانتظار قطع عند سليم؟",int(((W["الفني"]=="سليم")&(W["حالة الأمر"]=="بانتظار قطع")).sum())),
("workshop","نسبة السيارات الجاهزة",round((W["حالة الأمر"]=="جاهز").mean()*100,1)),
("charity","كم جمعنا تبرعات؟",int(N["قيمة التبرع"].sum())),
("charity","كم وصلنا زكاة؟",int(N[N["نوع التبرع"]=="زكاة"]["قيمة التبرع"].sum())),
("charity","مين أكثر واحد تبرع؟",N.groupby("اسم المتبرع")["قيمة التبرع"].sum().idxmax()),
("charity","كم متبرع عنا؟",int(N["اسم المتبرع"].nunique())),
("charity","التبرعات كل شهر",N.groupby(N["تاريخ التبرع"].str[:7])["قيمة التبرع"].sum().to_dict()),
("charity","أي محافظة أقل تبرعات؟",N.groupby("المحافظة")["قيمة التبرع"].sum().idxmin()),
("charity","كم تبرع فوق 100 دينار؟",int((N["قيمة التبرع"]>100).sum())),
("charity","قارن تبرعات شهر 2 مع شهر 3",{"شهر 2/2026":int(N[m(N,"تاريخ التبرع","2026-02")]["قيمة التبرع"].sum()),"شهر 3/2026":int(N[m(N,"تاريخ التبرع","2026-03")]["قيمة التبرع"].sum())}),
("library","كم كتاب عنا؟",90),
("library","كم كتاب لسا ما رجع؟",int(ln["تاريخ_الارجاع"].isna().sum())),
("library","أكثر كتاب انعار",lj["عنوان_الكتاب"].value_counts().idxmax()),
("library","مجموع الغرامات",float(ln["الغرامة"].sum())),
("library","كم إعارة للطلاب؟",int((lj["نوع_الاشتراك"]=="طالب").sum())),
("library","الإعارات حسب التصنيف",lj["التصنيف"].value_counts().to_dict()),
("library","كم رواية عنا؟",int((bk["التصنيف"]=="رواية").sum())),
("library","مين أكثر مشترك بيستعير؟",lj["اسم_المشترك"].value_counts().idxmax()),
("library","كم مشترك معلم؟",int((mb["نوع_الاشتراك"]=="معلم").sum())),
("library","كم نسخة عنا من كتب التاريخ؟",int(bk[bk["التصنيف"]=="تاريخ"]["عدد_النسخ"].sum())),
]
