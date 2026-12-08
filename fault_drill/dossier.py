"""工单材料（Dossier）的构建与来路核验。

材料把四件事绑成一个可签名、可复核的整体：
1. 当班真实代次（最近显示回条钉住的 state_generation）；
2. 是否实际显示（actual_display_occurred）；
3. 允许转出的有限诊断（transferable_diagnostics）；
4. 每条原证的类型与摘要（evidence_entries，含 occurred 区分已显示/未显示）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from draft_drill.security import LocalHmacAuthority, SignedMessage
from .catalog import PUBLIC_NOTICE_DIAGNOSTICS, get_diagnostic
from .errors import DossierVerificationFailed
from .model import DossierSpec, Evidence, FaultTicket


def _evidence_entry(evidence: Evidence) -> dict[str, Any]:
    return {
        "evidence_type": evidence.evidence_type,
        "evidence_id": evidence.evidence_id,
        "source": evidence.source,
        "occurred": evidence.occurred,
        "digest": evidence.digest,
        "state_generation": getattr(evidence, "state_generation", None),
    }


class DossierBuilder:
    def __init__(self, authority: LocalHmacAuthority) -> None:
        self.authority = authority

    def build(
        self,
        ticket: FaultTicket,
        transferable_diagnostics: frozenset[str],
        shift_tag: str,
    ) -> tuple[DossierSpec, SignedMessage]:
        # 转出诊断必须落在登记的调查范围内，且只能引用目录中真实存在的诊断。
        out_of_scope = transferable_diagnostics - ticket.investigation_scope
        if out_of_scope:
            raise DossierVerificationFailed(
                f"允许转出的诊断超出工单调查范围：{sorted(out_of_scope)}"
            )
        for diagnostic_id in transferable_diagnostics:
            get_diagnostic(diagnostic_id)

        spec = DossierSpec(
            ticket_id=ticket.ticket_id,
            order_id=ticket.order_id,
            manuscript_no=ticket.manuscript_no,
            actual_display_occurred=ticket.actual_display_occurred,
            current_generation=ticket.current_generation(),
            transferable_diagnostics=tuple(sorted(transferable_diagnostics)),
            investigation_scope=tuple(sorted(ticket.investigation_scope)),
            evidence_entries=tuple(_evidence_entry(e) for e in ticket.evidence),
            accepted=ticket.accepted,
            sealed=ticket.sealed,
            shift_tag=shift_tag,
        )
        message = self.authority.sign(
            {
                "message_type": "fault-dossier",
                "dossier_digest": spec.digest,
                "ticket_id": spec.ticket_id,
                "shift_tag": shift_tag,
            }
        )
        return spec, message


class DossierVerifier:
    def __init__(self, authority: LocalHmacAuthority) -> None:
        self.authority = authority

    def verify(
        self,
        spec: DossierSpec,
        signature: SignedMessage,
        ticket: FaultTicket,
    ) -> None:
        if not self.authority.verify(signature):
            raise DossierVerificationFailed("工单材料签名无效")
        if signature.payload.get("dossier_digest") != spec.digest:
            raise DossierVerificationFailed("材料摘要与签名绑定不一致")

        # 与工单现地事实逐项对账。
        if spec.actual_display_occurred != ticket.actual_display_occurred:
            raise DossierVerificationFailed("“是否实际显示”与工单证据不符")
        if spec.current_generation != ticket.current_generation():
            raise DossierVerificationFailed("当班真实代次与工单最近显示回条不符")
        if frozenset(spec.investigation_scope) != ticket.investigation_scope:
            raise DossierVerificationFailed("调查范围与工单登记不一致")

        expected_entries = {_evidence_entry(e)["evidence_id"]: _evidence_entry(e)
                            for e in ticket.evidence}
        if len(spec.evidence_entries) != len(expected_entries):
            raise DossierVerificationFailed("原证条目数量与工单不一致")
        for entry in spec.evidence_entries:
            expected = expected_entries.get(entry["evidence_id"])
            if expected is None or entry != expected:
                raise DossierVerificationFailed(
                    f"原证 {entry.get('evidence_id')} 的类型/摘要/occurred 与工单不一致"
                )

        # 允许转出的诊断必须在调查范围内；对外告示白名单之外的专人诊断不得混入。
        if not frozenset(spec.transferable_diagnostics) <= ticket.investigation_scope:
            raise DossierVerificationFailed("转出诊断超出调查范围")

    def verify_public_only(
        self, spec: DossierSpec, public_diagnostic_ids: tuple[str, ...]
    ) -> None:
        leaked = [d for d in public_diagnostic_ids if d not in PUBLIC_NOTICE_DIAGNOSTICS]
        if leaked:
            raise DossierVerificationFailed(
                f"对外告示混入只准维护员查看的诊断：{leaked}"
            )
