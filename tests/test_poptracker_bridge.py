"""Read-only UAT transport, reset and freshness tests on a private loopback port."""
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))
from websockets.legacy.client import connect
from websockets.legacy.server import serve
from ootrr_triforce.catalog import ITEM_IDS, LOCATION_IDS
from ootrr_triforce import poptracker_bridge
from ootrr_triforce.poptracker_bridge import SaveBridge, variables_for_state, base_key, native_game_active, APP
from ootrr_triforce.poptracker_state import SnapshotError
from ootrr_triforce.save_bridge import exclusive


def snapshot():
    return {"room_token": "1" * 64, "room": "test-room", "slot": "Test", "player": 1,
            "map_name": "TimeTemple_Child", "age": "child", "caption": "2026-01-01 12:00:00",
            "items": {"Progressive Hookshot": 2, "Bottle": 1},
            "stats": {"rupees": 45, "max_hearts": 5,
                      "bottles": [{"slot": "A", "content": "Bug"}, {"slot": "B", "content": "Empty"}]},
            "entrances": {"Deku Tree": "Bottom of the Well"},
            "locations": {"KF Kokiri Sword Chest": {"id": LOCATION_IDS["KF Kokiri Sword Chest"], "enabled": True,
                           "checked": False, "reachable_child": True, "reachable_adult": None,
                           "visited_unconfirmed": False}}}


class FlattenTests(unittest.TestCase):
    def test_player_mark_is_separate_from_archipelago_check_proof(self):
        state = snapshot()
        row = state["locations"]["KF Kokiri Sword Chest"]
        row["marked_done"] = True
        values = variables_for_state(state)
        suffix = str(row["id"])
        self.assertFalse(values["ootrr_location_" + suffix])
        self.assertTrue(values["ootrr_marked_" + suffix])
        self.assertFalse(variables_for_state(None)["ootrr_marked_" + suffix])
    def test_namespace_identity_resolves_aliases_and_never_contains_the_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            identity = base_key(base / "private-player")
            self.assertRegex(identity, r"^[0-9a-f]{64}$")
            self.assertEqual(identity, base_key(base / "child/../private-player"))
            self.assertNotEqual(identity, base_key(base / "hosts/hookshot/private-player"))
            self.assertNotIn("private-player", identity)
            if os.name == "nt":
                self.assertEqual(identity, base_key(str(base / "private-player").upper()))
            with patch.dict(os.environ, LOCALAPPDATA=temporary):
                self.assertEqual(base_key(), base_key(base / "OOTRR-Archipelago"))

    def test_native_inventory_and_bottle_contents_do_not_hide_owned_bottles(self):
        value = variables_for_state(snapshot())
        self.assertEqual(value["ootrr_item_" + str(ITEM_IDS["Bottle"])], 2)
        self.assertEqual(value["ootrr_item_" + str(ITEM_IDS["Progressive Hookshot"])], 2)
        self.assertEqual(value["ootrr_region"], "time")
        self.assertEqual(value["ootrr_player"], 1)
        self.assertEqual(value["ootrr_entrances"], snapshot()["entrances"])

    def test_new_profile_and_unavailable_save_clear_every_catalogue_entry(self):
        value = variables_for_state(None)
        self.assertFalse(value["ootrr_ready"])
        self.assertEqual(value["ootrr_profile_id"], "")
        for field in ("ootrr_room", "ootrr_slot", "ootrr_map", "ootrr_region", "ootrr_caption", "ootrr_saved_at"):
            self.assertEqual(value[field], "")
        self.assertEqual(value["ootrr_entrances"], {})
        self.assertEqual(value["ootrr_age"], "unknown")
        for ident in LOCATION_IDS.values():
            self.assertFalse(value["ootrr_enabled_" + str(ident)])
            self.assertFalse(value["ootrr_location_" + str(ident)])
        for ident in ITEM_IDS.values():
            self.assertEqual(value["ootrr_item_" + str(ident)], 0)

    def test_transport_whitelists_public_tracker_fields(self):
        state = snapshot()
        state.update(password="not-exported", server="not-exported", placements={"hidden": "not-exported"})
        value = json.dumps(variables_for_state(state))
        self.assertNotIn("not-exported", value)

    def test_native_boss_and_endgame_maps_follow_their_own_region(self):
        for native, region in (("GohmaStage", "deku"), ("DodongoStage", "dodongo"), ("MorphaStage", "water"),
                               ("CrumblingGanonCastle", "ganon"), ("FinalBattleField", "ganon"),
                               ("HountedWasteland_Adult", "wasteland")):
            with self.subTest(native=native):
                self.assertEqual(variables_for_state(dict(snapshot(), map_name=native))["ootrr_region"], region)


class PresenceTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "The Windows native mod owns the presence file")
    def test_only_the_active_game_of_the_selected_profile_keeps_the_bridge_alive(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, LOCALAPPDATA=temporary):
            base = Path(temporary).resolve() / "OOTRR-Archipelago"
            root = base / ("1" * 64)
            root.mkdir(parents=True)
            marker = base / "last-profile.json"
            presence = root / "native-active.lock"
            self.assertFalse(native_game_active(None))
            marker.write_bytes(b"bad json")
            self.assertFalse(native_game_active(base))
            marker.write_text(json.dumps({"root": str(root)}))
            with exclusive(root / "client.lock"):
                self.assertFalse(native_game_active(base))
                self.assertFalse(presence.exists())
            with exclusive(presence):
                self.assertTrue(native_game_active(None))
                self.assertTrue(native_game_active(base))
                other = base / "hosts" / "hookshot"
                other.mkdir(parents=True)
                (other / marker.name).write_bytes(marker.read_bytes())
                self.assertFalse(native_game_active(other))
            self.assertTrue(presence.exists())
            self.assertFalse(native_game_active(base))


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_late_start_restart_and_shutdown_follow_the_running_game(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        reads = []
        probed = asyncio.Event()
        tick = asyncio.Event()
        bound = asyncio.get_running_loop().create_future()

        def read(selected):
            reads.append(selected)
            return dict(snapshot(), caption=str(len(reads)))

        bridge = SaveBridge(base, reader=read, interval=60)
        bridge.last_client -= 91

        async def next_poll():
            # Advance the poll loop explicitly, independent of how slow the CI host is.
            await tick.wait()
            tick.clear()
            if not bridge.stop.is_set():
                raise asyncio.TimeoutError()

        def active(selected):
            self.assertEqual(selected, base)
            if bridge.refresh_pending:
                probed.set()
            return playing

        @asynccontextmanager
        async def isolated_server(*args, **kwargs):
            async with serve(*args, **kwargs) as server:
                bound.set_result(server.sockets[0].getsockname()[1])
                yield server

        playing = True
        with patch.object(poptracker_bridge, "native_game_active", active), \
                patch.object(bridge.stop, "wait", next_poll), \
                patch.object(poptracker_bridge, "serve", isolated_server):
            task = asyncio.create_task(bridge.run(port=0))
            try:
                port = await asyncio.wait_for(bound, 3)
                for count in (1, 2):
                    for _ in range(3):
                        probed.clear()
                        tick.set()
                        await asyncio.wait_for(probed.wait(), 3)
                    self.assertEqual(len(reads), count)
                    async with connect(f"ws://127.0.0.1:{port}") as socket:
                        self.assertEqual(json.loads(await socket.recv())[0]["cmd"], "Info")
                        await socket.send(json.dumps([{"cmd": "Sync"}]))
                        packet = json.loads(await asyncio.wait_for(socket.recv(), 3))
                        values = {row["name"]: row["value"] for row in packet}
                        self.assertEqual(values["ootrr_caption"], str(count + 1))
                    for _ in range(100):
                        if not bridge.clients:
                            break
                        await asyncio.sleep(.001)
                    self.assertFalse(bridge.clients)
                    bridge.last_client -= 91
                playing = False
                tick.set()
                await asyncio.wait_for(task, 3)
                self.assertTrue(all(path == base for path in reads))
            finally:
                bridge.stop.set()
                tick.set()
                await task

    async def test_concurrent_idle_health_probes_read_the_latest_snapshot_once(self):
        reads = []
        def read(base):
            reads.append(base)
            return snapshot()
        bridge = SaveBridge(reader=read)
        bridge.refresh_pending = True
        probes = await asyncio.gather(bridge.health("/health", {}), bridge.health("/health", {}))
        self.assertEqual(len(reads), 1)
        self.assertTrue(all(json.loads(reply[2])["ready"] for reply in probes))
        self.assertFalse(bridge.refresh_pending)

    async def test_real_websocket_sync_and_heartbeat_deliver_atomic_snapshot_last(self):
        bridge = SaveBridge(reader=lambda base: snapshot())
        await bridge.update()
        async with serve(bridge.handler, "127.0.0.1", 0, origins=[None], process_request=bridge.health) as server:
            port = server.sockets[0].getsockname()[1]
            async with connect("ws://127.0.0.1:" + str(port)) as socket:
                info = json.loads(await socket.recv())
                self.assertEqual(info[0]["cmd"], "Info")
                await socket.send(json.dumps([{"cmd": "Sync"}]))
                first = json.loads(await socket.recv())
                self.assertEqual(first[-1]["name"], "ootrr_snapshot")
                values = {row["name"]: row["value"] for row in first}
                self.assertTrue(values["ootrr_ready"])
                await bridge.update()
                second = json.loads(await socket.recv())
                self.assertEqual(len(second), 1)
                self.assertEqual(second[0]["name"], "ootrr_snapshot")
                self.assertGreater(second[0]["value"], values["ootrr_snapshot"])
            await asyncio.sleep(0.01)
            self.assertFalse(bridge.clients)

    async def test_unavailable_state_downgrades_health_and_keeps_previous_draft(self):
        bridge = SaveBridge(reader=lambda base: snapshot())
        await bridge.update()
        def missing(base):
            raise SnapshotError("temporarily unavailable")
        bridge.reader = missing
        await bridge.update()
        self.assertFalse(bridge.variables["ootrr_ready"])
        self.assertEqual(bridge.variables["ootrr_profile_id"], snapshot()["room_token"])
        self.assertEqual(bridge.variables["ootrr_item_" + str(ITEM_IDS["Progressive Hookshot"])], 2)
        self.assertEqual(bridge.variables["ootrr_status"], "unavailable")
        self.assertEqual(bridge.variables["ootrr_error"], "invalid_save")
        self.assertEqual(bridge.variables["ootrr_saved_at"], snapshot()["caption"])

    async def test_real_sync_during_save_keeps_last_draft_and_sanitized_error_last(self):
        bridge = SaveBridge(reader=lambda base: snapshot())
        await bridge.update()
        def saving(base):
            raise SnapshotError("PRIVATE_FILE_PATH", "save_changing")
        bridge.reader = saving
        await bridge.update()
        self.assertEqual(bridge.variables["ootrr_status"], "saving")
        self.assertEqual(bridge.variables["ootrr_error"], "save_changing")
        async with serve(bridge.handler, "127.0.0.1", 0, origins=[None], process_request=bridge.health) as server:
            port = server.sockets[0].getsockname()[1]
            async with connect("ws://127.0.0.1:" + str(port)) as socket:
                await socket.recv()
                await socket.send(json.dumps([{"cmd": "Sync"}]))
                packet = json.loads(await socket.recv())
                self.assertEqual(packet[-1]["name"], "ootrr_snapshot")
                values = {row["name"]: row["value"] for row in packet}
                self.assertFalse(values["ootrr_ready"])
                self.assertEqual(values["ootrr_status"], "saving")
                self.assertEqual(values["ootrr_profile_id"], snapshot()["room_token"])
                self.assertEqual(values["ootrr_item_" + str(ITEM_IDS["Progressive Hookshot"])], 2)
                self.assertNotIn("PRIVATE_FILE_PATH", json.dumps(packet))

    async def test_read_failure_never_exports_exception_paths_or_secrets_and_recovers(self):
        bridge = SaveBridge(reader=lambda base: snapshot())
        await bridge.update()
        def missing(base):
            raise OSError("PRIVATE_PASSWORD and C:/private/session.json")
        bridge.reader = missing
        await bridge.update()
        self.assertEqual(bridge.variables["ootrr_error"], "read_error")
        self.assertNotIn("PRIVATE_PASSWORD", json.dumps(bridge.variables))
        self.assertNotIn("private/session", json.dumps(bridge.variables))
        bridge.reader = lambda base: dict(snapshot(), room_token="2" * 64, items={}, locations={})
        await bridge.update()
        self.assertTrue(bridge.variables["ootrr_ready"])
        self.assertEqual(bridge.variables["ootrr_status"], "ready")
        self.assertEqual(bridge.variables["ootrr_error"], "")
        self.assertEqual(bridge.variables["ootrr_profile_id"], "2" * 64)
        self.assertEqual(bridge.variables["ootrr_item_" + str(ITEM_IDS["Progressive Hookshot"])], 0)

    async def test_a_stalled_client_cannot_block_other_clients_or_polling(self):
        class Client:
            def __init__(self, stalled=False):
                self.stalled, self.sent, self.closed = stalled, [], False
            async def send(self, value):
                if self.stalled:
                    await asyncio.Event().wait()
                self.sent.append(value)
            async def close(self, **fields):
                self.closed = True
        bridge = SaveBridge(reader=lambda base: snapshot(), send_timeout=.02)
        slow, fast = Client(True), Client()
        bridge.clients.update((slow, fast))
        await asyncio.wait_for(bridge.update(), timeout=.5)
        self.assertEqual(len(fast.sent), 1)
        self.assertTrue(slow.closed)
        self.assertNotIn(slow, bridge.clients)
        await asyncio.wait_for(bridge.update(), timeout=.5)
        self.assertEqual(len(fast.sent), 2)

    async def test_malformed_uat_commands_are_closed_and_reconnect_receives_state(self):
        bridge = SaveBridge(reader=lambda base: snapshot())
        await bridge.update()
        async with serve(bridge.handler, "127.0.0.1", 0, origins=[None], process_request=bridge.health) as server:
            port = server.sockets[0].getsockname()[1]
            async with connect("ws://127.0.0.1:" + str(port)) as socket:
                await socket.recv()
                await socket.send(json.dumps(["Sync"]))
                with self.assertRaises(Exception):
                    await asyncio.wait_for(socket.recv(), timeout=.5)
                self.assertEqual(socket.close_code, 1003)
            async with connect("ws://127.0.0.1:" + str(port)) as socket:
                await socket.recv()
                await socket.send(json.dumps([{"cmd": "Sync"}]))
                packet = json.loads(await socket.recv())
                self.assertEqual(packet[-1]["name"], "ootrr_snapshot")
                self.assertTrue(next(row["value"] for row in packet if row["name"] == "ootrr_ready"))

    async def test_health_is_identifiable_and_browser_origin_is_rejected(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        bridge = SaveBridge(Path(temporary.name) / "private-profile", reader=lambda base: snapshot())
        async with serve(bridge.handler, "127.0.0.1", 0, origins=[None], process_request=bridge.health) as server:
            port = server.sockets[0].getsockname()[1]
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(b"GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            await writer.drain()
            response = await reader.read()
            writer.close()
            await writer.wait_closed()
            self.assertIn(b"200 OK", response)
            health = json.loads(response.split(b"\r\n\r\n", 1)[1])
            self.assertEqual(health["app"], APP)
            self.assertEqual(health["base_key"], base_key(bridge.base))
            self.assertNotEqual(health["base_key"], base_key())
            self.assertNotIn(str(Path.cwd()), json.dumps(health))
            self.assertNotIn(temporary.name, json.dumps(health))
            with self.assertRaises(Exception):
                async with connect("ws://127.0.0.1:" + str(port), origin="https://unrelated.example"):
                    self.fail("untrusted browser origin was accepted")


if __name__ == "__main__":
    unittest.main()
