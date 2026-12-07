"""F7 两库对账 CLI：差异清单为空时退出码 0，否则退出码 1。"""
from __future__ import annotations

import argparse
import json
import sys

from ..services.reconcile_service import reconcile


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    result = reconcile()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        counts = result["counts"]
        print(f"对账时间：{result['generated_at']}")
        print(
            f"MySQL {counts['mysql_rows']} 行 / MongoDB {counts['mongo_rows']} 行；"
            f"缺档 {counts['missing_in_mongo']}+{counts['missing_in_mysql']}，"
            f"薪资差异 {counts['salary_diff']}，"
            f"状态差异 {counts['status_diff']}，"
            f"部门差异 {counts['dept_diff']}"
        )
        if counts["total_diff"] == 0:
            print("对账通过：差异为 0")
        else:
            print("差异示例：")
            for key, items in result["examples"].items():
                if items:
                    print(f"  {key}: {items[:5]}")
    sys.exit(0 if result["counts"]["total_diff"] == 0 else 1)


if __name__ == "__main__":
    main()
