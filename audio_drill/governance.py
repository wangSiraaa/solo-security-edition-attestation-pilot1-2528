"""交班治理单据的签发与“关联至实显版”的绑定校验。

所有后续事实——批准转交、午夜缩短时限、销毁命令——都在载荷里携带
交付账实显记录的绑定字段；交班机接收时逐项比对还原出的
``RegisteredShow``，防止把后续决定挂到一个被换过的版本或全文上。
"""

from __future__ import annotations

import secrets
from datetime import datetime
from typing import Optional

from draft_drill.security import LocalHmacAuthority, SignedMessage

from .facts import RegisteredShow
from .model import SampleArtifact, Persona
from .timeline import iso


def verify_fact_binding(payload: dict, facts: RegisteredShow) -> Optional[str]:
    """返回 None 表示绑定一致；否则返回稳定错误码。"""

    expected = {
        "source_delivery_id": facts.delivery_id,
        "manuscript_no": facts.manuscript_no,
        "displayed_version": facts.displayed_version,
        "state_generation": facts.state_generation,
        "combination_id": facts.combination_id,
    }
    for field_name, expected_value in expected.items():
        if payload.get(field_name) != expected_value:
            return "DISPLAY_VERSION_BINDING_MISMATCH"
    return None


def issue_handover_approval(
    approver: Persona,
    approver_authority: LocalHmacAuthority,
    *,
    artifact: SampleArtifact,
    successor: Persona,
    station_id: str,
    mode: str,
    issued_at: datetime,
    expires_at: datetime,
    conditions: tuple[str, ...],
    approval_id: str = "HOA-20261207-001",
    handover_id: str = "HO-20261207-001",
    sequence: int = 1,
) -> SignedMessage:
    payload = {
        "message_type": "handover-approval",
        "approval_id": approval_id,
        "handover_id": handover_id,
        "sequence": sequence,
        "approver_id": approver.persona_id,
        "station_id": station_id,
        "pickup_mode": mode,  # sign-then-staging-claim / local-restricted-transfer
        "pickup_conditions": list(conditions),
        "sample_id": artifact.sample_id,
        "segment_id": artifact.segment.segment_id,
        "scope": "single-segment-only",
        "from_owner_id": artifact.initial_owner_id,
        "to_receiver_id": successor.persona_id,
        "to_machine_id": successor.machine_id,
        "issued_at": iso(issued_at),
        "valid_from": iso(issued_at),
        "expires_at": iso(expires_at),
        "reason": "晚班已批准交班：认可接班人暂留该段合成样声至明早",
        "source_delivery_id": artifact.source_delivery_id,
        "source_order_id": artifact.source_order_id,
        "manuscript_no": artifact.manuscript_no,
        "displayed_version": artifact.displayed_version,
        "content_sha256": artifact.content_sha256,
        "state_generation": artifact.state_generation,
        "verification_id": artifact.verification_id,
        "combination_id": artifact.combination_id,
        "approved_components": list(artifact.approved_coordinates),
    }
    return approver_authority.sign(payload)


def sign_handover(
    receiver: Persona,
    receiver_authority: LocalHmacAuthority,
    approval: SignedMessage,
    *,
    signed_at: datetime,
    signing_id: str = "HGS-20261207-001",
    nonce: Optional[str] = None,
) -> SignedMessage:
    ap = approval.payload
    payload = {
        "message_type": "handover-signing",
        "signing_id": signing_id,
        "nonce": nonce or f"SIGN-NONCE-{secrets.token_hex(4).upper()}",
        "approval_id": ap["approval_id"],
        "handover_id": ap["handover_id"],
        "sample_id": ap["sample_id"],
        "segment_id": ap["segment_id"],
        "receiver_id": receiver.persona_id,
        "receiver_machine_id": receiver.machine_id,
        "signed_at": iso(signed_at),
        "statement": (
            "我已核对稿号、实显版号、段号与实际样声摘要，"
            "在有效的领用条件下签收这份有归属和可用期的受限样件。"
        ),
    }
    return receiver_authority.sign(payload)


def issue_limit_shortening(
    approver_authority: LocalHmacAuthority,
    *,
    command_id: str,
    sequence: int,
    handover_id: str,
    sample_id: str,
    facts: RegisteredShow,
    new_expires_at: datetime,
    issued_at: datetime,
    reason: str,
) -> SignedMessage:
    payload = {
        "message_type": "limit-shortening-command",
        "command_id": command_id,
        "command_kind": "shorten-validity",
        "sequence": sequence,
        "handover_id": handover_id,
        "sample_id": sample_id,
        "new_expires_at": iso(new_expires_at),
        "issued_at": iso(issued_at),
        "reason": reason,
        "source_delivery_id": facts.delivery_id,
        "manuscript_no": facts.manuscript_no,
        "displayed_version": facts.displayed_version,
        "state_generation": facts.state_generation,
        "combination_id": facts.combination_id,
    }
    return approver_authority.sign(payload)


def issue_destruction_order(
    approver_authority: LocalHmacAuthority,
    *,
    order_id: str,
    sequence: int,
    handover_id: str,
    sample_id: str,
    facts: RegisteredShow,
    issued_at: datetime,
    reason: str,
    scope: str = "all-authorized-copies",
) -> SignedMessage:
    payload = {
        "message_type": "destruction-order",
        "order_id": order_id,
        "command_kind": "destroy-sample",
        "sequence": sequence,
        "handover_id": handover_id,
        "sample_id": sample_id,
        "scope": scope,
        "issued_at": iso(issued_at),
        "reason": reason,
        "source_delivery_id": facts.delivery_id,
        "manuscript_no": facts.manuscript_no,
        "displayed_version": facts.displayed_version,
        "state_generation": facts.state_generation,
        "combination_id": facts.combination_id,
    }
    return approver_authority.sign(payload)
