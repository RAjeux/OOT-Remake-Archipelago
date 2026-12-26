"""Quest prerequisites and local-only markers must never create AP checks."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))
from ootrr_triforce import poptracker_state as state, well_water
from ootrr_triforce.catalog import LOCATION_IDS, CHECK_FLAGS
from ootrr_triforce.poptracker_bridge import variables_for_state
from ootrr_triforce.room_identity import token
from test_poptracker_state import save
from test_well_water import graph


def well_snapshot(flags, network_left=False):
    manifest = graph(network_left=network_left)
    identity = token("well", 1, "sample", access_logic=manifest["access_logic"])
    manifest.update(room="well", player=1, slot="Link", token=identity, seed_file={"checksum": "sample"})
    checks = {str(LOCATION_IDS[n]): dict(Name=n, Flags=CHECK_FLAGS[n]) for n in manifest["checks"]}
    session = dict(Token=identity, Room="well", Player=1, Slot="Link", Checks=checks)
    return state.state_from_bytes(save(flags), manifest, session)


class TrackerQuestTests(unittest.TestCase):
    def test_old_room_shows_vanilla_chest_without_adding_ap_progress(self):
        prefix = str(LOCATION_IDS[well_water.LEFT])
        for drained in (False, True):
            for is_open in (False, True):
                snapshot = well_snapshot({well_water.LEFT_FLAG: is_open, well_water.DRAINED: drained})
                variables = variables_for_state(snapshot)
                self.assertEqual(snapshot["checked_count"], 0)
                self.assertEqual(snapshot["selected_count"], 3)
                self.assertNotIn(well_water.LEFT, snapshot["locations"])
                self.assertFalse(variables["ootrr_enabled_" + prefix])
                self.assertFalse(variables["ootrr_location_" + prefix])
                self.assertEqual(variables["ootrr_local_well"], dict(checked=is_open, reachable=drained))
        self.assertEqual(well_snapshot({})["local_well"], {})
        self.assertEqual(variables_for_state(None)["ootrr_local_well"], {})

    def test_new_room_replaces_local_section_with_one_real_check(self):
        snapshot = well_snapshot({well_water.LEFT_FLAG: 1}, network_left=True)
        variables = variables_for_state(snapshot)
        self.assertEqual(snapshot["checked_count"], 1)
        self.assertEqual(snapshot["selected_count"], 4)
        self.assertTrue(variables["ootrr_enabled_7312352"])
        self.assertTrue(variables["ootrr_location_7312352"])
        self.assertEqual(variables["ootrr_local_well"], {})

    def test_note_is_specific_to_this_scrub_and_does_not_replace_equipment(self):
        name = state.FIELD_SCRUB
        note = "HaveReadHrlField_Note07"
        secret = "Enemy_Scrub_Business_Secret_Success"
        other = "KF Kokiri Sword Chest"
        rule = ["and", [["ageis", "child"], ["all", [0, 1, 2]]]]
        world = dict(items=[dict(name=n, adv=True, event=i != 2)
                            for i, n in enumerate(("Time Travel", name + " Adult Visit", "Boomerang"))],
                     regions=[dict(name="Root", time=3, exits=[], locs=[0, 1])], exits=[],
                     locs=[dict(name=n, region=0, rule=rule, event=None) for n in [name, other]],
                     goal=True, root=0, real=[0, 1], start=[])
        access = dict(schema=1, world=world, fixed=[], sources={name: [0], other: [1]})
        manifest = dict(checks=[name, other], access_logic=access)
        for flag in (note, secret):
            for read in (False, True):
                for gear in (False, True):
                    saved = state._Save(save({flag: read}))
                    child, adult, mixed, _ = state._access(manifest, saved, {"Boomerang": int(gear)})
                    self.assertEqual(child[name], read and gear)
                    self.assertEqual(mixed[name], child[name])
                    self.assertFalse(child[other] or adult[name])

    def test_scrub_is_one_reachable_round_trip_without_assuming_the_sword(self):
        scrub = state.FIELD_SCRUB
        other = "KF Kokiri Sword Chest"
        names = ["Time Travel", scrub + " Adult Visit", "Boomerang", "Ocarina", "Bomb Bag"]
        world = dict(
            items=[dict(name=n, adv=True, event=i == 1) for i, n in enumerate(names)],
            regions=[dict(name="Root", time=3, exits=[0], locs=[0, 3]),
                     dict(name="Grotto", time=0, exits=[], locs=[1, 2])],
            exits=[{"from": 0, "to": 1, "rule": ["h", 4, 1]}],
            locs=[dict(name="Master Sword Pedestal", region=0, rule=["h", 3, 1], event=None),
                  dict(name="Read note", region=1, rule=["ageis", "adult"], event=1),
                  dict(name=scrub, region=1, rule=["and", [["ageis", "child"], ["all", [0, 1, 2]]]], event=None),
                  dict(name=other, region=0, rule=["ageis", "adult"], event=None)],
            goal=True, root=0, real=[0, 2, 3], start=[])
        access = dict(schema=1, world=world, fixed=[[0, 0]], sources={scrub: [2], other: [3]}, master_sword=0)
        saved = state._Save(save({"HaveReadHrlField_Note07": 0, "Enemy_Scrub_Business_Secret_Success": 0}))
        for shuffled in (False, True):
            manifest = dict(checks=[scrub, other] + (["ToT Master Sword"] if shuffled else []),
                            access_logic=access, shuffle_master_sword=shuffled)
            for missing in (None, "Ocarina", "Boomerang", "Bomb Bag", "adult visit"):
                with self.subTest(shuffled=shuffled, missing=missing):
                    world["locs"][1]["rule"] = False if missing == "adult visit" else ["ageis", "adult"]
                    items = {name: 1 for name in names[2:] if name != missing}
                    child, adult, mixed, _ = state._access(manifest, saved, items)
                    for age in (child, adult, mixed):
                        self.assertEqual(age[scrub], missing is None)
                    self.assertEqual(adult[other], missing != "Ocarina")
                    self.assertFalse(child[other])
        self.assertEqual(saved.val("HaveReadHrlField_Note07"), 0)


if __name__ == "__main__":
    unittest.main()
