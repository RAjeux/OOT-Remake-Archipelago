"""Room 17 remains solvable before and after either AP pickup."""
import copy
from itertools import product
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))
from oot_rando.formats import byml_codec as by
from oot_rando.game.resource_allocations import allocation
from ootrr_triforce import app_runtime, jabu_crates as puzzle
from ootrr_triforce.container_models import colored_actor
from ootrr_triforce.container_respawn import respawn_actor
from ootrr_triforce.mod_codec import Codec
from ootrr_triforce.network_catalog import SOURCES, flag_name, murmur3
from ootrr_triforce.network_containers import DATA, REST, _actor, _ensure_source_bools, container_records, presence_expression


def record(name):
    return dict(name=name, metadata=SOURCES[name], flag_name=flag_name(name),
                pickup="Obj_AP_TestMain_GS" if name == puzzle.MAIN else "Obj_AP_TestBefore_GS")


def place(doc, row, actor_name, legacy=False):
    actor = _actor(doc, int(row["metadata"]["variants"][0]["actor"]))
    actor["Gyaml"] = actor_name
    actor["Dynamic"]["Drop__DropActor"] = row["pickup"][:-2] + "GH" if legacy else row["pickup"]
    actor["Presence"] = dict(FlagName=row["flag_name"], IsNegation=True, IsCheckLazy=False)
    return actor


class JabuCrateTests(unittest.TestCase):
    def test_unrelated_records_need_no_game_and_forged_records_fail_closed(self):
        other = record(next(n for n, s in SOURCES.items() if s.get("native_kind") == "pot"))
        self.assertEqual(puzzle.prepare_jabu_crates("unused", "unused", [other]), 0)
        main = record(puzzle.MAIN)
        for rows in ([main, main], [dict(main, flag_name="fake")], [dict(main, pickup="Obj_Test")]):
            with self.assertRaises(ValueError):
                puzzle.prepare_jabu_crates("unused", "unused", rows)

    @staticmethod
    def fixture(row):
        actor_id = int(row["metadata"]["variants"][0]["actor"])
        native = {"root": {"Actors": [{"Hash": actor_id, "Gyaml": puzzle.CRATE,
                                        "Phive": {"Placement": {"ID": actor_id}},
                                        "Translate": list(puzzle.SITES[row["name"]][1]),
                                        "Dynamic": {"DefaultDungeonRoomIndex": 17}}]}}
        staged = copy.deepcopy(native)
        place(staged, row, colored_actor(puzzle.CRATE))
        return native, staged

    def test_each_stage_keeps_the_native_block_and_one_independent_pickup(self):
        for name, alias, legacy in product(puzzle.SITES, (puzzle.CRATE, respawn_actor(puzzle.CRATE),
                                                         colored_actor(puzzle.CRATE)), (True, False)):
            with self.subTest(name=name, alias=alias, legacy=legacy):
                row = record(name)
                original, doc = self.fixture(row)
                pickup = place(doc, row, alias, legacy)["Dynamic"]["Drop__DropActor"]
                self.assertTrue(puzzle._place(doc, original, row))
                self.assertFalse(puzzle._place(doc, original, row))
                block, item = doc["root"]["Actors"]
                self.assertEqual(block, original["root"]["Actors"][0])
                self.assertEqual(item["Gyaml"], pickup)
                self.assertEqual(item["Phive"]["Placement"]["ID"], item["Hash"])
                self.assertEqual(item["Dynamic"], {"DefaultDungeonRoomIndex": 17})
                gate = item["Presence"]
                self.assertFalse(gate["IsCheckLazy"])
                self.assertEqual(gate["IsNegation"], name == puzzle.MAIN)
                self.assertEqual(gate["FlagName"], row["flag_name"] if name == puzzle.MAIN else
                                 presence_expression(row["flag_name"], puzzle.SOLVED))

    def test_refuse_conflicts_and_duplicate_drops(self):
        row = record(puzzle.MAIN)
        for change in ({"Gyaml": "Obj_Pot_A_01"}, {"Presence": {}},
                       {"Dynamic": {"DefaultDungeonRoomIndex": 0}},
                       {"Dynamic": {"DefaultDungeonRoomIndex": 17, "Drop__DropActor": "Obj_AP_Unknown_GS"}}):
            original, doc = self.fixture(row)
            doc["root"]["Actors"][0].update(change)
            with self.assertRaises(ValueError):
                puzzle._place(doc, original, row)
        for extra in ({"Hash": puzzle.SITES[puzzle.MAIN][0]},
                      {"SRTHash": puzzle.SITES[puzzle.MAIN][0] >> 32},
                      {"Gyaml": row["pickup"]}, {"Dynamic": {"Drop__DropActor": row["pickup"]}}):
            original, doc = self.fixture(row)
            doc["root"]["Actors"].append(extra)
            with self.assertRaises(ValueError):
                puzzle._place(doc, original, row)


@unittest.skipUnless(os.environ.get("OOTRR_ROMFS") and os.environ.get("OOTRR_CODEC_RESOURCES"),
                     "requires native v1.1.1 resources")
class NativeJabuCrateTests(unittest.TestCase):
    def setUp(self):
        self.game = Path(os.environ["OOTRR_ROMFS"])
        override = patch.object(app_runtime, "_resource_override", Path(os.environ["OOTRR_CODEC_RESOURCES"]))
        override.start()
        self.addCleanup(override.stop)
        self.codec = Codec((self.game / "Pack/ZsDic.pack.zs").read_bytes())

    def stage(self, actor_name, rows, legacy=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        mod = Path(tmp.name) / "Archipelago/romfs"
        for path in (REST, puzzle.MAP):
            (mod / path).parent.mkdir(parents=True, exist_ok=True)
        (mod / REST).write_bytes((self.game / REST).read_bytes())
        frame = (self.game / puzzle.MAP).read_bytes()
        doc = by.load(self.codec.decode(frame))
        for row in rows:
            place(doc, row, actor_name, legacy)
        (mod / puzzle.MAP).write_bytes(self.codec.encode(by.dump(doc), frame))
        if any(row["name"] == puzzle.BEFORE for row in rows):
            (mod / DATA).parent.mkdir(parents=True, exist_ok=True)
            data = (self.game / DATA).read_bytes()
            prepared = _ensure_source_bools(self.codec.decode(data), container_records(rows))
            (mod / DATA).write_bytes(self.codec.encode(prepared, data))
        return mod, doc

    def test_real_native_map_and_switch_expression_preserve_the_puzzle_and_save_layout(self):
        rows = [record(puzzle.MAIN), record(puzzle.BEFORE)]
        mod, _ = self.stage(colored_actor(puzzle.CRATE), rows)
        def read(root, key):
            return self.codec.decode((root / key).read_bytes())
        original = by.load(read(self.game, puzzle.MAP))
        baseline = by.load(read(mod, DATA))
        self.assertEqual(puzzle.prepare_jabu_crates(self.game, mod, rows), 2)
        staged = by.load(read(mod, puzzle.MAP))
        items = staged["root"]["Actors"][-2:]
        del staged["root"]["Actors"][-2:]
        self.assertEqual(staged, original)
        self.assertFalse((mod / "Logic").exists())
        self.assertNotEqual(items[0]["SRTHash"], items[1]["SRTHash"])
        data = by.load(read(mod, DATA))
        gate = data["root"]["Data"]["BoolExp"].pop()
        self.assertEqual(data, baseline)
        self.assertEqual(gate["Hash"], murmur3(items[1]["Presence"]["FlagName"]))
        self.assertEqual(gate["SaveFileIndex"], -1)
        self.assertEqual(gate["Values"], [[0, murmur3(rows[1]["flag_name"])], [5],
                                          [0, murmur3("Insidejabujabu_Room1_Cleared")], [3]])
        rest = read(mod, REST)
        for path in (puzzle.MAP, DATA):
            self.assertGreaterEqual(allocation(rest, path), len(read(mod, path)))
        before = {p: p.read_bytes() for p in mod.rglob("*") if p.is_file()}
        self.assertEqual(puzzle.prepare_jabu_crates(self.game, mod, rows), 0)
        self.assertEqual(before, {p: p.read_bytes() for p in mod.rglob("*") if p.is_file()})

    def test_south_only_needs_no_gate_and_does_not_change_switch_block(self):
        rows = [record(puzzle.MAIN)]
        mod, _ = self.stage(respawn_actor(puzzle.CRATE), rows, legacy=True)
        self.assertEqual(puzzle.prepare_jabu_crates(self.game, mod, rows), 1)
        staged = by.load(self.codec.decode((mod / puzzle.MAP).read_bytes()))
        self.assertTrue(staged["root"]["Actors"].pop()["Gyaml"].endswith("_GH"))
        self.assertEqual(staged, by.load(self.codec.decode((self.game / puzzle.MAP).read_bytes())))
        self.assertFalse((mod / DATA).exists())

    def test_missing_gate_aborts_before_modification(self):
        rows = [record(puzzle.BEFORE)]
        mod, _ = self.stage(puzzle.CRATE, rows)
        before = {p: p.read_bytes() for p in mod.rglob("*") if p.is_file()}
        with patch.dict(puzzle.SOLVED, {"FlagName": "UnknownFlag"}), self.assertRaises(ValueError):
            puzzle.prepare_jabu_crates(self.game, mod, rows)
        self.assertEqual(before, {p: p.read_bytes() for p in mod.rglob("*") if p.is_file()})


if __name__ == "__main__":
    unittest.main()
