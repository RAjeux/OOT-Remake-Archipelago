# 0.10.4-alpha.16 — Keep the HUD visible during shop reconciliation

The internal check for previously consumed shop stock used a main game event.
It runs again after a map change, so its short queued-write barriers could
briefly hide the HUD even when no item was received.

Ordinary `OOTRR_APShopTracking` checks now run as a native secondary event. Its
dedicated settings reuse the game's subevent behavior and priority which keeps
a main event from rejecting it. If skipped story gifts still need to be given,
the same program first runs as a native main event: its waits preserve the
order of progressive upgrades and saved effects. Completed gifts no longer
require this foreground route on later zone entries.

The reconciliation program, loading boundaries and saved shop flags are
unchanged. Ordinary presentations and reward restoration keep their existing
settings. No HUD state is forced or rewritten.

The bridge waits for this background job's explicit completion before accepting
another AP grant or applying DeathLink. Rejected requests do not hold delivery;
loading, death and changed gameplay contexts invalidate the hold normally.
The APWorld, network DLL, item placements and room format are unchanged.
Update the launcher, save and close Zelda, then prepare the **same `.apootrr`**
when requested. Continue with the same room and save; no new YAML or generation
is needed.

Automated checks cover the exact registration, resource budgets, unchanged
native and restoration rows, repeat preparation, shop stock reconciliation and
the startup-only route with no shops selected.

A private Triforce 0.8.4 comparison reproduced the extra HUD disappearance
with the previous settings. The final component kept the HUD visible after
its initial appearance across 220 captured images. Tests compiling the actual
bridge helpers cover pending DeathLink, natural death, rejected requests,
completion, loading boundaries and resuming the next receipt.

Native startup checks also cover a personal heart container and rupee, two
successive bomb-bag upgrades, their saved source flags and reloading without
giving those rewards again. Missing gifts use the foreground route; subsequent
checks return to the background route.
