"""Public YAML settings stay typed and inside the implemented AP coverage."""
import ast
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
from ootrr_triforce.settings import (AP_ONLY, EARLY_ITEMS, FIXED_SETTINGS, OPTION_SPECS, SPEC_BY_ID,
                                     STARTING_ITEMS, STARTING_SONGS, default_options,
                                     engine_settings, validate_options, yaml_options)
from ootrr_triforce.catalog import GAME
from ootrr_triforce.feature_settings import LEGACY_DIFFICULTY_DEFAULTS, feature_config


class DirectSettingsTests(unittest.TestCase):
    def test_player_yaml_export_asks_only_name_quotes_it_and_never_overwrites(self):
        from ootrr_triforce.i18n import tr
        tree = ast.parse((ROOT / "client/ootrr_triforce/player.py").read_text(encoding="utf-8"))
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "export_yaml")
        name = 'Zelda "E": test'
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            original = folder / ("Player-" + re.sub(r"[^\w -]", "_", name) + ".yaml")
            original.write_bytes(b"previous player file\n")
            ask, choose = Mock(return_value=name), Mock(return_value=folder)
            namespace = dict(input=ask, choose=choose, GAME=GAME, json=json, re=re, yaml_options=yaml_options, tr=tr)
            exec(compile(ast.Module(body=[function], type_ignores=[]), "player.py", "exec"), namespace)
            with redirect_stdout(io.StringIO()):
                namespace["export_yaml"]()
                namespace["export_yaml"]()
            self.assertEqual(ask.call_count, 2)
            self.assertEqual(choose.call_count, 2)
            self.assertTrue(all(call.kwargs == {"folder": True} for call in choose.call_args_list))
            self.assertEqual(original.read_bytes(), b"previous player file\n")
            created = sorted(path for path in folder.glob("*.yaml") if path != original)
            self.assertEqual(len(created), 2)
            for path in created:
                text = path.read_text(encoding="utf-8")
                self.assertIn("name: " + json.dumps(name, ensure_ascii=False) + "\n", text)
                self.assertIn("game: " + json.dumps(GAME) + "\n", text)
                options = {key: json.loads(value) for key, value in
                           re.findall(r"^  ([a-z_]+): (.+)$", text, flags=re.M)}
                self.assertEqual(options, default_options())
                self.assertIs(options["death_link"], False)
                self.assertNotIn("kokiri_shop_checks", options)
                self.assertEqual(options["shuffle_shops"], "off")
                self.assertNotIn("OOTRR1-", text)

    def test_native_local_shuffles_keep_existing_defaults_and_unsupported_modes_hidden(self):
        shuffles = {name for name in SPEC_BY_ID if name.startswith("shuffle_")}
        self.assertTrue({"shuffle_chests", "shuffle_shops", "shuffle_skulltulas", "shuffle_songs",
                         "shuffle_rewards", "shuffle_entrances", "shuffle_cows", "shuffle_pots"} <= shuffles)
        self.assertFalse({"shuffle_silver_rupees", "shuffle_hideoutkeys", "shuffle_scrubs"} & shuffles)
        native = engine_settings({})
        self.assertEqual(native["shuffle_dungeon_rewards"], "vanilla")
        for name in ("shuffle_boss_hearts", "shuffle_ocarinas", "shuffle_kokiri_sword", "shuffle_cows",
                     "shuffle_trade_checks", "shuffle_silver_rupees", "shuffle_beehives"):
            self.assertIs(native[name], False, name)
        for name in ("shuffle_rewards", "shuffle_pots", "shuffle_crates", "shuffle_freestanding_items",
                     "shuffle_skulltulas", "shuffle_songs", "shuffle_entrances"):
            self.assertEqual(native[name], "off", name)
        self.assertIs(native["bombchus_in_logic"], False)
        self.assertIs(native["gossip_hints"], False)
        self.assertEqual(native["misc_hints"], [])
        self.assertIs(native["chests_match_contents"], False)
        self.assertEqual(native["logic_rules"], "glitchless")
        self.assertEqual(native["starting_age"], "child")
        self.assertIs(native["triforce_hunt"], False)
        self.assertFalse(set(AP_ONLY).intersection(native))

    def test_yaml_lists_every_public_native_option_with_independent_defaults(self):
        self.assertEqual(len(OPTION_SPECS), len(SPEC_BY_ID))
        rendered = yaml_options()
        names = re.findall(r"^  ([a-z_]+):", rendered, flags=re.M)
        self.assertEqual(set(names), set(SPEC_BY_ID).difference({"death_link"}))
        self.assertEqual(len(names), len(set(names)))
        self.assertNotIn("ootrr_settings:", rendered)
        self.assertNotIn("OOTRR1-", rendered)
        self.assertIn("shuffle_dungeon_rewards:", rendered)
        self.assertNotIn("shuffle_silver_rupees:", rendered)
        first, second = default_options(), default_options()
        first["starting_items"].append("bow")
        first["starting_songs"].append("eponas_song")
        self.assertEqual(second["starting_items"], [])
        self.assertEqual(second["starting_songs"], [])

    def test_container_colors_are_opt_in_and_never_change_native_shuffles(self):
        self.assertIn("container_colors", AP_ONLY)
        self.assertIs(default_options()["container_colors"], False)
        for choices in ({}, {"shuffle_pots": "dungeons", "shuffle_crates": "overworld",
                             "shuffle_grass": "all", "shuffle_rocks": "all"}):
            enabled = dict(choices, container_colors=True)
            self.assertIs(validate_options(enabled)["container_colors"], True)
            self.assertEqual(engine_settings(enabled), engine_settings(choices))
        with self.assertRaisesRegex(ValueError, "container_colors"):
            validate_options({"container_colors": "turquoise"})
        for language, detail in (("en", "flying pots"), ("fr", "pots volants")):
            template = yaml_options(language=language)
            block = template[template.index("  shuffle_grass:"):template.index("  container_colors: false\n")]
            self.assertIn(detail, block)
            self.assertIn("turquoise", block)

    def test_underwater_glow_is_on_by_default_and_independent_of_pickup_shuffles(self):
        key = "underwater_item_glow"
        self.assertIn(key, AP_ONLY)
        self.assertIs(default_options()[key], True)
        for choices in ({}, {"shuffle_freestanding_items": "all"}):
            for enabled in (False, True):
                settings = validate_options({**choices, key: enabled})
                self.assertIs(settings[key], enabled)
                self.assertEqual(engine_settings(settings), engine_settings(choices))
        with self.assertRaisesRegex(ValueError, key):
            validate_options({key: "blue"})
        for language, detail in (("en", "shuffled freestanding items"), ("fr", "objets isolés randomisés")):
            template = yaml_options(language=language)
            block = template[template.index("  container_colors:"):template.index("  underwater_item_glow: true\n")]
            self.assertIn(detail, block)

    def test_yaml_shop_choices_distinguish_native_random_deals_from_ap_random(self):
        self.assertEqual(SPEC_BY_ID["shuffle_shops"]["choices"][6], "random")
        for language in ("en", "fr"):
            rendered = yaml_options(language=language)
            self.assertIn("deals_3, deals_4, random_deals", rendered)
            self.assertNotIn("deals_3, deals_4, random\n", rendered)
        self.assertEqual(engine_settings({"shuffle_shops": "random"})["shuffle_shops"], "random")
        with self.assertRaises(ValueError):
            engine_settings({"shuffle_shops": "random_deals"})

    def test_early_choices_are_independent_ap_only_controls(self):
        baseline = dict(shuffle_kokiri_sword=True, shuffle_master_sword=True, shuffle_rewards="supported",
                        shuffle_ocarinas=True)
        defaults = default_options()
        self.assertFalse(defaults["hint_early_items"])
        for key in EARLY_ITEMS:
            self.assertEqual(defaults[key], "off")
            self.assertEqual(SPEC_BY_ID[key]["choices"], ("off", "local", "global"))
        for mode in ("local", "global"):
            choices = dict(baseline, **dict.fromkeys(EARLY_ITEMS, mode), hint_early_items=True)
            self.assertEqual(engine_settings(choices), engine_settings(baseline))
            self.assertEqual(feature_config(choices), feature_config(baseline))
        for key, dependency in (("early_kokiri_sword", "shuffle_kokiri_sword"),
                                ("early_master_sword", "shuffle_master_sword"),
                                ("early_ocarina", "shuffle_ocarinas")):
            with self.assertRaisesRegex(ValueError, dependency):
                validate_options({key: "global"})
        with self.assertRaisesRegex(ValueError, "early_kokiri_sword"):
            validate_options(dict(baseline, early_kokiri_sword="remote"))

    def test_yaml_random_colours_use_an_explicit_ap_key_without_changing_native_values(self):
        self.assertEqual(SPEC_BY_ID["cosmetic_color_mode"]["choices"][2], "random")
        for language in ("en", "fr"):
            rendered = yaml_options(language=language, values={"cosmetic_color_mode": "random"})
            self.assertIn('  cosmetic_color_mode: "random_colors"', rendered)
            self.assertIn("off, custom, random_colors, shared", rendered)
            self.assertNotIn('  cosmetic_color_mode: "random"', rendered)
        self.assertNotIn("cosmetic_color_mode", engine_settings({"cosmetic_color_mode": "random"}))
        with self.assertRaises(ValueError):
            engine_settings({"cosmetic_color_mode": "random_colors"})

    def test_native_key_choices_are_the_implemented_subsets(self):
        self.assertEqual(set(SPEC_BY_ID["zora_fountain"]["choices"]), {"closed", "open"})
        self.assertEqual(set(SPEC_BY_ID["shuffle_smallkeys"]["choices"]),
                         {"vanilla", "dungeon", "any_dungeon", "keysanity"})
        boss = {"remove", "vanilla", "dungeon", "regional", "overworld", "any_dungeon", "keysanity"}
        self.assertEqual(set(SPEC_BY_ID["shuffle_bosskeys"]["choices"]), boss)
        self.assertEqual(set(SPEC_BY_ID["shuffle_ganon_bosskey"]["choices"]), boss | {"lacs_dungeons", "lacs_medallions"})
        self.assertEqual(set(SPEC_BY_ID["shuffle_mapcompass"]["choices"]),
                         {"remove", "startwith", "vanilla", "dungeon", "regional", "any_dungeon", "keysanity"})
        self.assertEqual(set(SPEC_BY_ID["bridge"]["choices"]), {"vanilla", "dungeons", "open", "medallions"})
        for name in ("shuffle_smallkeys", "shuffle_bosskeys", "shuffle_ganon_bosskey", "shuffle_mapcompass"):
            with self.subTest(option=name):
                with self.assertRaises(ValueError):
                    engine_settings({"shuffle_chests": "overworld", name: "keysanity"})
                self.assertEqual(engine_settings({"shuffle_chests": "dungeons", name: "keysanity"})[name], "keysanity")
        with self.assertRaises(ValueError):
            engine_settings({"shuffle_chests": "dungeons", "shuffle_bosskeys": "overworld"})

    def test_known_values_reach_the_native_json_with_kokiri_goods_only(self):
        given = {"open_forest": "open", "open_kakariko": "open", "door_of_time_condition": "open",
                 "starting_hearts": 6, "faster_blocks": True, "trials": 3, "enemy_health": 125,
                 "starting_items": ["bombchus", "big_bomb_bag", "deku_shield"],
                 "starting_songs": ["eponas_song"], "death_link": True, "shuffle_shops": "shuffle"}
        native = engine_settings(given)
        for name, value in given.items():
            if name in LEGACY_DIFFICULTY_DEFAULTS:
                self.assertEqual(native[name], LEGACY_DIFFICULTY_DEFAULTS[name])
                self.assertEqual(feature_config(validate_options(given))["settings"][name], value)
            elif name not in AP_ONLY:
                self.assertEqual(native[name], value if not isinstance(value, list) else
                                 [item for item in SPEC_BY_ID[name]["choices"] if item in value])
        self.assertEqual(native["shuffle_shops"], "shuffle")
        self.assertEqual(engine_settings({"shuffle_shops": "off"})["shuffle_shops"], "off")
        self.assertEqual({name: native[name] for name in FIXED_SETTINGS}, FIXED_SETTINGS)

    def test_open_bridge_canonicalizes_to_the_existing_zero_reward_gate(self):
        expected = engine_settings({"bridge": "dungeons", "bridge_rewards": 0})
        for count in (None, 0, 9):
            values = {"bridge": "open"}
            if count is not None:
                values["bridge_rewards"] = count
            with self.subTest(count=count):
                public = validate_options(values)
                self.assertEqual(public["bridge"], "open")
                self.assertEqual(public["bridge_rewards"], 0)
                self.assertEqual(validate_options(public), public)
                self.assertEqual(engine_settings(public), expected)
        for count in (1, 5):
            with self.subTest(conflicting_count=count), self.assertRaisesRegex(ValueError, "fixes bridge_rewards at zero"):
                engine_settings({"bridge": "open", "bridge_rewards": count})
        with self.assertRaisesRegex(ValueError, "only used with bridge: dungeons"):
            engine_settings({"bridge": "vanilla", "bridge_rewards": 0})

    def test_invalid_types_ranges_and_untracked_options_are_rejected(self):
        for values in ({"shuffle_smallkeys": "overworld"},
                       {"shuffle_mapcompass": "overworld"}, {"shuffle_ganon_bosskey": "lacs_dungeons"},
                       {"bridge": "tokens"}, {"zora_fountain": "adult"}, {"starting_hearts": 0}, {"starting_hearts": True},
                       {"starting_hearts": "6"}, {"enemy_speed": 201}, {"more_enemies": 99}, {"enemy_health": 101},
                       {"death_link": "false"}, {"faster_blocks": 2}, {"starting_items": "bow"},
                       {"starting_items": ["zeldas_letter"]}, {"starting_songs": ["unknown_song"]},
                       {"shuffle_dungeon_rewards": "anywhere"}, {"shuffle_boss_hearts": "true"},
                       {"kokiri_shop_checks": True}, {"shuffle_shops": "deals_5"},
                       {"ootrr_settings": "OOTRR1-AAAA"}, {"unknown_setting": True}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                engine_settings(values)
        # Public difficulty controls deliberately use the native menu's steps.
        self.assertEqual(validate_options({"enemy_health": 125})["enemy_health"], 125)
        self.assertEqual(engine_settings({"enemy_health": 125})["enemy_health"], 100)
        self.assertEqual(feature_config(validate_options({"enemy_health": 125}))["settings"]["enemy_health"], 125)

    def test_forest_time_and_starting_inventory_conflicts_are_rejected(self):
        self.assertNotIn("zeldas_letter", STARTING_ITEMS)
        self.assertEqual(len(STARTING_SONGS), 12)
        for values in ({"open_kakariko": "open"},
                       {"open_forest": "open", "open_kakariko": "open", "starting_songs": ["zeldas_lullaby"]},
                       {"early_beds": True, "time_always_passes": False},
                       {"starting_items": ["bombchus"]}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                engine_settings(values)
        for bag in ("bomb_bag", "big_bomb_bag", "biggest_bomb_bag"):
            self.assertIn("bombchus", engine_settings({"starting_items": [bag, "bombchus"]})["starting_items"])
        values = validate_options({"starting_items": ["bow", "bow", "bomb_bag"]})
        self.assertEqual(values["starting_items"].count("bow"), 1)

    def test_native_local_families_prices_and_lacs_have_effective_dependencies(self):
        changed = {"shuffle_rewards": "supported", "shuffle_cows": True, "adult_trade_shuffle": True,
                   "shuffle_ocarinas": True, "shuffle_songs": "anywhere", "song_harp_colors": False,
                   "shuffle_ganon_bosskey": "lacs_dungeons", "lacs_rewards": 3,
                   "shuffle_scrubs_a": True, "scrub_prices": "fixed", "scrub_price_fixed": 0,
                   "scrub_hint_text": True, "shuffle_merchants": "all", "plant_beans": True,
                   "merchant_prices": "fixed", "merchant_price_fixed": 99,
                   "fairy_prices": "fixed", "fairy_price_fixed": 0,
                   "shuffle_shops": "deals_4", "shopsanity_prices": "giant",
                   "shuffle_pots": "all", "shuffle_entrances": "dungeons"}
        native = engine_settings(changed)
        for key, expected in changed.items():
            self.assertEqual(native[key], expected, key)
        self.assertIs(native["bombchus_in_logic"], False)
        self.assertEqual(native["shuffle_hideoutkeys"], "vanilla")
        self.assertEqual(engine_settings({"shuffle_chests": "off", "shuffle_skulltulas": "matched"})["shuffle_chests"], "off")
        for shop in ("deals_1", "deals_2", "deals_3", "deals_4", "random"):
            self.assertEqual(engine_settings({"shuffle_chests": "off", "shuffle_shops": shop})["shuffle_shops"], shop)
        for bad in ({"shuffle_cows": True}, {"shuffle_ocarinas": True}, {"adult_trade_shuffle": True},
                    {"scrub_prices": "cheap"}, {"scrub_hint_text": True}, {"merchant_prices": "fixed"},
                    {"fairy_price_fixed": 0}, {"lacs_rewards": 3}, {"song_harp_colors": False},
                    {"shopsanity_prices": "giant"}, {"shuffle_rewards": "supported", "shuffle_merchants": "beans"},
                    {"shuffle_chests": "dungeons", "shuffle_kokiri_sword": True},
                    {"enemy_gates": True, "shuffle_entrances": "dungeons"}):
            with self.subTest(settings=bad), self.assertRaises(ValueError):
                validate_options(bad)

    def test_native_network_sources_do_not_require_the_old_chest_shop_deal_subset(self):
        for additions in ({}, {"shuffle_shops": "shuffle"}, {"shuffle_pots": "all"},
                          {"shuffle_grass": "all"}, {"shuffle_rewards": "supported"}):
            with self.subTest(additions=additions):
                values = validate_options(dict(shuffle_chests="off", **additions))
                self.assertEqual(values["shuffle_chests"], "off")
                for key, value in additions.items():
                    self.assertEqual(values[key], value)


if __name__ == "__main__":
    unittest.main()
