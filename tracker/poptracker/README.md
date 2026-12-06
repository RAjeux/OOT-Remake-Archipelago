# Ocarina of Time Remake — Archipelago PopTracker

Native-remake tracker pack for PopTracker **0.36.0**. French interface, 206 stable
item IDs, 1,239 source IDs, age and purchase filters, room-specific selection,
and native-save UAT tracking. [Instructions en français](README.fr.md).

In OOT Remake Archipelago **0.10.4-alpha.19 or later**, prepare your room and
choose **Home → PopTracker**. The launcher installs or updates the pack, creates
local maps and item icons, and starts the save companion. PopTracker must already
be installed; select its executable if it is not detected.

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
