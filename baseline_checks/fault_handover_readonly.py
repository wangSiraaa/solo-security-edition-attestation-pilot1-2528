"""核验二：备查机凭工位能力接手；接单终端只能登记，不能执行专人动作。

同时验证全程只读：任何新开底稿的尝试都被拒绝并在哈希链留痕。
"""

from fault_drill.errors import DraftOpenForbidden, IntakeTerminalCannotAct
from fault_drill.catalog import DGN_PINNED_GENERATION_REVIEW
from fault_drill.world import (
    M_DUTY,
    STATION_A,
    STATION_B,
    STATION_INTAKE,
    TI_INTAKE,
    TM_A,
    TM_B,
    FaultWorld,
)

SHIFT = "shift-check"
world = FaultWorld.standard()
ticket = world.ticket_shown

# 接单终端可以登记来件。
world.intake.register(ticket, TI_INTAKE, SHIFT)

# 合格维护员在接单终端登记后，受理仍被终端类型门挡住。
world.registry.check_in(M_DUTY, STATION_INTAKE, TI_INTAKE)
try:
    world.desk.accept_ticket(
        ticket, world.m_duty, STATION_INTAKE, TI_INTAKE, SHIFT
    )
    raise AssertionError("intake terminal must not accept a specialist ticket")
except IntakeTerminalCannotAct:
    pass

# 备查机（唯一具备旧代次能力）由晚到维护员受理并执行旧代次重看。
world.desk.accept_ticket(ticket, world.m_late, STATION_B, TM_B, SHIFT)
world.desk.issue_authorization(
    ticket.ticket_id,
    world.m_late,
    STATION_B,
    frozenset({DGN_PINNED_GENERATION_REVIEW}),
    SHIFT,
)
run = world.desk.run_diagnostic(
    ticket.ticket_id,
    DGN_PINNED_GENERATION_REVIEW,
    world.m_late,
    STATION_B,
    TM_B,
    SHIFT,
)
assert "state-r" in run.finding

# 全程只读：禁止新开底稿。
try:
    world.desk.attempt_open_draft(ticket.ticket_id, world.m_late, STATION_B)
    raise AssertionError("a fault investigation must never open a draft")
except DraftOpenForbidden:
    pass

world.journal.verify_chain()
print("Intake-only terminal registers but cannot act; backup station takes over.")
print(f"  old-generation review run={run.run_id} at {run.station_id}; chain intact.")
