"""The underwater beacon follows only the AP pickup and its existing lifetime."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
from oot_rando.formats import byml_codec as by
from oot_rando.formats.inspect_resources import sarc
from oot_rando.game.resource_allocations import add_resources, allocation
from ootrr_triforce import app_runtime, network_rewards, player, water_glow as glow
from ootrr_triforce.network_catalog import SOURCES


def records(names):
    roster = {n: dict(item="Gem", player="Ami", local=False) for n in names}
    settings = dict(network_sources_schema=2, network_sources={n: SOURCES[n] for n in names})
    return network_rewards.source_records(roster, settings)


class WaterGlowTests(unittest.TestCase):
    def test_only_submerged_pickups_across_both_ages(self):
        chosen = [SOURCES[n] for n in glow.SUBMERGED]
        self.assertEqual(len(chosen), 61)
        self.assertEqual(sum(len(s["variants"]) for s in chosen), 83)
        self.assertTrue(all(s["kind"] == "pickup" for s in chosen))
        river = [s for s in chosen if s["name"].startswith("Zora River ")]
        self.assertEqual(len(river), 20)
        self.assertTrue(all(len(s["variants"]) == 2 for s in river))
        for name in ("LH Underwater Item", "ZF Bottom Freestanding PoH",
                     "Lake Hylia Child Remake Rupee 8", "LH Lab Remake Rupee 1"):
            self.assertIn(name, glow.SUBMERGED)
        dry = ["GV Waterfall Freestanding PoH", "ZR Near Domain Freestanding PoH",
               "LH Lab Adult Remake Rupee 1", "ZF Iceberg Freestanding PoH",
               "Deku Tree Before Boss Remake Heart 2", "Lake Hylia Remake Rupee 1"]
        with patch.object(Path, "read_bytes", side_effect=AssertionError("unexpected resource access")):
            self.assertEqual(glow.prepare_water_glow(".", ".", records(dry)), 0)
            self.assertEqual(glow.prepare_water_glow(".", ".", []), 0)

    def test_player_preference_ignores_stale_local_configuration(self):
        with ZipFile(ROOT / "tests/fixtures/neutre/salle-test.zip") as archive:
            data = json.loads(archive.read(next(n for n in archive.namelist() if n.endswith(".apootrr"))))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "player.apootrr"
            for value in (True, False, "true", 1, None):
                path.write_text(json.dumps(dict(data, underwater_item_glow=value)), encoding="utf-8")
                if type(value) is not bool:
                    with self.assertRaises(ValueError):
                        player.read_manifest(path)
                    continue
                cfg = dict(underwater_item_glow=not value, container_colors=not value)
                self.assertIs(player.preparation_settings(cfg, player.read_manifest(path))["underwater_item_glow"], value)

    def test_no_aliasing_dry_or_tampered_pickups(self):
        wet, dry = records(["LH Underwater Item", "ZF Iceberg Freestanding PoH"])
        for bad in ([wet, dict(dry, pickup=wet["pickup"])], [dict(wet, flag_name="Other")]):
            with self.assertRaises(ValueError):
                glow.prepare_water_glow(".", ".", bad)


@unittest.skipUnless(os.environ.get("OOTRR_ROMFS") and os.environ.get("OOTRR_CODEC_RESOURCES"),
                     "requires native v1.1.1 resources")
class NativeWaterGlowTests(unittest.TestCase):
    def test_only_the_submerged_pickup_gains_idle_effects(self):
        romfs = Path(os.environ["OOTRR_ROMFS"])
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                app_runtime, "_resource_override", Path(os.environ["OOTRR_CODEC_RESOURCES"])):
            mod = Path(tmp) / "Archipelago/romfs"
            codec = glow.Codec((romfs / "Pack/ZsDic.pack.zs").read_bytes())

            def put(path, raw, template=None):
                target = mod / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(codec.encode(raw, (romfs / (template or path)).read_bytes()))

            def read(path):
                return codec.decode((mod / path).read_bytes())

            selected = records(["LH Underwater Item", "ZF Iceberg Freestanding PoH"])
            wet, dry = [r["pickup"] for r in selected]
            table = glow.TABLES["ActorInfo"]
            original = {"AIInfoRef": "?ExistingAI", "ModelInfoRef": "?ExistingModel"}
            allocations, rows = {}, []
            for name in (wet, dry):
                actor = glow.ACTOR.format(name)
                path = glow.PACK.format(name)
                doc = dict(endian="<", version=7, root={"Components": original})
                put(path, by.build_sarc({actor: by.dump(doc)}), glow.PACK.format(glow.DONOR))
                rows.append(dict(__RowId=name, InstanceHeapSize=4096))
                allocations.update({path: 8192, actor: 2048})
            put(table, by.dump(dict(endian="<", version=7, root=rows)))
            native = codec.decode((romfs / glow.REST).read_bytes())
            put(glow.REST, add_resources(native, allocations)[0])
            before = read(glow.PACK.format(dry))
            self.assertEqual(glow.prepare_water_glow(romfs, mod, selected), 1)
            self.assertEqual(read(glow.PACK.format(dry)), before)
            pack = sarc(read(glow.PACK.format(wet)))
            param = glow.PARAM.format(glow.USER)
            self.assertEqual(by.load(pack[param])["root"], {"UserName": glow.USER})
            actor = by.load(pack[glow.ACTOR.format(wet)])["root"]
            self.assertEqual(actor["Components"], dict(original, XLinkRef=glow.XLINK, ELinkRef="?" + param))
            updated = by.load(read(table))["root"]
            self.assertEqual(updated[0]["ELinkUserName"], glow.USER)
            self.assertEqual(updated[1], rows[1])
            rest = read(glow.REST)
            for path in (glow.EFFECT.format(glow.USER), glow.LINKS, glow.PACK.format(wet)):
                self.assertGreaterEqual(allocation(rest, path), len(read(path)))
            self.assertGreaterEqual(allocation(rest, param), len(pack[param]))
            self.assertFalse((mod / glow.EFFECT.format(glow.DONOR)).exists())
            self.assertFalse((mod / "Banc").exists())


if __name__ == "__main__":
    unittest.main()
