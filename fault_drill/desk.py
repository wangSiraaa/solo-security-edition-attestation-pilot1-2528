"""维护台：实际受理故障材料，按“工位登记/调查范围/原证封存”放行或拒绝。

授权是多道门的合取，任一不通过即拒绝并写入只追加日志：
  人员资格 → 人-工位-终端登记 → 接单终端限制 → 工单已受理 → 调查范围
  → 授权范围 → 事实支持（是否实际显示）→ 工位能力。
维护台不持有借稿台的开稿能力，attempt_open_draft 永远被拒绝并留痕。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from draft_drill.clock import Clock
from draft_drill.security import LocalHmacAuthority, SignedMessage
from .catalog import (
    PUBLIC_NOTICE_DIAGNOSTICS,
    get_diagnostic,
    specialist_diagnostics,
)
from .dossier import DossierBuilder, DossierVerifier
from .errors import (
    AuthorizationDoesNotAllow,
    DraftOpenForbidden,
    EvidenceSealed,
    FactDoesNotSupportDiagnostic,
    IntakeTerminalCannotAct,
    OutOfInvestigationScope,
    StationLacksCapability,
    TicketNotAccepted,
)
from .journal import (
    EV_AUTHORIZATION_GRANTED,
    EV_BULLETIN_PUBLISHED,
    EV_DIAGNOSTIC_DENIED,
    EV_DIAGNOSTIC_RUN,
    EV_DRAFT_OPEN_DENIED,
    EV_EVIDENCE_SEALED,
    EV_HANDOVER_REBUILT,
    EV_SEALED_MUTATION_DENIED,
    EV_TICKET_ACCEPTED,
    EV_TICKET_REASSIGNED,
    FaultJournal,
)
from .model import (
    Authorization,
    BulletinEntry,
    DiagnosticRun,
    DossierSpec,
    FaultTicket,
    Maintainer,
)
from .station import StationRegistry


@dataclass
class Acceptance:
    ticket_id: str
    staff_id: str
    station_id: str
    terminal_id: str
    tick: int


class MaintenanceDesk:
    def __init__(
        self,
        registry: StationRegistry,
        clock: Clock,
        authority: LocalHmacAuthority,
        journal: FaultJournal,
    ) -> None:
        self.registry = registry
        self.clock = clock
        self.authority = authority
        self.journal = journal
        self.dossier_builder = DossierBuilder(authority)
        self.dossier_verifier = DossierVerifier(authority)
        self.tickets: dict[str, FaultTicket] = {}
        self.authorizations: dict[str, Authorization] = {}
        self.runs: dict[str, list[DiagnosticRun]] = {}
        self.bulletins: dict[str, BulletinEntry] = {}
        self._auth_seq = 0
        self._run_seq = 0

    # ------------------------------------------------------------------ 受理
    def accept_ticket(
        self,
        ticket: FaultTicket,
        maintainer: Maintainer,
        station_id: str,
        terminal_id: str,
        shift_tag: str,
    ) -> Acceptance:
        maintainer.require_qualified()
        station, terminal = self.registry.require_context(
            maintainer.staff_id, station_id, terminal_id
        )
        if not terminal.can_run_specialist_actions:
            # 接单终端只能登记来件，不能受理并启动专人诊断。
            raise IntakeTerminalCannotAct(
                f"终端 {terminal_id} 是接单终端，不能实际受理需专人访问的工单"
            )

        ticket.accepted = True
        ticket.accepted_by = maintainer.staff_id
        ticket.accepted_terminal = terminal_id
        ticket.assigned_to = maintainer.staff_id
        self.tickets[ticket.ticket_id] = ticket
        self.runs.setdefault(ticket.ticket_id, [])

        entry = self.journal.append(
            EV_TICKET_ACCEPTED,
            actor=maintainer.staff_id,
            station_id=station_id,
            payload={
                "ticket_id": ticket.ticket_id,
                "order_id": ticket.order_id,
                "actual_display_occurred": ticket.actual_display_occurred,
                "current_generation": ticket.current_generation(),
                "evidence_count": len(ticket.evidence),
                "shift_tag": shift_tag,
            },
        )
        return Acceptance(
            ticket_id=ticket.ticket_id,
            staff_id=maintainer.staff_id,
            station_id=station_id,
            terminal_id=terminal_id,
            tick=entry.tick,
        )

    # ------------------------------------------------------------------ 授权
    def issue_authorization(
        self,
        ticket_id: str,
        maintainer: Maintainer,
        station_id: str,
        diagnostics: frozenset[str],
        shift_tag: str,
        issued_by: Optional[str] = None,
    ) -> Authorization:
        ticket = self._require_ticket(ticket_id)
        maintainer.require_qualified()
        self.registry.require_context(
            maintainer.staff_id, station_id,
            self.registry.stations[station_id].checked_in_terminal(maintainer.staff_id),
        )
        unknown_scope = diagnostics - ticket.investigation_scope
        if unknown_scope:
            raise OutOfInvestigationScope(
                f"授权诊断 {sorted(unknown_scope)} 不在工单 {ticket_id} 调查范围内"
            )

        self._auth_seq += 1
        authorization = Authorization(
            authorization_id=f"AUTH-{self._auth_seq:03d}",
            ticket_id=ticket_id,
            staff_id=maintainer.staff_id,
            station_id=station_id,
            diagnostics=frozenset(diagnostics),
            issued_tick=self.clock.now(),
            issued_by=issued_by or maintainer.staff_id,
            shift_tag=shift_tag,
        )
        self.authorizations[authorization.authorization_id] = authorization
        self.journal.append(
            EV_AUTHORIZATION_GRANTED,
            actor=authorization.issued_by,
            station_id=station_id,
            payload={
                "ticket_id": ticket_id,
                "authorization_id": authorization.authorization_id,
                "staff_id": maintainer.staff_id,
                "diagnostics": sorted(authorization.diagnostics),
                "shift_tag": shift_tag,
            },
        )
        return authorization

    def _authorizations_for(
        self, ticket_id: str, staff_id: str, station_id: str
    ) -> list[Authorization]:
        return [
            a
            for a in self.authorizations.values()
            if a.ticket_id == ticket_id
            and a.staff_id == staff_id
            and a.station_id == station_id
        ]

    # -------------------------------------------------------------- 诊断执行
    def run_diagnostic(
        self,
        ticket_id: str,
        diagnostic_id: str,
        maintainer: Maintainer,
        station_id: str,
        terminal_id: str,
        shift_tag: str,
    ) -> DiagnosticRun:
        ticket = self._require_ticket(ticket_id)
        diagnostic = get_diagnostic(diagnostic_id)

        def deny(code: str, reason: str) -> None:
            self.journal.append(
                EV_DIAGNOSTIC_DENIED,
                actor=maintainer.staff_id,
                station_id=station_id,
                payload={
                    "ticket_id": ticket_id,
                    "diagnostic_id": diagnostic_id,
                    "denial_code": code,
                    "reason": reason,
                    "shift_tag": shift_tag,
                },
            )

        # 门 1：维护员资格。
        try:
            maintainer.require_qualified()
        except Exception as exc:
            deny(exc.code, str(exc))
            raise

        # 门 2：人-工位-终端登记一致。
        station, terminal = self.registry.require_context(
            maintainer.staff_id, station_id, terminal_id
        )

        # 门 3：接单终端不得执行需专人访问的动作。
        if diagnostic.requires_specialist_access and not terminal.can_run_specialist_actions:
            reason = f"终端 {terminal_id} 只负责接单，不能执行专人诊断 {diagnostic_id}"
            deny(IntakeTerminalCannotAct.code, reason)
            raise IntakeTerminalCannotAct(reason)

        # 门 4：工单须已实际受理。
        if not ticket.accepted:
            reason = f"工单 {ticket_id} 尚未被维护台受理"
            deny(TicketNotAccepted.code, reason)
            raise TicketNotAccepted(reason)

        # 门 5：调查范围。
        if diagnostic_id not in ticket.investigation_scope:
            reason = f"诊断 {diagnostic_id} 不在工单登记的调查范围内"
            deny(OutOfInvestigationScope.code, reason)
            raise OutOfInvestigationScope(reason)

        # 门 6：授权范围（找到一张覆盖该诊断、同人员同工位的授权）。
        matching = [
            a
            for a in self._authorizations_for(ticket_id, maintainer.staff_id, station_id)
            if a.allows(diagnostic_id)
        ]
        if not matching:
            reason = (
                f"没有覆盖 {diagnostic_id} 的授权（人员 {maintainer.staff_id}，"
                f"工位 {station_id}）"
            )
            deny(AuthorizationDoesNotAllow.code, reason)
            raise AuthorizationDoesNotAllow(reason)

        # 门 7：事实支持——改显示事实而不动资格，在这里产生诊断差别。
        if diagnostic.requires_actual_display and not ticket.actual_display_occurred:
            reason = (
                f"工单 {ticket_id} 没有已发生的显示回条，诊断 {diagnostic_id} "
                "需要实际显示事实，不能执行"
            )
            deny(FactDoesNotSupportDiagnostic.code, reason)
            raise FactDoesNotSupportDiagnostic(reason)

        # 门 8：工位能力（例如只有备查机能重新查看旧代次）。
        if diagnostic.station_capability is not None and not station.has_capability(
            diagnostic.station_capability
        ):
            reason = (
                f"工位 {station_id} 缺少能力 {diagnostic.station_capability}，"
                f"不能执行 {diagnostic_id}"
            )
            deny(StationLacksCapability.code, reason)
            raise StationLacksCapability(reason)

        self._run_seq += 1
        run = DiagnosticRun(
            run_id=f"RUN-{self._run_seq:03d}",
            ticket_id=ticket_id,
            diagnostic_id=diagnostic_id,
            diagnostic=diagnostic,
            staff_id=maintainer.staff_id,
            station_id=station_id,
            terminal_id=terminal_id,
            tick=self.clock.now(),
            finding=self._finding(ticket, diagnostic_id),
            evidence_ids=tuple(e.evidence_id for e in ticket.evidence),
            shift_tag=shift_tag,
        )
        self.runs[ticket_id].append(run)
        self.journal.append(
            EV_DIAGNOSTIC_RUN,
            actor=maintainer.staff_id,
            station_id=station_id,
            payload={
                "ticket_id": ticket_id,
                "run_id": run.run_id,
                "diagnostic_id": diagnostic_id,
                "authorization_id": sorted(a.authorization_id for a in matching),
                "shift_tag": shift_tag,
            },
        )
        return run

    def _finding(self, ticket: FaultTicket, diagnostic_id: str) -> str:
        if ticket.actual_display_occurred:
            latest = ticket.display_evidence()[-1]
            base = (
                f"已显示 {latest.displayed_version}，钉住代次 {latest.state_generation}，"
                f"显示回执 {latest.display_receipt_id} / 交付 {latest.delivery_id}"
            )
        else:
            event = ticket.no_display_evidence()[-1]
            base = f"无显示成果；最近尝试被 {event.reason_code} 阻挡（{event.reason_summary}）"
        return f"[{diagnostic_id}] {base}；本诊断为只读，未打开任何底稿。"

    # ------------------------------------------------------------------ 改派
    def reassign(
        self,
        ticket_id: str,
        from_maintainer: Maintainer,
        to_maintainer: Maintainer,
        station_id: str,
        terminal_id: str,
        shift_tag: str,
    ) -> FaultTicket:
        ticket = self._require_ticket(ticket_id)
        from_maintainer.require_qualified()
        to_maintainer.require_qualified()
        self.registry.require_context(
            from_maintainer.staff_id, station_id, terminal_id
        )
        previous = ticket.assigned_to
        ticket.assigned_to = to_maintainer.staff_id
        self.journal.append(
            EV_TICKET_REASSIGNED,
            actor=from_maintainer.staff_id,
            station_id=station_id,
            payload={
                "ticket_id": ticket_id,
                "from_staff": previous,
                "to_staff": to_maintainer.staff_id,
                "shift_tag": shift_tag,
            },
        )
        return ticket

    # -------------------------------------------------------------- 原证封存
    def seal_evidence(
        self,
        ticket_id: str,
        maintainer: Maintainer,
        station_id: str,
        shift_tag: str,
    ) -> FaultTicket:
        ticket = self._require_ticket(ticket_id)
        maintainer.require_qualified()
        if ticket.sealed:
            raise EvidenceSealed(f"工单 {ticket_id} 原证已封存，不能重复封存")
        entry = self.journal.append(
            EV_EVIDENCE_SEALED,
            actor=maintainer.staff_id,
            station_id=station_id,
            payload={
                "ticket_id": ticket_id,
                "evidence_ids": [e.evidence_id for e in ticket.evidence],
                "evidence_digests": [e.digest for e in ticket.evidence],
                "journal_head_before_seal": self.journal.entries[-1].prev_hash
                if self.journal.entries
                else "GENESIS",
                "shift_tag": shift_tag,
            },
        )
        ticket.sealed = True
        ticket.sealed_event_seq = entry.seq
        return ticket

    def append_evidence_after_seal(self, ticket_id: str) -> None:
        """显式表达：封存后不得改写/追加原证，更不能据此再次开稿。"""
        ticket = self._require_ticket(ticket_id)
        if not ticket.sealed:
            return
        self.journal.append(
            EV_SEALED_MUTATION_DENIED,
            actor=ticket.assigned_to or "unknown",
            station_id=None,
            payload={
                "ticket_id": ticket_id,
                "reason": "原证已封存，拒绝追加/改写；封存材料不得成为再次开稿理由",
            },
        )
        raise EvidenceSealed(
            f"工单 {ticket_id} 原证已封存，只能只读查看，不能追加或再次开稿"
        )

    # ------------------------------------------------ 只读纪律：禁止新开底稿
    def attempt_open_draft(
        self, ticket_id: str, maintainer: Maintainer, station_id: str
    ) -> None:
        ticket = self._require_ticket(ticket_id)
        self.journal.append(
            EV_DRAFT_OPEN_DENIED,
            actor=maintainer.staff_id,
            station_id=station_id,
            payload={
                "ticket_id": ticket_id,
                "reason": "故障调查全程只读，维护台没有开稿能力",
            },
        )
        raise DraftOpenForbidden(
            "故障调查不得新开任何底稿；维护台只接受已显示/未显示的只读原证。"
        )

    # ------------------------------------------------------------ 对外告示
    def publish_bulletin(
        self, ticket_id: str, public_diagnostic_ids: tuple[str, ...]
    ) -> BulletinEntry:
        ticket = self._require_ticket(ticket_id)
        leaked = [
            d for d in public_diagnostic_ids if d not in PUBLIC_NOTICE_DIAGNOSTICS
        ]
        if leaked:
            from .errors import DossierVerificationFailed

            raise DossierVerificationFailed(
                f"对外告示不得包含维护员专见诊断：{leaked}"
            )
        lines = tuple(get_diagnostic(d).public_notice for d in public_diagnostic_ids)
        bulletin = BulletinEntry(
            ticket_id=ticket_id,
            public_lines=lines,
            diagnostic_ids=tuple(public_diagnostic_ids),
            published_tick=self.clock.now(),
        )
        self.bulletins[ticket_id] = bulletin
        self.journal.append(
            EV_BULLETIN_PUBLISHED,
            actor="maintenance-desk",
            station_id=None,
            payload={
                "ticket_id": ticket_id,
                "public_diagnostic_ids": list(public_diagnostic_ids),
            },
        )
        return bulletin

    # ------------------------------------------------------------ 跨班重建
    def rebuild_from_sealed(
        self,
        ticket: FaultTicket,
        maintainer: Maintainer,
        station_id: str,
        terminal_id: str,
        shift_tag: str,
        spec: DossierSpec,
        signature: SignedMessage,
    ) -> tuple[FaultTicket, Authorization]:
        """方案 B：从现地封存证物重建，而不是凭封存材料再次开稿。"""
        maintainer.require_qualified()
        station, terminal = self.registry.require_context(
            maintainer.staff_id, station_id, terminal_id
        )
        if not terminal.can_run_specialist_actions:
            raise IntakeTerminalCannotAct("接单终端不能执行跨班重建的专人动作")

        # 哈希链与材料来路必须先核对通过。
        self.journal.verify_chain()
        self.dossier_verifier.verify(spec, signature, ticket)
        if not ticket.sealed:
            raise EvidenceSealed("跨班重建要求原证已封存")

        ticket.accepted = True
        ticket.assigned_to = maintainer.staff_id
        self.tickets[ticket.ticket_id] = ticket
        self.runs.setdefault(ticket.ticket_id, [])

        self.journal.append(
            EV_HANDOVER_REBUILT,
            actor=maintainer.staff_id,
            station_id=station_id,
            payload={
                "ticket_id": ticket.ticket_id,
                "rebuilt_from_sealed_event_seq": ticket.sealed_event_seq,
                "dossier_digest": spec.digest,
                "shift_tag": shift_tag,
            },
        )
        # 重建后在现有资格下重新发授权（范围仍受工单调查范围约束）。
        authorization = self.issue_authorization(
            ticket.ticket_id,
            maintainer,
            station_id,
            ticket.investigation_scope,
            shift_tag,
        )
        return ticket, authorization

    # -------------------------------------------------------------- 查询辅助
    def _require_ticket(self, ticket_id: str) -> FaultTicket:
        ticket = self.tickets.get(ticket_id)
        if ticket is None:
            raise TicketNotAccepted(f"维护台尚未受理工单 {ticket_id}")
        return ticket

    def work_summary(self, ticket_id: str) -> list[dict]:
        return self.journal.work_summary(ticket_id)

    def specialist_ids(self) -> frozenset[str]:
        return specialist_diagnostics()
