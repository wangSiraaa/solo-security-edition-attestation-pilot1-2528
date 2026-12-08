from draft_drill.world import DrillWorld

world = DrillWorld.standard()
grant = world.complete_loan()
shown = world.open_and_display(grant)
records = world.desk.ledger.for_manuscript(world.order.manuscript_no)
assert records == [shown.delivery]
assert shown.delivery.state_generation == shown.verification.state_generation
assert shown.delivery.content_sha256 == world.draft.content_sha256
print("The displayed version and its attested generation are bound in the delivery ledger.")
