import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.api_bridge import StoreAPIBridge

def test_concurrent_access():
    print("Initializing StoreAPIBridge...")
    bridge = StoreAPIBridge()

    errors = []

    def task_kpis():
        try:
            res = bridge.get_kpis()
            assert "total_revenue" in res or "cards" in res
            print("task_kpis completed successfully")
        except Exception as e:
            errors.append(f"task_kpis error: {e}")

    def task_ai_status():
        try:
            res = bridge.get_ai_status()
            assert "text" in res
            print("task_ai_status completed successfully")
        except Exception as e:
            errors.append(f"task_ai_status error: {e}")

    def task_ask_ai_1():
        try:
            res = bridge.ask_ai("كم إجمالي المبيعات؟")
            assert "response" in res or "summary" in res or "error" not in res
            print("task_ask_ai_1 completed successfully")
        except Exception as e:
            errors.append(f"task_ask_ai_1 error: {e}")

    def task_ask_ai_2():
        try:
            res = bridge.ask_ai("ما هي المنتجات الأكثر مبيعا؟")
            assert "response" in res or "summary" in res or "error" not in res
            print("task_ask_ai_2 completed successfully")
        except Exception as e:
            errors.append(f"task_ask_ai_2 error: {e}")

    def task_custom_chart():
        try:
            res = bridge.generate_custom_chart("مقارنة مبيعات الفروع")
            print("task_custom_chart completed successfully")
        except Exception as e:
            errors.append(f"task_custom_chart error: {e}")

    print("Launching concurrent tasks in ThreadPoolExecutor...")
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = [
            executor.submit(task_kpis),
            executor.submit(task_ai_status),
            executor.submit(task_ask_ai_1),
            executor.submit(task_ask_ai_2),
            executor.submit(task_custom_chart)
        ]
        for f in futures:
            f.result()

    if errors:
        print(f"FAILED with {len(errors)} errors:")
        for err in errors:
            print("  -", err)
        sys.exit(1)
    else:
        print("ALL CONCURRENT TASKS PASSED WITH ZERO CRASHES!")

if __name__ == "__main__":
    test_concurrent_access()
