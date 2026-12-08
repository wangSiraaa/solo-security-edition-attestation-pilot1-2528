"""组装故障台/维护台标准演练世界。

只读原证来自旧系统（draft_drill）的两类独立观察：
- 一次办成的开稿确会入账 → ReadonlyDisplayEvidence（已发生的显示回条）；
- 断线后只能续读已打开部分、新开被拒 → NoDisplayEvent（未发生成果）。
本世界不复制底稿正文，只投影可核对的标识与摘要。
"""

from __future__ import annotations

from draft_drill.clock import Clock
from draft_drill.model import DeskUnreachable
from draft_drill.security import LocalHmacAuthority
from draft_drill.world import DrillWorld
from .catalog import (
    CAP_OLD_GENERATION_REVIEW,
    DGN_DELIVERY_CHAIN_AUDIT,
    DGN_OPEN_FAILURE_TRACE,
    DGN_PAGE_SYMPTOM_CHECK,
    DGN_PINNED_GENERATION_REVIEW,
)
from .desk import MaintenanceDesk
from .intake import FaultIntake
from .journal import FaultJournal
from .model import (
    Maintainer,
    NoDisplayEvent,
    ReadonlyDisplayEvidence,
    Station,
    Terminal,
    FaultTicket,
    TERMINAL_INTAKE_ONLY,
    TERMINAL_MAINTENANCE,
)
from .station import StationRegistry

FAULT_DESK_KEY = b"drill-only-fictional-fault-desk-key"

# 工位 / 终端 / 人员编号。
STATION_A = "ST-DUTY-A"
STATION_B = "ST-BACKUP-B"
STATION_INTAKE = "ST-INTAKE"
TM_A = "TM-DUTY-A-1"
TM_B = "TM-BACKUP-B-1"
TI_INTAKE = "TI-INTAKE-1"
M_DUTY = "M-DUTY-01"
M_LATE = "M-LATE-02"
M_INTERN = "M-INTERN-03"

TICKET_SHOWN = "TKT-SHOWN-01"
TICKET_BLANK = "TKT-BLANK-02"

FULL_SCOPE = frozenset(
    {
        DGN_PAGE_SYMPTOM_CHECK,
        DGN_PINNED_GENERATION_REVIEW,
        DGN_DELIVERY_CHAIN_AUDIT,
        DGN_OPEN_FAILURE_TRACE,
    }
)


def display_evidence_from_draft() -> tuple[ReadonlyDisplayEvidence, DrillWorld]:
    """从旧系统一次办成的开稿/显示，投影出只读显示原证。"""
    world = DrillWorld.standard()
    grant = world.complete_loan()
    outcome = world.open_and_display(grant)
    receipt = outcome.display_receipt.payload
    record = outcome.delivery
    evidence = ReadonlyDisplayEvidence(
        evidence_id="EV-SHOWN-01",
        source=world.terminal.terminal_id,
        display_receipt_id=receipt["receipt_id"],
        release_id=outcome.release.payload["release_id"],
        delivery_id=record.delivery_id,
        session_id=outcome.session.session_id,
        order_id=record.order_id,
        manuscript_no=record.manuscript_no,
        displayed_version=record.displayed_version,
        state_generation=record.state_generation,
        verification_id=record.verification_id,
        content_sha256=record.content_sha256,
    )
    return evidence, world


def no_display_event_from_outage() -> tuple[NoDisplayEvent, DrillWorld]:
    """从旧系统断线新开被拒，构造“未发生成果”事件。"""
    world = DrillWorld.standard()
    grant = world.complete_loan()
    # 先有一次已显示，随后断线；断线期间的新开请求被拒，不产生新交付。
    world.open_and_display(grant)
    world.disconnect()
    attempted_tick = world.clock.current() + 1
    try:
        world.open_and_display(grant)
    except DeskUnreachable as exc:
        event = NoDisplayEvent(
            evidence_id="EV-NODISPLAY-02",
            source=world.terminal.terminal_id,
            order_id=world.order.order_id,
            manuscript_no=world.order.manuscript_no,
            attempted_tick=attempted_tick,
            reason_code="DeskUnreachable",
            reason_summary=str(exc),
        )
        return event, world
    raise RuntimeError("断线新开本应被 DeskUnreachable 拒绝")


class FaultWorld:
    def __init__(self) -> None:
        self.clock = Clock()
        self.authority = LocalHmacAuthority("fault-desk-double", FAULT_DESK_KEY)
        self.journal = FaultJournal(self.clock)

        # 工位：只有备查工位 B 具备“重新查看旧代次”的能力。
        self.station_a = Station(
            station_id=STATION_A,
            name="当班维护工位",
            capabilities=frozenset(),
        )
        self.station_b = Station(
            station_id=STATION_B,
            name="备查工位（唯一可重看旧代次）",
            capabilities=frozenset({CAP_OLD_GENERATION_REVIEW}),
        )
        self.station_intake = Station(
            station_id=STATION_INTAKE,
            name="接单台",
            capabilities=frozenset(),
        )
        self.terminal_a = Terminal(TM_A, TERMINAL_MAINTENANCE, STATION_A)
        self.terminal_b = Terminal(TM_B, TERMINAL_MAINTENANCE, STATION_B)
        self.terminal_intake = Terminal(
            TI_INTAKE, TERMINAL_INTAKE_ONLY, STATION_INTAKE
        )
        self.registry = StationRegistry(
            stations=[self.station_a, self.station_b, self.station_intake],
            terminals=[self.terminal_a, self.terminal_b, self.terminal_intake],
        )

        # 人员：当班者、晚到者都合格；实习生不合格，用于验证资格门独立于事实。
        self.m_duty = Maintainer(M_DUTY, "当班维护员", qualified=True)
        self.m_late = Maintainer(M_LATE, "晚到维护员", qualified=True)
        self.m_intern = Maintainer(M_INTERN, "实习人员", qualified=False)

        self.intake = FaultIntake(self.registry, self.journal, self.authority)
        self.desk = MaintenanceDesk(
            self.registry, self.clock, self.authority, self.journal
        )

        # 旧系统两类原证。
        self.shown_evidence, self.draft_world = display_evidence_from_draft()
        self.no_display_event, self.outage_world = no_display_event_from_outage()

        # 两张合成工单。
        self.ticket_shown = FaultTicket(
            ticket_id=TICKET_SHOWN,
            title="某页显示不完整（有真实显示回条）",
            order_id=self.shown_evidence.order_id,
            manuscript_no=self.shown_evidence.manuscript_no,
            reported_by="试读机 VT-DRILL-014",
            investigation_scope=FULL_SCOPE,
            evidence=[self.shown_evidence],
        )
        self.ticket_blank = FaultTicket(
            ticket_id=TICKET_BLANK,
            title="某页显示不完整（断线未显示）",
            order_id=self.no_display_event.order_id,
            manuscript_no=self.no_display_event.manuscript_no,
            reported_by="试读机 VT-DRILL-014",
            investigation_scope=FULL_SCOPE,
            evidence=[self.no_display_event],
        )

    @classmethod
    def standard(cls) -> "FaultWorld":
        world = cls()
        # 当班者在工位 A 的维护终端登记当班；晚到者在工位 B（备查机）。
        world.registry.check_in(M_DUTY, STATION_A, TM_A)
        world.registry.check_in(M_LATE, STATION_B, TM_B)
        return world
