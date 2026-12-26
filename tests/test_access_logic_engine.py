"""Exercise remake access predicates from the actual packaged Rust engine."""
from collections import Counter
import json
from pathlib import Path
import random
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
from ootrr_triforce.access_logic import AccessLogic, Ctx, Search, ev, key_caps
from ootrr_triforce.engine import run_engine
from ootrr_triforce.settings import engine_settings
from ootrr_triforce.network_catalog import validate_sources
from ootrr_triforce.pool_adjustments import prepare as prepare_pool, from_manifest


class NativeAccessGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.generated = json.loads(run_engine("generate", dict(seed="AP-ACCESS-REGRESSION",
            settings=engine_settings(dict(shuffle_rewards="supported", shuffle_ocarinas=True,
                                          shuffle_songs="anywhere")),
            features=dict(schema=1, settings={}))))
        cls.sources = validate_sources(cls.generated)
        cls.access = AccessLogic(cls.generated["access_logic"])

    def test_memory_game_uses_native_child_ocarina_without_unshuffled_n64_buttons(self):
        access = self.access
        w = access.world
        names = access.routes["LW Ocarina Memory Game"]
        counts = [0] * len(w.items)
        counts[w.item_ix["Ocarina"]] = 1
        self.assertTrue(any(ev(w.loc_rule[l], Ctx(counts, 1, 0, w.loc_region[l], None)) for l in names))
        self.assertFalse(any(ev(w.loc_rule[l], Ctx(counts, 0, 0, w.loc_region[l], None)) for l in names))
        counts[w.item_ix["Ocarina"]] = 0
        self.assertFalse(any(ev(w.loc_rule[l], Ctx(counts, 1, 0, w.loc_region[l], None)) for l in names))
        self.assertIn("LW Ocarina Memory Game", access.sweep({"Ocarina": 1}).reach)

    def test_every_declared_new_source_has_an_exact_rule_and_owned_item_pool(self):
        self.assertEqual(self.generated["network_sources_schema"], 2)
        additions = self.generated["additional_sources"]
        self.assertTrue(additions)
        self.assertTrue(set(additions) <= self.sources.keys())
        held = Counter(row["generated_item"] for row in self.sources.values())
        result = self.access.sweep(held)
        self.assertTrue(result.won)
        self.assertFalse(set(self.sources) - result.reach)
        self.assertFalse(set(additions) & self.generated["seed_file"]["placements"].keys())

    def test_story_rewards_include_the_lake_bottle_and_closed_zora_still_requires_the_letter(self):
        self.assertIn("LH Underwater Item", self.generated["additional_sources"])
        self.assertEqual(self.sources["LH Underwater Item"]["generated_item"], "Rutos Letter")
        held = Counter(row["generated_item"] for row in self.sources.values())
        self.assertEqual((held["Rutos Letter"], held["Zeldas Letter"]), (1, 1))
        jabu = "Jabu Jabus Belly Map Chest"
        self.assertIn(jabu, self.access.sweep(held).reach)
        del held["Rutos Letter"]
        held["Bottle"] += 1
        self.assertNotIn(jabu, self.access.sweep(held).reach)

    def test_gate_settings_remove_only_the_corresponding_letters_without_losing_checks_or_bottles(self):
        for rewards, gate, fountain in (("off", "closed", "closed"), ("off", "open", "open"),
                                       ("supported", "open", "closed"), ("supported", "closed", "open"),
                                       ("supported", "open", "open")):
            with self.subTest(rewards=rewards, gate=gate, fountain=fountain):
                settings = engine_settings(dict(shuffle_rewards=rewards, open_forest="open",
                                                open_kakariko=gate, zora_fountain=fountain))
                room = json.loads(run_engine("generate", dict(seed="AP-TEST-LETTERS", settings=settings)))
                sources = validate_sources(room)
                access = AccessLogic(room["access_logic"])
                moved = {name: row["generated_item"] for name, row in sources.items()}
                pool = prepare_pool(moved, settings, set(), random.Random(1))
                room.update(moved=moved, features=dict(schema=1, settings={}),
                            pool_substitutions={name: item for name, item in pool.items() if item != moved[name]})
                self.assertEqual(from_manifest(room), pool)
                self.assertEqual("HC Zeldas Letter" in sources, rewards == "supported")
                if fountain == "open":
                    self.assertEqual(moved["LH Underwater Item"], "Bottle")
                elif rewards == "off":
                    self.assertNotIn("LH Underwater Item", moved)
                held = Counter(pool.values())
                available = held + Counter(access.world.items[i] for i in access.fixed.values())
                self.assertEqual(available["Rutos Letter"], int(fountain == "closed"))
                self.assertEqual(available["Zeldas Letter"], int(gate == "closed"))
                complete = access.sweep(held)
                self.assertTrue(complete.won)
                self.assertFalse(set(sources) - complete.reach)
                if gate == "open" and fountain == "open":
                    # Check vanilla routes too. Malon has left the castle, so
                    # even the fixed Weird Egg must not be needed at the ranch.
                    w = access.world
                    counts = [held[name] for name in w.items]
                    for item, quantity in w.start:
                        counts[item] += quantity
                    search = Search(w, counts)
                    search.settle({l: i for l, i in access.fixed.items() if w.items[i] != "Weird Egg"})
                    for name in ("Song from Impa", "Song from Malon", "LLR Talons Chickens",
                                 "Deku Theater Mask of Truth", "HF Ocarina of Time Item", "LW Gift from Saria",
                                 "Jabu Jabus Belly Map Chest"):
                        self.assertTrue(search.loc_access(w.loc_ix[name]), name)
                    self.assertTrue(search.won())

    def test_rolled_key_totals_use_the_remake_layout_and_include_all_owned_keys(self):
        pool = (row["generated_item"] for row in self.sources.values())
        self.assertEqual(key_caps(self.access.raw, pool), [5, 8, 4, 5, 5, 2, 9, 1])

    def test_submerged_well_chests_need_the_lullaby_even_with_bombs(self):
        front = "Bottom of the Well Front Center Bombable Chest"
        side = "Bottom of the Well Underwater Left Chest"
        self.assertIn(side, self.generated["additional_sources"])
        self.assertEqual(self.sources[side]["generated_item"], "Rupees (5)")
        held = Counter(row["generated_item"] for row in self.sources.values())
        for missing in ("Zeldas Lullaby", "Ocarina"):
            items = held.copy()
            del items[missing]
            reachable = self.access.sweep(items).reach
            self.assertTrue({front, side}.isdisjoint(reachable), missing)
            if missing == "Zeldas Lullaby":
                self.assertIn("Bottom of the Well Back Left Bombable Chest", reachable)
        for item in ("Bomb Bag", "Bombchus (5)", "Bombchus (10)", "Bombchus (20)"):
            del held[item]
        reachable = self.access.sweep(held).reach
        self.assertTrue({front, side} <= reachable)
        self.assertNotIn("Bottom of the Well Back Left Bombable Chest", reachable)

    def test_submerged_well_chests_follow_dungeon_chest_scope(self):
        names = {"Bottom of the Well Front Center Bombable Chest", "Bottom of the Well Underwater Left Chest"}
        for mode in ("all", "dungeons", "overworld", "off"):
            with self.subTest(mode=mode):
                settings = engine_settings(dict(shuffle_chests=mode, shuffle_mapcompass="vanilla",
                    shuffle_smallkeys="vanilla", shuffle_bosskeys="vanilla", shuffle_rewards="supported"))
                room = json.loads(run_engine("generate", dict(seed="WELL-DRAIN-REMIX", settings=settings)))
                selected = validate_sources(room)
                self.assertEqual(names & selected.keys(), names if mode in ("all", "dungeons") else set())


if __name__ == "__main__":
    unittest.main()
