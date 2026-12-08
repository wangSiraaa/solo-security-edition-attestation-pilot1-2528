"""故障演练核心数据类型。

设计要点：
- Terminal 分两类：维护终端（可执行专人动作）与接单终端（只登记来件）；
- 证据一律是只读投影：ReadonlyDisplayEvidence / NoDisplayEvent，绝不持有底稿正文；
- 工单材料（DossierSpec）把“当班真实代次、是否实际显示、允许转出的有限诊断、
  证据摘要链”绑在一起，供终端核验侧核对来路。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from .catalog import Diagnostic
from draft_drill.security import payload_digest


# 终端类型。
TERMINAL_MAINTENANCE = "maintenance-terminal"
TERMINAL_INTAKE_ONLY = "intake-only-terminal"


@dataclass(frozen=True)
class Terminal:
    terminal_id: str
    kind: str  # TERMINAL_MAINTENANCE / TERMINAL_INTAKE_ONLY
    station_id: str

    @property
    def can_run_specialist_actions(self) -> bool:
        return self.kind == TERMINAL_MAINTENANCE


@dataclass(frozen=True)
class Maintainer:
    staff_id: str
    name: str
    qualified: bool

    def require_qualified(self) -> None:
        # 集中表达“维护员资格”这一独立维度：改事实不动资格，分叉发生在这里。
        if not self.qualified:
            from .errors import MaintainerNotQualified

            raise MaintainerNotQualified(
                f"维护员 {self.staff_id} 不具备合格资格，不能执行受限诊断"
            )


@dataclass
class Station:
    station_id: str
    name: str
    capabilities: frozenset[str]
    checkins: dict[str, str] = field(default_factory=dict)  # staff_id -> terminal_id

    def has_capability(self, capability: str) -> bool:
        return capability in self.capabilities

    def checked_in_terminal(self, staff_id: str) -> Optional[str]:
        return self.checkins.get(staff_id)


# 证据类型。
EVIDENCE_DISPLAY = "readonly-display-evidence"
EVIDENCE_NO_DISPLAY = "no-display-event"


@dataclass(frozen=True)
class ReadonlyDisplayEvidence:
    """已经发生的显示回条的只读投影（不含正文，只含可核对的标识与摘要）。"""

    evidence_id: str
    source: str  # 来自哪台试读机/终端
    display_receipt_id: str
    release_id: str
    delivery_id: str
    session_id: str
    order_id: str
    manuscript_no: str
    displayed_version: str
    state_generation: str
    verification_id: str
    content_sha256: str
    occurred: bool = True
    evidence_type: str = EVIDENCE_DISPLAY

    def digest_payload(self) -> dict[str, Any]:
        return {
            "evidence_type": self.evidence_type,
            "evidence_id": self.evidence_id,
            "source": self.source,
            "display_receipt_id": self.display_receipt_id,
            "release_id": self.release_id,
            "delivery_id": self.delivery_id,
            "session_id": self.session_id,
            "order_id": self.order_id,
            "manuscript_no": self.manuscript_no,
            "displayed_version": self.displayed_version,
            "state_generation": self.state_generation,
            "verification_id": self.verification_id,
            "content_sha256": self.content_sha256,
            "occurred": self.occurred,
        }

    @property
    def digest(self) -> str:
        return payload_digest(self.digest_payload())


@dataclass(frozen=True)
class NoDisplayEvent:
    """未发生显示成果的记录：与“已经发生的显示回条”明确区分。"""

    evidence_id: str
    source: str
    order_id: str
    manuscript_no: str
    attempted_tick: int
    reason_code: str  # DeskUnreachable / OpenDenied 等
    reason_summary: str
    occurred: bool = False
    evidence_type: str = EVIDENCE_NO_DISPLAY

    def digest_payload(self) -> dict[str, Any]:
        return {
            "evidence_type": self.evidence_type,
            "evidence_id": self.evidence_id,
            "source": self.source,
            "order_id": self.order_id,
            "manuscript_no": self.manuscript_no,
            "attempted_tick": self.attempted_tick,
            "reason_code": self.reason_code,
            "reason_summary": self.reason_summary,
            "occurred": self.occurred,
        }

    @property
    def digest(self) -> str:
        return payload_digest(self.digest_payload())


Evidence = ReadonlyDisplayEvidence | NoDisplayEvent


@dataclass
class FaultTicket:
    ticket_id: str
    title: str
    order_id: str
    manuscript_no: str
    reported_by: str
    investigation_scope: frozenset[str]  # 允许调查的诊断编号集合
    evidence: list[Evidence]
    accepted: bool = False
    accepted_by: Optional[str] = None
    accepted_terminal: Optional[str] = None
    sealed: bool = False
    sealed_event_seq: Optional[int] = None
    assigned_to: Optional[str] = None

    def display_evidence(self) -> list[ReadonlyDisplayEvidence]:
        return [e for e in self.evidence if e.evidence_type == EVIDENCE_DISPLAY]

    def no_display_evidence(self) -> list[NoDisplayEvent]:
        return [e for e in self.evidence if e.evidence_type == EVIDENCE_NO_DISPLAY]

    @property
    def actual_display_occurred(self) -> bool:
        return bool(self.display_evidence())

    def current_generation(self) -> Optional[str]:
        """当班真实代次：取最近一条已显示回条钉住的核验代次。"""
        shown = self.display_evidence()
        return shown[-1].state_generation if shown else None

    def find_evidence(self, evidence_id: str) -> Optional[Evidence]:
        return next(
            (e for e in self.evidence if e.evidence_id == evidence_id), None
        )


@dataclass(frozen=True)
class Authorization:
    """一份绑定工单、人员、工位与诊断子集的授权（可跨班）。"""

    authorization_id: str
    ticket_id: str
    staff_id: str
    station_id: str
    diagnostics: frozenset[str]
    issued_tick: int
    issued_by: str
    shift_tag: str

    def allows(self, diagnostic_id: str) -> bool:
        return diagnostic_id in self.diagnostics


@dataclass(frozen=True)
class DiagnosticRun:
    run_id: str
    ticket_id: str
    diagnostic_id: str
    diagnostic: Diagnostic
    staff_id: str
    station_id: str
    terminal_id: str
    tick: int
    finding: str
    evidence_ids: tuple[str, ...]
    shift_tag: str


@dataclass(frozen=True)
class BulletinEntry:
    """对外故障告示：只含公开口径，剔除一切维护员专见信息。"""

    ticket_id: str
    public_lines: tuple[str, ...]
    diagnostic_ids: tuple[str, ...]
    published_tick: int

    def contains_specialist_info(self, specialist_ids: frozenset[str]) -> bool:
        return any(d in specialist_ids for d in self.diagnostic_ids)


@dataclass(frozen=True)
class DossierSpec:
    """终端核验侧可核对来路的工单材料（确定性结构，可摘要/可签名）。"""

    ticket_id: str
    order_id: str
    manuscript_no: str
    actual_display_occurred: bool
    current_generation: Optional[str]
    transferable_diagnostics: tuple[str, ...]
    investigation_scope: tuple[str, ...]
    evidence_entries: tuple[dict[str, Any], ...]
    accepted: bool
    sealed: bool
    shift_tag: str

    def canonical(self) -> dict[str, Any]:
        return {
            "ticket_id": self.ticket_id,
            "order_id": self.order_id,
            "manuscript_no": self.manuscript_no,
            "actual_display_occurred": self.actual_display_occurred,
            "current_generation": self.current_generation,
            "transferable_diagnostics": sorted(self.transferable_diagnostics),
            "investigation_scope": sorted(self.investigation_scope),
            "evidence_entries": list(self.evidence_entries),
            "accepted": self.accepted,
            "sealed": self.sealed,
            "shift_tag": self.shift_tag,
        }

    @property
    def digest(self) -> str:
        return payload_digest(self.canonical())
