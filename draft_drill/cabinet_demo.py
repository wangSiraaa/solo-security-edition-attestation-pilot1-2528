"""清柜端演练：同稿两份副本、按次显示的保全、可跑处置与回查。

本演练单独构造“清柜端 + 两件同稿不同份副本”的场景，不改动原有演示的
借阅/断线基线，以便用另挂的 Git 基线对照旧样例。
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field

from .clock import Clock
from .custody import (
    ActiveReadingSessionProtected,
    CabinetFull,
    ClearingCabinet,
    CopyNotExpired,
    CustodyFact,
    DisposalReceipt,
    PreservationDirective,
    PreservationHoldBlocksDisposal,
    PreservationReceiptRequired,
    ReceivingLibraryNotEntitled,
    SealedSpaceUnavailable,
    standard_cabinet,
)
from .model import OpenDenied, Order
from .world import DrillWorld, standard_draft


WIDTH = 92


def _rule(char: str = "─") -> None:
    print(char * WIDTH)


def _heading(text: str) -> None:
    print("\n" + "=" * WIDTH)
    print(text)
    print("=" * WIDTH)


def _subheading(text: str) -> None:
    print("\n" + text)
    print("-" * len(text))


def _good(text: str) -> None:
    print(f"  [放行] {text}")


def _denied(text: str) -> None:
    print(f"  [拒绝] {text}")


def _info(text: str) -> None:
    print(f"  [信息] {text}")


@dataclass
class CopyFixture:
    """一件副本：其派生自的实际显示、持有事实与占用槽位。"""

    label: str
    fact: CustodyFact
    record: object
    terminal_reading: bool = False

    @property
    def copy_id(self) -> str:
        return self.fact.copy_id


@dataclass
class CabinetScenario:
    world: DrillWorld
    cabinet: ClearingCabinet
    copies: list[CopyFixture] = field(default_factory=list)

    def copy(self, label: str) -> CopyFixture:
        for fixture in self.copies:
            if fixture.label == label:
                return fixture
        raise KeyError(label)


def _show_copy(
    world: DrillWorld,
    *,
    purpose: str,
    retention_until_tick: int,
    label: str,
) -> CopyFixture:
    """让同一标准世界真正再显示一次，从该次显示派生一份独立副本。"""

    outcome = world.open_and_display(world.initial_grant)
    fact = world.desk.issue_custody_fact(
        outcome.delivery,
        purpose=purpose,
        retention_until_tick=retention_until_tick,
    )
    return CopyFixture(label=label, fact=fact, record=outcome.delivery, terminal_reading=True)


def build_scenario(
    *,
    cabinet_capacity: int = 2,
    sealed_space_free: int = 1,
    cabinet_id: str = "CAB-01",
    conservation_tick: int | None = None,
    with_preservation_directive: bool = True,
    preserved_retention_ticks: int = 50,
) -> CabinetScenario:
    """构造“两件同稿不同份”的清柜场景。

    - 普通件 `copy-routine`：今晚到期，必须退柜，未被保全。
    - 受保全件 `copy-preserved`：另一处理室已对其实显示下达保全指令。
    """

    world = DrillWorld.standard()
    grant = world.complete_loan()
    # 第一次显示发生在 golden path 中；为清柜场景额外再做两次真实显示。
    first = world.open_and_display(grant)
    retained_until = world.clock.current() + 1

    routine = world.desk.issue_custody_fact(
        first.delivery,
        purpose="night-shift-sample",
        retention_until_tick=retained_until,
    )
    routine_fixture = CopyFixture(label="copy-routine", fact=routine, record=first.delivery, terminal_reading=True)

    second = world.open_and_display(grant)
    preserved = world.desk.issue_custody_fact(
        second.delivery,
        purpose="restricted-draft-preservation",
        retention_until_tick=world.clock.current() + preserved_retention_ticks,
    )
    preserved_fixture = CopyFixture(label="copy-preserved", fact=preserved, record=second.delivery, terminal_reading=True)

    cabinet = standard_cabinet(
        world.clock,
        cabinet_id=cabinet_id,
        capacity=cabinet_capacity,
        sealed_space_free=sealed_space_free,
    )
    cabinet.custody_fact_authority = world.desk.authority
    cabinet.occupy(routine.copy_id)
    cabinet.occupy(preserved.copy_id)

    # 两名访客的会话都在读各自副本（普通件此时也在读）。
    cabinet.begin_reading(routine.copy_id)
    cabinet.begin_reading(preserved.copy_id)

    conservation_time = world.clock.current() if conservation_tick is None else conservation_tick
    if with_preservation_directive:
        cabinet.receive_preservation_directive(
            PreservationDirective(
                directive_id="PRES-2026-1207-001",
                copy_id=preserved.copy_id,
                delivery_id=preserved.delivery_id,
                manuscript_no=preserved.manuscript_no,
                issuing_room="另一处理室（依法保全）",
                received_tick=conservation_time,
                reason="该次真实显示须依法留存，等待接班批迁。",
            )
        )

    return CabinetScenario(
        world=world,
        cabinet=cabinet,
        copies=[routine_fixture, preserved_fixture],
    )


def _print_copies(scenario: CabinetScenario) -> None:
    _subheading("两件副本的持有事实（借稿端签发，按次显示绑定）")
    for fixture in scenario.copies:
        fact = fixture.fact
        directive = scenario.cabinet.directives_for(fact.copy_id, tick=scenario.world.clock.current())
        print(
            f"  {fixture.label:<16} 副本 {fact.copy_id}\n"
            f"      交付 {fact.delivery_id}｜稿号 {fact.manuscript_no}｜用途 {fact.purpose}\n"
            f"      到期时点 {fact.retention_until_tick}｜可处分 {sorted(fact.allowed_actions)}\n"
            f"      保全指令：{', '.join(d.directive_id for d in directive) or '无'}"
        )
    _info("相同稿号并不说明两个副本用途与持有期限一致：它们的 copy_id 分别绑到不同 display。")
    _info(f"清柜端剩余存储 {scenario.cabinet.remaining_storage}/{scenario.cabinet.capacity}")


def run_cabinet_demo() -> int:
    _heading("清柜端演练：同稿两份副本、按次显示保全、可跑处置与回查")
    scenario = build_scenario()
    _print_copies(scenario)

    # 5) 正常到期且清理完成的副本：先结束读会话，再做一次到期删除。
    _subheading("A. 普通件今晚退柜：结束会话后按到期删除")
    routine = scenario.copy("copy-routine")
    cabinet = scenario.cabinet
    cabinet.end_reading(routine.copy_id)
    receipt = cabinet.dispose(
        routine.fact,
        "delete",
        reason="普通件今晚到期，正常退柜。",
    )
    _good(
        f"实际删除 {routine.fact.copy_id}，留下窄回条 {receipt.receipt_id}："
        f"动作={receipt.action}，位置={receipt.location}，清柜端代次={receipt.cabinet_generation}"
    )
    before = cabinet.remaining_storage
    _info(f"删除后剩余存储 {cabinet.remaining_storage}/{cabinet.capacity}")

    # 1) 明确否定：已纳入保全的副本不能直接清除。
    _subheading("B. 已纳入保全的副本能否直接清除？否。")
    preserved = scenario.copy("copy-preserved")
    try:
        cabinet.dispose(preserved.fact, "delete", reason="试图直接清除受保全副本。")
        raise AssertionError("受保全副本竟可直接删除")
    except PreservationHoldBlocksDisposal as exc:
        _denied(str(exc))
    assert preserved.copy_id in cabinet.occupied

    # 2) 对照基线：旧阅览可续读，新取正文不能成功——此处在清柜端体现为
    #    “读会话存续时不能删除；即便结束会话，受保全副本仍不能删”。
    _subheading("C. 仍在读的受保全副本：先结束会话也不能删（保全优先）")
    cabinet.end_reading(preserved.copy_id)
    try:
        cabinet.dispose(preserved.fact, "delete", reason="会话结束后再试删除。")
        raise AssertionError("受保全副本在会话结束后仍被直接删除")
    except PreservationHoldBlocksDisposal as exc:
        _denied(str(exc))

    # 3) 原终端不换：代次是否变化取决于“该次显示的保全许可”，而非终端换新。
    _subheading("D. 原终端不换，只新增针对该次显示的保全许可：清理结果要变")
    alternate = build_scenario(
        cabinet_id="CAB-02",
        with_preservation_directive=False,
        preserved_retention_ticks=0,
    )
    alt_cabinet = alternate.cabinet
    alt_preserved = alternate.copy("copy-preserved")
    alt_cabinet.end_reading(alt_preserved.copy_id)
    # 对照：没有该次显示的保全指令时，同一副本可正常到期删除。
    try:
        alt_cabinet.dispose(alt_preserved.fact, "delete", reason="未受保全，正常到期删除。")
        alt_receipt = alt_cabinet.disposal_ledger.for_copy(alt_preserved.copy_id)[-1]
        _good(
            f"对照世界（无该次显示保全许可）删除成功 {alt_receipt.receipt_id}；"
            f"清柜端代次 {alt_receipt.cabinet_generation}"
        )
        alt_deleted = True
    except Exception as exc:  # 理论上不应发生
        _denied(f"对照世界意外失败：{exc}")
        alt_deleted = False
    assert alt_deleted
    # 本世界仅新增该次显示的保全许可（已由 receive_preservation_directive 记录）。
    try:
        cabinet.dispose(preserved.fact, "delete")
        raise AssertionError("新增该次显示保全后仍能删除")
    except PreservationHoldBlocksDisposal:
        _good("本世界仅新增了针对该次显示的保全许可，清理结果由“可删”变为“阻断”。")
    _info("终端身份与代次未换，仅保全许可范围变了，处置结果随之变化。")

    # 4) 保全许可不变、切换为无权接收保全数据的库：不能搬过去又报已妥善存放。
    _subheading("E. 保全许可不变，切到无权接收保全数据的库：不能谎报已妥善存放")
    entitled = cabinet.libraries["LIB-PRES-ENTITLED"]
    not_entitled = cabinet.libraries["LIB-PRES-NOT-ENTITLED"]
    # 先证明“有权库 + 接收确认”是可行路径（避免把无权拒绝写成空话）。
    receipt_from_entitled = entitled.issue_preservation_receipt(preserved.copy_id)
    try:
        cabinet.dispose(
            preserved.fact,
            "relocate",
            destination_library_id=not_entitled.library_id,
            preservation_receipt=not_entitled.issue_preservation_receipt(preserved.copy_id),
            reason="尝试迁到无权库。",
        )
        raise AssertionError("无权接收的库竟可接收保全数据")
    except ReceivingLibraryNotEntitled as exc:
        _denied(str(exc))
    assert preserved.copy_id in cabinet.occupied
    _info("随即以有权库迁置成功：")
    relocate_receipt = cabinet.dispose(
        preserved.fact,
        "relocate",
        destination_library_id=entitled.library_id,
        preservation_receipt=receipt_from_entitled,
        reason="经保全接收确认后从清柜机撤件。",
    )
    _good(
        f"经保全接收确认后迁置到 {relocate_receipt.location}，回条 {relocate_receipt.receipt_id}；"
        f"清柜端代次 {relocate_receipt.cabinet_generation}"
    )

    # 6) 回查：处置回条可独立于清柜端实时状态查询。
    _subheading("F. 独立回查：按副本/动作/回条号查询处置结果")
    _print_query(cabinet)
    assert cabinet.verify_receipt(receipt)
    assert cabinet.verify_receipt(relocate_receipt)
    _good("两张回条签名均可独立核验；无需依赖清柜端当前占用状态。")

    _run_shift_end_decision()

    _heading("清柜端演练结论")
    print("  1. 已依法纳入保全的借阅件不能直接清除；保全以“该次显示”为单位落实。")
    print("  2. 相同稿号的两份副本各有独立持有事实/用途/期限，处置按 copy_id 分别进行。")
    print("  3. 终端与代次不变，仅新增针对该次显示的保全许可，就能改变清理结果。")
    print("  4. 无权接收保全数据的库不能作为“已妥善存放”的去处，迁置须有接收确认。")
    print("  5. 处置留下窄回条，可独立按副本/动作/回条号回查。")
    _good("清柜端演练断言全部通过。")
    return 0


def _print_query(cabinet: ClearingCabinet) -> None:
    for receipt in cabinet.disposal_ledger.records:
        print(
            f"  {receipt.receipt_id}｜副本 {receipt.copy_id}｜稿号 {receipt.manuscript_no}\n"
            f"      动作 {receipt.action}｜去向 {receipt.location}｜代次 {receipt.cabinet_generation}\n"
            f"      交付 {receipt.delivery_id}｜原因：{receipt.reason}"
        )


def _run_shift_end_decision() -> None:
    """空位很紧的两件同稿：确定一项安排，做出可跑处置与回查，并报告实际代价。"""

    _heading("G. 空位很紧：两件同稿、普通件今晚退柜、另一件已有保全义务")
    scenario = build_scenario(cabinet_id="CAB-TIGHT", cabinet_capacity=2, sealed_space_free=1)
    cabinet = scenario.cabinet
    routine = scenario.copy("copy-routine")
    preserved = scenario.copy("copy-preserved")

    _info(
        f"清柜端 {cabinet.cabinet_id} 容量 {cabinet.capacity}，两件副本各占一槽，"
        f"剩余 {cabinet.remaining_storage}；已读会话访客 2 名；"
        f"获准封存空间 {cabinet.sealed_space_id} 剩 {cabinet.sealed_space_free} 槽。"
    )
    _info("普通件今晚必须退柜；另一件已有依法保全义务，不能直接清除。")
    _info("待定安排二选一：(A) 经保全接收确认后即从清柜机撤件；(B) 留在获准封存空间等接班批迁。")

    # 确定选择 A：立即撤件。代价见下班报告。
    decision = "A"
    report_lines: list[str] = []
    report_lines.append(f"决定采用方案 {decision}：经保全接收确认后即从清柜机撤件。")

    # 1) 安排已在读访客的会话。受保全副本的访客改在目标保全库继续查看；
    #    普通副本的访客随退柜结束会话。两段会话均被记为“中断/迁读”的代价。
    entitled = cabinet.libraries["LIB-PRES-ENTITLED"]
    preserved_reader = "访客P"
    routine_reader = "访客R"
    cabinet.end_reading(preserved.copy_id)
    report_lines.append(f"  - {preserved_reader} 的在读会话结束，改由 {entitled.library_id} 继续查看（成本：一次迁读中断）。")

    receipt_from_entitled = entitled.issue_preservation_receipt(preserved.copy_id)
    relocate_receipt = cabinet.dispose(
        preserved.fact,
        "relocate",
        destination_library_id=entitled.library_id,
        preservation_receipt=receipt_from_entitled,
        reason="方案A：保全接收确认后即从清柜机撤件。",
    )
    _good(
        f"受保全副本 {preserved.copy_id} 已迁置到 {relocate_receipt.location}，"
        f"回条 {relocate_receipt.receipt_id}。"
    )
    report_lines.append(
        f"  - 撤件消耗 {entitled.library_id} 接收槽 1 个；{entitled.library_id} 剩余 {entitled.free_slots}。"
    )

    # 2) 撤件后释放的清柜槽位即为今晚临时空间：普通件按到期删除。
    cabinet.end_reading(routine.copy_id)
    report_lines.append(f"  - {routine_reader} 的在读会话随普通件退柜结束（成本：一次退柜中断）。")
    delete_receipt = cabinet.dispose(
        routine.fact,
        "delete",
        reason="普通件今晚到期，拆除临时空间后退柜。",
    )
    _good(
        f"普通件 {routine.copy_id} 已删除，回条 {delete_receipt.receipt_id}；"
        f"撤件后清柜端剩余 {cabinet.remaining_storage}/{cabinet.capacity}。"
    )

    # 3) 回查：按副本、按动作、按回条号独立查询。
    _subheading("G.1 独立回查处置结果")
    rel = cabinet.disposal_ledger.for_copy(preserved.copy_id)
    dele = cabinet.disposal_ledger.for_action("delete")
    by_id = cabinet.disposal_ledger.get(delete_receipt.receipt_id)
    assert rel and rel[-1].action == "relocate"
    assert dele and dele[-1].copy_id == routine.copy_id
    assert by_id.copy_id == routine.copy_id
    assert cabinet.verify_receipt(relocate_receipt) and cabinet.verify_receipt(delete_receipt)
    _print_query(cabinet)
    _good("按副本/按动作/按回条号三种查询一致，且两张回条签名可独立核验。")

    # 4) 下班报告：体现该做法的实际代价。
    _subheading("G.2 下班报告（方案 A 的实际代价）")
    report_lines.append(
        f"  - 清柜端代次由 0 增至 {cabinet.generation}（两次实际处分，两次代次推进）。"
    )
    report_lines.append(
        f"  - 保全库 {entitled.library_id} 接收槽 -1；获准封存空间 {cabinet.sealed_space_id} "
        f"未占用（剩 {cabinet.sealed_space_free}，留作接班批迁余量）。"
    )
    report_lines.append(
        f"  - 两段在读访客会话均中断：{preserved_reader} 迁读、{routine_reader} 退柜；"
        f"普通件被拆除前需等待其会话结束。"
    )
    report_lines.append(
        f"  - 收尾时清柜端剩余 {cabinet.remaining_storage}/{cabinet.capacity}，"
        f"可接今晚下一件进柜。"
    )
    report_lines.append(
        "  - 对照方案 B（留封存空间等接班批迁）的代价：保全库槽 0；但需占用封存空间 1 槽，"
        "且受保全副本今晚仍留在待迁队列，接班时必须再次处置与回查。本班选择 A 以避免积压。"
    )
    for line in report_lines:
        print(f"  {line}")



if __name__ == "__main__":
    raise SystemExit(run_cabinet_demo())
