"""只追加的当班日志（append-only，哈希链）。

每一条日志记录前一条的摘要，任何插入、删除或改写都会让链断开。
拒绝动作也以 *_DENIED 事件入账，因此“没做成的动作”同样可核对。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from draft_drill.clock import Clock
from draft_drill.security import payload_digest


# 事件类型。
EV_TICKET_REGISTERED = "TICKET_REGISTERED"
EV_TICKET_ACCEPTED = "TICKET_ACCEPTED"
EV_DIAGNOSTIC_RUN = "DIAGNOSTIC_RUN"
EV_DIAGNOSTIC_DENIED = "DIAGNOSTIC_DENIED"
EV_AUTHORIZATION_GRANTED = "AUTHORIZATION_GRANTED"
EV_TICKET_REASSIGNED = "TICKET_REASSIGNED"
EV_EVIDENCE_SEALED = "EVIDENCE_SEALED"
EV_SEALED_MUTATION_DENIED = "SEALED_MUTATION_DENIED"
EV_DRAFT_OPEN_DENIED = "DRAFT_OPEN_DENIED"
EV_BULLETIN_PUBLISHED = "BULLETIN_PUBLISHED"
EV_HANDOVER_REBUILT = "HANDOVER_REBUILT"

GENESIS = "GENESIS"


@dataclass(frozen=True)
class JournalEntry:
    seq: int
    event_type: str
    tick: int
    actor: str
    station_id: Optional[str]
    payload: dict[str, Any]
    prev_hash: str
    entry_hash: str


class BrokenChain(Exception):
    pass


class FaultJournal:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.entries: list[JournalEntry] = []

    def _head(self) -> str:
        return self.entries[-1].entry_hash if self.entries else GENESIS

    def append(
        self,
        event_type: str,
        actor: str,
        payload: dict[str, Any],
        station_id: Optional[str] = None,
    ) -> JournalEntry:
        seq = len(self.entries) + 1
        prev_hash = self._head()
        body = {
            "seq": seq,
            "event_type": event_type,
            "tick": self.clock.now(),
            "actor": actor,
            "station_id": station_id,
            "payload": payload,
            "prev_hash": prev_hash,
        }
        entry = JournalEntry(
            seq=seq,
            event_type=event_type,
            tick=body["tick"],
            actor=actor,
            station_id=station_id,
            payload=dict(payload),
            prev_hash=prev_hash,
            entry_hash=payload_digest(body),
        )
        self.entries.append(entry)
        return entry

    def verify_chain(self) -> None:
        prev_hash = GENESIS
        for entry in self.entries:
            if entry.prev_hash != prev_hash:
                raise BrokenChain(f"第 {entry.seq} 条的前序摘要不衔接")
            body = {
                "seq": entry.seq,
                "event_type": entry.event_type,
                "tick": entry.tick,
                "actor": entry.actor,
                "station_id": entry.station_id,
                "payload": entry.payload,
                "prev_hash": entry.prev_hash,
            }
            if entry.entry_hash != payload_digest(body):
                raise BrokenChain(f"第 {entry.seq} 条内容与摘要不符（原证可能被改写）")
            prev_hash = entry.entry_hash

    def head_hash(self) -> str:
        return self._head()

    def events_of(self, ticket_id: str) -> list[JournalEntry]:
        return [
            e
            for e in self.entries
            if e.payload.get("ticket_id") == ticket_id
        ]

    def work_summary(self, ticket_id: str) -> list[dict[str, Any]]:
        """给后续人员的“哪项工作已作”摘要。"""
        summary = []
        for e in self.events_of(ticket_id):
            if e.event_type in (
                EV_DIAGNOSTIC_RUN,
                EV_AUTHORIZATION_GRANTED,
                EV_TICKET_ACCEPTED,
                EV_TICKET_REASSIGNED,
                EV_EVIDENCE_SEALED,
                EV_HANDOVER_REBUILT,
            ):
                summary.append(
                    {
                        "seq": e.seq,
                        "event_type": e.event_type,
                        "actor": e.actor,
                        "tick": e.tick,
                        "payload": e.payload,
                    }
                )
        return summary
