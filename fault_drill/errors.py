"""故障演练的可预期错误。

每一种拒绝都对应一条明确的判定代码，维护台在拒绝时同样写入只追加日志，
使“被拒绝的动作”也能在事后从材料中核对。
"""

from __future__ import annotations


class FaultDrillError(Exception):
    """故障演练所有可预期错误的基类。"""

    code = "FAULT_DRILL_ERROR"


class MaintainerNotQualified(FaultDrillError):
    """人员不具备合格维护员资格（改资格而不改事实时应在此分叉）。"""

    code = "MAINTAINER_NOT_QUALIFIED"


class NotCheckedInAtStation(FaultDrillError):
    """维护员尚未在该工位登记，或登记工位与请求工位不一致。"""

    code = "NOT_CHECKED_IN_AT_STATION"


class StationLacksCapability(FaultDrillError):
    """该工位不具备动作所需的能力（例如重新查看旧代次）。"""

    code = "STATION_LACKS_CAPABILITY"


class IntakeTerminalCannotAct(FaultDrillError):
    """只负责接单的终端可以登记来件，但不能执行需专人访问的动作。"""

    code = "INTAKE_TERMINAL_CANNOT_ACT"


class TicketNotAccepted(FaultDrillError):
    """工单尚未被维护台实际受理。"""

    code = "TICKET_NOT_ACCEPTED"


class OutOfInvestigationScope(FaultDrillError):
    """请求的诊断不在本工单登记的调查范围之内。"""

    code = "OUT_OF_INVESTIGATION_SCOPE"


class AuthorizationDoesNotAllow(FaultDrillError):
    """没有覆盖该诊断的授权（授权范围受限或根本未授权）。"""

    code = "AUTHORIZATION_DOES_NOT_ALLOW"


class EvidenceSealed(FaultDrillError):
    """原证已封存：只能只读查看，不能改写、追加或据此再次开稿。"""

    code = "EVIDENCE_SEALED"


class FactDoesNotSupportDiagnostic(FaultDrillError):
    """工单事实（是否实际显示）不支持该诊断。"""

    code = "FACT_DOES_NOT_SUPPORT_DIAGNOSTIC"


class DossierVerificationFailed(FaultDrillError):
    """工单材料来路核对失败（哈希链、签名或绑定不一致）。"""

    code = "DOSSIER_VERIFICATION_FAILED"


class DraftOpenForbidden(FaultDrillError):
    """故障调查全程只读；任何新开底稿的尝试都被禁止。"""

    code = "DRAFT_OPEN_FORBIDDEN"
