# 0.10.4-alpha.17 — Restore warp confirmations with timeless trade items

Playing a warp song could open the destination question, then return to play
without teleporting after choosing **Warp**. The shared adult-trade timer
check had been replaced with an empty wait when trade timers were disabled.
That removed the native return value which the teleportation event needs to
continue.

The timer checks now retain their native success return. Trade items remain
timeless, and teleportation continues through the game's existing event,
animation and destination handling. No new teleport command or forced player
state is introduced.

The APWorld, network DLL, game bridge, settings, placements and save format
are unchanged. Update the launcher, save and close Zelda, then prepare the
**same `.apootrr`** again when requested. Continue with the same room and save;
no new YAML or generation is needed.

Regression checks cover the native success/denial contract, unchanged void
timer checks, rejection of unexpected game data, and both native callers:
the shared flow for all six warp songs and Farore's Wind.

A private Triforce 0.8.5 test used a copy of the affected save, child Link,
the Fairy Ocarina and the real Requiem notes at Death Mountain Trail. With the
previous mod, confirming Warp returned to the same area. With only the native
success return restored, the same sequence arrived at Desert Colossus and
returned control normally. The audio engine was active for both runs. Other
song destinations and Farore's Wind have resource-level coverage; they were
not all played manually in this test.
