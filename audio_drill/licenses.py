"""订明的使用许可：决定“能不能为某实显版的某一小段制作样声”。

许可不是泛泛的“可以朗读”，它同时钉住：

- 稿号与**实显版号**（只对交付账上真实显示的 v3 开放；换版即失效）；
- 允许的小段编号（只允许指定一小段，全文不在制作范围内）；
- 是否具备制作能力（``produce_audio=False`` 即“可阅不可制”）；
- 允许的角色与样件最长可用期。

许可的切换（含恢复制作）作为治理事实追加留痕，但不会追溯改变
已经合规制作并完成归属登记的样件文件。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from .facts import RegisteredShow
from .model import FULL_TEXT_SCOPE, SEGMENTS, ProductionDenied


@dataclass(frozen=True)
class LicenseDecision:
    ok: bool
    code: str
    summary: str
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class UsageLicense:
    license_id: str
    manuscript_no: str
    pinned_displayed_version: str
    allowed_segment_ids: frozenset[str]
    produce_audio: bool
    permitted_roles: frozenset[str]
    max_valid_hours: float
    usage: str
    note: str = ""

    def mode_label(self) -> str:
        return "可制合成样声" if self.produce_audio else "可阅不可制（只读）"


LICENSE_PRODUCE_NIGHT = UsageLicense(
    license_id="LIC-AUDIO-NIGHT-2026Q4",
    manuscript_no="GAO-2026-014",
    pinned_displayed_version="v3",
    allowed_segment_ids=frozenset({"GAO-2026-014#seg-01"}),
    produce_audio=True,
    permitted_roles=frozenset({"reader"}),
    max_valid_hours=11.0,  # 21:00 制作 → 次日 08:00
    usage="temporary-synthetic-reading-sample",
    note="夜班试读：仅允许对实显 v3 的第一段制作临时合成朗读样件，留到次日早八点。",
)

LICENSE_READ_ONLY = UsageLicense(
    license_id="LIC-AUDIO-READONLY-20261207",
    manuscript_no="GAO-2026-014",
    pinned_displayed_version="v3",
    allowed_segment_ids=frozenset({"GAO-2026-014#seg-01"}),
    produce_audio=False,
    permitted_roles=frozenset({"reader"}),
    max_valid_hours=11.0,
    usage="read-only-display",
    note="许可换成可阅不可制：终端仍可查看已核实显，但不得新制任何合成样声。",
)


@dataclass
class LicenseChange:
    change_id: str
    at: datetime
    previous_license_id: str
    next_license_id: str
    kind: str  # switch-read-only / restore-produce
    reason: str
    bound_displayed_version: str


class LicenseRegistry:
    """持有当前许可并保留切换事实；所有判定都基于当前许可快照。"""

    def __init__(self, initial: UsageLicense = LICENSE_PRODUCE_NIGHT) -> None:
        self.current: UsageLicense = initial
        self.history: list[LicenseChange] = []
        self._seq = 0

    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq:03d}"

    def switch_to_read_only(self, at: datetime, reason: str) -> LicenseChange:
        change = LicenseChange(
            change_id=self._next_id("LIC-CHG"),
            at=at,
            previous_license_id=self.current.license_id,
            next_license_id=LICENSE_READ_ONLY.license_id,
            kind="switch-read-only",
            reason=reason,
            bound_displayed_version=LICENSE_READ_ONLY.pinned_displayed_version,
        )
        self.current = LICENSE_READ_ONLY
        self.history.append(change)
        return change

    def restore_production(self, at: datetime, reason: str) -> LicenseChange:
        change = LicenseChange(
            change_id=self._next_id("LIC-CHG"),
            at=at,
            previous_license_id=self.current.license_id,
            next_license_id=LICENSE_PRODUCE_NIGHT.license_id,
            kind="restore-produce",
            reason=reason,
            bound_displayed_version=LICENSE_PRODUCE_NIGHT.pinned_displayed_version,
        )
        self.current = LICENSE_PRODUCE_NIGHT
        self.history.append(change)
        return change

    def check_production(
        self,
        facts: RegisteredShow,
        segment_id: str,
        requester_role: str,
    ) -> LicenseDecision:
        license_ = self.current

        if segment_id == FULL_TEXT_SCOPE or segment_id not in SEGMENTS:
            return LicenseDecision(
                ok=False,
                code="FULL_TEXT_NOT_A_SEGMENT_SAMPLE",
                summary=(
                    "许可只开放“指定一小段”的合成朗读；整份可阅全文不是可制作、"
                    "可转交流转的样件，不能用全文音频顶替段样件。"
                ),
                reasons=(
                    f"请求范围：{segment_id}",
                    "原文阅读归借稿台开稿/钉住会话路径；样件范围必须是登记在案的小段。",
                ),
            )

        if facts.manuscript_no != license_.manuscript_no:
            return LicenseDecision(
                ok=False,
                code="MANUSCRIPT_NOT_LICENSED",
                summary=f"许可 {license_.license_id} 不覆盖稿号 {facts.manuscript_no}",
            )

        if facts.displayed_version != license_.pinned_displayed_version:
            return LicenseDecision(
                ok=False,
                code="DISPLAY_VERSION_NOT_LICENSED",
                summary=(
                    f"交付账实显版为 {facts.displayed_version}，"
                    f"许可钉住的是 {license_.pinned_displayed_version}；"
                    "制作权必须关联到实显版，不能跟着当前草稿版本走。"
                ),
                reasons=(
                    f"实显交付：{facts.delivery_id} / {facts.displayed_version}",
                    f"许可绑定：{license_.license_id} / {license_.pinned_displayed_version}",
                ),
            )

        if segment_id not in license_.allowed_segment_ids:
            return LicenseDecision(
                ok=False,
                code="SEGMENT_NOT_LICENSED",
                summary=f"小段 {segment_id} 不在许可 {license_.license_id} 订明范围内",
                reasons=tuple(sorted(license_.allowed_segment_ids)),
            )

        if not license_.produce_audio:
            return LicenseDecision(
                ok=False,
                code="LICENSE_READ_ONLY_NO_PRODUCTION",
                summary=(
                    f"当前许可 {license_.license_id} 为“可阅不可制”："
                    "可以继续查看已核显示/已合规样件，但不得新制合成朗读样声。"
                ),
                reasons=(license_.note,),
            )

        if requester_role not in license_.permitted_roles:
            return LicenseDecision(
                ok=False,
                code="ROLE_NOT_LICENSED",
                summary=f"角色 {requester_role} 不在许可允许角色 {sorted(license_.permitted_roles)} 内",
            )

        if "night-shift-sample" not in facts.classification_scope:
            return LicenseDecision(
                ok=False,
                code="COMBO_NOT_APPROVED_FOR_SAMPLE",
                summary=f"核准组合 {facts.combination_id} 未获准 night-shift-sample 类别",
            )

        return LicenseDecision(
            ok=True,
            code="PRODUCTION_LICENSE_GRANTED",
            summary=(
                f"许可 {license_.license_id}（{license_.mode_label()}）开放 "
                f"{facts.delivery_id} 实显 {facts.displayed_version} 的 {segment_id} 制作权"
            ),
        )


def raise_if_denied(decision: LicenseDecision) -> None:
    if not decision.ok:
        raise ProductionDenied(decision.summary, code=decision.code, details={"reasons": decision.reasons})
