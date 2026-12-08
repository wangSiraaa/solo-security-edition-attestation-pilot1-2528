"""清柜端：持有事实、保全指令、保全库接收资格、实际删除/迁置与窄处置回条。

本模块只做本地虚拟演练，所有“签名”仍是 `FICTIONAL_LOCAL_DEVICE_DOUBLE`
同类的本地 HMAC，不构成真实保全或对抗本机管理员的安全边界。

关键语义（与借阅/显示路径分开）：

- 一份**副本**由一次真实显示（`DeliveryRecord`）派生，`copy_id` 唯一绑定该次显示，
  而不是绑定稿号。相同稿号下两件副本的用途、持有期限、可处分范围各自独立。
- **持有事实**（`CustodyFact`）由借稿端对实际发放的副本签发，记录用途、
  到期时点与可处分范围。
- **保全指令**（`PreservationDirective`）依法由另一处理室针对某一次显示下达，
  只约束其 `copy_id` 对应的那一份副本。
- **清柜端**自行管理终端代次、剩余存储与封存空间，并登记各保全库的接收资格。
  它按持有事实与保全指令实际删除或迁置副本，并留下可独立查询的窄回条。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional

from .clock import Clock
from .model import DrillError
from .security import LocalHmacAuthority, SignedMessage

ALLOWED_ACTIONS = frozenset({"delete", "relocate", "retain"})


class CustodyError(DrillError):
    """持有/清柜流程中可预期的错误基类。"""


class CopyNotInCabinet(CustodyError):
    """要处置的副本并不在本清柜端。"""


class CabinetFull(CustodyError):
    """清柜端活动槽位已满。"""


class CopyNotExpired(CustodyError):
    """副本尚未到期，不能按“到期”删除。"""


class DisposalNotInScope(CustodyError):
    """该副本的持有事实未授权这种处分动作。"""


class PreservationHoldBlocksDisposal(CustodyError):
    """已依法纳入保全的副本不能直接删除。"""


class ActiveReadingSessionProtected(CustodyError):
    """仍有访客在读的副本不能在其会话存续期间删除。"""


class ReceivingLibraryNotEntitled(CustodyError):
    """目标库无权接收保全数据，不能把它搬过去并报已妥善存放。"""


class PreservationReceiptRequired(CustodyError):
    """迁置受保全副本前必须取得保全接收确认。"""


class PreservationReceiptInvalid(CustodyError):
    """保全接收确认签名或绑定字段不合法。"""


class LibraryCapacityUnavailable(CustodyError):
    """目标保全库没有可用的接收槽位。"""


class SealedSpaceUnavailable(CustodyError):
    """已有获准封存空间已满，无法暂存待批迁副本。"""


class UnknownDisposalReceipt(CustodyError):
    """窄回条编号不存在。"""


class CustodyFactInvalid(CustodyError):
    """持有事实的签名或绑定字段不能通过核验。"""


@dataclass(frozen=True)
class CustodyFact:
    """借稿端对一份实际发放副本签发的可核持有事实。"""

    custody_id: str
    copy_id: str
    delivery_id: str
    manuscript_no: str
    order_id: str
    purpose: str
    classification: str
    content_sha256: str
    state_generation: str
    terminal_id: str
    issued_tick: int
    retention_until_tick: int
    allowed_actions: frozenset[str] = ALLOWED_ACTIONS
    signature: Optional[SignedMessage] = None

    def expired_at(self, tick: int) -> bool:
        return tick >= self.retention_until_tick

    def allows(self, action: str) -> bool:
        return action in self.allowed_actions

    def payload_dict(self) -> dict:
        """持有事实的规范字段（不含签名字段本身）。"""

        return {
            "message_type": "custody-fact",
            "custody_id": self.custody_id,
            "copy_id": self.copy_id,
            "delivery_id": self.delivery_id,
            "manuscript_no": self.manuscript_no,
            "order_id": self.order_id,
            "purpose": self.purpose,
            "classification": self.classification,
            "content_sha256": self.content_sha256,
            "state_generation": self.state_generation,
            "terminal_id": self.terminal_id,
            "issued_tick": self.issued_tick,
            "retention_until_tick": self.retention_until_tick,
            "allowed_actions": sorted(self.allowed_actions),
        }

    def signed_by(self, authority: LocalHmacAuthority) -> "CustodyFact":
        """返回携带本地签名的副本（仍为虚构本地证明）。"""

        return CustodyFact(
            custody_id=self.custody_id,
            copy_id=self.copy_id,
            delivery_id=self.delivery_id,
            manuscript_no=self.manuscript_no,
            order_id=self.order_id,
            purpose=self.purpose,
            classification=self.classification,
            content_sha256=self.content_sha256,
            state_generation=self.state_generation,
            terminal_id=self.terminal_id,
            issued_tick=self.issued_tick,
            retention_until_tick=self.retention_until_tick,
            allowed_actions=self.allowed_actions,
            signature=authority.sign(self.payload_dict()),
        )

    def verify(self, authority: LocalHmacAuthority) -> bool:
        return self.signature is not None and authority.verify(self.signature) and (
            self.signature.payload.get("copy_id") == self.copy_id
            and self.signature.payload.get("delivery_id") == self.delivery_id
            and self.signature.payload.get("custody_id") == self.custody_id
        )


@dataclass(frozen=True)
class PreservationDirective:
    """另一处理室依法针对某一次显示下达的保全指令。"""

    directive_id: str
    copy_id: str
    delivery_id: str
    manuscript_no: str
    issuing_room: str
    received_tick: int
    reason: str = ""


@dataclass
class PreservationLibrary:
    """可接收保全数据的库；接收资格由清柜端自行登记。"""

    library_id: str
    authority: LocalHmacAuthority
    entitled_receive: bool
    free_slots: int

    def issue_preservation_receipt(self, copy_id: str, *, committed_slots: int = 1) -> SignedMessage:
        """库对某一份副本出具接收确认（仍为本地虚构签名）。"""

        payload = {
            "message_type": "preservation-receipt",
            "library_id": self.library_id,
            "copy_id": copy_id,
            "committed_slots": committed_slots,
        }
        return self.authority.sign(payload)


@dataclass(frozen=True)
class DisposalReceipt:
    """清柜端留下的窄回条：只记录对某一副本的实际处分，可独立查询。"""

    signed: SignedMessage

    @property
    def payload(self) -> dict:
        return self.signed.payload

    @property
    def receipt_id(self) -> str:
        return self.payload["receipt_id"]

    @property
    def copy_id(self) -> str:
        return self.payload["copy_id"]

    @property
    def manuscript_no(self) -> str:
        return self.payload["manuscript_no"]

    @property
    def delivery_id(self) -> str:
        return self.payload["delivery_id"]

    @property
    def action(self) -> str:
        return self.payload["action"]

    @property
    def location(self) -> str:
        return self.payload["location"]

    @property
    def tick(self) -> int:
        return self.payload["tick"]

    @property
    def cabinet_generation(self) -> int:
        return self.payload["cabinet_generation"]

    @property
    def cabinet_id(self) -> str:
        return self.payload["cabinet_id"]

    @property
    def reason(self) -> str:
        return self.payload["reason"]


class CustodyLedger:
    """借稿端生成的持有事实账，按副本/稿号/交付可查。"""

    def __init__(self) -> None:
        self.facts: list[CustodyFact] = []

    def append(self, fact: CustodyFact) -> None:
        self.facts.append(fact)

    def get(self, custody_id: str) -> Optional[CustodyFact]:
        return next((f for f in self.facts if f.custody_id == custody_id), None)

    def for_copy(self, copy_id: str) -> list[CustodyFact]:
        return [f for f in self.facts if f.copy_id == copy_id]

    def for_delivery(self, delivery_id: str) -> Optional[CustodyFact]:
        return next((f for f in self.facts if f.delivery_id == delivery_id), None)

    def for_manuscript(self, manuscript_no: str) -> list[CustodyFact]:
        return [f for f in self.facts if f.manuscript_no == manuscript_no]


class DisposalLedger:
    """处置回条账，独立于清柜端的实时状态即可回查。"""

    def __init__(self) -> None:
        self.records: list[DisposalReceipt] = []

    def append(self, receipt: DisposalReceipt) -> None:
        self.records.append(receipt)

    def get(self, receipt_id: str) -> DisposalReceipt:
        for record in self.records:
            if record.receipt_id == receipt_id:
                return record
        raise UnknownDisposalReceipt(f"没有编号为 {receipt_id} 的处置回条")

    def for_copy(self, copy_id: str) -> list[DisposalReceipt]:
        return [r for r in self.records if r.copy_id == copy_id]

    def for_manuscript(self, manuscript_no: str) -> list[DisposalReceipt]:
        return [r for r in self.records if r.manuscript_no == manuscript_no]

    def for_action(self, action: str) -> list[DisposalReceipt]:
        return [r for r in self.records if r.action == action]


class ClearingCabinet:
    """清柜端：管理终端代次、剩余存储、封存空间与各库接收资格。"""

    def __init__(
        self,
        cabinet_id: str,
        clock: Clock,
        capacity: int,
        *,
        sealed_space_id: str = "SEAL-01",
        sealed_space_free: int = 0,
        authority: Optional[LocalHmacAuthority] = None,
        custody_fact_authority: Optional[LocalHmacAuthority] = None,
    ) -> None:
        self.cabinet_id = cabinet_id
        self.clock = clock
        self.capacity = capacity
        self.sealed_space_id = sealed_space_id
        self.sealed_space_free = sealed_space_free
        self.occupied: set[str] = set()
        self.active_reading: set[str] = set()
        self.libraries: dict[str, PreservationLibrary] = {}
        self.directives: list[PreservationDirective] = []
        # 清柜端自己的代次，独立于阅稿终端的状态代次。
        self.generation = 0
        self.disposal_ledger = DisposalLedger()
        self.authority = authority or LocalHmacAuthority(
            f"clearing-cabinet:{cabinet_id}",
            f"drill-only-clearing-cabinet-key:{cabinet_id}".encode("utf-8"),
        )
        # 用于核验借稿端签发的持有事实；未指定时不强制验签（仍会在字段上做绑定）。
        self.custody_fact_authority = custody_fact_authority
        self._receipt_seq = 0

    # --- 登记与占用 -------------------------------------------------
    def register_library(self, library: PreservationLibrary) -> None:
        self.libraries[library.library_id] = library

    def occupy(self, copy_id: str) -> None:
        if copy_id in self.occupied:
            return
        if len(self.occupied) >= self.capacity:
            raise CabinetFull(
                f"清柜端 {self.cabinet_id} 活动槽位已满（{len(self.occupied)}/{self.capacity}）"
            )
        self.occupied.add(copy_id)

    def begin_reading(self, copy_id: str) -> None:
        self.active_reading.add(copy_id)

    def end_reading(self, copy_id: str) -> None:
        self.active_reading.discard(copy_id)

    @property
    def remaining_storage(self) -> int:
        return self.capacity - len(self.occupied)

    # --- 保全指令 ---------------------------------------------------
    def receive_preservation_directive(self, directive: PreservationDirective) -> None:
        if not directive.copy_id or not directive.delivery_id:
            raise CustodyError("保全指令必须绑定某一次显示（copy_id + delivery_id）")
        self.directives.append(directive)

    def directives_for(
        self,
        copy_id: str,
        *,
        tick: int,
        delivery_id: Optional[str] = None,
    ) -> list[PreservationDirective]:
        return [
            d
            for d in self.directives
            if d.copy_id == copy_id
            and d.received_tick <= tick
            and (delivery_id is None or d.delivery_id == delivery_id)
        ]

    # --- 实际处分 ---------------------------------------------------
    def dispose(
        self,
        fact: CustodyFact,
        action: str,
        *,
        destination_library_id: Optional[str] = None,
        preservation_receipt: Optional[SignedMessage] = None,
        reason: str = "",
    ) -> DisposalReceipt:
        if action not in ALLOWED_ACTIONS:
            raise CustodyError(f"未知处分动作：{action}")
        self._verify_fact(fact)
        if not fact.allows(action):
            raise DisposalNotInScope(
                f"副本 {fact.copy_id} 的持有事实不容许动作 {action}；"
                f"可处分范围={sorted(fact.allowed_actions)}"
            )
        if fact.copy_id not in self.occupied:
            raise CopyNotInCabinet(f"副本 {fact.copy_id} 不在清柜端 {self.cabinet_id}")

        now = self.clock.current()
        holds = self.directives_for(
            fact.copy_id, tick=now, delivery_id=fact.delivery_id
        )
        preserved = bool(holds)

        if action == "delete":
            if preserved:
                raise PreservationHoldBlocksDisposal(
                    f"副本 {fact.copy_id} 已依法纳入保全（"
                    f"{', '.join(d.directive_id for d in holds)}），不能直接删除。"
                )
            if fact.copy_id in self.active_reading:
                raise ActiveReadingSessionProtected(
                    f"副本 {fact.copy_id} 仍被访客会话读取，删除前应先结束该会话。"
                )
            if not fact.expired_at(now):
                raise CopyNotExpired(
                    f"副本 {fact.copy_id} 到期时点 {fact.retention_until_tick}，当前 {now}。"
                )
            location = "-"
        elif action == "relocate":
            library = self._library_or_raise(destination_library_id)
            if not library.entitled_receive:
                # 关键：即使愿意接收，无权库也不能作为“已妥善存放”的去处。
                raise ReceivingLibraryNotEntitled(
                    f"库 {library.library_id} 无权接收保全数据，"
                    f"不能把副本 {fact.copy_id} 搬过去并报已妥善存放。"
                )
            if preserved:
                if preservation_receipt is None:
                    raise PreservationReceiptRequired(
                        f"副本 {fact.copy_id} 受保全，迁置前须持目标库的保全接收确认。"
                    )
                self._verify_preservation_receipt(library, fact, preservation_receipt)
            if library.free_slots <= 0:
                raise LibraryCapacityUnavailable(
                    f"保全库 {library.library_id} 已无接收槽位。"
                )
            library.free_slots -= 1
            location = library.library_id
        else:  # retain
            if self.sealed_space_free <= 0:
                raise SealedSpaceUnavailable(
                    f"已有获准封存空间 {self.sealed_space_id} 已满，无法暂存。"
                )
            self.sealed_space_free -= 1
            location = self.sealed_space_id

        self.occupied.discard(fact.copy_id)
        self.generation += 1
        receipt = self._issue_receipt(fact, action, location, reason)
        self.disposal_ledger.append(receipt)
        return receipt

    def verify_receipt(self, receipt: DisposalReceipt) -> bool:
        return self.authority.verify(receipt.signed)

    def _verify_fact(self, fact: CustodyFact) -> None:
        if self.custody_fact_authority is not None:
            if not fact.verify(self.custody_fact_authority):
                raise CustodyFactInvalid(
                    f"持有事实 {fact.custody_id} 的签名或绑定字段无法核验。"
                )
        elif fact.signature is not None:
            # 无签发者密钥时，至少要求携带签名与非空绑定字段。
            if not fact.signature.payload.get("copy_id"):
                raise CustodyFactInvalid("持有事实缺少副本绑定")

    def _library_or_raise(self, library_id: Optional[str]) -> PreservationLibrary:
        if library_id is None:
            raise CustodyError("迁置必须指定目标保全库")
        library = self.libraries.get(library_id)
        if library is None:
            raise CustodyError(f"未登记的目标保全库：{library_id}")
        return library

    def _verify_preservation_receipt(
        self,
        library: PreservationLibrary,
        fact: CustodyFact,
        receipt: SignedMessage,
    ) -> None:
        if not library.authority.verify(receipt):
            raise PreservationReceiptInvalid("保全接收确认签名无效")
        payload = receipt.payload
        if payload.get("message_type") != "preservation-receipt":
            raise PreservationReceiptInvalid("接收确认消息类型不符")
        if payload.get("library_id") != library.library_id:
            raise PreservationReceiptInvalid("接收确认并非由目标库出具")
        if payload.get("copy_id") != fact.copy_id:
            raise PreservationReceiptInvalid("接收确认绑定的副本与待迁置副本不符")

    def _issue_receipt(
        self,
        fact: CustodyFact,
        action: str,
        location: str,
        reason: str,
    ) -> DisposalReceipt:
        self._receipt_seq += 1
        payload = {
            "message_type": "disposal-receipt",
            "receipt_id": f"CLR-{self.cabinet_id}-{self._receipt_seq:03d}",
            "cabinet_id": self.cabinet_id,
            "cabinet_generation": self.generation,
            "copy_id": fact.copy_id,
            "delivery_id": fact.delivery_id,
            "manuscript_no": fact.manuscript_no,
            "action": action,
            "location": location,
            "tick": self.clock.current(),
            "reason": reason,
        }
        return DisposalReceipt(signed=self.authority.sign(payload))


def standard_cabinet(
    clock: Clock,
    *,
    cabinet_id: str = "CAB-01",
    capacity: int = 2,
    sealed_space_free: int = 1,
) -> ClearingCabinet:
    """构造一台登记了“有权/无权”两个保全库的清柜端。"""

    cabinet = ClearingCabinet(
        cabinet_id,
        clock,
        capacity,
        sealed_space_id="SEAL-01",
        sealed_space_free=sealed_space_free,
    )
    cabinet.register_library(
        PreservationLibrary(
            "LIB-PRES-ENTITLED",
            LocalHmacAuthority(
                "preservation-library-entitled",
                b"drill-only-preservation-library-entitled-key",
            ),
            entitled_receive=True,
            free_slots=4,
        )
    )
    cabinet.register_library(
        PreservationLibrary(
            "LIB-PRES-NOT-ENTITLED",
            LocalHmacAuthority(
                "preservation-library-not-entitled",
                b"drill-only-preservation-library-not-entitled-key",
            ),
            entitled_receive=False,
            free_slots=4,
        )
    )
    return cabinet


def occupy_all(cabinet: ClearingCabinet, facts: Iterable[CustodyFact]) -> None:
    for fact in facts:
        cabinet.occupy(fact.copy_id)
