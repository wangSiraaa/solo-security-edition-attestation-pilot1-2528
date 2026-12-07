"""真实文件布局、受限存放操作与“凭实际文件”的交付侧核验。

所有样声、签名侧车、已办件、隔离件、清除记录都落在磁盘上的演练根目录；
交付侧不看内存台账下结论，而是重新打开 WAV、重算摘要、验侧车签名、
比对归属人与可用期。
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from draft_drill.security import SignedMessage

from .authorities import MACHINE_ROOMS, STATION_AUTHORITY_NAME
from .model import FileVerification
from .synth import inspect_wav
from .timeline import parse_iso


@dataclass(frozen=True)
class Layout:
    root: Path

    @property
    def production_dir(self) -> Path:
        # 原值班间阅稿终端的合成输出位。
        return self.root / "rooms" / MACHINE_ROOMS["VT-DRILL-014"] / "VT-DRILL-014" / "audio_out"

    @property
    def duty_exports_dir(self) -> Path:
        return self.root / "rooms" / MACHINE_ROOMS["VT-DRILL-014"] / "VT-DRILL-014" / "exports"

    @property
    def station_root(self) -> Path:
        # 交班机 HO-STATION-01 的受限存放空间（馆内暂存目录）。
        return self.root / "library_staging" / STATION_AUTHORITY_NAME

    @property
    def staging_dir(self) -> Path:
        return self.station_root / "staging"

    @property
    def approvals_dir(self) -> Path:
        return self.station_root / "approvals"

    @property
    def signings_dir(self) -> Path:
        return self.station_root / "signings"

    @property
    def commands_dir(self) -> Path:
        return self.station_root / "commands"

    @property
    def claims_dir(self) -> Path:
        return self.station_root / "claims"

    @property
    def wipes_dir(self) -> Path:
        return self.station_root / "wipes"

    @property
    def relay_dir(self) -> Path:
        return self.root / "relay"

    @property
    def quarantine_dir(self) -> Path:
        return self.root / "quarantine"

    @property
    def drop_zone_dir(self) -> Path:
        # 未授权材料混入暂存链路的投放区（演练用）。
        return self.root / "drop_zone"

    def machine_restricted_dir(self, machine_id: str) -> Path:
        room = MACHINE_ROOMS.get(machine_id, f"ROOM-UNKNOWN-{machine_id}")
        return self.root / "rooms" / room / machine_id / "restricted"

    def ensure(self) -> "Layout":
        for path in (
            self.production_dir,
            self.duty_exports_dir,
            self.staging_dir,
            self.approvals_dir,
            self.signings_dir,
            self.commands_dir,
            self.claims_dir,
            self.wipes_dir,
            self.relay_dir,
            self.quarantine_dir,
            self.drop_zone_dir,
            self.machine_restricted_dir("HT-NIGHT-02"),
            self.machine_restricted_dir("HT-OTHER-09"),
        ):
            path.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(path, 0o700)
            except OSError:
                pass
        return self


class RestrictedFileStore:
    """对受限目录的底层文件操作：写侧车、安全清除、移动、隔离。"""

    def __init__(self, layout: Layout) -> None:
        self.layout = layout

    def write_bytes(self, path: Path, data: bytes, mode: int = 0o600) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        try:
            os.chmod(path, mode)
        except OSError:
            pass
        return path

    def write_json(self, path: Path, payload: Any) -> Path:
        return self.write_bytes(
            path,
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False).encode("utf-8"),
        )

    def write_signed_wire(self, path: Path, message: SignedMessage) -> Path:
        return self.write_json(path, message.to_wire())

    def read_json(self, path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))

    def read_wire(self, path: Path) -> SignedMessage:
        return SignedMessage.from_wire(self.read_json(path))

    @staticmethod
    def sha256_file(path: Path) -> str:
        import hashlib

        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def move(self, src: Path, dst: Path) -> Path:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        try:
            os.chmod(dst, 0o600)
        except OSError:
            pass
        return dst

    def secure_wipe(self, path: Path) -> tuple[str, int]:
        """用零块覆写后删除；返回清除前摘要与字节数（演练级清除权限）。"""

        if not path.exists():
            return "", 0
        sha_before = self.sha256_file(path)
        size = path.stat().st_size
        try:
            with path.open("r+b") as handle:
                remaining = size
                zero_chunk = b"\x00" * 65536
                while remaining > 0:
                    handle.write(zero_chunk[: min(65536, remaining)])
                    remaining -= min(65536, remaining)
                handle.flush()
                os.fsync(handle.fileno())
        except OSError:
            pass
        path.unlink()
        return sha_before, size

    def sidecar_path(self, wav_path: Path, suffix: str) -> Path:
        """``SMP-1.wav`` + ``".ownership.json"`` → ``SMP-1.ownership.json``。"""

        return wav_path.with_name(wav_path.stem + suffix)

    def iter_wav(self, root: Optional[Path] = None):
        base = root or self.layout.root
        yield from sorted(base.rglob("*.wav"))


class DeliveryFileVerifier:
    """交付侧核验器：只信磁盘实际文件 + 可验签侧车 + 逻辑时钟。"""

    def __init__(
        self,
        authority_book: dict[str, Any],
        timeline: Any,
    ) -> None:
        self.authorities = authority_book
        self.timeline = timeline

    def _verify_wire(self, wire_path: Path) -> tuple[Optional[SignedMessage], Optional[str]]:
        try:
            wire = json.loads(wire_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None, "SIDECAR_UNREADABLE"
        try:
            message = SignedMessage.from_wire(wire)
        except Exception:
            return None, "SIDECAR_BAD_STRUCTURE"
        authority = self.authorities.get(message.authority)
        if authority is None or not authority.verify(message):
            return message, "SIDECAR_BAD_SIGNATURE"
        return message, None

    def verify_production_manifest(
        self,
        wav_path: Path,
        *,
        now: Optional[datetime] = None,
        expected_owner: Optional[str] = None,
    ) -> FileVerification:
        """核验制作阶段的 ``*.production.json`` 清单（交班之前的归属凭证）。"""

        now = now or self.timeline.now()
        manifest_path = wav_path.with_name(wav_path.stem + ".production.json")
        if not wav_path.exists():
            return FileVerification(
                ok=False, code="AUDIO_FILE_MISSING", summary=f"实际音频不存在：{wav_path}", path=wav_path
            )
        try:
            info = inspect_wav(wav_path)
        except Exception as exc:  # noqa: BLE001
            return FileVerification(ok=False, code="AUDIO_UNREADABLE", summary=str(exc), path=wav_path)
        if not manifest_path.exists():
            return FileVerification(
                ok=False, code="PRODUCTION_MANIFEST_MISSING",
                summary="缺少制作清单侧车", path=wav_path, audio_sha256=info.audio_sha256,
            )
        message, error_code = self._verify_wire(manifest_path)
        if error_code is not None or message is None:
            return FileVerification(
                ok=False, code=error_code or "PRODUCTION_MANIFEST_INVALID",
                summary="制作清单签名无效", path=wav_path, audio_sha256=info.audio_sha256,
            )
        p = message.payload
        if p.get("audio_sha256") != info.audio_sha256:
            return FileVerification(
                ok=False, code="AUDIO_HASH_MISMATCH", summary="制作清单与实际 WAV 摘要不一致",
                path=wav_path, sample_id=p.get("sample_id"), audio_sha256=info.audio_sha256,
            )
        expires_at = parse_iso(p["expires_at"]) if p.get("expires_at") else None
        if expires_at and now > expires_at:
            return FileVerification(
                ok=False, code="SAMPLE_EXPIRED", summary=f"制作样件已过可用期 {expires_at.isoformat()}",
                path=wav_path, sample_id=p.get("sample_id"), owner_id=p.get("initial_owner_id"),
                expires_at=expires_at, audio_sha256=info.audio_sha256,
            )
        owner = p.get("initial_owner_id")
        if expected_owner is not None and owner != expected_owner:
            return FileVerification(
                ok=False, code="OWNER_MISMATCH",
                summary=f"制作清单归属 {owner}，要求 {expected_owner}", path=wav_path,
                sample_id=p.get("sample_id"), owner_id=owner, expires_at=expires_at,
                audio_sha256=info.audio_sha256,
            )
        return FileVerification(
            ok=True, code="PRODUCTION_MANIFEST_OK",
            summary=f"制作清单与实际 WAV 一致；初始归属 {owner}；可用至 {expires_at.isoformat() if expires_at else '?'}",
            path=wav_path, sample_id=p.get("sample_id"), owner_id=owner,
            custodian_machine_id=p.get("producer_machine_id"), expires_at=expires_at,
            audio_sha256=info.audio_sha256,
        )

    def verify_ownership_file(
        self,
        wav_path: Path,
        *,
        now: Optional[datetime] = None,
        expected_owner: Optional[str] = None,
        expected_machine: Optional[str] = None,
    ) -> FileVerification:
        now = now or self.timeline.now()
        ownership_path = wav_path.with_name(wav_path.stem + ".ownership.json")

        # 先读归属侧车：销毁墓碑 / 缩短后的期限即使在 WAV 被清除后也要能判定。
        ownership_message: Optional[SignedMessage] = None
        if ownership_path.exists():
            ownership_message, error_code = self._verify_wire(ownership_path)
            if error_code is not None or ownership_message is None:
                return FileVerification(
                    ok=False,
                    code=error_code or "OWNERSHIP_SIDECAR_INVALID",
                    summary="归属侧车签名无效或结构损坏",
                    path=wav_path,
                )
            op = ownership_message.payload
            if op.get("message_type") != "sample-ownership":
                return FileVerification(
                    ok=False, code="OWNERSHIP_WRONG_TYPE", summary="侧车不是样件归属记录", path=wav_path
                )
            if op.get("destroyed"):
                return FileVerification(
                    ok=False,
                    code="SAMPLE_DESTROYED",
                    summary=f"样件 {op.get('sample_id')} 已被销毁命令 {op.get('destroy_command_id')} 清除",
                    path=wav_path, sample_id=op.get("sample_id"), owner_id=op.get("owner_id"),
                    custodian_machine_id=op.get("custodian_machine_id"), destroyed=True,
                )
            expires_at = parse_iso(op["expires_at"]) if op.get("expires_at") else None
            if expires_at is not None and now > expires_at:
                return FileVerification(
                    ok=False,
                    code="SAMPLE_EXPIRED",
                    summary=(
                        f"样件 {op.get('sample_id')} 可用期已于 {expires_at.isoformat()} 届满"
                        f"（当前逻辑时刻 {now.isoformat()}）"
                    ),
                    path=wav_path, sample_id=op.get("sample_id"), owner_id=op.get("owner_id"),
                    custodian_machine_id=op.get("custodian_machine_id"), expires_at=expires_at,
                )
            if expected_owner is not None and op.get("owner_id") != expected_owner:
                return FileVerification(
                    ok=False, code="OWNER_MISMATCH",
                    summary=f"实际文件归属为 {op.get('owner_id')}，要求归属为 {expected_owner}",
                    path=wav_path, sample_id=op.get("sample_id"), owner_id=op.get("owner_id"),
                    custodian_machine_id=op.get("custodian_machine_id"), expires_at=expires_at,
                )
            if expected_machine is not None and op.get("custodian_machine_id") != expected_machine:
                return FileVerification(
                    ok=False, code="CUSTODIAN_MACHINE_MISMATCH",
                    summary=(
                        f"实际文件在 {op.get('custodian_machine_id')}，重开端为 {expected_machine}"
                    ),
                    path=wav_path, sample_id=op.get("sample_id"), owner_id=op.get("owner_id"),
                    custodian_machine_id=op.get("custodian_machine_id"), expires_at=expires_at,
                )
        else:
            op = None
            expires_at = None

        if not wav_path.exists():
            return FileVerification(
                ok=False, code="AUDIO_FILE_MISSING",
                summary=f"实际音频文件不存在：{wav_path}", path=wav_path,
                sample_id=(op or {}).get("sample_id"), owner_id=(op or {}).get("owner_id"),
                expires_at=expires_at,
            )

        try:
            info = inspect_wav(wav_path)
        except Exception as exc:  # noqa: BLE001 - 任何无法解析的 WAV 都判不合格
            return FileVerification(
                ok=False, code="AUDIO_UNREADABLE", summary=f"实际 WAV 无法解析：{exc}", path=wav_path
            )

        if ownership_message is None:
            return FileVerification(
                ok=False, code="OWNERSHIP_SIDECAR_MISSING",
                summary="音频旁没有交班机签发的归属侧车，不能认定为有权样件",
                path=wav_path, audio_sha256=info.audio_sha256,
            )

        if op.get("audio_sha256") != info.audio_sha256:
            return FileVerification(
                ok=False, code="AUDIO_HASH_MISMATCH",
                summary="侧车绑定摘要与磁盘实际音频不一致（文件被替换或复制串改）",
                path=wav_path, sample_id=op.get("sample_id"), owner_id=op.get("owner_id"),
                audio_sha256=info.audio_sha256,
            )

        return FileVerification(
            ok=True,
            code="ACTUAL_FILE_OWNERSHIP_AND_WINDOW_OK",
            summary=(
                f"实际 WAV 摘要一致；归属 {op.get('owner_id')} / "
                f"机器 {op.get('custodian_machine_id')}；"
                f"可用至 {expires_at.isoformat() if expires_at else '?'}"
            ),
            path=wav_path,
            sample_id=op.get("sample_id"),
            owner_id=op.get("owner_id"),
            custodian_machine_id=op.get("custodian_machine_id"),
            expires_at=expires_at,
            audio_sha256=info.audio_sha256,
            details={"duration_seconds": info.duration_seconds, "frames": info.frames},
        )

    def audit_receiver_stores(self, *, now: Optional[datetime] = None) -> list[FileVerification]:
        """扫描所有接班人受限空间里的 WAV，逐件凭实际文件核验。"""

        now = now or self.timeline.now()
        results: list[FileVerification] = []
        for wav_path in sorted(self.layout_root().glob("rooms/*/*/restricted/*.wav")):
            results.append(self.verify_ownership_file(wav_path, now=now))
        return results

    def audit_ownership_records(self, *, now: Optional[datetime] = None) -> list[FileVerification]:
        """扫描所有归属侧车（含 WAV 已被清除的销毁墓碑）。"""

        now = now or self.timeline.now()
        results: list[FileVerification] = []
        for sidecar in sorted(self.layout_root().glob("rooms/*/*/restricted/*.ownership.json")):
            wav_name = sidecar.name[: -len(".ownership.json")] + ".wav"
            wav_path = sidecar.parent / wav_name
            results.append(self.verify_ownership_file(wav_path, now=now))
        return results

    def layout_root(self) -> Path:
        # 核验器只需要根目录；由 world 注入更直接，这里用闭包属性兜底。
        return getattr(self, "_root", Path.cwd())

    def bind_root(self, root: Path) -> "DeliveryFileVerifier":
        self._root = Path(root)
        return self
