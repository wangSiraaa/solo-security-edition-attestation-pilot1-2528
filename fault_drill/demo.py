"""故障台/维护台端到端演练。

四个可重放场景，全部断言可核对：
A. 当班先放行一份范围受限诊断（方案一：立即处理）；
B. 接单终端可登记来件、不能执行专人动作；备查机凭什么接手（旧代次能力）；
C. 改显示事实、不改维护员资格 → 可取得的诊断有差别；
D. 跨班从现地封存证物重建（方案二），封存材料不得成为再次开稿理由。
"""

from __future__ import annotations

import copy
from typing import Any

from draft_drill.security import SignedMessage
from .catalog import (
    DGN_DELIVERY_CHAIN_AUDIT,
    DGN_OPEN_FAILURE_TRACE,
    DGN_PAGE_SYMPTOM_CHECK,
    DGN_PINNED_GENERATION_REVIEW,
)
from .dossier import DossierBuilder
from .errors import (
    DraftOpenForbidden,
    EvidenceSealed,
    FactDoesNotSupportDiagnostic,
    IntakeTerminalCannotAct,
    MaintainerNotQualified,
    StationLacksCapability,
)
from .journal import (
    EV_DIAGNOSTIC_DENIED,
    EV_DRAFT_OPEN_DENIED,
    EV_TICKET_REGISTERED,
)
from .model import DossierSpec
from .world import (
    M_DUTY,
    M_INTERN,
    M_LATE,
    STATION_A,
    STATION_B,
    STATION_INTAKE,
    TI_INTAKE,
    TM_A,
    TM_B,
    TICKET_BLANK,
    TICKET_SHOWN,
    FaultWorld,
)

WIDTH = 92
SHIFT_ON_DUTY = "shift-20261207-night"
SHIFT_NEXT = "shift-20261208-early"


def rule(char: str = "─") -> None:
    print(char * WIDTH)


def heading(text: str) -> None:
    print("\n" + "=" * WIDTH)
    print(text)
    print("=" * WIDTH)


def subheading(text: str) -> None:
    print("\n" + text)
    print("-" * len(text))


def good(text: str) -> None:
    print(f"  [放行] {text}")


def denied(text: str) -> None:
    print(f"  [拒绝] {text}")


def info(text: str) -> None:
    print(f"  [信息] {text}")


def print_dossier(spec: DossierSpec, signature: SignedMessage) -> None:
    print(
        "  工单材料（可核对来路）：\n"
        f"    工单={spec.ticket_id} 订单={spec.order_id} 稿号={spec.manuscript_no}\n"
        f"    当班真实代次={spec.current_generation}\n"
        f"    是否实际显示={spec.actual_display_occurred}\n"
        f"    允许转出的有限诊断={list(spec.transferable_diagnostics)}\n"
        f"    调查范围={list(spec.investigation_scope)}\n"
        f"    原证条目（含 occurred 区分已显示/未显示）："
    )
    for entry in spec.evidence_entries:
        print(
            f"      - {entry['evidence_id']} type={entry['evidence_type']} "
            f"occurred={entry['occurred']} digest={entry['digest'][:16]}…"
        )
    print(
        f"    材料摘要={spec.digest[:20]}… 签名权威={signature.authority} "
        f"班次={spec.shift_tag}"
    )


def scenario_a_limited_now(world: FaultWorld) -> None:
    heading("场景 A：当班先放行一份范围受限诊断，供立即处理")
    ticket = world.ticket_shown
    world.intake.register(ticket, TM_A, SHIFT_ON_DUTY)
    acceptance = world.desk.accept_ticket(
        ticket, world.m_duty, STATION_A, TM_A, SHIFT_ON_DUTY
    )
    good(f"维护台实际受理 {ticket.ticket_id}（受理人 {acceptance.staff_id}）。")

    # 终端核验侧：当班真实代次 / 是否实际显示 / 允许转出的有限诊断。
    builder = DossierBuilder(world.authority)
    spec, signature = builder.build(
        ticket,
        transferable_diagnostics=frozenset({DGN_PAGE_SYMPTOM_CHECK}),
        shift_tag=SHIFT_ON_DUTY,
    )
    print_dossier(spec, signature)
    world.desk.dossier_verifier.verify(spec, signature, ticket)
    good("材料签名、摘要与工单现地事实逐项核对通过。")

    # 只放行这一份范围受限的诊断。
    limited = world.desk.issue_authorization(
        ticket.ticket_id,
        world.m_duty,
        STATION_A,
        frozenset({DGN_PAGE_SYMPTOM_CHECK}),
        SHIFT_ON_DUTY,
    )
    run = world.desk.run_diagnostic(
        ticket.ticket_id, DGN_PAGE_SYMPTOM_CHECK,
        world.m_duty, STATION_A, TM_A, SHIFT_ON_DUTY,
    )
    good(f"授权 {limited.authorization_id} 放行诊断，生成 {run.run_id}。")
    print(f"      结论：{run.finding}")

    # 未授权的专人诊断在同一工位不能执行。
    try:
        world.desk.run_diagnostic(
            ticket.ticket_id, DGN_DELIVERY_CHAIN_AUDIT,
            world.m_duty, STATION_A, TM_A, SHIFT_ON_DUTY,
        )
        raise AssertionError("未授权的专人诊断竟被执行")
    except Exception as exc:
        denied(f"链路审计未获授权：{exc}")

    # 只读纪律：任何新开底稿都被拒绝并留痕。
    try:
        world.desk.attempt_open_draft(ticket.ticket_id, world.m_duty, STATION_A)
        raise AssertionError("故障调查竟可新开底稿")
    except DraftOpenForbidden as exc:
        denied(str(exc))

    world.journal.verify_chain()
    denied_events = [
        e for e in world.journal.entries if e.event_type == EV_DIAGNOSTIC_DENIED
    ]
    open_denied = [
        e for e in world.journal.entries if e.event_type == EV_DRAFT_OPEN_DENIED
    ]
    assert denied_events and open_denied
    good("只追加日志哈希链完整；拒绝动作（含禁止开稿）均已留痕。")


def scenario_b_intake_and_handover(world: FaultWorld) -> None:
    heading("场景 B：接单终端只能登记；备查机凭“旧代次查看能力”接手")
    ticket = world.ticket_shown

    # 接单终端登记来件：可以。
    world.intake.register(ticket, TI_INTAKE, SHIFT_ON_DUTY)
    registered = [
        e for e in world.journal.entries
        if e.event_type == EV_TICKET_REGISTERED and e.payload["ticket_id"] == ticket.ticket_id
    ]
    good(f"接单终端 {TI_INTAKE} 已登记来件（日志 {registered[-1].seq}）。")

    # 接单终端尝试受理/执行专人动作：不可以。
    # 先让合格维护员在接单台正确登记，确保挡下它的是“终端类型”而不是“未登记”。
    world.registry.check_in(M_DUTY, STATION_INTAKE, TI_INTAKE)
    try:
        world.desk.accept_ticket(
            ticket, world.m_duty, STATION_INTAKE, TI_INTAKE, SHIFT_ON_DUTY
        )
        raise AssertionError("接单终端竟能受理专人工单")
    except IntakeTerminalCannotAct as exc:
        denied(str(exc))

    # 备查机（工位 B，唯一有旧代次能力）由晚到维护员受理接手。
    acceptance = world.desk.accept_ticket(
        ticket, world.m_late, STATION_B, TM_B, SHIFT_ON_DUTY
    )
    good(f"晚到维护员在备查机 {TM_B} 实际受理，接手 {ticket.ticket_id}。")
    auth = world.desk.issue_authorization(
        ticket.ticket_id, world.m_late, STATION_B,
        frozenset({DGN_PINNED_GENERATION_REVIEW, DGN_PAGE_SYMPTOM_CHECK}),
        SHIFT_ON_DUTY,
    )
    run = world.desk.run_diagnostic(
        ticket.ticket_id, DGN_PINNED_GENERATION_REVIEW,
        world.m_late, STATION_B, TM_B, SHIFT_ON_DUTY,
    )
    good(
        f"授权 {auth.authorization_id} 下，备查机重看旧代次成功（{run.run_id}）："
        f"{run.finding[:48]}…"
    )

    # 同样的“旧代次重看”在没有该能力的工位 A 必须失败。
    world.desk.issue_authorization(
        ticket.ticket_id, world.m_duty, STATION_A,
        frozenset({DGN_PINNED_GENERATION_REVIEW}), SHIFT_ON_DUTY,
    )
    try:
        world.desk.run_diagnostic(
            ticket.ticket_id, DGN_PINNED_GENERATION_REVIEW,
            world.m_duty, STATION_A, TM_A, SHIFT_ON_DUTY,
        )
        raise AssertionError("工位 A 竟能重看旧代次")
    except StationLacksCapability as exc:
        denied(str(exc))


def scenario_c_fact_changes_qualification_fixed(world: FaultWorld) -> None:
    heading("场景 C：改显示事实、不动维护员资格 → 可取得的诊断有差别")
    # 两张工单用同一名合格维护员（资格恒定），仅“是否实际显示”不同。
    for ticket in (world.ticket_shown, world.ticket_blank):
        world.intake.register(ticket, TM_A, SHIFT_ON_DUTY)
        world.desk.accept_ticket(ticket, world.m_duty, STATION_A, TM_A, SHIFT_ON_DUTY)
        world.desk.issue_authorization(
            ticket.ticket_id, world.m_duty, STATION_A,
            frozenset(
                {
                    DGN_PAGE_SYMPTOM_CHECK,
                    DGN_PINNED_GENERATION_REVIEW,
                    DGN_DELIVERY_CHAIN_AUDIT,
                    DGN_OPEN_FAILURE_TRACE,
                }
            ),
            SHIFT_ON_DUTY,
        )

    shown, blank = world.ticket_shown, world.ticket_blank
    subheading("C.1 有真实显示回条：可做链路审计/旧代次重看")
    run_audit = world.desk.run_diagnostic(
        shown.ticket_id, DGN_DELIVERY_CHAIN_AUDIT,
        world.m_duty, STATION_A, TM_A, SHIFT_ON_DUTY,
    )
    good(f"{shown.ticket_id} 链路审计 {run_audit.run_id} 成功。")

    subheading("C.2 无显示成果：需要实际显示的诊断被事实门拒绝")
    try:
        world.desk.run_diagnostic(
            blank.ticket_id, DGN_PINNED_GENERATION_REVIEW,
            world.m_duty, STATION_A, TM_A, SHIFT_ON_DUTY,
        )
        raise AssertionError("无显示事实竟能重看旧代次")
    except FactDoesNotSupportDiagnostic as exc:
        denied(str(exc))
    try:
        world.desk.run_diagnostic(
            blank.ticket_id, DGN_DELIVERY_CHAIN_AUDIT,
            world.m_duty, STATION_A, TM_A, SHIFT_ON_DUTY,
        )
        raise AssertionError("无显示事实竟能做链路审计")
    except FactDoesNotSupportDiagnostic as exc:
        denied(str(exc))

    # 但不需要实际显示的两条诊断仍可执行。
    symptom = world.desk.run_diagnostic(
        blank.ticket_id, DGN_PAGE_SYMPTOM_CHECK,
        world.m_duty, STATION_A, TM_A, SHIFT_ON_DUTY,
    )
    trace = world.desk.run_diagnostic(
        blank.ticket_id, DGN_OPEN_FAILURE_TRACE,
        world.m_duty, STATION_A, TM_A, SHIFT_ON_DUTY,
    )
    good(f"{blank.ticket_id} 仍可做症状核对（{symptom.run_id}）与未显示成因追溯（{trace.run_id}）。")
    print(f"      追溯结论：{trace.finding}")

    subheading("C.3 资格门独立：事实不变，把维护员换成不合格者即被拒")
    try:
        world.desk.run_diagnostic(
            shown.ticket_id, DGN_PAGE_SYMPTOM_CHECK,
            world.m_intern, STATION_A, TM_A, SHIFT_ON_DUTY,
        )
        raise AssertionError("不合格人员竟能执行诊断")
    except MaintainerNotQualified as exc:
        denied(str(exc))
    info("事实（真实显示）完全未改，仅人员资格不同：专人动作仍被资格门挡住。")


def scenario_d_cross_shift_rebuild(base: FaultWorld) -> None:
    heading("场景 D：跨班从现地封存证物重建（封存材料不得成为再次开稿理由）")
    world = copy.deepcopy(base)
    ticket = world.ticket_shown

    # 当班：受理、做一项诊断、封存原证。
    world.intake.register(ticket, TM_A, SHIFT_ON_DUTY)
    world.desk.accept_ticket(ticket, world.m_duty, STATION_A, TM_A, SHIFT_ON_DUTY)
    world.desk.issue_authorization(
        ticket.ticket_id, world.m_duty, STATION_A,
        frozenset({DGN_PAGE_SYMPTOM_CHECK}), SHIFT_ON_DUTY,
    )
    run = world.desk.run_diagnostic(
        ticket.ticket_id, DGN_PAGE_SYMPTOM_CHECK,
        world.m_duty, STATION_A, TM_A, SHIFT_ON_DUTY,
    )
    builder = DossierBuilder(world.authority)
    spec, signature = builder.build(
        ticket, frozenset({DGN_PAGE_SYMPTOM_CHECK}), SHIFT_ON_DUTY
    )
    world.desk.seal_evidence(ticket.ticket_id, world.m_duty, STATION_A, SHIFT_ON_DUTY)
    good(f"已完成 {run.run_id} 并封存原证（封存事件 seq={ticket.sealed_event_seq}）。")

    # 封存后追加/改写原证被拒，且不能据此再次开稿。
    try:
        world.desk.append_evidence_after_seal(ticket.ticket_id)
        raise AssertionError("封存后竟可追加原证")
    except EvidenceSealed as exc:
        denied(str(exc))
    try:
        world.desk.attempt_open_draft(ticket.ticket_id, world.m_duty, STATION_A)
        raise AssertionError("封存材料竟成为再次开稿理由")
    except DraftOpenForbidden as exc:
        denied(str(exc))

    # 新班：晚到维护员在备查机从现地封存证物重建（不新开底稿）。
    rebuilt_ticket, new_auth = world.desk.rebuild_from_sealed(
        ticket, world.m_late, STATION_B, TM_B, SHIFT_NEXT, spec, signature
    )
    good(
        f"跨班重建成功：{rebuilt_ticket.ticket_id} 改派给 {rebuilt_ticket.assigned_to}，"
        f"新授权 {new_auth.authorization_id}（范围仍受调查范围约束）。"
    )
    rebuilt_run = world.desk.run_diagnostic(
        ticket.ticket_id, DGN_PINNED_GENERATION_REVIEW,
        world.m_late, STATION_B, TM_B, SHIFT_NEXT,
    )
    good(f"重建后在备查机完成旧代次重看 {rebuilt_run.run_id}，全程只读。")

    world.journal.verify_chain()
    subheading("后续人员可看到的“哪项工作已作”摘要")
    for item in world.desk.work_summary(ticket.ticket_id):
        print(f"  seq={item['seq']:>2} {item['event_type']:<24} 执行人={item['actor']}")
    good("哈希链完整；封存证物只被只读重建，未触发任何新开底稿。")


def print_public_bulletin_separation(world: FaultWorld) -> None:
    heading("附：维护员专见信息与对外故障告示分开")
    ticket = world.ticket_shown
    world.desk.accept_ticket(ticket, world.m_duty, STATION_A, TM_A, SHIFT_ON_DUTY)
    bulletin = world.desk.publish_bulletin(
        ticket.ticket_id, (DGN_PAGE_SYMPTOM_CHECK,)
    )
    for line in bulletin.public_lines:
        print(f"  [对外告示] {line}")
    assert not bulletin.contains_specialist_info(world.desk.specialist_ids())
    good("告示只含公开口径；专人诊断编号一律不出现。")
    try:
        world.desk.publish_bulletin(
            ticket.ticket_id, (DGN_PAGE_SYMPTOM_CHECK, DGN_DELIVERY_CHAIN_AUDIT)
        )
        raise AssertionError("告示竟混入专人诊断")
    except Exception as exc:
        denied(f"试图把专人诊断写进告示被拒：{exc}")


def run_fault_demo() -> int:
    print("故障台 / 维护台本地演练：真实来源接手、受限诊断门控、原证封存与跨班重建")
    print("沿用 FICTIONAL_LOCAL_DEVICE_DOUBLE；全程只读，禁止新开任何底稿。")

    root = FaultWorld.standard()

    scenario_a_limited_now(copy.deepcopy(root))
    scenario_b_intake_and_handover(copy.deepcopy(root))
    scenario_c_fact_changes_qualification_fixed(copy.deepcopy(root))
    scenario_d_cross_shift_rebuild(copy.deepcopy(root))
    print_public_bulletin_separation(copy.deepcopy(root))

    heading("结论")
    print("  1. 备查机接手的依据是工位能力（唯一可重看旧代次）+ 合格维护员登记 + 受理，而非来件本身。")
    print("  2. 接单终端可登记来件，但任何需专人访问的受理/诊断都被 INTAKE_TERMINAL_CANNOT_ACT 拒绝。")
    print("  3. 维护员资格恒定时，是否实际显示决定可取得的诊断：无显示事实只能做症状/未显示追溯。")
    print("  4. 已发生显示回条与未发生成果用 occurred 与证据类型明确区分，并进入材料摘要链。")
    print("  5. 原证封存后只能只读重建；封存不产生任何新开底稿能力，全部动作经哈希链留痕。")
    good("全部故障演练断言通过。")
    return 0
