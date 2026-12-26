# Archipelago native client

The Go library connects to Archipelago through WebSocket. The Windows host bridge is compiled in Triforce and looks up the active RomFS marker through its mod loader. It checks the SHA-256 of the library beside that mod's RomFS before loading it. Item delivery and saved flag updates run on Link's update thread.

Victory also observes the game's `Sequence_ToTitleFromGameClear` Bool write,
after the ending and credits. This passive observer only accepts the game-data
manager previously verified by the player hook. It reports to the durable Go
journal outside the host lifecycle lock, without accessing guest memory or
requiring another Link update. This covers the transition directly to the title
screen, when gameplay no longer updates. Rebuild the Triforce executable to
apply host bridge changes; an existing journal with `Won: false` is not proof
that the final boss was never defeated, and is not retroactively promoted.
The compiled host must contain `OOTRR-AP native game-clear hook 1`. Updated
launchers require this marker before allowing Play, including for previously
prepared rooms with an unchanged DLL. Preparing the same player file installs
the generic bridge and rebuilds an older host, preserving its room and saves.

The experimental `on_respawn` mode uses Triforce's native actor creation
request. The launcher checks for `OOTRR-AP native enemy respawn hook 1` when
validating the executable. At startup the bridge reads `enemies-v1.txt`
beside the active mod's `room-v1.txt`. A missing or malformed file leaves all
placements unchanged. Each LF-terminated ASCII line contains a decimal
placement hash, its seeded actor name and one to seven compatible alternatives.
The generator checks the map, height and actor parameters. The bridge checks
the current actor and the engine's registered names on the creation worker.
It preserves explicit game overrides and advances the rotation only when
the engine accepts a creation request. Restarting the process resets the
rotation. Waking a sleeping actor can reuse an existing instance. Hookshot's
retained build uses the seeded placements without the Triforce selector.

For a Windows x64 build, use Go with cgo enabled and a compatible x64 C compiler. The vendored modules allow an offline build.

    go build -mod=vendor -buildvcs=false -trimpath -ldflags="-s -w" -buildmode=c-shared -o archipelago.dll .
    python write_digest.py archipelago.dll

Ship the DLL and its corresponding digest header together. Changes to the digest or the bridge require a new local game build. The compiled game and its assets are produced on the player's PC.

The host must provide `hos_desired_language()`. The bridge uses the selected Triforce game language for automatic French or English runtime text; unsupported languages fall back to English. This does not change AP item IDs, slot names, or chat messages.

The embedded connection page also installs `ootrr_ap_menu.inc` beside `gpu/vk/vk_menu.cpp`, patched by `client/ootrr_triforce/menu_setup.py`. Rebuild the executable and renderer together. The renderer discovers the host's `ootrr_ap_menu16` export without changing Triforce's Vulkan host ABI. The tab is shown only for an active, verified AP runtime.

The DLL exports `AP_ConnectionInfo(char*, int)`, `AP_Connect(char*, char*, int, int)`, and `AP_Disconnect()`. The snapshot contains server, bound player/room, safe connection state/error codes, password-presence and automatic-connection flags, and the effective language. It never returns a password. Connect accepts password modes 0 (keep), 1 (replace and protect), or 2 (clear), and a startup-connection flag of 0 or 1. Network dialing and synchronization run asynchronously.

Connection changes retain the same client, profile lock, item history, saved cursor, and check journal. Only connection fields in `native-session.json` are replaced atomically; seed fields and unknown metadata are preserved. A cancelled connection cannot publish packets into its replacement session. DeathLink is cleared across disconnection because it is a live event.

The optional desktop window uses `control.go`, started after `AP_Start` acquires
the profile lock. Its authenticated HTTP service binds only to an ephemeral
`127.0.0.1` port. The per-process bearer in `connection-control.json` is protected
with Windows DPAPI; POSIX development uses file mode 0600. Browser origins,
proxy requests, malformed commands, and oversized bodies are rejected. The
service calls the same `connect`, `disconnect`, and `connectionInfo` methods as
the menu. No additional host export or renderer patch is needed for this
interface. Control-service startup failure is nonfatal to the game connection.

See [the desktop guide](../docs/CONNECTION-WINDOW.md) for the player workflow.
