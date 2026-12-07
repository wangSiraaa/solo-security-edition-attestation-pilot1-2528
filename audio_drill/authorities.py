"""演练各角色的本地 HMAC 签发者与验签名册。

沿用 ``draft_drill.security`` 的虚构本地证明边界：这些密钥只防止
演练消息被随手改坏，不是真实 TPM / 硬件证明，也不防御本机管理员。
"""

from __future__ import annotations

from draft_drill.security import LocalHmacAuthority

from .model import Persona

AUDIO_DESK_KEY = b"audio-drill-sample-production-desk-key-2528"
STATION_KEY = b"audio-drill-handover-station-key-2528"
APPROVER_KEY = b"audio-drill-approver-key-2528"
RELAY_KEY = b"audio-drill-trusted-relay-key-2528"

AUDIO_DESK_AUTHORITY_NAME = "audio-loan-desk"
STATION_AUTHORITY_NAME = "HO-STATION-01"
APPROVER_AUTHORITY_NAME = "APPROVER-ZHOU"
RELAY_AUTHORITY_NAME = "TRUSTED-RELAY-03"

READER = Persona(
    persona_id="READER-YU",
    display_name="阅稿员·余砚",
    role="reader",
    machine_id="VT-DRILL-014",
)
APPROVER = Persona(
    persona_id="APPROVER-ZHOU",
    display_name="馆方值班批准人·周馆",
    role="approver",
    machine_id="GOV-DESK-01",
)
NIGHT_SUCCESSOR = Persona(
    persona_id="NIGHT-HEIR-02",
    display_name="晚班接班员·程夜",
    role="night-successor",
    machine_id="HT-NIGHT-02",
)
OUTSIDER = Persona(
    persona_id="OUTSIDER-09",
    display_name="未经交班人员·贾某",
    role="outsider",
    machine_id="HT-OTHER-09",
)

# 机器 → 房间（虚拟拓扑：原值班间 / 接班点 / 馆方 / 未授权端点）。
MACHINE_ROOMS = {
    "VT-DRILL-014": "ROOM-DAY-01",
    "GOV-DESK-01": "ROOM-GOV-01",
    "HT-NIGHT-02": "ROOM-NIGHT-02",
    "HT-OTHER-09": "ROOM-OTHER-09",
    "HO-STATION-01": "ROOM-LIBRARY-STAGING",
}


def persona_authority(persona: Persona) -> LocalHmacAuthority:
    return LocalHmacAuthority(
        f"persona:{persona.persona_id}",
        f"fictional-persona-key::{persona.persona_id}::2528".encode("utf-8"),
    )


def build_authority_book() -> dict[str, LocalHmacAuthority]:
    """返回按 SignedMessage.authority 名索引的验签名册。"""

    book: dict[str, LocalHmacAuthority] = {
        AUDIO_DESK_AUTHORITY_NAME: LocalHmacAuthority(
            AUDIO_DESK_AUTHORITY_NAME, AUDIO_DESK_KEY
        ),
        STATION_AUTHORITY_NAME: LocalHmacAuthority(STATION_AUTHORITY_NAME, STATION_KEY),
        APPROVER_AUTHORITY_NAME: LocalHmacAuthority(
            APPROVER_AUTHORITY_NAME, APPROVER_KEY
        ),
        RELAY_AUTHORITY_NAME: LocalHmacAuthority(RELAY_AUTHORITY_NAME, RELAY_KEY),
    }
    for persona in (READER, APPROVER, NIGHT_SUCCESSOR, OUTSIDER):
        authority = persona_authority(persona)
        book[authority.name] = authority
    return book
