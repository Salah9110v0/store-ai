"""
مقياس دقة أجوبة Store AI: يقارن جواب التطبيق بنتيجة SQL صحيحة معروفة لكل سؤال.

    python scripts/run_benchmark.py --mode app          # التطبيق كما يعمل فعلياً
    python scripts/run_benchmark.py --mode model        # النموذج وحده يكتب SQL
    python scripts/run_benchmark.py --backend-root DIR  # قياس نسخة أقدم من الكود

قواعد التصحيح:
    scalar    الجواب صف واحد يحتوي الرقم الصحيح (سماحية 0.1%)
    top1      الصف الأول يحتوي الاسم الصحيح
    table     كل (اسم، قيمة) صحيحة موجودة، وعدد الصفوف مطابق
    rowcount  عدد الصفوف مطابق
"""
import argparse
import json
import os
import sys
import tempfile
import time

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATASETS = {"pc_store": ("sqlite", "pc_store.db"), "demo_store": ("excel", "demo_store.xlsx")}


def as_number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return None


def same(expected, actual):
    e, a = as_number(expected), as_number(actual)
    if e is not None and a is not None:
        return abs(e - a) <= max(0.011, abs(e) * 0.001)
    return str(expected).strip() == str(actual).strip()


def is_correct(check, truth, rows):
    rows = [list(r.values()) for r in rows]
    if check == "rowcount":
        return len(rows) == int(truth[0][0])
    if not rows:
        return False
    if check == "scalar":
        return len(rows) == 1 and any(same(truth[0][0], v) for v in rows[0])
    if check == "top1":
        return any(same(truth[0][0], v) for v in rows[0])
    return len(rows) == len(truth) and all(
        any(any(same(name, v) for v in r) and any(same(val, v) for v in r) for r in rows) for name, val in truth
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["app", "model"], default="app")
    ap.add_argument("--backend-root", default=PROJECT)
    ap.add_argument("--questions", default=os.path.join(PROJECT, "tests", "benchmark", "questions.json"))
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    tmp = tempfile.mkdtemp(prefix="storeai_bench_")
    os.environ["STORE_AI_DATA_DIR"] = tmp
    os.environ.setdefault("STORE_AI_MODELS_DIR", os.path.join(PROJECT, "models"))
    sys.path.insert(0, args.backend_root)
    from backend.ai_engine import StoreAIEngine
    from backend.data_connector import UniversalDataConnector

    with open(args.questions, encoding="utf-8") as f:
        questions = json.load(f)
    if not questions:
        print("ملف الأسئلة فارغ.")
        return 1

    results = []
    for name in dict.fromkeys(q["dataset"] for q in questions):
        kind, filename = DATASETS[name]
        cfg = os.path.join(tmp, f"{name}.json")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump({"source_type": kind, "file_path": os.path.join(PROJECT, "data", filename)}, f)
        dc = UniversalDataConnector(config_path=cfg)
        for q in (x for x in questions if x["dataset"] == name):
            # محرك جديد لكل سؤال حتى لا يؤثر سؤال على غيره، ودون كتابة التحليل النصي لأنه لا يغير الأرقام
            ai = StoreAIEngine(dc)
            ai.formatter.generate_ai_deep_analysis = lambda *a, **k: ("", [])
            _, truth_rows, err = dc.execute_query(q["truth_sql"])
            if err:
                raise RuntimeError(f"{q['question']}: {err}")
            truth = [list(r.values()) for r in truth_rows]
            t0 = time.time()
            if args.mode == "app":
                rep = ai.process_manager_request(q["question"])
                sql, rows, how = rep["sql"], rep["data"], rep.get("answered_by") or rep["scenario"]
            else:
                sql, how = ai.generate_sql_with_llm(q["question"]), "model"
                _, rows, e = dc.execute_query(sql) if sql else ([], [], "no sql")
                if e and sql:
                    sql = ai.retry_sql_with_llm(q["question"], sql, e)
                    _, rows, e = dc.execute_query(sql) if sql else ([], [], "no sql")
            secs = time.time() - t0
            ok = is_correct(q["check"], truth, rows)
            results.append({**q, "ok": ok, "seconds": round(secs, 2), "how": how, "sql": sql,
                            "rows": len(rows), "got": [list(r.values()) for r in rows[:2]], "truth": truth[:2]})
            print(f"{'صح ' if ok else 'غلط'} {secs:5.1f}s {name:10} {q['question']}  [{how}]", flush=True)
        dc.close()

    good = sum(r["ok"] for r in results)
    print(f"\nالنتيجة: {good} من {len(results)} = {100 * good / len(results):.0f}%"
          f" | متوسط الوقت {sum(r['seconds'] for r in results) / len(results):.1f} ثانية")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=1, default=str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
