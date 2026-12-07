"""音频交班演练的核心数据类型与可预期异常。

与 ``draft_drill.model`` 同一风格：所有拒绝都带稳定错误码，
调用方（场景脚本 / 测试 / 交付侧）按错误码判定，而不是匹配文案。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional


class AudioDrillError(Exception):
    """音频样件演练中所有可预期错误的基类。"""

    code = "AUDIO_DRILL_ERROR"

    def __init__(
        self,
        summary: str,
        *,
        code: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        if code:
            self.code = code
        self.summary = summary
        self.details = details or {}
        super().__init__(summary)


class ProductionDenied(AudioDrillError):
    """制作合成样声的权利未开放（许可 / 段范围 / 实显版绑定不满足）。"""


class ClaimDenied(AudioDrillError):
    """交班机接领被拒绝（接收人不符、票已消费、窗口过期、实件不符等）。"""


class ReopenDenied(AudioDrillError):
    """凭实际文件重开样件被拒绝（非归属人 / 过期 / 已销毁 / 文件缺失）。"""


class CommandRejected(AudioDrillError):
    """迟到的缩短 / 销毁命令未通过签名、序号或版本绑定校验。"""


class RelayUnreachable(AudioDrillError):
    """受托设备连不上暂存目录。"""

    code = "TRUSTED_RELAY_UNREACHABLE"


@dataclass(frozen=True)
class Segment:
    segment_id: str
    manuscript_no: str
    index: int
    label: str
    text: str


# 题目指定“一小段”：取实显 v3 正文的第一条许可句。
SEGMENTS: dict[str, Segment] = {
    "GAO-2026-014#seg-01": Segment(
        segment_id="GAO-2026-014#seg-01",
        manuscript_no="GAO-2026-014",
        index=1,
        label="第一段·三校已毕与隔屏开版许可",
        text="一、三校已毕，允许在隔屏阅稿位开版；",
    ),
    "GAO-2026-014#seg-02": Segment(
        segment_id="GAO-2026-014#seg-02",
        manuscript_no="GAO-2026-014",
        index=2,
        label="第二段·批准组合同时度量",
        text="二、字模、渲染器与隔屏附件须按批准组合同时度量；",
    ),
}

FULL_TEXT_SCOPE = "GAO-2026-014#full-text"


@dataclass(frozen=True)
class Persona:
    """演练角色：各自持本地虚构 HMAC 密钥，绑定一台机器。"""

    persona_id: str
    display_name: str
    role: str  # reader / approver / night-successor / outsider / station / relay
    machine_id: str


@dataclass
class SampleArtifact:
    """一份已制作的合成朗读样件：有自己的编号、归属和可用期。"""

    sample_id: str
    segment: Segment
    license_id: str
    source_delivery_id: str
    source_order_id: str
    manuscript_no: str
    displayed_version: str
    content_sha256: str
    state_generation: str
    verification_id: str
    combination_id: str
    approved_coordinates: tuple[str, ...]
    producer: Persona
    audio_path: Path
    audio_sha256: str
    pcm_sha256: str
    frames: int
    duration_seconds: float
    produced_at: datetime
    valid_from: datetime
    expires_at: datetime
    initial_owner_id: str
    initial_custodian_machine_id: str
    manifest_message: Any = None

    @property
    def key(self) -> tuple[str, str]:
        return (self.source_delivery_id, self.segment.segment_id)


@dataclass
class ClaimReceipt:
    claim_id: str
    handover_id: str
    approval_id: str
    signing_id: str
    sample_id: str
    station_id: str
    receiver_id: str
    receiver_machine_id: str
    released_path: Path
    audio_sha256: str
    owner_after: str
    custodian_machine_after: str
    expires_at: datetime
    released_at: datetime
    relay_transfer_id: str
    duplicate: bool = False
    message: Any = None


@dataclass
class QuarantineItem:
    quarantine_id: str
    source_path: Path
    quarantined_path: Path
    reason_code: str
    reason_summary: str
    audio_sha256: str
    moved_at: datetime
    record_message: Any = None


@dataclass
class WipeRecord:
    wipe_id: str
    path: Path
    sha256_before: str
    size_bytes: int
    reason: str
    wiped_at: datetime


@dataclass
class RelayTransfer:
    transfer_id: str
    relay_id: str
    src: Path
    dst: Path
    audio_sha256: str
    size_bytes: int
    at: datetime
    note: str
    receipt_message: Any = None


@dataclass
class FileVerification:
    ok: bool
    code: str
    summary: str
    path: Path
    sample_id: Optional[str] = None
    owner_id: Optional[str] = None
    custodian_machine_id: Optional[str] = None
    expires_at: Optional[datetime] = None
    audio_sha256: Optional[str] = None
    destroyed: bool = False
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class AuditReport:
    at: datetime
    verified: list[FileVerification]
    authoritative_sample_count: int
    openable_until_morning: list[FileVerification]
    quarantine_count: int
    quarantine_codes: list[str]

    @property
    def ok(self) -> bool:
        return all(item.ok for item in self.verified)
