"""新开发线测试：合成样声、实显版绑定、交班归属/期限、
唯一接领、隔离、许可切换、未交班接收端、迟到命令生效边界与演示入口。

全部使用临时磁盘根目录，不依赖 .audio-handover-state 的运行产物。
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from audio_drill.authorities import (
    APPROVER,
    NIGHT_SUCCESSOR,
    OUTSIDER,
    READER,
)
from audio_drill.demo import SUCCESS_MARKER, run_audio_demo
from audio_drill.facts import restore_registered_show
from audio_drill.governance import (
    issue_destruction_order,
    issue_handover_approval,
    issue_limit_shortening,
    sign_handover,
)
from audio_drill.licenses import LICENSE_READ_ONLY
from audio_drill.model import (
    ClaimDenied,
    CommandRejected,
    ProductionDenied,
    ReopenDenied,
)
from audio_drill.scenarios import (
    HO_ID,
    MORNING_DEADLINE,
    SEG01,
    run_golden,
    run_late_command_delivery,
    run_local_transfer,
    run_outsider_receiver,
    run_readonly_license,
)
from audio_drill.synth import inspect_wav, synthesize_reading_wav
from audio_drill.timeline import at, iso
from audio_drill.world import AudioHandoverWorld

WORKSPACE = Path(__file__).resolve().parent.parent


class SyntheticAudioTests(unittest.TestCase):
    def test_synthesized_wav_is_real_valid_pcm_and_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "a.wav"
            info1 = synthesize_reading_wav(
                first, sample_id="SMP-T", segment_id=SEG01, segment_text="一、三校已毕；"
            )
            second = Path(tmp) / "b.wav"
            info2 = synthesize_reading_wav(
                second, sample_id="SMP-T", segment_id=SEG01, segment_text="一、三校已毕；"
            )
            self.assertTrue(first.exists() and first.stat().st_size > 1000)
            self.assertEqual(info1.audio_sha256, info2.audio_sha256)
            reloaded = inspect_wav(first)
            self.assertEqual(reloaded.audio_sha256, info1.audio_sha256)
            self.assertEqual(reloaded.sample_rate, 22050)
            self.assertEqual(reloaded.channels, 1)
            self.assertGreater(reloaded.duration_seconds, 1.0)

            other = Path(tmp) / "c.wav"
            info3 = synthesize_reading_wav(
                other, sample_id="SMP-T", segment_id=SEG01, segment_text="二、字模须度量；"
            )
            self.assertNotEqual(info1.audio_sha256, info3.audio_sha256)


class RegisteredFactsTests(unittest.TestCase):
    def test_attached_short_check_restores_v3_and_approved_components(self) -> None:
        facts = restore_registered_show()
        self.assertEqual(facts.delivery_id, "DLV-001")
        self.assertEqual(facts.displayed_version, "v3")
        self.assertEqual(facts.manuscript_no, "GAO-2026-014")
        self.assertEqual(facts.state_generation, "state-r00-94af22036080")
        self.assertEqual(facts.combination_id, "COMBO-SONG-PRESS-RESTRICTED-2026Q4")
        self.assertIn("FONT-SONG@2.4.1", facts.approved_coordinates)
        self.assertIn("RENDERER-PRESS@4.0.2", facts.approved_coordinates)
        self.assertIn("ATTACH-SCREEN@1.1.0", facts.approved_coordinates)
        self.assertIn("night-shift-sample", facts.classification_scope)
        self.assertEqual(
            facts.content_sha256,
            "42688ebc5fdec3d6872ac52e09e7f2d7ec273598e8df03bfbe15f6b0d06f6081",
        )

    def test_attached_baseline_short_scripts_run(self) -> None:
        env = dict(os.environ, PYTHONPATH=str(WORKSPACE))
        for script in ("baseline_checks/registered_show.py", "baseline_checks/offline_read.py"):
            completed = subprocess.run(
                [sys.executable, str(WORKSPACE / script)],
                cwd=str(WORKSPACE),
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(completed.returncode, 0, msg=completed.stderr)


class GoldenScenarioTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "golden"
        self.result = run_golden(self.root)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_golden_all_checks_pass_and_answer_is_night_successor_sample(self) -> None:
        self.assertTrue(self.result.ok, [c.detail for c in self.result.checks if not c.passed])
        ans = self.result.answer
        self.assertEqual(ans["sample_id"], "SMP-20261207-SEG01-001")
        self.assertEqual(ans["owner_id"], NIGHT_SUCCESSOR.persona_id)
        self.assertEqual(ans["custodian_machine_id"], "HT-NIGHT-02")
        self.assertEqual(ans["claim_id"], "CLM-001")
        self.assertEqual(ans["displayed_version"], "v3")
        self.assertEqual(ans["valid_until"], iso(MORNING_DEADLINE))
        self.assertEqual(ans["morning_audit_code"], "ACTUAL_FILE_OWNERSHIP_AND_WINDOW_OK")
        wav = Path(ans["wav_path"])
        self.assertTrue(wav.exists())
        self.assertEqual(inspect_wav(wav).audio_sha256, ans["audio_sha256"])

    def test_exactly_one_authorized_wav_and_two_quarantined(self) -> None:
        night_dir = self.root / "rooms/ROOM-NIGHT-02/HT-NIGHT-02/restricted"
        self.assertEqual(len(list(night_dir.glob("*.wav"))), 1)
        quar = self.root / "quarantine"
        self.assertEqual(len([p for p in quar.iterdir() if p.is_dir()]), 2)
        codes = {q["code"] for q in self.result.answer["quarantined"]}
        self.assertEqual(
            codes,
            {"UNAUTHORIZED_DUPLICATE_COPY", "FULL_TEXT_NOT_TRANSFERABLE_SAMPLE"},
        )
        # 被隔离的旧室复制件与权威件字节相同，但已不在受限归属位。
        dup = next(q for q in self.result.answer["quarantined"]
                   if q["code"] == "UNAUTHORIZED_DUPLICATE_COPY")
        self.assertEqual(inspect_wav(Path(dup["path"])).audio_sha256,
                         inspect_wav(Path(self.result.answer["wav_path"])).audio_sha256)

    def test_state_artifacts_persisted(self) -> None:
        station = self.root / "library_staging/HO-STATION-01"
        self.assertTrue((station / "claims/CLM-001.json").exists())
        self.assertTrue((station / "approvals/HOA-20261207-001.json").exists())
        self.assertTrue((station / "signings/HGS-20261207-001.json").exists())
        self.assertTrue((station / "commands/CMD-SHORT-001.json").exists())
        self.assertTrue((station / "commands/DST-20261208-001.json").exists())
        self.assertTrue(list((self.root / "relay/receipts").glob("*.json")))
        # 暂存目录在核放后为空。
        self.assertEqual(list((station / "staging").glob("*.wav")), [])


class BranchScenarioTests(unittest.TestCase):
    def _run(self, fn):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return fn(Path(tmp.name) / "scenario")

    def test_readonly_license_blocks_new_production_but_keeps_file(self) -> None:
        result = self._run(run_readonly_license)
        self.assertTrue(result.ok, [c.detail for c in result.checks if not c.passed])

    def test_outsider_receiver_cannot_claim_or_reopen(self) -> None:
        result = self._run(run_outsider_receiver)
        self.assertTrue(result.ok, [c.detail for c in result.checks if not c.passed])

    def test_method_a_local_transfer_survives_to_morning(self) -> None:
        result = self._run(run_local_transfer)
        self.assertTrue(result.ok, [c.detail for c in result.checks if not c.passed])
        self.assertEqual(result.answer["owner_id"], NIGHT_SUCCESSOR.persona_id)
        self.assertEqual(result.answer["mode"], "local-restricted-transfer")
        self.assertEqual(result.answer["valid_until"], iso(MORNING_DEADLINE))

    def test_late_command_delivery_enforces_shortening_and_destroy(self) -> None:
        result = self._run(run_late_command_delivery)
        self.assertTrue(result.ok, [c.detail for c in result.checks if not c.passed])
        self.assertFalse(result.answer["morning_survivor"])


class BoundaryApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "world"
        self.world = AudioHandoverWorld(self.root)
        self.world.timeline.set(at(2026, 12, 7, 21, 5))
        self.sample = self.world.production.produce(
            facts=self.world.facts,
            segment_id=SEG01,
            producer=READER,
            produced_at=self.world.timeline.now(),
            expires_at=MORNING_DEADLINE,
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _approval(self, *, version="v3"):
        approval = issue_handover_approval(
            APPROVER,
            self.world.approver_authority,
            artifact=self.sample,
            successor=NIGHT_SUCCESSOR,
            station_id=self.world.station.station_id,
            mode="sign-then-staging-claim",
            issued_at=at(2026, 12, 7, 21, 30),
            expires_at=MORNING_DEADLINE,
            conditions=("sign",),
        )
        if version != "v3":
            # 合法签名但把绑定版号改成别的版本：绑定校验必须拦住。
            from draft_drill.security import SignedMessage

            payload = dict(approval.payload)
            payload["displayed_version"] = version
            approval = self.world.approver_authority.sign(payload)
        return approval

    def test_approval_bound_to_actual_display_version(self) -> None:
        bad = self._approval(version="v4")
        with self.assertRaises(ClaimDenied) as ctx:
            self.world.station.register_approval(bad, facts=self.world.facts)
        self.assertEqual(ctx.exception.code, "DISPLAY_VERSION_BINDING_MISMATCH")

        good = self._approval()
        self.world.station.register_approval(good, facts=self.world.facts)
        self.assertIn(good.payload["approval_id"], self.world.station.approvals)

    def test_license_pinned_to_restored_version(self) -> None:
        from dataclasses import replace

        v4_facts = replace(self.world.facts, displayed_version="v4")
        decision = self.world.license_registry.check_production(v4_facts, SEG01, "reader")
        self.assertFalse(decision.ok)
        self.assertEqual(decision.code, "DISPLAY_VERSION_NOT_LICENSED")

        self.world.license_registry.current = LICENSE_READ_ONLY
        decision = self.world.license_registry.check_production(self.world.facts, SEG01, "reader")
        self.assertEqual(decision.code, "LICENSE_READ_ONLY_NO_PRODUCTION")
        with self.assertRaises(ProductionDenied):
            self.world.production.produce(
                facts=self.world.facts, segment_id=SEG01, producer=READER,
                produced_at=self.world.timeline.now(), expires_at=MORNING_DEADLINE,
            )

    def test_forged_signing_signature_is_rejected(self) -> None:
        approval = self._approval()
        self.world.station.register_approval(approval, facts=self.world.facts)
        signing = sign_handover(
            NIGHT_SUCCESSOR,
            self.world.persona_authority(NIGHT_SUCCESSOR),
            approval,
            signed_at=at(2026, 12, 7, 22, 15),
        )
        from draft_drill.security import SignedMessage

        forged = SignedMessage(
            payload=dict(signing.payload, receiver_id=OUTSIDER.persona_id),
            mac=signing.mac,
            authority=signing.authority,
        )
        # MAC 与被改载荷不匹配 → 签名校验先失败。
        with self.assertRaises(ClaimDenied) as ctx:
            self.world.station.submit_claim(forged, at=at(2026, 12, 7, 22, 15))
        self.assertEqual(ctx.exception.code, "BAD_SIGNING_SIGNATURE")

    def test_command_sequence_replay_and_binding(self) -> None:
        approval = self._approval()
        self.world.station.register_approval(approval, facts=self.world.facts)
        self.world.timeline.set(at(2026, 12, 7, 21, 40))
        self.world.station.stage_sample(self.sample, at=self.world.timeline.now())
        self.world.roster.take_over(NIGHT_SUCCESSOR.persona_id, at(2026, 12, 7, 22, 0))
        signing = sign_handover(
            NIGHT_SUCCESSOR,
            self.world.persona_authority(NIGHT_SUCCESSOR),
            approval,
            signed_at=at(2026, 12, 7, 22, 15),
        )
        self.world.station.submit_claim(signing, at=at(2026, 12, 7, 22, 15))

        cmd1 = issue_limit_shortening(
            self.world.approver_authority,
            command_id="CMD-1", sequence=2, handover_id=HO_ID,
            sample_id=self.sample.sample_id, facts=self.world.facts,
            new_expires_at=at(2026, 12, 8, 0, 30),
            issued_at=at(2026, 12, 8, 0, 5), reason="short",
        )
        self.world.station.receive_command(cmd1, at=at(2026, 12, 8, 0, 5), facts=self.world.facts)
        # 同序号重放被拒。
        with self.assertRaises(CommandRejected) as ctx:
            self.world.station.receive_command(cmd1, at=at(2026, 12, 8, 0, 6), facts=self.world.facts)
        self.assertEqual(ctx.exception.code, "COMMAND_SEQUENCE_REPLAY")

        # 绑定到错误版本的命令被拒。
        from draft_drill.security import SignedMessage

        bad_payload = dict(cmd1.payload, displayed_version="v9")
        bad_cmd = self.world.approver_authority.sign(bad_payload)
        bad_cmd = SignedMessage(payload=bad_cmd.payload, mac=bad_cmd.mac, authority=bad_cmd.authority)
        with self.assertRaises(CommandRejected) as ctx:
            self.world.station.receive_command(
                bad_cmd, at=at(2026, 12, 8, 0, 7), facts=self.world.facts
            )
        self.assertEqual(ctx.exception.code, "DISPLAY_VERSION_BINDING_MISMATCH")

    def test_expiry_enforced_by_actual_file_verifier(self) -> None:
        approval = self._approval()
        self.world.station.register_approval(approval, facts=self.world.facts)
        self.world.station.stage_sample(self.sample, at=at(2026, 12, 7, 21, 40))
        self.world.roster.take_over(NIGHT_SUCCESSOR.persona_id, at(2026, 12, 7, 22, 0))
        signing = sign_handover(
            NIGHT_SUCCESSOR,
            self.world.persona_authority(NIGHT_SUCCESSOR),
            approval,
            signed_at=at(2026, 12, 7, 22, 15),
        )
        receipt = self.world.station.submit_claim(signing, at=at(2026, 12, 7, 22, 15))
        ok_verdict = self.world.verifier.verify_ownership_file(
            receipt.released_path, now=at(2026, 12, 8, 7, 30),
            expected_owner=NIGHT_SUCCESSOR.persona_id,
        )
        self.assertTrue(ok_verdict.ok)
        expired = self.world.verifier.verify_ownership_file(
            receipt.released_path, now=at(2026, 12, 8, 8, 1),
            expected_owner=NIGHT_SUCCESSOR.persona_id,
        )
        self.assertFalse(expired.ok)
        self.assertEqual(expired.code, "SAMPLE_EXPIRED")
        with self.assertRaises(ReopenDenied) as ctx:
            self.world.station.reopen_sample(
                sample_id=self.sample.sample_id,
                requester_id=NIGHT_SUCCESSOR.persona_id,
                machine_id=NIGHT_SUCCESSOR.machine_id,
                at=at(2026, 12, 8, 8, 1),
            )
        self.assertEqual(ctx.exception.code, "SAMPLE_EXPIRED")


class AudioDemoTests(unittest.TestCase):
    def test_full_audio_demo_passes_in_temp_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_root = Path(tmp) / "state"
            output = io.StringIO()
            with redirect_stdout(output):
                return_code = run_audio_demo(state_root)
            text = output.getvalue()
            self.assertEqual(return_code, 0)
            self.assertIn(SUCCESS_MARKER, text)
            self.assertIn("SMP-20261207-SEG01-001", text)
            golden_wav = (
                state_root
                / "01-run_golden/rooms/ROOM-NIGHT-02/HT-NIGHT-02/restricted"
                / "SMP-20261207-SEG01-001.wav"
            )
            self.assertTrue(golden_wav.exists())


if __name__ == "__main__":
    unittest.main()
