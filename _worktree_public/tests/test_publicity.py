"""公示核验子系统的单元/端到端测试。

覆盖：
- 真实 Ed25519 签名与公钥验签（含篡改拒绝）；
- 室内私密字段不出现在任何对外载荷；
- 实际交付账与公示账分离，未公示页不可对外查证；
- 订正、撤牌、馆内显示、跨厅、离线表、受理窗口的结论码；
- 预发凭据离线可验、实时凭据绑定 nonce。
"""

from __future__ import annotations

import copy
import unittest

from draft_drill.clock import Clock
from draft_drill.publicity.archive import ArchiveOffice
from draft_drill.publicity.booth import VerificationBooth
from draft_drill.publicity.crypto import (
    Ed25519KeyPair,
    PublicKey,
    Signer,
    Verifier,
)
from draft_drill.publicity.demo import (
    HALL_A,
    HALL_B,
    build_world,
    sample_v1,
    sample_v2,
    setup_indoor_and_publicity,
)
from draft_drill.publicity.model import (
    BOARD_NOT_PUBLIC,
    HALL_MISMATCH,
    NOTICE_HISTORICAL_ONLY,
    OfflineWindow,
    SAMPLE_MISMATCH,
    SIGNATURE_INVALID,
    UNKNOWN_NOTICE,
    WINDOW_UNAVAILABLE,
    VERIFIED,
    SignedEnvelope,
)

PRIVATE_FIELDS = {"reader_name", "diagnosis", "unshown_pages", "shift", "registration_id"}


class CryptoTests(unittest.TestCase):
    def test_ed25519_sign_and_public_verify(self) -> None:
        pair = Ed25519KeyPair.generate("test-key")
        signer = Signer(pair)
        verifier = Verifier(PublicKey.from_keypair(pair))
        payload = {"notice_no": "GS-0001", "sample_sha256": "abc"}
        signature = signer.sign(payload)
        self.assertEqual(len(signature), 64)
        self.assertTrue(verifier.verify(payload, signature))

    def test_tampered_payload_rejected(self) -> None:
        pair = Ed25519KeyPair.generate("test-key")
        signature = Signer(pair).sign({"v": 1})
        verifier = Verifier(PublicKey.from_keypair(pair))
        self.assertFalse(verifier.verify({"v": 2}, signature))

    def test_verifier_needs_only_public_key(self) -> None:
        pair = Ed25519KeyPair.generate("test-key")
        public_only = PublicKey.from_keypair(pair)
        # 验证器对象里没有任何私钥材料
        self.assertNotIn("PRIVATE KEY", public_only.public_pem)
        self.assertIn("PUBLIC KEY", public_only.public_pem)


class PublicityWorldTests(unittest.TestCase):
    def setUp(self) -> None:
        self.world = build_world()
        setup_indoor_and_publicity(self.world)
        self.archive: ArchiveOffice = self.world["archive"]
        self.booth: VerificationBooth = self.world["booth"]

    def test_preissued_credential_verifies(self) -> None:
        outcome = self.booth.verify_preissued(
            self.world["cred_a"].to_wire(),
            self.world["v1"].sample_text,
            hall_id=HALL_A,
        )
        self.assertEqual(outcome.code, VERIFIED)
        self.assertTrue(outcome.ok)

    def test_no_private_field_in_any_public_payload(self) -> None:
        for envelope in (self.world["cred_a"], self.world["cred_b"]):
            self.assertFalse(
                PRIVATE_FIELDS.intersection(envelope.payload.keys())
            )
        realtime = self.booth.verify_realtime(
            notice_no=self.world["notice_a"].notice_no,
            presented_sample_text=self.world["v1"].sample_text,
            hall_id=HALL_A,
            archive=self.archive,
        )
        self.assertTrue(realtime.ok)
        assert realtime.attestation is not None
        self.assertFalse(
            PRIVATE_FIELDS.intersection(realtime.attestation.payload.keys())
        )

    def test_indoor_registry_kept_private_at_archive(self) -> None:
        self.assertEqual(len(self.archive.indoor_registry), 1)
        reg = self.archive.indoor_registry[0]
        self.assertEqual(reg.reader_name, "周某某")
        self.assertIn("睡眠节律障碍", reg.diagnosis)
        self.assertEqual(reg.unshown_pages, ("p4", "p6", "p8"))
        self.assertTrue(reg.shift.startswith("夜班"))

    def test_delivery_and_publicity_are_separate_ledgers(self) -> None:
        delivery = self.world["delivery"]
        self.assertEqual(len(delivery.delivered_pages), 6)
        # 公示只开放两页
        notice = self.world["notice_a"]
        self.assertEqual(set(notice.public_pages), {"p3", "p7"})
        self.assertTrue(set(notice.public_pages).issubset(set(delivery.delivered_pages)))

    def test_wrong_sample_hash_rejected_but_signature_valid(self) -> None:
        outcome = self.booth.verify_preissued(
            self.world["cred_a"].to_wire(),
            self.world["v2"].sample_text,
            hall_id=HALL_A,
        )
        self.assertEqual(outcome.code, SAMPLE_MISMATCH)

    def test_tampered_credential_signature_invalid(self) -> None:
        wire = self.world["cred_a"].to_wire()
        wire["payload"]["version"] = "v99"
        # 原始信封不受 wire 涂改影响
        self.assertEqual(self.world["cred_a"].payload["version"], "v1")
        outcome = self.booth.verify_preissued(wire, self.world["v1"].sample_text, hall_id=HALL_A)
        self.assertEqual(outcome.code, SIGNATURE_INVALID)

    def test_unknown_notice_rejected(self) -> None:
        outcome = self.booth.verify_realtime(
            notice_no="GS-9999",
            presented_sample_text=self.world["v1"].sample_text,
            hall_id=HALL_A,
            archive=self.archive,
        )
        self.assertEqual(outcome.code, UNKNOWN_NOTICE)

    def test_correction_freezes_old_notice_but_other_hall_keeps_valid(self) -> None:
        old = self.world["notice_a"]
        _, new_notice = self.archive.correct_notice(
            old_notice_no=old.notice_no,
            new_sample=self.world["v2"],
            hall_id=HALL_A,
            board_no="ZP-07",
            valid_from=50,
            valid_to=95,
        )
        # 厅甲现场换牌
        from draft_drill.publicity.model import BOARD_ACTIVE, BOARD_WITHDRAWN, Board

        self.booth.update_board_status(HALL_A, "ZP-07", BOARD_WITHDRAWN)
        self.booth.enable_board(
            Board("ZP-07", HALL_A, new_notice.notice_no, 50, BOARD_ACTIVE)
        )

        # 旧号历史可查、不得签当前
        history = self.booth.lookup_history(old.notice_no, HALL_A, self.archive)
        self.assertEqual(history.code, NOTICE_HISTORICAL_ONLY)
        self.assertFalse(history.ok)

        # 厅乙同号展牌仍在有效期
        ok_b = self.booth.verify_preissued(
            self.world["cred_b"].to_wire(),
            self.world["v1"].sample_text,
            hall_id=HALL_B,
        )
        self.assertEqual(ok_b.code, VERIFIED)

        # 厅甲新版可确认
        new_cred = self.archive.preissue_credential(new_notice)
        ok_a = self.booth.verify_preissued(
            new_cred.to_wire(), self.world["v2"].sample_text, hall_id=HALL_A
        )
        self.assertEqual(ok_a.code, VERIFIED)

    def test_cross_hall_credential_mismatch(self) -> None:
        outcome = self.booth.verify_preissued(
            self.world["cred_b"].to_wire(),
            self.world["v1"].sample_text,
            hall_id=HALL_A,
        )
        self.assertEqual(outcome.code, HALL_MISMATCH)

    def test_withdrawn_board_historical_only(self) -> None:
        from draft_drill.publicity.model import BOARD_WITHDRAWN, Board

        notice = self.archive.publish_notice(
            sample=self.world["v1"],
            hall_id="厅丙",
            board_no="ZP-09",
            valid_from=1,
            valid_to=99,
        )
        self.booth.enable_board(Board("ZP-09", "厅丙", notice.notice_no, 1))
        cred = self.archive.preissue_credential(notice)
        self.booth.update_board_status("厅丙", "ZP-09", BOARD_WITHDRAWN)
        outcome = self.booth.verify_preissued(
            cred.to_wire(), self.world["v1"].sample_text, hall_id="厅丙"
        )
        self.assertEqual(outcome.code, BOARD_NOT_PUBLIC)
        history = self.booth.lookup_history(notice.notice_no, "厅丙", self.archive)
        self.assertEqual(history.code, NOTICE_HISTORICAL_ONLY)

    def test_internal_only_board_gives_no_public_confirmation(self) -> None:
        from draft_drill.publicity.model import BOARD_INTERNAL_ONLY, BOARD_WITHDRAWN, Board

        notice = self.archive.publish_notice(
            sample=self.world["v1"],
            hall_id="厅丙",
            board_no="ZP-10",
            valid_from=1,
            valid_to=99,
        )
        self.booth.enable_board(Board("ZP-10", "厅丙", notice.notice_no, 1))
        cred = self.archive.preissue_credential(notice)
        self.booth.update_board_status("厅丙", "ZP-10", BOARD_WITHDRAWN)
        self.booth.update_board_status("厅丙", "ZP-10", BOARD_INTERNAL_ONLY)
        outcome = self.booth.verify_preissued(
            cred.to_wire(), self.world["v1"].sample_text, hall_id="厅丙"
        )
        self.assertEqual(outcome.code, BOARD_NOT_PUBLIC)

    def test_offline_blocks_realtime_but_not_preissued(self) -> None:
        offline_world = copy.deepcopy(self.world)
        booth: VerificationBooth = offline_world["booth"]
        archive: ArchiveOffice = offline_world["archive"]
        clock: Clock = offline_world["clock"]
        booth.add_offline_window(OfflineWindow(HALL_A, 40, 45, "维护"))
        while clock.current() < 41:
            clock.now()
        realtime = booth.verify_realtime(
            notice_no=offline_world["notice_a"].notice_no,
            presented_sample_text=offline_world["v1"].sample_text,
            hall_id=HALL_A,
            archive=archive,
        )
        self.assertEqual(realtime.code, WINDOW_UNAVAILABLE)
        preissued = booth.verify_preissued(
            offline_world["cred_a"].to_wire(),
            offline_world["v1"].sample_text,
            hall_id=HALL_A,
        )
        self.assertEqual(preissued.code, VERIFIED)

    def test_reception_window_enforced(self) -> None:
        # 新建一个受理窗口已关闭的核验窗
        clock = Clock()
        booth = VerificationBooth(
            self.world["public_key"], clock, reception_from=1, reception_to=5
        )
        while clock.current() < 6:
            clock.now()
        outcome = booth.verify_realtime(
            notice_no=self.world["notice_a"].notice_no,
            presented_sample_text=self.world["v1"].sample_text,
            hall_id=HALL_A,
            archive=self.archive,
        )
        self.assertEqual(outcome.code, WINDOW_UNAVAILABLE)

    def test_realtime_attestation_binds_nonce_and_verifies(self) -> None:
        outcome = self.booth.verify_realtime(
            notice_no=self.world["notice_a"].notice_no,
            presented_sample_text=self.world["v1"].sample_text,
            hall_id=HALL_A,
            archive=self.archive,
        )
        self.assertTrue(outcome.ok)
        assert outcome.attestation is not None
        self.assertTrue(
            outcome.attestation.payload["request_nonce"].startswith("VN-")
        )
        # 独立公钥验证器也能验实时凭据
        standalone = Verifier(self.world["public_key"])
        self.assertTrue(
            standalone.verify(
                outcome.attestation.payload, outcome.attestation.signature
            )
        )

    def test_envelope_roundtrip_is_decoupled_from_original(self) -> None:
        envelope = self.world["cred_a"]
        wire = envelope.to_wire()
        wire["payload"]["sample_sha256"] = "changed"
        restored = SignedEnvelope.from_wire(envelope.to_wire())
        self.assertNotEqual(restored.payload["sample_sha256"], "changed")


if __name__ == "__main__":
    unittest.main()
