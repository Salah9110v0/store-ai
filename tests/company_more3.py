"""A help desk, an electricity distributor, a training centre and an insurance office. First run before any change: 12 of 31 right."""
import random
import pandas as pd
r=random.Random(4242)
days=pd.date_range("2025-07-01","2026-06-30")
d=lambda: str(r.choice(days).date())
TK=pd.DataFrame([{"ticket_no":f"T-{i:04}","opened_at":d(),"requester":r.choice(["Finance","HR","Sales","Legal"]),"category":r.choice(["Network","Printer","Email","Software"]),"priority":r.choice(["High","Medium","Low"]),"assigned_to":r.choice(["Laith","Sara","Yousef"]),"hours_spent":r.randint(1,16),"is_closed":r.choice([1,1,1,0])} for i in range(1,381)])
subs=pd.DataFrame([{"رقم_الاشتراك":i,"اسم_المشترك":f"مشترك رقم {i}","نوع_العداد":r.choice(["منزلي","تجاري","صناعي"]),"المنطقة":r.choice(["ماركا","صويلح","الهاشمي"])} for i in range(1,71)])
bl=pd.DataFrame([{"رقم_الفاتورة":i,"رقم_الاشتراك":r.randint(1,70),"تاريخ_القراءة":d(),"الاستهلاك_كيلوواط":r.randint(80,900),"قيمة_الفاتورة":r.randint(8,160),"مسددة":r.choice(["نعم","نعم","لا"])} for i in range(1,421)])
bj=bl.merge(subs,on="رقم_الاشتراك")
TR=pd.DataFrame([{"اسم الدورة":r.choice(["إكسل","محاسبة","لغة إنجليزية","تصميم"]),"المدرب":r.choice(["منى","أيمن","رنا"]),"تاريخ البداية":d(),"عدد المسجلين":r.randint(5,30),"عدد الناجحين":r.randint(2,5),"رسوم الدورة":r.choice([40,60,100]),"القاعة":r.choice(["قاعة أ","قاعة ب"])} for _ in range(120)])
cl=pd.DataFrame([{"ClientID":i,"ClientName":f"Client {i}","Gender":r.choice(["M","F"]),"Age":r.randint(20,70)} for i in range(1,81)])
pol=pd.DataFrame([{"PolicyID":i,"ClientID":r.randint(1,80),"PolicyType":r.choice(["Car","Health","Life"]),"StartDate":d(),"Premium":r.choice([120,250,400,600])} for i in range(1,201)])
clm=pd.DataFrame([{"ClaimID":i,"PolicyID":r.randint(1,200),"ClaimDate":d(),"ClaimAmount":r.randint(50,3000),"ClaimStatus":r.choice(["Approved","Rejected","Pending"])} for i in range(1,151)])
pj=pol.merge(cl,on="ClientID"); cj=clm.merge(pj,on="PolicyID")
DATA={"helpdesk":TK,"electric":{"المشتركين":subs,"الفواتير":bl},"training":TR,"insurance":{"Clients":cl,"Policies":pol,"Claims":clm}}
m=lambda f,c,p: f[c].str.startswith(p)
Q=[
("helpdesk","كم تذكرة عنا؟",380),
("helpdesk","كم تذكرة لسا مفتوحة؟",int((TK.is_closed==0).sum())),
("helpdesk","كم تذكرة سكرها ليث؟",int(((TK.is_closed==1)&(TK.assigned_to=="Laith")).sum())),
("helpdesk","كم مشكلة طابعة صارت بشهر 1؟",int(((TK.category=="Printer")&m(TK,"opened_at","2026-01")).sum())),
("helpdesk","كم ساعة صرفت سارة؟",int(TK[TK.assigned_to=="Sara"].hours_spent.sum())),
("helpdesk","متوسط الساعات حسب الأولوية",TK.groupby("priority").hours_spent.mean().round(2).to_dict()),
("helpdesk","كم تذكرة أولويتها عالية؟",int((TK.priority=="High").sum())),
("electric","كم فاتورة مش مسددة؟",int((bl["مسددة"]=="لا").sum())),
("electric","كم قيمة الفواتير الغير مسددة؟",int(bl[bl["مسددة"]=="لا"]["قيمة_الفاتورة"].sum())),
("electric","مين أكثر مشترك استهلاك؟",bj.groupby("اسم_المشترك")["الاستهلاك_كيلوواط"].sum().idxmax()),
("electric","استهلاك كل منطقة",bj.groupby("المنطقة")["الاستهلاك_كيلوواط"].sum().to_dict()),
("electric","كم مشترك تجاري بصويلح؟",int(((subs["نوع_العداد"]=="تجاري")&(subs["المنطقة"]=="صويلح")).sum())),
("electric","متوسط فاتورة المنزلي",round(bj[bj["نوع_العداد"]=="منزلي"]["قيمة_الفاتورة"].mean(),2)),
("electric","نسبة الفواتير المسددة",round((bl["مسددة"]=="نعم").mean()*100,1)),
("training","كم دورة عملنا؟",120),
("training","مين المدرب اللي أعطى أكثر دورات؟",TR["المدرب"].value_counts().idxmax()),
("training","كم عدد المسجلين بشهر 10؟",int(TR[m(TR,"تاريخ البداية","2025-10")]["عدد المسجلين"].sum())),
("training","كم دورة أعطت رنا بقاعة ب؟",int(((TR["المدرب"]=="رنا")&(TR["القاعة"]=="قاعة ب")).sum())),
("training","عدد الناجحين لكل دورة",TR.groupby("اسم الدورة")["عدد الناجحين"].sum().to_dict()),
("insurance","كم بوليصة سيارات؟",int((pol.PolicyType=="Car").sum())),
("insurance","مجموع المطالبات الموافق عليها",int(clm[clm.ClaimStatus=="Approved"].ClaimAmount.sum())),
("insurance","كم مطالبة مرفوضة؟",int((clm.ClaimStatus=="Rejected").sum())),
("insurance","كم عميل عمره فوق 60؟",int((cl.Age>60).sum())),
("insurance","مجموع الأقساط حسب نوع التأمين",pol.groupby("PolicyType").Premium.sum().to_dict()),
("insurance","كم أنثى عنا؟",int((cl.Gender=="F").sum())),
("insurance","متوسط عمر العملاء",round(cl.Age.mean(),2)),
("insurance","مين أكثر عميل عنده مطالبات؟",cj.ClientName.value_counts().pipe(lambda n: n[n == n.max()]).to_dict()),
("insurance","كم بوليصة بدأت بسنة 2026؟",int(m(pol,"StartDate","2026").sum())),
]
