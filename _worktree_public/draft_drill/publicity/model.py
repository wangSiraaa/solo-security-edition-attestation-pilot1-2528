"""公示核验子系统的数据类型。

设计红线（对应演练规则）：

1. ``ReadingRegistration``（室内登记）含阅稿人姓名、具体诊断、未展出的页、
   查看班次——这些字段**只存在于固定馆端**，永远不会进入任何签名对外载荷；
2. 对外载荷（``PublicNoticePayload`` / ``VisitorCredentialPayload``）只含
   公示编号、样章摘要、版本、页范围、厅号、有效期等**公示事实**；
3. “实际交付”与“正式公示”分两本账：实际交付不等于公示，只有公示办公室
   立档的公示事件才能产出可供外人查证的凭据。
"""

from __future__ import annotations

import base64
import copy
from dataclasses import dataclass, field
from typing import Any, Optional

from ..security import sha256_hex

# ── 展牌生命周期状态 ──────────────────────────────────────────────
BOARD_ACTIVE = "active"              # 现场启用的正常公示展牌
BOARD_WITHDRAWN = "withdrawn"        # 撤下且未换新版：旧号只可查历史
BOARD_INTERNAL_ONLY = "internal"     # 改成未公示的合法馆内显示，无对外确认

# ── 公示项目状态 ──────────────────────────────────────────────────
NOTICE_ACTIVE = "active"             # 当前有效
NOTICE_CORRECTED = "corrected"       # 已被更正：历史可查，不得再签成当前

# ── 核验结论码 ────────────────────────────────────────────────────
VERIFIED = "VERIFIED_PUBLIC_OPENING"
SIGNATURE_INVALID = "SIGNATURE_INVALID"
SAMPLE_MISMATCH = "SAMPLE_HASH_MISMATCH"
UNKNOWN_NOTICE = "UNKNOWN_NOTICE_NUMBER"
BOARD_NOT_PUBLIC = "BOARD_HAS_NO_PUBLIC_CONFIRMATION"
NOTICE_HISTORICAL_ONLY = "OLD_NUMBER_HISTORICAL_ONLY"
# 旧号按既有承诺仍可查历史，但任何情况下都不得再签成当前有效
HALL_MISMATCH = "BOARD_HALL_MISMATCH"
WINDOW_UNAVAILABLE = "VERIFICATION_WINDOW_UNAVAILABLE"


@dataclass(frozen=True)
class SampleChapter:
    """公开样章：已经过公示审批、可放进展牌/节目册的页。"""

    sample_id: str
    manuscript_no: str
    version: str
    title: str
    pages: tuple[str, ...]
    sample_text: str

    @property
    def sample_sha256(self) -> str:
        return sha256_hex(self.sample_text)


@dataclass(frozen=True)
class ReadingRegistration:
    """室内借阅登记——私密，留在原岗位，不进入任何对外载荷。"""

    registration_id: str
    reader_name: str
    diagnosis: str
    viewed_pages: tuple[str, ...]
    unshown_pages: tuple[str, ...]
    shift: str
    delivery_id: str
    tick: int


@dataclass(frozen=True)
class ActualDelivery:
    """借稿端记住的“实际交付”：与公示账分开保存。"""

    delivery_id: str
    manuscript_no: str
    version: str
    content_sha256: str
    delivered_pages: tuple[str, ...]
    tick: int


@dataclass(frozen=True)
class PublicNotice:
    """公示办公室立档的公示事件——只有它有公示效力。"""

    notice_no: str
    sample_id: str
    manuscript_no: str
    version: str
    title: str
    sample_sha256: str
    public_pages: tuple[str, ...]
    hall_id: str
    board_no: str
    published_tick: int
    valid_from: int
    valid_to: int
    status: str = NOTICE_ACTIVE
    superseded_by: Optional[str] = None  # 更正后的新公示号


@dataclass(frozen=True)
class Board:
    """展牌：一块正常展牌可被两个合成展厅现场启用（按 hall 区分）。"""

    board_no: str
    hall_id: str
    notice_no: str
    enabled_tick: int
    status: str = BOARD_ACTIVE
    note: str = ""


@dataclass(frozen=True)
class OfflineWindow:
    """场地离线表：该厅在此区间不提供实时给证。"""

    hall_id: str
    from_tick: int
    to_tick: int
    reason: str


@dataclass(frozen=True)
class SignedEnvelope:
    """带真实 Ed25519 签名的对外信封；可整体转成可打印/可携带的 JSON。"""

    payload: dict[str, Any]
    signature: bytes
    key_id: str

    def to_wire(self) -> dict[str, Any]:
        # 深拷贝，确保外部对 wire 的涂改不会回灌到冻结的原始信封
        return {
            "key_id": self.key_id,
            "payload": copy.deepcopy(self.payload),
            "signature_b64": base64.b64encode(self.signature).decode("ascii"),
        }

    @classmethod
    def from_wire(cls, wire: dict[str, Any]) -> "SignedEnvelope":
        return cls(
            payload=dict(wire["payload"]),
            signature=base64.b64decode(wire["signature_b64"]),
            key_id=str(wire["key_id"]),
        )


@dataclass(frozen=True)
class VerificationOutcome:
    """门厅核验窗给出的可核结论。"""

    ok: bool
    code: str
    summary: str
    notice_no: str
    hall_id: str
    tick: int
    reasons: tuple[str, ...] = ()
    matched_notice: Optional[PublicNotice] = None
    attestation: Optional[SignedEnvelope] = None  # 实时给证时附带

    def to_wire(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "code": self.code,
            "summary": self.summary,
            "notice_no": self.notice_no,
            "hall_id": self.hall_id,
            "tick": self.tick,
            "reasons": list(self.reasons),
            "attestation": self.attestation.to_wire() if self.attestation else None,
        }
