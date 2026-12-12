"""One small shop written in the database layouts that different shop programs use. The right answers are known."""
import datetime as dt
import random
import sqlite3
import uuid

import pandas as pd

GROUPS = ["ألبان", "حبوب", "مشروبات", "زيوت"]
ITEMS = pd.DataFrame(
    [(1, "6001", "حليب نيدو 900غ", 1, 4.25, 5.5, 10), (2, "6002", "رز بسمتي 5كغ", 2, 6.0, 7.75, 10), (3, "6003", "سكر 1كغ", 2, 0.5, 0.65, 20),
     (4, "6004", "شاي ليبتون", 3, 2.0, 2.9, 10), (5, "6005", "زيت ذرة 1.8ل", 4, 3.1, 4.0, 10), (6, "6006", "قهوة العميد", 3, 3.5, 4.75, 10)],
    columns=["id", "code", "name", "group", "cost", "price", "min"])
CUSTOMERS = ["زبون نقدي", "أحمد علي", "سارة خليل"]
EMPLOYEES = ["محمود سالم", "رنا عيسى"]
BRANCHES = ["فرع عمان", "فرع إربد"]
SUPPLIERS = ["شركة الأمل", "مؤسسة النخبة"]
PAYMENTS = ["نقدي", "فيزا"]


def build_shop():
    """(invoices, lines): sales, returns and purchases with a discount written on the whole invoice."""
    rnd, heads, lines, number, day = random.Random(11), [], [], 0, dt.date(2026, 1, 2)
    while day <= dt.date(2026, 6, 29):
        for kind in ["sale"] * rnd.randint(1, 3) + (["return"] if rnd.random() < 0.06 else []) + (["purchase"] if rnd.random() < 0.15 else []):
            number += 1
            picked = ITEMS.sample(rnd.randint(1, 3), random_state=rnd.randint(0, 10**6))
            gross = 0.0
            for _, it in picked.iterrows():
                qty = rnd.randint(1, 6) if kind == "sale" else 1 if kind == "return" else 24
                price = it["price"] if kind != "purchase" else it["cost"]
                lines.append((len(lines) + 1, number, int(it["id"]), qty, price, round(qty * price, 2)))
                gross += qty * price
            discount = round(gross * 0.1, 2) if kind == "sale" and rnd.random() < 0.2 else 0.0
            heads.append((number, kind, day.isoformat(), rnd.randint(1, 3), rnd.randint(1, 2), rnd.randint(1, 2), rnd.randint(1, 2),
                          rnd.randint(1, 2), round(gross, 2), discount, round(gross - discount, 2)))
        day += dt.timedelta(days=1)
    return (pd.DataFrame(heads, columns=["id", "kind", "date", "customer", "employee", "branch", "payment", "supplier", "total", "discount", "net"]),
            pd.DataFrame(lines, columns=["id", "invoice", "item", "qty", "price", "total"]))


HEADS, LINES = build_shop()
STOCK = {1: 40, 2: 4, 3: 0, 4: 75, 5: 33, 6: 12}
_sold = HEADS[HEADS["kind"] != "purchase"].assign(sign=lambda d: d["kind"].map({"sale": 1, "return": -1}))
_lines = LINES.merge(_sold, left_on="invoice", right_on="id", suffixes=("", "_h")).merge(ITEMS, left_on="item", right_on="id", suffixes=("", "_i"))
_lines["net_line"] = _lines["total"] * _lines["net"] / _lines["total_h"] * _lines["sign"]
_lines["units"] = _lines["qty"] * _lines["sign"]
TRUTH = {
    "sales": round(float((_sold["net"] * _sold["sign"]).sum()), 2),
    "june": round(float((_sold["net"] * _sold["sign"])[_sold["date"] >= "2026-06-01"].sum()), 2),
    "invoices": int((HEADS["kind"] == "sale").sum()),
    "units": int(_lines["units"].sum()),
    "profit": round(float((_lines["net_line"] - _lines["units"] * _lines["cost"]).sum()), 2),
    "top_item": _lines.groupby("name")["units"].sum().idxmax(),
    "branch": _lines.groupby("branch")["net_line"].sum().rename(lambda i: BRANCHES[i - 1]).round(2).to_dict(),
    "employee": _lines.groupby("employee")["net_line"].sum().rename(lambda i: EMPLOYEES[i - 1]).round(2).to_dict(),
    "customer": _lines.groupby("customer")["net_line"].sum().rename(lambda i: CUSTOMERS[i - 1]).round(2).to_dict(),
    "group": _lines.groupby("group")["net_line"].sum().rename(lambda i: GROUPS[i - 1]).round(2).to_dict(),
}


def names(values, *cols, start=1):
    return pd.DataFrame([(i, v) for i, v in enumerate(values, start)], columns=list(cols))


def pick(frame, **cols):
    """Columns of `frame` renamed: new name = old name."""
    return frame[list(cols.values())].set_axis(list(cols), axis=1)


def save(path, tables, links=(), journal=""):
    """links: (table, column, other table, other column) written as real foreign keys."""
    con = sqlite3.connect(path)
    if journal:
        con.execute(f"PRAGMA journal_mode={journal}")
    for name, frame in tables.items():
        own = [l for l in links if l[0] == name]
        if own:
            kinds = {"i": "INTEGER", "f": "REAL"}
            cols = ", ".join(f"[{c}] {kinds.get(frame[c].dtype.kind, 'TEXT')}" for c in frame.columns)
            keys = "".join(f", FOREIGN KEY([{c}]) REFERENCES [{t}]([{k}])" for _, c, t, k in own)
            con.execute(f"CREATE TABLE [{name}] ({cols}{keys})")
            frame.to_sql(name, con, if_exists="append", index=False)
        else:
            frame.to_sql(name, con, index=False)
    con.commit()
    con.close()


def _of(kind):
    heads = HEADS[HEADS["kind"] == kind]
    return heads, LINES[LINES["invoice"].isin(heads["id"])]


def english(path):
    """Usual English program: sales, purchases and returns each in their own tables, with foreign keys."""
    sales, sale_lines = _of("sale")
    buys, buy_lines = _of("purchase")
    back, back_lines = _of("return")
    head = dict(InvoiceID="id", InvoiceDate="date", CustomerID="customer", UserID="employee", BranchID="branch", PaymentTypeID="payment", SubTotal="total", Discount="discount", NetTotal="net")
    line = dict(ID="id", InvoiceID="invoice", ItemID="item", Quantity="qty", UnitPrice="price", LineTotal="total")
    save(path, {
        "Items": pick(ITEMS, ItemID="id", Barcode="code", ItemName="name", CategoryID="group", PurchasePrice="cost", SalePrice="price", ReorderLevel="min").assign(QtyOnHand=ITEMS["id"].map(STOCK)),
        "Categories": names(GROUPS, "CategoryID", "CategoryName"), "Customers": names(CUSTOMERS, "CustomerID", "CustomerName").assign(Phone="0791234567"),
        "Users": names(EMPLOYEES, "UserID", "FullName").assign(Password="x"), "Branches": names(BRANCHES, "BranchID", "BranchName"),
        "Suppliers": names(SUPPLIERS, "SupplierID", "SupplierName"), "PaymentTypes": names(PAYMENTS, "PaymentTypeID", "Name"),
        "SalesInvoices": pick(sales, **head), "SalesInvoiceDetails": pick(sale_lines, **line),
        "PurchaseInvoices": pick(buys, PurchaseID="id", PurchaseDate="date", SupplierID="supplier", Total="net"),
        "PurchaseDetails": pick(buy_lines, ID="id", PurchaseID="invoice", ItemID="item", Quantity="qty", Cost="price", Total="total"),
        "SalesReturns": pick(back, ReturnID="id", ReturnDate="date", CustomerID="customer", UserID="employee", BranchID="branch", Total="net"),
        "SalesReturnDetails": pick(back_lines, ID="id", ReturnID="invoice", ItemID="item", Quantity="qty", UnitPrice="price", LineTotal="total"),
        "AuditLog": pd.DataFrame({"LogID": range(900), "LogDate": "2026-02-02", "Action": "login", "UserID": 1}),
    }, links=[("SalesInvoiceDetails", "InvoiceID", "SalesInvoices", "InvoiceID"), ("SalesInvoiceDetails", "ItemID", "Items", "ItemID"),
              ("SalesInvoices", "CustomerID", "Customers", "CustomerID")])


def abbreviated(path):
    """Old program with short names, no foreign keys and the stock of every store in its own table."""
    sales, sale_lines = _of("sale")
    back, back_lines = _of("return")
    buys, buy_lines = _of("purchase")
    half = pd.concat([pd.DataFrame({"ItmNo": ITEMS["id"], "StrNo": s, "QtyBal": ITEMS["id"].map(STOCK) if s == 1 else 0}) for s in (1, 2)])
    head = dict(InvNo="id", InvDt="date", CustNo="customer", EmpNo="employee", StrNo="branch", PayTyp="payment", TotAmt="total", DiscAmt="discount", NetAmt="net")
    line = dict(InvNo="invoice", ItmNo="item", Qty="qty", Prc="price", Amt="total")
    save(path, {
        "tblItm": pick(ITEMS, ItmNo="id", Barcd="code", ItmNm="name", GrpNo="group", CstPrc="cost", SlsPrc="price", MinQty="min"),
        "tblGrp": names(GROUPS, "GrpNo", "GrpNm"), "tblCust": names(CUSTOMERS, "CustNo", "CustNm"), "tblEmp": names(EMPLOYEES, "EmpNo", "EmpNm"),
        "tblStr": names(BRANCHES, "StrNo", "StrNm"), "tblItmBal": half,
        "tblSlsH": pick(sales, **head), "tblSlsD": pick(sale_lines, **line), "tblSlsRetH": pick(back, **head), "tblSlsRetD": pick(back_lines, **line),
        "tblPurH": pick(buys, InvNo="id", InvDt="date", SuppNo="supplier", NetAmt="net"), "tblPurD": pick(buy_lines, **line),
        "tblTmpSlsD": pick(sale_lines.head(3), **line),
    })


def arabic(path):
    """Arabic table and column names, dates written day first as text."""
    sales, sale_lines = _of("sale")
    sales = sales.assign(date=[dt.date.fromisoformat(d).strftime("%d/%m/%Y") for d in sales["date"]])
    back, back_lines = _of("return")
    back = back.assign(date=[dt.date.fromisoformat(d).strftime("%d/%m/%Y") for d in back["date"]])
    buys, buy_lines = _of("purchase")
    head = {"رقم_الفاتورة": "id", "التاريخ": "date", "رقم_الزبون": "customer", "رقم_الموظف": "employee", "رقم_الفرع": "branch", "المجموع": "total", "الخصم": "discount", "الصافي": "net"}
    line = {"رقم_الفاتورة": "invoice", "رقم_المادة": "item", "الكمية": "qty", "السعر": "price", "الإجمالي": "total"}
    save(path, {
        "المواد": pick(ITEMS, **{"رقم_المادة": "id", "الباركود": "code", "اسم_المادة": "name", "رقم_المجموعة": "group", "سعر_الشراء": "cost", "سعر_البيع": "price", "الحد_الأدنى": "min"}).assign(**{"الرصيد": ITEMS["id"].map(STOCK)}),
        "المجموعات": names(GROUPS, "رقم_المجموعة", "اسم_المجموعة"), "الزبائن": names(CUSTOMERS, "رقم_الزبون", "اسم_الزبون"),
        "الموظفين": names(EMPLOYEES, "رقم_الموظف", "اسم_الموظف"), "الفروع": names(BRANCHES, "رقم_الفرع", "اسم_الفرع"),
        "فواتير_البيع": pick(sales, **head), "تفاصيل_فواتير_البيع": pick(sale_lines, **line),
        "مرتجعات_البيع": pick(back, **head), "تفاصيل_مرتجعات_البيع": pick(back_lines, **line),
        "فواتير_الشراء": pick(buys, **{"رقم_الفاتورة": "id", "التاريخ": "date", "رقم_المورد": "supplier", "الصافي": "net"}), "تفاصيل_فواتير_الشراء": pick(buy_lines, **line),
    })


def one_bill_table(path):
    """Accounting program: every document in one table with its type, keys are GUIDs."""
    rnd = random.Random(1)
    guid = lambda n: [str(uuid.UUID(int=rnd.getrandbits(128))) for _ in range(n)]  # noqa: E731
    mats, bills, groups, parties, stores, types = guid(6), guid(len(HEADS)), guid(4), guid(5), guid(2), guid(3)
    kinds = ["purchase", "sale", "return"]
    save(path, {
        "mt000": pick(ITEMS, Number="id", Name="name", Code="code", AvgPrice="cost", Retail="price").assign(GUID=mats, GroupGUID=[groups[g - 1] for g in ITEMS["group"]], Qty=ITEMS["id"].map(STOCK)),
        "gr000": pd.DataFrame({"GUID": groups, "Code": range(4), "Name": GROUPS}),
        "cu000": pd.DataFrame({"GUID": parties, "CustomerName": CUSTOMERS + SUPPLIERS}),
        "st000": pd.DataFrame({"GUID": stores, "Code": [1, 2], "Name": BRANCHES}),
        "bt000": pd.DataFrame({"GUID": types, "Name": ["مشتريات", "مبيعات", "مرتجع مبيعات"], "LatinName": ["Purchase", "Sales", "Sales Return"]}),
        "bu000": pd.DataFrame({"GUID": bills, "Number": HEADS["id"], "TypeGUID": [types[kinds.index(k)] for k in HEADS["kind"]], "Date": HEADS["date"] + " 00:00:00",
                               "CustGUID": [parties[(3 + s - 1) if k == "purchase" else c - 1] for k, s, c in zip(HEADS["kind"], HEADS["supplier"], HEADS["customer"])],
                               "StoreGUID": [stores[b - 1] for b in HEADS["branch"]], "Total": HEADS["total"], "TotalDisc": HEADS["discount"]}),
        "bi000": pd.DataFrame({"GUID": guid(len(LINES)), "ParentGUID": [bills[i - 1] for i in LINES["invoice"]], "MatGUID": [mats[i - 1] for i in LINES["item"]], "Qty": LINES["qty"], "Price": LINES["price"]}),
    })


def odoo_like(path):
    """Snake case, the item name one step further away, cancelled orders and a state column."""
    sales, sale_lines = _of("sale")
    back, back_lines = _of("return")
    both, both_lines = pd.concat([sales, back]), pd.concat([sale_lines, back_lines])
    sign = both.set_index("id")["kind"].map({"sale": 1, "return": -1})
    draft = pd.DataFrame({"id": [9001, 9002], "name": ["POS/9001", "POS/9002"], "date_order": "2026-06-20 10:00:00", "partner_id": 1, "user_id": 1, "state": ["cancel", "cancelled"], "amount_total": 5000.0})
    orders = pd.DataFrame({"id": both["id"], "name": [f"POS/{i:05d}" for i in both["id"]], "date_order": both["date"] + " 13:30:00", "partner_id": both["customer"], "user_id": both["employee"],
                           "state": "done", "amount_total": both["net"] * both["kind"].map({"sale": 1, "return": -1})})
    lines = pd.DataFrame({"id": both_lines["id"], "order_id": both_lines["invoice"], "product_id": both_lines["item"] + 100, "qty": both_lines["qty"] * both_lines["invoice"].map(sign), "price_unit": both_lines["price"],
                          "price_subtotal": both_lines["total"] * both_lines["invoice"].map(sign)})
    save(path, {
        "product_template": pick(ITEMS, id="id", name="name", categ_id="group", list_price="price", standard_price="cost"),
        "product_product": pd.DataFrame({"id": ITEMS["id"] + 100, "product_tmpl_id": ITEMS["id"], "default_code": ITEMS["code"], "active": 1}),
        "product_category": names(GROUPS, "id", "name"), "res_partner": names(CUSTOMERS, "id", "name"), "res_users": names(EMPLOYEES, "id", "login"),
        "pos_order": pd.concat([orders, draft]), "pos_order_line": lines,
        "stock_quant": pd.DataFrame({"id": range(6), "product_id": ITEMS["id"] + 100, "quantity": ITEMS["id"].map(STOCK)}),
    })


def one_flat_table(path):
    """Everything in one table, with a program's own names."""
    sales = HEADS[HEADS["kind"] == "sale"]
    flat = LINES.merge(sales, left_on="invoice", right_on="id", suffixes=("", "_h")).merge(ITEMS, left_on="item", right_on="id", suffixes=("", "_i"))
    flat["group_name"], flat["cust"] = flat["group"].map(lambda i: GROUPS[i - 1]), flat["customer"].map(lambda i: CUSTOMERS[i - 1])
    flat["net_line"] = (flat["total"] * flat["net"] / flat["total_h"]).round(4)
    save(path, {"tblInvDetails": pick(flat, InvNo="invoice", InvDate="date", CustName="cust", ItemName="name", GroupName="group_name", Qty="qty", Price="price", NetTotal="net_line")})


def hr(path):
    """Not a shop at all."""
    rnd = random.Random(3)
    people = [(i, f"موظف {i}", rnd.randint(1, 3), rnd.choice([450, 600, 800, 1200]), f"20{rnd.randint(18, 25)}-0{rnd.randint(1, 9)}-15") for i in range(1, 61)]
    save(path, {"departments": names(["المحاسبة", "الصيانة", "تكنولوجيا المعلومات"], "dept_id", "dept_name"),
                "employees": pd.DataFrame(people, columns=["emp_id", "full_name", "dept_id", "salary", "hire_date"])})


SHOPS = {"english": english, "abbreviated": abbreviated, "arabic": arabic, "one_bill_table": one_bill_table, "odoo_like": odoo_like}


# ---- public designs that many programs copy: Northwind, Chinook, OpenCart, AdventureWorks, Sakila. Sales only.
sales, sl = _of("sale")
frac = (sales.set_index("id")["discount"] / sales.set_index("id")["total"]).round(2)
SALES_ONLY = round(float(sales["net"].sum()), 2)
SALES_GROSS = round(float(sales["total"].sum()), 2)
first, last = ["زبون", "أحمد", "سارة"], ["نقدي", "علي", "خليل"]


def northwind(p):
    save(p, {
        "Orders": pd.DataFrame({"OrderID": sales["id"], "CustomerID": sales["customer"].map(lambda i: f"CUST{i}"), "EmployeeID": sales["employee"], "OrderDate": sales["date"] + " 00:00:00",
                                "RequiredDate": sales["date"], "ShippedDate": sales["date"], "ShipVia": 1, "Freight": 3.2, "ShipName": "x", "ShipCity": "Amman", "ShipCountry": "Jordan"}),
        "Order Details": pd.DataFrame({"OrderID": sl["invoice"], "ProductID": sl["item"], "UnitPrice": sl["price"], "Quantity": sl["qty"], "Discount": sl["invoice"].map(frac)}),
        "Products": pd.DataFrame({"ProductID": ITEMS["id"], "ProductName": ITEMS["name"], "SupplierID": 1, "CategoryID": ITEMS["group"], "QuantityPerUnit": "12 box", "UnitPrice": ITEMS["price"], "UnitsInStock": ITEMS["id"].map(STOCK), "UnitsOnOrder": 5, "ReorderLevel": ITEMS["min"], "Discontinued": 0}),
        "Categories": names(GROUPS, "CategoryID", "CategoryName").assign(Description="desc here"),
        "Customers": pd.DataFrame({"CustomerID": ["CUST1", "CUST2", "CUST3"], "CompanyName": CUSTOMERS, "ContactName": ["a b", "c d", "e f"], "ContactTitle": "Owner", "City": ["عمان", "إربد", "عمان"], "Phone": "079"}),
        "Employees": pd.DataFrame({"EmployeeID": [1, 2], "LastName": ["سالم", "عيسى"], "FirstName": ["محمود", "رنا"], "Title": "Sales Rep", "BirthDate": "1990-01-01", "HireDate": "2020-01-01", "ReportsTo": [2, None]}),
        "Suppliers": names(SUPPLIERS, "SupplierID", "CompanyName"), "Shippers": names(["Aramex"], "ShipperID", "CompanyName"),
    })


def chinook(p):
    save(p, {
        "Invoice": pd.DataFrame({"InvoiceId": sales["id"], "CustomerId": sales["customer"], "InvoiceDate": sales["date"] + " 00:00:00", "BillingAddress": "st", "BillingCity": "Amman", "Total": sales["total"]}),
        "InvoiceLine": pick(sl, InvoiceLineId="id", InvoiceId="invoice", TrackId="item", UnitPrice="price", Quantity="qty"),
        "Track": pd.DataFrame({"TrackId": ITEMS["id"], "Name": ITEMS["name"], "AlbumId": 1, "MediaTypeId": 1, "GenreId": ITEMS["group"], "Composer": "someone", "Milliseconds": 200000, "Bytes": 10 ** 7, "UnitPrice": ITEMS["price"]}),
        "Genre": names(GROUPS, "GenreId", "Name"), "Album": pd.DataFrame({"AlbumId": [1], "Title": ["A"], "ArtistId": [1]}), "Artist": names(["B"], "ArtistId", "Name"), "MediaType": names(["mp3"], "MediaTypeId", "Name"),
        "Customer": pd.DataFrame({"CustomerId": [1, 2, 3], "FirstName": first, "LastName": last, "Company": None, "City": "Amman", "Email": ["a@x", "b@x", "c@x"], "SupportRepId": 1}),
        "Employee": pd.DataFrame({"EmployeeId": [1, 2], "LastName": ["سالم", "عيسى"], "FirstName": ["محمود", "رنا"], "Title": "Agent"}),
        "Playlist": names(["Music"], "PlaylistId", "Name"), "PlaylistTrack": pd.DataFrame({"PlaylistId": 1, "TrackId": range(1, 7)}),
    })


def opencart(p):
    total = sales["net"]
    save(p, {
        "oc_order": pd.DataFrame({"order_id": sales["id"], "invoice_no": 0, "invoice_prefix": "INV-2026", "store_id": 0, "store_name": "متجري", "customer_id": sales["customer"], "firstname": sales["customer"].map(lambda i: first[i - 1]), "lastname": sales["customer"].map(lambda i: last[i - 1]),
                                  "payment_method": sales["payment"].map({1: "نقدي", 2: "فيزا"}), "total": total, "order_status_id": 5, "currency_code": "JOD", "date_added": sales["date"] + " 09:00:00", "date_modified": sales["date"] + " 10:00:00"}).pipe(lambda d, x, ignore_index: pd.concat([d, pd.DataFrame([x])], ignore_index=True),
            {"order_id": 90000, "invoice_no": 0, "customer_id": 1, "total": 7777.0, "order_status_id": 7, "date_added": "2026-06-25 09:00:00", "date_modified": "2026-06-25 10:00:00", "store_id": 0, "firstname": "x", "lastname": "y"}, ignore_index=True),
        "oc_order_product": pd.DataFrame({"order_product_id": sl["id"], "order_id": sl["invoice"], "product_id": sl["item"], "name": sl["item"].map(lambda i: ITEMS["name"][i - 1]), "model": sl["item"].map(lambda i: ITEMS["code"][i - 1]), "quantity": sl["qty"], "price": sl["price"], "total": sl["total"], "tax": 0.0, "reward": 0}),
        "oc_order_status": names(["Pending", "Processing", "Complete", "Canceled"], "order_status_id", "name", start=4).assign(language_id=1),
        "oc_order_total": pd.DataFrame({"order_total_id": range(len(sales)), "order_id": sales["id"].values, "code": "total", "title": "Total", "value": total.values, "sort_order": 9}),
        "oc_product": pd.DataFrame({"product_id": ITEMS["id"], "model": ITEMS["code"], "sku": "", "quantity": ITEMS["id"].map(STOCK), "price": ITEMS["price"], "status": 1, "date_available": "2025-01-01"}),
        "oc_product_description": pd.DataFrame({"product_id": ITEMS["id"], "language_id": 1, "name": ITEMS["name"], "description": "long text", "tag": "", "meta_title": "m"}),
        "oc_customer": pd.DataFrame({"customer_id": [1, 2, 3], "firstname": first, "lastname": last, "email": ["a", "b", "c"], "telephone": "079", "password": "h", "salt": "q"}),
    })


def adventure(p):
    tax = (sales["net"] * 0.16).round(4)
    save(p, {
        "SalesOrderHeader": pd.DataFrame({"SalesOrderID": sales["id"], "RevisionNumber": 8, "OrderDate": sales["date"], "DueDate": sales["date"], "ShipDate": sales["date"], "Status": 5, "SalesOrderNumber": [f"SO{i}" for i in sales["id"]], "CustomerID": sales["customer"], "SalesPersonID": sales["employee"], "TerritoryID": sales["branch"], "SubTotal": sales["net"], "TaxAmt": tax, "Freight": 0.0, "TotalDue": sales["net"] + tax}),
        "SalesOrderDetail": pd.DataFrame({"SalesOrderID": sl["invoice"], "SalesOrderDetailID": sl["id"], "OrderQty": sl["qty"], "ProductID": sl["item"], "SpecialOfferID": 1, "UnitPrice": sl["price"], "UnitPriceDiscount": sl["invoice"].map(frac), "LineTotal": sl["total"] * (1 - sl["invoice"].map(frac))}),
        "Product": pd.DataFrame({"ProductID": ITEMS["id"], "Name": ITEMS["name"], "ProductNumber": ITEMS["code"], "Color": None, "SafetyStockLevel": ITEMS["min"], "ReorderPoint": ITEMS["min"], "StandardCost": ITEMS["cost"], "ListPrice": ITEMS["price"], "ProductSubcategoryID": ITEMS["group"]}),
        "ProductSubcategory": names(GROUPS, "ProductSubcategoryID", "Name").assign(ProductCategoryID=1), "ProductCategory": names(["كل شي"], "ProductCategoryID", "Name"),
        "ProductInventory": pd.DataFrame({"ProductID": ITEMS["id"], "LocationID": 1, "Shelf": "A", "Bin": 1, "Quantity": ITEMS["id"].map(STOCK)}),
        "Customer": pd.DataFrame({"CustomerID": [1, 2, 3], "PersonID": [1, 2, 3], "AccountNumber": ["AW1", "AW2", "AW3"]}),
        "Person": pd.DataFrame({"BusinessEntityID": [1, 2, 3], "FirstName": first, "LastName": last}), "SalesTerritory": names(BRANCHES, "TerritoryID", "Name"),
    })


def sakila(p):
    save(p, {
        "payment": pd.DataFrame({"payment_id": sales["id"], "customer_id": sales["customer"], "staff_id": sales["employee"], "rental_id": sales["id"], "amount": sales["net"], "payment_date": sales["date"] + " 11:00:00"}),
        "rental": pd.DataFrame({"rental_id": sales["id"], "rental_date": sales["date"], "inventory_id": 1, "customer_id": sales["customer"], "staff_id": sales["employee"]}),
        "customer": pd.DataFrame({"customer_id": [1, 2, 3], "store_id": 1, "first_name": first, "last_name": last, "active": 1}),
        "staff": pd.DataFrame({"staff_id": [1, 2], "first_name": ["محمود", "رنا"], "last_name": ["سالم", "عيسى"]}),
    })


def composite(p):
    """Invoice numbers start again in every branch; the type is a number without an explanation table."""
    n = sales.groupby("branch").cumcount() + 1
    num = dict(zip(sales["id"], n)); br = dict(zip(sales["id"], sales["branch"]))
    save(p, {
        "SALE_MASTER": pd.DataFrame({"BRANCH_NO": sales["branch"], "INV_NO": n, "INV_DATE": sales["date"], "CUST_NO": sales["customer"], "TOTAL": sales["total"], "DISCOUNT": sales["discount"], "NET": sales["net"]}),
        "SALE_DETAILS": pd.DataFrame({"BRANCH_NO": sl["invoice"].map(br), "INV_NO": sl["invoice"].map(num), "LINE_NO": sl.groupby("invoice").cumcount() + 1, "ITEM_NO": sl["item"], "QTY": sl["qty"], "PRICE": sl["price"], "TOTAL": sl["total"]}),
        "ITEMS": pick(ITEMS, ITEM_NO="id", ITEM_NAME="name", GROUP_NO="group", COST="cost", PRICE="price").assign(BALANCE=ITEMS["id"].map(STOCK)),
        "ITEM_GROUPS": names(GROUPS, "GROUP_NO", "GROUP_NAME"), "CUSTOMERS": names(CUSTOMERS, "CUST_NO", "CUST_NAME"), "BRANCHES": names(BRANCHES, "BRANCH_NO", "BRANCH_NAME"),
    })


WELL_KNOWN = {"northwind": northwind, "chinook": chinook, "opencart": opencart, "adventure": adventure, "sakila": sakila, "composite": composite}
WELL_KNOWN_SALES = {"northwind": SALES_ONLY, "chinook": SALES_GROSS, "opencart": SALES_ONLY, "adventure": SALES_ONLY, "sakila": SALES_ONLY, "composite": SALES_ONLY}
