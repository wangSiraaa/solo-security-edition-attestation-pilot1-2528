import io
import unittest
from contextlib import redirect_stdout

from draft_drill.cabinet_demo import (
    build_scenario,
    run_cabinet_demo,
)
from draft_drill.custody import (
    ActiveReadingSessionProtected,
    CabinetFull,
    CopyNotExpired,
    CopyNotInCabinet,
    CustodyFact,
    CustodyFactInvalid,
    DisposalNotInScope,
    PreservationDirective,
    PreservationHoldBlocksDisposal,
    PreservationReceiptRequired,
    ReceivingLibraryNotEntitled,
    SealedSpaceUnavailable,
    standard_cabinet,
)


class CabinetCustodyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scenario = build_scenario()
        self.world = self.scenario.world
        self.cabinet = self.scenario.cabinet
        self.routine = self.scenario.copy("copy-routine")
        self.preserved = self.scenario.copy("copy-preserved")

    def test_two_copies_of_same_manuscript_are_distinct(self) -> None:
        self.assertEqual(self.routine.fact.manuscript_no, self.preserved.fact.manuscript_no)
        self.assertNotEqual(self.routine.copy_id, self.preserved.copy_id)
        self.assertNotEqual(self.routine.fact.delivery_id, self.preserved.fact.delivery_id)
        self.assertNotEqual(
            self.routine.fact.retention_until_tick,
            self.preserved.fact.retention_until_tick,
        )
        facts = self.world.desk.custody.for_manuscript(self.routine.fact.manuscript_no)
        self.assertEqual(len(facts), 2)

    def test_custody_facts_are_signed_by_desk(self) -> None:
        for fixture in self.scenario.copies:
            self.assertTrue(fixture.fact.verify(self.world.desk.authority))

    def test_tampered_fact_rejected_by_cabinet(self) -> None:
        fact = self.routine.fact

        forged = CustodyFact(
            custody_id=fact.custody_id,
            copy_id=fact.copy_id,
            delivery_id=fact.delivery_id,
            manuscript_no=fact.manuscript_no,
            order_id=fact.order_id,
            purpose=fact.purpose,
            classification=fact.classification,
            content_sha256=fact.content_sha256,
            state_generation=fact.state_generation,
            terminal_id=fact.terminal_id,
            issued_tick=fact.issued_tick,
            retention_until_tick=fact.retention_until_tick,
            allowed_actions=fact.allowed_actions,
            signature=fact.signature,
        )
        # 用其它密钥伪造持有事实。
        from draft_drill.security import LocalHmacAuthority

        forged = forged.signed_by(LocalHmacAuthority("evil", b"evil-key"))
        self.cabinet.end_reading(self.routine.copy_id)
        with self.assertRaises(CustodyFactInvalid):
            self.cabinet.dispose(forged, "delete")

    def test_preserved_copy_cannot_be_deleted(self) -> None:
        self.cabinet.end_reading(self.preserved.copy_id)
        with self.assertRaises(PreservationHoldBlocksDisposal):
            self.cabinet.dispose(self.preserved.fact, "delete")
        self.assertIn(self.preserved.copy_id, self.cabinet.occupied)

    def test_reading_session_blocks_delete_before_expiry_logic(self) -> None:
        # 普通件到期，但仍有访客在读：不能删除。
        self.cabinet.clock.tick = self.routine.fact.retention_until_tick + 5
        with self.assertRaises(ActiveReadingSessionProtected):
            self.cabinet.dispose(self.routine.fact, "delete")

    def test_not_expired_copy_cannot_be_deleted(self) -> None:
        self.cabinet.end_reading(self.routine.copy_id)
        # 回到早于到期时点。
        self.cabinet.clock.tick = self.routine.fact.retention_until_tick - 1
        with self.assertRaises(CopyNotExpired):
            self.cabinet.dispose(self.routine.fact, "delete")

    def test_action_outside_custody_scope_rejected(self) -> None:
        self.cabinet.end_reading(self.routine.copy_id)
        self.cabinet.clock.tick = self.routine.fact.retention_until_tick + 5
        fact = self.routine.fact
        # 只允许 relocate 的持有事实不能用 delete。

        narrowed = CustodyFact(
            custody_id=fact.custody_id,
            copy_id=fact.copy_id,
            delivery_id=fact.delivery_id,
            manuscript_no=fact.manuscript_no,
            order_id=fact.order_id,
            purpose=fact.purpose,
            classification=fact.classification,
            content_sha256=fact.content_sha256,
            state_generation=fact.state_generation,
            terminal_id=fact.terminal_id,
            issued_tick=fact.issued_tick,
            retention_until_tick=fact.retention_until_tick,
            allowed_actions=frozenset({"relocate"}),
        ).signed_by(self.world.desk.authority)
        with self.assertRaises(DisposalNotInScope):
            self.cabinet.dispose(narrowed, "delete")

    def test_copy_not_in_cabinet_rejected(self) -> None:
        self.cabinet.end_reading(self.routine.copy_id)
        self.cabinet.clock.tick = self.routine.fact.retention_until_tick + 5
        self.cabinet.occupied.discard(self.routine.copy_id)
        with self.assertRaises(CopyNotInCabinet):
            self.cabinet.dispose(self.routine.fact, "delete")

    def test_relocate_to_unentitled_library_rejected(self) -> None:
        library = self.cabinet.libraries["LIB-PRES-NOT-ENTITLED"]
        with self.assertRaises(ReceivingLibraryNotEntitled):
            self.cabinet.dispose(
                self.preserved.fact,
                "relocate",
                destination_library_id=library.library_id,
                preservation_receipt=library.issue_preservation_receipt(self.preserved.copy_id),
            )
        self.assertIn(self.preserved.copy_id, self.cabinet.occupied)

    def test_relocate_preserved_requires_receipt(self) -> None:
        library = self.cabinet.libraries["LIB-PRES-ENTITLED"]
        with self.assertRaises(PreservationReceiptRequired):
            self.cabinet.dispose(
                self.preserved.fact,
                "relocate",
                destination_library_id=library.library_id,
            )

    def test_relocate_with_entitled_library_succeeds(self) -> None:
        library = self.cabinet.libraries["LIB-PRES-ENTITLED"]
        receipt = library.issue_preservation_receipt(self.preserved.copy_id)
        result = self.cabinet.dispose(
            self.preserved.fact,
            "relocate",
            destination_library_id=library.library_id,
            preservation_receipt=receipt,
        )
        self.assertEqual(result.action, "relocate")
        self.assertEqual(result.location, library.library_id)
        self.assertNotIn(self.preserved.copy_id, self.cabinet.occupied)
        self.assertEqual(library.free_slots, 3)

    def test_preservation_scope_does_not_leak_to_other_copy(self) -> None:
        # 保全只针对受保全副本；普通件在同稿下仍可正常到期删除。
        self.cabinet.end_reading(self.routine.copy_id)
        self.cabinet.clock.tick = self.routine.fact.retention_until_tick + 5
        receipt = self.cabinet.dispose(self.routine.fact, "delete")
        self.assertEqual(receipt.action, "delete")
        self.assertEqual(receipt.copy_id, self.routine.copy_id)
        self.assertEqual(receipt.manuscript_no, self.preserved.fact.manuscript_no)

    def test_retain_requires_sealed_space(self) -> None:
        full_cabinet = standard_cabinet(self.world.clock, capacity=2, sealed_space_free=0)
        full_cabinet.custody_fact_authority = self.world.desk.authority
        full_cabinet.occupy(self.preserved.copy_id)
        full_cabinet.receive_preservation_directive(
            PreservationDirective(
                directive_id="PRES-2",
                copy_id=self.preserved.fact.copy_id,
                delivery_id=self.preserved.fact.delivery_id,
                manuscript_no=self.preserved.fact.manuscript_no,
                issuing_room="另一处理室",
                received_tick=self.world.clock.current(),
            )
        )
        with self.assertRaises(SealedSpaceUnavailable):
            full_cabinet.dispose(self.preserved.fact, "retain")

    def test_disposal_receipt_is_narrow_and_queryable(self) -> None:
        self.cabinet.end_reading(self.routine.copy_id)
        receipt = self.cabinet.dispose(self.routine.fact, "delete")
        self.assertTrue(self.cabinet.verify_receipt(receipt))
        by_id = self.cabinet.disposal_ledger.get(receipt.receipt_id)
        self.assertEqual(by_id, receipt)
        self.assertEqual(self.cabinet.disposal_ledger.for_copy(receipt.copy_id), [receipt])
        self.assertEqual(self.cabinet.disposal_ledger.for_action("delete"), [receipt])
        payload = receipt.payload
        # 窄回条只含处置所需字段，不含正文/持有事实全文。
        self.assertNotIn("body", payload)
        self.assertNotIn("allowed_actions", payload)

    def test_new_hold_changes_disposal_outcome_without_terminal_swap(self) -> None:
        # 仅新增针对该次显示的保全许可，即可让原本可删的副本变为不可删。
        no_hold = build_scenario(cabinet_id="CAB-NOHOLD", with_preservation_directive=False, preserved_retention_ticks=0)
        nc = no_hold.cabinet
        p = no_hold.copy("copy-preserved")
        nc.end_reading(p.copy_id)
        nc.dispose(p.fact, "delete")

        with_hold = build_scenario(cabinet_id="CAB-HOLD", preserved_retention_ticks=0)
        hc = with_hold.cabinet
        hp = with_hold.copy("copy-preserved")
        hc.end_reading(hp.copy_id)
        with self.assertRaises(PreservationHoldBlocksDisposal):
            hc.dispose(hp.fact, "delete")

    def test_cabinet_full_blocks_occupancy(self) -> None:
        cabinet = standard_cabinet(self.world.clock, capacity=1)
        cabinet.occupy(self.routine.copy_id)
        with self.assertRaises(CabinetFull):
            cabinet.occupy(self.preserved.copy_id)


class CabinetDemoTests(unittest.TestCase):
    def test_cabinet_demo_assertions_pass(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            code = run_cabinet_demo()
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn("清柜端演练断言全部通过", text)
        self.assertIn("方案 A", text)
        self.assertIn("实际代价", text)

    def test_cli_cabinet_subcommand(self) -> None:
        from draft_drill.cli import main

        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["cabinet"])
        self.assertEqual(code, 0)
        self.assertIn("清柜端演练断言全部通过", output.getvalue())


class DirectiveBindingTests(unittest.TestCase):
    def test_directive_requires_copy_and_delivery(self) -> None:
        scenario = build_scenario()
        with self.assertRaises(Exception):
            scenario.cabinet.receive_preservation_directive(
                PreservationDirective(
                    directive_id="BAD",
                    copy_id="",
                    delivery_id="",
                    manuscript_no="GAO-2026-014",
                    issuing_room="另一处理室",
                    received_tick=scenario.world.clock.current(),
                )
            )

    def test_directive_does_not_apply_to_different_delivery(self) -> None:
        scenario = build_scenario()
        cabinet = scenario.cabinet
        preserved = scenario.copy("copy-preserved")
        # 针对该副本的交付已有一条指令；换一个 delivery_id 的指令不应命中它。
        cabinet.receive_preservation_directive(
            PreservationDirective(
                directive_id="PRES-OTHER",
                copy_id=preserved.copy_id,
                delivery_id="DLV-999",
                manuscript_no=preserved.fact.manuscript_no,
                issuing_room="另一处理室",
                received_tick=scenario.world.clock.current(),
            )
        )
        hits = cabinet.directives_for(
            preserved.copy_id,
            tick=scenario.world.clock.current() + 10,
            delivery_id=preserved.fact.delivery_id,
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].directive_id, "PRES-2026-1207-001")



if __name__ == "__main__":
    unittest.main()
