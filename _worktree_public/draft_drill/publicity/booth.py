"""门厅核验窗：不认识阅稿人的访客，凭公开样章和展牌公示编号独立核验。

核验窗**只持有**：

1. 馆端公示公钥（没有私钥，不能替馆端签发任何东西）；
2. 现场启用的公示号集合（展牌上的编号 → 厅号 → 展牌状态）；
3. 正常受理窗口时间和场地离线表。

它不持有室内登记、姓名、诊断、未展出页或班次，因此即使核验窗被复制，
也泄露不了任何阅览人资料。结论完全由“公钥验签 + 样章摘要 + 现场状态”算出。
"""

from __future__ import annotations

import uuid

from ..clock import Clock
from .crypto import PublicKey, Verifier
from .model import (
    BOARD_ACTIVE,
    BOARD_INTERNAL_ONLY,
    BOARD_NOT_PUBLIC,
    BOARD_WITHDRAWN,
    HALL_MISMATCH,
    NOTICE_ACTIVE,
    NOTICE_CORRECTED,
    NOTICE_HISTORICAL_ONLY,
    SAMPLE_MISMATCH,
    SIGNATURE_INVALID,
    UNKNOWN_NOTICE,
    VERIFIED,
    WINDOW_UNAVAILABLE,
    Board,
    OfflineWindow,
    SignedEnvelope,
    VerificationOutcome,
)


class VerificationBooth:
    def __init__(
        self,
        public_key: PublicKey,
        clock: Clock,
        *,
        reception_from: int,
        reception_to: int,
    ) -> None:
        self.verifier = Verifier(public_key)
        self.clock = clock
        self.reception_from = reception_from
        self.reception_to = reception_to
        # 现场启用的展牌：(hall_id, board_no) -> Board
        self.boards: dict[tuple[str, str], Board] = {}
        # 本厅登记过的公示号 -> 厅号（展牌上现场可见的编号）
        self.enabled_notices: dict[str, str] = {}
        self.offline_windows: list[OfflineWindow] = []
        self._request_seq = 0

    # ── 现场管理：启用/撤下/改成馆内显示 ─────────────────────────
    def enable_board(self, board: Board) -> None:
        self.boards[(board.hall_id, board.board_no)] = board
        self.enabled_notices[board.notice_no] = board.hall_id

    def update_board_status(
        self, hall_id: str, board_no: str, status: str, note: str = ""
    ) -> None:
        key = (hall_id, board_no)
        current = self.boards.get(key)
        if current is None:
            raise KeyError(f"现场没有展牌 {board_no}（厅 {hall_id}）")
        updated = Board(
            board_no=current.board_no,
            hall_id=current.hall_id,
            notice_no=current.notice_no,
            enabled_tick=current.enabled_tick,
            status=status,
            note=note,
        )
        self.boards[key] = updated
        # 撤下/改馆内显示后，该编号不再是现场可确认的公示号
        if status in (BOARD_WITHDRAWN, BOARD_INTERNAL_ONLY):
            self.enabled_notices.pop(current.notice_no, None)

    def add_offline_window(self, window: OfflineWindow) -> None:
        self.offline_windows.append(window)

    def is_hall_offline(self, hall_id: str, tick: int) -> OfflineWindow | None:
        for window in self.offline_windows:
            if window.hall_id == hall_id and window.from_tick <= tick <= window.to_tick:
                return window
        return None

    def is_within_reception(self, tick: int) -> bool:
        return self.reception_from <= tick <= self.reception_to

    def next_nonce(self) -> str:
        self._request_seq += 1
        return f"VN-{self._request_seq:03d}-{uuid.uuid4().hex[:8]}"

    # ── 结论构造 ─────────────────────────────────────────────────
    def _outcome(
        self,
        ok: bool,
        code: str,
        summary: str,
        notice_no: str,
        hall_id: str,
        reasons: tuple[str, ...] = (),
        attestation: SignedEnvelope | None = None,
    ) -> VerificationOutcome:
        return VerificationOutcome(
            ok=ok,
            code=code,
            summary=summary,
            notice_no=notice_no,
            hall_id=hall_id,
            tick=self.clock.now(),
            reasons=reasons,
            attestation=attestation,
        )

    # ── 核验预发凭据（离线也可验，因为只依赖公钥和样章） ─────────
    def verify_preissued(
        self,
        envelope_wire: dict,
        presented_sample_text: str,
        *,
        hall_id: str,
    ) -> VerificationOutcome:
        envelope = SignedEnvelope.from_wire(envelope_wire)
        payload = envelope.payload
        notice_no = str(payload.get("notice_no", ""))
        from ..security import sha256_hex

        # 1. 签名：只凭公钥，不联系馆端
        if not self.verifier.verify(payload, envelope.signature):
            return self._outcome(
                False,
                SIGNATURE_INVALID,
                "凭据 Ed25519 签名未通过馆端公钥核验，可能被篡改或非馆端签发",
                notice_no,
                hall_id,
            )

        # 2. 样章摘要：访客拿到的样章必须正是凭据绑定的已开放版本。
        #    这是凭据自身的独立属性，先于现场展牌状态判定。
        if sha256_hex(presented_sample_text) != payload.get("sample_sha256"):
            return self._outcome(
                False,
                SAMPLE_MISMATCH,
                "访客样章 SHA256 与凭据绑定的公示样章不一致，不是已开放的那一版",
                notice_no,
                hall_id,
            )

        # 3. 展牌现场状态：该编号此刻是否仍是对外公示
        board = self._board_for_notice(notice_no)
        if board is None or board.status != BOARD_ACTIVE:
            return self._outcome(
                False,
                BOARD_NOT_PUBLIC if board is not None else UNKNOWN_NOTICE,
                self._board_reason(board, notice_no),
                notice_no,
                hall_id,
            )

        # 4. 厅号一致：一块展牌两个厅各自启用，不能跨厅确认
        if board.hall_id != hall_id:
            return self._outcome(
                False,
                HALL_MISMATCH,
                f"公示号 {notice_no} 启用在厅 {board.hall_id}，不是访客所在厅 {hall_id}",
                notice_no,
                hall_id,
            )

        return self._outcome(
            True,
            VERIFIED,
            (
                f"确认：公示号 {notice_no} 在厅 {hall_id} 现场有效，"
                f"样章 {payload.get('sample_id')} 版本 {payload.get('version')} "
                "正是已经开放的版本"
            ),
            notice_no,
            hall_id,
        )

    # ── 实时核验：按公示项目向馆端取证后给结论 ───────────────────
    def verify_realtime(
        self,
        *,
        notice_no: str,
        presented_sample_text: str,
        hall_id: str,
        archive,  # ArchiveOffice；只调用其公示账只读接口和实时给证
    ) -> VerificationOutcome:
        from ..security import sha256_hex

        # 受理窗口
        if not self.is_within_reception(self.clock.current()):
            return self._outcome(
                False,
                WINDOW_UNAVAILABLE,
                f"当前不在正常受理窗口（tick {self.reception_from}–{self.reception_to}）",
                notice_no,
                hall_id,
            )
        # 场地离线表
        offline = self.is_hall_offline(hall_id, self.clock.current())
        if offline is not None:
            return self._outcome(
                False,
                WINDOW_UNAVAILABLE,
                f"厅 {hall_id} 处于离线时段：{offline.reason}；预发凭据仍可离线核验",
                notice_no,
                hall_id,
            )

        notice = archive.get_notice(notice_no)
        if notice is None:
            return self._outcome(
                False,
                UNKNOWN_NOTICE,
                f"公示账中没有编号 {notice_no}",
                notice_no,
                hall_id,
            )

        board = self._board_for_notice(notice_no)
        # 旧号/撤牌/馆内显示：按既有承诺可查历史，但不得再签成当前
        if notice.status == NOTICE_CORRECTED or (
            board is not None and board.status != BOARD_ACTIVE
        ):
            return self._historical_outcome(notice, board, hall_id)
        if board is None:
            return self._outcome(
                False,
                UNKNOWN_NOTICE,
                f"公示号 {notice_no} 未在本厅现场启用",
                notice_no,
                hall_id,
            )
        if board.hall_id != hall_id:
            return self._outcome(
                False,
                HALL_MISMATCH,
                f"公示号 {notice_no} 属于厅 {board.hall_id}，与 {hall_id} 不符",
                notice_no,
                hall_id,
            )

        if sha256_hex(presented_sample_text) != notice.sample_sha256:
            return self._outcome(
                False,
                SAMPLE_MISMATCH,
                "访客样章与公示样章摘要不一致，不是已开放版本",
                notice_no,
                hall_id,
            )

        # 实时向馆端按公示项目取证（馆端私钥签名，核验窗只转发并独立验签）
        nonce = self.next_nonce()
        envelope = archive.issue_realtime_attestation(notice, nonce)
        archive.assert_no_private_leak(envelope)
        if not self.verifier.verify(envelope.payload, envelope.signature):
            return self._outcome(
                False,
                SIGNATURE_INVALID,
                "馆端实时凭据签名未通过公钥核验",
                notice_no,
                hall_id,
            )
        return self._outcome(
            True,
            VERIFIED,
            (
                f"实时确认：公示号 {notice_no} 在厅 {hall_id} 有效，"
                f"样章 {notice.sample_id} 版本 {notice.version} 与访客所持一致"
            ),
            notice_no,
            hall_id,
            attestation=envelope,
        )

    # ── 历史查询：旧号可查，但永远不会产出“当前有效”的确认 ───────
    def lookup_history(self, notice_no: str, hall_id: str, archive) -> VerificationOutcome:
        notice = archive.get_notice(notice_no)
        if notice is None:
            return self._outcome(
                False,
                UNKNOWN_NOTICE,
                f"历史公示账中也没有编号 {notice_no}",
                notice_no,
                hall_id,
            )
        board = self._board_for_notice(notice_no)
        return self._historical_outcome(notice, board, hall_id)

    def _historical_outcome(self, notice, board, hall_id: str) -> VerificationOutcome:
        if notice.status == NOTICE_CORRECTED:
            reason = (
                f"公示号 {notice.notice_no} 已被订正，由 {notice.superseded_by} 接续；"
                "旧号按承诺可查历史，但不得再签成当前有效"
            )
        elif board is not None and board.status == BOARD_WITHDRAWN:
            reason = f"展牌 {board.board_no} 已撤下且未换新版，旧号仅保留历史查询"
        elif board is not None and board.status == BOARD_INTERNAL_ONLY:
            reason = (
                f"展牌 {board.board_no} 已改为未公示的合法馆内显示，"
                "访客不能获得公示确认"
            )
        else:
            reason = f"公示号 {notice.notice_no} 不再具备当前公示效力，仅历史可查"
        return self._outcome(
            False,
            NOTICE_HISTORICAL_ONLY,
            reason,
            notice.notice_no,
            hall_id,
            reasons=(
                f"历史公示版本：{notice.version}，样章 {notice.sample_id}，"
                f"公示于 tick {notice.published_tick}，厅 {notice.hall_id}",
            ),
        )

    # ── 辅助 ─────────────────────────────────────────────────────
    def _board_for_notice(self, notice_no: str) -> Board | None:
        for board in self.boards.values():
            if board.notice_no == notice_no:
                return board
        return None

    @staticmethod
    def _board_reason(board: Board | None, notice_no: str) -> str:
        if board is None:
            return f"现场没有启用公示号 {notice_no} 的展牌"
        if board.status == BOARD_WITHDRAWN:
            return f"展牌 {board.board_no} 已撤下且未换新版，旧号只能查历史"
        if board.status == BOARD_INTERNAL_ONLY:
            return f"展牌 {board.board_no} 现为未公示的馆内显示，访客不能获得公示确认"
        return f"公示号 {notice_no} 当前不具备对外确认效力"
