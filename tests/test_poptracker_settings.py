"""Player YAML -> real native engine -> validated manifest -> save -> tracker.

Every generated room and session is private and temporary. No game, AP server,
installed profile or real save is opened. Inventories use the native save layout;
source selection and access rules come from the packaged WASM engine.
"""
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "client"), str(ROOT / "tests")]
from ootrr_triforce.access_logic import AccessLogic
from ootrr_triforce.catalog import GAME, ITEM_DATA, ITEM_IDS, LOCATION_IDS, PROTOCOL, SHOP_CHECKS, TRADE_CHECKS
from ootrr_triforce.engine import run_engine
from ootrr_triforce.feature_settings import feature_config
from ootrr_triforce.native_setup import save_session
from ootrr_triforce.network_catalog import SOURCES, murmur3, validate_sources
from ootrr_triforce.player import read_manifest
from ootrr_triforce.poptracker_bridge import variables_for_state
from ootrr_triforce.poptracker_state import (BOTTLE_HASHES, DUNGEONS, FIELD_SCRUB, GRAVEYARD_BEAN,
                                            GRAVEYARD_LEDGE, OWNERS, WINDMILL_LEDGE, state_from_bytes)
from ootrr_triforce.room_identity import token
from ootrr_triforce.settings import ap_choice_key, engine_settings, validate_options
from ootrr_triforce.yaml_import import parse_yaml
from test_poptracker_state import save


CASES = {
    "default": {},
    "shop-stock": {"shuffle_shops": "shuffle"},
    "shop-deals": {"shuffle_shops": "deals_4"},
    "shop-random": {"shuffle_shops": "random"},
    "rewards": {"shuffle_rewards": "supported"},
    "rocks": {"shuffle_rocks": "overworld"},
    "jabu-crates": {"shuffle_crates": "dungeons", "shuffle_rewards": "supported"},
    "grass": {"shuffle_grass": "dungeons", "shuffle_shops": "shuffle", "open_forest": "open",
              "shuffle_rewards": "supported"},
    "overworld": {"shuffle_pots": "overworld", "shuffle_crates": "overworld", "shuffle_freestanding_items": "all",
                  "shuffle_rewards": "supported", "shuffle_songs": "anywhere"},
    "scrubs-a": {"shuffle_rewards": "supported", "shuffle_scrubs_a": True},
    "scrubs-b": {"shuffle_rewards": "supported", "shuffle_scrubs_b": True},
    "scrubs-both": {"shuffle_rewards": "supported", "shuffle_scrubs_a": True, "shuffle_scrubs_b": True},
    "skulls-pinned": {"shuffle_skulltulas": "pinned"},
    "skulls-matched": {"shuffle_skulltulas": "matched"},
    "skulls-day": {"shuffle_skulltulas": "matched", "shuffle_songs": "anywhere", "skulls_by_day": True},
    "skulls-night": {"shuffle_skulltulas": "matched", "shuffle_songs": "anywhere", "night_skulls_suns_song": True},
    "dungeon-removed": {"shuffle_bosskeys": "remove", "shuffle_ganon_bosskey": "remove", "shuffle_mapcompass": "remove"},
    "dungeon-start": {"shuffle_mapcompass": "startwith", "starting_items": ["biggest_bomb_bag", "biggest_quiver", "four_bottles", "ocarina_of_time", "giant_wallet"]},
    "dungeon-anywhere": {"shuffle_smallkeys": "keysanity", "shuffle_bosskeys": "keysanity", "shuffle_mapcompass": "keysanity", "shuffle_ganon_bosskey": "keysanity"},
    "entrances-open": {"shuffle_entrances": "dungeons", "open_forest": "open", "open_kakariko": "open", "door_of_time_condition": "open", "bridge": "open", "skip_ganon_trials": True},
    "trade-master": {"shuffle_rewards": "supported", "adult_trade_shuffle": True, "shuffle_master_sword": True},
}


def full_inventory():
    """All native gear and five actual bottle contents, without AP receipts."""
    flags = {}
    for name, metadata in ITEM_DATA.items():
        actors = (metadata["tiers"] if metadata.get("mode") == "tiers" else
                  [metadata["actor"]] if metadata.get("mode") == "actor" and not name.startswith("Buy ") else [])
        for actor in actors:
            native = OWNERS.get(actor, actor)
            flags["IsGet." + native] = 1
            flags["PouchData." + native + ".StockNum"] = 1
    for native in DUNGEONS.values():
        for member in ("SmallKeyNum", "SmallKeyTotalNum"):
            flags["DungeonInfo." + native + "." + member] = 99
        for member in ("IsGetBossKey", "IsGetMap", "IsGetCompass"):
            flags["DungeonInfo." + native + "." + member] = 1
    for suffix, content in zip("ABCDE", ("Empty", "Letter", "Fish", "Bug", "BlueFire")):
        flags["PouchData.Bottle" + suffix + ".StockNum"] = 1
        flags["PlayerStatus.AssignableItem.BottleInfo.Bottle" + suffix + ".BottleItem"] = next(
            key for key, name in BOTTLE_HASHES.items() if name == content)
    flags.update({"Step_Get_StoneOfForest": murmur3("Complete"), "Insidejabujabu_Room1_Cleared": 1,
                  GRAVEYARD_BEAN: 1, "PouchData.Item_Token_Gold.StockNum": 100, "PouchData.Item_MagicBean.StockNum": 10,
                  "PouchData.Item_DekuNut.StockNum": 20, "PouchData.Item_DekuStick.StockNum": 10,
                  "PouchData.Item_Bomb.StockNum": 40, "PouchData.Item_Bombchu.StockNum": 50,
                  "PlayerStatus.MaxLife": 80, "PlayerStatus.MPMax": 240, "PlayerStatus.CurrentRupee": 999})
    return flags


def restore_legacy_cubes(generated):
    """Recreate the three former, independently tracked switch weights in a test room."""
    graph = generated["access_logic"]
    world = graph["world"]
    regions = {r["name"]: i for i, r in enumerate(world["regions"])}
    for name, region in (("Jabu Jabus Belly Main Remake Crate 1", "Jabu Jabus Belly Main"),
                         ("Jabu Jabus Belly Before Boss Remake Crate 1", "Jabu Jabus Belly Before Boss"),
                         ("Fire Temple Flame Maze Remake Crate 1", "Fire Temple Flame Maze Far Side")):
        if name in graph["sources"]:  # A previous engine already supplies the original placement.
            continue
        loc = len(world["locs"])
        world["locs"].append(dict(name=name, region=regions[region], rule=True, event=None))
        world["regions"][regions[region]]["locs"].append(loc)
        world["real"].append(loc)
        graph["sources"][name] = [loc]
        generated["seed_file"]["placements"][name] = "Rupees (5)"
        generated["network_sources"][name] = dict(SOURCES[name], generated_item="Rupees (5)")


@lru_cache(maxsize=None)
def room(case, *, legacy_cubes=False):
    # Explicit native random_deals avoids AP's distinct, weighted "random".
    options = {name: ap_choice_key(name, value) if isinstance(value, str) else value
               for name, value in CASES[case].items()}
    document = yaml.safe_dump({"name": "TrackerTest", "game": GAME, GAME: options}, sort_keys=False)
    imported = parse_yaml(document)
    if imported.invalid_options or imported.preserved_options:
        raise AssertionError((case, imported.invalid_options, imported.preserved_options))
    values = validate_options(imported.values)
    features = feature_config(values)
    generated = json.loads(run_engine("generate", {"seed": "AP-TRACKER-MATRIX-" + case,
                           "settings": engine_settings(values), "features": features}))
    if legacy_cubes:
        restore_legacy_cubes(generated)
    sources = validate_sources(generated)
    rewards = {name: row["generated_item"] for name, row in sources.items()}
    master = values["shuffle_master_sword"]
    if master:
        rewards["ToT Master Sword"] = "Master Sword"
    logic = AccessLogic(generated["access_logic"], master_sword=master)
    missing = set(rewards) - logic.sweep(Counter(rewards.values())).reach
    if missing - generated["optional_sources"].keys():
        raise AssertionError((case, "unproved native sources", missing))
    if missing:
        required = Counter(item for item in rewards.values() if item in logic.names)
        logic = AccessLogic(generated["access_logic"], master_sword=master,
                            optional=missing, required=required.items())
    manifest = dict(game=GAME, protocol=PROTOCOL, room="Tracker settings " + case, slot="TrackerTest", player=1,
                    seed_file=generated["seed_file"], checks=sorted(rewards), moved=rewards,
                    reward_mode="all_locations", local_items=True, network_sources_schema=2,
                    network_sources=sources, additional_sources=generated["additional_sources"],
                    access_logic=logic.raw, features=features, shop_check_mode="randomized_stock",
                    shop_checks=sorted(generated["seed_file"].get("shops", {})), foreign_only_shops=False,
                    shops_always_open=values["shops_always_open"], shuffle_skulltulas=values["shuffle_skulltulas"],
                    shuffle_master_sword=master, adult_trade_shuffle=values["adult_trade_shuffle"])
    manifest["token"] = token(manifest["room"], 1, manifest["seed_file"]["checksum"], master,
                              features=features, access_logic=logic.raw)
    with tempfile.TemporaryDirectory(prefix="ootrr-tracker-settings-") as temporary:
        base = Path(temporary)
        player = base / "test.apootrr"
        player.write_text(json.dumps(manifest), encoding="utf-8")
        manifest = read_manifest(player)
        profile = base / manifest["token"]
        profile.mkdir()
        # Exercise the real session writer, including canonical native flags.
        save_session(profile, dict(server="ws://PRIVATE_TEST_ONLY", protected="PRIVATE_TEST_PASSWORD", baseline=0),
                     manifest, {name: (item, "TrackerTest") for name, item in rewards.items()})
        session = json.loads((profile / "native-session.json").read_bytes())
    return manifest, session, generated


def snapshot(case, flags=None, journal=None):
    manifest, session, _ = room(case)
    return state_from_bytes(save(full_inventory() if flags is None else flags), manifest, session, journal)


class GeneratedSettingsTests(unittest.TestCase):
    def test_legacy_jabu_switch_and_south_pickups_keep_their_independent_flags(self):
        manifest, session, _ = room("jabu-crates", legacy_cubes=True)
        switch = "Jabu Jabus Belly Before Boss Remake Crate 1"
        south = "Jabu Jabus Belly Main Remake Crate 1"
        checks = session["Checks"]
        # Existing saves must still resolve the original AP IDs and native flags.
        self.assertEqual(checks["7311859"]["Flags"], [759217932])
        self.assertEqual(checks["7311855"]["Flags"], [2432485317])
        self.assertEqual(checks["7311637"]["Flags"], [2478610668])
        current = room("jabu-crates")[1]["Checks"]
        self.assertEqual(checks.keys() - current.keys(), {"7311859", "7311855", "7311637"})
        flag = "Insidejabujabu_Room1_Cleared"
        flags = full_inventory()
        flags["InsideJabuJabuBelly_Gimmick_Onswitch_first"] = 1
        flags.pop(flag)
        for value, expected in ((None, None), (0, False), (1, True)):
            if value is not None:
                flags[flag] = value
            rows = state_from_bytes(save(flags), manifest, session)["locations"]
            self.assertIs(rows[switch]["reachable_child"], expected)
            self.assertIs(rows[switch]["reachable_child_combined"], expected)
            self.assertTrue(rows[south]["reachable_child"])
            self.assertFalse(rows[switch]["checked"] or rows[south]["checked"])
        for name in (south, switch):
            marker = checks[str(LOCATION_IDS[name])]["Flags"][0]
            rows = state_from_bytes(save({**flags, marker: 1}), manifest, session)["locations"]
            self.assertEqual([n for n in (switch, south) if rows[n]["checked"]], [name])

    def test_cow_grotto_pots_share_access_but_keep_their_own_pickup_flags(self):
        pots = ("LLR Talons House Pot 1", "HF Cow Grotto Pot 2")
        for missing, child, adult in (((), True, True), (("Bomb", "Hammer"), False, False),
                                      (("Hammer",), True, False)):
            with self.subTest(missing=missing):
                flags = {k: v for k, v in full_inventory().items() if not any(t in k for t in missing)}
                rows = snapshot("overworld", flags)["locations"]
                for pot in pots:
                    self.assertIs(rows[pot]["reachable_child"], child)
                    self.assertIs(rows[pot]["reachable_child_combined"], child)
                    self.assertIs(rows[pot]["reachable_adult"], adult)
                self.assertTrue(rows["LLR Talons House Pot 2"]["reachable_child"])
        checks = room("overworld")[1]["Checks"]
        for taken in pots:
            flags = full_inventory()
            flags[checks[str(LOCATION_IDS[taken])]["Flags"][0]] = 1
            rows = snapshot("overworld", flags)["locations"]
            self.assertEqual([pot for pot in pots if rows[pot]["checked"]], [taken])

    def test_deku_bridge_pit_grass_follows_scrub_door_and_cutting_ability(self):
        pit = [f"Deku Tree Grass {n}" for n in (6, 10, 11)]
        lobby = "Deku Tree Grass 16"
        chest = "Deku Tree Slingshot Chest"
        sword = {"PouchData.Weapon_Sword_Kokiri.StockNum": 1}
        cleared = {"InsideTheDekuTree_RoomB_Cleared": 1}
        for extra, expected in (({}, False), ({"PouchData.Weapon_Shield_Hylian.StockNum": 1}, False),
                                ({"PouchData.Weapon_Shield_Deku.StockNum": 1}, True),
                                ({"PouchData.Weapon_Range_SlingShot.StockNum": 1}, True),
                                ({"PouchData.Item_Boomerang.StockNum": 1}, True), (cleared, True)):
            with self.subTest(extra=extra):
                state = snapshot("grass", {**sword, **extra})
                rows = state["locations"]
                self.assertTrue(rows[lobby]["reachable_child"])
                self.assertIs(rows[chest]["reachable_child"], expected)
                for name in pit:
                    self.assertIs(rows[name]["reachable_child"], expected)
                    self.assertIs(rows[name]["reachable_child_combined"], expected)
                    self.assertFalse(rows[name]["checked"])
        rows = snapshot("grass", cleared)["locations"]
        self.assertTrue(rows[chest]["reachable_child"])
        # A fixed stick drop can supply a cutter even with empty pockets.
        for name in pit:
            self.assertIs(rows[name]["reachable_child"], rows[lobby]["reachable_child"])

    def test_kokiri_center_rock_uses_deku_quest_step_and_its_own_pickup_flag(self):
        center = "KF Child Rock 11"
        ring = [f"KF Child Rock {n}" for n in (5, 7, 8, 10, 12, 14, 15, 17)]
        for step, expected in (("MeetBoss", False), ("GoToWarpPoint", False), ("Complete", True), (None, None)):
            with self.subTest(step=step):
                flags = full_inventory()
                if step:
                    flags["Step_Get_StoneOfForest"] = murmur3(step)
                else:
                    del flags["Step_Get_StoneOfForest"]
                state = snapshot("rocks", flags)
                row = state["locations"][center]
                self.assertIs(row["reachable_child"], expected)
                self.assertIs(row["reachable_child_combined"], expected)
                self.assertIs(variables_for_state(state)[f"ootrr_reach_child_{LOCATION_IDS[center]}"], expected)
                self.assertFalse(row["reachable_adult"])
                self.assertFalse(row["checked"])
                self.assertTrue(all(state["locations"][n]["reachable_child"] for n in ring))
        flags = full_inventory()
        flags[room("rocks")[1]["Checks"][str(LOCATION_IDS[center])]["Flags"][0]] = 1
        state = snapshot("rocks", flags)
        self.assertTrue(state["locations"][center]["checked"])
        self.assertEqual(state["checked_count"], 1)

    def test_goron_pots_use_the_child_door_and_the_two_open_landings(self):
        chamber = ("GC Darunia Pot 1", "GC Upper Staircase Pot 1", "GC Upper Staircase Pot 2")
        for door, song, ocarina, accessible in ((0, 0, 1, False), (0, 1, 0, False),
                                                (0, 1, 1, True), (1, 0, 0, True)):
            with self.subTest(door=door, lullaby=song, ocarina=ocarina):
                flags = full_inventory()
                flags["HavePlayedEvent.Dm_TimeTemple_0040"] = 1
                flags["DarniaDoor_Opened"] = door
                flags["SageOfFire_Step02_DoorOpen"] = 1  # adult door is independent
                flags["PouchData.Item_Melody_ZeldaLullaby.StockNum"] = song
                for actor in ITEM_DATA["Ocarina"]["tiers"]:
                    flags[f"PouchData.{actor}.StockNum"] = ocarina
                state = snapshot("overworld", flags)
                flat = variables_for_state(state)
                for name in chamber:
                    self.assertIs(flat[f"ootrr_reach_child_{LOCATION_IDS[name]}"], accessible)
                    self.assertIs(state["locations"][name]["reachable_child_combined"], accessible)
                    self.assertFalse(flat[f"ootrr_reach_adult_{LOCATION_IDS[name]}"])
                for name in ("GC Darunia Pot 2", "GC Lower Staircase Pot 1", "GC Medigoron Pot"):
                    self.assertTrue(state["locations"][name]["reachable_child"])
                    self.assertTrue(state["locations"][name]["reachable_adult"])
                for name, child in (("GC Darunia Pot 3", True), ("GC Lower Staircase Pot 2", False)):
                    self.assertIs(state["locations"][name]["reachable_child"], child)
                    self.assertIs(state["locations"][name]["reachable_adult"], not child)
                self.assertEqual(state["checked_count"], 0)

    def test_goron_cracked_walls_protect_only_the_actual_east_pot(self):
        flags = full_inventory()
        # Isolate access inside the city. Removing all three tools can
        # otherwise block the first time travel in this generated room.
        flags["HavePlayedEvent.Dm_TimeTemple_0040"] = 1
        for item in ("Progressive Strength Upgrade", "Bomb Bag"):
            for actor in ITEM_DATA[item]["tiers"]:
                flags[f"PouchData.{OWNERS.get(actor, actor)}.StockNum"] = 0
        flags["PouchData.Item_Hammer.StockNum"] = 0
        east = "GC Upper Staircase Pot 3"
        free = "GC Medigoron Pot"
        for gear, child, adult in ((None, False, False), ("Item_Hammer", False, True),
                                   ("Item_BombBag_Small", True, True), ("Armor_Child_Gauntlet_Goron", True, True)):
            with self.subTest(gear=gear):
                inventory = flags.copy()
                if gear:
                    inventory[f"PouchData.{gear}.StockNum"] = 1
                state = snapshot("overworld", inventory, {"Locations": [LOCATION_IDS["GC Darunia Pot 2"]]})
                self.assertIs(state["locations"][east]["reachable_child"], child)
                self.assertIs(state["locations"][east]["reachable_adult"], adult)
                self.assertTrue(state["locations"][free]["reachable_child"])
                self.assertTrue(state["locations"][free]["reachable_adult"])
                self.assertTrue(state["locations"]["GC Darunia Pot 2"]["checked"])
                self.assertEqual(state["checked_count"], 1)

    def test_goron_maze_replacement_crate_is_child_only_and_not_the_chest_or_spider(self):
        crate, chest = "GC Boulder Maze Crate", "GC Maze Center Chest"
        flags = full_inventory()
        flags["Archipelago.Skull.569390966671955163"] = 1
        state = snapshot("overworld", flags, {"Locations": [LOCATION_IDS[chest]]})
        self.assertTrue(state["locations"][chest]["checked"])
        self.assertTrue(state["locations"][chest]["reachable_adult"])
        row = state["locations"][crate]
        self.assertFalse(row["checked"])
        self.assertTrue(row["reachable_child"])
        self.assertTrue(row["reachable_child_combined"])
        self.assertFalse(row["reachable_adult"])
        flat = variables_for_state(state)
        self.assertFalse(flat["ootrr_reach_adult_" + str(LOCATION_IDS[crate])])
        flag, = room("overworld")[1]["Checks"][str(LOCATION_IDS[crate])]["Flags"]
        flags[flag] = 1
        collected = snapshot("overworld", flags)
        self.assertTrue(collected["locations"][crate]["checked"])
        self.assertFalse(collected["locations"][chest]["checked"])

    def test_lake_and_lab_depths_use_saved_scale_and_wearable_boots(self):
        for scale in (0, 1, 2):
            for boots in (False, True):
                with self.subTest(scale=scale, boots=boots):
                    flags = full_inventory()
                    # The stock counters override historical IsGet. Gold works
                    # even when the previous scale no longer occupies a slot.
                    flags["PouchData.Item_Scale_Silver.StockNum"] = int(scale == 1)
                    flags["PouchData.Item_Scale_Gold.StockNum"] = int(scale == 2)
                    flags["PouchData.Armor_Adult_HeavyBoot.StockNum"] = int(boots)
                    state = snapshot("overworld", flags)
                    self.assertEqual(state["items"]["Progressive Scale"], scale)
                    self.assertEqual(state["items"]["Iron Boots"], int(boots))
                    flat = variables_for_state(state)
                    for age in ("child", "adult"):
                        def reachable(name):
                            return flat[f"ootrr_reach_{age}_{LOCATION_IDS[name]}"]
                        deep = scale == 2 or (boots and age == "adult")
                        for n in (1, 2):
                            self.assertIs(reachable(f"LH Lab Remake Rupee {n}"), deep)
                        self.assertIs(reachable("Lake Hylia Child Remake Crate 1"), age == "child" and deep)
                        self.assertIs(reachable("LH Lab Adult Remake Crate 1"), age == "adult" and deep)
                        self.assertIs(reachable("LH Lab Dive"), scale == 2)
                        for n in (7, 8):
                            self.assertIs(reachable(f"Lake Hylia Child Remake Rupee {n}"),
                                          age == "child" and scale >= 1)
                        for name in ("LH Lab Child Remake Rupee 1", "Lake Hylia Child Remake Rupee 6"):
                            self.assertIs(reachable(name), age == "child")
                    self.assertEqual(state["checked_count"], 0)

    def test_windmill_and_bean_ledge_are_adult_only_even_with_shared_events(self):
        flags = full_inventory()
        enabled = snapshot("overworld", flags)["locations"]
        for name in (WINDMILL_LEDGE, GRAVEYARD_LEDGE):
            self.assertFalse(enabled[name]["reachable_child"])
            self.assertFalse(enabled[name]["reachable_child_combined"])
            self.assertTrue(enabled[name]["reachable_adult"])
        flags[GRAVEYARD_BEAN] = 0  # full stock and longshot, no plant yet
        blocked = snapshot("overworld", flags)["locations"]
        self.assertFalse(blocked[GRAVEYARD_LEDGE]["reachable_adult"])
        self.assertTrue(blocked[WINDMILL_LEDGE]["reachable_adult"])
        self.assertTrue(blocked["Graveyard Dampe Race Freestanding PoH"]["reachable_adult"])
        self.assertTrue(blocked["Song from Windmill"]["reachable_adult"])
        del flags[GRAVEYARD_BEAN]
        self.assertIsNone(snapshot("overworld", flags)["locations"][GRAVEYARD_LEDGE]["reachable_adult"])
        flags[GRAVEYARD_BEAN] = 1
        flags["PouchData.Item_MagicBean.StockNum"] = 0
        self.assertTrue(snapshot("overworld", flags)["locations"][GRAVEYARD_LEDGE]["reachable_adult"])

    def test_the_two_grave_chests_do_not_require_suns_song_and_keep_separate_checks(self):
        flags = full_inventory()
        flags["PouchData.Item_Melody_SunSong.StockNum"] = 0
        shield, heart = "Graveyard Shield Grave Chest", "Graveyard Heart Piece Grave Chest"
        state = snapshot("overworld", flags, {"Locations": [LOCATION_IDS[shield]]})
        self.assertEqual(state["items"]["Suns Song"], 0)
        for name in (shield, heart):
            row = state["locations"][name]
            self.assertTrue(row["reachable_child"])
            self.assertTrue(row["reachable_adult"])
            self.assertEqual(row["checked"], name == shield)
        self.assertEqual(state["checked_count"], 1)

    def test_field_grotto_rupees_require_an_open_cover_or_a_usable_tool(self):
        names = [f"Lake Hylia Remake Rupee {i}" for i in range(1, 4)]
        manifest, session, _ = room("overworld")
        flags = full_inventory()
        flags["HavePlayedEvent.Dm_TimeTemple_0040"] = 1
        flags["IsGet.Item_Bombchu"] = 1
        for gear in ("Bomb Bag", "Progressive Scale"):
            for actor in ITEM_DATA[gear]["tiers"]:
                flags[f"PouchData.{OWNERS.get(actor, actor)}.StockNum"] = 0
        for actor in ("Item_Bomb", "Item_Bombchu", "Item_Hammer", "Armor_Adult_HeavyBoot"):
            flags[f"PouchData.{actor}.StockNum"] = 0
        cover = struct.pack("<Q", 5432128860529907978)
        end = bytes(8)
        for tool, keys, child, adult in (
            (None, end + cover, False, False),  # stale data past the terminator
            ("Item_Hammer", end, False, True),
            ("Item_BombBag_Small", end, True, True),
            ("Item_Bombchu", end, True, True),
            (None, struct.pack("<Q", 123) + cover + end, True, True),
        ):
            inventory = flags.copy()
            if tool:
                inventory[f"PouchData.{tool}.StockNum"] = 1
            data = save(inventory)[:-8] + keys
            rows = state_from_bytes(data, manifest, session)["locations"]
            for name in names:
                self.assertIs(rows[name]["reachable_child"], child, (name, tool, keys))
                self.assertIs(rows[name]["reachable_child_combined"], child, (name, tool, keys))
                self.assertIs(rows[name]["reachable_adult"], adult, (name, tool, keys))
                self.assertFalse(rows[name]["checked"])
        marker = session["Checks"][str(LOCATION_IDS[names[1]])]["Flags"][0]
        rows = snapshot("overworld", {**flags, marker: 1})["locations"]
        self.assertEqual([n for n in names if rows[n]["checked"]], [names[1]])

    def test_field_storms_pool_crates_need_entry_and_depth_for_the_right_age(self):
        manifest, session, _ = room("overworld")
        child = [f"Lon Lon Ranch Child Remake Crate {n}" for n in range(1, 4)]
        adult = [f"Lon Lon Ranch Adult Remake Crate {n}" for n in range(1, 3)]
        opened = 18359593268860138712
        unrelated = 5432128860529907978
        for song, ocarina, cover, scale, boots, as_child, as_adult in (
            (1, 0, 0, 1, 0, False, False),
            (1, 0, unrelated, 2, 1, False, False),
            (0, 1, 0, 2, 1, False, False),
            (1, 1, 0, 1, 0, False, False),
            (1, 1, 0, 1, 1, False, True),
            (1, 1, 0, 2, 0, True, True),
            (0, 0, opened, 0, 0, False, False),
            (0, 0, opened, 2, 0, True, True),
        ):
            flags = full_inventory()
            flags["HavePlayedEvent.Dm_TimeTemple_0040"] = 1
            flags["PouchData.Item_Melody_StormSong.StockNum"] = song
            for actor in ITEM_DATA["Ocarina"]["tiers"]:
                flags[f"PouchData.{actor}.StockNum"] = ocarina
            flags["PouchData.Item_Scale_Silver.StockNum"] = int(scale == 1)
            flags["PouchData.Item_Scale_Gold.StockNum"] = int(scale == 2)
            flags["PouchData.Armor_Adult_HeavyBoot.StockNum"] = boots
            data = save(flags)[:-8] + struct.pack("<QQ", cover, 0)
            state = state_from_bytes(data, manifest, session)
            flat = variables_for_state(state)
            rows = state["locations"]
            self.assertTrue(rows["LLR Child Crate"]["reachable_child"])
            for name in child + adult:
                context = (name, song, ocarina, cover, scale, boots)
                self.assertIs(rows[name]["reachable_child_combined"], as_child and name in child, context)
                self.assertIs(flat[f"ootrr_reach_child_{LOCATION_IDS[name]}"], as_child and name in child, context)
                self.assertIs(flat[f"ootrr_reach_adult_{LOCATION_IDS[name]}"], as_adult and name in adult, context)
                self.assertFalse(rows[name]["checked"])
        marker = session["Checks"][str(LOCATION_IDS[child[2]])]["Flags"][0]
        rows = snapshot("overworld", {**flags, marker: 1})["locations"]
        self.assertEqual([n for n in child + adult if rows[n]["checked"]], [child[2]])

    def test_ranch_grotto_four_pots_need_their_own_cover_and_child_age(self):
        names = ["LLR Front Pot 4", *(f"LLR Rain Shed Pot {i}" for i in range(1, 4))]
        manifest, session, _ = room("overworld")
        flags = full_inventory()
        flags["HavePlayedEvent.Dm_TimeTemple_0040"] = 1
        flags["IsGet.Item_Bombchu"] = 1
        for actor in (*ITEM_DATA["Bomb Bag"]["tiers"], "Item_Bomb", "Item_Bombchu"):
            flags[f"PouchData.{OWNERS.get(actor, actor)}.StockNum"] = 0
        for tool, cover, accessible in (
            (None, 0, False),
            (None, 5432128860529907978, False),  # only the field grotto is open
            ("Item_BombBag_Small", 0, True),
            ("Item_Bombchu", 0, True),
            (None, 6389410949530488865, True),
        ):
            inventory = flags.copy()
            if tool:
                inventory[f"PouchData.{tool}.StockNum"] = 1
            data = save(inventory)[:-8] + struct.pack("<QQ", cover, 0)
            state = state_from_bytes(data, manifest, session)
            flat = variables_for_state(state)
            for name in names:
                row = state["locations"][name]
                self.assertIs(row["reachable_child"], accessible, (name, tool, cover))
                self.assertIs(row["reachable_child_combined"], accessible, (name, tool, cover))
                self.assertIs(flat[f"ootrr_reach_child_{LOCATION_IDS[name]}"], accessible)
                self.assertFalse(row["reachable_adult"] or row["checked"])
        for picked in names:
            marker = session["Checks"][str(LOCATION_IDS[picked])]["Flags"][0]
            rows = snapshot("overworld", {**flags, marker: 1})["locations"]
            self.assertEqual([n for n in names if rows[n]["checked"]], [picked])

    def test_trail_rupees_require_playable_storms_in_both_layouts(self):
        names = ["DMT Rock Red Rupee"] + [f"Death Mountain Remake Rupee {n}" for n in range(1, 6)]
        for song, ocarina in ((False, False), (False, True), (True, False), (True, True)):
            flags = full_inventory()
            flags["PouchData.Item_Melody_StormSong.StockNum"] = int(song)
            for actor in ITEM_DATA["Ocarina"]["tiers"]:
                flags[f"PouchData.{actor}.StockNum"] = int(ocarina)
            state = snapshot("overworld", flags)
            flat = variables_for_state(state)
            self.assertTrue(state["locations"]["DMT Chest"]["reachable_child"])
            for name in names:
                for view in ("child", "adult", "child_combined"):
                    self.assertIs(state["locations"][name]["reachable_" + view], song and ocarina,
                                  (name, view, song, ocarina))
                for view in ("child", "adult"):
                    self.assertIs(flat[f"ootrr_reach_{view}_{LOCATION_IDS[name]}"], song and ocarina)
        # The blue rupees share the unobstructed floor with the other four.
        flags = {k: v for k, v in full_inventory().items() if "Bomb" not in k and "Hammer" not in k}
        marker = room("overworld")[1]["Checks"][str(LOCATION_IDS[names[3]])]["Flags"][0]
        rows = snapshot("overworld", {**flags, marker: 1})["locations"]
        self.assertTrue(all(rows[n]["reachable_child"] for n in names))
        self.assertEqual([n for n in names if rows[n]["checked"]], [names[3]])

    def test_river_pots_need_the_storms_grotto_but_the_open_chest_does_not(self):
        for song, ocarina in ((False, True), (True, False), (True, True)):
            flags = full_inventory()
            flags["PouchData.Item_Melody_StormSong.StockNum"] = int(song)
            for actor in ITEM_DATA["Ocarina"]["tiers"]:
                flags[f"PouchData.{actor}.StockNum"] = int(ocarina)
            state = snapshot("overworld", flags)
            flat = variables_for_state(state)
            for age in ("child", "adult"):
                self.assertTrue(state["locations"]["ZR Open Grotto Chest"]["reachable_" + age])
                for n in range(1, 5):
                    name = f"Zora River {age.title()} Remake Pot {n}"
                    for view in ("child", "adult"):
                        self.assertEqual(flat[f"ootrr_reach_{view}_{LOCATION_IDS[name]}"],
                                         age == view and song and ocarina, (name, view, song, ocarina))

    def test_yaml_engine_manifest_session_and_tracker_agree_on_every_selected_source(self):
        tokens = set()
        for case in CASES:
            with self.subTest(case=case):
                manifest, session, generated = room(case)
                state = snapshot(case)
                flat = variables_for_state(state)
                expected = set(validate_sources(generated)) | ({"ToT Master Sword"} if manifest["shuffle_master_sword"] else set())
                self.assertEqual(set(state["locations"]), expected)
                self.assertEqual(state["selected_count"], len(expected))
                self.assertEqual(state["checked_count"], 0)
                self.assertTrue(state["logic_available"])
                unreachable = {name for name, row in state["locations"].items()
                               if not row["reachable_adult"] and not row["reachable_child_combined"]}
                self.assertFalse(unreachable - set(manifest["access_logic"].get("optional", ())))
                self.assertTrue(flat["ootrr_ready"])
                self.assertEqual({name for name, ident in LOCATION_IDS.items() if flat["ootrr_enabled_" + str(ident)]}, expected)
                self.assertEqual(set(session["Checks"]), {str(LOCATION_IDS[name]) for name in expected})
                self.assertEqual(flat["ootrr_item_" + str(ITEM_IDS["Bottle"])], 5)
                for private in ("PRIVATE_TEST_ONLY", "PRIVATE_TEST_PASSWORD", '"placements"', '"moved"'):
                    self.assertNotIn(private, json.dumps(flat))
                tokens.add(state["room_token"])
        self.assertEqual(len(tokens), len(CASES))

    def test_every_enabled_shop_mode_tracks_all_64_shelves_and_purchase_completion(self):
        self.assertFalse(set(snapshot("default")["locations"]) & SHOP_CHECKS.keys())
        for case in ("shop-stock", "shop-deals", "shop-random"):
            with self.subTest(case=case):
                manifest, session, generated = room(case)
                self.assertEqual(set(manifest["checks"]) & SHOP_CHECKS.keys(), set(SHOP_CHECKS))
                self.assertEqual(len(generated["seed_file"]["shops"]), 64)
                name = "KF Shop Item 1"
                flag = session["Checks"][str(LOCATION_IDS[name])]["Flags"][0]
                state = snapshot(case, {flag: 1})
                self.assertTrue(state["locations"][name]["checked"])
                self.assertEqual(state["checked_count"], 1)
                self.assertTrue(all(state["items"][n] == 0 for n in ITEM_DATA if n.startswith("Buy ")))
                self.assertEqual(state["locations"][name]["enabled"], True)

    def test_foreign_only_is_rejected_for_current_rooms_instead_of_hiding_own_purchases(self):
        manifest, _, _ = room("shop-deals")
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "forged.apootrr"
            path.write_text(json.dumps(dict(manifest, foreign_only_shops=True)), encoding="utf-8")
            with self.assertRaises(ValueError):
                read_manifest(path)

    def test_scrub_modes_keep_sales_and_nearby_grotto_chests_independent(self):
        a = {"DMC Deku Scrub", "LW Deku Scrub Near Bridge", "LW Deku Scrub Grotto Front"}
        b = {"Jabu Jabus Belly Deku Scrub", "LW Deku Scrub Grotto Rear"}
        baseline = set(snapshot("rewards")["locations"])
        for case, extra in (("scrubs-a", a), ("scrubs-b", b), ("scrubs-both", a | b)):
            with self.subTest(case=case):
                state = snapshot(case)
                self.assertEqual(set(state["locations"]) - baseline, extra)
                name = sorted(extra)[0]
                done = snapshot(case, journal={"Locations": [LOCATION_IDS[name]]})
                self.assertTrue(done["locations"][name]["checked"])
                self.assertFalse(done["locations"]["DMC Upper Grotto Chest"]["checked"])
                self.assertEqual(done["checked_count"], 1)

    def test_skull_selection_and_real_day_night_song_rules(self):
        for case, expected in (("default", 0), ("skulls-pinned", 44), ("skulls-matched", 100)):
            with self.subTest(case=case):
                _, _, generated = room(case)
                self.assertEqual(sum(row["kind"] == "skull" for row in generated["network_sources"].values()), expected)
        flags = full_inventory()
        actor = ITEM_DATA["Suns Song"]["actor"]
        flags["IsGet." + actor] = flags["PouchData." + actor + ".StockNum"] = 0
        name = "Kak GS Watchtower"
        self.assertTrue(snapshot("skulls-day", flags)["locations"][name]["reachable_child"])
        self.assertFalse(snapshot("skulls-night", flags)["locations"][name]["reachable_child"])
        flags["IsGet." + actor] = flags["PouchData." + actor + ".StockNum"] = 1
        state = snapshot("skulls-night", flags)
        self.assertTrue(state["locations"][name]["reachable_child"])
        self.assertFalse(state["locations"][name]["checked"], "A held token is not proof of this particular skull.")

    def test_dungeon_item_modes_and_starting_gear_do_not_duplicate_inventory(self):
        for case in ("dungeon-removed", "dungeon-start", "dungeon-anywhere"):
            with self.subTest(case=case):
                manifest, _, _ = room(case)
                self.assertEqual(engine_settings(CASES[case])["starting_age"], "child")
                state = snapshot(case)
                self.assertEqual(state["items"]["Small Key (Forest Temple)"], 99)
                self.assertEqual(state["items"]["Progressive Wallet"], 2)
                self.assertEqual(len(state["stats"]["bottles"]), 5)
                start = {manifest["access_logic"]["world"]["items"][i]["name"]: n
                         for i, n in manifest["access_logic"]["world"]["start"]}
                if case != "dungeon-anywhere":
                    self.assertEqual(start["Map (Deku Tree)"], 1)
                    self.assertEqual(start["Compass (Fire Temple)"], 1)
                if case == "dungeon-removed":
                    self.assertEqual(start["Boss Key (Ganons Castle)"], 1)

    def test_native_bombchu_stock_unlocks_the_castle_trial_with_randomized_shops(self):
        for case in ("shop-stock", "shop-deals", "shop-random"):
            with self.subTest(case=case):
                flags = full_inventory()
                flags["PouchData.Item_Bombchu.StockNum"] = 0
                flags["IsGet.Item_Bombchu"] = 1
                before = snapshot(case, flags)
                name = "Ganons Tower Boss Key Chest"
                self.assertFalse(before["locations"][name]["reachable_adult"])
                self.assertEqual(before["items"]["Bombchus"], 1, "Historical ownership cannot provide usable ammunition.")
                flags["PouchData.Item_Bombchu.StockNum"] = 1
                after = snapshot(case, flags)
                self.assertTrue(after["locations"][name]["reachable_adult"])
                self.assertEqual(after["items"]["Buy Bombchu (10)"], 0)
                self.assertEqual(after["items"]["Bombchus"], 1)

    def test_spent_small_keys_keep_the_real_forest_temple_routes_accessible(self):
        flags = full_inventory()
        flags["DungeonInfo.ForestTemple.SmallKeyNum"] = 0
        flags["DungeonInfo.ForestTemple.SmallKeyTotalNum"] = 0
        empty = snapshot("dungeon-anywhere", flags)
        flags["DungeonInfo.ForestTemple.SmallKeyTotalNum"] = 5
        spent = snapshot("dungeon-anywhere", flags)
        name = "Forest Temple Boss Key Chest"
        self.assertFalse(empty["locations"][name]["reachable_adult"])
        self.assertTrue(spent["locations"][name]["reachable_adult"])
        self.assertEqual(spent["stats"]["dungeon_keys"]["Forest Temple"], {"current": 0, "total": 5})
        self.assertEqual(spent["items"]["Small Key (Forest Temple)"], 5)

    def test_entrance_shuffle_and_open_world_keep_the_actual_rolled_connections(self):
        state = snapshot("entrances-open")
        manifest, _, generated = room("entrances-open")
        entrances = generated["seed_file"]["entrances"]
        self.assertTrue(any(source != target for source, target in entrances.items()))
        self.assertEqual(state["entrances"], entrances)
        self.assertEqual(variables_for_state(state)["ootrr_entrances"], entrances)
        self.assertEqual(set(state["locations"]), set(manifest["checks"]))

    def test_trade_consumption_and_adult_save_age_cannot_invent_a_shuffled_master_sword(self):
        flags = full_inventory()
        sword = ITEM_DATA["Master Sword"]["actor"]
        flags["IsGet." + sword] = flags["PouchData." + sword + ".StockNum"] = 0
        flags["Sequence_IsChildhood"] = 0
        state = snapshot("trade-master", flags)
        self.assertEqual(state["age"], "adult")
        self.assertEqual(state["items"]["Master Sword"], 0)
        self.assertTrue(state["locations"]["Kak Anju as Adult"]["reachable_adult"])
        self.assertTrue(state["locations"][FIELD_SCRUB]["reachable_adult"])
        self.assertTrue(state["locations"][FIELD_SCRUB]["reachable_child"])
        self.assertFalse(state["locations"][FIELD_SCRUB]["checked"])
        self.assertEqual(variables_for_state(state)["ootrr_item_" + str(ITEM_IDS["Master Sword"])], 0)
        flags["Sequence_IsChildhood"] = 1
        child = snapshot("trade-master", flags)
        self.assertTrue(child["locations"]["ToT Master Sword"]["reachable_child"])
        self.assertTrue(child["locations"]["Kak Anju as Adult"]["reachable_adult"])
        self.assertEqual(child["items"]["Master Sword"], 0)
        self.assertEqual(child["checked_count"], 0)
        self.assertTrue(set(TRADE_CHECKS) <= state["locations"].keys())
        flags["IsGet." + sword] = flags["PouchData." + sword + ".StockNum"] = 1
        flags["PouchData.Item_PocketCucco.StockNum"] = 0
        lost = snapshot("trade-master", flags)
        name = "Kak Anju Trade Pocket Cucco"
        self.assertFalse(lost["locations"][name]["reachable_adult"])
        flags["PouchData.Item_PocketCucco.StockNum"] = 1
        held = snapshot("trade-master", flags)
        self.assertTrue(held["locations"][name]["reachable_adult"])
        self.assertFalse(held["locations"][name]["checked"])


if __name__ == "__main__":
    unittest.main()
