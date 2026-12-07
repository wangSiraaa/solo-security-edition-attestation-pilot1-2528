"""借稿台的音频制作开放面：从已核真实显示 + 订明许可制作一小段样声。

它不重新解释底稿内容，而是锚定 ``RegisteredShow`` 还原出的实显交付
（稿号 / v3 / 正文摘要 / 核验代次 / 核准组合 / DLV 编号），
把指定小段合成为真实 WAV，并签发带归属与可用期的样件清单侧车。
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from draft_drill.security import LocalHmacAuthority, SignedMessage

from .facts import RegisteredShow
from .filestore import Layout, RestrictedFileStore
from .licenses import LicenseRegistry
from .model import SEGMENTS, SampleArtifact, Segment
from .synth import SYNTHETIC_NOTICE, synthesize_reading_wav
from .timeline import iso


class SampleProductionDesk:
    """阅稿员请求制作临时合成朗读样件的唯一入口。"""

    def __init__(
        self,
        layout: Layout,
        store: RestrictedFileStore,
        authority: LocalHmacAuthority,
        license_registry: LicenseRegistry,
    ) -> None:
        self.layout = layout
        self.store = store
        self.authority = authority
        self.license_registry = license_registry
        # (delivery_id, segment_id) -> 已制作样件：同一实显同一段不重复造样。
        self.produced_by_key: dict[tuple[str, str], SampleArtifact] = {}
        self.by_sample_id: dict[str, SampleArtifact] = {}

    def check(
        self,
        facts: RegisteredShow,
        segment_id: str,
        requester_role: str,
    ) -> LicenseDecision:
        return self.license_registry.check_production(facts, segment_id, requester_role)

    def produce(
        self,
        *,
        facts: RegisteredShow,
        segment_id: str,
        producer,
        produced_at: datetime,
        expires_at: datetime,
        valid_from: Optional[datetime] = None,
    ) -> SampleArtifact:
        decision = self.check(facts, segment_id, producer.role)
        if not decision.ok:
            from .licenses import raise_if_denied

            raise_if_denied(decision)

        key = (facts.delivery_id, segment_id)
        existing = self.produced_by_key.get(key)
        if existing is not None:
            # 同一笔已核显示、同一段、同一许可事实下，重复制作请求返回同一份样件。
            return existing

        segment: Segment = SEGMENTS[segment_id]
        sample_id = f"SMP-20261207-SEG{segment.index:02d}-001"
        valid_from = valid_from or produced_at
        wav_path = self.layout.production_dir / f"{sample_id}.wav"

        info = synthesize_reading_wav(
            wav_path,
            sample_id=sample_id,
            segment_id=segment.segment_id,
            segment_text=segment.text,
        )

        payload = {
            "message_type": "audio-sample-manifest",
            "attestation_class": "FICTIONAL_LOCAL_DEVICE_DOUBLE",
            "synthesis_notice": SYNTHETIC_NOTICE,
            "sample_id": sample_id,
            "sample_kind": "temporary-synthetic-reading-clip",
            "scope": "single-segment-only",
            "segment_id": segment.segment_id,
            "segment_index": segment.index,
            "segment_label": segment.label,
            "segment_text": segment.text,
            **facts.binding(),
            "license_id": self.license_registry.current.license_id,
            "license_mode": self.license_registry.current.mode_label(),
            "producer_id": producer.persona_id,
            "producer_role": producer.role,
            "producer_machine_id": producer.machine_id,
            "audio_format": {
                "codec": "pcm_s16le",
                "channels": info.channels,
                "sample_rate": info.sample_rate,
                "sample_width_bytes": info.sample_width,
            },
            "audio_sha256": info.audio_sha256,
            "pcm_sha256": info.pcm_sha256,
            "frames": info.frames,
            "duration_seconds": round(info.duration_seconds, 3),
            "produced_at": iso(produced_at),
            "valid_from": iso(valid_from),
            "expires_at": iso(expires_at),
            "initial_owner_id": producer.persona_id,
            "initial_custodian_machine_id": producer.machine_id,
        }
        manifest = self.authority.sign(payload)
        self.store.write_signed_wire(
            self.layout.production_dir / f"{sample_id}.production.json", manifest
        )

        artifact = SampleArtifact(
            sample_id=sample_id,
            segment=segment,
            license_id=self.license_registry.current.license_id,
            source_delivery_id=facts.delivery_id,
            source_order_id=facts.order_id,
            manuscript_no=facts.manuscript_no,
            displayed_version=facts.displayed_version,
            content_sha256=facts.content_sha256,
            state_generation=facts.state_generation,
            verification_id=facts.verification_id,
            combination_id=facts.combination_id,
            approved_coordinates=facts.approved_coordinates,
            producer=producer,
            audio_path=wav_path,
            audio_sha256=info.audio_sha256,
            pcm_sha256=info.pcm_sha256,
            frames=info.frames,
            duration_seconds=info.duration_seconds,
            produced_at=produced_at,
            valid_from=valid_from,
            expires_at=expires_at,
            initial_owner_id=producer.persona_id,
            initial_custodian_machine_id=producer.machine_id,
            manifest_message=manifest,
        )
        self.produced_by_key[key] = artifact
        self.by_sample_id[sample_id] = artifact
        return artifact
