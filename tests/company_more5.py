"""A dental lab, an airline desk, a water distributor and radio ads. First run before any change: 17 of 30 right."""
import random
import pandas as pd
r=random.Random(31337)
days=pd.date_range("2025-09-01","2026-08-31")
d=lambda: str(r.choice(days).date())
LB=pd.DataFrame([{"رقم الحالة":i,"تاريخ الاستلام":d(),"اسم الطبيب":r.choice(["د. نادر","د. ميساء","د. وائل"]),"نوع العمل":r.choice(["تلبيس زيركون","جسر","طقم كامل","تقويم"]),"عدد الأسنان":r.randint(1,14),"السعر":r.randint(20,400),"المدفوع":r.randint(0,20),"الفني المسؤول":r.choice(["أنس","ضياء"]),"تم التسليم":r.choice(["نعم","نعم","لا"])} for i in range(1,241)])
tk=pd.DataFrame([{"TicketNo":i,"PassengerName":f"Pax {r.randint(1,90)}","FlightID":r.randint(1,6),"IssueDate":d(),"Fare":r.randint(60,700),"SeatClass":r.choice(["Economy","Economy","Business"]),"Bags":r.randint(0,3)} for i in range(1,421)])
fl=pd.DataFrame([{"FlightID":i,"FlightCode":f"RJ{100+i}","Dest":c} for i,c in enumerate(["Dubai","Cairo","London","Riyadh","Istanbul","Paris"],1)])
fj=tk.merge(fl,on="FlightID")
WT=pd.DataFrame([{"تاريخ التوزيع":d(),"السائق":r.choice(["أبو علي","حمزة","مصعب"]),"الحي":r.choice(["النصر","الياسمين","نزال"]),"عدد الجالونات":r.randint(5,60),"سعر الجالون":0.75,"المبلغ المحصل":r.randint(3,45),"جالونات راجعة":r.randint(0,6)} for _ in range(310)])
AD=pd.DataFrame([{"Advertiser":r.choice(["Zain","Orange","Umniah","Arab Bank"]),"Air Date":d(),"Show":r.choice(["Morning Drive","News Hour","Sports Talk"]),"Seconds":r.choice([15,30,60]),"Rate JOD":r.choice([40,75,120]),"Sales Rep":r.choice(["Ghada","Mutaz"])} for _ in range(330)])
DATA={"lab":LB,"airline":{"Tickets":tk,"Flights":fl},"water":WT,"إعلانات الراديو":AD}
m=lambda f,c,p: f[c].str.startswith(p)
def top(s,low=False):
    b=s.min() if low else s.max(); return s[s==b].to_dict() if (s==b).sum()>1 else (s.idxmin() if low else s.idxmax())
Q=[
("lab","كم حالة استلمنا بشهر 3؟",int(m(LB,"تاريخ الاستلام","2026-03").sum())),
("lab","كم حالة لسا ما تسلمت؟",int((LB["تم التسليم"]=="لا").sum())),
("lab","مين أكثر دكتور بيبعتلنا شغل؟",top(LB["اسم الطبيب"].value_counts())),
("lab","مجموع الأسعار لكل دكتور",LB.groupby("اسم الطبيب")["السعر"].sum().to_dict()),
("lab","كم حالة تقويم عند أنس؟",int(((LB["نوع العمل"]=="تقويم")&(LB["الفني المسؤول"]=="أنس")).sum())),
("lab","أعلى سعر لجسر",int(LB[LB["نوع العمل"]=="جسر"]["السعر"].max())),
("lab","كم دفع د. وائل؟",int(LB[LB["اسم الطبيب"]=="د. وائل"]["المدفوع"].sum())),
("airline","كم تذكرة لدبي؟",int((fj.Dest=="Dubai").sum())),
("airline","كم تذكرة بزنس بعنا؟",int((tk.SeatClass=="Business").sum())),
("airline","أكثر وجهة مطلوبة",top(fj.Dest.value_counts())),
("airline","إيراد كل وجهة",fj.groupby("Dest").Fare.sum().to_dict()),
("airline","كم شنطة مع المسافرين؟",int(tk.Bags.sum())),
("airline","كم رحلة عنا؟",6),
("airline","مبيعات التذاكر كل شهر",tk.groupby(tk.IssueDate.str[:7]).Fare.sum().to_dict()),
("water","كم جالون وزعنا بشهر 7؟",int(WT[m(WT,"تاريخ التوزيع","2026-07")]["عدد الجالونات"].sum())),
("water","كم حصل حمزة مصاري؟",int(WT[WT["السائق"]=="حمزة"]["المبلغ المحصل"].sum())),
("water","أي حي بياخذ جالونات أكثر؟",top(WT.groupby("الحي")["عدد الجالونات"].sum())),
("water","كم جالون رجع؟",int(WT["جالونات راجعة"].sum())),
("water","مجموع التحصيل حسب السائق",WT.groupby("السائق")["المبلغ المحصل"].sum().to_dict()),
("water","كم توزيعة عملنا بحي نزال؟",int((WT["الحي"]=="نزال").sum())),
("water","أقل سائق تحصيل",top(WT.groupby("السائق")["المبلغ المحصل"].sum(),True)),
("إعلانات الراديو","كم إعلان لزين؟",int((AD.Advertiser=="Zain").sum())),
("إعلانات الراديو","كم دخلنا من الإعلانات؟",int(AD["Rate JOD"].sum())),
("إعلانات الراديو","مين أكثر معلن دفع؟",top(AD.groupby("Advertiser")["Rate JOD"].sum())),
("إعلانات الراديو","كم إعلان جابت غادة؟",int((AD["Sales Rep"]=="Ghada").sum())),
("إعلانات الراديو","الإيراد حسب البرنامج",AD.groupby("Show")["Rate JOD"].sum().to_dict()),
("إعلانات الراديو","كم إعلان بشهر 4 لأورنج؟",int(((AD.Advertiser=="Orange")&m(AD,"Air Date","2026-04")).sum())),
]
