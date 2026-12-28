"""Real controls export one typed schema, without touching a game or parsing YAML."""
import json
from pathlib import Path
import re
import sys
import tkinter as tk
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
from ootrr_triforce.app_window import yaml_content
from ootrr_triforce.settings import AP_ONLY, OPTION_SPECS, SPEC_BY_ID, default_options, engine_settings
from ootrr_triforce.settings_labels import (LABELS, choice_label, description, normalize_inactive,
                                           choice_description, selection_summary, setting_label)
from ootrr_triforce.settings_window import SettingsWindow, search_text, window_size


def parsed_values(text):
    return {name: json.loads(value) for name, value in re.findall(r"^  ([a-z_]+): (.+)$", text, re.M)}


class SettingsExportTests(unittest.TestCase):
    def test_search_and_window_sizes_work_on_small_displays(self):
        self.assertEqual(search_text("ÉPÉE, cœur shuffle_skulltulas"), "epee, coeur shuffle skulltulas")
        for width, height in ((1366, 768), (1024, 600), (1920, 1080)):
            actual_width, actual_height = window_size(width, height)
            self.assertLessEqual(actual_width, width - 60)
            self.assertLessEqual(actual_height, height - 100)
    def test_all_controls_have_bilingual_labels_and_help(self):
        self.assertEqual(set(LABELS), set(SPEC_BY_ID))
        for name in SPEC_BY_ID:
            for language in ("en", "fr"):
                self.assertTrue(setting_label(name, language).strip(), name)
                self.assertTrue(description(name, language).strip(), name)
        self.assertIn("Mido", description("open_forest", "en"))
        self.assertIn("Mido", description("open_forest", "fr"))
        self.assertIn("Off and Pieces", description("shuffle_freestanding_items", "en"))
        self.assertIn("Off et Pieces", description("shuffle_freestanding_items", "fr"))

    def test_selected_values_and_language_reach_yaml_without_reinterpreting_game_rules(self):
        values = default_options()
        values.update(death_link=True, shops_always_open=True, starting_hearts=5, open_forest="open",
                      shuffle_shops="random", starting_items=["bow"], skip_cutscenes="story",
                      cosmetic_color_mode="random")
        for language in ("en", "fr"):
            rendered = yaml_content('Link "AP"', values, language)
            selected = parsed_values(rendered)
            expected = dict(values, shuffle_shops="random_deals", cosmetic_color_mode="random_colors")
            self.assertEqual(selected, expected)
            self.assertEqual(rendered.count("  death_link:"), 1)
            self.assertIn(description("shops_always_open", language).split(".")[0], rendered)
        self.assertIn("Génère une salle", yaml_content("Link", values, "fr"))
        self.assertEqual(default_options()["open_forest"], "closed")
        self.assertEqual(default_options()["skip_cutscenes"], "off")
        self.assertNotIn("shops_always_open", engine_settings(values))
        self.assertIn("shops_always_open", AP_ONLY)

    def test_inactive_children_reset_before_validation_but_leave_active_choices(self):
        values = default_options()
        values.update(shuffle_rewards="off", shuffle_scrubs_a=True, scrub_prices="fixed",
                      scrub_price_fixed=75, shuffle_dungeon_rewards="anywhere", merchant_prices="cheap",
                      shuffle_merchants="all", song_harp_colors=False)
        normalized = normalize_inactive(values)
        for name in ("shuffle_scrubs_a", "scrub_prices", "scrub_price_fixed", "shuffle_dungeon_rewards",
                     "merchant_prices", "shuffle_merchants", "song_harp_colors"):
            self.assertEqual(normalized[name], default_options()[name], name)
        self.assertIs(values["shuffle_scrubs_a"], True, "caller values must stay independent")
        values.update(shuffle_rewards="supported", plant_beans=True, shuffle_songs="anywhere")
        normalized = normalize_inactive(values)
        self.assertEqual(normalized["scrub_price_fixed"], 75)
        self.assertFalse(normalized["song_harp_colors"])


class SettingsWindowTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.editor = None

    def tearDown(self):
        if self.editor and not self.editor.closed:
            self.editor.close()
        self.root.destroy()

    def open(self, **kwargs):
        self.editor = SettingsWindow(self.root, **kwargs)
        self.root.update()
        return self.editor

    def set_choice(self, name, value):
        self.editor.variables[name].set(choice_label(name, value, self.editor.language))

    def test_container_colors_toggle_is_next_to_grass_and_exports_in_both_languages(self):
        for language, detail in (("fr", "pots volants"), ("en", "flying pots")):
            with self.subTest(language=language):
                result = []
                editor = self.open(language=language, on_apply=result.append)
                editor.show_advanced.set(True)
                names = editor.visible_names
                self.assertEqual(names[names.index("shuffle_grass") + 1], "container_colors")
                self.assertIn("turquoise", editor.titles["container_colors"].cget("text").lower())
                editor.search_var.set("container_colors")
                self.assertEqual(editor.visible_names, ["container_colors"])
                control = editor.controls["container_colors"]
                self.assertTrue(control.instate(["!disabled", "!selected"]))
                control.invoke()
                self.assertIn(detail, editor.rows["container_colors"][1].cget("text"))
                editor.apply()
                self.assertIs(result[0]["container_colors"], True)
                self.assertIs(parsed_values(yaml_content("Link", result[0], language))["container_colors"], True)

    def test_underwater_glow_is_enabled_by_default_and_can_be_disabled_in_both_languages(self):
        key = "underwater_item_glow"
        for language, title in (("fr", "Lueur des objets sous l'eau"), ("en", "Underwater item glow")):
            with self.subTest(language=language):
                result = []
                editor = self.open(language=language, on_apply=result.append)
                editor.show_advanced.set(True)
                names = editor.visible_names
                self.assertEqual(names[names.index("container_colors") + 1], key)
                self.assertEqual(editor.titles[key].cget("text"), title)
                control = editor.controls[key]
                self.assertTrue(control.instate(["!disabled", "selected"]))
                control.invoke()
                editor.apply()
                exported = parsed_values(yaml_content("Link", result[0], language))
                self.assertIs(exported[key], False)
                self.assertEqual(exported["shuffle_freestanding_items"], "off")

    def test_early_sword_follows_shuffle_and_exports_separate_item_choices(self):
        result = []
        editor = self.open(language="fr", on_apply=result.append)
        sword = editor.controls["early_kokiri_sword"]
        self.assertEqual(str(sword.cget("state")), "disabled")
        self.assertEqual(str(editor.controls["early_bottle"].cget("state")), "disabled")
        self.set_choice("shuffle_rewards", "supported")
        self.assertEqual(str(editor.controls["early_bottle"].cget("state")), "readonly")
        editor.variables["shuffle_kokiri_sword"].set(True)
        self.assertEqual(str(sword.cget("state")), "readonly")
        self.set_choice("early_kokiri_sword", "local")
        self.set_choice("early_hookshot", "global")
        editor.variables["hint_early_items"].set(True)
        self.set_choice("shuffle_chests", "dungeons")
        self.assertEqual(str(sword.cget("state")), "disabled")
        self.set_choice("shuffle_chests", "all")
        editor.apply()
        exported = parsed_values(yaml_content("Link", result[0], "fr"))
        self.assertTrue(exported["shuffle_kokiri_sword"])
        self.assertEqual(exported["early_kokiri_sword"], "local")
        self.assertEqual(exported["early_hookshot"], "global")
        self.assertTrue(exported["hint_early_items"])

    def test_actual_controls_apply_typed_values_and_disable_dependent_fields(self):
        result = []
        editor = self.open(language="fr", on_apply=result.append)
        self.assertEqual(set(editor.controls), {spec["id"] for spec in OPTION_SPECS})
        self.assertEqual(str(editor.controls["bridge_rewards"].cget("state")), "disabled")
        self.assertIn("Nécessite", editor.reasons["bridge_rewards"].cget("text"))
        self.set_choice("bridge", "dungeons")
        self.assertEqual(str(editor.controls["bridge_rewards"].cget("state")), "normal")
        editor.variables["bridge_rewards"].set("5")
        editor.variables["shops_always_open"].set(True)
        editor.variables["death_link"].set(True)
        self.set_choice("open_forest", "open")
        self.set_choice("skip_cutscenes", "story")
        self.set_choice("shuffle_rewards", "supported")
        editor.variables["shuffle_scrubs_a"].set(True)
        self.set_choice("scrub_prices", "fixed")
        editor.variables["scrub_price_fixed"].set("75")
        self.set_choice("shuffle_rewards", "off")
        self.assertEqual(str(editor.controls["scrub_price_fixed"].cget("state")), "disabled")
        editor.apply_button.invoke()
        self.assertTrue(editor.closed)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["bridge_rewards"], 5)
        self.assertIs(result[0]["death_link"], True)
        self.assertIs(result[0]["shops_always_open"], True)
        self.assertEqual(result[0]["scrub_prices"], "vanilla")
        self.assertEqual(parsed_values(yaml_content("Link", result[0], "fr")), result[0])

    def test_invalid_range_cannot_apply_and_cancel_does_not_modify_caller(self):
        original = default_options()
        result = []
        editor = self.open(values=original, on_apply=result.append)
        editor.variables["enemy_health"].set("101")
        with patch("ootrr_triforce.settings_window.messagebox.showerror") as error:
            editor.apply()
        error.assert_called_once()
        self.assertFalse(editor.closed)
        self.assertEqual(result, [])
        editor.close()
        self.assertEqual(original, default_options())

    def test_imported_settings_apply_unchanged_and_edit_one_choice_without_resetting_others(self):
        original = default_options()
        original.update(starting_items=["bow"], cosmetic_color_mode="custom",
                        cosmetic_colors={"kokiri": "#123456"}, bridge="dungeons", bridge_rewards=4,
                        enemy_health=200)
        for edit in (False, True):
            with self.subTest(edit=edit):
                result = []
                editor = self.open(values=original, preserve_unchanged=True, on_apply=result.append)
                editor.search_var.set("death_link")
                editor.show_advanced.set(True)
                editor.hide_inactive.set(False)
                if edit:
                    editor.variables["death_link"].set(True)
                editor.apply()
                self.assertEqual(editor.changed_keys, {"death_link"} if edit else set())
                self.assertEqual(result, [dict(original, death_link=edit)])
                self.assertEqual(original["cosmetic_colors"], {"kokiri": "#123456"})
                self.assertFalse(original["death_link"])

    def test_imported_parent_edit_resets_only_its_newly_inactive_dependencies(self):
        cases = (("dungeons", 4, "vanilla", 9), ("open", 0, "vanilla", 9),
                 ("dungeons", 4, "open", 0))
        for before, count, after, expected in cases:
            with self.subTest(before=before, after=after):
                original = default_options()
                original.update(bridge=before, bridge_rewards=count, enemy_health=200,
                                starting_items=["bow"])
                result = []
                editor = self.open(values=original, preserve_unchanged=True, on_apply=result.append)
                self.set_choice("bridge", after)
                editor.apply()
                self.assertTrue(editor.closed)
                self.assertEqual(editor.changed_keys, {"bridge", "bridge_rewards"})
                self.assertEqual(result, [dict(original, bridge=after, bridge_rewards=expected)])

    def test_opaque_imported_values_are_visible_without_showing_default_controls(self):
        opaque = {"bridge_rewards", "enemy_health", "starting_items", "cosmetic_colors"}
        for language in ("en", "fr"):
            with self.subTest(language=language):
                editor = self.open(language=language, preserve_unchanged=True,
                                   preserved_options=opaque | {"not_a_current_setting"})
                self.assertEqual(editor.preserved_options, opaque)
                self.assertTrue(opaque.issubset(editor.filtered_names), "imported values must survive inactive/advanced filters")
                for name in opaque:
                    self.assertTrue(editor.imported_fields[name].grid_info(), name)
                    self.assertFalse(editor.value_fields[name].grid_info(), name)
                    self.assertEqual(str(editor.controls[name].cget("state")), "disabled")
                    labels = [child.cget("text") for child in editor.imported_fields[name].winfo_children()]
                    self.assertIn("Valeur importée conservée" if language == "fr" else "Imported value kept", labels)
                    self.assertEqual(editor.replace_buttons[name].cget("text"), "Modifier" if language == "fr" else "Replace")
                editor.search_var.set("bridge_rewards")
                self.assertIn("bridge_rewards", editor.visible_names)
                self.assertIn("YAML", editor.rows["bridge_rewards"][1].cget("text"))
                self.assertNotIn("Selected value:", editor.rows["bridge_rewards"][1].cget("text"))
                editor._resized(type("Resize", (), {"width": 480})())
                self.assertEqual(editor.fields["bridge_rewards"].grid_info()["row"], 1)
                self.assertFalse(editor.value_fields["bridge_rewards"].grid_info())
                editor._resized(type("Resize", (), {"width": 900})())
                self.assertEqual(editor.fields["bridge_rewards"].grid_info()["row"], 0)
                self.assertFalse(editor.value_fields["bridge_rewards"].grid_info())
                editor.apply()
                self.assertEqual(editor.changed_keys, set())

    def test_replacing_an_opaque_value_is_an_explicit_change_even_at_the_default(self):
        result = []
        editor = self.open(preserve_unchanged=True, preserved_options=("shuffle_shops",), on_apply=result.append)
        editor.replace_buttons["shuffle_shops"].invoke()
        self.assertEqual(editor.preserved_options, set())
        self.assertFalse(editor.imported_fields["shuffle_shops"].grid_info())
        self.assertTrue(editor.value_fields["shuffle_shops"].grid_info())
        self.assertEqual(str(editor.controls["shuffle_shops"].cget("state")), "readonly")
        editor.apply()
        self.assertEqual(editor.changed_keys, {"shuffle_shops"})
        self.assertEqual(result, [default_options()])

    def test_replaced_imported_list_and_mapping_use_the_real_editors(self):
        original = default_options()
        original["cosmetic_color_mode"] = "custom"
        result = []
        editor = self.open(values=original, preserve_unchanged=True,
                           preserved_options=("starting_items", "cosmetic_colors"), on_apply=result.append)
        editor.replace_buttons["starting_items"].invoke()
        items = SPEC_BY_ID["starting_items"]["choices"]
        editor.controls["starting_items"].selection_set(items.index("bow"))
        editor.controls["starting_items"].event_generate("<<ListboxSelect>>")
        editor.replace_buttons["cosmetic_colors"].invoke()
        mapping = editor._edit_mapping("cosmetic_colors")
        mapping.key_var.set(mapping._text("Kokiri tunic", "Tunique Kokiri"))
        mapping.value_var.set("#123456")
        mapping.add()
        mapping.apply()
        editor.apply()
        self.assertEqual(editor.changed_keys, {"starting_items", "cosmetic_colors"})
        self.assertEqual(result[0]["starting_items"], ["bow"])
        self.assertEqual(result[0]["cosmetic_colors"], {"kokiri": "#123456"})
        self.assertEqual(original["cosmetic_colors"], {})

    def test_item_plando_hides_only_switch_weights_and_preserves_imported_rows(self):
        from ootrr_triforce.catalog import LOCATION_IDS
        retired = {"Jabu Jabus Belly Main Remake Crate 1", "Jabu Jabus Belly Before Boss Remake Crate 1",
                   "Fire Temple Flame Maze Remake Crate 1"}
        existing = "Jabu Jabus Belly Main Remake Crate 1"
        normal = "GC Boulder Maze Crate"
        for language, detail in (("fr", "cube"), ("en", "switch block")):
            with self.subTest(language=language):
                original = default_options()
                original["item_plando"] = {existing: "Bow"}
                result = []
                editor = self.open(values=original, language=language, preserve_unchanged=True, on_apply=result.append)
                mapping = editor._edit_mapping("item_plando")
                self.assertEqual(set(mapping.key_box.cget("values")), LOCATION_IDS.keys() - retired)
                self.assertTrue(mapping.tree.exists(existing))
                for name in retired:
                    mapping.key_var.set(name)
                    mapping.value_var.set("Bomb Bag")
                    mapping.add()
                    self.assertIn(detail, mapping.status.cget("text"))
                    self.assertEqual(mapping.values, {existing: "Bow"})
                mapping.key_var.set(normal)
                mapping.add()
                mapping.apply()
                removal = editor._edit_mapping("item_plando")
                removal.tree.selection_set(existing)
                removal.remove()
                self.assertEqual(removal.values, {normal: "Bomb Bag"})
                removal.close()
                editor.apply()
                plan = parsed_values(yaml_content("Link", result[0], language))["item_plando"]
                self.assertEqual(plan, {normal: "Bomb Bag", existing: "Bow"})
                self.assertEqual(original["item_plando"], {existing: "Bow"})

    def test_imported_reset_replaces_every_setting_and_cancel_never_applies(self):
        original = default_options()
        original.update(death_link=True, starting_items=["bow"])
        result = []
        editor = self.open(values=original, preserve_unchanged=True,
                           preserved_options=("shuffle_shops", "starting_items", "cosmetic_colors"),
                           on_apply=result.append)
        editor.reset_button.invoke()
        self.assertEqual(editor.preserved_options, set())
        self.assertTrue(all(not field.grid_info() for field in editor.imported_fields.values()))
        editor.apply()
        self.assertEqual(editor.changed_keys, set(SPEC_BY_ID))
        self.assertEqual(result, [default_options()])
        self.assertTrue(original["death_link"])
        result.clear()
        editor = self.open(values=original, preserve_unchanged=True, preserved_options=("shuffle_shops",),
                           on_apply=result.append)
        editor.replace_buttons["shuffle_shops"].invoke()
        editor.variables["death_link"].set(False)
        editor.close()
        self.assertEqual(result, [])
        self.assertEqual(editor.changed_keys, set())
        self.assertTrue(original["death_link"])

    def test_starting_equipment_multiple_selection_and_existing_dependencies(self):
        result = []
        editor = self.open(on_apply=result.append)
        items = SPEC_BY_ID["starting_items"]["choices"]
        editor.controls["starting_items"].selection_set(items.index("bombchus"))
        with patch("ootrr_triforce.settings_window.messagebox.showerror") as error:
            editor.apply()
        error.assert_called_once()
        self.assertFalse(result)
        editor.controls["starting_items"].selection_set(items.index("bomb_bag"))
        editor.apply()
        self.assertEqual(result[0]["starting_items"], ["bomb_bag", "bombchus"])

    def test_search_finds_both_languages_ids_and_inactive_advanced_options_without_changing_values(self):
        for language in ("en", "fr"):
            with self.subTest(language=language):
                editor = self.open(language=language)
                original = editor._read_values()
                self.assertNotIn("enemy_health", editor.filtered_names)
                for query, expected in (("gold skulltulas", "shuffle_skulltulas"),
                                        ("médaillons", "bridge"), ("enemy_health", "enemy_health"),
                                        ("bridge_rewards", "bridge_rewards")):
                    editor.search_var.set(query)
                    self.assertIn(expected, editor.visible_names)
                    self.assertIsNone(editor.current_group)
                    self.assertEqual(str(editor.advanced_button.cget("state")), "disabled")
                self.assertEqual(str(editor.controls["bridge_rewards"].cget("state")), "disabled")
                editor.search_var.set("zzzz_no_settings_match_zzzz")
                self.assertEqual(editor.visible_names, [])
                self.assertTrue(editor.empty.grid_info())
                editor._escape()
                self.assertFalse(editor.closed)
                self.assertEqual(editor.current_group, "Shuffle")
                self.assertEqual(editor._read_values(), original)
                editor.close()

    def test_filters_preserve_customized_and_inactive_choices_and_reactivation_restores_them(self):
        original = default_options()
        original["enemy_health"] = 200
        editor = self.open(values=original, language="fr")
        self.assertIn("1 choix personnalisés", editor.filter_note.cget("text"))
        editor.show_advanced.set(True)
        self.assertIn("enemy_health", editor.filtered_names)
        editor.show_advanced.set(False)
        self.assertEqual(editor.selected_values()["enemy_health"], 200)
        self.set_choice("shuffle_rewards", "supported")
        editor.variables["shuffle_scrubs_a"].set(True)
        self.set_choice("scrub_prices", "fixed")
        editor.variables["scrub_price_fixed"].set("75")
        self.set_choice("shuffle_rewards", "off")
        self.assertEqual(editor.variables["scrub_price_fixed"].get(), "75")
        self.assertEqual(editor.selected_values()["scrub_price_fixed"], default_options()["scrub_price_fixed"])
        self.assertNotIn("scrub_price_fixed", editor.filtered_names)
        editor.hide_inactive.set(False)
        self.assertEqual(editor.variables["scrub_price_fixed"].get(), "75")
        self.set_choice("shuffle_rewards", "supported")
        self.assertEqual(editor.selected_values()["scrub_price_fixed"], 75)
        self.assertEqual(str(editor.controls["scrub_price_fixed"].cget("state")), "normal")
        editor.close()
        self.assertEqual(original["enemy_health"], 200)
        self.assertEqual(original["scrub_price_fixed"], default_options()["scrub_price_fixed"])

    def test_empty_filtered_category_explains_how_to_reveal_options(self):
        editor = self.open(language="fr")
        editor._select_group(editor.group_ids.index("Economy"))
        self.assertEqual(editor.visible_names, [])
        self.assertTrue(editor.empty.grid_info())
        self.assertIn("options avancées", editor.empty.cget("text"))
        before = editor.selected_values()
        editor.show_advanced.set(True)
        self.assertTrue(editor.visible_names)
        self.assertFalse(editor.empty.grid_info())
        self.assertEqual(editor.selected_values(), before)

    def test_current_choice_explanation_and_summary_follow_the_actual_draft_in_both_languages(self):
        for language in ("en", "fr"):
            with self.subTest(language=language):
                editor = self.open(language=language)
                before = editor.rows["shuffle_skulltulas"][1].cget("text")
                self.set_choice("shuffle_skulltulas", "matched")
                current = editor.rows["shuffle_skulltulas"][1].cget("text")
                self.assertNotEqual(before, current)
                self.assertEqual(current, choice_description("shuffle_skulltulas", "matched", language))
                self.assertIn("100", current)
                self.assertEqual(editor.summary.cget("text"), "\n".join(selection_summary(editor._read_values(), language)))
                self.assertIn("DeathLink", "\n".join(selection_summary(dict(editor._read_values(), death_link=True), language)))
                editor.close()

    def test_invalid_hidden_active_number_is_revealed_and_inactive_invalid_draft_is_not_exported(self):
        applied = []
        editor = self.open(on_apply=applied.append)
        editor.variables["enemy_health"].set("101")
        with patch("ootrr_triforce.settings_window.messagebox.showerror") as error:
            editor.apply()
        error.assert_called_once()
        self.assertIn("enemy_health", editor.visible_names)
        self.assertTrue(editor.show_advanced.get())
        self.assertFalse(applied)
        editor.variables["enemy_health"].set("200")
        editor.variables["scrub_price_fixed"].set("unfinished number")
        self.assertEqual(editor.selected_values()["scrub_price_fixed"], default_options()["scrub_price_fixed"])
        self.assertEqual(editor.variables["scrub_price_fixed"].get(), "unfinished number")
        editor.variables["enemy_health"].set("101")
        with patch("ootrr_triforce.settings_window.messagebox.showerror"):
            editor.apply()
        self.assertIn("enemy_health", editor.visible_names, "an ignored draft must not steal focus from the actual error")
        editor.variables["enemy_health"].set("200")
        editor.apply()
        self.assertEqual(len(applied), 1)
        self.assertEqual(len(applied[0]), len(OPTION_SPECS))

    def test_combination_errors_reveal_the_named_fix_even_when_the_id_is_inside_the_message(self):
        editor = self.open(language="fr")
        items = SPEC_BY_ID["starting_items"]["choices"]
        editor.controls["starting_items"].selection_set(items.index("bombchus"))
        with patch("ootrr_triforce.settings_window.messagebox.showerror"):
            editor.apply()
        self.assertEqual(editor.current_group, SPEC_BY_ID["starting_items"]["group"])
        self.assertIn("starting_items", editor.visible_names)
        editor.controls["starting_items"].selection_clear(0, tk.END)
        self.set_choice("shuffle_rewards", "supported")
        self.set_choice("shuffle_merchants", "beans")
        with patch("ootrr_triforce.settings_window.messagebox.showerror"):
            editor.apply()
        self.assertEqual(editor.current_group, SPEC_BY_ID["plant_beans"]["group"])
        self.assertIn("plant_beans", editor.visible_names)
        self.assertFalse(editor.closed)

    def test_small_visible_window_keeps_summary_buttons_and_native_mousewheel_behavior(self):
        self.root.deiconify()
        self.root.geometry("1x1+0+0")
        self.root.update()
        with patch("ootrr_triforce.settings_window.window_size", return_value=(964, 500)):
            editor = self.open(language="en")
        editor.window.transient("")
        editor.window.deiconify()
        self.root.update()
        for widget in (editor.summary_toggle, editor.apply_button):
            self.assertTrue(widget.winfo_ismapped())
            self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(),
                                 editor.window.winfo_rooty() + editor.window.winfo_height())
        self.assertFalse(editor.summary.winfo_ismapped())
        self.assertGreater(editor.canvas.winfo_height(), 170)
        before = editor.selected_values()
        editor.summary_toggle.invoke()
        self.root.update()
        self.assertTrue(editor.summary.winfo_ismapped())
        self.assertEqual(editor.summary.cget("text"), "\n".join(selection_summary(editor._read_values(), "en")))
        editor.summary_toggle.invoke()
        self.root.update()
        self.assertFalse(editor.summary.winfo_ismapped())
        self.assertGreater(editor.canvas.winfo_height(), 170)
        self.assertEqual(editor.selected_values(), before)
        before = editor.selected_values()
        editor.canvas.yview_moveto(0)
        self.root.update()
        editor.controls["shuffle_chests"].event_generate("<MouseWheel>", delta=-120)
        self.root.update()
        self.assertGreater(editor.canvas.yview()[0], 0)
        self.assertEqual(editor.selected_values(), before, "wheel over a closed combo must scroll without editing it")
        editor._select_group(editor.group_ids.index("Starting inventory"))
        self.root.update()
        field = editor.controls["starting_items"]
        field.yview_moveto(0)
        canvas_position = editor.canvas.yview()
        field.event_generate("<MouseWheel>", delta=-120)
        self.root.update()
        self.assertGreater(field.yview()[0], 0)
        self.assertEqual(editor.canvas.yview(), canvas_position)
        self.assertEqual(editor.selected_values(), before)

    def test_responsive_cards_and_summary_keep_actions_accessible_in_both_layouts(self):
        self.root.deiconify()
        self.root.geometry("1x1+0+0")
        with patch("ootrr_triforce.settings_window.window_size", return_value=(1320, 880)):
            editor = self.open(language="fr")
        editor.window.transient("")
        editor.window.deiconify()
        # Windows runners have a smaller desktop than the wide layout. Verify
        # that the window manager's real limit selects the usable lower layout.
        editor.window.maxsize(1024, 700)
        editor.window.geometry("1320x880+0+0")
        self.root.update()
        self.assertLessEqual(editor.window.winfo_width(), 1024)
        self.assertLessEqual(editor.window.winfo_height(), 700)
        self.assertEqual(editor.summary_box.grid_info()["row"], 3)
        self.assertGreater(editor.canvas.winfo_height(), 100)
        self.assertLessEqual(editor.apply_button.winfo_rooty() + editor.apply_button.winfo_height(),
                             editor.window.winfo_rooty() + editor.window.winfo_height())
        before = editor.selected_values()
        # Exercise actual wide widgets even when the desktop cannot fit them.
        # A borderless test window can extend past the desktop without changing
        # the user's display resolution or mocking the layout's measurements.
        editor.window.overrideredirect(True)
        editor.window.maxsize(1600, 1200)
        editor.window.minsize(600, 440)
        editor.window.geometry("1320x880+0+0")
        self.root.update()
        self.assertEqual((editor.window.winfo_width(), editor.window.winfo_height()), (1320, 880))
        self.assertEqual(editor.summary_box.grid_info()["column"], 2)
        self.assertGreater(editor.canvas.winfo_height(), 200)
        for width, height in ((964, 500), (780, 620), (1306, 668)):
            with self.subTest(size=(width, height)):
                editor.window.geometry(f"{width}x{height}")
                self.root.update()
                if height < 650:
                    self.assertFalse(editor.summary.winfo_ismapped())
                    self.assertTrue(editor.summary_toggle.winfo_ismapped())
                    self.assertGreater(editor.canvas.winfo_height(), 170)
                else:
                    self.assertEqual(editor.summary_box.grid_info()["row"], 3)
                    self.assertGreater(editor.canvas.winfo_height(), 100)
                self.assertLessEqual(editor.apply_button.winfo_rooty() + editor.apply_button.winfo_height(),
                                     editor.window.winfo_rooty() + editor.window.winfo_height())
                for name in editor.visible_names:
                    field, row = editor.fields[name], editor.rows[name][0]
                    self.assertLessEqual(field.winfo_x() + field.winfo_width(), row.winfo_width())
                self.assertEqual(editor.selected_values(), before)

    def test_search_keyboard_and_focus_scroll_reveal_the_control_without_editing_values(self):
        self.root.deiconify()
        self.root.geometry("1x1+0+0")
        with patch("ootrr_triforce.settings_window.window_size", return_value=(964, 600)):
            editor = self.open()
        editor.window.transient("")
        editor.window.deiconify()
        editor.search_var.set("skulltulas")
        self.root.update()
        before = editor.selected_values()
        editor.search_entry.focus_force()
        editor.search_entry.event_generate("<Down>")
        self.root.update()
        self.assertEqual(editor.window.focus_get(), editor.controls["shuffle_skulltulas"])
        editor.search_var.set("")
        editor.show_advanced.set(True)
        editor.hide_inactive.set(False)
        editor._select_group(0)
        self.root.update()
        editor.canvas.yview_moveto(0)
        last = editor.visible_names[-1]
        editor.controls[last].focus_force()
        self.root.update()
        self.assertGreater(editor.canvas.yview()[0], 0)
        self.assertGreaterEqual(editor.rows[last][0].winfo_y(), editor.canvas.canvasy(0) - 1)
        self.assertEqual(editor.selected_values(), before)


if __name__ == "__main__":
    unittest.main()
