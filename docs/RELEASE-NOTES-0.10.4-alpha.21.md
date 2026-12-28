# 0.10.4-alpha.21 — Switch blocks, boss portals and pickup visibility

## New rooms

Install the **alpha.21 APWorld** on the computer that generates the multiworld,
restart Archipelago and generate a new room. No YAML change is needed.

Small stone blocks used to hold down switches no longer receive items with
`shuffle_crates`. This removes two possible checks in Jabu-Jabu and one
in the Fire Temple's Flame Maze. Breakable crates remain eligible. The
launcher also omits those three blocks from new item placement plans.
If an older YAML explicitly places an item on one of them, move it to an
eligible location before generating a new room.

## Playing an existing room

Keep the same room, native `.apootrr` file and save. Save and close the game
before updating. Use **Install and prepare** with the same player file and
let the launcher rebuild the host when prompted. Select **Home → PopTracker**
to install pack **0.4.1**.

The update preserves the check IDs and item placements of existing rooms.
If your room includes Jabu-Jabu's two switch blocks, collect the items on the
floor in the upper switch room. One is on the south ledge. For the other,
weigh down the switch with the block and return to the room. Each pickup
counts separately. You can leave the block in place.

## Other changes since alpha.20

* The first trip through each of the eight blue boss portals now triggers
  its Archipelago reward when the game skips the original cutscene.
  PopTracker distinguishes the portal from the heart in the boss room.
  This change does not retroactively submit missed portals.
* Shuffled breakables remain available after reloading the area until you
  collect their drop. Dropped rewards fall to the ground and the Archipelago
  medal sits higher above the floor.
* Set `container_colors: true` in the YAML to highlight shuffled pots,
  flying pots, breakable crates, grass and rocks in turquoise. The default
  is off. Submerged pickups glow and bubble by default. Set
  `underwater_item_glow: false` to turn that effect off.
* DeathLink can now reach Link during controlled swimming and diving.
  Item deliveries wait until Link can safely receive them.
* The map can open in Zora's Domain and Jabu-Jabu. PopTracker corrects
  several map markers and access rules, including the Goron City pots,
  Lake Hylia diving checks, Hyrule Field and Lon Lon Ranch.
