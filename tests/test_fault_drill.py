"""故障台 / 维护台演练的单元测试。

覆盖题目全部要点：
- 已显示回条与未显示成果可区分，并进入可核对来路的工单材料；
- 备查机凭工位能力接手，接单终端只能登记不能执行专人动作；
- 改事实不改资格 → 诊断有差别；改资格不改事实 → 资格门独立拒绝；
- 当班受限放行与跨班封存重建两种处理方式；
- 全程只读，禁止新开底稿；封存材料不得成为再次开稿理由；
- 哈希链与材料签名被篡改即可检出。
"""

import copy
import unittest

from fault_drill.catalog import (
    DGN_DELIVERY_CHAIN_AUDIT,
    DGN_OPEN_FAILURE_TRACE,
    DGN_PAGE_SYMPTOM_CHECK,
    DGN_PINNED_GENERATION_REVIEW,
)
from fault_drill.dossier import DossierBuilder
from fault_drill.errors import (
    AuthorizationDoesNotAllow,
    DraftOpenForbidden,
    DossierVerificationFailed,
    EvidenceSealed,
    FactDoesNotSupportDiagnostic,
    IntakeTerminalCannotAct,
    MaintainerNotQualified,
    OutOfInvestigationScope,
    StationLacksCapability,
)
from fault_drill.journal import (
    EV_DIAGNOSTIC_DENIED,
    EV_DRAFT_OPEN_DENIED,
    EV_TICKET_REGISTERED,
    BrokenChain,
    FaultJournal,
)
from fault_drill.world import (
    M_DUTY,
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

SHIFT = "shift-test"
ALL_DIAGS = frozenset(
    {
        DGN_PAGE_SYMPTOM_CHECK,
        DGN_PINNED_GENERATION_REVIEW,
        DGN_DELIVERY_CHAIN_AUDIT,
        DGN_OPEN_FAILURE_TRACE,
    }
)


class FaultEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.world = FaultWorld.standard()

    def test_displayed_vs_not_displayed_evidence_distinguished(self) -> None:
        shown = self.world.ticket_shown
        blank = self.world.ticket_blank
        self.assertTrue(shown.actual_display_occurred)
        self.assertFalse(blank.actual_display_occurred)
        self.assertEqual(
            shown.display_evidence()[0].display_receipt_id, "DSP-READ-001"
        )
        self.assertEqual(
            blank.no_display_evidence()[0].reason_code, "DeskUnreachable"
        )
        self.assertTrue(shown.display_evidence()[0].occurred)
        self.assertFalse(blank.no_display_evidence()[0].occurred)

    def test_current_generation_comes_from_real_display_receipt(self) -> None:
        evidence = self.world.ticket_shown.display_evidence()[0]
        self.assertEqual(
            self.world.ticket_shown.current_generation(),
            evidence.state_generation,
        )
        self.assertIsNone(self.world.ticket_blank.current_generation())

    def test_evidence_never_carries_draft_body(self) -> None:
        evidence = self.world.ticket_shown.display_evidence()[0]
        payload = evidence.digest_payload()
        self.assertNotIn("body", payload)
        # 只有正文摘要，没有正文本身。
        self.assertIn("content_sha256", payload)


class DossierVerificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.world = FaultWorld.standard()
        self.ticket = self.world.ticket_shown

    def test_dossier_binds_generation_display_flag_and_limited_diagnostics(self) -> None:
        builder = DossierBuilder(self.world.authority)
        spec, signature = builder.build(
            self.ticket, frozenset({DGN_PAGE_SYMPTOM_CHECK}), SHIFT
        )
        self.assertEqual(
            spec.current_generation, self.ticket.current_generation()
        )
        self.assertTrue(spec.actual_display_occurred)
        self.assertEqual(
            spec.transferable_diagnostics, (DGN_PAGE_SYMPTOM_CHECK,)
        )
        # 来路核验通过。
        self.world.desk.dossier_verifier.verify(spec, signature, self.ticket)

    def test_transferable_diagnostic_outside_scope_rejected(self) -> None:
        builder = DossierBuilder(self.world.authority)
        with self.assertRaises(DossierVerificationFailed):
            builder.build(
                self.ticket, frozenset({"DGN-NOT-IN-SCOPE"}), SHIFT
            )

    def test_tampered_dossier_fails_verification(self) -> None:
        builder = DossierBuilder(self.world.authority)
        spec, signature = builder.build(
            self.ticket, frozenset({DGN_PAGE_SYMPTOM_CHECK}), SHIFT
        )
        # 篡改“是否实际显示”，材料摘要即与签名/工单不符。
        object.__setattr__(spec, "actual_display_occurred", False)
        with self.assertRaises(DossierVerificationFailed):
            self.world.desk.dossier_verifier.verify(
                spec, signature, self.ticket
            )

    def test_tampered_signature_fails_verification(self) -> None:
        builder = DossierBuilder(self.world.authority)
        spec, signature = builder.build(
            self.ticket, frozenset({DGN_PAGE_SYMPTOM_CHECK}), SHIFT
        )
        signature.payload["dossier_digest"] = "tampered"
        with self.assertRaises(DossierVerificationFailed):
            self.world.desk.dossier_verifier.verify(
                spec, signature, self.ticket
            )


class IntakeAndStationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.world = FaultWorld.standard()
        self.ticket = self.world.ticket_shown

    def test_intake_terminal_can_register_but_not_accept(self) -> None:
        self.world.intake.register(self.ticket, TI_INTAKE, SHIFT)
        registered = [
            e
            for e in self.world.journal.entries
            if e.event_type == EV_TICKET_REGISTERED
        ]
        self.assertTrue(registered)

        # 合格维护员在接单台正确登记，确保挡下的是终端类型。
        self.world.registry.check_in(M_DUTY, STATION_INTAKE, TI_INTAKE)
        with self.assertRaises(IntakeTerminalCannotAct):
            self.world.desk.accept_ticket(
                self.ticket, self.world.m_duty,
                STATION_INTAKE, TI_INTAKE, SHIFT,
            )

    def test_intake_terminal_cannot_run_specialist_diagnostic(self) -> None:
        self.world.intake.register(self.ticket, TI_INTAKE, SHIFT)
        self.world.registry.check_in(M_DUTY, STATION_INTAKE, TI_INTAKE)
        # 直接绕过受理也仍被终端类型门挡住（诊断要求专人访问）。
        self.ticket.accepted = True
        self.world.desk.tickets[self.ticket.ticket_id] = self.ticket
        self.world.desk.runs.setdefault(self.ticket.ticket_id, [])
        self.world.desk.issue_authorization(
            self.ticket.ticket_id, self.world.m_duty, STATION_INTAKE,
            frozenset({DGN_DELIVERY_CHAIN_AUDIT}), SHIFT,
        )
        with self.assertRaises(IntakeTerminalCannotAct):
            self.world.desk.run_diagnostic(
                self.ticket.ticket_id, DGN_DELIVERY_CHAIN_AUDIT,
                self.world.m_duty, STATION_INTAKE, TI_INTAKE, SHIFT,
            )

    def test_only_backup_station_can_review_old_generation(self) -> None:
        self.world.desk.accept_ticket(
            self.ticket, self.world.m_late, STATION_B, TM_B, SHIFT
        )
        self.world.desk.issue_authorization(
            self.ticket.ticket_id, self.world.m_late, STATION_B,
            frozenset({DGN_PINNED_GENERATION_REVIEW}), SHIFT,
        )
        run = self.world.desk.run_diagnostic(
            self.ticket.ticket_id, DGN_PINNED_GENERATION_REVIEW,
            self.world.m_late, STATION_B, TM_B, SHIFT,
        )
        self.assertIn("state-r", run.finding)

        # 工位 A 即便授权也因缺少能力被拒。
        self.world.desk.issue_authorization(
            self.ticket.ticket_id, self.world.m_duty, STATION_A,
            frozenset({DGN_PINNED_GENERATION_REVIEW}), SHIFT,
        )
        with self.assertRaises(StationLacksCapability):
            self.world.desk.run_diagnostic(
                self.ticket.ticket_id, DGN_PINNED_GENERATION_REVIEW,
                self.world.m_duty, STATION_A, TM_A, SHIFT,
            )


class AuthorizationAndFactTests(unittest.TestCase):
    def setUp(self) -> None:
        self.world = FaultWorld.standard()

    def _accept_and_authorize_all(self, ticket) -> None:
        self.world.desk.accept_ticket(
            ticket, self.world.m_duty, STATION_A, TM_A, SHIFT
        )
        self.world.desk.issue_authorization(
            ticket.ticket_id, self.world.m_duty, STATION_A, ALL_DIAGS, SHIFT
        )

    def test_actual_display_enables_display_dependent_diagnostics(self) -> None:
        ticket = self.world.ticket_shown
        self._accept_and_authorize_all(ticket)
        run = self.world.desk.run_diagnostic(
            ticket.ticket_id, DGN_DELIVERY_CHAIN_AUDIT,
            self.world.m_duty, STATION_A, TM_A, SHIFT,
        )
        self.assertIn("DLV-001", run.finding)

    def test_no_display_blocks_display_dependent_but_allows_trace(self) -> None:
        ticket = self.world.ticket_blank
        self._accept_and_authorize_all(ticket)
        with self.assertRaises(FactDoesNotSupportDiagnostic):
            self.world.desk.run_diagnostic(
                ticket.ticket_id, DGN_PINNED_GENERATION_REVIEW,
                self.world.m_duty, STATION_A, TM_A, SHIFT,
            )
        with self.assertRaises(FactDoesNotSupportDiagnostic):
            self.world.desk.run_diagnostic(
                ticket.ticket_id, DGN_DELIVERY_CHAIN_AUDIT,
                self.world.m_duty, STATION_A, TM_A, SHIFT,
            )
        trace = self.world.desk.run_diagnostic(
            ticket.ticket_id, DGN_OPEN_FAILURE_TRACE,
            self.world.m_duty, STATION_A, TM_A, SHIFT,
        )
        self.assertIn("DeskUnreachable", trace.finding)
        symptom = self.world.desk.run_diagnostic(
            ticket.ticket_id, DGN_PAGE_SYMPTOM_CHECK,
            self.world.m_duty, STATION_A, TM_A, SHIFT,
        )
        self.assertTrue(symptom.run_id)

    def test_missing_authorization_denied_even_when_fact_supports(self) -> None:
        ticket = self.world.ticket_shown
        self.world.desk.accept_ticket(
            ticket, self.world.m_duty, STATION_A, TM_A, SHIFT
        )
        # 只授权症状核对，没有授权链路审计。
        self.world.desk.issue_authorization(
            ticket.ticket_id, self.world.m_duty, STATION_A,
            frozenset({DGN_PAGE_SYMPTOM_CHECK}), SHIFT,
        )
        with self.assertRaises(AuthorizationDoesNotAllow):
            self.world.desk.run_diagnostic(
                ticket.ticket_id, DGN_DELIVERY_CHAIN_AUDIT,
                self.world.m_duty, STATION_A, TM_A, SHIFT,
            )

    def test_authorization_cannot_exceed_investigation_scope(self) -> None:
        ticket = self.world.ticket_shown
        self.world.desk.accept_ticket(
            ticket, self.world.m_duty, STATION_A, TM_A, SHIFT
        )
        with self.assertRaises(OutOfInvestigationScope):
            self.world.desk.issue_authorization(
                ticket.ticket_id, self.world.m_duty, STATION_A,
                frozenset({"DGN-NOT-REGISTERED"}), SHIFT,
            )

    def test_qualification_gate_independent_of_fact(self) -> None:
        ticket = self.world.ticket_shown  # 事实：真实显示，完全不改。
        self.world.desk.accept_ticket(
            ticket, self.world.m_duty, STATION_A, TM_A, SHIFT
        )
        with self.assertRaises(MaintainerNotQualified):
            self.world.desk.run_diagnostic(
                ticket.ticket_id, DGN_PAGE_SYMPTOM_CHECK,
                self.world.m_intern, STATION_A, TM_A, SHIFT,
            )

    def test_denials_are_recorded_in_journal(self) -> None:
        ticket = self.world.ticket_blank
        self._accept_and_authorize_all(ticket)
        with self.assertRaises(FactDoesNotSupportDiagnostic):
            self.world.desk.run_diagnostic(
                ticket.ticket_id, DGN_DELIVERY_CHAIN_AUDIT,
                self.world.m_duty, STATION_A, TM_A, SHIFT,
            )
        denials = [
            e
            for e in self.world.journal.entries
            if e.event_type == EV_DIAGNOSTIC_DENIED
        ]
        self.assertTrue(
            any(
                e.payload["denial_code"] == "FACT_DOES_NOT_SUPPORT_DIAGNOSTIC"
                for e in denials
            )
        )


class ReadOnlyAndSealTests(unittest.TestCase):
    def setUp(self) -> None:
        self.world = FaultWorld.standard()
        self.ticket = self.world.ticket_shown
        self.world.desk.accept_ticket(
            self.ticket, self.world.m_duty, STATION_A, TM_A, SHIFT
        )

    def test_open_draft_always_forbidden_and_logged(self) -> None:
        with self.assertRaises(DraftOpenForbidden):
            self.world.desk.attempt_open_draft(
                self.ticket.ticket_id, self.world.m_duty, STATION_A
            )
        self.assertTrue(
            any(
                e.event_type == EV_DRAFT_OPEN_DENIED
                for e in self.world.journal.entries
            )
        )

    def test_sealed_evidence_cannot_be_mutated_or_reopened(self) -> None:
        self.world.desk.seal_evidence(
            self.ticket.ticket_id, self.world.m_duty, STATION_A, SHIFT
        )
        with self.assertRaises(EvidenceSealed):
            self.world.desk.append_evidence_after_seal(self.ticket.ticket_id)
        with self.assertRaises(DraftOpenForbidden):
            self.world.desk.attempt_open_draft(
                self.ticket.ticket_id, self.world.m_duty, STATION_A
            )


class CrossShiftRebuildTests(unittest.TestCase):
    def test_rebuild_from_sealed_without_new_draft_open(self) -> None:
        world = FaultWorld.standard()
        ticket = world.ticket_shown
        world.desk.accept_ticket(
            ticket, world.m_duty, STATION_A, TM_A, SHIFT
        )
        world.desk.issue_authorization(
            ticket.ticket_id, world.m_duty, STATION_A,
            frozenset({DGN_PAGE_SYMPTOM_CHECK}), SHIFT,
        )
        world.desk.run_diagnostic(
            ticket.ticket_id, DGN_PAGE_SYMPTOM_CHECK,
            world.m_duty, STATION_A, TM_A, SHIFT,
        )
        builder = DossierBuilder(world.authority)
        spec, signature = builder.build(
            ticket, frozenset({DGN_PAGE_SYMPTOM_CHECK}), SHIFT
        )
        world.desk.seal_evidence(
            ticket.ticket_id, world.m_duty, STATION_A, SHIFT
        )

        # 深拷贝模拟跨班：新班只拿到现地封存证物与材料。
        next_world = copy.deepcopy(world)
        next_ticket = next_world.ticket_shown
        rebuilt, new_auth = next_world.desk.rebuild_from_sealed(
            next_ticket, next_world.m_late, STATION_B, TM_B,
            "shift-next", spec, signature,
        )
        self.assertEqual(rebuilt.assigned_to, M_LATE)
        self.assertTrue(next_ticket.sealed)
        run = next_world.desk.run_diagnostic(
            next_ticket.ticket_id, DGN_PINNED_GENERATION_REVIEW,
            next_world.m_late, STATION_B, TM_B, "shift-next",
        )
        self.assertIn("state-r", run.finding)
        # 全程没有任何开稿动作。
        self.assertFalse(
            any(
                e.event_type == "DRAFT_OPENED"
                for e in next_world.journal.entries
            )
        )
        next_world.journal.verify_chain()

    def test_rebuild_rejects_tampered_dossier(self) -> None:
        world = FaultWorld.standard()
        ticket = world.ticket_shown
        world.desk.accept_ticket(
            ticket, world.m_duty, STATION_A, TM_A, SHIFT
        )
        builder = DossierBuilder(world.authority)
        spec, signature = builder.build(
            ticket, frozenset({DGN_PAGE_SYMPTOM_CHECK}), SHIFT
        )
        world.desk.seal_evidence(
            ticket.ticket_id, world.m_duty, STATION_A, SHIFT
        )
        signature.payload["dossier_digest"] = "tampered"
        with self.assertRaises(DossierVerificationFailed):
            world.desk.rebuild_from_sealed(
                ticket, world.m_late, STATION_B, TM_B,
                "shift-next", spec, signature,
            )


class BulletinSeparationTests(unittest.TestCase):
    def test_bulletin_keeps_specialist_info_out(self) -> None:
        world = FaultWorld.standard()
        ticket = world.ticket_shown
        world.desk.accept_ticket(
            ticket, world.m_duty, STATION_A, TM_A, SHIFT
        )
        bulletin = world.desk.publish_bulletin(
            ticket.ticket_id, (DGN_PAGE_SYMPTOM_CHECK,)
        )
        self.assertFalse(
            bulletin.contains_specialist_info(world.desk.specialist_ids())
        )
        with self.assertRaises(DossierVerificationFailed):
            world.desk.publish_bulletin(
                ticket.ticket_id,
                (DGN_PAGE_SYMPTOM_CHECK, DGN_DELIVERY_CHAIN_AUDIT),
            )


class JournalTamperTests(unittest.TestCase):
    def test_hash_chain_detects_mutation(self) -> None:
        world = FaultWorld.standard()
        ticket = world.ticket_shown
        world.intake.register(ticket, TM_A, SHIFT)
        world.desk.accept_ticket(
            ticket, world.m_duty, STATION_A, TM_A, SHIFT
        )
        world.journal.verify_chain()  # 未篡改时通过。
        # 改写一条已落账记录。
        world.journal.entries[0].payload["ticket_id"] = "TKT-FORGED"
        with self.assertRaises(BrokenChain):
            world.journal.verify_chain()


if __name__ == "__main__":
    unittest.main()
