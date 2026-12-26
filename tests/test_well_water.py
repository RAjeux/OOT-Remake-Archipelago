"""The two room 01 chests depend on the inner water level, not the windmill."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))
from ootrr_triforce import poptracker_state as tracker, well_water as water
from test_poptracker_state import save


SONG = "IsGet.Item_Melody_ZeldaLullaby"
FAIRY = "IsGet.Item_Ocarina_Fairy"
TIME = "IsGet.Item_Ocarina_Time"
OTHER = "Bottom of the Well Back Left Bombable Chest"
DEAD_HAND = "Bottom of the Well Invisible Chest"


def graph(*, entrance=True, network_left=False, fixed_song=False):
    song = ["all", [1, 2]]
    bombs = ["h", 0, 1]
    names = (water.FRONT, OTHER, water.LEFT, DEAD_HAND, "Song from Impa")
    rules = (song if network_left else bombs, bombs, True, True, True)
    world = dict(
        items=[dict(name=n, adv=True, event=False) for n in ("Bomb Bag", "Ocarina", "Zeldas Lullaby")],
        regions=[dict(name="Outside", time=3, exits=[0], locs=[4]),
                 dict(name=water.MAIN, time=3, exits=[1], locs=[0, 1]),
                 dict(name="Bottom of the Well Dead Hand Area", time=3, exits=[], locs=[2, 3])],
        exits=[{"from": 0, "to": 1, "rule": entrance}, {"from": 1, "to": 2, "rule": song}],
        locs=[dict(name=n, region=r, rule=rule, event=None)
              for n, r, rule in zip(names, (1, 1, 2, 2, 0), rules)],
        goal=True, root=0, real=list(range(5)), start=[],
    )
    sources = {n: [i] for i, n in enumerate(names[:4]) if network_left or n != water.LEFT}
    access = dict(schema=1, world=world, fixed=[[4, 2]] if fixed_song else [], sources=sources)
    return dict(checks=list(sources), access_logic=access)


class WellWaterTests(unittest.TestCase):
    def routes(self, flags, **options):
        manifest = graph(**options)
        before = deepcopy(manifest)
        current = tracker._Save(save(flags))
        items, _ = tracker._inventory(current)
        child, adult, combined, has_logic = tracker._access(manifest, current, items)
        self.assertTrue(has_logic)
        self.assertEqual(before, manifest)
        for name in (water.FRONT, water.LEFT):
            self.assertEqual(child.get(name), combined.get(name))
            self.assertFalse(adult.get(name))
        return child

    def test_bombs_and_storms_do_not_lower_the_inner_water(self):
        flags = {water.LEFT_FLAG: 0, water.DRAINED: 0, TIME: 1,
                 "IsGet.Item_Melody_StormSong": 1, "IsGet.Item_BombBag_Small": 1}
        routes = self.routes(flags)
        self.assertTrue(routes[OTHER])
        self.assertFalse(routes[water.FRONT])
        self.assertFalse(routes[water.LEFT])

    def test_ocarina_and_song_unlock_both_chests_without_bombs(self):
        for network_left in (True, False):
            for ocarina in (FAIRY, TIME):
                with self.subTest(network_left=network_left, ocarina=ocarina):
                    routes = self.routes({water.LEFT_FLAG: 0, water.DRAINED: 0, ocarina: 1, SONG: 1},
                                         network_left=network_left)
                    self.assertTrue(routes[water.FRONT])
                    self.assertTrue(routes[water.LEFT])
                    self.assertFalse(routes[OTHER])

    def test_song_without_ocarina_and_predicted_song_do_not_unlock_either_chest(self):
        for flags in ({SONG: 1}, {TIME: 1}, {}):
            routes = self.routes({water.LEFT_FLAG: 0, **flags}, fixed_song=True, network_left=True)
            self.assertFalse(routes[water.FRONT])
            self.assertFalse(routes[water.LEFT])
            if TIME in flags:
                # The ordinary search still sees the fixed reward in other routes.
                self.assertTrue(routes[DEAD_HAND])

    def test_drained_save_needs_no_song_and_does_not_change_other_routes(self):
        for network_left in (True, False):
            routes = self.routes({water.LEFT_FLAG: 0, water.DRAINED: 1}, network_left=network_left)
            self.assertTrue(routes[water.FRONT])
            self.assertTrue(routes[water.LEFT])
            self.assertFalse(routes[DEAD_HAND])
            self.assertFalse(routes[OTHER])

    def test_drained_water_does_not_bypass_the_dungeon_entrance(self):
        routes = self.routes({water.LEFT_FLAG: 0, water.DRAINED: 1, FAIRY: 1, SONG: 1}, entrance=False)
        self.assertFalse(routes[water.FRONT])
        self.assertFalse(routes[water.LEFT])

    def test_local_side_chest_requires_its_saved_actor(self):
        self.assertNotIn(water.LEFT, self.routes({water.DRAINED: 1}))
        self.assertTrue(self.routes({water.DRAINED: 1}, network_left=True)[water.LEFT])


if __name__ == "__main__":
    unittest.main()
