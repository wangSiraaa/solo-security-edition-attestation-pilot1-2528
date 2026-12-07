"""受托设备 TRUSTED-RELAY-03 与晚班花名册。

断联期间，原值班间与接班点之间只剩这台受托设备仍能连通馆内暂存目录；
它只承担**实际音频文件的摆渡运输**并出具运输回执，不签发样件权利，
也不是批准命令向接班人本机策略标签下发的通道。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from draft_drill.security import LocalHmacAuthority, SignedMessage

from .filestore import RestrictedFileStore
from .model import RelayTransfer, RelayUnreachable


@dataclass
class ShiftRoster:
    """晚班接手花名册：只有被认可的接班人才能成为接收人。"""

    current_successor_id: Optional[str] = None
    takeover_at: Optional[datetime] = None
    recognized: dict[str, datetime] = field(default_factory=dict)

    def take_over(self, successor_id: str, at: datetime) -> str:
        self.current_successor_id = successor_id
        self.takeover_at = at
        self.recognized[successor_id] = at
        return f"ROSTER-TAKE-OVER:{successor_id}@{at.isoformat()}"

    def is_recognized(self, persona_id: str, at: Optional[datetime] = None) -> bool:
        since = self.recognized.get(persona_id)
        if since is None:
            return False
        return at is None or at >= since


class TrustedRelay:
    def __init__(
        self,
        relay_id: str,
        authority: LocalHmacAuthority,
        store: RestrictedFileStore,
        receipts_dir: Path,
    ) -> None:
        self.relay_id = relay_id
        self.authority = authority
        self.store = store
        self.receipts_dir = receipts_dir
        self.staging_reachable = True
        self.transfers: list[RelayTransfer] = []
        self._seq = 0

    def set_staging_reachable(self, reachable: bool) -> None:
        self.staging_reachable = reachable

    def carry(
        self,
        src: Path,
        dst: Path,
        *,
        at: datetime,
        note: str,
    ) -> RelayTransfer:
        if not self.staging_reachable:
            raise RelayUnreachable(
                f"受托设备 {self.relay_id} 当前连不上暂存目录，无法运输 {src.name}"
            )
        if not src.exists():
            raise RelayUnreachable(f"待运输的实际音频不存在：{src}")

        sha_before = self.store.sha256_file(src)
        size = src.stat().st_size
        moved = self.store.move(src, dst)
        sha_after = self.store.sha256_file(moved)
        if sha_before != sha_after:
            raise RelayUnreachable("运输前后音频摘要不一致，拒绝交付")

        self._seq += 1
        transfer_id = f"RLY-{self._seq:03d}"
        payload = {
            "message_type": "relay-transfer-receipt",
            "receipt_id": f"RLY-RCPT-{self._seq:03d}",
            "transfer_id": transfer_id,
            "relay_id": self.relay_id,
            "src": str(src),
            "dst": str(moved),
            "audio_sha256": sha_after,
            "size_bytes": size,
            "at": at.isoformat(),
            "note": note,
        }
        message = self.authority.sign(payload)
        self.store.write_signed_wire(
            self.receipts_dir / f"{transfer_id}.json", message
        )
        transfer = RelayTransfer(
            transfer_id=transfer_id,
            relay_id=self.relay_id,
            src=src,
            dst=moved,
            audio_sha256=sha_after,
            size_bytes=size,
            at=at,
            note=note,
            receipt_message=message,
        )
        self.transfers.append(transfer)
        return transfer
