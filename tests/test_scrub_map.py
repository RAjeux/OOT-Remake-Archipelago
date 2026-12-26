"""Both age maps should lead to the same Hyrule Field sale above ground."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "client")]
import poptracker_map_data as maps


class ScrubMapTests(unittest.TestCase):
    sale = "HF Deku Scrub Grotto"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.game, self.cache = root / "game", root / "cache"
        self.docs = {
            maps.CAPTURE: {"MapCaptureParamArray": [{"CameraPos": {"X": 0, "Z": 0}, "Height": 100}]},
            maps.MENU: {"MapMenuParamArray": [{"LocationName": "HyruleField",
                                               "BancName": ["HyruleField_Child", "HyruleField_Adult"]}]},
            maps.PARAM: {},
        }
        for age, scrub, hole, x in (("Child", 10364468093017215295, 7531871516513968842, 10),
                                    ("Adult", 1888007325063123154, 14026572260168065670, 11)):
            self.docs[f"Banc/HyruleField/HyruleField_{age}_Static.bcett.byml.zs"] = {"Actors": [
                {"Gyaml": "Enemy_Scrub_Business", "Hash": scrub, "Translate": [-8, 90, 2]},
                {"Gyaml": "DestinationAnchor", "Hash": 21, "Name": "HidingHole_FieldEntranceGo",
                 "Translate": [-23, 100, -12]},
                {"Gyaml": "DestinationAnchor", "Hash": hole, "Name": "HidingHole_FieldEntranceGo",
                 "Translate": [x, 100, 4]},
            ]}
        for name in self.docs:
            path = self.game / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        for mocked in (patch.object(maps, "_codec", return_value=object()),
                       patch.object(maps, "_read", side_effect=lambda game, codec, path: self.docs[path])):
            mocked.start()
            self.addCleanup(mocked.stop)

    def pins(self):
        data = maps.extract(self.game, self.cache, native_art=False)
        return {p["age"]: p for p in data["locations"][self.sale]}

    def test_exact_entrance_for_each_age_and_one_sale(self):
        pins = self.pins()
        self.assertEqual(pins["child"]["pos"], [10, 100, 4])
        self.assertEqual(pins["adult"]["pos"], [11, 100, 4])
        for pin in pins.values():
            self.assertEqual(pin["provenance"], "grotto_entrance")
            self.assertFalse(pin["tray"])

    def test_unknown_entrance_keeps_verified_merchant_without_borrowing_another_hole(self):
        self.docs["Banc/HyruleField/HyruleField_Adult_Static.bcett.byml.zs"]["Actors"][-1]["Name"] = "Other"
        pins = self.pins()
        self.assertEqual(pins["child"]["provenance"], "grotto_entrance")
        self.assertEqual(pins["adult"]["provenance"], "target_anchor")
        self.assertEqual(pins["adult"]["pos"], [-8, 90, 2])

    def test_older_coordinate_cache_is_recomputed_once(self):
        expected = self.pins()
        path = self.cache / "map-data.json"
        old = json.loads(path.read_text(encoding="utf-8"))
        old["format"] = 1
        old["locations"][self.sale] = []
        path.write_text(json.dumps(old), encoding="utf-8")
        self.assertEqual(self.pins(), expected)
        with patch.object(maps, "_read", side_effect=AssertionError("cache was not reused")):
            self.assertEqual(self.pins(), expected)

    def test_additional_well_chest_and_catalogue_changes_reach_the_map(self):
        name = "Bottom of the Well Underwater Left Chest"
        banc = "Banc/BottomOfTheWell/BottomOfTheWell_Dynamic.bcett.byml.zs"
        (self.game / banc).parent.mkdir(parents=True)
        (self.game / banc).touch()
        self.docs[banc] = {"Actors": [
            {"Hash": 12988877782812797760, "Gyaml": "Obj_TBox_A_01", "Translate": [1, 2, 3]},
            {"Hash": 12988877782812797761, "Gyaml": "Obj_TBox_A_01", "Translate": [4, 5, 6]},
        ]}
        extra = self.game.parent / "additional_sources.json"
        extra.write_bytes(maps.ADDITIONAL_SOURCE.read_bytes())
        with patch.object(maps, "ADDITIONAL_SOURCE", extra):
            before = maps.extract(self.game, self.cache, native_art=False)
            self.assertEqual(before["locations"][name][0]["pos"], [1, 2, 3])
            self.assertEqual(before["locations"][name][0]["provenance"], "variant")
            extra.write_bytes(extra.read_bytes().replace(b"12988877782812797760", b"12988877782812797761"))
            after = maps.extract(self.game, self.cache, native_art=False)
            self.assertNotEqual(before["signature"], after["signature"])
            self.assertEqual(after["locations"][name][0]["pos"], [4, 5, 6])
