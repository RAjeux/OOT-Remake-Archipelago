# Ocarina of Time Remake — Archipelago PopTracker

Native-remake tracker pack **0.4.2** for PopTracker **0.36.0**. French interface, 206 stable
item IDs, 1,240 source IDs, age and purchase filters, room-specific selection,
and native-save UAT tracking. [Instructions en français](README.fr.md).

Connect PopTracker's **AP** button to your slot for existing and new hints
in your world. Keep UAT active for reachability. Gold marks accessible hints,
blue-violet marks blocked hints and white means access needs confirmation.
On a shared pin, check the background behind each chest. Hover **HINTS**
or the region header for the check, item, recipient and access status.
Click **HINTS** to isolate those checks and right-click to page through
long lists. **TOUT** resets filters. The pack never spends hint points.

New rooms generated with alpha.21 exclude the small stone switch blocks.
Older rooms retain their original location IDs. For the two Jabu-Jabu checks,
collect the loose pickups on the south ledge and beside the activated switch.

In OOT Remake Archipelago **0.10.4-alpha.19 or later**, prepare your room and
choose **Home → PopTracker**. The launcher installs or updates the pack, creates
local maps and item icons, and starts the save companion. PopTracker must already
be installed; select its executable if it is not detected.

Starting with alpha.20 on Windows, use **Home → PopTracker** once
per game host. After that, **Play** starts the save companion in the background.
You can open or reopen PopTracker directly while the mod is running. The
companion exits when the mod is inactive and no tracker has been connected
for 90 seconds. When starting Zelda outside the launcher or using alpha.19,
use **Home → PopTracker** each session.

The portable ZIP can also be installed through PopTracker or copied to `packs`.
Its AP backend is observation-only. Source-checkout users can launch the same
companion with:

```powershell
.\.venv\Scripts\python.exe tools/poptracker.py --launch
```

This opens PopTracker and starts a read-only UAT server on loopback port 65399.
It follows the active room profile, not a hardcoded seed. It reads completed
saves, never process memory, and never writes saves, inventory or AP checks.
Without authoritative local logic, accessibility is shown as unconfirmed blue.
With a shuffled Master Sword, adult routes become available when child Link
can reach the pedestal or the save records a previous trip to the adult era.
Each check still requires its own equipment. The inventory shows the sword
only after Link receives it.

Enable **ACHATS** to see **HF Deku Scrub Grotto** at both ages. Its marker
turns green as soon as your current gear lets you complete all the steps.
If you haven't read the note near the grotto yet, read it as adult Link,
then return as a child to make the purchase.

The two submerged well chests require the ocarina and Zelda's Lullaby unless
the inner water has already been drained. In older rooms the side chest may
still be a vanilla reward. Its local marker reads the save and never changes AP totals.

Player-confirmed corrections are scoped to one room in its local
`poptracker-review.json`. Local completion marks, blocked access and requests
for inspection survive save updates. Declared completions are counted separately
from AP-confirmed checks and never submit checks to Archipelago.
The launcher privately builds geographic maps, dungeon floors and native item icons from the
configured local game files. Near-coincident checks share a marker; unpositioned
events stay in an explicit tray. Regional headers explain empty or filtered views.
Progressive items use the game's distinct artwork for each tier. Original
pictograms remain a fallback when no exact native icon has been identified.

Code and portable navigation illustrations are GPL-3.0-or-later. The portable
ZIP and source pack contain no extracted game artwork. The standalone launcher
keeps generated maps and icons in the profile's private LocalAppData cache;
source-checkout tools use ignored build directories on the player's PC.
No secrets, room placements or player saves ship with either pack.
See [ATTRIBUTION.md](ATTRIBUTION.md).
