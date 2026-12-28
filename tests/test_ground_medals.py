"""Loose AP medals use a separate mesh without changing their pickup identity."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))
from oot_rando.formats import byml_codec as by
from oot_rando.formats.inspect_resources import sarc
from oot_rando.game.resource_allocations import add_resources, allocation
from oot_rando.patching import ap_item
from ootrr_triforce import ground_medals as medals


ACTOR = "Item_AP_0123456789ab"
PICKUP = "Obj_AP_0123456789ab_GH"
PARAM = f"Actor/{PICKUP}.engine__actor__ActorParam.bgyml"
INFO = f"Component/ModelInfo/{ACTOR}.engine__component__ModelInfo.bgyml"
POUCH = f"Component/PouchContentParam/{PICKUP}.game__component__PouchContentParam.bgyml"
PARENT = "Component/PouchContentParam/KeyItemDefault.game__component__PouchContentParam.bgyml"
RECORD = dict(actor=ACTOR, pickup=PICKUP, display_actor=ACTOR, metadata={"kind": "pickup"})


def encode(root):
    return by.dump(dict(endian="<", version=7, root=root))


def pack():
    return {PARAM: encode({"Components": {"ModelInfoRef": "?" + INFO, "PouchContentRef": "?" + POUCH}}),
            INFO: encode(ap_item.MODEL_INFO),
            POUCH: encode({"$parent": "?" + PARENT,
                           "PouchActor": f"Work/Actor/{ACTOR}.engine__actor__ActorParam.gyml"}),
            PARENT: encode({"GetDemoOffsetPos": {"X": 0.0, "Y": 0.20, "Z": 0.0}}),
            "Actor/Obj_Item_Base.engine__actor__ActorParam.bgyml": b"unchanged base"}


class GroundMedalTests(unittest.TestCase):
    def test_lifted_pickup_only_replaces_the_model_reference_and_its_private_member(self):
        files = pack()
        result = sarc(medals._pickup_pack(by.build_sarc(files), PICKUP, ACTOR))
        expected = by.load(files.pop(PARAM))
        expected["root"]["Components"]["ModelInfoRef"] = "?" + medals.MODEL_INFO_PATH
        self.assertEqual(by.load(result.pop(PARAM)), expected)
        self.assertEqual(by.load(result.pop(medals.MODEL_INFO_PATH))["root"],
                         dict(ap_item.MODEL_INFO, ModelProjectName="Item_Medal_Lift"))
        del files[INFO]
        self.assertEqual(result, files)

    def test_unknown_mesh_and_model_conflicts_are_rejected(self):
        with self.assertRaises(ValueError):
            medals._lift_model(b"FRES    unknown mesh")
        for path, content in ((INFO, encode(dict(ap_item.MODEL_INFO, ModelProjectName="Other"))),
                              (medals.MODEL_INFO_PATH, b"existing member"),
                              (PARAM, encode({"Components": {"ModelInfoRef": "?wrong"}}))):
            with self.subTest(path=path), self.assertRaises(ValueError):
                medals._pickup_pack(by.build_sarc({**pack(), path: content}), PICKUP, ACTOR)

    def test_local_rewards_and_hanging_skulls_need_no_files(self):
        records = [dict(RECORD, local_item="Bow", display_actor="Item_Range_Bow"),
                   dict(RECORD, metadata={"kind": "skull"}), dict(RECORD, metadata={"kind": "flow"})]
        self.assertEqual(medals.prepare_ground_medals(None, None, records), 0)
        for invalid in ([RECORD, RECORD], [dict(RECORD, display_actor="Other")]):
            with self.assertRaises(ValueError):
                medals.prepare_ground_medals(None, None, invalid)

    @unittest.skipUnless(os.environ.get("OOTRR_ROMFS") and os.environ.get("OOTRR_CODEC_RESOURCES"),
                         "requires native v1.1.1 resources")
    def test_rest_pose_rises_twenty_centimetres_without_changing_the_get_animation(self):
        from ootrr_triforce import app_runtime
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        from shop_geometry import PreparedMesh, worlds
        from shop_pose_animation import animation, pose_at
        game = Path(os.environ["OOTRR_ROMFS"])
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                app_runtime, "_resource_override", Path(os.environ["OOTRR_CODEC_RESOURCES"])):
            codec = medals.Codec((game / "Pack/ZsDic.pack.zs").read_bytes())
            mod = Path(tmp)

            def read(path):
                return codec.decode((game / path).read_bytes())

            def stage(path, raw, template):
                (mod / path).parent.mkdir(parents=True, exist_ok=True)
                (mod / path).write_bytes(codec.encode(raw, (game / template).read_bytes()))

            model, template = ap_item.build_model_files(read)[ap_item.NEW_MODEL_FILE]
            stage(ap_item.NEW_MODEL_FILE, model, template)
            held = (mod / ap_item.NEW_MODEL_FILE).read_bytes()
            path = f"Pack/Actor/{PICKUP}.pack.zs"
            stage(path, by.build_sarc(pack()), "Pack/Actor/Item_Medal_Fire.pack.zs")
            table = medals.TABLES["ActorInfo"]
            row = dict(ap_item.MODEL_INFO, __RowId=PICKUP, ActorName=ACTOR,
                       ModelAabbMin={"Y": -0.18}, ModelAabbMax={"Y": 0.18})
            stage(table, encode([row]), table)
            rest, _ = add_resources(read(medals.REST), {
                path: 65536, POUCH: 4096, ap_item.NEW_MODEL_FILE: len(model) + 8192})
            stage(medals.REST, rest, medals.REST)
            self.assertEqual(medals.prepare_ground_medals(game, mod, [RECORD]), 1)
            self.assertEqual((mod / ap_item.NEW_MODEL_FILE).read_bytes(), held)
            lifted = codec.decode((mod / medals.MODEL_FILE).read_bytes())
            updated = codec.decode((mod / medals.REST).read_bytes())
            self.assertGreaterEqual(allocation(updated, medals.MODEL_FILE), len(lifted))
            self.assertEqual(allocation(updated, POUCH), allocation(rest, POUCH))
            self.assertGreater(allocation(updated, medals.MODEL_INFO_PATH), 0)
            moved = by.load(codec.decode((mod / table).read_bytes()))["root"][0]
            self.assertEqual(moved["ModelProjectName"], medals.PROJECT)
            self.assertAlmostEqual(moved["ModelAabbMin"]["Y"], row["ModelAabbMin"]["Y"])
            self.assertAlmostEqual(moved["ModelAabbMax"]["Y"], row["ModelAabbMax"]["Y"] + 0.20)
            before, after = PreparedMesh(model), PreparedMesh(lifted)
            self.assertGreater(after.bounds()["min"][1], 0)
            for bound in ("min", "max"):
                for axis, delta in enumerate((0., 0.20, 0.)):
                    self.assertAlmostEqual(after.bounds()[bound][axis], before.bounds()[bound][axis] + delta)
            clip = animation(read("Model/Item_Common_Animation.anim.bfres.zs"), "Rotate_GetDemo")
            clip["tracks"] = {"Root": clip["tracks"]["Root"]}
            def at(mesh, frame):
                rest = {bone["name"]: bone for bone in mesh.bones}
                return worlds(mesh.bones, pose_at(clip, frame, rest))
            for step in range(2 * clip["length"] + 1):
                self.assertEqual(at(before, step / 2), at(after, step / 2))


if __name__ == "__main__":
    unittest.main()
