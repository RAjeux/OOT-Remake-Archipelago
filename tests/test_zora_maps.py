"""Verify that discovery follows actual area entry, without editing a save."""
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))
from oot_rando.formats import byml_codec as by
from ootrr_triforce import app_runtime, zora_maps as maps
from ootrr_triforce.mod_codec import Codec


class MapDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.areas = [{"__RowId": f"Work/Location/{name}.game__location__Location.gyml",
                       "IsShowLocationUIFirstTimeInDemo": True, "Category": by.U32(23)}
                      for name in ("ZoraDomain", "ZoraFountain", "InsideJabuJabuBelly")]

    def raw(self):
        return by.dump({"root": self.areas, "version": 7, "endian": "<"})

    def test_only_the_two_cinematic_gates_change(self):
        original = self.raw()
        patched = maps.patch_locations(original)
        self.assertEqual(len(original), len(patched))
        self.assertEqual(sum(a != b for a, b in zip(original, patched)), 2)
        self.assertEqual(maps.patch_locations(patched), patched)
        for i in (0, 2):
            self.areas[i]["IsShowLocationUIFirstTimeInDemo"] = False
        self.assertEqual(by.load(patched)["root"], self.areas)

    def test_refuse_an_unknown_layout(self):
        self.areas.append(self.areas[0].copy())
        with self.assertRaises(ValueError):
            maps.patch_locations(self.raw())
        self.areas.pop()
        self.areas[0][maps.INTRO_ONLY] = 1
        with self.assertRaises(ValueError):
            maps.patch_locations(self.raw())
        self.areas.pop()
        with self.assertRaises(ValueError):
            maps.patch_locations(self.raw())

    @unittest.skipUnless(os.environ.get("OOTRR_ROMFS") and os.environ.get("OOTRR_CODEC_RESOURCES"),
                         "requires native v1.1.1 resources")
    def test_staged_location_table_and_cache(self):
        game = Path(os.environ["OOTRR_ROMFS"])
        frame = (game / maps.LOCATION_TABLE).read_bytes()
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                app_runtime, "_resource_override", Path(os.environ["OOTRR_CODEC_RESOURCES"])):
            codec = Codec((game / "Pack/ZsDic.pack.zs").read_bytes())
            mod = Path(tmp) / "Archipelago/romfs"
            maps.prepare_zora_maps(game, mod)
            original = codec.decode(frame)
            actual = codec.decode((mod / maps.LOCATION_TABLE).read_bytes())
            self.assertEqual(len(actual), len(original))
            self.assertEqual(sum(a != b for a, b in zip(original, actual)), 2)
            with patch.object(maps, "atomic") as write:
                maps.prepare_zora_maps(game, mod)
                write.assert_not_called()
            self.assertEqual((game / maps.LOCATION_TABLE).read_bytes(), frame)


if __name__ == "__main__":
    unittest.main()
