"""命令行入口。"""

from __future__ import annotations

import argparse

from .demo import run_demo


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m draft_drill",
        description="本地虚拟终端、状态核验器与借稿台演练",
    )
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("demo", help="运行完整端到端演练（默认）")
    subparsers.add_parser(
        "publicity",
        help="运行公示核验演练（室内登记留室内，门厅凭公开样章独立核验）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command in (None, "demo"):
        return run_demo()
    if args.command == "publicity":
        from .publicity.demo import run_demo as run_publicity_demo

        return run_publicity_demo()
    parser.error(f"未知命令：{args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
