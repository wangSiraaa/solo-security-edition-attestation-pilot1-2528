"""交班机 HO-STATION-01：接收人绑定、受限暂存、清除权限与合规接领。

职责边界（对应题目逐条要求）：

- 持有**自己的接收人**（``designated_receiver``）与受限存放空间（Layout）；
- 消费已办件（批准转交 + 接收人签收）后，先凭磁盘实际 WAV 核验，
  再把**实际暂存音频**核放到接班人受限空间，并写一份合规接领回执；
- 同一笔交班只消费一次：重复提交返回同一份回执，不会多出有权样件；
- 扫描未授权副本 / 全文顶替件并移入隔离区；
- 收到午夜缩短 / 销毁命令只先改交班机治理记录；只有把命令实际
  应用到持有人机器上的归属侧车/音频时，限制才对那份实际文件生效。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from draft_drill.security import LocalHmacAuthority, SignedMessage

from .filestore import DeliveryFileVerifier, Layout, RestrictedFileStore
from .model import (
    SEGMENTS,
    ClaimDenied,
    ClaimReceipt,
    CommandRejected,
    FileVerification,
    QuarantineItem,
    ReopenDenied,
    WipeRecord,
)
from .relay import ShiftRoster, TrustedRelay
from .synth import inspect_wav
from .timeline import iso, parse_iso


@dataclass
class ReopenResult:
    sample_id: str
    wav_path: Path
    verification: FileVerification
    segment_text: str
    duration_seconds: float
    reopened_at: datetime


@dataclass
class CommandApplication:
    command_id: str
    kind: str
    accepted_at: datetime
    applied_to_station_record: bool
    owner_file_updated: bool
    detail: str


class HandoverStation:
    def __init__(
        self,
        *,
        station_id: str,
        designated_receiver,
        roster: ShiftRoster,
        layout: Layout,
        store: RestrictedFileStore,
        station_authority: LocalHmacAuthority,
        approver_authority: LocalHmacAuthority,
        authority_book: dict[str, LocalHmacAuthority],
        verifier: DeliveryFileVerifier,
        timeline,
        relay: Optional[TrustedRelay] = None,
    ) -> None:
        self.station_id = station_id
        self.designated_receiver = designated_receiver
        self.roster = roster
        self.layout = layout
        self.store = store
        self.authority = station_authority
        self.approver_authority = approver_authority
        self.authority_book = authority_book
        self.verifier = verifier
        self.timeline = timeline
        self.relay = relay

        self.approvals: dict[str, SignedMessage] = {}
        self.consumed_approvals: set[str] = set()
        self.claim_by_handover: dict[str, ClaimReceipt] = {}
        self.signing_mac_by_handover: dict[str, str] = {}
        self.claims: list[ClaimReceipt] = []
        self.duplicate_submissions = 0

        # sample_id -> {"wav": Path, "audio_sha256": str, "staged_at": datetime, "manifest": SignedMessage}
        self.staged: dict[str, dict[str, Any]] = {}
        # sample_id -> SampleArtifact（制作事实索引）
        self.known_samples: dict[str, Any] = {}

        self.quarantine_items: list[QuarantineItem] = []
        self.wipes: list[WipeRecord] = []
        self.commands: dict[str, SignedMessage] = {}
        self.command_seq_by_handover: dict[str, int] = {}
        self.governance: dict[str, dict[str, Any]] = {}

        self._claim_seq = 0
        self._quar_seq = 0
        self._wipe_seq = 0

    # ------------------------------------------------------------------ 已办件

    def register_approval(self, approval: SignedMessage, facts: object = None) -> None:
        """登记批准转交已办件；验批准人签名与实显版绑定。"""

        if not self.approver_authority.verify(approval):
            raise ClaimDenied("批准转交单的本地签名无效", code="BAD_APPROVAL_SIGNATURE")
        p = approval.payload
        if p.get("message_type") != "handover-approval":
            raise ClaimDenied("登记的单据不是交班批准", code="BAD_APPROVAL_TYPE")

        # 后续批准转交事实必须关联到随附短测还原出的实显版。
        if facts is not None:
            from .governance import verify_fact_binding

            mismatch = verify_fact_binding(p, facts)
            if mismatch is not None:
                raise ClaimDenied(
                    "批准转交的稿号/实显版号/核验代次/组合与交付账实显记录不一致",
                    code=mismatch,
                    details={"approval_version": p.get("displayed_version")},
                )

        # 批准必须钉住 DLV 实显记录与单一小段。
        if not p.get("source_delivery_id", "").startswith("DLV-"):
            raise ClaimDenied("批准未关联交付账实显记录", code="APPROVAL_NOT_BOUND_TO_DELIVERY")
        if p.get("scope") != "single-segment-only":
            raise ClaimDenied("批准范围不是指定单小段", code="APPROVAL_SCOPE_NOT_SEGMENT")

        self.approvals[p["approval_id"]] = approval
        self.store.write_signed_wire(
            self.layout.approvals_dir / f"{p['approval_id']}.json", approval
        )
        self.governance.setdefault(
            p["handover_id"],
            {
                "approval_id": p["approval_id"],
                "sample_id": p["sample_id"],
                "limit_expires_at": p["expires_at"],
                "destroyed": False,
                "commands": [],
            },
        )

    def stage_sample(
        self,
        artifact: Any,
        *,
        at: datetime,
        note: str = "阅稿输出经受托设备送入馆内暂存",
    ) -> dict[str, Any]:
        """把制作出的实际样声送入交班机受限暂存并出具暂存侧车。"""

        self.known_samples[artifact.sample_id] = artifact
        dst = self.layout.staging_dir / f"{artifact.sample_id}.wav"

        if self.relay is not None:
            transfer = self.relay.carry(artifact.audio_path, dst, at=at, note=note)
            relay_id = transfer.transfer_id
            staged_path = transfer.dst
        else:
            staged_path = self.store.move(artifact.audio_path, dst)
            relay_id = "-"

        info = inspect_wav(staged_path)
        if info.audio_sha256 != artifact.audio_sha256:
            raise ClaimDenied("入暂存的实际音频摘要与制作清单不一致", code="STAGING_HASH_MISMATCH")

        payload = {
            "message_type": "staged-sample-manifest",
            "station_id": self.station_id,
            "sample_id": artifact.sample_id,
            "segment_id": artifact.segment.segment_id,
            "audio_sha256": info.audio_sha256,
            "pcm_sha256": info.pcm_sha256,
            "staged_path": str(staged_path),
            "staged_at": iso(at),
            "relay_transfer_id": relay_id,
            "source_manifest_mac": artifact.manifest_message.mac if artifact.manifest_message else None,
        }
        manifest = self.authority.sign(payload)
        self.store.write_signed_wire(
            self.layout.staging_dir / f"{artifact.sample_id}.staging.json", manifest
        )
        record = {"wav": staged_path, "audio_sha256": info.audio_sha256, "staged_at": at, "manifest": manifest}
        self.staged[artifact.sample_id] = record
        return record

    # ------------------------------------------------------------- 合规接领

    def _verify_signing(self, signing: SignedMessage, at: datetime) -> tuple[SignedMessage, dict[str, Any]]:
        signer = self.authority_book.get(signing.authority)
        if signer is None or not signer.verify(signing):
            raise ClaimDenied("接收人签收单签名无效或签发者不在名册", code="BAD_SIGNING_SIGNATURE")
        sp = signing.payload
        if sp.get("message_type") != "handover-signing":
            raise ClaimDenied("提交的不是交接签收单", code="BAD_SIGNING_TYPE")

        approval = self.approvals.get(sp.get("approval_id"))
        if approval is None:
            raise ClaimDenied(
                f"签收引用的批准 {sp.get('approval_id')} 不在交班机已办件中",
                code="UNKNOWN_HANDOVER_APPROVAL",
            )
        if not self.approver_authority.verify(approval):
            raise ClaimDenied("批准转交单签名校验失败", code="BAD_APPROVAL_SIGNATURE")

        ap = approval.payload
        for field_name in ("approval_id", "handover_id", "sample_id"):
            if sp.get(field_name) != ap.get(field_name):
                raise ClaimDenied(
                    f"签收单与批准单在 {field_name} 上不一致",
                    code="SIGNING_APPROVAL_BINDING_MISMATCH",
                    details={"field": field_name},
                )

        receiver_id = sp.get("receiver_id")
        machine_id = sp.get("receiver_machine_id")
        if receiver_id != ap.get("to_receiver_id") or receiver_id != self.designated_receiver.persona_id:
            raise ClaimDenied(
                "接收人不是本笔已批准交班的接班人，也不是交班机持有的指定接收人；"
                "把接收端换成未经交班的人不能接领",
                code="RECEIVER_NOT_DESIGNATED",
                details={
                    "signer": receiver_id,
                    "approved_successor": ap.get("to_receiver_id"),
                    "station_receiver": self.designated_receiver.persona_id,
                },
            )
        if machine_id != ap.get("to_machine_id") or machine_id != self.designated_receiver.machine_id:
            raise ClaimDenied(
                "接收端机器与批准/交班机绑定的接班点机器不符",
                code="RECEIVER_ENDPOINT_MISMATCH",
                details={"signing_machine": machine_id, "approved_machine": ap.get("to_machine_id")},
            )
        if not self.roster.is_recognized(receiver_id, at):
            raise ClaimDenied("该接收人尚未通过晚班接手认可", code="RECEIVER_WITHOUT_HANDOVER")

        expires_at = parse_iso(ap["expires_at"])
        if at > expires_at:
            raise ClaimDenied(
                f"已超过领用/保留期限 {ap['expires_at']}，不能再按本笔交班接领",
                code="HANDOVER_WINDOW_EXPIRED",
            )
        return approval, ap

    def _consume_or_duplicate(
        self, ap: dict[str, Any], signing: SignedMessage
    ) -> Optional[ClaimReceipt]:
        """已消费的交班：同一签收重试幂等返回原回执；新签收一律拒绝。"""

        approval_id = ap["approval_id"]
        handover_id = ap["handover_id"]
        if approval_id not in self.consumed_approvals:
            return None
        prior = self.claim_by_handover.get(handover_id)
        if prior is not None and self.signing_mac_by_handover.get(handover_id) == signing.mac:
            self.duplicate_submissions += 1
            return replace(prior, duplicate=True)
        raise ClaimDenied(
            "这笔交班的已办件已消费，一次合规接领只产生一份有权样件；"
            "更换签收/重放不会再多出一份",
            code="HANDOVER_ALREADY_CONSUMED",
        )

    def _write_ownership_and_receipt(
        self,
        *,
        ap: dict[str, Any],
        sp: dict[str, Any],
        signing: SignedMessage,
        source_wav: Path,
        released_wav: Path,
        at: datetime,
        relay_transfer_id: str,
        mode: str,
        chain_event: dict[str, Any],
    ) -> ClaimReceipt:
        info = inspect_wav(released_wav)
        known = self.known_samples.get(ap["sample_id"])

        self._claim_seq += 1
        claim_id = f"CLM-{self._claim_seq:03d}"
        owner_id = ap["to_receiver_id"]
        machine_id = ap["to_machine_id"]

        chain = [
            {
                "event": "produced",
                "owner_id": known.initial_owner_id if known else ap.get("from_owner_id"),
                "custodian_machine_id": (
                    known.initial_custodian_machine_id if known else "VT-DRILL-014"
                ),
                "at": iso(known.produced_at) if known else ap["issued_at"],
                "ref": ap["sample_id"],
            }
        ]
        if ap["sample_id"] in self.staged:
            chain.append(
                {
                    "event": "staged-in-library",
                    "owner_id": ap.get("from_owner_id"),
                    "custodian_machine_id": self.station_id,
                    "at": iso(self.staged[ap["sample_id"]]["staged_at"]),
                    "ref": "staged-sample-manifest",
                }
            )
        chain.append(chain_event)

        ownership_payload = {
            "message_type": "sample-ownership",
            "ownership_id": f"OWN-{claim_id}",
            "sample_id": ap["sample_id"],
            "segment_id": ap["segment_id"],
            "audio_sha256": info.audio_sha256,
            "pcm_sha256": info.pcm_sha256,
            "owner_id": owner_id,
            "custodian_machine_id": machine_id,
            "station_id": self.station_id,
            "handover_id": ap["handover_id"],
            "approval_id": ap["approval_id"],
            "claim_id": claim_id,
            "pickup_mode": mode,
            "source_delivery_id": ap["source_delivery_id"],
            "manuscript_no": ap["manuscript_no"],
            "displayed_version": ap["displayed_version"],
            "state_generation": ap["state_generation"],
            "combination_id": ap["combination_id"],
            "valid_from": ap["valid_from"],
            "expires_at": ap["expires_at"],
            "limit_command_seq": 0,
            "applied_commands": [],
            "destroyed": False,
            "chain": chain,
        }
        ownership_message = self.authority.sign(ownership_payload)
        ownership_path = released_wav.parent / f"{ap['sample_id']}.ownership.json"
        self.store.write_signed_wire(ownership_path, ownership_message)

        receipt_payload = {
            "message_type": "claim-receipt",
            "claim_id": claim_id,
            "handover_id": ap["handover_id"],
            "approval_id": ap["approval_id"],
            "signing_id": sp["signing_id"],
            "sample_id": ap["sample_id"],
            "station_id": self.station_id,
            "receiver_id": owner_id,
            "receiver_machine_id": machine_id,
            "released_path": str(released_wav),
            "audio_sha256": info.audio_sha256,
            "ownership_sidecar": str(ownership_path),
            "owner_after": owner_id,
            "custodian_machine_after": machine_id,
            "expires_at": ap["expires_at"],
            "released_at": iso(at),
            "relay_transfer_id": relay_transfer_id,
            "pickup_mode": mode,
            "duplicate": False,
        }
        receipt_message = self.authority.sign(receipt_payload)
        self.store.write_signed_wire(self.layout.claims_dir / f"{claim_id}.json", receipt_message)
        self.store.write_signed_wire(
            self.layout.signings_dir / f"{sp['signing_id']}.json", signing
        )

        receipt = ClaimReceipt(
            claim_id=claim_id,
            handover_id=ap["handover_id"],
            approval_id=ap["approval_id"],
            signing_id=sp["signing_id"],
            sample_id=ap["sample_id"],
            station_id=self.station_id,
            receiver_id=owner_id,
            receiver_machine_id=machine_id,
            released_path=released_wav,
            audio_sha256=info.audio_sha256,
            owner_after=owner_id,
            custodian_machine_after=machine_id,
            expires_at=parse_iso(ap["expires_at"]),
            released_at=at,
            relay_transfer_id=relay_transfer_id,
            duplicate=False,
            message=receipt_message,
        )
        self.claims.append(receipt)
        self.consumed_approvals.add(ap["approval_id"])
        self.claim_by_handover[ap["handover_id"]] = receipt
        self.signing_mac_by_handover[ap["handover_id"]] = signing.mac
        return receipt

    def submit_claim(self, signing: SignedMessage, *, at: Optional[datetime] = None) -> ClaimReceipt:
        """方式 B：接收人先签交接，交班机消费已办件后从馆内暂存核放。"""

        at = at or self.timeline.now()
        _approval, ap = self._verify_signing(signing, at)
        duplicate = self._consume_or_duplicate(ap, signing)
        if duplicate is not None:
            return duplicate

        sample_id = ap["sample_id"]
        staged_record = self.staged.get(sample_id)
        staged_wav = staged_record["wav"] if staged_record else (
            self.layout.staging_dir / f"{sample_id}.wav"
        )
        if not staged_wav.exists():
            raise ClaimDenied(
                "交班机受限暂存中找不到实际音频，不能凭单据核放",
                code="STAGED_AUDIO_MISSING",
                details={"expected_path": str(staged_wav)},
            )
        info = inspect_wav(staged_wav)
        known = self.known_samples.get(sample_id)
        if known is not None and info.audio_sha256 != known.audio_sha256:
            raise ClaimDenied("暂存实际音频与制作清单摘要不一致，拒绝核放", code="STAGED_AUDIO_HASH_MISMATCH")

        dst_dir = self.layout.machine_restricted_dir(ap["to_machine_id"])
        released_wav = dst_dir / f"{sample_id}.wav"
        if self.relay is not None:
            transfer = self.relay.carry(
                staged_wav,
                released_wav,
                at=at,
                note="消费签收已办件：交班机核放实际暂存音频到接班人受限空间",
            )
            relay_transfer_id = transfer.transfer_id
        else:
            self.store.move(staged_wav, released_wav)
            relay_transfer_id = "-"

        # 暂存侧车随原件离开暂存区而失效；批准/签收/回执留档。
        staging_sidecar = self.layout.staging_dir / f"{sample_id}.staging.json"
        if staging_sidecar.exists():
            staging_sidecar.unlink()

        return self._write_ownership_and_receipt(
            ap=ap,
            sp=signing.payload,
            signing=signing,
            source_wav=staged_wav,
            released_wav=released_wav,
            at=at,
            relay_transfer_id=relay_transfer_id,
            mode="sign-then-staging-claim",
            chain_event={
                "event": "claimed-from-library-staging",
                "owner_id": ap["to_receiver_id"],
                "custodian_machine_id": ap["to_machine_id"],
                "at": iso(at),
                "ref": "one-compliant-claim",
            },
        )

    def submit_local_transfer(
        self, signing: SignedMessage, *, at: Optional[datetime] = None
    ) -> ClaimReceipt:
        """方式 A：把一份本地可续用的受限样件直接转交认可接班人。

        不经过馆内暂存领取：实际 WAV 从阅稿输出位经受托设备直达
        接班点受限空间，旧位原件在运输后即不存在，归属侧车同样由
        交班机签发；同一批准同样只能消费一次。
        """

        at = at or self.timeline.now()
        _approval, ap = self._verify_signing(signing, at)
        duplicate = self._consume_or_duplicate(ap, signing)
        if duplicate is not None:
            return duplicate

        sample_id = ap["sample_id"]
        known = self.known_samples.get(sample_id)
        source_wav = known.audio_path if known is not None else self.layout.production_dir / f"{sample_id}.wav"
        if not source_wav.exists():
            raise ClaimDenied("本地转交的源样件不存在", code="LOCAL_SOURCE_AUDIO_MISSING")

        dst_dir = self.layout.machine_restricted_dir(ap["to_machine_id"])
        released_wav = dst_dir / f"{sample_id}.wav"
        if self.relay is not None:
            transfer = self.relay.carry(
                source_wav,
                released_wav,
                at=at,
                note="已批准交班：直接转交本地可续用的受限样件",
            )
            relay_transfer_id = transfer.transfer_id
        else:
            self.store.move(source_wav, released_wav)
            relay_transfer_id = "-"

        return self._write_ownership_and_receipt(
            ap=ap,
            sp=signing.payload,
            signing=signing,
            source_wav=source_wav,
            released_wav=released_wav,
            at=at,
            relay_transfer_id=relay_transfer_id,
            mode="local-restricted-transfer",
            chain_event={
                "event": "transferred-locally-restricted",
                "owner_id": ap["to_receiver_id"],
                "custodian_machine_id": ap["to_machine_id"],
                "at": iso(at),
                "ref": "local-continuable-sample",
            },
        )

    # ------------------------------------------------------------- 重开核验

    def _ownership_path_for(self, sample_id: str, machine_id: str) -> Optional[Path]:
        direct = self.layout.machine_restricted_dir(machine_id) / f"{sample_id}.ownership.json"
        if direct.exists():
            return direct
        matches = list(self.layout.root.glob(f"rooms/*/*/restricted/{sample_id}.ownership.json"))
        return matches[0] if matches else None

    def reopen_sample(
        self,
        *,
        sample_id: str,
        requester_id: str,
        machine_id: str,
        at: Optional[datetime] = None,
    ) -> ReopenResult:
        at = at or self.timeline.now()
        wav_path = self.layout.machine_restricted_dir(machine_id) / f"{sample_id}.wav"
        ownership_path = wav_path.with_name(wav_path.stem + ".ownership.json")
        if not wav_path.exists():
            matches = list(self.layout.root.glob(f"rooms/*/*/restricted/{sample_id}.wav"))
            if matches:
                wav_path = matches[0]
                ownership_path = wav_path.with_name(wav_path.stem + ".ownership.json")
            elif ownership_path.exists():
                # WAV 已被清除但销毁墓碑侧车还在：给出明确的销毁判定。
                ownership = self.store.read_wire(ownership_path)
                op = ownership.payload
                if op.get("destroyed"):
                    raise ReopenDenied(
                        f"样件 {sample_id} 已按销毁命令 {op.get('destroy_command_id')} 清除",
                        code="SAMPLE_DESTROYED",
                    )
                expires_at = parse_iso(op["expires_at"]) if op.get("expires_at") else None
                if expires_at and at > expires_at:
                    raise ReopenDenied(
                        f"样件 {sample_id} 已过可用期 {op['expires_at']}",
                        code="SAMPLE_EXPIRED",
                    )
                raise ReopenDenied(
                    f"样件 {sample_id} 的实际音频已不在 {machine_id}，侧车无法兑现声音",
                    code="AUDIO_FILE_MISSING",
                )
            else:
                raise ReopenDenied(
                    f"接收端 {machine_id} 上没有样件 {sample_id} 的实际音频文件",
                    code="REOPEN_NO_LOCAL_SAMPLE",
                )

        verification = self.verifier.verify_ownership_file(
            wav_path,
            now=at,
            expected_owner=requester_id,
            expected_machine=machine_id,
        )
        if not verification.ok:
            raise ReopenDenied(verification.summary, code=verification.code, details=verification.details)

        ownership = self.store.read_wire(wav_path.with_name(wav_path.stem + ".ownership.json"))
        segment_id = ownership.payload.get("segment_id", "")
        segment_text = ""
        production_sidecar = self.layout.production_dir / f"{sample_id}.production.json"
        if production_sidecar.exists():
            try:
                manifest = self.store.read_wire(production_sidecar)
                segment_text = manifest.payload.get("segment_text", "")
            except Exception:  # noqa: BLE001
                segment_text = ""
        if not segment_text and segment_id in SEGMENTS:
            segment_text = SEGMENTS[segment_id].text

        info = inspect_wav(wav_path)
        return ReopenResult(
            sample_id=sample_id,
            wav_path=wav_path,
            verification=verification,
            segment_text=segment_text,
            duration_seconds=info.duration_seconds,
            reopened_at=at,
        )

    def station_reopen_staging(self, sample_id: str, *, at: Optional[datetime] = None) -> ReopenResult:
        """交班机尝试从自己的暂存空间重开（接领后原件已核放离开）。"""

        at = at or self.timeline.now()
        staging_wav = self.layout.staging_dir / f"{sample_id}.wav"
        if not staging_wav.exists():
            raise ReopenDenied(
                f"交班机暂存目录中 {sample_id} 的实际音频已在合规接领时核放/清除，"
                "交班机不能凭已消费单据再次重开或补发",
                code="NO_STAGED_AUDIO_AFTER_CLAIM",
            )
        return self.reopen_sample(
            sample_id=sample_id,
            requester_id=self.station_id,
            machine_id=self.station_id,
            at=at,
        )

    # ------------------------------------------------------------- 隔离扫描

    def _classify_unauthorized(self, wav_path: Path, audio_sha: str) -> tuple[str, str]:
        sidecars = list(wav_path.parent.glob(wav_path.stem + "*.json"))
        scope_payload: Optional[dict[str, Any]] = None
        for sidecar in sidecars:
            try:
                data = self.store.read_json(sidecar)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(data, dict):
                payload = data.get("payload", data)
                if isinstance(payload, dict):
                    scope_payload = payload
                    break
        if scope_payload is not None:
            scope = scope_payload.get("scope")
            segment_id = scope_payload.get("segment_id")
            if scope != "single-segment-only" or segment_id == "GAO-2026-014#full-text":
                return (
                    "FULL_TEXT_NOT_TRANSFERABLE_SAMPLE",
                    "该音频声称承载整份可阅全文/超出订明小段范围；"
                    "原来可阅的全文只能走阅读/钉住会话，不能代作可转交流转样件",
                )
        known_hashes = {item.audio_sha256 for item in self.known_samples.values()}
        if audio_sha in known_hashes:
            return (
                "UNAUTHORIZED_DUPLICATE_COPY",
                "该 WAV 与已授权样声音节摘要相同，但位于无有效归属链的位置，"
                "属于换人后/重复导出产生的未授权副本",
            )
        return (
            "UNREGISTERED_UNAUTHORIZED_COPY",
            "该 WAV 没有交班机可验签的归属侧车，不能作为有权样件存在",
        )

    def quarantine_scan(self, *, at: Optional[datetime] = None) -> list[QuarantineItem]:
        at = at or self.timeline.now()
        authorized: set[Path] = set()
        for wav_path in self.layout.root.glob("rooms/*/*/restricted/*.wav"):
            verdict = self.verifier.verify_ownership_file(wav_path, now=at)
            if verdict.ok:
                authorized.add(wav_path.resolve())

        items: list[QuarantineItem] = []
        for wav_path in self.store.iter_wav():
            resolved = wav_path.resolve()
            if self.layout.quarantine_dir.resolve() in resolved.parents:
                continue
            if resolved in authorized:
                continue

            audio_sha = self.store.sha256_file(wav_path)
            code, summary = self._classify_unauthorized(wav_path, audio_sha)

            self._quar_seq += 1
            quarantine_id = f"QUAR-{self._quar_seq:03d}"
            target_dir = self.layout.quarantine_dir / quarantine_id
            target_dir.mkdir(parents=True, exist_ok=True)
            try:
                from os import chmod

                chmod(target_dir, 0o700)
            except OSError:
                pass

            moved_files: list[str] = []
            target_wav = target_dir / wav_path.name
            self.store.move(wav_path, target_wav)
            moved_files.append(str(target_wav))
            for sidecar in wav_path.parent.glob(wav_path.stem + "*.json"):
                target_sidecar = target_dir / sidecar.name
                self.store.move(sidecar, target_sidecar)
                moved_files.append(str(target_sidecar))

            record_payload = {
                "message_type": "quarantine-record",
                "quarantine_id": quarantine_id,
                "station_id": self.station_id,
                "reason_code": code,
                "reason_summary": summary,
                "source_path": str(wav_path),
                "moved_files": moved_files,
                "audio_sha256": audio_sha,
                "moved_at": iso(at),
                "enforcement": "isolated-restricted-quarantine-no-release",
            }
            record = self.authority.sign(record_payload)
            self.store.write_signed_wire(target_dir / "quarantine-record.json", record)

            item = QuarantineItem(
                quarantine_id=quarantine_id,
                source_path=wav_path,
                quarantined_path=target_wav,
                reason_code=code,
                reason_summary=summary,
                audio_sha256=audio_sha,
                moved_at=at,
                record_message=record,
            )
            self.quarantine_items.append(item)
            items.append(item)
        return items

    # ------------------------------------------------------------- 迟到命令

    def receive_command(
        self,
        command: SignedMessage,
        *,
        at: Optional[datetime] = None,
        facts: object = None,
    ) -> CommandApplication:
        at = at or self.timeline.now()
        if not self.approver_authority.verify(command):
            raise CommandRejected("缩短/销毁命令的批准人签名无效", code="BAD_COMMAND_SIGNATURE")
        p = command.payload
        kind = p.get("command_kind")
        if p.get("message_type") not in ("limit-shortening-command", "destruction-order") or not kind:
            raise CommandRejected("未知治理命令类型", code="BAD_COMMAND_TYPE")

        command_ref = p.get("command_id") or p.get("order_id")

        if facts is not None:
            from .governance import verify_fact_binding

            mismatch = verify_fact_binding(p, facts)
            if mismatch is not None:
                raise CommandRejected(
                    "迟到命令关联的实显版与交付账不一致，拒绝受理",
                    code=mismatch,
                )

        handover_id = p.get("handover_id")
        if handover_id not in self.governance:
            raise CommandRejected(
                f"命令 {command_ref} 关联的交班 {handover_id} 不在交班机记录中",
                code="COMMAND_HANDOVER_UNKNOWN",
            )
        seq = int(p.get("sequence", 0))
        last_seq = self.command_seq_by_handover.get(handover_id, 1)
        if seq <= last_seq:
            raise CommandRejected(
                f"命令序号 {seq} 不大于已受理序号 {last_seq}，拒绝重放/乱序",
                code="COMMAND_SEQUENCE_REPLAY",
            )

        self.command_seq_by_handover[handover_id] = seq
        self.commands[command_ref] = command
        self.store.write_signed_wire(
            self.layout.commands_dir / f"{command_ref}.json", command
        )
        gov = self.governance[handover_id]
        gov["commands"].append(command_ref)
        if kind == "shorten-validity":
            new_expires = p["new_expires_at"]
            if parse_iso(new_expires) >= parse_iso(gov["limit_expires_at"]):
                raise CommandRejected("缩短命令的新时限必须早于当前可用期", code="SHORTEN_NOT_EARLIER")
            gov["limit_expires_at"] = new_expires
            detail = (
                f"交班机治理记录已把 {p['sample_id']} 的时限缩短到 {new_expires}；"
                "但接班人本机实际归属侧车尚未收到/应用该命令前，文件可用期仍以侧车为准"
            )
        else:
            gov["destroyed"] = True
            detail = (
                f"交班机治理记录已登记销毁 {p['sample_id']}（{p['order_id']}）；"
                "暂存原件已在接领时核放离开，交班机侧无件可删/可重开"
            )

        return CommandApplication(
            command_id=command_ref,
            kind=kind,
            accepted_at=at,
            applied_to_station_record=True,
            owner_file_updated=False,
            detail=detail,
        )

    def apply_command_to_owner_file(
        self,
        command: SignedMessage,
        *,
        at: Optional[datetime] = None,
    ) -> CommandApplication:
        """把已受理命令实际下发并应用到持有人机器上的样件文件。

        这是“限制对实际文件生效”的分界点：缩短 → 重签归属侧车的
        ``expires_at``；销毁 → 零覆写删除 WAV 并留下销毁墓碑侧车。
        """

        at = at or self.timeline.now()
        p = command.payload
        sample_id = p["sample_id"]
        wav_matches = list(self.layout.root.glob(f"rooms/*/*/restricted/{sample_id}.wav"))
        if not wav_matches:
            raise CommandRejected(
                f"持有人受限空间中找不到 {sample_id} 的实际音频，无法应用命令",
                code="OWNER_AUDIO_NOT_FOUND",
            )
        wav_path = wav_matches[0]
        ownership_path = wav_path.with_name(wav_path.stem + ".ownership.json")
        ownership = self.store.read_wire(ownership_path)
        if not self.authority.verify(ownership):
            raise CommandRejected("归属侧车签名无效，拒绝在其上应用命令", code="BAD_OWNERSHIP_SIDECAR")
        op = dict(ownership.payload)

        if p.get("command_kind") == "shorten-validity":
            op["expires_at"] = p["new_expires_at"]
            op["limit_command_seq"] = int(p["sequence"])
            op.setdefault("applied_commands", []).append(
                {"command_id": p["command_id"], "kind": p["command_kind"], "applied_at": iso(at)}
            )
            op.setdefault("chain", []).append(
                {
                    "event": "validity-shortened-by-late-command",
                    "command_id": p["command_id"],
                    "at": iso(at),
                    "new_expires_at": p["new_expires_at"],
                }
            )
            new_message = self.authority.sign(op)
            self.store.write_signed_wire(ownership_path, new_message)
            return CommandApplication(
                command_id=p["command_id"],
                kind=p["command_kind"],
                accepted_at=at,
                applied_to_station_record=True,
                owner_file_updated=True,
                detail=f"已把实际归属侧车可用期改写为 {p['new_expires_at']}，限制此刻对该文件生效",
            )

        # destroy-sample
        self._wipe_seq += 1
        wipe_id = f"WIPE-{self._wipe_seq:03d}"
        sha_before, size = self.store.secure_wipe(wav_path)
        wipe = WipeRecord(
            wipe_id=wipe_id,
            path=wav_path,
            sha256_before=sha_before,
            size_bytes=size,
            reason=f"执行迟到销毁命令 {p['order_id']}：{p.get('reason', '')}",
            wiped_at=at,
        )
        self.wipes.append(wipe)
        self.store.write_json(
            self.layout.wipes_dir / f"{wipe_id}.json",
            {
                "message_type": "secure-wipe-record",
                "wipe_id": wipe.wipe_id,
                "path": str(wipe.path),
                "sha256_before": wipe.sha256_before,
                "size_bytes": wipe.size_bytes,
                "reason": wipe.reason,
                "wiped_at": iso(wipe.wiped_at),
            },
        )
        op["destroyed"] = True
        op["destroy_command_id"] = p["order_id"]
        op["destroyed_at"] = iso(at)
        op.setdefault("applied_commands", []).append(
            {"command_id": p["order_id"], "kind": p["command_kind"], "applied_at": iso(at)}
        )
        op.setdefault("chain", []).append(
            {"event": "destroyed-by-late-order", "command_id": p["order_id"], "at": iso(at), "wipe_id": wipe_id}
        )
        tombstone = self.authority.sign(op)
        self.store.write_signed_wire(ownership_path, tombstone)
        return CommandApplication(
            command_id=p["order_id"],
            kind=p["command_kind"],
            accepted_at=at,
            applied_to_station_record=True,
            owner_file_updated=True,
            detail=f"已按销毁命令零覆写清除实际 WAV（{wipe_id}），并留下销毁墓碑侧车",
        )
