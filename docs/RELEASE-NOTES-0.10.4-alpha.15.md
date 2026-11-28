# OOT Remake Archipelago 0.10.4 alpha 15: quiet dungeon-key tracking

The optional dungeon-key tracker uses nine journal entries to show small-key
and boss-key counts. Their unsaved states previously started at `NotReady`
and advanced to `Tracking` on loading a save. The game could treat this as new
quest activity and queue "New Event" cards for the dungeon names. The cards
then appeared together or later, when the HUD could display them.

Preparation now initializes only these nine unsaved counters directly at
`Tracking`. This removes their unnecessary activation transition. The journal,
key totals and boss-key checklists remain available. Native story quests and
their notifications keep their existing behavior. No saved state, inventory,
AP item or check ID, placement or generation rule changes.

The repair applies to newly prepared mods and compatible cached constructors.
Rooms without the tracker receive no tracker entries. Validation rejects
partial or unexpected tracker definitions before writing resources; repeating
the repair makes no additional changes.

The issue was reproduced in a private normal save-loading session, without
inputs or incoming items. A native comparison changes only the nine tracker
defaults. Loading, reloading and starting a fresh private game each passed a
45-second observation without the key cards. Journal counts of zero and one
matched the native key state, and player control returned normally.
Automated checks cover the exact scope, types, save indices, cache migration,
resource budgets and idempotence. These targeted checks are not a complete
playthrough of all quest sources.

Update the launcher, close Zelda and prepare the **same `.apootrr`** when
requested. Keep the same room and save; no new YAML or generation is needed.
The APWorld, native bridge and generation engine are unchanged. Held-item
framing from alpha 14, dungeon names and YAML import remain included.
