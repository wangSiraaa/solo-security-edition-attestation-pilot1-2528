"""音频交班演练世界：把事实锚点、许可、制作台、受托设备、交班机组装起来。

每个场景使用独立磁盘根目录，便于“凭实际文件”复验，也避免分支之间
共享/污染文件状态（与 ``draft_drill`` 用 deepcopy 分叉同一思路，
这里直接用独立根目录的确定性重建）。
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional

from draft_drill.world import standard_draft

from .authorities import (
    APPROVER,
    APPROVER_AUTHORITY_NAME,
    AUDIO_DESK_AUTHORITY_NAME,
    NIGHT_SUCCESSOR,
    OUTSIDER,
    READER,
    RELAY_AUTHORITY_NAME,
    STATION_AUTHORITY_NAME,
    build_authority_book,
    persona_authority,
)
from .facts import RegisteredShow, restore_registered_show
from .filestore import DeliveryFileVerifier, Layout, RestrictedFileStore
from .licenses import LicenseRegistry, LICENSE_PRODUCE_NIGHT
from .production import SampleProductionDesk
from .relay import ShiftRoster, TrustedRelay
from .station import HandoverStation
from .synth import synthesize_reading_wav
from .timeline import LogicalTimeline


class AudioHandoverWorld:
    def __init__(self, root: str | Path, *, start=None) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.timeline = LogicalTimeline(start or LogicalTimeline.start().now())

        self.layout = Layout(self.root).ensure()
        self.store = RestrictedFileStore(self.layout)

        self.book = build_authority_book()
        self.desk_authority = self.book[AUDIO_DESK_AUTHORITY_NAME]
        self.station_authority = self.book[STATION_AUTHORITY_NAME]
        self.approver_authority = self.book[APPROVER_AUTHORITY_NAME]
        self.relay_authority = self.book[RELAY_AUTHORITY_NAME]

        # 随附短测还原出的实显事实（每个世界独立跑一遍基线短测路径）。
        self.facts: RegisteredShow = restore_registered_show()

        self.license_registry = LicenseRegistry(LICENSE_PRODUCE_NIGHT)
        self.production = SampleProductionDesk(
            self.layout, self.store, self.desk_authority, self.license_registry
        )

        self.roster = ShiftRoster()
        receipts_dir = self.layout.relay_dir / "receipts"
        receipts_dir.mkdir(parents=True, exist_ok=True)
        self.relay = TrustedRelay(
            RELAY_AUTHORITY_NAME, self.relay_authority, self.store, receipts_dir
        )

        self.verifier = DeliveryFileVerifier(self.book, self.timeline).bind_root(self.root)
        self.station = HandoverStation(
            station_id=STATION_AUTHORITY_NAME,
            designated_receiver=NIGHT_SUCCESSOR,
            roster=self.roster,
            layout=self.layout,
            store=self.store,
            station_authority=self.station_authority,
            approver_authority=self.approver_authority,
            authority_book=self.book,
            verifier=self.verifier,
            timeline=self.timeline,
            relay=self.relay,
        )

        # 正常在线核验/借稿通道状态；交班文件通道走受托设备，不依赖它。
        self.normal_link_online = True

    def persona_authority(self, persona) -> object:
        return self.book[f"persona:{persona.persona_id}"]

    def set_normal_link_down(self) -> None:
        self.normal_link_online = False

    def plant_unauthorized_copies(self, sample_id: str) -> list[Path]:
        """投放两类未授权材料，供交班机隔离扫描处置。

        1. 旧值班间导出位的已授权样件私复制（换人后的未授权副本）；
        2. 投放区里的“整份全文合成声”及其越界清单（全文顶替件）。
        """

        planted: list[Path] = []

        # 1) 找到接班人受限空间里的权威 WAV，复制一份到原值班间导出位。
        authorized = list(self.layout.root.glob(f"rooms/*/*/restricted/{sample_id}.wav"))
        if authorized:
            copy_path = self.layout.duty_exports_dir / f"{sample_id}_duty-room-export.wav"
            shutil.copyfile(authorized[0], copy_path)
            try:
                import os

                os.chmod(copy_path, 0o600)
            except OSError:
                pass
            planted.append(copy_path)

        # 2) 有人把“原来可阅的全文”整体合成成一段声音并试图进入流转。
        draft = standard_draft()
        full_wav = self.layout.drop_zone_dir / "GAO-2026-014-v3-FULL-READING.wav"
        synthesize_reading_wav(
            full_wav,
            sample_id="ROGUE-FULL-TEXT-001",
            segment_id="GAO-2026-014#full-text",
            segment_text=draft.body,
        )
        fake_sidecar = self.layout.drop_zone_dir / "GAO-2026-014-v3-FULL-READING.manifest.json"
        self.store.write_json(
            fake_sidecar,
            {
                "sample_id": "ROGUE-FULL-TEXT-001",
                "scope": "full-text",
                "segment_id": "GAO-2026-014#full-text",
                "manuscript_no": draft.manuscript_no,
                "displayed_version": draft.version,
                "claim": "把可阅全文直接做成可转交流转音频",
                # 故意没有交班机/借稿台可验签的 MAC。
            },
        )
        planted.append(full_wav)
        return planted
