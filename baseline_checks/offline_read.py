"""随附短测 2：断线时已显示内容本地可读、不产生新交付（新开发线加路径引导）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draft_drill.model import DeskUnreachable
from draft_drill.world import DrillWorld

world = DrillWorld.standard()
grant = world.complete_loan()
shown = world.open_and_display(grant)
world.disconnect()
assert world.terminal.continue_reading(world.order.order_id).display_text == shown.display_text
try:
    world.open_and_display(grant)
except DeskUnreachable:
    pass
else:
    raise AssertionError("A disconnected desk created a fresh delivery")
assert len(world.desk.ledger.for_manuscript(world.order.manuscript_no)) == 1
print("An existing display remains readable locally without issuing a fresh delivery.")
