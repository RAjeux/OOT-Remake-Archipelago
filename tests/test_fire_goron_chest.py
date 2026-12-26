"""A removed cell NPC must not leave the boss-key chest permanently locked."""
import copy
import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"client"))
from ootrr_triforce import fire_goron_chest as repair


def document():
    nodes = [{"Node Index": i, "Name": "Query", "Parameters": {}, "Plugs": {}} for i in range(5)]
    nodes[0] = dict(Name="ActorLogicTreasureBox", **{"Node Index": 0,
        "Properties": {"String": [{"Name": "InstanceName", "Default Value": repair.INSTANCE, "Flags": []}]},
        "Parameters": {"Inputs": {"Bool": [
            {"Name": "isRepeatContents", "Default Value": False, "Node Index": -1, "Output Index": 0, "Flags": ["Uses Default"]},
            {"Name": "Unlock", "Default Value": True, "Node Index": 4, "Output Index": 1, "Flags": []}]}},
        "Queries": [4], "Plugs": {"Generic": [{"Node Index": 4, "Name": "Unlock"}]}})
    return dict(Version=1032, Filename=Path(repair.CHEST).stem, Category="Logic", Nodes=nodes)


class FireCellTests(unittest.TestCase):
    def test_removed_goron_no_longer_controls_unlock_and_other_inputs_stay_intact(self):
        original = document()
        before = copy.deepcopy(original)
        updated, changed = repair.patch_document(original)
        self.assertTrue(changed)
        self.assertEqual(original, before)
        unlock = updated["Nodes"][0]["Parameters"]["Inputs"]["Bool"][1]
        self.assertEqual(unlock, repair.CONSTANT)
        self.assertEqual(updated["Nodes"][1:], original["Nodes"][1:])
        self.assertEqual(updated["Nodes"][0]["Parameters"]["Inputs"]["Bool"][0],
                         original["Nodes"][0]["Parameters"]["Inputs"]["Bool"][0])
        self.assertEqual(updated["Nodes"][0]["Plugs"], {})
        self.assertEqual(repair.patch_document(updated), (updated, False))

    def test_ambiguous_or_different_native_gate_is_not_silently_removed(self):
        for variant in ("chest", "gate", "plug"):
            doc = document()
            if variant == "chest": doc["Nodes"][0]["Properties"]["String"][0]["Default Value"] = "OtherChest"
            elif variant == "gate": doc["Nodes"][0]["Parameters"]["Inputs"]["Bool"][1]["Node Index"] = 2
            else: doc["Nodes"][0]["Plugs"]["Generic"] = []
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                repair.patch_document(doc)

    @unittest.skipUnless(os.environ.get("OOTRR_TEST_ROMFS"), "private native resources not configured")
    def test_native_binary_changes_only_the_chest_unlock_dependency_and_round_trips(self):
        from ainb import AINB
        raw = (Path(os.environ["OOTRR_TEST_ROMFS"]) / repair.CHEST).read_bytes()
        before = AINB.from_binary(raw).as_dict()
        expected, _ = repair.patch_document(before)
        after = repair.patch_fire_boss_chest(raw)
        self.assertEqual(AINB.from_binary(after).as_dict(), expected)
        self.assertEqual(repair.patch_fire_boss_chest(after), after)


if __name__ == "__main__": unittest.main()
