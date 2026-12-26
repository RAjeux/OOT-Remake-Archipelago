"""The fish route must use the rolled doorway, including first-visit arrival."""
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))
from evfl import EventFlow
from evfl.actor import Actor
from evfl.common import ActorIdentifier
from evfl.container import Container
from evfl.entry_point import EntryPoint
from evfl.flowchart import Flowchart
from evfl.util import make_index
from oot_rando.patching.event_patch import _flow, _snapshot, GAMEDATA_ACTOR_PARAMS
from oot_rando.patching.progressive import FlowEditor, link
from ootrr_triforce import entrance_events as repair


def fixture():
    f = EventFlow()
    f.name = repair.FLOW
    f.flowchart = Flowchart()
    f.flowchart.name = repair.FLOW
    for name in ("GameSystemActor", "GameDataActor", "PouchSystemActor"):
        a = Actor()
        a.identifier = ActorIdentifier(name)
        a.params = Container()
        a.params.data = dict(GAMEDATA_ACTOR_PARAMS)
        f.flowchart.actors.append(a)
    stream = io.BytesIO()
    f.write(stream)
    e = FlowEditor(stream.getvalue(), repair.FLOW)
    fish = e.action("ConsumeFish", "PouchSystemActor", "EventTriggerRemoveFromSelectedBottle", None)
    gave = e.action("Event452", "GameDataActor", "EventTriggerSetGameDataBool",
                    {"GameDataName": "GaveFishToJabJab", "Index": -1, "Value": True})
    warp = e.action("Event1", "GameSystemActor", "EventReserveBancChange", dict(
        NextBanc="InsideJabuJabuBelly", NextStartPos="InsideJabuJabuBelly_FromZoraFountain",
        BootEventName="Get_StoneOfWater_ArriveJabuJabuBelly", EventStarterName="",
        IsWaitEnd=True, IsStartOnEvent=False, FadePattern=0, IsItemWarp=False))
    link(fish, gave)
    link(gave, warp)
    point = EntryPoint("StoneOfWater_JabuJabuEat")
    point.main_event = make_index(fish)
    e.chart.entry_points.append(point)
    other = e.action("UnrelatedReward", "GameDataActor", "EventTriggerSetGameDataBool",
                     {"GameDataName": "APSource", "Index": -1, "Value": True})
    point = EntryPoint("OtherEntry")
    point.main_event = make_index(other)
    e.chart.entry_points.append(point)
    return e.write("fixture")[0]


class EntranceEventsTests(unittest.TestCase):
    def test_well_first_visit_and_revisit_use_correct_arrival_and_preserve_fish_and_rewards(self):
        old = fixture()
        dest = dict(banc="BottomOfTheWell", start="Well_KakarikoSide", boot="Dm_SY_BancChangeArrive",
                    init="Goto_KakarikoWells", flag="HavePlayedEvent.Goto_KakarikoWells")
        new = repair.patch_fish_entrance(old, dest)
        chart = _flow(new).flowchart
        nodes = {e.name: e for e in chart.events}
        choice = nodes["Event452"].data.nxt.v
        self.assertEqual(choice.data.actor_query.v.v, "EventQueryIsGameDataBool")
        for case, boot in ((0, dest["boot"]), (1, dest["init"])):
            warp = choice.data.cases[case].v
            self.assertEqual(warp.data.params.data["NextBanc"], dest["banc"])
            self.assertEqual(warp.data.params.data["NextStartPos"], dest["start"])
            self.assertEqual(warp.data.params.data["BootEventName"], boot)
            self.assertEqual(warp.data.params.data["EventStarterName"], dest["start"])
            self.assertIsNone(warp.data.nxt.v)
        before, after = _snapshot(_flow(old)), _snapshot(_flow(new))
        for name in ("ConsumeFish", "Event452", "UnrelatedReward"):
            self.assertEqual(before[name], after[name])
        self.assertEqual(repair.patch_fish_entrance(new, dest), new)

    def test_other_shuffled_destinations_without_intro_and_idempotence(self):
        for banc, start in (("InsideTheDekuTree", "Entrance"), ("DodongoCavern", "DodongoCavern_MountainTrailSide"),
                            ("SpiritTemple", "SpiritTemple_Entrance")):
            with self.subTest(banc=banc):
                dest = dict(banc=banc, start=start, boot="Dm_SY_BancChangeArrive", init="", flag="")
                new = repair.patch_fish_entrance(fixture(), dest)
                nodes = {e.name: e for e in _flow(new).flowchart.events}
                self.assertEqual(nodes["Event452"].data.nxt.v.data.params.data["NextBanc"], banc)
                self.assertEqual(repair.patch_fish_entrance(new, dest), new)

    def test_changed_native_or_cached_destination_is_refused(self):
        dest = dict(banc="BottomOfTheWell", start="Well_KakarikoSide", boot="Dm_SY_BancChangeArrive", init="", flag="")
        new = repair.patch_fish_entrance(fixture(), dest)
        with self.assertRaises(ValueError):
            repair.patch_fish_entrance(new, dict(dest, banc="SpiritTemple"))
        e = FlowEditor(fixture(), repair.FLOW)
        node = next(n for n in e.chart.events if n.name == "Event1")
        node.data.params.data["NextBanc"] = "Unexpected"
        e.expected["Event1"] = dict(node.data.params.data)
        with self.assertRaises(ValueError):
            repair.patch_fish_entrance(e.write("corrupt")[0], dest)

    def test_vanilla_and_disabled_seeds_do_not_read_or_write_resources(self):
        with patch("ootrr_triforce.mod_codec.Codec", side_effect=AssertionError("unexpected IO")):
            for entrances in ({}, {"Jabu Jabus Belly": "Jabu Jabus Belly"}):
                self.assertEqual(repair.prepare_entrance_events("unused", "unused", {"seed_file": {"entrances": entrances}}), {"files": 0})

    def test_existing_build_cache_still_receives_the_repair(self):
        from ootrr_triforce.player import build
        data = {"seed_file": {"entrances": {"Jabu Jabus Belly": "Bottom of the Well"}}}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mod = root / "mods/Archipelago/romfs"
            mod.mkdir(parents=True)
            with patch.object(repair, "prepare_entrance_events") as prepare:
                build(root, {"romfs": str(root / "native")}, data)
                prepare.assert_called_once_with(str(root / "native"), mod, data)


if __name__ == "__main__":
    unittest.main()
