#!/usr/bin/env python3
"""仓库根目录故障演练入口：python3 fault_drill.py"""

from fault_drill.demo import run_fault_demo


if __name__ == "__main__":
    raise SystemExit(run_fault_demo())
