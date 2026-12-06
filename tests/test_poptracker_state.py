"""Read-only native inventory, per-age access and selected-source snapshots."""
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
from ootrr_triforce import poptracker_state as tracker
from ootrr_triforce.catalog import CHESTS, LOCATION_IDS
from ootrr_triforce.network_catalog import murmur3
from ootrr_triforce.room_identity import token
from ootrr_triforce.save_bridge import CAPTION_DATE, SENTINEL

FREE = "KF Kokiri Sword Chest"
TIER = "Deku Tree Compass Chest"
BOSS = "Dodongos Cavern King Dodongo Heart"
GIFT = "LW Gift from Saria"
KEYS = "Deku Tree Map Chest"
SWORD = "Deku Tree Slingshot Chest"
FIXED = "Graveyard Dampe Race Hookshot Chest"
SELECTED = (FREE, TIER, BOSS, GIFT, KEYS, SWORD, "HF Ocarina of Time Item", "Song from Ocarina of Time", "Song from Saria")


def graph(starting=0, fixed=False):
    items = [dict(name=name, adv=True, event=name == "Adult Defeat") for name in
             ("Progressive Hookshot", "Kokiri Sword", "Adult Defeat", "Small Key (Forest Temple)")]
    rules = {TIER: ["h", 0, 2], BOSS: ["h", 2, 1], KEYS: ["h", 3, 3], SWORD: ["h", 1, 1]}
    locs = [dict(name=FIXED, region=0, rule=True, event=None)]
    for name in SELECTED:
        locs.append(dict(name=name, region=0, rule=rules.get(name, True), event=None))
    locs.append(dict(name="Perform adult action", region=0, rule=["ageis", "adult"], event=2))
    world = dict(items=items, regions=[dict(name="Root", time=3, exits=[], locs=list(range(len(locs))))],
                 exits=[], locs=locs, goal=True, root=0, real=list(range(len(locs) - 1)),
                 start=[[0, starting]] if starting else [])
    return dict(schema=1, world=world, fixed=[[0, 0]] if fixed else [],
                sources={name: [index + 1] for index, name in enumerate(SELECTED)})


def context(room="Room A", starting=0, fixed=False):
    access = graph(starting, fixed)
    manifest = dict(room=room, slot="Link", player=4, seed_file=dict(checksum="native-checksum",
                    entrances={"Deku Tree": "Dodongos Cavern"}, placements={FREE: "REWARD_DO_NOT_EXPOSE"}),
                    checks=list(SELECTED), access_logic=access)
    manifest["token"] = token(room, 4, "native-checksum", access_logic=access)
    session = dict(Token=manifest["token"], Room=room, Slot="Link", Player=4,
                   Server="wss://DO_NOT_EXPOSE", ProtectedPassword="SECRET_PASSWORD",
                   Checks={str(LOCATION_IDS[name]): dict(Name=name, Flags=[murmur3("AP.Check." + name)],
                           Item="REWARD_DO_NOT_EXPOSE", Owner="PRIVATE_OWNER") for name in SELECTED})
    return manifest, session


def save(flags=None, *, map_name="KakarikoVillage_Child", position=(1.0, 2.0, 3.0)):
    flags = {murmur3(name) if isinstance(name, str) else name: value for name, value in (flags or {}).items()}
    flags.setdefault(murmur3("Sequence_IsChildhood"), 1)
    flags[murmur3("Sequence_CurrentBanc")] = 0
    flags[murmur3("PlayerStatus.SavePos")] = 0
    end = 40 + 8 * (len(flags) + 1)
    text = map_name.encode() + b"\0"
    flags[murmur3("Sequence_CurrentBanc")] = end
    flags[murmur3("PlayerStatus.SavePos")] = end + len(text)
    payload = text + struct.pack("<fff", *position)
    header = bytearray(40)
    struct.pack_into("<III", header, 0, 0x01020304, 1, end)
    rows = b"".join(struct.pack("<II", key, value) for key, value in flags.items())
    return bytes(header) + rows + struct.pack("<II", SENTINEL, end + len(payload)) + payload + bytes(8)


def caption(day, hour=12):
    rows = [(0, 2), *zip(CAPTION_DATE, (2026, 12, day, hour, 0, 0))]
    header = bytearray(32)
    struct.pack_into("<III", header, 0, 0x01020304, 1, 32 + 8 * len(rows))
    return bytes(header) + b"".join(struct.pack("<II", *row) for row in rows)


def inventory_flags():
    return {"IsGet.Weapon_Sword_Kokiri": 1, "PouchData.Weapon_Sword_Kokiri.StockNum": 1,
            "IsGet.Armor_Adult_Gauntlet_Silver": 1, "PouchData.Armor_Adult_Gauntlet_Silver.StockNum": 1,
            "IsGet.Item_Hookshot": 1, "PouchData.Item_Hookshot.StockNum": 1,
            "IsGet.Item_Melody_StormSong": 1, "PouchData.Item_Token_Gold.StockNum": 23,
            "DungeonInfo.ForestTemple.SmallKeyNum": 1, "DungeonInfo.ForestTemple.SmallKeyTotalNum": 3,
            "PouchData.BottleA.StockNum": 1, "PlayerStatus.AssignableItem.BottleInfo.BottleA.BottleItem": murmur3("Empty"),
            "PouchData.BottleB.StockNum": 1, "PlayerStatus.AssignableItem.BottleInfo.BottleB.BottleItem": murmur3("Fish"),
            "PlayerStatus.MaxLife": 32, "PlayerStatus.CurrentRupee": 118,
            "PouchData.Item_Bomb.StockNum": 12}


class StateTests(unittest.TestCase):
    def test_inventory_includes_native_gifts_and_spent_key_totals_without_receipts_or_loot(self):
        manifest, session = context()
        state = tracker.state_from_bytes(save(inventory_flags()), manifest, session)
        self.assertEqual(state["items"]["Progressive Strength Upgrade"], 2)
        self.assertEqual(state["items"]["Progressive Hookshot"], 1)
        self.assertEqual(state["items"]["Song of Storms"], 1)
        self.assertEqual(state["items"]["Gold Skulltula Token"], 23)
        self.assertEqual(state["items"]["Small Key (Forest Temple)"], 3)
        self.assertEqual(state["stats"]["dungeon_keys"]["Forest Temple"], {"current": 1, "total": 3})
        self.assertEqual(state["items"]["Bottle"], 1)
        self.assertEqual(state["items"]["Bottle with Fish"], 1)
        self.assertEqual(len(state["stats"]["bottles"]), 2)
        self.assertEqual(state["stats"]["max_hearts"], 8)
        self.assertEqual(state["stats"]["ammo"]["bombs"], 12)
        self.assertTrue(state["locations"][KEYS]["reachable_child"])
        self.assertEqual(state["checked_count"], 0)
        encoded = json.dumps(state)
        for secret in ("SECRET_PASSWORD", "DO_NOT_EXPOSE", "REWARD_DO_NOT_EXPOSE", "PRIVATE_OWNER"):
            self.assertNotIn(secret, encoded)

    def test_strict_child_access_does_not_inherit_an_adult_only_global_event(self):
        manifest, session = context()
        state = tracker.state_from_bytes(save(), manifest, session)
        boss = state["locations"][BOSS]
        self.assertTrue(boss["reachable_adult"])
        self.assertTrue(boss["reachable_child_combined"])
        self.assertFalse(boss["reachable_child"])
        self.assertEqual(set(state["locations"]), set(SELECTED))
        self.assertTrue(all(loc["enabled"] for loc in state["locations"].values()))

    def test_starting_progressive_tier_is_not_counted_twice(self):
        manifest, session = context(starting=1)
        state = tracker.state_from_bytes(save({"IsGet.Item_Hookshot": 1}), manifest, session)
        self.assertEqual(state["items"]["Progressive Hookshot"], 1)
        self.assertFalse(state["locations"][TIER]["reachable_child"])
        upgraded = tracker.state_from_bytes(save({"IsGet.Item_Longshot": 1}), manifest, session)
        self.assertEqual(upgraded["items"]["Progressive Hookshot"], 2)
        self.assertTrue(upgraded["locations"][TIER]["reachable_child"])

    def test_consumed_starting_native_gear_is_not_recreated_by_room_defaults(self):
        manifest, session = context()
        world = manifest["access_logic"]["world"]
        world["items"].append(dict(name="Deku Shield", adv=True, event=False))
        world["start"] = [[4, 1]]
        world["locs"][SELECTED.index(SWORD) + 1]["rule"] = ["h", 4, 1]
        manifest["token"] = session["Token"] = token(manifest["room"], 4, "native-checksum",
                                                      access_logic=manifest["access_logic"])
        lost = tracker.state_from_bytes(save({"IsGet.Weapon_Shield_Deku": 1,
                                              "PouchData.Weapon_Shield_Deku.StockNum": 0}), manifest, session)
        self.assertEqual(lost["items"]["Deku Shield"], 0)
        self.assertFalse(lost["locations"][SWORD]["reachable_child"])
        held = tracker.state_from_bytes(save({"PouchData.Weapon_Shield_Deku.StockNum": 1}), manifest, session)
        self.assertTrue(held["locations"][SWORD]["reachable_child"])

    def test_shuffled_master_sword_gates_adult_access_without_a_world_item_index(self):
        manifest, session = context()
        manifest["shuffle_master_sword"] = True
        manifest["access_logic"]["master_sword"] = 1
        name = "ToT Master Sword"
        manifest["checks"].append(name)
        session["Checks"][str(LOCATION_IDS[name])] = dict(Name=name, Flags=[murmur3("AP.Check." + name)])
        manifest["token"] = session["Token"] = token(manifest["room"], 4, "native-checksum", True,
                                                      access_logic=manifest["access_logic"])
        self.assertNotIn("Master Sword", [row["name"] for row in manifest["access_logic"]["world"]["items"]])
        child = tracker.state_from_bytes(save(), manifest, session)
        self.assertTrue(child["locations"][FREE]["reachable_child"])
        self.assertFalse(child["locations"][FREE]["reachable_adult"])
        adult = tracker.state_from_bytes(save({"IsGet.Weapon_Sword_Master": 1}), manifest, session)
        self.assertTrue(adult["locations"][FREE]["reachable_adult"])

    def test_collected_fixed_native_upgrade_is_not_granted_again(self):
        manifest, session = context(fixed=True)
        flag = CHESTS[FIXED][0]["flag"]
        opened = tracker.state_from_bytes(save({"IsGet.Item_Hookshot": 1, flag: 1}), manifest, session)
        self.assertFalse(opened["locations"][TIER]["reachable_child"])
        closed = tracker.state_from_bytes(save({"IsGet.Item_Hookshot": 1, flag: 0}), manifest, session)
        self.assertTrue(closed["locations"][TIER]["reachable_child"])
        unknown = tracker.state_from_bytes(save({"IsGet.Item_Hookshot": 1}), manifest, session)
        self.assertFalse(unknown["locations"][TIER]["reachable_child"])

    def test_native_consumed_sources_remain_unconfirmed_not_ap_checked(self):
        manifest, session = context()
        flags = {"HavePlayedEvent.Dm_Kokiri_0150": 1, "HavePlayedEvent.Dm_Kokiri_0155": 1,
                 "HavePlayedEvent.KokiriForest_ArriveLostWood": 1}
        state = tracker.state_from_bytes(save(flags), manifest, session)
        source = state["locations"][GIFT]
        self.assertTrue(source["visited_unconfirmed"])
        self.assertFalse(source["checked"])
        self.assertFalse(source["reachable_child"])
        partial = dict(flags, **{"HavePlayedEvent.KokiriForest_ArriveLostWood": 0})
        self.assertFalse(tracker.state_from_bytes(save(partial), manifest, session)["locations"][GIFT]["visited_unconfirmed"])
        confirmed = tracker.state_from_bytes(save(flags), manifest, session, {"Locations": [LOCATION_IDS[GIFT]]})
        self.assertTrue(confirmed["locations"][GIFT]["checked"])
        self.assertFalse(confirmed["locations"][GIFT]["visited_unconfirmed"])

    def test_flags_and_journal_are_unioned_without_inferring_checks_from_inventory(self):
        manifest, session = context()
        flags = inventory_flags()
        flags[session["Checks"][str(LOCATION_IDS[FREE])]["Flags"][0]] = 1
        state = tracker.state_from_bytes(save(flags), manifest, session, {"Locations": [LOCATION_IDS[GIFT], 999999]})
        self.assertEqual(state["checked_count"], 2)
        self.assertTrue(state["locations"][FREE]["checked"])
        self.assertFalse(state["locations"][SWORD]["checked"], "A held sword cannot prove which randomized source was collected.")
        rolled_back = tracker.state_from_bytes(save(), manifest, session, {"Locations": [LOCATION_IDS[FREE]]})
        self.assertTrue(rolled_back["locations"][FREE]["checked"])
        self.assertEqual(rolled_back["items"]["Kokiri Sword"], 0)
        self.assertNotEqual(state["fingerprint"], rolled_back["fingerprint"])

    def test_native_goal_journal_without_checks_accepts_null_locations(self):
        manifest, session = context()
        # Go encodes a nil location slice as null when AP_Opened reports only
        # the victory. This is a valid, persisted native journal.
        journal = json.loads('{"Locations":null,"Won":true}')
        state = tracker.state_from_bytes(save(inventory_flags()), manifest, session, journal)
        self.assertTrue(state["logic_available"])
        self.assertEqual(state["checked_count"], 0)
        self.assertEqual(state["items"]["Progressive Hookshot"], 1)
        self.assertTrue(all(not row["checked"] for row in state["locations"].values()))
        flag = session["Checks"][str(LOCATION_IDS[FREE])]["Flags"][0]
        collected = tracker.state_from_bytes(save({flag: 1}), manifest, session, journal)
        self.assertEqual(collected["checked_count"], 1)
        self.assertTrue(collected["locations"][FREE]["checked"])
        self.assertIsNone(journal["Locations"], "Reading the journal must not rewrite its input.")

    def test_goal_journal_still_rejects_non_list_locations_and_invalid_ids(self):
        manifest, session = context()
        for locations in ("", "[]", {}, 0, False, [True], ["1"], [None], [{}]):
            with self.subTest(locations=locations):
                with self.assertRaises(tracker.SnapshotError) as caught:
                    tracker.state_from_bytes(save(), manifest, session, {"Locations": locations, "Won": True})
                self.assertEqual(caught.exception.code, "invalid_save")

    def test_current_stock_clears_consumed_trade_items_and_lost_shields(self):
        manifest, session = context()
        state = tracker.state_from_bytes(save({"IsGet.Item_PocketCucco": 1, "PouchData.Item_PocketCucco.StockNum": 0,
                                               "IsGet.Weapon_Shield_Deku": 1, "PouchData.Weapon_Shield_Deku.StockNum": 0}), manifest, session)
        self.assertEqual(state["items"]["Pocket Cucco"], 0)
        self.assertEqual(state["items"]["Deku Shield"], 0)

    def test_native_consumable_counters_do_not_invent_shop_receipt_identities(self):
        manifest, session = context()
        state = tracker.state_from_bytes(save({"PouchData.Item_MagicBean.StockNum": 4,
                                               "MiniGame_SmallKeyNum": 2}), manifest, session)
        self.assertEqual(state["items"]["Magic Bean"], 4)
        self.assertEqual(state["items"]["Buy Magic Bean"], 0)
        self.assertEqual(state["items"]["Small Key (Treasure Chest Game)"], 2)

    def test_native_magic_capacity_uses_ownership_flags_even_when_pouch_is_empty(self):
        manifest, session = context()
        state = tracker.state_from_bytes(save({"IsGet.Item_FairyBless_MPDouble": 1,
                                               "PouchData.Item_FairyBless_MPDouble.StockNum": 0,
                                               "PlayerStatus.MPMax": 240}), manifest, session)
        self.assertEqual(state["items"]["Magic Meter"], 2)
        self.assertEqual(state["stats"]["magic_max"], 240)

    def test_signed_native_counter_sentinels_do_not_unlock_every_key_gate(self):
        manifest, session = context()
        state = tracker.state_from_bytes(save({"DungeonInfo.ForestTemple.SmallKeyNum": 0xffffffff,
                                               "DungeonInfo.ForestTemple.SmallKeyTotalNum": 0xffffffff}), manifest, session)
        self.assertEqual(state["items"]["Small Key (Forest Temple)"], 0)
        self.assertFalse(state["locations"][KEYS]["reachable_child"])

    def test_room_or_catalogue_mismatch_and_bad_save_never_return_a_fresh_state(self):
        manifest, session = context()
        for changed in (dict(session, Room="another-room"), dict(session, Token="0" * 64),
                        dict(session, Checks={})):
            with self.assertRaises(tracker.SnapshotError):
                tracker.state_from_bytes(save(), manifest, changed)
        with self.assertRaises(tracker.SnapshotError):
            tracker.state_from_bytes(b"corrupt", manifest, session)
        with self.assertRaises(tracker.SnapshotError):
            tracker.state_from_bytes(save(), manifest, session, journal=[])

    def test_legacy_room_without_native_graph_has_no_invented_access(self):
        manifest, session = context()
        del manifest["access_logic"]
        manifest["token"] = session["Token"] = token(manifest["room"], 4, "native-checksum")
        state = tracker.state_from_bytes(save(), manifest, session)
        self.assertFalse(state["logic_available"])
        self.assertTrue(all(row["reachable_child"] is None and row["reachable_adult"] is None
                            for row in state["locations"].values()))
        self.assertTrue(all(row["reason"] == "native_access_graph_unavailable" for row in state["locations"].values()))


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)

    def profile(self, name="Room A", slots=((0, 4, "KakarikoVillage_Child"),)):
        manifest, session = context(name)
        root = self.base / manifest["token"]
        root.mkdir()
        (root / "native-session.json").write_text(json.dumps(session))
        player = self.base / (name + ".apootrr")
        player.write_text(json.dumps(manifest))
        for index, day, map_name in slots:
            directory = root / "user/save" / ("a" * 32) / ("slot_%02d" % index)
            directory.mkdir(parents=True)
            (directory / "progress.sav").write_bytes(save(map_name=map_name))
            (directory / "caption.sav").write_bytes(caption(day))
            # Native transactions touch every slot together. Equal filesystem
            # timestamps must not make an older native slot look most recent.
            os.utime(directory / "progress.sav", (1700000000, 1700000000))
            os.utime(directory / "caption.sav", (1700000000, 1700000000))
        self.activate(root, player)
        return root, player

    def activate(self, root, player):
        (self.base / "last-profile.json").write_text(json.dumps({"root": str(root)}))
        (self.base / "outils.json").write_text(json.dumps({"manifest": str(player), "password": "SETTINGS_SECRET"}))

    def test_newest_caption_wins_over_names_and_shared_mtime_without_writes(self):
        root, _ = self.profile(slots=((0, 5, "Newest_Child"), (5, 4, "Older_Adult")))
        before = {str(path): (path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
                  for path in self.base.rglob("*") if path.is_file()}
        state = tracker.read_snapshot(self.base)
        self.assertEqual(state["map_name"], "Newest_Child")
        self.assertEqual(state["caption"], "2026-12-05 12:00:00")
        self.assertEqual(state["position"], [1.0, 2.0, 3.0])
        self.assertEqual(state["age"], "child")
        self.assertNotIn("SETTINGS_SECRET", json.dumps(state))
        after = {str(path): (path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
                 for path in self.base.rglob("*") if path.is_file()}
        self.assertEqual(before, after)

    def test_switching_active_room_never_reuses_previous_profile_state(self):
        first, first_player = self.profile("Room A")
        before = tracker.read_snapshot(self.base)
        second, second_player = self.profile("Room B")
        after = tracker.read_snapshot(self.base)
        self.assertNotEqual(before["room_token"], after["room_token"])
        self.assertEqual(after["room"], "Room B")
        self.activate(second, first_player)
        with self.assertRaises(tracker.SnapshotError):
            tracker.read_snapshot(self.base)

    def test_tied_native_captions_and_racing_save_do_not_pick_an_arbitrary_slot(self):
        self.profile(slots=((0, 5, "First"), (1, 5, "Second")))
        with self.assertRaises(tracker.SnapshotError):
            tracker.read_snapshot(self.base)
        single_base = self.base / "single"
        single_base.mkdir()
        previous, self.base = self.base, single_base
        self.profile()
        stamp = tracker._stamp
        ticks = 0
        def changing_caption(path):
            nonlocal ticks
            value = stamp(path)
            if path.name == "caption.sav":
                ticks += 1
                return value[0] + ticks, value[1], value[2]
            return value
        with patch.object(tracker, "_stamp", side_effect=changing_caption):
            with self.assertRaisesRegex(tracker.SnapshotError, "saving"):
                tracker.read_snapshot(self.base)
        self.base = previous

    def test_progress_replaced_without_caption_change_is_retried(self):
        root, _ = self.profile()
        progress = next((root / "user/save").glob("*/slot_00/progress.sav"))
        read_bytes = Path.read_bytes
        changed = False
        def racing_read(path):
            nonlocal changed
            data = read_bytes(path)
            if path == progress and not changed:
                changed = True
                path.write_bytes(save({"PlayerStatus.CurrentRupee": 88}))
            return data
        with patch.object(Path, "read_bytes", racing_read):
            state = tracker.read_snapshot(self.base)
        self.assertTrue(changed)
        self.assertEqual(state["stats"]["rupees"], 88)

    def test_active_profile_changed_during_evaluation_is_retried(self):
        first, first_player = self.profile("Room A")
        second, second_player = self.profile("Room B")
        self.activate(first, first_player)
        evaluate = tracker.state_from_bytes
        calls = []
        def switched(*args, **kwargs):
            result = evaluate(*args, **kwargs)
            calls.append(result["room"])
            if len(calls) == 1:
                self.activate(second, second_player)
            return result
        with patch.object(tracker, "state_from_bytes", side_effect=switched):
            state = tracker.read_snapshot(self.base)
        self.assertEqual(state["room"], "Room B")
        self.assertEqual(calls, ["Room A", "Room B"])

    def test_a_single_save_with_invalid_caption_is_not_reported_ready(self):
        root, _ = self.profile()
        next((root / "user/save").glob("*/slot_00/caption.sav")).write_bytes(b"corrupt")
        with self.assertRaises(tracker.SnapshotError):
            tracker.read_snapshot(self.base)

    def test_journal_appearance_during_evaluation_is_part_of_the_same_snapshot(self):
        root, _ = self.profile()
        evaluate = tracker.state_from_bytes
        called = False
        def journaled(*args, **kwargs):
            nonlocal called
            result = evaluate(*args, **kwargs)
            if not called:
                called = True
                (root / "native-checks.json").write_text(json.dumps({"Locations": [LOCATION_IDS[FREE]]}))
            return result
        with patch.object(tracker, "state_from_bytes", side_effect=journaled):
            state = tracker.read_snapshot(self.base)
        self.assertTrue(state["locations"][FREE]["checked"])

    def test_malformed_nested_json_is_a_safe_error_code_not_a_crashed_provider(self):
        self.profile()
        (self.base / "outils.json").write_text('{"nested":' + '[' * 2000 + '0' + ']' * 2000 + '}')
        with self.assertRaises(tracker.SnapshotError) as caught:
            tracker.read_snapshot(self.base)
        self.assertEqual(caught.exception.code, "read_error")


if __name__ == "__main__":
    unittest.main()
