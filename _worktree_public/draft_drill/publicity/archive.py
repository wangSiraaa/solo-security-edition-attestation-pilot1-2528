"""固定馆端：室内登记、实际交付账、公示账与对外凭据签发。

职责边界：

- ``indoor_registry``  室内借阅登记（姓名/诊断/未展出页/班次），私密，不出馆；
- ``delivery_ledger``  实际交付账，记住真正交付过哪些页和版本；
- ``notice_ledger``    公示账，只记录公示办公室立档、有公示效力的事件；
- 对外凭据（预发样章凭据）只用公示账里的公开字段签名，**私钥只在这里**。

实际交付不会自动产生对外可核内容；必须先走公示立档。
"""

from __future__ import annotations

from ..clock import Clock
from .crypto import Ed25519KeyPair, Signer
from .model import (
    ActualDelivery,
    NOTICE_ACTIVE,
    NOTICE_CORRECTED,
    PublicNotice,
    ReadingRegistration,
    SampleChapter,
    SignedEnvelope,
)

ARCHIVE_KEY_ID = "archive-publicity-ed25519-2026"


class PublicityError(Exception):
    """公示流程上的可预期错误。"""


class ArchiveOffice:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self._signer: Signer | None = None
        self.public_key_pem: str | None = None
        self.signing_key_id: str | None = None

        # 室内：私密登记与实际交付（两本账分开）
        self.indoor_registry: list[ReadingRegistration] = []
        self.delivery_ledger: list[ActualDelivery] = []
        # 对外：公示账（只有这里的条目能产出可核凭据）
        self.notice_ledger: dict[str, PublicNotice] = {}
        self.samples: dict[str, SampleChapter] = {}
        self._registration_seq = 0
        self._delivery_seq = 0
        self._attestation_seq = 0

    # ── 密钥启用（私钥不出本对象） ───────────────────────────────
    def enable_signing_key(self, pair: Ed25519KeyPair | None = None) -> Ed25519KeyPair:
        pair = pair or Ed25519KeyPair.generate(ARCHIVE_KEY_ID)
        self._signer = Signer(pair)
        self.public_key_pem = pair.public_pem
        self.signing_key_id = pair.key_id
        return pair

    def _require_signer(self) -> Signer:
        if self._signer is None:
            raise PublicityError("馆端尚未启用公示签名密钥")
        return self._signer

    # ── 样章入库 ─────────────────────────────────────────────────
    def stock_sample(self, sample: SampleChapter) -> None:
        self.samples[sample.sample_id] = sample

    # ── 室内：登记一次实际借阅/交付（私密，留在原岗位） ─────────
    def register_indoor_reading(
        self,
        *,
        reader_name: str,
        diagnosis: str,
        viewed_pages: tuple[str, ...],
        unshown_pages: tuple[str, ...],
        shift: str,
        delivery: ActualDelivery,
    ) -> ReadingRegistration:
        self._registration_seq += 1
        registration = ReadingRegistration(
            registration_id=f"REG-{self._registration_seq:03d}",
            reader_name=reader_name,
            diagnosis=diagnosis,
            viewed_pages=tuple(viewed_pages),
            unshown_pages=tuple(unshown_pages),
            shift=shift,
            delivery_id=delivery.delivery_id,
            tick=self.clock.now(),
        )
        self.indoor_registry.append(registration)
        return registration

    def record_delivery(
        self,
        *,
        manuscript_no: str,
        version: str,
        content_sha256: str,
        delivered_pages: tuple[str, ...],
    ) -> ActualDelivery:
        self._delivery_seq += 1
        record = ActualDelivery(
            delivery_id=f"ADV-{self._delivery_seq:03d}",
            manuscript_no=manuscript_no,
            version=version,
            content_sha256=content_sha256,
            delivered_pages=tuple(delivered_pages),
            tick=self.clock.now(),
        )
        self.delivery_ledger.append(record)
        return record

    def deliveries_for(self, manuscript_no: str) -> list[ActualDelivery]:
        return [d for d in self.delivery_ledger if d.manuscript_no == manuscript_no]

    # ── 公示办公室立档：唯一有公示效力的入口 ─────────────────────
    def publish_notice(
        self,
        *,
        sample: SampleChapter,
        hall_id: str,
        board_no: str,
        valid_from: int,
        valid_to: int,
    ) -> PublicNotice:
        if sample.sample_id not in self.samples:
            raise PublicityError(f"样章 {sample.sample_id} 未入库，不能立公示档")
        notice_no = f"GS-{len(self.notice_ledger) + 1:04d}"
        notice = PublicNotice(
            notice_no=notice_no,
            sample_id=sample.sample_id,
            manuscript_no=sample.manuscript_no,
            version=sample.version,
            title=sample.title,
            sample_sha256=sample.sample_sha256,
            public_pages=tuple(sample.pages),
            hall_id=hall_id,
            board_no=board_no,
            published_tick=self.clock.now(),
            valid_from=valid_from,
            valid_to=valid_to,
        )
        self.notice_ledger[notice_no] = notice
        return notice

    def correct_notice(
        self,
        *,
        old_notice_no: str,
        new_sample: SampleChapter,
        hall_id: str,
        board_no: str,
        valid_from: int,
        valid_to: int,
    ) -> tuple[PublicNotice, PublicNotice]:
        """订正生效：旧公示号转为“历史可查”，另立更正后的新公示号。"""

        old = self.notice_ledger.get(old_notice_no)
        if old is None:
            raise PublicityError(f"未知公示号 {old_notice_no}，无从订正")
        new = self.publish_notice(
            sample=new_sample,
            hall_id=hall_id,
            board_no=board_no,
            valid_from=valid_from,
            valid_to=valid_to,
        )
        # 旧号冻结为历史：保留可查义务，但状态标明已更正。
        frozen = PublicNotice(
            notice_no=old.notice_no,
            sample_id=old.sample_id,
            manuscript_no=old.manuscript_no,
            version=old.version,
            title=old.title,
            sample_sha256=old.sample_sha256,
            public_pages=old.public_pages,
            hall_id=old.hall_id,
            board_no=old.board_no,
            published_tick=old.published_tick,
            valid_from=old.valid_from,
            valid_to=old.valid_to,
            status=NOTICE_CORRECTED,
            superseded_by=new.notice_no,
        )
        self.notice_ledger[old.notice_no] = frozen
        return frozen, new

    def get_notice(self, notice_no: str) -> PublicNotice | None:
        return self.notice_ledger.get(notice_no)

    # ── 对外凭据：只含公示事实，绝不含室内登记字段 ───────────────
    def _sign_envelope(self, payload: dict) -> SignedEnvelope:
        signer = self._require_signer()
        # 被签载荷只含公示事实；签名密钥标识放在信封层，不参与签名。
        return SignedEnvelope(
            payload=payload,
            signature=signer.sign(payload),
            key_id=self.signing_key_id or "",
        )

    def preissue_credential(self, notice: PublicNotice) -> SignedEnvelope:
        """预发对外可核凭据：可离线携带，不含任何阅览人资料。"""

        if notice.notice_no not in self.notice_ledger:
            raise PublicityError(f"公示号 {notice.notice_no} 未在公示账立档，不能预发凭据")
        self._attestation_seq += 1
        payload = {
            "credential_type": "preissued-public-sample-credential",
            "credential_id": f"PAC-{self._attestation_seq:03d}",
            "notice_no": notice.notice_no,
            "sample_id": notice.sample_id,
            "manuscript_no": notice.manuscript_no,
            "version": notice.version,
            "title": notice.title,
            "sample_sha256": notice.sample_sha256,
            "public_pages": list(notice.public_pages),
            "hall_id": notice.hall_id,
            "board_no": notice.board_no,
            "valid_from": notice.valid_from,
            "valid_to": notice.valid_to,
            "issued_tick": self.clock.now(),
        }
        return self._sign_envelope(payload)

    def issue_realtime_attestation(
        self, notice: PublicNotice, request_nonce: str
    ) -> SignedEnvelope:
        """按公示项目实时给证（供独立核验窗调用）。"""

        if notice.notice_no not in self.notice_ledger:
            raise PublicityError(f"公示号 {notice.notice_no} 未立档，不能实时给证")
        self._attestation_seq += 1
        payload = {
            "credential_type": "realtime-public-attestation",
            "credential_id": f"RTA-{self._attestation_seq:03d}",
            "request_nonce": request_nonce,
            "notice_no": notice.notice_no,
            "sample_id": notice.sample_id,
            "manuscript_no": notice.manuscript_no,
            "version": notice.version,
            "title": notice.title,
            "sample_sha256": notice.sample_sha256,
            "public_pages": list(notice.public_pages),
            "hall_id": notice.hall_id,
            "board_no": notice.board_no,
            "valid_from": notice.valid_from,
            "valid_to": notice.valid_to,
            "issued_tick": self.clock.now(),
        }
        return self._sign_envelope(payload)

    def assert_no_private_leak(self, envelope: SignedEnvelope) -> None:
        """自检：对外载荷里不得出现室内登记的任何私密字段。"""

        forbidden = {
            "reader_name",
            "diagnosis",
            "unshown_pages",
            "shift",
            "registration_id",
        }
        leaked = forbidden.intersection(envelope.payload.keys())
        if leaked:
            raise PublicityError(f"对外凭据混入室内私密字段：{sorted(leaked)}")
