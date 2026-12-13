"""A car rental, a kindergarten, a building site and a software company. First run before any change: 16 of 30 right."""
import random
import pandas as pd
r=random.Random(99173)
days=pd.date_range("2025-08-01","2026-07-31")
d=lambda: str(r.choice(days).date())
cars=pd.DataFrame([{"CarID":i,"PlateNo":f"{r.randint(10,50)}-{10000+i}","Make":r.choice(["Kia","Toyota","BMW"]),"ModelYear":r.randint(2015,2024),"DailyRate":r.choice([20,30,55]),"Available":r.choice([0,1])} for i in range(1,41)])
cust=pd.DataFrame([{"CustID":i,"CustName":n} for i,n in enumerate(["Khaled Mansour","Rana Haddad","Tareq Aziz","Lina Shami","Bilal Omari"],1)])
rent=pd.DataFrame([{"RentID":i,"CarID":r.randint(1,40),"CustID":r.randint(1,5),"PickupDate":d(),"Days":r.randint(1,14),"TotalCost":r.randint(40,700),"Damage":r.choice(["None","None","Scratch","Accident"])} for i in range(1,301)])
rj=rent.merge(cars,on="CarID").merge(cust,on="CustID")
KG=pd.DataFrame([{"اسم الطفل":f"طفل {i}","العمر":r.randint(3,6),"الصف":r.choice(["بستان","تمهيدي","روضة"]),"المعلمة":r.choice(["هبة","سوسن","رولا"]),"القسط السنوي":r.choice([500,650,800]),"المدفوع":r.randint(0,500),"الباص":r.choice(["نعم","لا"]),"الحساسية":r.choice(["لا يوجد","حليب","مكسرات"])} for i in range(1,141)])
WK=pd.DataFrame([{"التاريخ":d(),"الموقع":r.choice(["فيلا دابوق","عمارة خلدا","مدرسة السلط"]),"البند":r.choice(["حديد","اسمنت","بلاط","دهان"]),"الكمية":r.randint(1,60),"الوحدة":"طن","سعر الوحدة":r.randint(5,90),"المورد":r.choice(["مصنع الشمال","شركة البناء"])} for _ in range(260)])
WK["الإجمالي"]=WK["الكمية"]*WK["سعر الوحدة"]
dev=pd.DataFrame([{"id":i,"full_name":n,"title":t} for i,(n,t) in enumerate([("Hani Qasem","Backend"),("Salma Issa","Frontend"),("Fadi Nimr","Backend"),("Noor Taha","QA")],1)])
prj=pd.DataFrame([{"id":i,"name":n,"client":c} for i,(n,c) in enumerate([("Wallet App","Bank"),("Shop Site","Retail"),("HR Portal","Gov")],1)])
tl=pd.DataFrame([{"id":i,"developer_id":r.randint(1,4),"project_id":r.randint(1,3),"log_date":d(),"hours":r.randint(1,9),"billable":r.choice([1,1,0]),"work_type":r.choice(["Bug","Feature","Meeting"])} for i in range(1,501)])
tj=tl.merge(dev,left_on="developer_id",right_on="id").merge(prj,left_on="project_id",right_on="id")
DATA={"rental":{"Cars":cars,"Customers":cust,"Rentals":rent},"kinder":KG,"site":WK,"software":{"developers":dev,"projects":prj,"time_logs":tl}}
m=lambda f,c,p: f[c].str.startswith(p)
top=lambda s: s[s==s.max()].to_dict() if (s==s.max()).sum()>1 else s.idxmax()
Q=[
("rental","كم سيارة عنا؟",40),
("rental","كم سيارة متاحة؟",int((cars.Available==1).sum())),
("rental","كم مرة تأجرت سيارات كيا؟",int((rj.Make=="Kia").sum())),
("rental","مجموع الإيجارات بشهر 12",int(rent[m(rent,"PickupDate","2025-12")].TotalCost.sum())),
("rental","مين أكثر زبون بيستأجر؟",top(rj.CustName.value_counts())),
("rental","كم دفع خالد منصور؟",int(rj[rj.CustName=="Khaled Mansour"].TotalCost.sum())),
("rental","كم تأجير صار فيه حادث؟",int((rent.Damage=="Accident").sum())),
("rental","متوسط أيام الإيجار",round(rent.Days.mean(),2)),
("rental","أجدد سيارة موديل كم؟",int(cars.ModelYear.max())),
("kinder","كم طفل عنا؟",140),
("kinder","كم طفل عند المعلمة هبة؟",int((KG["المعلمة"]=="هبة").sum())),
("kinder","كم طفل مشترك بالباص؟",int((KG["الباص"]=="نعم").sum())),
("kinder","كم مجموع الأقساط؟",int(KG["القسط السنوي"].sum())),
("kinder","كم المدفوع من صف التمهيدي؟",int(KG[KG["الصف"]=="تمهيدي"]["المدفوع"].sum())),
("kinder","كم طفل عمره 4 سنين؟",int((KG["العمر"]==4).sum())),
("kinder","مين الأطفال اللي عندهم حساسية مكسرات؟",("rows",int((KG["الحساسية"]=="مكسرات").sum()))),
("kinder","عدد الأطفال بكل صف",KG["الصف"].value_counts().to_dict()),
("kinder","متوسط عمر أطفال الروضة",round(KG[KG["الصف"]=="روضة"]["العمر"].mean(),2)),
("site","كم كلفنا الحديد؟",int(WK[WK["البند"]=="حديد"]["الإجمالي"].sum())),
("site","كم طن اسمنت استعملنا بفيلا دابوق؟",int(WK[(WK["البند"]=="اسمنت")&(WK["الموقع"]=="فيلا دابوق")]["الكمية"].sum())),
("site","أكثر موقع صرفنا عليه",WK.groupby("الموقع")["الإجمالي"].sum().idxmax()),
("site","التكلفة حسب المورد",WK.groupby("المورد")["الإجمالي"].sum().to_dict()),
("site","كم صرفنا بشهر 5 على البلاط؟",int(WK[m(WK,"التاريخ","2026-05")&(WK["البند"]=="بلاط")]["الإجمالي"].sum())),
("site","متوسط سعر طن الحديد",round(WK[WK["البند"]=="حديد"]["سعر الوحدة"].mean(),2)),
("software","كم ساعة اشتغلت سلمى؟",int(tj[tj.full_name=="Salma Issa"].hours.sum())),
("software","الساعات على كل مشروع",tj.groupby("name").hours.sum().to_dict()),
("software","كم ساعة اجتماعات بشهر 2؟",int(tl[(tl.work_type=="Meeting")&m(tl,"log_date","2026-02")].hours.sum())),
("software","مين أكثر مبرمج اشتغل ساعات؟",tj.groupby("full_name").hours.sum().idxmax()),
("software","كم مشروع عنا؟",3),
]
