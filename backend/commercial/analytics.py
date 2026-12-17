import copy
import math
import re
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd
from sqlalchemy import inspect


class CommercialAnalytics:
    """
    محرك التحليلات التجارية المتقدمة:
    - رادار التدقيق الذكي (خسارة تسعير، بضاعة راكدة تجمد رأس المال، تراجع فروع)
    - مقارنة الأداء الدوري (أسبوع بأسبوع / شهر بشهر)
    - مولّد أوامر الشراء التلقائية للموردين (PO) حسب أيام التغطية ومعدل السحب
    - تجميع التقرير التنفيذي الموحد بضغطة زر
    """

    @staticmethod
    def _pick_col(col_names: List[str], keywords: Tuple[str, ...], exclude: Optional[str] = None) -> Optional[str]:
        low_map = {c.lower(): c for c in col_names}
        for kw in keywords:
            if kw in low_map and low_map[kw] != exclude:
                return low_map[kw]
        for kw in keywords:
            for c in col_names:
                if c != exclude and kw in c.lower():
                    return c
        return None

    @classmethod
    def _find_sales_source(cls, dc) -> Optional[Dict[str, Any]]:
        """اكتشاف جدول الفواتير/المبيعات الرئيسي وأعمدة التاريخ والإيراد والفرع والدفع"""
        if not dc or not dc.engine:
            return None
        try:
            inspector = inspect(dc.engine)
            tables = dc.analysis_tables()
            candidates = [
                t for t in tables
                if any(k in t.lower() for k in ("sale", "order", "invoice", "مبيعات", "فواتير", "طلبات"))
            ]
            sales_tbl = next(
                (t for t in candidates if not any(b in t.lower() for b in ("item", "detail", "بنود", "عناصر", "تفاصيل"))),
                candidates[0] if candidates else None,
            )
            if not sales_tbl:
                return None
            cols = [c["name"] for c in inspector.get_columns(sales_tbl)]
            date_col = cls._pick_col(cols, ("sale_date", "تاريخ_البيع", "order_date", "date", "created_at", "تاريخ", "وقت"))
            amt_col = cls._pick_col(
                cols,
                ("net_amount", "صافي_المبلغ", "إجمالي_المبلغ", "total_amount", "subtotal", "amount", "total", "صافي", "مبلغ", "إجمالي", "price", "سعر"),
            )
            branch_col = cls._pick_col(cols, ("branch_name", "الفرع", "branch", "store", "city", "فرع", "مدينة"))
            branch_id_col = cls._pick_col(cols, ("branch_id",))
            pay_col = cls._pick_col(cols, ("payment_method", "طريقة_الدفع", "payment", "دفع"))
            return {
                "table": sales_tbl,
                "cols": cols,
                "date_col": date_col,
                "amt_col": amt_col,
                "qty_col": cls._pick_col(cols, ("quantity", "الكمية", "qty", "كمية", "عدد_القطع")),
                "branch_col": branch_col,
                "branch_id_col": branch_id_col,
                "pay_col": pay_col,
            }
        except Exception:
            return None

    def compute_period_comparison(self, dc) -> Dict[str, Any]:
        """مقارنة الإيرادات وعدد الحركات: آخر أسبوع vs السابق، وآخر 30 يوم vs الـ 30 يوم السابقة"""
        empty = {
            "has_comparison": False,
            "reference_date": "",
            "weekly": {"current": 0.0, "previous": 0.0, "delta_pct": None, "current_tx": 0, "previous_tx": 0, "label": "آخر 7 أيام مقارنة بالسابق"},
            "monthly": {"current": 0.0, "previous": 0.0, "delta_pct": None, "current_tx": 0, "previous_tx": 0, "label": "آخر 30 يوم مقارنة بالسابق"},
            "message": "لا تتوفر أعمدة تاريخ بيع ومبلغ كافية لحساب المقارنة الدورية.",
        }
        src = self._find_sales_source(dc)
        if not src or not src["date_col"] or not (src["amt_col"] or src["qty_col"]):
            return empty

        q_tbl = dc._quote_identifier(src["table"])
        q_date = dc._quote_identifier(src["date_col"])
        q_amt = dc._quote_identifier(src["amt_col"] or src["qty_col"])
        extra_branch = ""
        if src["branch_col"]:
            extra_branch = f", {dc._quote_identifier(src['branch_col'])} AS branch_val"

        inv_col = self._pick_col(src["cols"], ("invoice_number", "رقم_الفاتورة", "invoice_id", "order_id", "sale_id", "فاتورة"))
        if inv_col:
            extra_branch += f", {dc._quote_identifier(inv_col)} AS invoice_no"
        if getattr(dc, "imported_tables", None):  # our own copy: its dates are ISO text, so the database adds up every day itself
            distinct = f"COUNT(DISTINCT {dc._quote_identifier(inv_col)})" if inv_col else "COUNT(*)"
            _, rows, err = dc.execute_query(f"SELECT MAX({q_date}) AS mx, MIN({q_date}) AS mn FROM {q_tbl}")
            span = [pd.to_datetime(str(rows[0][k])[:10], errors="coerce") if not err and rows and rows[0][k] else pd.NaT for k in ("mx", "mn")]
            if pd.isna(span[0]) or pd.isna(span[1]):
                return empty

            def between(start, end) -> tuple:
                _, found, failed = dc.execute_query(f"SELECT SUM({q_amt}) AS amt, {distinct} AS tx FROM {q_tbl} WHERE {q_date} >= '{start:%Y-%m-%d}' AND {q_date} < '{end + pd.Timedelta(days=1):%Y-%m-%d}'")
                return (float(found[0]["amt"] or 0), int(found[0]["tx"] or 0)) if not failed and found else (0.0, 0)
        else:
            sql = f"SELECT {q_date} AS dt, {q_amt} AS amt{extra_branch} FROM {q_tbl} WHERE {q_date} IS NOT NULL"
            _, rows, err = dc.execute_query(sql)
            if err or not rows:
                return empty
            df = pd.DataFrame(rows)
            df["dt"] = pd.to_datetime(df["dt"], errors="coerce")
            df["amt"] = pd.to_numeric(df["amt"], errors="coerce").fillna(0.0)
            df = df.dropna(subset=["dt"])
            if df.empty:
                return empty
            df["day"] = df["dt"].dt.normalize()
            span = [df["day"].max(), df["day"].min()]

            def between(start, end) -> tuple:
                part = df[(df["day"] >= start) & (df["day"] <= end)]
                # فاتورة بعدة سطور هي حركة بيع واحدة
                return float(part["amt"].sum()), int(part["invoice_no"].nunique() if inv_col else len(part))
        max_day, min_day = span
        total_span = int((max_day - min_day).days) + 1

        def _window_stats(days: int) -> Dict[str, Any]:
            cur_start = max_day - pd.Timedelta(days=days - 1)
            prev_end = cur_start - pd.Timedelta(days=1)
            prev_start = prev_end - pd.Timedelta(days=days - 1)
            (cur_rev, cur_tx), (prev_rev, prev_tx) = between(cur_start, max_day), between(prev_start, prev_end)
            cur_rev, prev_rev = round(cur_rev, 2), round(prev_rev, 2)
            delta_pct = round(((cur_rev - prev_rev) / prev_rev) * 100.0, 1) if prev_rev > 0 else None
            tx_delta_pct = round(((cur_tx - prev_tx) / prev_tx) * 100.0, 1) if prev_tx > 0 else None
            return {
                "current": cur_rev,
                "previous": prev_rev,
                "delta_pct": delta_pct,
                "current_tx": cur_tx,
                "previous_tx": prev_tx,
                "tx_delta_pct": tx_delta_pct,
                "current_range": f"{cur_start.strftime('%Y-%m-%d')} → {max_day.strftime('%Y-%m-%d')}",
                "previous_range": f"{prev_start.strftime('%Y-%m-%d')} → {prev_end.strftime('%Y-%m-%d')}",
            }

        weekly = _window_stats(7)
        weekly["label"] = "آخر 7 أيام مقارنة بالأسبوع السابق"
        monthly = _window_stats(30)
        monthly["label"] = "آخر 30 يوم مقارنة بالشهر السابق"

        return {
            "has_comparison": total_span >= 2 and (weekly["previous"] > 0 or monthly["previous"] > 0 or weekly["current"] > 0),
            "reference_date": max_day.strftime("%Y-%m-%d"),
            "total_span_days": total_span,
            "unit": "" if src["amt_col"] else "قطعة",  # sales that are known in pieces only
            "has_invoices": bool(inv_col),  # otherwise the rows were counted, and a row is not an invoice
            "weekly": weekly,
            "monthly": monthly,
        }

    def run_smart_audit(self, dc, ai_engine=None) -> Dict[str, Any]:
        """فحص شامل لاكتشاف التسعير الخاسر، البضاعة الراكدة، وتراجع أداء الفروع.
        The result is kept until the data changes: the audit page, the summary of the day and the questions about
        lost money and slow stock all ask for it. A copy goes out, because the PIN lock masks costs in what it gets."""
        if dc is not None and getattr(dc, "engine", None) is not None and hasattr(dc, "data_version"):
            if hasattr(dc, "check_and_sync_live_changes"):
                dc.check_and_sync_live_changes()
            key =(id(dc), getattr(dc, "data_version", None), id(dc.engine), id(ai_engine))
            kept = getattr(self, "_audit", None)
            if kept and kept[0] == key:
                return copy.deepcopy(kept[1])
            found = self._audit_now(dc, ai_engine)
            self._audit = (key, copy.deepcopy(found))
            return found
        return self._audit_now(dc, ai_engine)

    def _audit_now(self, dc, ai_engine=None) -> Dict[str, Any]:
        alerts: List[Dict[str, Any]] = []
        curr = ""
        if ai_engine:
            try:
                curr = ai_engine.profile_database(force_refresh=False).get("currency_symbol", "") or ""
            except Exception:
                curr = ""

        if not dc or not dc.engine:
            return {"alerts": [], "summary": {"total_alerts": 0, "critical": 0, "warning": 0, "frozen_capital": 0.0}, "currency_symbol": curr}

        inspector = inspect(dc.engine)
        table_names = inspector.get_table_names()
        lower_map = {t.lower(): t for t in table_names}

        # The item list the program made from the data comes first: the copy of a database also keeps its raw
        # tables, and a raw stock table has item numbers and no names, while the sales hold prices of single sales
        made = [t["name"] for t in getattr(dc, "imported_tables", None) or [] if t.get("kind") == "stock" and t.get("name") in table_names]

        # 1) فحص هوامش الربح والتسعير الخاسر (selling_price <= cost_price)
        margin_risk_count = 0
        for tbl in made + [t for t in table_names if t not in made]:
            cols = [c["name"] for c in inspector.get_columns(tbl)]
            cost_col = self._pick_col(cols, ("cost_price", "سعر_التكلفة", "unit_cost", "cost", "تكلفة"))
            price_col = self._pick_col(cols, ("selling_price", "سعر_البيع", "unit_price", "price", "سعر"), exclude=cost_col)
            name_col = self._pick_col(cols, ("product_name", "اسم_الموديل", "item_name", "اسم_الصنف", "name", "title"))
            qty_col = self._pick_col(cols, ("quantity", "الكمية_المتوفرة", "stock", "qty", "كمية", "رصيد"))
            if not (cost_col and price_col and name_col):
                continue

            q_t = dc._quote_identifier(tbl)
            q_c = dc._quote_identifier(cost_col)
            q_p = dc._quote_identifier(price_col)
            q_n = dc._quote_identifier(name_col)
            qty_sel = f", {dc._quote_identifier(qty_col)} AS qty_val" if qty_col else ", 1 AS qty_val"

            sql = (
                f"SELECT {q_n} AS item_name, {q_c} AS cost_v, {q_p} AS price_v{qty_sel} "
                f"FROM {q_t} WHERE {q_c} > 0 AND {q_p} <= {q_c}"
            )
            _, bad_rows, err = dc.execute_query(sql)
            if not err and bad_rows:
                for r in bad_rows[:25]:
                    margin_risk_count += 1
                    c_v = float(r.get("cost_v") or 0.0)
                    p_v = float(r.get("price_v") or 0.0)
                    q_v = int(r.get("qty_val") or 0)
                    diff = round(p_v - c_v, 2)
                    severity = "critical" if diff < 0 else "warning"
                    alerts.append({
                        "type": "pricing_loss",
                        "severity": severity,
                        "badge": "تسعير خاسر 🚨" if diff < 0 else "بدون هامش ربح ⚠️",
                        "title": f"{r.get('item_name')}",
                        "detail": f"سعر البيع ({p_v:,.2f}) مقابل التكلفة ({c_v:,.2f}) | الفرق: {diff:,.2f} {curr}".strip(),
                        "impact_value": round(abs(diff) * max(1, q_v), 2),
                        "suggested_question": f"شو هامش ربح الصنف {r.get('item_name')}",
                    })
                break

        # 2) فحص البضاعة الراكدة وتجميد رأس المال (مخزون > 0 بلا مبيعات مؤخراً)
        frozen_capital_total = 0.0
        dead_stock_count = 0
        try:
            # اكتشاف أسماء المنتجات التي تم بيعها في آخر 30 يوم (أو مطلقاً)
            recent_sold_names = set()
            all_sold_names = set()
            if all(k in lower_map for k in ("sales", "sale_items", "products")):
                _, date_r, _ = dc.execute_query(f"SELECT MAX(sale_date) AS mx FROM {dc._quote_identifier(lower_map['sales'])}")
                max_dt = pd.to_datetime(date_r[0]["mx"], errors="coerce") if date_r else pd.NaT
                sold_sql = (
                    f"SELECT p.product_name AS pname, MAX(s.sale_date) AS last_d "
                    f"FROM {dc._quote_identifier(lower_map['sale_items'])} si "
                    f"JOIN {dc._quote_identifier(lower_map['sales'])} s ON si.sale_id = s.sale_id "
                    f"JOIN {dc._quote_identifier(lower_map['products'])} p ON si.product_id = p.product_id "
                    f"GROUP BY p.product_name"
                )
                _, sold_rows, s_err = dc.execute_query(sold_sql)
                if not s_err and sold_rows:
                    cutoff = (max_dt - pd.Timedelta(days=30)) if not pd.isna(max_dt) else pd.NaT
                    for sr in sold_rows:
                        nm = str(sr.get("pname") or "").strip().lower()
                        if not nm:
                            continue
                        all_sold_names.add(nm)
                        d_last = pd.to_datetime(sr.get("last_d"), errors="coerce")
                        if pd.isna(cutoff) or (not pd.isna(d_last) and d_last >= cutoff):
                            recent_sold_names.add(nm)

                # المخزون المتاح حالياً بالكمية > 0 والتكلفة
                inv_sql = (
                    f"SELECT p.product_name AS item_name, SUM(i.quantity) AS qty_v, "
                    f"MAX(p.cost_price) AS cost_v, MAX(p.selling_price) AS price_v "
                    f"FROM {dc._quote_identifier(lower_map['inventory'])} i "
                    f"JOIN {dc._quote_identifier(lower_map['products'])} p ON i.product_id = p.product_id "
                    f"GROUP BY p.product_name HAVING SUM(i.quantity) > 0"
                )
                _, inv_rows, i_err = dc.execute_query(inv_sql)
                if not i_err and inv_rows:
                    for ir in inv_rows:
                        nm_low = str(ir.get("item_name") or "").strip().lower()
                        if nm_low not in recent_sold_names:
                            q_v = float(ir.get("qty_v") or 0.0)
                            unit_v = float(ir.get("cost_v") or ir.get("price_v") or 0.0)
                            cap = round(q_v * unit_v, 2)
                            if cap > 0:
                                frozen_capital_total += cap
                                dead_stock_count += 1
                                never_sold = nm_low not in all_sold_names
                                alerts.append({
                                    "type": "dead_stock",
                                    "severity": "warning" if not never_sold else "critical",
                                    "badge": "راكد كلياً 📦" if never_sold else "بطء تصريف ⏳",
                                    "title": f"{ir.get('item_name')}",
                                    "detail": f"رصيد {int(q_v)} قطعة بلا سحب حديث — يجمد {cap:,.2f} {curr}".strip(),
                                    "impact_value": cap,
                                    "suggested_question": f"شو وضع الصنف {ir.get('item_name')}؟",
                                })
            else:
                src = self._find_sales_source(dc)
                inv_tbl = made[0] if made else next(
                    (
                        t for t in table_names
                        if not any(b in t.lower() for b in ("sale", "order", "invoice", "مبيعات", "فواتير")) and not dc.is_movement_table(t)
                        and self._pick_col(cols := [c["name"] for c in inspector.get_columns(t)], ("quantity", "الكمية_المتوفرة", "stock", "qty", "كمية"))
                        and self._pick_col(cols, ("اسم_الموديل", "اسم_الصنف", "product_name", "item_name", "name"))
                    ),
                    None,
                )
                if src and inv_tbl:
                    s_cols = src["cols"]
                    s_name = self._pick_col(s_cols, ("اسم_الموديل", "اسم_الصنف", "product_name", "item_name", "name"))
                    if s_name:
                        q_st = dc._quote_identifier(src["table"])
                        q_sn = dc._quote_identifier(s_name)
                        if src["date_col"]:
                            q_sd = dc._quote_identifier(src["date_col"])
                            _, dr, _ = dc.execute_query(f"SELECT MAX({q_sd}) AS mx FROM {q_st}")
                            mx = pd.to_datetime(dr[0]["mx"], errors="coerce") if dr else pd.NaT
                            # The last sale of every item, worked out by the database: one row an item. Reading every
                            # sale row here took many minutes on a few million rows, and stopped at the row limit
                            _, srows, _ = dc.execute_query(f"SELECT {q_sn} AS nm, MAX({q_sd}) AS dt FROM {q_st} GROUP BY {q_sn}")
                            cutoff = mx - pd.Timedelta(days=30) if not pd.isna(mx) else pd.NaT
                            for sr in srows or []:
                                nm = str(sr.get("nm") or "").strip().lower()
                                if not nm:
                                    continue
                                all_sold_names.add(nm)
                                dv = pd.to_datetime(sr.get("dt"), errors="coerce")
                                if pd.isna(cutoff) or (not pd.isna(dv) and dv >= cutoff):
                                    recent_sold_names.add(nm)
                        else:
                            _, srows, _ = dc.execute_query(f"SELECT DISTINCT {q_sn} AS nm FROM {q_st}")
                            for sr in srows or []:
                                nm = str(sr.get("nm") or "").strip().lower()
                                if nm:
                                    recent_sold_names.add(nm)
                                    all_sold_names.add(nm)

                        i_cols = [c["name"] for c in inspector.get_columns(inv_tbl)]
                        in_col = self._pick_col(i_cols, ("اسم_الموديل", "اسم_الصنف", "product_name", "item_name", "name"))
                        iq_col = self._pick_col(i_cols, ("الكمية_المتوفرة", "quantity", "stock", "qty", "كمية"))
                        ic_col = self._pick_col(i_cols, ("سعر_التكلفة", "cost_price", "cost", "تكلفة"))
                        ip_col = self._pick_col(i_cols, ("سعر_البيع", "selling_price", "price", "سعر"), exclude=ic_col)
                        if in_col and iq_col:
                            q_it = dc._quote_identifier(inv_tbl)
                            q_in = dc._quote_identifier(in_col)
                            q_iq = dc._quote_identifier(iq_col)
                            unit_expr = dc._quote_identifier(ic_col or ip_col) if (ic_col or ip_col) else "0"
                            agg_sql = (
                                f"SELECT {q_in} AS item_name, SUM({q_iq}) AS qty_v, MAX({unit_expr}) AS unit_v "
                                f"FROM {q_it} GROUP BY {q_in} HAVING SUM({q_iq}) > 0"
                            )
                            _, irows, ierr = dc.execute_query(agg_sql)
                            if not ierr and irows:
                                for ir in irows:
                                    nm_low = str(ir.get("item_name") or "").strip().lower()
                                    if nm_low and nm_low not in recent_sold_names:
                                        q_v = float(ir.get("qty_v") or 0.0)
                                        u_v = float(ir.get("unit_v") or 0.0)
                                        cap = round(q_v * u_v, 2)
                                        if cap > 0:
                                            frozen_capital_total += cap
                                            dead_stock_count += 1
                                            never_sold = nm_low not in all_sold_names
                                            alerts.append({
                                                "type": "dead_stock",
                                                "severity": "warning" if not never_sold else "critical",
                                                "badge": "راكد كلياً 📦" if never_sold else "بطء تصريف ⏳",
                                                "title": f"{ir.get('item_name')}",
                                                "detail": f"رصيد {int(q_v)} قطعة بلا مبيعات حديثة — يجمد {cap:,.2f} {curr}".strip(),
                                                "impact_value": cap,
                                                "suggested_question": f"شو وضع الصنف {ir.get('item_name')}؟",
                                            })
        except Exception:
            pass

        # 3) فحص تراجع المبيعات الدورى (7 أيام vs الـ 7 السابقة)
        comp = self.compute_period_comparison(dc)
        if comp.get("has_comparison"):
            wk = comp["weekly"]
            if wk.get("delta_pct") is not None and wk["delta_pct"] <= -20.0:
                alerts.append({
                    "type": "sales_drop",
                    "severity": "critical" if wk["delta_pct"] <= -35.0 else "warning",
                    "badge": f"تراجع مبيعات {abs(wk['delta_pct'])}% 📉",
                    "title": "انخفاض المبيعات الأسبوعية عن الأسبوع السابق",
                    "detail": f"الأسبوع الأخير {wk['current']:,.2f} مقابل {wk['previous']:,.2f} {curr}".strip(),
                    "impact_value": round(abs(wk["previous"] - wk["current"]), 2),
                    "suggested_question": "ليش نزلت المبيعات آخر 7 أيام؟",
                })

        # ترتيب التنبيهات حسب الخطورة ثم الأثر المالي والاكتفاء بأهم 20 تنبيه للوضوح
        sev_rank = {"critical": 0, "warning": 1, "info": 2}
        alerts.sort(key=lambda a: (sev_rank.get(a.get("severity", "info"), 2), -float(a.get("impact_value") or 0.0)))
        top_alerts = alerts[:20]

        critical_cnt = sum(1 for a in alerts if a.get("severity") == "critical")
        warning_cnt = sum(1 for a in alerts if a.get("severity") == "warning")

        return {
            "alerts": top_alerts,
            "summary": {
                "total_alerts": len(alerts),
                "critical": critical_cnt,
                "warning": warning_cnt,
                "margin_risk_count": margin_risk_count,
                "dead_stock_count": dead_stock_count,
                "frozen_capital": round(frozen_capital_total, 2),
            },
            "currency_symbol": curr,
            "period_comparison": comp,
        }

    def build_reorder_po(self, dc, coverage_days: int = 14) -> Dict[str, Any]:
        """توليد طلب شراء موردين (Purchase Order) بناءً على معدل السحب اليومي وأيام التغطية"""
        safe_days = max(1, min(int(coverage_days or 14), 180))
        low_items = dc.check_low_stock() if dc else []

        po_rows: List[Dict[str, Any]] = []
        total_units = 0
        total_est_cost = 0.0
        has_cost_data = False

        for it in low_items:
            cur_qty = int(it.get("quantity") or 0)
            min_lvl = int(it.get("min_reorder_level") or 5)
            burn = it.get("daily_burn_rate")
            # صنف لم يُبع في هذا الفرع: نكمله لحد الأمان فقط، ولا نطلبه إذا كان عند الحد
            if not burn:
                target_qty = min_lvl
            else:
                need = math.ceil(float(burn) * safe_days * 1.25)  # what sells in the coverage days, and a quarter more
                # Stock that lasts past the coverage days is not ordered even under its minimum: it would freeze money
                target_qty = need if cur_qty >= float(burn) * safe_days else max(need, min_lvl)
            order_qty = int(target_qty - cur_qty)
            if order_qty <= 0:
                continue

            raw_cost = it.get("cost_price")
            unit_cost = 0.0
            if raw_cost not in (None, "", "••••"):
                try:
                    unit_cost = float(raw_cost)
                    if unit_cost > 0:
                        has_cost_data = True
                except (TypeError, ValueError):
                    unit_cost = 0.0

            line_cost = round(order_qty * unit_cost, 2)
            total_units += order_qty
            total_est_cost += line_cost

            po_rows.append({
                "branch_name": it.get("branch_name", "الفرع الرئيسي"),
                "product_code": it.get("product_code", "-"),
                "product_name": it.get("product_name", "صنف"),
                "category_name": it.get("category_name", "عام"),
                "current_qty": cur_qty,
                "min_reorder_level": min_lvl,
                "daily_burn_rate": burn,
                "estimated_days": it.get("estimated_days", 0),
                "suggested_order_qty": order_qty,
                "cost_price": unit_cost if unit_cost > 0 else None,
                "estimated_line_cost": line_cost if unit_cost > 0 else None,
            })

        return {
            "coverage_days": safe_days,
            "total_items": len(po_rows),
            "total_units_to_order": total_units,
            "estimated_total_cost": round(total_est_cost, 2),
            "has_cost_data": has_cost_data,
            "items": po_rows,
        }

    def gather_executive_brief_data(
        self,
        dc,
        ai_engine,
        charts: Optional[Dict[str, Any]] = None,
        kpi_cards: Optional[List[Dict[str, Any]]] = None,
        hide_costs: bool = False,
    ) -> Dict[str, Any]:
        """تجميع كافة أرقام التقرير التنفيذي الدوري الشامل بضغطة زر (hide_costs: بدون أرقام التكلفة عند القفل)"""
        profile = ai_engine.profile_database(force_refresh=False) if ai_engine else {}
        curr = profile.get("currency_symbol", "") or ""
        charts_data = charts if isinstance(charts, dict) else {}
        audit = self.run_smart_audit(dc, ai_engine=ai_engine)
        comparison = audit.get("period_comparison") or self.compute_period_comparison(dc)
        po = self.build_reorder_po(dc, coverage_days=14)

        highlights: List[str] = []
        cards = profile.get("kpi_cards", []) if kpi_cards is None else kpi_cards
        if cards:
            kpi_str = " | ".join(f"{c.get('title')}: {c.get('formatted_value')}" for c in cards[:4])
            highlights.append(f"ملخص المؤشرات العامة: {kpi_str}.")

        if comparison.get("has_comparison"):
            wk = comparison["weekly"]
            mo = comparison["monthly"]
            if wk.get("delta_pct") is not None:
                direction = "نمو" if wk["delta_pct"] >= 0 else "انخفاض"
                highlights.append(
                    f"الأداء الأسبوعي حتى {comparison.get('reference_date')}: {direction} بنسبة {wk['delta_pct']:+.1f}% "
                    f"({wk['current']:,.2f} {curr} مقابل {wk['previous']:,.2f} {curr} للأسبوع السابق).".strip()
                )
            if mo.get("delta_pct") is not None:
                direction_m = "نمو" if mo["delta_pct"] >= 0 else "تراجع"
                highlights.append(
                    f"الأداء الشهري (30 يوم): {direction_m} بنسبة {mo['delta_pct']:+.1f}% ({mo['current_tx']} حركة بيع).".strip()
                )

        aud_sum = audit.get("summary", {})
        if ai_engine and ai_engine.any_table.covers_everything():
            pass  # no items to price or reorder in this data
        elif aud_sum.get("total_alerts", 0) > 0:
            frozen = "" if hide_costs else f"، بقيمة مخزون بطيء الحركة تبلغ {aud_sum['frozen_capital']:,.2f} {curr}".rstrip()
            highlights.append(f"رادار التدقيق رصد {aud_sum['total_alerts']} ملاحظة ({aud_sum['critical']} حرجة){frozen}.")
        else:
            highlights.append("رادار التدقيق الذكي: لا توجد مخاطر تسعير خاسر أو تنبيهات حرجة حالياً.")

        if po.get("total_items", 0) > 0:
            cost_note = (
                f" بتكلفة توريد تقديرية {po['estimated_total_cost']:,.2f} {curr}"
                if po.get("has_cost_data") and not hide_costs
                else ""
            )
            highlights.append(
                f"خطة التوريد العاجلة (تغطية 14 يوم): {po['total_items']} صنف تحتاج طلب إجمالي {po['total_units_to_order']} وحدة{cost_note}."
            )

        highlights = [re.sub(r"\s+([.،)])", r"\1", re.sub(r" {2,}", " ", h)) for h in highlights]  # no currency leaves a gap
        return {
            "system_title": profile.get("system_title", "مساعد المدير الذكي"),
            "currency_symbol": curr,
            "kpi_cards": cards,
            "period_comparison": comparison,
            "charts": charts_data,
            "audit": audit,
            "reorder_po": po,
            "highlights": highlights,
        }
