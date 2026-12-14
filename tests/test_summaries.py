"""Totals that are ready beside a very large table must give exactly what the table itself gives, or stay out of the way."""
import random
import sqlite3

import pandas as pd
import pytest

from backend.summaries import Summaries, SummaryBuilder

T = "مبيعات_كبيرة"


def rows(n, has_time):
    r, out = random.Random(3), []
    for i in range(n):
        day = f"2024-{i * 12 // n + 1:02d}-{r.randint(1, 28):02d}"
        out.append({"id": i, "التاريخ": day + (f" {r.randint(8, 21):02d}:15:00" if has_time else ""), "الفرع": r.choice(["عمان", "اربد", "44", None]), "الصنف": f"صنف {r.randint(1, 900)}",
                    "الدفع": r.choice(["كاش", "فيزا"]), "الكمية": r.choice([1, 2, 3, -1]), "السعر": r.choice([2.5, 7.0, None])})
    return pd.DataFrame(out)


@pytest.fixture(scope="module", params=[False, True], ids=["days", "hours"])
def big(request, tmp_path_factory):
    folder, frame = tmp_path_factory.mktemp("sums"), rows(40_000, request.param)
    build = SummaryBuilder(T, frame.iloc[::4], "التاريخ", ["الفرع", "الصنف", "الدفع"], ["الكمية", "السعر"])
    for start in range(0, len(frame), 7000):
        build.add(frame.iloc[start:start + 7000].reset_index(drop=True))
    assert build.write(str(folder / "x.sums"), len(frame) * 100, T) >= 6
    conn = sqlite3.connect(folder / "x.db")
    frame.to_sql(T, conn, index=False)
    conn.execute("ATTACH DATABASE ? AS sums", (str(folder / "x.sums"),))
    yield conn, Summaries(str(folder / "x.sums"), {T: list(frame.columns), "الأصناف": ["الصنف", "التصنيف"]}), request.param
    conn.close()


def tidy(found):
    return [tuple(round(v, 6) if isinstance(v, float) else v for v in row) for row in found]


SAME = [
    f"SELECT SUM(s.[الكمية]) AS [القطع] FROM [{T}] s",
    f"SELECT s.[الفرع] AS [branch_name], SUM(s.[الكمية]) AS [القطع], COUNT(*) AS n, AVG(s.[السعر]) AS a FROM [{T}] s GROUP BY s.[الفرع] ORDER BY [القطع] DESC, n",
    f"SELECT substr(s.[التاريخ], 1, 7) AS m, SUM(s.[الكمية]) AS v FROM [{T}] s GROUP BY substr(s.[التاريخ], 1, 7) ORDER BY substr(s.[التاريخ], 1, 7)",
    f"SELECT s.[الصنف] AS p, SUM(s.[الكمية]) AS v FROM [{T}] s WHERE s.[الفرع] = 'عمان' GROUP BY s.[الصنف] ORDER BY v DESC, p LIMIT 7",
    f"SELECT s.[الصنف] AS p, SUM(s.[الكمية]) AS v FROM [{T}] s WHERE s.[التاريخ] >= '2024-03-01' AND s.[التاريخ] < '2024-05-01' GROUP BY s.[الصنف] ORDER BY v DESC, p LIMIT 7",
    f"SELECT SUM(s.[الكمية]) AS v, COUNT(*) AS n FROM [{T}] s WHERE s.[التاريخ] >= '2024-03-10' AND s.[التاريخ] < '2024-03-17' AND s.[الدفع] = 'كاش'",
    f"SELECT SUM(s.[الكمية]) * 1.0 / NULLIF(COUNT(DISTINCT substr(s.[التاريخ], 1, 10)), 0) AS v FROM [{T}] s",
    f"SELECT COUNT(DISTINCT s.[الصنف]) AS v FROM [{T}] s",
    f"SELECT DISTINCT s.[الفرع] AS v FROM [{T}] s WHERE s.[الفرع] IS NOT NULL ORDER BY v",
    f"SELECT COUNT([السعر]) AS a, COUNT([الفرع]) AS b, COUNT(*) AS c FROM [{T}]",
    f"SELECT '2024-01' AS p, SUM(s.[الكمية]) AS v FROM [{T}] s WHERE s.[التاريخ] < '2024-02-01' UNION ALL SELECT '2024-02' AS p, SUM(s.[الكمية]) AS v FROM [{T}] s WHERE s.[التاريخ] >= '2024-02-01' AND s.[التاريخ] < '2024-03-01'",
    f"SELECT s.[الفرع] AS b, SUM(CASE WHEN s.[التاريخ] < '2024-06-09' THEN s.[الكمية] ELSE 0 END) AS old, SUM(CASE WHEN s.[التاريخ] >= '2024-06-09' THEN s.[الكمية] ELSE 0 END) AS new FROM [{T}] s WHERE s.[الفرع] IN ('عمان', '44') GROUP BY s.[الفرع] ORDER BY b",
    f"SELECT ROUND(100.0 * SUM(CASE WHEN [الدفع] = 'كاش' THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 1) AS value FROM [{T}] WHERE 1=1",
    f"SELECT strftime('%w', s.[التاريخ]) AS d, SUM(s.[الكمية]) AS v FROM [{T}] s GROUP BY strftime('%w', s.[التاريخ]) ORDER BY d",
    f"SELECT [الصنف] AS p, SUM([الكمية]) AS v FROM [{T}] GROUP BY [الصنف] HAVING SUM([الكمية]) > 60 ORDER BY p",
]


@pytest.mark.parametrize("sql", SAME)
def test_same_answer_without_reading_the_table(big, sql):
    conn, sums, _ = big
    ready = sums.rewrite(sql)
    assert ready and f"[{T}]" not in ready
    assert tidy(conn.execute(ready)) == tidy(conn.execute(sql))


OWN = [
    f"SELECT * FROM [{T}] LIMIT 5",
    f"SELECT [الفرع], [الكمية] FROM [{T}] LIMIT 5",
    f"SELECT COUNT(*) AS n FROM [{T}] WHERE [الكمية] < 0",
    f"SELECT SUM([الكمية] * [السعر]) AS v FROM [{T}]",
    f"SELECT MAX([الكمية]) AS v FROM [{T}]",
    f"SELECT COUNT(DISTINCT [id]) AS v FROM [{T}]",
    f"SELECT SUM(الكمية) AS v FROM {T} WHERE id < 5",
    f"SELECT s.[الفرع] AS b, i.[التصنيف] AS c, SUM(s.[الكمية]) AS v FROM [{T}] s JOIN [الأصناف] i ON i.[الصنف] = s.[الصنف] GROUP BY 1, 2",
    f"SELECT [الفرع] AS b, SUM([الكمية]) AS v FROM [{T}] WHERE [الكمية] > (SELECT AVG([الكمية]) FROM [{T}]) GROUP BY [الفرع]",
    f"SELECT SUM([الكمية]) FROM [{T}]",
    f"SELECT SUM([الكمية]) OVER () AS v FROM [{T}]",
    "SELECT COUNT(*) AS n FROM [الأصناف]",
]


@pytest.mark.parametrize("sql", OWN)
def test_anything_else_is_left_to_the_table(big, sql):
    assert big[1].rewrite(sql) is None


def test_a_day_compared_with_an_hour_is_left_to_the_table(big):
    _, sums, has_time = big
    for sql in (f"SELECT COUNT(*) AS n FROM [{T}] WHERE [التاريخ] <= '2024-03-10'", f"SELECT MAX([التاريخ]) AS d FROM [{T}]", f"SELECT [التاريخ] AS d, COUNT(*) AS n FROM [{T}] GROUP BY [التاريخ]",
                f"SELECT substr([التاريخ], 12, 2) AS h, SUM([الكمية]) AS v FROM [{T}] GROUP BY substr([التاريخ], 12, 2)"):
        assert (sums.rewrite(sql) is None) == has_time


def test_summaries_that_are_not_smaller_are_dropped(tmp_path):
    frame = rows(5000, False)
    build = SummaryBuilder(T, frame, "التاريخ", ["الفرع", "الصنف"], ["الكمية"])
    build.add(frame)
    kept = build.write(str(tmp_path / "y.sums"), len(frame), T)
    sums = Summaries(str(tmp_path / "y.sums"), {T: list(frame.columns)})
    assert kept == len(sums.about["summaries"]) and all(s["rows"] <= 5000 / 8 for s in sums.about["summaries"])


def test_a_file_read_in_parts_gets_totals_for_its_shops_and_items(tmp_path, monkeypatch):
    """The whole way from the file to the answer, with the text columns as the reader really gives them."""
    import csv
    import json

    from backend import large_files
    from backend.ai.metric_query import MetricQueryEngine
    from backend.data_connector import UniversalDataConnector

    r, path = random.Random(1), tmp_path / "chain.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "date", "store_nbr", "item_nbr", "unit_sales", "onpromotion"])
        for i in range(30_000):
            w.writerow([i, f"2017-{i * 8 // 30_000 + 1:02d}-{r.randint(1, 28):02d}", r.randint(1, 6), 100 + r.randint(1, 50), r.choice([1.0, 2.0, 3.5, -1.0]), r.choice(["True", "False"])])
    monkeypatch.setattr(large_files, "LARGE_FILE", 1000)
    monkeypatch.setattr(large_files, "MIN_BYTES", 1000)
    monkeypatch.setattr(large_files, "PART_ROWS", 4000)
    monkeypatch.setattr("backend.data_connector.get_large_cache_dir", lambda source: str(tmp_path))
    with open(tmp_path / "config.json", "w", encoding="utf-8") as f:
        json.dump({"source_type": "csv", "file_path": str(path)}, f)
    db = UniversalDataConnector(config_path=str(tmp_path / "config.json"))
    ready = {(s["date"], *s["dims"]) for s in db._summaries.about["summaries"]}
    assert {("day", "الفرع"), ("month", "اسم_الصنف"), ("month", "الفرع", "اسم_الصنف"), ("day",)} <= ready
    engine, kept = MetricQueryEngine(db), db._summaries
    for q in ("مبيعات كل فرع", "شو أكثر صنف مبيعاً؟", "المبيعات حسب الشهر", "أكثر 5 أصناف مبيعاً بفرع 3", "قارن مبيعات هذا الشهر بالشهر السابق", "كم صنف عنا؟"):
        db._summaries = kept
        fast = engine.answer(q)
        assert kept.rewrite(fast["sql"]), q
        db._summaries = None
        db._memo.known.clear()
        assert engine.answer(q)["rows"] == fast["rows"], q
    db.engine.dispose()


def test_totals_stay_right_when_they_become_too_many_halfway(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.summaries.MAX_ROWS", 12_000)
    frame = rows(40_000, False)
    build = SummaryBuilder(T, frame, "التاريخ", ["الفرع", "الدفع"], ["الكمية"])
    build.totals[0].dims, build.codes["الصنف"] = ("الصنف",), type(build.codes["day"])()
    for start in range(0, len(frame), 3000):
        build.add(frame.iloc[start:start + 3000].reset_index(drop=True))
    assert build.totals[0].date == "month"
    build.write(str(tmp_path / "z.sums"), len(frame) * 10, T)
    conn = sqlite3.connect(tmp_path / "z.sums")
    ours = {(d, i): (n, q) for d, i, n, q in conn.execute('SELECT "التاريخ", "الصنف", "n§", "الكمية§" FROM s0')}
    conn.close()
    real = frame.groupby([frame["التاريخ"].str[:7] + "-01", "الصنف"])["الكمية"].agg(["size", "sum"])
    assert ours == {k: (v["size"], v["sum"]) for k, v in real.to_dict("index").items()}
