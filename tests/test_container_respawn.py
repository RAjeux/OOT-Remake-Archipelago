"""AP holders can reappear until their own pickup flag hides every variant."""
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))
from oot_rando.formats import byml_codec as by
from oot_rando.formats.inspect_resources import sarc
from oot_rando.game.item_forms import _pack_path, resolve_components
from oot_rando.game.resource_allocations import allocation
from ootrr_triforce import app_runtime, container_respawn as respawn
from ootrr_triforce.mod_codec import Codec
from ootrr_triforce.network_catalog import SOURCES, flag_name, murmur3
from ootrr_triforce.network_containers import CLASSES, DATA, REST
from ootrr_triforce.presentation_models import TABLES


NATIVE = {"Obj_Pot_A_02", "Obj_Pot_A_05", "Obj_Pot_A_07", "Obj_Pot_A_08", "Obj_Plant_Grass_A_01"}
ORIGINALS = set.union(*CLASSES.values())


def fixtures():
    """One real source identity per supported class, including multi-map layouts."""
    records, maps = [], {}
    for kind, classes in CLASSES.items():
        sources = (row for row in SOURCES.values() if row["kind"] == "container" and row["native_kind"] == kind)
        for original, row in zip(sorted(classes), sources):
            name, number = row["name"], len(records) + 1
            flag = flag_name(name)
            pickup = f"Obj_AP_{number:012x}_GS"
            records.append(dict(name=name, actor=f"Item_AP_{number:012x}", pickup=pickup, metadata=row,
                                flag_name=flag, flag_hash=murmur3(flag), network_source=1))
            for variant in row["variants"]:
                actors = maps.setdefault(variant["file"], [])
                actors.append({"Hash": by.U64(int(variant["actor"])), "Gyaml": original,
                               "Dynamic": {"Drop__DropActor": pickup, "NativeParameter": 7},
                               "Presence": {"FlagName": flag, "IsCheckLazy": False, "IsNegation": True}})
    for actors in maps.values():
        actors.append({"Hash": by.U64(1), "Gyaml": actors[0]["Gyaml"], "Dynamic": {"NativeParameter": 5}})
    return records, maps


class ContainerRespawnTests(unittest.TestCase):
    def test_only_five_classes_use_existing_respawn_actors(self):
        self.assertEqual(len(ORIGINALS), 16)
        for original in ORIGINALS:
            with self.subTest(original=original):
                suffix = "_Respawn" if original in NATIVE else "_APRespawn"
                self.assertEqual(respawn.respawn_actor(original), original + suffix)

    def test_no_io_for_other_rewards_or_untrusted_container_identities(self):
        valid = fixtures()[0][0]
        with patch.object(Path, "read_bytes", side_effect=AssertionError("unexpected resource access")):
            for records in ([], [{"metadata": {"kind": "pickup"}}], [{"metadata": {"kind": "skull"}}]):
                self.assertEqual(respawn.prepare_respawn("missing", "missing", records), 0)
            for records in ([valid, valid], [dict(valid, flag_name="Other")],
                            [dict(valid, pickup=valid["pickup"][:-2] + "GH")]):
                with self.assertRaises(ValueError):
                    respawn.prepare_respawn("missing", "missing", records)

    def test_only_the_expected_holder_and_inverted_pickup_flag_are_accepted(self):
        records, maps = fixtures()
        record = records[0]
        actor = maps[record["metadata"]["variants"][0]["file"]][0]
        original = actor["Gyaml"]
        for name in (original, respawn.respawn_actor(original)):
            self.assertEqual(respawn._placement(dict(actor, Gyaml=name), record), original)
        for changed in (dict(actor, Gyaml="Obj_LiftRock_A_01"), dict(actor, Dynamic={}),
                        dict(actor, Presence={}), dict(actor, Presence=dict(actor["Presence"], IsCheckLazy=True))):
            with self.assertRaises(ValueError):
                respawn._placement(changed, record)


@unittest.skipUnless(os.environ.get("OOTRR_ROMFS") and os.environ.get("OOTRR_CODEC_RESOURCES"),
                     "requires native v1.1.1 resources")
class NativeContainerRespawnTests(unittest.TestCase):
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
            self.write_map(path, actors)

    def write_map(self, path, actors):
        raw = by.dump(dict(endian="<", version=7, root={"Actors": actors, "OtherBancData": [1, 2, 3]}))
        (self.mod / path).parent.mkdir(parents=True, exist_ok=True)
        (self.mod / path).write_bytes(self.codec.encode(raw, (self.game / path).read_bytes()))

    def read(self, path):
        source = self.mod / path
        return self.codec.decode((source if source.is_file() else self.game / path).read_bytes())

    def snapshot(self):
        return {p.relative_to(self.mod): p.read_bytes() for p in self.mod.rglob("*") if p.is_file()}

    def test_only_target_classes_change_and_repeating_preserves_the_bundle(self):
        template = "Pack/Actor/Obj_Pot_A_01.pack.zs"
        pack = sarc(self.read(template))
        pack["Component/Fixture/SeedDrop.bgyml"] = by.dump(dict(endian="<", version=7, root={"Keep": True}))
        (self.mod / template).parent.mkdir(parents=True, exist_ok=True)
        frame = self.codec.encode(by.build_sarc(pack), (self.game / template).read_bytes())
        (self.mod / template).write_bytes(frame)
        expected = copy.deepcopy(self.maps)
        originals, total = set(), 0
        for actors in expected.values():
            for actor in actors[:-1]:
                originals.add(actor["Gyaml"])
                actor["Gyaml"] = respawn.respawn_actor(actor["Gyaml"])
                total += 1
        self.assertEqual(originals, ORIGINALS)
        self.assertGreater(total, len(self.records))
        self.assertEqual(respawn.prepare_respawn(self.game, self.mod, self.records), total)
        for path, actors in expected.items():
            self.assertEqual(by.load(self.read(path))["root"], {"Actors": actors, "OtherBancData": [1, 2, 3]})
        self.assertEqual((self.mod / DATA).read_bytes(), (self.game / DATA).read_bytes())
        self.assertEqual((self.mod / template).read_bytes(), frame)
        info, game = ({row["__RowId"]: row for row in by.load(self.read(TABLES[name]))["root"]}
                      for name in ("ActorInfo", "GameActorInfo"))
        rest = self.read(REST)
        for original in sorted(originals):
            with self.subTest(original=original):
                alias = respawn.respawn_actor(original)
                self.assertTrue(game[original]["IsRespawn"])
                self.assertNotIn("IsRespawn", game[alias])
                self.assertEqual(info[alias].get("FmdbName"), info[original].get("FmdbName"))
                path = f"Pack/Actor/{alias}.pack.zs"
                self.assertEqual((self.mod / path).exists(), original not in NATIVE)
                pack = sarc(self.read(path))
                if original not in NATIVE:
                    before = sarc(self.read(f"Pack/Actor/{original}.pack.zs"))
                    self.assertEqual({name: pack[name] for name in before}, before)
                    leaf = f"Actor/{alias}.engine__actor__ActorParam.bgyml"
                    self.assertGreaterEqual(allocation(rest, leaf), len(pack[leaf]))
                components = resolve_components(pack, alias, by)
                self.assertIn("/AlwaysRespawn.", components["ActorGameDataSetting"])
                death = by.load(pack[_pack_path(components["DeathRef"])])["root"]
                self.assertIn("/Default_AlwaysRespawn_", death["DeathProcedures"])
                self.assertGreater(allocation(rest, path), 0)
        before = self.snapshot()
        self.assertEqual(respawn.prepare_respawn(self.game, self.mod, self.records), 0)
        self.assertEqual(self.snapshot(), before)

    def test_wrong_visibility_drop_or_class_rejects_the_whole_stage(self):
        path, actors = list(self.maps.items())[-1]
        for change in ({"Presence": dict(actors[0]["Presence"], IsNegation=False)},
                       {"Presence": dict(actors[0]["Presence"], FlagName="Other")},
                       {"Dynamic": {"Drop__DropActor": "Obj_AP_ffffffffffff_GS"}}, {"Gyaml": "Obj_TBox_Field_Wood"}):
            with self.subTest(change=change):
                self.write_map(path, [dict(actors[0], **change), *actors[1:]])
                before = self.snapshot()
                with self.assertRaises(ValueError):
                    respawn.prepare_respawn(self.game, self.mod, self.records)
                self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
