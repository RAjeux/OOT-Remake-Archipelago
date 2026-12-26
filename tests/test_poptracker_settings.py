"""Player YAML -> real native engine -> validated manifest -> save -> tracker.

Every generated room and session is private and temporary. No game, AP server,
installed profile or real save is opened. Inventories use the native save layout;
source selection and access rules come from the packaged WASM engine.
"""
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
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
from ootrr_triforce.network_catalog import validate_sources
from ootrr_triforce.player import read_manifest
from ootrr_triforce.poptracker_bridge import variables_for_state
from ootrr_triforce.poptracker_state import BOTTLE_HASHES, DUNGEONS, FIELD_SCRUB, OWNERS, state_from_bytes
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
    flags.update({"PouchData.Item_Token_Gold.StockNum": 100, "PouchData.Item_MagicBean.StockNum": 10,
                  "PouchData.Item_DekuNut.StockNum": 20, "PouchData.Item_DekuStick.StockNum": 10,
                  "PouchData.Item_Bomb.StockNum": 40, "PouchData.Item_Bombchu.StockNum": 50,
                  "PlayerStatus.MaxLife": 80, "PlayerStatus.MPMax": 240, "PlayerStatus.CurrentRupee": 999})
    return flags


@lru_cache(maxsize=None)
def room(case):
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
