"""A call centre, a bakery, a farm and a delivery office. First run before any change: 13 of 32 right."""
import random
import pandas as pd
r=random.Random(77)
days=pd.date_range("2025-10-01","2026-05-31")
d=lambda: str(r.choice(days).date())
CC=pd.DataFrame([{"Call ID":i,"Call Date":d(),"Agent Name":r.choice(["Rami Saleh","Dana Odeh","Huda Nasser","Omar Zaid"]),"Call Type":r.choice(["Complaint","Inquiry","Sales"]),"Duration (min)":r.randint(1,45),"Resolved":r.choice(["Yes","Yes","No"]),"Customer Rating":r.randint(1,5)} for i in range(1,451)])
PR=pd.DataFrame([{"رقم التشغيلة":i,"تاريخ الانتاج":d(),"خط الانتاج":r.choice(["خط 1","خط 2","خط 3"]),"المنتج النهائي":r.choice(["خبز عربي","كعك","صمون","بسكوت"]),"الكمية المنتجة":r.randint(200,2000),"الكمية التالفة":r.randint(0,90),"المشرف":r.choice(["أبو أحمد","خليل","نادر"]),"ساعات العمل":r.randint(4,10)} for i in range(1,301)])
fields=pd.DataFrame([{"field_id":i,"field_name":f"حقل {i}","area_dunum":r.randint(5,60),"irrigation":r.choice(["تنقيط","رش"])} for i in range(1,16)])
crops=pd.DataFrame([{"crop_id":i+1,"crop_name":n} for i,n in enumerate(["بندورة","خيار","بطاطا","زيتون"])])
harv=pd.DataFrame([{"harvest_id":i,"field_id":r.randint(1,15),"crop_id":r.randint(1,4),"harvest_date":d(),"quantity_kg":r.randint(100,3000),"workers_count":r.randint(2,12),"revenue":r.randint(50,900)} for i in range(1,261)])
hj=harv.merge(fields,on="field_id").merge(crops,on="crop_id")
drv=pd.DataFrame([{"DrvID":i,"DrvName":n,"DrvCity":c} for i,(n,c) in enumerate([("محمود","عمان"),("زيد","الزرقاء"),("فارس","إربد"),("قصي","عمان")],1)])
zone=pd.DataFrame([{"ZoneID":i,"ZoneName":n} for i,n in enumerate(["شفا بدران","الجبيهة","مرج الحمام"],1)])
dl=pd.DataFrame([{"DlvID":i,"DrvID":r.randint(1,4),"ZoneID":r.randint(1,3),"DlvDate":d(),"DlvFee":r.choice([1.5,2,3]),"CODAmt":r.randint(5,150),"DlvStatus":r.choices(["تم التسليم","مرتجع","قيد التوصيل"],[8,2,1])[0]} for i in range(1,501)])
dj=dl.merge(drv,on="DrvID").merge(zone,on="ZoneID")
DATA={"calls":CC,"bakery":PR,"farm":{"fields":fields,"crops":crops,"harvests":harv},"delivery":{"Drv":drv,"Zones":zone,"Dlv":dl}}
m=lambda f,c,p: f[c].str.startswith(p)
Q=[
("calls","كم مكالمة استقبلنا؟",450),
("calls","كم شكوى إجتنا بشهر 4؟",int(((CC["Call Type"]=="Complaint")&m(CC,"Call Date","2026-04")).sum())),
("calls","مين أكثر موظف رد على مكالمات؟",CC["Agent Name"].value_counts().idxmax()),
("calls","متوسط مدة المكالمة",round(CC["Duration (min)"].mean(),2)),
("calls","متوسط تقييم كل موظف",CC.groupby("Agent Name")["Customer Rating"].mean().round(2).to_dict()),
("calls","كم مكالمة ما انحلت؟",int((CC["Resolved"]=="No").sum())),
("calls","نسبة المكالمات المحلولة",round((CC["Resolved"]=="Yes").mean()*100,1)),
("calls","أطول مكالمة كم دقيقة؟",int(CC["Duration (min)"].max())),
("calls","كم مكالمة تقييمها 5؟",int((CC["Customer Rating"]==5).sum())),
("bakery","كم أنتجنا كعك؟",int(PR[PR["المنتج النهائي"]=="كعك"]["الكمية المنتجة"].sum())),
("bakery","كم التالف بشهر 2؟",int(PR[m(PR,"تاريخ الانتاج","2026-02")]["الكمية التالفة"].sum())),
("bakery","أي خط إنتاجه أعلى؟",PR.groupby("خط الانتاج")["الكمية المنتجة"].sum().idxmax()),
("bakery","أكثر منتج فيه تالف",PR.groupby("المنتج النهائي")["الكمية التالفة"].sum().idxmax()),
("bakery","كم ساعة اشتغل خليل؟",int(PR[PR["المشرف"]=="خليل"]["ساعات العمل"].sum())),
("bakery","الإنتاج كل شهر",PR.groupby(PR["تاريخ الانتاج"].str[:7])["الكمية المنتجة"].sum().to_dict()),
("bakery","مين المشرف اللي عنده أقل تالف؟",PR.groupby("المشرف")["الكمية التالفة"].sum().idxmin()),
("bakery","كم تشغيلة على خط 2؟",int((PR["خط الانتاج"]=="خط 2").sum())),
("farm","كم كيلو بندورة قطفنا؟",int(hj[hj.crop_name=="بندورة"].quantity_kg.sum())),
("farm","أي حقل جاب أكثر إيراد؟",hj.groupby("field_name").revenue.sum().idxmax()),
("farm","كم حقل عنا؟",15),
("farm","كم مساحة الحقول اللي ريها تنقيط؟",int(fields[fields.irrigation=="تنقيط"].area_dunum.sum())),
("farm","الإيراد حسب المحصول",hj.groupby("crop_name").revenue.sum().to_dict()),
("farm","أكبر حقل",fields.sort_values("area_dunum").field_name.iloc[-1]),
("farm","كم دخلنا من الزيتون بشهر 11؟",int(hj[(hj.crop_name=="زيتون")&m(hj,"harvest_date","2025-11")].revenue.sum())),
("farm","متوسط عدد العمال بالقطفة",round(harv.workers_count.mean(),2)),
("delivery","كم طلب وصل محمود؟",int(((dj.DrvName=="محمود")&(dj.DlvStatus=="تم التسليم")).sum())),
("delivery","كم طلب رجع؟",int((dl.DlvStatus=="مرتجع").sum())),
("delivery","مجموع أجور التوصيل",float(dl.DlvFee.sum())),
("delivery","أكثر منطقة عليها توصيل",dj.ZoneName.value_counts().idxmax()),
("delivery","كم توصيلة عالجبيهة بشهر 3؟",int(((dj.ZoneName=="الجبيهة")&m(dj,"DlvDate","2026-03")).sum())),
("delivery","كم سائق من عمان؟",2),
("delivery","التوصيلات حسب السائق",dj.DrvName.value_counts().to_dict()),
]
