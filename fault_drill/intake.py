"""故障台来件登记。

任何登记在案的终端都可以“登记来件”，包括只负责接单的终端；
但登记不等于受理，受理与专人诊断只能在维护终端由合格维护员进行。
"""

from __future__ import annotations

from draft_drill.security import LocalHmacAuthority
from .journal import EV_TICKET_REGISTERED, FaultJournal
from .model import FaultTicket
from .station import StationRegistry


class FaultIntake:
    def __init__(
        self,
        registry: StationRegistry,
        journal: FaultJournal,
        authority: LocalHmacAuthority,
    ) -> None:
        self.registry = registry
        self.journal = journal
        self.authority = authority

    def register(
        self,
        ticket: FaultTicket,
        terminal_id: str,
        shift_tag: str,
    ) -> FaultTicket:
        # 只要求终端是登记在案的工位终端；接单终端也能登记来件。
        if terminal_id not in self.registry.terminals:
            raise KeyError(f"未登记终端 {terminal_id}")
        self.journal.append(
            EV_TICKET_REGISTERED,
            actor="fault-intake",
            station_id=self.registry.terminals[terminal_id].station_id,
            payload={
                "ticket_id": ticket.ticket_id,
                "title": ticket.title,
                "order_id": ticket.order_id,
                "manuscript_no": ticket.manuscript_no,
                "reported_by": ticket.reported_by,
                "registered_terminal": terminal_id,
                "evidence_ids": [e.evidence_id for e in ticket.evidence],
                "shift_tag": shift_tag,
            },
        )
        return ticket
