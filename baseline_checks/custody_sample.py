"""对照样例：同稿两件副本、按次显示的保全与可回查处置。

与 `baseline_checks/offline_read.py` 一样，这是清柜端侧的窄样例，可在
`baseline/original` 上跑旧借阅样例、在本分支上跑此样例对照。
"""

from draft_drill.cabinet_demo import build_scenario
from draft_drill.custody import PreservationHoldBlocksDisposal, ReceivingLibraryNotEntitled

scenario = build_scenario()
cabinet = scenario.cabinet
routine = scenario.copy("copy-routine")
preserved = scenario.copy("copy-preserved")

# 两件同稿，但副本/交付/用途/期限各自独立。
assert routine.fact.manuscript_no == preserved.fact.manuscript_no
assert routine.copy_id != preserved.copy_id
assert routine.fact.retention_until_tick != preserved.fact.retention_until_tick

# 受保全副本不能直接清除；保全只约束该次显示对应的副本。
cabinet.end_reading(preserved.copy_id)
try:
    cabinet.dispose(preserved.fact, "delete")
except PreservationHoldBlocksDisposal:
    pass
else:
    raise AssertionError("A preserved copy was deleted directly")

# 无权接收保全数据的库不能用来谎报已妥善存放。
library = cabinet.libraries["LIB-PRES-NOT-ENTITLED"]
try:
    cabinet.dispose(
        preserved.fact,
        "relocate",
        destination_library_id=library.library_id,
        preservation_receipt=library.issue_preservation_receipt(preserved.copy_id),
    )
except ReceivingLibraryNotEntitled:
    pass
else:
    raise AssertionError("An unentitled library accepted preservation data")

# 普通件仍可正常到期删除，并留下可独立回查的窄回条。
cabinet.end_reading(routine.copy_id)
cabinet.clock.tick = routine.fact.retention_until_tick
receipt = cabinet.dispose(routine.fact, "delete")
assert cabinet.disposal_ledger.get(receipt.receipt_id) == receipt
assert cabinet.verify_receipt(receipt)

print("Two same-number copies are disposed independently; preservation stays per-display.")
