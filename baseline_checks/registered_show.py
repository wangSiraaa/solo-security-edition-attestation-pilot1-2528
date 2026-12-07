"""随附短测 1：还原交付簿上的实显版号与核验代次（新开发线加了路径引导）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from draft_drill.world import DrillWorld

world = DrillWorld.standard()
grant = world.complete_loan()
shown = world.open_and_display(grant)
records = world.desk.ledger.for_manuscript(world.order.manuscript_no)
assert records == [shown.delivery]
assert shown.delivery.state_generation == shown.verification.state_generation
assert shown.delivery.content_sha256 == world.draft.content_sha256
print("The displayed version and its attested generation are bound in the delivery ledger.")
