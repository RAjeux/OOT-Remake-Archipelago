# 0.10.4-alpha.18 — Restore shopkeepers when a shelf holds an Ice Trap

In some rooms, talking to the Goron shopkeeper, the Market apothecary or other
shopkeepers did nothing. This affected rooms where one of the player's own shop
shelves holds an Ice Trap.

All shopkeepers share one purchase event. Buying an Ice Trap makes that event
call another one, which plays the freezing effect. The game loads the events
listed for a conversation before starting it, and the freezing event was not
added to those lists. Every conversation without it waited forever, even when
the trap was in a different shop. A few shopkeepers already listed it natively,
so they kept working.

Preparing shop purchases now adds every event which they newly call to the
load list of each conversation using them. Rooms without such a purchase keep
the game's original lists.

The APWorld, network DLL, game bridge, settings, placements and save format
are unchanged. Update the launcher, save and close Zelda, then prepare the
**same `.apootrr`** again when requested. Continue with the same room and save;
no new YAML or generation is needed. Buying the Ice Trap still freezes Link as
intended.

A regression check covers two shopkeepers with different native lists, an
unrelated conversation which must not change, and a room without a trap. It
fails with the previous code.

A complete private rebuild of an affected room corrected nine child and adult
conversations. A scan of every event in that mod found no remaining missing
preload. With the same event data installed in that room, purchases completed
in the Market Potion Shop, Bazaar and Bombchu Shop. The Goron shop and the
remaining shopkeepers received the same correction, but were not yet confirmed
in game.
