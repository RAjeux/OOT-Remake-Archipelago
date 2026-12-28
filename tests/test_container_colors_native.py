"""Verify the complete tint pass against native packs, models and textures."""
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))
from oot_rando.formats import byml_codec as by
from oot_rando.formats.inspect_resources import sarc
from oot_rando.game.item_forms import _pack_path, resolve_components
from oot_rando.game.resource_allocations import allocation
from oot_rando.patching.ap_item import bntx_info
from ootrr_triforce import app_runtime, container_colors, container_respawn as respawn
from ootrr_triforce.container_models import colored_actor
from ootrr_triforce.mod_codec import Codec
from ootrr_triforce.network_containers import CLASSES, DATA, REST
from ootrr_triforce.presentation_models import TABLES
from test_container_respawn import fixtures


@unittest.skipUnless(os.environ.get("OOTRR_ROMFS") and os.environ.get("OOTRR_CODEC_RESOURCES"),
                     "requires native v1.1.1 resources")
class NativeContainerColorTests(unittest.TestCase):
    def setUp(self):
        self.game = Path(os.environ["OOTRR_ROMFS"])
        override = patch.object(app_runtime, "_resource_override", Path(os.environ["OOTRR_CODEC_RESOURCES"]))
        override.start()
        self.addCleanup(override.stop)
        self.codec = Codec((self.game / "Pack/ZsDic.pack.zs").read_bytes())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.mod = Path(tmp.name) / "Archipelago/romfs"
        self.records, self.maps = fixtures()
        for path in (REST, DATA):
            (self.mod / path).parent.mkdir(parents=True, exist_ok=True)
            (self.mod / path).write_bytes((self.game / path).read_bytes())
        for path, actors in self.maps.items():
            raw = by.dump(dict(endian="<", version=7, root={"Actors": actors, "OtherBancData": [1, 2, 3]}))
            (self.mod / path).parent.mkdir(parents=True, exist_ok=True)
            (self.mod / path).write_bytes(self.codec.encode(raw, (self.game / path).read_bytes()))
        respawn.prepare_respawn(self.game, self.mod, self.records)

    def read(self, path):
        source = self.mod / path
        return self.codec.decode((source if source.is_file() else self.game / path).read_bytes())

    def tables(self):
        return [{row["__RowId"]: row for row in by.load(self.read(TABLES[key]))["root"]}
                for key in ("ActorInfo", "GameActorInfo")]

    def check_texture(self, old, new):
        source, target = f"Tex/{old}.bntx.zs", f"Tex/{new}.bntx.zs"
        self.assertFalse((self.mod / source).exists())
        native, tinted = self.read(source), self.read(target)
        header = bntx_info(native)
        self.assertEqual(header, bntx_info(tinted))
        start, end = header["start"], header["start"] + header["size"]
        self.assertEqual(tinted[:start], native[:start].replace(old.encode(), new.encode()))
        self.assertEqual(tinted[end:], native[end:])
        self.assertTrue(tinted[start:end] != native[start:end], old)
        self.assertGreaterEqual(allocation(self.rest, target), len(tinted))

    def check_actor(self, original, row):
        parent, alias = respawn.respawn_actor(original), colored_actor(original)
        template = sarc(self.read(respawn.PACK.format(parent)))
        path = respawn.PACK.format(alias)
        raw = self.read(path)
        self.assertGreaterEqual(allocation(self.rest, path), len(raw))
        pack = sarc(raw)
        self.assertTrue(all(pack[k] == v for k, v in template.items()))
        before = resolve_components(template, parent, by)
        after = resolve_components(pack, alias, by)
        self.assertEqual(after, dict(before, ModelInfoRef=after["ModelInfoRef"]))
        source = _pack_path(after["ModelInfoRef"])
        self.assertEqual(set(pack) - set(template), {source, respawn.ACTOR.format(alias)})
        for member in (source, respawn.ACTOR.format(alias)):
            self.assertGreaterEqual(allocation(self.rest, member), len(pack[member]))
        model = by.load(pack[source])["root"]
        self.assertEqual(model["ModelProjectName"], row["ModelProjectName"])
        self.assertEqual(model["FmdbName"], row["FmdbName"])
        if original in CLASSES["flying_pot"]:
            self.assertNotIn("$parent", model)
            self.assertNotIn("ModelVariationAnims", model)
            self.assertIn({"ModelProjectName": "Enemy_FlyingPot_Animation"}, row["AnimationResources"])

    def test_previous_launcher_fixed_drop_keeps_its_original_actor_and_save_policy(self):
        record = next(r for r in self.records if r["metadata"]["native_kind"] == "pot")
        pickup = record["pickup"][:-2] + "GH"
        original = "Obj_Pot_A_01"
        for variant in record["metadata"]["variants"]:
            path = variant["file"]
            frame = (self.mod / path).read_bytes()
            doc = by.load(self.codec.decode(frame))
            actor = respawn._actor(doc, int(variant["actor"]))
            actor["Gyaml"] = original
            actor["Dynamic"]["Drop__DropActor"] = pickup
            (self.mod / path).write_bytes(self.codec.encode(by.dump(doc), frame))
        total = container_colors.prepare_colors(self.game, self.mod, [record])
        self.assertEqual(total, len(record["metadata"]["variants"]))
        alias = colored_actor(original)
        pack = sarc(self.read(respawn.PACK.format(alias)))
        self.assertEqual(by.load(pack[respawn.ACTOR.format(alias)])["root"]["$parent"],
                         f"Work/Actor/{original}.engine__actor__ActorParam.gyml")
        game = self.tables()[1]
        self.assertEqual(game[alias], dict(game[original], __RowId=alias))
        for variant in record["metadata"]["variants"]:
            actor = respawn._actor(by.load(self.read(variant["file"])), int(variant["actor"]))
            self.assertEqual(actor["Gyaml"], alias)
            self.assertEqual(actor["Dynamic"]["Drop__DropActor"], pickup)

    def test_only_ap_holders_use_the_private_models_and_repainted_textures(self):
        old_info, old_game = self.tables()
        packs = self.mod / "Pack/Actor"
        original_packs = {path: path.read_bytes() for path in packs.glob("*.pack.zs")}
        originals, total = set(), 0
        for actors in self.maps.values():
            # The last actor is an ordinary, unshuffled copy of the first.
            for actor in actors[:-1]:
                original = actor["Gyaml"]
                if original in CLASSES["beehive"]:
                    actor["Gyaml"] = respawn.respawn_actor(original)
                else:
                    originals.add(original)
                    actor["Gyaml"] = colored_actor(original)
                    total += 1
        self.assertEqual(len(originals), 15)
        self.assertEqual(container_colors.prepare_colors(self.game, self.mod, self.records), total)
        self.assertTrue(all(path.read_bytes() == data for path, data in original_packs.items()))
        self.assertEqual(set(packs.glob("*.pack.zs")) - set(original_packs),
                         {self.mod / respawn.PACK.format(colored_actor(n)) for n in originals})
        self.rest = self.read(REST)
        self.assertTrue((self.mod / DATA).read_bytes() == (self.game / DATA).read_bytes())
        for path, actors in self.maps.items():
            self.assertEqual(by.load(self.read(path))["root"], {"Actors": actors, "OtherBancData": [1, 2, 3]})

        info, game = self.tables()
        for old, new in ((old_info, info), (old_game, game)):
            self.assertEqual(set(new) - set(old), {colored_actor(n) for n in originals})
            self.assertTrue(all(new[key] == row for key, row in old.items()))
        models, textures = set(), set()
        for original in sorted(originals):
            with self.subTest(original=original):
                parent, alias = respawn.respawn_actor(original), colored_actor(original)
                row = info[alias]
                self.assertEqual(row["FmdbName"], info[parent]["FmdbName"])
                self.assertNotIn("IsRespawn", game[alias])
                self.assertNotIn("ModelVariationAnims", game[alias])
                self.assertNotIn("ModelVariationFmabFrame", row)
                self.assertNotIn("ModelVariationFmabName", row)
                self.check_actor(original, row)
                source = "Model/{ModelProjectName}.{FmdbName}.bfres.zs".format(**info[parent])
                target = "Model/{ModelProjectName}.{FmdbName}.bfres.zs".format(**row)
                self.assertFalse((self.mod / source).exists())
                self.assertNotEqual(source, target)
                models.add(target)
                expected = self.read(source)
                albedos = re.findall(rb"([A-Za-z0-9_]+_Alb)\x00", expected)
                self.assertEqual(len(albedos), 2 if original in CLASSES["grass"] else 1)
                for old in albedos:
                    new = b"AP" + old[2:]
                    expected = expected.replace(old, new)
                    if old not in textures:
                        self.check_texture(old.decode(), new.decode())
                        textures.add(old)
                self.assertTrue(self.read(target) == expected)
                self.assertGreaterEqual(allocation(self.rest, target), len(expected))
        self.assertEqual((len(models), len(textures)), (13, 13))
        self.assertEqual(len(list((self.mod / "Tex").glob("*.bntx.zs"))), 13)


if __name__ == "__main__":
    unittest.main()
