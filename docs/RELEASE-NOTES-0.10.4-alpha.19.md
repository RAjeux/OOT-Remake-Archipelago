# 0.10.4-alpha.19 — PopTracker and Triforce completion

The launcher's Home page now opens **PopTracker**, installs or updates the
OoT Remake pack and starts its local save companion. PopTracker itself must
already be installed. If it is not detected, select its executable once when
opening it. Python and the tracker tools are included in the launcher.

The pack offers a map for each area, dungeon floors, separate inventory views,
child/adult filters, optional purchases and completed checks, and compact/full
layouts. Its selected checks and access rules come from the prepared player
file, including shuffled entrances and dungeon-item settings. Actual maps and
item icons are generated locally from the player's own game files. The portable
pack contains original navigation artwork; extracted game images are not
distributed.

The companion reads saves and the AP journal. It does not collect items, send
checks, expose reward placements or change game saves. Its location and inventory
update after the game saves. Different host/profile namespaces cannot silently
reuse the same local companion.

An access correction translates Bombchus currently in the native pouch into
the corresponding logic capability. Certain checks, including Ganon's Tower
Boss Key Chest, could previously remain red despite sufficient equipment when
shops were shuffled. A past pickup with no Bombchus remaining does not gain
this capability.

Triforce now captures the native game-clear transition after the ending and
credits even when Link never updates again before the title screen. The durable
AP journal keeps victory across a restart or disconnection. The launcher checks
for this observer in the compiled game and requests a rebuild of older hosts.
This completion change is validated for Triforce; Hookshot remains experimental.
It does not infer a past victory from a pre-ending save.

The release also includes the prepared Saria bridge gift correction when story
scenes are skipped, and keeps hanging Skulltula rewards visible and collectible
without replacing their native token collection components.

Update the launcher, save and close Zelda, then choose **Install and prepare**
with the **same supported native `.apootrr`**. Preparation updates the resources
and rebuilds Triforce when needed. The room, placements, AP IDs, save and received
items remain compatible; a new YAML or room is not required. Use this launcher
for subsequent preparations so older bundled code is not reinstalled.

Validation includes 17 real-engine YAML tracker configurations, the real
PopTracker Lua/renderer in full and compact variants, a private native-map pack,
27 official local AP generations, Rust source and a fresh WASM, native-resource
reward checks, C host models and Go socket/journal tests. These establish the
tested cases and do not constitute a complete playthrough of every settings
combination. See [testing](TESTING.md) and [coverage](TEST-COVERAGE.md).
