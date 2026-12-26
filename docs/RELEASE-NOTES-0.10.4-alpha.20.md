# 0.10.4-alpha.20 — Early items, enemy randomization and Gerudo rescues

## Updating an existing room

Save and close Zelda, update the launcher and choose **Install and prepare**
with the **same supported native `.apootrr`**. Rebuild Triforce and its
renderer when prompted. Keep your room and save. Existing placements,
location IDs and received items carry over. Triforce 1.0 keeps its Performance
and Gameplay tabs, with Archipelago before Debug when the mod is active.

For the generation changes below, install the matching **APWorld** on the
organizer's PC, restart Archipelago and generate a new room. Use the new
player file and a separate save for that room.

## New room options

**Early items** lets you request one copy of any of 15 items at a location
reachable from the start. For example, these settings keep the Kokiri Sword
in your world and allow any player to find your Bomb Bag.

```yaml
"Ocarina of Time Remake":
  shuffle_chests: all
  shuffle_kokiri_sword: true
  early_kokiri_sword: local
  early_bomb_bag: global
  hint_early_items: true
```

Each choice defaults to `"off"`. With `global`, the item can also land in
your own world. Delivery waits until someone collects it. Optional hints
identify one qualifying location per item for the finder and recipient.
Starting inventory can satisfy a request. Generation reports unavailable
items or insufficient reachable locations. See the [placement rules](OOTR-SETTINGS-COMPARISON.md#early-items)
and [starter YAML](../examples/Depart-facile.yaml).

**Gerudo Fortress** requires four rescues in `normal`, one in `fast` and
none in `open`. Enable `shuffle_gerudo_card: true` to put the pass in the
AP pool and turn the final required rescue into one check, independently of
other NPC rewards. Starting with the pass or choosing `open` disables the
shuffle. Receiving the pass early leaves the prisoners to rescue.

**Enemy randomization** replaces eligible ordinary enemies when
`enemy_randomizer: true`. Set `enemy_randomizer_mode` to `per_spawn` (default)
for a stable result at each spawn point or `by_type` for one replacement
per original species.
Experimental `on_respawn` cycles through compatible enemies already loaded
on the map when Triforce creates the actor again. Restarting resets the
sequence. Hookshot and spawns without alternatives keep the first result.
Bosses, scripted fights and protected rewards retain their original actors.
Older rooms keep their previous enemy selection. See the [example YAML](../examples/Ennemis-et-pass.yaml).

Opening **both the forest and Kakariko** skips the castle visit and removes
Zelda's Letter. Lake Hylia's underwater pickup
joins AP with supported NPC gifts, overworld or all ground pickups, or
`zora_fountain: open`. An open passage replaces Ruto's Letter with an empty
bottle in the pool. Shuffling dungeon chests now includes the submerged
left chest near the cage in Bottom of the Well.

## Playing and tracking

* After connecting in Triforce, choose **Options → Archipelago → Pending
  items → Receive all** at the title screen or while paused. Resume play to
  receive the queued items in order with one notification. Traps still
  apply. Later major items keep their presentations. Small pickups and short
  rewards such as Skulltula Tokens arrive in the background. **Save before
  quitting**, as a pickup can finish before the next autosave.
* Completed Gerudo cells no longer restart fights or repeat the pass reward.
  Older open fortresses retain their outstanding randomized check.
* Feeding the fish at Jabu now follows the shuffled entrance on first visits
  and returns. The Fire Temple Boss Key cell chest opens when its Goron has
  been removed. The Gold Skulltulas at the well's Like Like cage and the
  Spirit Temple metal fence leave their AP rewards within reach until
  collected, without an extra native token.
* Choose **Home → PopTracker** to install pack **0.4.0** once per game host.
  On Windows, **Play** then starts the local companion automatically.
  Tracking updates after the game saves. Room-specific manual marks stay
  separate from AP confirmations and never submit checks.
* PopTracker counts the locked doors left on each Gerudo Training Ground
  maze route. The Fire Temple hammer route accepts a spare key or a saved
  crossing. Adult access follows the route to the pedestal or a previous
  age change, even with a shuffled Master Sword. A visited scene without
  confirmation may appear blue for review.
  Enable purchases to see the Hyrule Field grotto scrub at both ages.
  The two submerged well chests require the water to be drained or the
  ocarina and Zelda's Lullaby. Older rooms can track the side chest locally
  without adding it to AP totals.

## Validation and known limits

Fourteen local Archipelago generations covered solo and mixed rooms,
early placements and hints, Gerudo rewards and skipped letters. Tests also
covered the portable builder, native game resources and both PopTracker
layouts. A local Triforce 1.0 test exercised a queue of 72 deliveries,
including 21 tokens and a trap, then checked the saved inventory after
restart. The Spirit Temple fence check reached a local server once and
stayed collected on return. The well Skulltula pickup was tested offline.

A player reported finishing the game successfully after the earlier fixes.
Server-side victory for that run remains unconfirmed. The new underwater
chest, repeat visits to rescued cells and live enemy rotation still need
in-game confirmation. Opening the Iron Boots chest in Ice Cavern can still
leave Sheik's sequence pending.
