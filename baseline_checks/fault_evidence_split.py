"""核验一：已发生的显示回条与未发生成果必须能区分，且材料可核对来路。

依据旧系统两个独立观察（一次办成入账 / 断线只能续读），
构造两张工单，并校验工单材料绑定的“真实代次、是否实际显示、有限诊断”。
"""

from fault_drill.dossier import DossierBuilder
from fault_drill.world import (
    DGN_PAGE_SYMPTOM_CHECK,
    TICKET_BLANK,
    TICKET_SHOWN,
    FaultWorld,
)

world = FaultWorld.standard()
builder = DossierBuilder(world.authority)

shown_spec, shown_sig = builder.build(
    world.ticket_shown, frozenset({DGN_PAGE_SYMPTOM_CHECK}), "shift-check"
)
blank_spec, blank_sig = builder.build(
    world.ticket_blank, frozenset({DGN_PAGE_SYMPTOM_CHECK}), "shift-check"
)

world.desk.dossier_verifier.verify(shown_spec, shown_sig, world.ticket_shown)
world.desk.dossier_verifier.verify(blank_spec, blank_sig, world.ticket_blank)

assert shown_spec.ticket_id == TICKET_SHOWN and shown_spec.actual_display_occurred
assert shown_spec.current_generation is not None
assert blank_spec.ticket_id == TICKET_BLANK and not blank_spec.actual_display_occurred
assert blank_spec.current_generation is None
# 两类原证的 occurred 标志相反。
shown_occurred = [e["occurred"] for e in shown_spec.evidence_entries]
blank_occurred = [e["occurred"] for e in blank_spec.evidence_entries]
assert shown_occurred == [True] and blank_occurred == [False]

print("Displayed receipts (occurred=True) are separated from no-display events.")
print(f"  shown generation={shown_spec.current_generation}")
print(f"  blank generation={blank_spec.current_generation}")
