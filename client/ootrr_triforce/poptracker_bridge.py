"""Loopback-only UAT server for read-only native save tracking in PopTracker."""
import argparse
import asyncio
import hashlib
from http import HTTPStatus
import json
import os
from pathlib import Path
import re
import time

from websockets.legacy.server import serve
from websockets.exceptions import ConnectionClosed
from .catalog import ITEM_IDS, LOCATION_IDS
from .poptracker_state import read_snapshot, SnapshotError

APP = "ootrr-poptracker"
PORT = 65399
REGION_MAPS = {
    "KokiriForest": "kokiri", "LostWood": "woods", "SacredForestMeadow": "meadow",
    "InsideTheDekuTree": "deku", "ForestTemple": "forest", "HyruleField": "field",
    "LonLonRanch": "ranch", "Market": "market", "HyruleCastle": "castle", "TempleOfTime": "time", "TimeTemple": "time",
    "KakarikoVillage": "kakariko", "Graveyard": "graveyard", "DeathMountainTrail": "trail",
    "GoronCity": "goron", "DeathMountainCrater": "crater", "DodongoCavern": "dodongo",
    "FireTemple": "fire", "BottomOfTheWell": "well", "ShadowTemple": "shadow",
    "ZoraRiver": "river", "ZoraDomain": "domain", "ZoraFountain": "fountain", "LakeHylia": "lake",
    "InsideJabuJabuBelly": "jabu", "IceCavern": "ice", "WaterTemple": "water",
    "GerudoValley": "valley", "GerudoFortress": "fortress", "ThievesHideout": "hideout",
    "HauntedWasteland": "wasteland", "HountedWasteland": "wasteland", "DesertColossus": "colossus", "SpiritTemple": "spirit",
    "GerudoTrainingGround": "training", "InsideGanonCastle": "ganon", "GanonTower": "ganon", "GanonCastle": "ganon",
    "CrumblingGanonCastle": "ganon", "FinalBattleField": "ganon", "GanonStage": "ganon", "GohmaStage": "deku",
    "DodongoStage": "dodongo", "MorphaStage": "water",
}


def _base_path(base):
    return (Path(base) if base is not None else
            Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / "OOTRR-Archipelago")


def base_key(base=None):
    """Identify a local profile namespace without exporting its private path."""
    return hashlib.sha256(os.path.normcase(str(_base_path(base).resolve())).encode("utf-8")).hexdigest()


def native_game_active(base):
    """Only the running Windows mod holds this profile's presence file exclusively."""
    if os.name != "nt":
        return False
    import _winapi
    try:
        parent = _base_path(base).resolve()
        marker = json.loads((parent / "last-profile.json").read_bytes())
        root = Path(marker["root"])
        if root.parent != parent or not re.fullmatch(r"[a-f0-9]{64}", root.name) or root.resolve() != root:
            return False
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return False
    # OPEN_EXISTING and full sharing (read, write, delete) never create or retain a lock.
    try:
        handle = _winapi.CreateFile(str(root / "native-active.lock"), _winapi.GENERIC_READ,
                                    7, 0, _winapi.OPEN_EXISTING, 0, 0)
    except OSError as error:
        return error.winerror in (32, 33)
    _winapi.CloseHandle(handle)
    return False


def variables_for_state(state):
    """Use stable AP IDs; never expose a server address, password or placements."""
    result = {"ootrr_ready": state is not None, "ootrr_profile_id": "", "ootrr_room": "", "ootrr_slot": "",
              "ootrr_player": 0, "ootrr_map": "", "ootrr_region": "", "ootrr_age": "unknown",
              "ootrr_rupees": 0, "ootrr_hearts": 0, "ootrr_caption": "", "ootrr_saved_at": "",
              "ootrr_entrances": {}, "ootrr_local_well": {},
              "ootrr_status": "ready" if state is not None else "unavailable", "ootrr_error": ""}
    for ident in ITEM_IDS.values():
        result["ootrr_item_" + str(ident)] = 0
    for ident in LOCATION_IDS.values():
        for prefix in ("enabled", "location", "marked", "visited", "reach_child", "reach_adult"):
            result["ootrr_" + prefix + "_" + str(ident)] = False
    if state is None:
        return result
    for name, count in state["items"].items():
        if name in ITEM_IDS:
            result["ootrr_item_" + str(ITEM_IDS[name])] = count
    stats = state.get("stats") or {}
    # One UI bottle counter represents every bottle, regardless of contents.
    bottles = stats.get("bottles", [])
    result["ootrr_item_" + str(ITEM_IDS["Bottle"])] = sum(1 for b in bottles if b.get("stock", 1))
    for location in state["locations"].values():
        suffix = str(location["id"])
        for prefix, field in (("enabled", "enabled"), ("location", "checked"), ("marked", "marked_done"), ("visited", "visited_unconfirmed"),
                              ("reach_child", "reachable_child"), ("reach_adult", "reachable_adult")):
            value = location.get(field)
            if prefix == "marked":
                value = value is True
            # Missing logic remains unknown (nil), never a fabricated green.
            result["ootrr_" + prefix + "_" + suffix] = value
    map_name = state.get("map_name") or ""
    region = REGION_MAPS.get(map_name.removesuffix("_Child").removesuffix("_Adult").removesuffix("_Alternative"), "")
    if not region:
        for native, slug in REGION_MAPS.items():
            if map_name.startswith(native):
                region = slug
                break
    result.update(ootrr_profile_id=state["room_token"], ootrr_room=state["room"], ootrr_slot=state["slot"], ootrr_player=state["player"],
                  ootrr_map=map_name, ootrr_region=region, ootrr_age=state["age"],
                  ootrr_rupees=stats.get("rupees", 0), ootrr_hearts=stats.get("max_hearts", 0),
                  ootrr_caption=state.get("caption") or "", ootrr_saved_at=state.get("caption") or "",
                  ootrr_entrances=state.get("entrances", {}), ootrr_local_well=state.get("local_well", {}))
    return result


class SaveBridge:
    def __init__(self, base=None, *, interval=2.0, idle_timeout=90.0, reader=read_snapshot, send_timeout=2.0):
        self.base, self.interval, self.idle_timeout, self.reader = base, interval, idle_timeout, reader
        self.base_key = base_key(base)
        self.send_timeout = send_timeout
        self.clients = set()
        self.variables = variables_for_state(None)
        self.sequence = int(time.time() * 1000)
        self.last_client = time.monotonic()
        self.refresh_pending = False
        self.refresh_lock = asyncio.Lock()
        self.error_type = None
        self.stop = asyncio.Event()

    def packet(self, values=None):
        return [{"cmd": "Var", "name": name, "value": value}
                for name, value in (self.variables if values is None else values).items()]

    async def send(self, client, encoded):
        """One stalled local consumer must not stop save polling for everyone."""
        try:
            await asyncio.wait_for(client.send(encoded), timeout=self.send_timeout)
            return True
        except (asyncio.TimeoutError, ConnectionClosed, OSError):
            self.clients.discard(client)
            self.last_client = time.monotonic()
            try:
                await asyncio.wait_for(client.close(code=1013, reason="Tracker client is not reading"), timeout=.5)
            except (asyncio.TimeoutError, ConnectionClosed, OSError):
                pass
            return False

    async def refresh_if_idle(self):
        # A first connection and a launcher health probe may arrive together.
        async with self.refresh_lock:
            if self.refresh_pending:
                await self.update()
                self.refresh_pending = False

    async def health(self, path, headers):
        if path != "/health":
            return None
        await self.refresh_if_idle()
        body = json.dumps({"app": APP, "version": 1, "pid": os.getpid(),
                           "base_key": self.base_key,
                           "ready": bool(self.variables.get("ootrr_ready")), "clients": len(self.clients),
                           "status": self.variables["ootrr_status"], "error": self.variables["ootrr_error"]}).encode()
        return HTTPStatus.OK, [("Content-Type", "application/json"), ("Content-Length", str(len(body))),
                               ("Cache-Control", "no-store")], body

    async def handler(self, websocket):
        self.last_client = time.monotonic()
        await self.refresh_if_idle()
        self.clients.add(websocket)
        try:
            if not await self.send(websocket, json.dumps([{"cmd": "Info", "protocol": 0, "name": "OoT Remake sauvegarde",
                                                           "version": "0.1.0", "features": []}])):
                return
            async for raw in websocket:
                try:
                    packet = json.loads(raw)
                    if (not isinstance(packet, list) or len(packet) > 16
                            or any(not isinstance(c, dict) or not isinstance(c.get("cmd"), str) for c in packet)):
                        raise ValueError()
                    if any(c["cmd"] == "Sync" for c in packet):
                        if not await self.send(websocket, json.dumps(self.packet(), ensure_ascii=False)):
                            return
                except (ValueError, TypeError):
                    await websocket.close(code=1003, reason="Invalid UAT packet")
        except ConnectionClosed:
            pass
        finally:
            self.clients.discard(websocket)
            self.last_client = time.monotonic()

    async def update(self):
        try:
            state = await asyncio.to_thread(self.reader, self.base)
            if state is None:
                raise SnapshotError("The native save is not available yet.", "save_unavailable")
            fresh = variables_for_state(state)
            self.error_type = None
        except (SnapshotError, OSError, ValueError, KeyError, TypeError) as error:
            # Keep the last good draft identifiable while its health is stale.
            # A later valid room snapshot resets every catalogue variable.
            fresh = dict(self.variables)
            code = error.code if isinstance(error, SnapshotError) else "read_error"
            fresh.update(ootrr_ready=False, ootrr_status="saving" if code == "save_changing" else "unavailable",
                         ootrr_error=code)
            self.error_type = type(error).__name__
        changed = {key: value for key, value in fresh.items() if key not in self.variables or self.variables[key] != value}
        self.sequence += 1
        fresh.pop("ootrr_snapshot", None)
        # Snapshot is always last. All variables are cached before Lua is notified.
        changed["ootrr_snapshot"] = self.sequence
        fresh["ootrr_snapshot"] = self.sequence
        self.variables = fresh
        if self.clients:
            encoded = json.dumps(self.packet(changed), ensure_ascii=False)
            await asyncio.gather(*(self.send(client, encoded) for client in tuple(self.clients)))

    async def run(self, port=PORT):
        await self.update()
        async with serve(self.handler, "127.0.0.1", port, origins=[None], process_request=self.health,
                         max_size=65536, max_queue=8, ping_interval=20, close_timeout=2):
            while not self.stop.is_set():
                if (self.idle_timeout and not self.clients and time.monotonic() - self.last_client > self.idle_timeout
                        and not native_game_active(self.base)):
                    return
                try:
                    await asyncio.wait_for(self.stop.wait(), timeout=self.interval)
                except asyncio.TimeoutError:
                    if self.clients:
                        await self.update()
                    else:
                        self.refresh_pending = True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--interval", type=float, default=2.0)
    parser.add_argument("--idle-timeout", type=float, default=90.0)
    parser.add_argument("--once", action="store_true", help="Print a sanitized save summary and exit")
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535 or not 0.25 <= args.interval <= 60:
        parser.error("Invalid local port or polling interval")
    if args.once:
        state = read_snapshot(args.base)
        print(json.dumps({key: state.get(key) for key in ("slot", "map_name", "age", "caption", "checked_count", "selected_count")}, ensure_ascii=False, indent=2))
        return 0
    try:
        asyncio.run(SaveBridge(args.base, interval=args.interval, idle_timeout=args.idle_timeout).run(args.port))
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
