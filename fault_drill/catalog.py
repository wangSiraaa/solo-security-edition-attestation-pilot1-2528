"""受限显示诊断目录、工位能力与对外告示口径。

诊断目录是管理员预先登记的“准许的显示诊断”清单；维护台不能临时发明
目录之外的诊断。每条诊断都标明：
- requires_specialist_access：是否需要专人（合格维护员）访问，接单终端不可执行；
- requires_actual_display：是否只有在“确实发生过显示”的事实上才适用；
- station_capability：执行该诊断所需的工位能力（None 表示普通维护工位即可）；
- public_notice：对外故障告示允许出现的措辞（与维护员专见信息分开）。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Diagnostic:
    diagnostic_id: str
    title: str
    requires_specialist_access: bool
    requires_actual_display: bool
    station_capability: str | None
    public_notice: str
    specialist_note: str


# 工位能力标识（StationRegistry 按同一字符串登记工位能力）。
CAP_OLD_GENERATION_REVIEW = "review-old-generation"

# 诊断目录编号。
DGN_PAGE_SYMPTOM_CHECK = "DGN-PAGE-SYMPTOM-CHECK"
DGN_PINNED_GENERATION_REVIEW = "DGN-PINNED-GENERATION-REVIEW"
DGN_DELIVERY_CHAIN_AUDIT = "DGN-DELIVERY-CHAIN-AUDIT"
DGN_OPEN_FAILURE_TRACE = "DGN-OPEN-FAILURE-TRACE"


DIAGNOSTIC_CATALOG: dict[str, Diagnostic] = {
    DGN_PAGE_SYMPTOM_CHECK: Diagnostic(
        diagnostic_id=DGN_PAGE_SYMPTOM_CHECK,
        title="页面症状与缺页范围核对",
        requires_specialist_access=False,
        requires_actual_display=False,
        station_capability=None,
        public_notice="已受理“页面显示不完整”报修，正在核对缺页范围。",
        specialist_note="对照工单描述与页面边界，确定缺失区段；不含底稿正文。",
    ),
    DGN_PINNED_GENERATION_REVIEW: Diagnostic(
        diagnostic_id=DGN_PINNED_GENERATION_REVIEW,
        title="钉住旧代次重新查看",
        requires_specialist_access=True,
        requires_actual_display=True,
        station_capability=CAP_OLD_GENERATION_REVIEW,
        public_notice="（不对外公开）",
        specialist_note="在能重新查看旧代次的工位，重看已显示会话钉住的核验代次。",
    ),
    DGN_DELIVERY_CHAIN_AUDIT: Diagnostic(
        diagnostic_id=DGN_DELIVERY_CHAIN_AUDIT,
        title="显示回执—释放包—交付账链路审计",
        requires_specialist_access=True,
        requires_actual_display=True,
        station_capability=None,
        public_notice="（不对外公开）",
        specialist_note="核对 DSP 显示回执、REL 释放包与 DLV 交付记录的字段一致性。",
    ),
    DGN_OPEN_FAILURE_TRACE: Diagnostic(
        diagnostic_id=DGN_OPEN_FAILURE_TRACE,
        title="未显示成因追溯（断线/拒绝路径）",
        requires_specialist_access=True,
        requires_actual_display=False,
        station_capability=None,
        public_notice="（不对外公开）",
        specialist_note="在没有显示成果时，追溯 DeskUnreachable/OpenDenied 等未办成路径。",
    ),
}


# 对外故障告示允许携带的诊断编号白名单（专人诊断一律不进告示）。
PUBLIC_NOTICE_DIAGNOSTICS = frozenset({DGN_PAGE_SYMPTOM_CHECK})


def get_diagnostic(diagnostic_id: str) -> Diagnostic:
    return DIAGNOSTIC_CATALOG[diagnostic_id]


def specialist_diagnostics() -> frozenset[str]:
    return frozenset(
        d.diagnostic_id
        for d in DIAGNOSTIC_CATALOG.values()
        if d.requires_specialist_access
    )
