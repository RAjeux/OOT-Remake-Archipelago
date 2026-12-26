"""Validate the pack's stable identities, links and original image resources.

Actual Lua/UAT rendering is an opt-in test in tools/test_poptracker_pack.py.
"""
import json
import math
from pathlib import Path
import re
import sys
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
from ootrr_triforce.catalog import ITEM_IDS, LOCATION_IDS

PACK = ROOT / "tracker/poptracker"


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key: " + key)
        result[key] = value
    return result


def load(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)


def descendants(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from descendants(child)
    elif isinstance(value, list):
        for child in value:
            yield from descendants(child)


class PopTrackerPackTests(unittest.TestCase):
    def test_all_stable_items_and_checks_have_one_unique_object(self):
        items = load(PACK / "data/items.json")
        owned_codes = {}
        for number, item in enumerate(items):
            codes = set()
            for row in descendants(item):
                codes.update(str(row.get("codes", "")).split(","))
            for code in codes - {""}:
                self.assertNotIn(code, owned_codes, "An item code identifies two objects.")
                owned_codes[code] = number
        self.assertEqual({"ootrr_item_" + str(value) for value in ITEM_IDS.values()}, set(owned_codes))
        locations, full_paths, references, node_paths = {}, set(), [], set()

        def visit(nodes, parents=()):
            for node in nodes:
                path = parents + (node["name"],)
                self.assertNotIn(path, node_paths, "Duplicate location node would be renamed by PopTracker.")
                node_paths.add(path)
                for section in node.get("sections", []):
                    if "ref" in section:
                        references.append((section["ref"], path, node.get("map_locations", [])))
                        continue
                    full = "/".join(path + (section["name"],))
                    self.assertNotIn(full, full_paths)
                    full_paths.add(full)
                    self.assertEqual(section["item_count"], 1)
                    rules = section.get("access_rules", [])
                    self.assertEqual(len(rules), 1)
                    if rules == ["^$ootrr_well_local_access"]:
                        self.assertEqual(full, "Fond du Puits/Coffres/Coffre immergé près de la cage (local, hors AP)")
                        self.assertEqual(section.get("visibility_rules"), ["$ootrr_well_local_visible"])
                        continue
                    match = re.fullmatch(r"\^\$ootrr_access\|([0-9]+)", rules[0])
                    self.assertIsNotNone(match, full)
                    code = int(match.group(1))
                    self.assertNotIn(code, locations)
                    locations[code] = full
                    self.assertEqual(section.get("visibility_rules"), ["$ootrr_visible|" + str(code)])
                visit(node.get("children", []), path)

        visit(load(PACK / "data/locations.json"))
        self.assertEqual(set(LOCATION_IDS.values()), set(locations))
        pinned_sources = set()
        for reference, path, pins in references:
            self.assertIsInstance(reference, str, path)
            self.assertIn(reference, full_paths, "Unresolved map-section reference: " + reference)
            if any(pin["map"] != "hyrule" for pin in pins):
                pinned_sources.add(reference)
        missing_pins = full_paths - pinned_sources
        self.assertFalse(missing_pins,
                         f"{len(missing_pins)} checks lack a detailed geographic or explicit unsituated pin: "
                         + "; ".join(sorted(missing_pins)[:5]))

    def test_field_scrub_is_a_single_purchase_for_both_ages(self):
        name = "HF Deku Scrub Grotto"
        script = (PACK / "scripts/generated.lua").read_text(encoding="utf-8")
        # Match the generated location table, including its nested lists.
        rows = re.findall(r"\[%d\]=\{((?:[^{}]|\{[^{}]*\})*)\}" % LOCATION_IDS[name], script)
        self.assertEqual(len(rows), 1)
        self.assertIn(f'/Achats/{name}"', rows[0])
        self.assertIn('["purchase"]=true', rows[0])
        self.assertIn('["ages"]={"child","adult"}', rows[0])

    def test_map_pins_and_every_referenced_image_are_valid(self):
        documents = [load(path) for path in PACK.rglob("*.json")]
        images = set()
        for document in documents:
            for row in descendants(document):
                if isinstance(row.get("img"), str):
                    images.add(row["img"].split(":", 1)[0])
        dimensions = {}
        for image in images:
            path = (PACK / image).resolve()
            self.assertTrue(path.is_relative_to(PACK.resolve()), image)
            self.assertTrue(path.is_file(), image)
            with Image.open(path) as bitmap:
                dimensions[image] = bitmap.size
                bitmap.verify()
        maps = {}
        for row in load(PACK / "data/maps.json"):
            self.assertNotIn(row["name"], maps)
            maps[row["name"]] = dimensions[row["img"]]
        for row in descendants(load(PACK / "data/locations.json")):
            if row.get("map_locations"):
                self.assertTrue(row.get("sections"),
                                "Map markers need their own sections or refs; children do not count: "
                                + row.get("name", ""))
            for pin in row.get("map_locations", []):
                self.assertIn(pin["map"], maps)
                self.assertIs(type(pin["x"]), int, "PopTracker 0.36 replaces JSON float coordinates with zero.")
                self.assertIs(type(pin["y"]), int, "PopTracker 0.36 replaces JSON float coordinates with zero.")
                width, height = maps[pin["map"]]
                self.assertTrue(math.isfinite(pin["x"]) and math.isfinite(pin["y"]))
                self.assertTrue(0 <= pin["x"] < width and 0 <= pin["y"] < height, pin)

    def test_layout_and_script_links_resolve_without_ap_mutation_capabilities(self):
        manifest = load(PACK / "manifest.json")
        self.assertEqual(manifest["package_uid"], "ootrr_remake_ap")
        for variant in manifest["variants"].values():
            self.assertIn("uat", variant["flags"])
            self.assertFalse({"apmanual", "aphintgame"}.intersection(variant["flags"]))
        common = {}
        for filename in ("inventory.json", "regions.json"):
            for key, value in load(PACK / "layouts" / filename).items():
                self.assertNotIn(key, common)
                common[key] = value
        for filename in ("layouts.json", "compact.json"):
            specific = load(PACK / "layouts" / filename)
            self.assertFalse(common.keys() & specific.keys())
            layouts = common | specific
            self.assertIn("tracker_default", layouts)
            for row in descendants(layouts):
                if row.get("type") == "layout":
                    self.assertIn(row["key"], layouts)
        region_status_codes = set(re.findall(r"ootrr_region_status_[a-z0-9_]+", json.dumps(layouts)))
        self.assertEqual(len(region_status_codes), load(PACK / "data/catalogue.json")["regions"],
                         "Every region needs a status header explaining empty or filtered maps.")
        for path in (PACK / "scripts").glob("*.lua"):
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"Archipelago\s*:\s*(?:LocationChecks|LocationScouts|StatusUpdate)\s*\(")
            for referenced in re.findall(r'ScriptHost\s*:\s*LoadScript\("([^"\n]+)"\)', text):
                self.assertTrue((PACK / referenced).is_file(), referenced)
        self.assertTrue((PACK / "LICENSE").is_file())

    def test_progressive_items_have_distinct_readable_tier_art(self):
        for item in load(PACK / "data/items.json"):
            if item["type"] != "progressive":
                continue
            paths = [PACK / stage["img"] for stage in item["stages"]]
            self.assertEqual(len(paths), len(set(paths)))
            self.assertEqual(len(paths), len({path.read_bytes() for path in paths}), item["name"])
            for index, stage in enumerate(item["stages"], 1):
                self.assertIn(f"{index}/{len(paths)}", stage["name"])
                self.assertTrue((PACK / stage["img"]).is_file())

    def test_both_window_layouts_expose_filters_and_navigation_before_inventory(self):
        controls = {"age_auto", "child", "adult", "both", "shops", "completed", "reachable",
                    "follow", "home", "current", "reset", "help"}
        for filename in ("layouts.json", "compact.json"):
            layout = load(PACK / "layouts" / filename)["tracker_default"]
            sidebar = layout["content"][0]["content"]
            self.assertLessEqual(sidebar["max_width"], 302)
            order = sidebar["content"]
            control_index = next(i for i, row in enumerate(order) if row.get("header") == "FILTRES ET NAVIGATION")
            inventory_index = next(i for i, row in enumerate(order) if row.get("type") == "layout")
            self.assertLess(control_index, inventory_index)
            exposed = {code.removeprefix("ootrr_control_") for row in descendants(sidebar)
                       for line in row.get("rows", []) for code in line if code.startswith("ootrr_control_")}
            self.assertEqual(exposed, controls)
        for key in controls:
            for suffix in ("", "_on"):
                self.assertTrue((PACK / f"images/ui/{key}{suffix}.png").is_file())

    def test_fixed_status_rows_match_image_native_size_to_prevent_text_clipping(self):
        for filename, image in (("layouts.json", "status.png"), ("compact.json", "status_compact.png")):
            layout = load(PACK / "layouts" / filename)
            with Image.open(PACK / "images/ui" / image) as bitmap:
                expected = bitmap.size
            labels = [row for row in descendants(layout) if str(row.get("item", "")).startswith("ootrr_status_")]
            self.assertEqual(len(labels), 6)
            for label in labels:
                self.assertEqual(tuple(map(int, label["item_size"].split(","))), expected)
        with Image.open(PACK / "images/ui/region_status.png") as bitmap:
            expected = bitmap.size
        for row in descendants(load(PACK / "layouts/regions.json")):
            if str(row.get("item", "")).startswith("ootrr_region_status_"):
                self.assertEqual(tuple(map(int, row["item_size"].split(","))), expected)


if __name__ == "__main__":
    unittest.main()
