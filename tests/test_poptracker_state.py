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

    def test_legacy_pedestal_route_controls_adult_access_without_a_travel_item_index(self):
        manifest, session = context()
        manifest["shuffle_master_sword"] = True
        manifest["access_logic"]["master_sword"] = SELECTED.index(SWORD) + 1
        name = "ToT Master Sword"
        manifest["checks"].append(name)
        session["Checks"][str(LOCATION_IDS[name])] = dict(Name=name, Flags=[murmur3("AP.Check." + name)])
        manifest["token"] = session["Token"] = token(manifest["room"], 4, "native-checksum", True,
                                                      access_logic=manifest["access_logic"])
        self.assertNotIn("Master Sword", [row["name"] for row in manifest["access_logic"]["world"]["items"]])
        child = tracker.state_from_bytes(save(), manifest, session)
        self.assertTrue(child["locations"][FREE]["reachable_child"])
        self.assertFalse(child["locations"][FREE]["reachable_adult"])
        early_sword = tracker.state_from_bytes(save({"IsGet.Weapon_Sword_Master": 1}), manifest, session)
        self.assertFalse(early_sword["locations"][FREE]["reachable_adult"])
        pedestal = tracker.state_from_bytes(save({"IsGet.Weapon_Sword_Kokiri": 1}), manifest, session)
        self.assertTrue(pedestal["locations"][FREE]["reachable_adult"])
        self.assertEqual(pedestal["items"]["Master Sword"], 0)

    def test_time_travel_opens_adult_routes_without_granting_gear_or_unlocking_combat(self):
        names = ["Master Sword Pedestal", FREE, BOSS, TIER, KEYS]
        rules = [["h", 1, 1], True, ["or", [["h", 2, 1], ["ageis", "adult"]]],
                 ["h", 3, 1], ["h", 4, 1]]
        world = dict(items=[dict(name=n, adv=True, event=False) for n in
                     ("Time Travel", "Ocarina", "Kokiri Sword", "Master Sword", "Megaton Hammer")],
                     regions=[dict(name="Root", time=3, exits=[0], locs=[0]),
                              dict(name="Adult spawn", time=3, exits=[], locs=[1, 2, 3, 4])],
                     exits=[{"from": 0, "to": 1, "rule": ["and", [["ageis", "adult"], ["h", 0, 1]]]}],
                     locs=[dict(name=n, region=int(i > 0), rule=rules[i], event=None) for i, n in enumerate(names)],
                     goal=True, root=0, real=list(range(5)), start=[])
        access = dict(schema=1, world=world, fixed=[[0, 0]], master_sword=0,
                      sources={n: [i] for i, n in enumerate(names) if i})
        manifest = dict(checks=names[1:] + ["ToT Master Sword"], access_logic=access, shuffle_master_sword=True)
        original = json.dumps(manifest)

        def routes(items, flags=None):
            child, adult, mixed, _ = tracker._access(manifest, tracker._Save(save(flags)), items)
            self.assertFalse(child[FREE] or mixed[FREE])
            self.assertEqual(json.dumps(manifest), original)
            return {n for n in names[1:] if adult[n]}

        self.assertEqual(routes({"Master Sword": 1}), set())
        self.assertEqual(routes({"Ocarina": 1, "Kokiri Sword": 1}), {FREE})
        self.assertEqual(routes({"Ocarina": 1, "Megaton Hammer": 1}), {FREE, BOSS, KEYS})
        self.assertEqual(routes({"Ocarina": 1, "Biggoron Sword": 1}), {FREE, BOSS})
        self.assertEqual(routes({"Ocarina": 1, "Master Sword": 1}), {FREE, BOSS, TIER})
        for flag, value in (("Sequence_IsChildhood", 0), ("Market_Child_Firsttime_GotoAdult", 1),
                            ("HavePlayedEvent.Dm_TimeTemple_0040", 1)):
            self.assertEqual(routes({}, {flag: value}), {FREE})
        # A first trip cannot require an action that can only happen as adult.
        world["locs"][0]["rule"] = ["ageis", "adult"]
        original = json.dumps(manifest)
        self.assertEqual(routes({"Master Sword": 1}), set())

    def test_collected_fixed_native_upgrade_is_not_granted_again(self):
        manifest, session = context(fixed=True)
        flag = CHESTS[FIXED][0]["flag"]
        opened = tracker.state_from_bytes(save({"IsGet.Item_Hookshot": 1, flag: 1}), manifest, session)
        self.assertFalse(opened["locations"][TIER]["reachable_child"])
        closed = tracker.state_from_bytes(save({"IsGet.Item_Hookshot": 1, flag: 0}), manifest, session)
        self.assertTrue(closed["locations"][TIER]["reachable_child"])
        unknown = tracker.state_from_bytes(save({"IsGet.Item_Hookshot": 1}), manifest, session)
        self.assertFalse(unknown["locations"][TIER]["reachable_child"])

    def test_hammer_on_a_shelf_requires_saved_ownership_for_both_sale_types(self):
        shelf, target = "Kak Bazaar Item 8", "DMC Hammer Grotto Chest"
        world = dict(items=[dict(name="Megaton Hammer", adv=True, event=False)],
                     regions=[dict(name="Root", time=3, exits=[], locs=[0, 1])], exits=[],
                     locs=[dict(name=shelf, region=0, rule=True, event=None),
                           dict(name=target, region=0, rule=["and", [["ageis", "adult"], ["h", 0, 1]]], event=None)],
                     goal=True, root=0, real=[0, 1], start=[])
        for network in (False, True):
            sources = {target: [1]}
            if network:
                sources[shelf] = [0]
            access = dict(schema=1, world=world, fixed=[] if network else [[0, 0]], sources=sources)
            identity = token("shop", 1, "sample", access_logic=access)
            manifest = dict(room="shop", slot="Link", player=1, seed_file=dict(checksum="sample"),
                            checks=list(sources), token=identity, access_logic=access)
            checks = {str(LOCATION_IDS[n]): dict(Name=n, Flags=[murmur3(n)], Owner="Link",
                      Item="Megaton Hammer" if n == shelf else "Rupees (5)") for n in sources}
            session = dict(Token=identity, Room="shop", Player=1, Slot="Link", Checks=checks)
            for bought, history, stock in ((0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 1, 1), (0, 1, 1)):
                with self.subTest(network=network, bought=bought, history=history, stock=stock):
                    data = save({shelf: bought, "IsGet.Item_Hammer": history, "PouchData.Item_Hammer.StockNum": stock})
                    state = tracker.state_from_bytes(data, manifest, session)
                    self.assertEqual(state["items"]["Megaton Hammer"], stock)
                    self.assertEqual(state["locations"][target]["reachable_adult"], bool(stock))
                    if network:
                        self.assertTrue(state["locations"][shelf]["reachable_adult"])
                        self.assertEqual(state["locations"][shelf]["checked"], bool(bought))

    def test_native_shop_supply_remains_available_to_logic(self):
        access = graph(fixed=True)
        access["world"]["items"][0]["name"] = "Buy Deku Stick (1)"
        access["world"]["locs"][0]["name"] = "KF Shop Item 1"
        access["world"]["locs"][SELECTED.index(TIER) + 1]["rule"] = ["h", 0, 1]
        child, *_ = tracker._access(dict(checks=SELECTED, access_logic=access), tracker._Save(save()), {})
        self.assertTrue(child[TIER])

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

    def test_player_review_clears_only_the_tracker_and_is_scoped_to_the_room(self):
        manifest, session = context()
        review = dict(schema=1, room_token=manifest["token"], locations={
            str(LOCATION_IDS[FREE]): {"status": "done"},
            str(LOCATION_IDS[TIER]): {"status": "blocked"},
            str(LOCATION_IDS[BOSS]): {"status": "inspect"}})
        state = tracker.state_from_bytes(save(), manifest, session, review=review)
        self.assertTrue(state["locations"][FREE]["marked_done"])
        self.assertFalse(state["locations"][FREE]["checked"])
        self.assertEqual(state["checked_count"], 0)
        self.assertEqual(state["marked_done_count"], 1)
        self.assertFalse(state["locations"][TIER]["reachable_adult"])
        self.assertIsNone(state["locations"][BOSS]["reachable_adult"])
        self.assertNotEqual(state["fingerprint"], tracker.state_from_bytes(save(), manifest, session)["fingerprint"])
        for bad in (dict(review, room_token="another-room"), dict(review, locations={"99999": {"status": "done"}})):
            with self.assertRaises(tracker.SnapshotError):
                tracker.state_from_bytes(save(), manifest, session, review=bad)
        confirmed = tracker.state_from_bytes(save(), manifest, session,
                        {"Locations": [LOCATION_IDS[TIER], LOCATION_IDS[FREE]]}, review=review)
        self.assertEqual(confirmed["marked_done_count"], 0)
        self.assertTrue(confirmed["locations"][TIER]["checked"])

    def test_key_lock_review_expires_when_saved_key_state_changes(self):
        manifest, session = context()
        review = dict(schema=1, room_token=manifest["token"], locations={str(LOCATION_IDS[FREE]): {
            "status": "blocked", "while": {"DungeonInfo.WaterTemple.SmallKeyTotalNum": 3}}})
        locked = tracker.state_from_bytes(save({"DungeonInfo.WaterTemple.SmallKeyTotalNum": 3}), manifest, session, review=review)
        self.assertFalse(locked["locations"][FREE]["reachable_child"])
        updated = tracker.state_from_bytes(save({"DungeonInfo.WaterTemple.SmallKeyTotalNum": 4}), manifest, session, review=review)
        self.assertTrue(updated["locations"][FREE]["reachable_child"])
        self.assertEqual(updated["locations"][FREE]["review_status"], "")

    def test_completed_song_scene_is_inspectable_without_ap_confirmation(self):
        class Values:
            def val(self, name):
                return int(name == "HavePlayedEvent.Dm_MelodyGet_Epona")
        self.assertTrue(tracker._native_consumed("Song from Malon", Values()))
        self.assertFalse(tracker._native_consumed("Sheik in Ice Cavern", Values()))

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


class NativeFireDoorTests(unittest.TestCase):
    def context(self, disconnected=False):
        names = ("Fire Temple Boss Key Chest", "Fire Temple Flare Dancer Chest", "Fire Temple GS Boss Key Loop",
                 "Fire Temple Megaton Hammer Chest")
        world = dict(items=[dict(name=n, adv=True, event=False) for n in ("Small Key (Fire Temple)", "Megaton Hammer")],
            regions=[dict(name="Fire Temple Lower", time=3, exits=[0, 1], locs=[]),
                     dict(name="Fire Temple Lower Locked Door", time=3, exits=[], locs=[0, 1, 2]),
                     dict(name="Fire Temple Upper", time=3, exits=[], locs=[3]),
                     dict(name="Outside", time=3, exits=[], locs=[])],
            exits=[dict(**{"from": 0, "to": 1}, rule=["and", [["h", 0, 8], ["h", 1, 1], ["ageis", "adult"]]]),
                   dict(**{"from": 0, "to": 2}, rule=["h", 0, 8])],
            locs=[dict(name=n, region=1 if i < 3 else 2, rule=True, event=None) for i, n in enumerate(names)],
            goal=True, root=3 if disconnected else 0, real=list(range(4)), start=[])
        access = dict(schema=1, world=world, fixed=[], sources={n: [i] for i, n in enumerate(names)})
        manifest = dict(room="native-fire-test", slot="Link", player=1, checks=list(names),
                        seed_file=dict(checksum="native-fire", entrances={}), access_logic=access)
        manifest["token"] = token(manifest["room"], 1, "native-fire", access_logic=access)
        session = dict(Token=manifest["token"], Room=manifest["room"], Slot="Link", Player=1,
                       Checks={str(LOCATION_IDS[n]): dict(Name=n, Flags=[]) for n in names})
        return manifest, session, names

    def state(self, current=1, total=6, visited=0, hammer=True, disconnected=False):
        manifest, session, names = self.context(disconnected)
        before = json.dumps(manifest, sort_keys=True)
        flags = {"DungeonInfo.FireTemple.SmallKeyNum": current,
                 "DungeonInfo.FireTemple.SmallKeyTotalNum": total,
                 "DungeonRoomStep.FireTemple.DungeonRoom015.BeenInTheRoom": visited,
                 "IsGet.Item_Hammer": int(hammer), "PouchData.Item_Hammer.StockNum": int(hammer)}
        state = tracker.state_from_bytes(save(flags), manifest, session)
        self.assertEqual(json.dumps(manifest, sort_keys=True), before)
        self.assertEqual(state["checked_count"], 0)
        self.assertEqual(state["items"]["Small Key (Fire Temple)"], total)
        return state, names

    def test_one_current_key_opens_the_hammer_loop_without_opening_the_upper_route(self):
        state, names = self.state()
        for name in names[:3]:
            self.assertTrue(state["locations"][name]["reachable_adult"])
            self.assertFalse(state["locations"][name]["reachable_child"])
        self.assertFalse(state["locations"][names[3]]["reachable_adult"])

    def test_side_loop_remains_accessible_after_its_key_is_spent(self):
        state, names = self.state(current=0, visited=1)
        self.assertTrue(state["locations"][names[0]]["reachable_adult"])
        self.assertFalse(state["locations"][names[3]]["reachable_adult"])

    def test_historical_keys_alone_do_not_prove_the_lock_is_open(self):
        state, names = self.state(current=0)
        self.assertFalse(state["locations"][names[0]]["reachable_adult"])

    def test_hammer_and_reachable_dungeon_entrance_are_still_required(self):
        for choices in (dict(hammer=False), dict(disconnected=True)):
            with self.subTest(choices=choices):
                state, names = self.state(**choices)
                self.assertFalse(state["locations"][names[0]]["reachable_adult"])


class NativeMazeDoorTests(unittest.TestCase):
    def state(self, entrance=True, unknown=False, current=1):
        from ootrr_triforce import gtg_maze as maze
        names=list(maze.CHESTS)
        world=dict(items=[dict(name="Small Key (Gerudo Training Ground)",adv=True,event=False)],
            regions=[dict(name="Root",time=3,exits=[0],locs=[]),
                     dict(name="Gerudo Training Ground Lobby",time=3,exits=[],locs=list(range(4)))],
            exits=[dict(**{"from":0,"to":1},rule=["and",[entrance,["ageis","adult"]]])],
            locs=[dict(name=n,region=1,rule=["h",0,maze.CHESTS[n][1]],event=None) for n in names],
            goal=True,root=0,real=list(range(4)),start=[])
        access=dict(schema=1,world=world,fixed=[],sources={n:[i] for i,n in enumerate(names)})
        manifest=dict(room="native-maze",slot="Link",player=1,checks=names,
                      seed_file=dict(checksum="maze",entrances={}),access_logic=access)
        manifest["token"]=token(manifest["room"],1,"maze",access_logic=access)
        session=dict(Token=manifest["token"],Room=manifest["room"],Slot="Link",Player=1,
                     Checks={str(LOCATION_IDS[n]):dict(Name=n,Flags=[]) for n in names})
        flags={maze.KEY_COUNTER:current,"DungeonInfo.GerudoTrainingGround.SmallKeyTotalNum":3,maze.SHORTCUT:0}
        for i,(_,_,actor) in enumerate(maze.DOORS):
            flags['IsChainLockDoorOpen.'+str(actor)]=int(i==0)
        if unknown:del flags['IsChainLockDoorOpen.'+str(maze.DOORS[1][2])]
        return tracker.state_from_bytes(save(flags),manifest,session)

    def test_native_maze_access_preserves_the_entrance_age_and_completion_requirements(self):
        name="Gerudo Training Ground Maze Path First Chest"
        state=self.state()
        self.assertTrue(state["locations"][name]["reachable_adult"])
        self.assertFalse(state["locations"][name]["reachable_child"])
        self.assertFalse(state["locations"][name]["checked"])
        self.assertEqual(state["checked_count"],0)
        self.assertFalse(self.state(entrance=False)["locations"][name]["reachable_adult"])

    def test_missing_native_door_state_reaches_the_ui_as_unknown_not_red(self):
        row=self.state(unknown=True,current=0)["locations"]["Gerudo Training Ground Maze Path First Chest"]
        self.assertIsNone(row["reachable_adult"])
        self.assertFalse(row["reachable_child"])
        self.assertEqual(row["reason"],"native_door_state_unavailable")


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

    def test_room_review_survives_polling_and_yields_to_later_ap_confirmation(self):
        root, _ = self.profile()
        progress = next((root / "user/save").glob("*/slot_00/progress.sav"))
        before = progress.read_bytes()
        (root / "poptracker-review.json").write_text(json.dumps(dict(schema=1, room_token=root.name,
            locations={str(LOCATION_IDS[FREE]): {"status": "done"}})))
        for _ in range(2):
            state = tracker.read_snapshot(self.base)
            self.assertTrue(state["locations"][FREE]["marked_done"])
            self.assertEqual(state["checked_count"], 0)
        (root / "native-checks.json").write_text(json.dumps({"Locations": [LOCATION_IDS[FREE]]}))
        confirmed = tracker.read_snapshot(self.base)
        self.assertEqual(confirmed["marked_done_count"], 0)
        self.assertEqual(confirmed["checked_count"], 1)
        self.assertEqual(progress.read_bytes(), before)
        self.profile("Other room")
        self.assertEqual(tracker.read_snapshot(self.base)["marked_done_count"], 0)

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
