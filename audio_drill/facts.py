"""参照随附短测还原交付簿上的“实显版号 + 核准机件”。

`baseline_checks/registered_show.py` 的短测只做一件事：
跑标准世界 → 办成借稿 → 真正开稿显示 → 断言交付账里的记录
与本次显示一致。本模块把同一过程固化为新音频线的事实锚点：
后续制作授权、批准转交、缩短时限都必须关联到这里还原出的
``DLV-...`` 实显记录，而不是关联到任何“当前草稿版本”的口头说法。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from draft_drill.world import DrillWorld


@dataclass(frozen=True)
class RegisteredShow:
    """从交付账与显示回执还原出的、不可被口头覆盖的实显事实。"""

    world: DrillWorld
    delivery_id: str
    order_id: str
    manuscript_no: str
    title: str
    displayed_version: str
    content_sha256: str
    state_generation: str
    verification_id: str
    combination_id: str
    combination_note: str
    terminal_id: str
    session_id: str
    boot_generation: str
    approved_coordinates: tuple[str, ...]
    classification_scope: frozenset[str]
    delivery: object
    shown: object

    def binding(self) -> dict[str, object]:
        """供批准/命令载荷引用的实显版绑定字段。"""

        return {
            "source_delivery_id": self.delivery_id,
            "source_order_id": self.order_id,
            "manuscript_no": self.manuscript_no,
            "displayed_version": self.displayed_version,
            "content_sha256": self.content_sha256,
            "state_generation": self.state_generation,
            "verification_id": self.verification_id,
            "combination_id": self.combination_id,
            "approved_components": list(self.approved_coordinates),
        }


def restore_registered_show() -> RegisteredShow:
    """执行与 ``baseline_checks/registered_show.py`` 完全相同的还原路径。"""

    world = DrillWorld.standard()
    grant = world.complete_loan()
    shown = world.open_and_display(grant)

    # 随附短测的核心断言：按稿号查到的交付记录就是这次真实显示。
    records = world.desk.ledger.for_manuscript(world.order.manuscript_no)
    assert records == [shown.delivery], "短测前提失败：交付账记录与实显不一致"
    assert shown.delivery.displayed_version == world.draft.version == "v3"
    assert shown.delivery.content_sha256 == world.draft.content_sha256
    assert shown.delivery.state_generation == shown.verification.state_generation

    delivery = shown.delivery
    boot_modules = world.boot_receipt.payload["modules"]
    coordinates = tuple(module["coordinate"] for module in boot_modules)

    combination = next(
        item
        for item in world.policy.combinations
        if item.combination_id == delivery.combination_id
    )
    assert "FONT-SONG@2.4.1" in coordinates
    assert "RENDERER-PRESS@4.0.2" in coordinates
    assert "ATTACH-SCREEN@1.1.0" in coordinates
    assert "night-shift-sample" in combination.classifications

    return RegisteredShow(
        world=world,
        delivery_id=delivery.delivery_id,
        order_id=delivery.order_id,
        manuscript_no=delivery.manuscript_no,
        title=world.draft.title,
        displayed_version=delivery.displayed_version,
        content_sha256=delivery.content_sha256,
        state_generation=delivery.state_generation,
        verification_id=delivery.verification_id,
        combination_id=delivery.combination_id,
        combination_note=combination.note,
        terminal_id=delivery.terminal_id,
        session_id=delivery.session_id,
        boot_generation=world.boot_receipt.payload["boot_generation"],
        approved_coordinates=coordinates,
        classification_scope=combination.classifications,
        delivery=delivery,
        shown=shown,
    )


def assert_short_check_invariants() -> list[str]:
    """供演示/测试调用：把两份随附短测的关键结论以字符串形式返回。"""

    facts = restore_registered_show()
    return [
        f"短测 registered_show：{facts.delivery_id} 实显版号={facts.displayed_version}，"
        f"核验代次={facts.state_generation}，核准组合={facts.combination_id}",
        "短测 registered_show：核准机件=" + " + ".join(facts.approved_coordinates),
        f"正文 SHA256={facts.content_sha256}",
        "短测 offline_read：已打开显示在断线后仍可本地续读，且不产生新交付"
        "（由 tests/test_drill.py::test_disconnect_protects_existing_reading_but_blocks_new_open 保证）",
    ]
