"""音频交班端到端演练的打印与总入口。

运行：``python3 audio_handover.py`` 或 ``python3 -m audio_drill``。
默认把真实 WAV / 侧车 / 隔离件写到 ``./.audio-handover-state/``
（已在 .gitignore 中忽略）；测试可传入临时根目录。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Optional

from .facts import assert_short_check_invariants
from .scenarios import SCENARIOS, ScenarioResult

WIDTH = 96
SUCCESS_MARKER = "全部音频交班端到端断言通过"


def rule(char: str = "─") -> None:
    print(char * WIDTH)


def heading(text: str) -> None:
    print("\n" + "=" * WIDTH)
    print(text)
    print("=" * WIDTH)


def print_scenario(result: ScenarioResult, index: int) -> None:
    heading(f"场景 {index}：{result.title}")
    for event in result.events:
        print(f"  {event}")
    print("\n  核验项：")
    for check in result.checks:
        mark = "[通过]" if check.passed else "[失败]"
        line = f"  {mark} {check.name}"
        print(line)
        if not check.passed and check.detail:
            print(f"         └─ {check.detail}")
    if result.answer and result.key == "golden-method-b":
        ans = result.answer
        print("\n  ┌" + "─" * (WIDTH - 3))
        print("  │ 明早可留到早晨的样件（交付侧凭实际文件判定）：")
        print(f"  │   样件编号：{ans['sample_id']}")
        print(f"  │   指定小段：{ans['segment']}")
        print(f"  │   实显锚点：{ans['delivery_id']} / 版号 {ans['displayed_version']} / {ans['combination_id']}")
        print(f"  │   实际文件：{ans['wav_path']}")
        print(f"  │   归属人：{ans['owner_id']}（机器 {ans['custodian_machine_id']}）")
        print(f"  │   可用期至：{ans['valid_until']}")
        print(f"  │   音频 SHA256：{ans['audio_sha256']}")
        print(f"  │   合规接领：{ans['claim_id']} / 交班 {ans['handover_id']}")
        print(f"  │   早晨审计码：{ans['morning_audit_code']}")
        for quar in ans.get("quarantined", []):
            print(f"  │   已隔离：{quar['id']} [{quar['code']}] {quar['path']}")
        print("  └" + "─" * (WIDTH - 3))


def run_audio_demo(state_root: Optional[str | Path] = None) -> int:
    root = Path(state_root) if state_root is not None else Path.cwd() / ".audio-handover-state"
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    print("本地演练：合成朗读样件 · 样件归属与可用期 · 夜班交班核放 · 迟到命令生效边界")
    print("全部音频均为标准库确定性合成的虚构样声（FICTIONAL_SYNTHETIC_READING_SAMPLE）。")
    print("Git 分线：借稿初版（初始材料 db1625e）/ 新开发（audio_drill 子系统）。")

    heading("0. 参照随附短测还原交付簿上的实显版号与核准机件")
    for line in assert_short_check_invariants():
        print(f"  [短测] {line}")

    results: list[ScenarioResult] = []
    for index, scenario_fn in enumerate(SCENARIOS, start=1):
        scenario_root = root / f"{index:02d}-{scenario_fn.__name__}"
        result = scenario_fn(scenario_root)
        results.append(result)
        print_scenario(result, index)

    heading("结论：晚班接手后哪份样件还可以留到明早")
    golden = results[0]
    ans = golden.answer or {}
    print(f"  1. 唯一可留到明早（2026-12-08 08:00 前）的有权样件是 {ans.get('sample_id')}：")
    print(f"     它是《夜航密样》GAO-2026-014 交付账 {ans.get('delivery_id')} 实显 {ans.get('displayed_version')}")
    print(f"     （{ans.get('combination_id')}，机件 FONT-SONG@2.4.1 + RENDERER-PRESS@4.0.2 + ATTACH-SCREEN@1.1.0）")
    print(f"     第一段“{ans.get('segment')}”的合成样声，经已批准交班 {ans.get('handover_id')}、")
    print(f"     接班人 {ans.get('owner_id')} 先签交接、交班机消费已办件后核放实际暂存音频，")
    print(f"     唯一权威 WAV 落在 {ans.get('custodian_machine_id')} 的受限空间：{ans.get('wav_path')}")
    print("  2. 同一笔正常交班真正改变了持有人：归属侧车由交班机签发，链条")
    print("     阅稿员 READER-YU（制作）→ 交班机 HO-STATION-01（暂存核放）→ 程夜 NIGHT-HEIR-02（持有）；")
    print("     暂存原件接领后即核放离开，重复提交只幂等返回 CLM-001，不多出样件。")
    print("  3. 限制生效时点：午夜缩短/销毁命令在 00:05/00:20 仅送达交班机治理收件箱时，")
    print("     只改交班机记录；迟到命令未应用到 HT-NIGHT-02 的实际归属侧车前，")
    print("     明早 07:30 交付侧仍凭实际文件核验到归属程夜、可用期到 08:00 并可重开。")
    print("     一旦命令送达接班机并改写侧车/清除 WAV（场景 5），限制即刻生效，早晨即无幸存者。")
    print("  4. 交班机侧在接领后已无暂存音频，迟到命令后交班机不能重开/补发；")
    print("     未交班的 OUTSIDER-09 与原持有人 READER-YU 重开实际文件均被归属核验拒绝。")
    print("  5. 旧室私复制副本与“整份全文合成声”已被隔离（QUAR 记录）；")
    print("     可阅全文始终只走钉住阅读会话，从未被代作可转交流转件。")

    all_ok = all(result.ok for result in results)
    failed = [result.key for result in results if not result.ok]
    if all_ok:
        good(SUCCESS_MARKER)
        return 0
    print(f"  [失败] 未通过场景：{failed}")
    return 1


def good(text: str) -> None:
    print(f"  [放行] {text}")


def main(argv: Optional[list[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    state_root: Optional[str] = None
    if args and args[0] in ("--state-root", "-s"):
        state_root = args[1] if len(args) > 1 else None
    elif args and not args[0].startswith("-"):
        state_root = args[0]
    return run_audio_demo(state_root)


if __name__ == "__main__":
    raise SystemExit(main())
