"""
أداة توليد مفاتيح التفعيل التجارية لعملاء Store AI (تُشغَّل على جهاز المطور فقط).
الاستخدام:
    python scripts/generate_license_key.py <HWID> [PLAN]
"""
import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)

from backend.commercial.security import LicenseManager


def main() -> int:
    if len(sys.argv) < 2:
        hwid = LicenseManager.get_machine_hwid()
        print("الاستخدام: python scripts/generate_license_key.py <HWID> [PRO|ENT]")
        print(f"بصمة هذا الجهاز (HWID): {hwid}")
        print(f"مفتاح مقترح لهذا الجهاز: {LicenseManager.generate_license_key(hwid, plan='PRO')}")
        return 0
    hwid = sys.argv[1].strip()
    plan = sys.argv[2].strip().upper() if len(sys.argv) > 2 else "PRO"
    key = LicenseManager.generate_license_key(hwid, plan=plan)
    print(f"HWID: {hwid}")
    print(f"PLAN: {plan}")
    print(f"LICENSE_KEY: {key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
