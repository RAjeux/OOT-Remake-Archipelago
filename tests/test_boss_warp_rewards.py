"""Synthetic blue warps, landing scenes and AP grants. No game assets required."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))
from evfl.actor import Actor
from evfl.common import ActorIdentifier
from evfl.event import SwitchEvent
from evfl.util import make_index
from oot_rando.patching.event_bindings import complete_forwarded_actor_bindings
from oot_rando.patching.event_info import reachable
from oot_rando.patching.progressive import FlowEditor, link
import ootrr_triforce.network_flows as nf
from ootrr_triforce.catalog import ITEM_DATA
from test_network_flows import editor
from test_network_rewards import callbacks
from test_restoration import reward
from test_saria_bridge import add_entry, presenter
from test_skull_events import Pickup


FLOW = "Dm_SY_BancChange_EscapeDungeon"
PRESENT = "GetInEvent_NotTurn_NotNpc"
# First visit to a portal and the arrival that normally plays its reward.
WARPS = {
    "Queen Gohma": ("BossArea_WarpIn", "Warp_Kokiri", "Dm_Kokiri_0130"),
    "King Dodongo": ("Get_StoneOfFire_EscapeDungeon", "Get_StoneOfFire_Complete", "Dm_DeathMtTrail_0025"),
    "Barinade": ("Get_StoneOfWater_LeaveFromJabuJabuBelly", "Get_StoneOfWater_Clear", "Dm_ZoraFountain_0030"),
    "Phantom Ganon": ("ForestTemple_SageOfForest_EscapeFromTemple", "ForestTemple_SageOfForest_SageRoom",
                      "Dm_Awake_Forest_Get"),
    "Volvagia": ("SageOfFire_ClearEvent", "FireTemple_SageOfFire_SageRoom", "Dm_Awake_Fire_Get"),
    "Morpha": ("SageOfWater_ClearEvent", "SageOfWater_SageRoom", "Dm_Awake_Water_Get"),
    "Bongo Bongo": ("ShadowTemple_BossArea_WarpIn", "ShadowTemple_Warp_ChamberOfSages", "Dm_Awake_Shadow_Get"),
    "Twinrova": ("SageOfSpirit_Clear", "SpiritTemple_SageOfSpirit_SageRoom", "Dm_Awake_Spirit_Get"),
}


def chart():
    out = editor(FLOW)
    for name in ("EventSystemActor", "Player_Event", "SystemTextNPC"):
        actor = Actor()
        actor.identifier = ActorIdentifier(name)
        out.chart.actors.append(actor)
    return out


def add_warp(out, row, *, normal=False, donor="Rupees (20)"):
    entry, landing, scene = WARPS[row["name"]]
    row["generated_item"] = donor
    stem = "OOTRRReward" + scene
    warp = out.action("Warp" + scene, "EventSystemActor", "EventTransition", {"EventName": "Exit" + scene})
    repeat = out.action("Return" + scene, "EventSystemActor", "EventTransition", {"EventName": "Repeat" + scene})
    first = warp
    if normal:
        arrival = out.action("Play" + scene, "EventSystemActor", "EventTransition", {"EventName": scene})
    else:
        arrival = out.action("Played" + scene, "GameDataActor", "EventTriggerSetGameDataBool",
                             {"GameDataName": "HavePlayedEvent." + scene, "Value": True, "Index": -1})
        if donor in ("Map (Forest Temple)", "Small Key (Spirit Temple)"):
            small = donor.startswith("Small Key")
            tag = "SmallKey_SpiritTemple" if small else "Map_ForestTemple"
            message = out.action("Key202", "SystemTextNPC", "EventTalk",
                                 {"MessageId": "EventFlowMsg/Dm_SY_Get:OOTRR_" + tag})
            link(message, warp)
            writes = [("EventTriggerSetGameDataBool", "ForestTemple.IsGetMap", True)]
            if small:
                writes = [("EventTriggerAddOrSubGameDataInt", "SpiritTemple.SmallKeyNum", 1),
                          ("EventTriggerAddOrSubGameDataInt", "SpiritTemple.SmallKeyTotalNum", 1),
                          ("EventTriggerSetGameDataBool", "SpiritTemple.IsGetSmallKeyOnce", True)]
            next_event = message
            for i, (action, field, value) in enumerate(reversed(writes)):
                credit = out.action("Key" + str(210 + i), "GameDataActor", action,
                                    {"GameDataName": "DungeonInfo." + field, "Index": -1, "Value": value})
                link(credit, next_event)
                next_event = credit
            give = out.subflow(stem, "Dm_SY_GetInEvent", ("OOTRR_K_" if small else "OOTRR_W_") + PRESENT,
                               {"ActorName": "Obj_MiniGame_SmallKey" if small else ITEM_DATA[donor]["actor"]})
            link(give, next_event)
        elif donor == "Bow":
            tiers = ITEM_DATA[donor]["tiers"]
            low, high = [out.subflow(stem + str(i), "Dm_SY_GetInEvent", PRESENT, {"ActorName": actor})
                         for i, actor in enumerate(tiers[:2])]
            link(low, warp)
            link(high, warp)
            give = out.switch(stem, "GameDataActor", "EventQueryCheckIsGet", {"ActorName": tiers[0]}, high, low)
        else:
            give = out.subflow(stem, "Dm_SY_GetInEvent", PRESENT, {"ActorName": ITEM_DATA[donor]["actor"]})
            link(give, warp)
        first = out.action(stem + "_Join_0", "Player_Event", "EventTriggerParticipateEvent", None)
        unequip = out.action(stem + "_Join_1", "Player_Event", "EventPlayerUnequip", {"IsWaitEnd": True})
        link(first, unequip)
        link(unequip, give)
    root = out.switch("Done" + scene, "GameDataActor", "EventQueryIsGameDataBoolExp",
                      {"GameDataName": entry + "_IsCompleted_Exp"}, repeat, first)
    if row["name"] in ("Volvagia", "Morpha", "Bongo Bongo", "Twinrova"):
        start = out.action("Enter" + scene, "Player_Event", "EventTriggerParticipateEvent", None)
        link(start, root)
        add_entry(out, entry, start)
    else:
        add_entry(out, entry, root)
    add_entry(out, landing, arrival)
    return root


def run_arm(run, name, arm):
    # Pickup implements the inventory/flag commands, not the game's boss
    # completion expression. Enter its first-visit (1) or return (0) edge.
    point = next(p for p in run.charts[FLOW].entry_points if p.name == WARPS[name][0])
    original = point.main_event
    first = next(event for event in reachable(original.v) if isinstance(event.data, SwitchEvent))
    point.main_event = make_index(first.data.cases[arm].v)
    try:
        run.call(point.name, {}, FLOW)
    finally:
        point.main_event = original


class BossWarpTests(unittest.TestCase):
    def test_normal_scenes_are_reached_from_the_landing_and_need_no_new_grant(self):
        self.assertEqual(nf.BOSS_WARPS, {name: route[0] for name, route in WARPS.items()})
        self.assertEqual(nf.BOSS_ENDING, "Event/EventFlow/" + FLOW + ".bfevfl.zs")
        _, records, _ = callbacks({name: reward() for name in WARPS})
        out = chart()
        for row in records:
            add_warp(out, row, normal=True)
        before = out.write("Normal endings")[0]
        for row in records:
            self.assertIsNone(nf._boss_warp_grant(out, row))
        self.assertEqual(out.write("Unchanged endings")[0], before)

    def test_eight_first_visits_are_isolated_and_their_repeats_never_give_another_item(self):
        pouch, rows, effects = callbacks({name: reward(local=False) for name in WARPS})
        out = chart()
        for row in rows:
            add_warp(out, row)
        for row in rows:
            original = nf._boss_warp_grant(out, row)
            self.assertEqual(original.name, "OOTRRReward" + WARPS[row["name"]][2])
            nf.patch_reward(out, original, "ActorName", row, effects[row["actor"]], lambda _: presenter(), 0)
        complete_forwarded_actor_bindings(out.chart)
        raw = out.write("Eight AP warps")[0]
        checked = FlowEditor(raw, FLOW)
        for row in rows:
            with self.subTest(boss=row["name"]):
                self.assertIsNone(nf._boss_warp_grant(checked, row))
                run = Pickup({FLOW: raw, "GetPouchContent": pouch})
                run_arm(run, row["name"], 0)
                self.assertFalse(run.held)
                self.assertNotIn(row["flag_name"], run.values)
                run_arm(run, row["name"], 1)
                run_arm(run, row["name"], 1)
                run_arm(run, row["name"], 0)
                self.assertEqual([r["name"] for r in rows if run.values.get(r["flag_name"])], [row["name"]])
                self.assertEqual([a["Actor"] for cmd, a in run.trace if cmd == "EventTriggerAddOrRemovePouchContent"],
                                 [row["actor"]])
                self.assertEqual(sum(cmd == "EventTransition" for cmd, _ in run.trace), 4)

    def test_dungeon_credit_and_progressive_selector_are_replaced_in_full(self):
        name = "Queen Gohma"
        for donor, item in (("Bow", "Small Key (Spirit Temple)"), ("Map (Forest Temple)", "Bomb Bag"),
                            ("Small Key (Spirit Temple)", "Bomb Bag")):
            with self.subTest(donor=donor):
                pouch, (row,), effects = callbacks({name: reward(item)})
                out = chart()
                add_warp(out, row, donor=donor)
                nf.patch_reward(out, nf._boss_warp_grant(out, row), "ActorName", row, effects[row["actor"]],
                                lambda _: presenter(), 0)
                run = Pickup({FLOW: out.write("Replaced portal donor")[0], "GetPouchContent": pouch})
                if item == "Bomb Bag":
                    run.held.add("Item_BombBag_Small")
                run_arm(run, name, 1)
                run_arm(run, name, 1)
                self.assertTrue(run.values[row["flag_name"]])
                self.assertNotIn("DungeonInfo.ForestTemple.IsGetMap", run.values)
                self.assertFalse(any(args.get("MessageId") in {"EventFlowMsg/Dm_SY_Get:OOTRR_Map_ForestTemple",
                                                               "EventFlowMsg/Dm_SY_Get:OOTRR_SmallKey_SpiritTemple"}
                                     for _, args in run.trace))
                if donor == "Bow":
                    self.assertEqual(run.values["DungeonInfo.SpiritTemple.SmallKeyTotalNum"], 1)
                    self.assertNotIn("Weapon_Range_Bow", run.held)
                else:
                    self.assertNotIn("DungeonInfo.SpiritTemple.SmallKeyTotalNum", run.values)
                    self.assertIn("Item_BombBag_Medium", run.held)
                    self.assertNotIn("Item_BombBag_Large", run.held)

    def test_prepared_guard_cannot_target_another_source_or_leave_the_original_grant_reachable(self):
        _, (row,), effects = callbacks({"Queen Gohma": reward()})
        for mode in ("wrong_flag", "second_grant"):
            with self.subTest(mode=mode):
                out = chart()
                root = add_warp(out, row)
                original = nf._boss_warp_grant(out, row)
                nf.patch_reward(out, original, "ActorName", row, effects[row["actor"]], lambda _: presenter(), 0)
                if mode == "wrong_flag":
                    guard = next(e for e in reachable(root) if e.name.endswith("_0_Collected"))
                    guard.data.params.data["GameDataName"] = "AnotherSource"
                else:
                    root.data.cases[0] = make_index(original)
                with self.assertRaises(ValueError):
                    nf._boss_warp_grant(out, row)

    def test_missing_unreachable_or_repeat_only_grant_is_rejected(self):
        _, (row,), _ = callbacks({"Queen Gohma": reward()})
        for mode in ("missing", "orphan", "repeat", "both", "wrong_presenter"):
            with self.subTest(mode=mode):
                out = chart()
                root = add_warp(out, row)
                edges = root.data.cases
                original = nf._find(out.chart, "OOTRRRewardDm_Kokiri_0130")
                if mode == "missing":
                    original.name = "UnknownNativeReward"
                elif mode == "orphan":
                    edges[1] = edges[0]
                elif mode == "repeat":
                    edges[0], edges[1] = edges[1], edges[0]
                elif mode == "both":
                    edges[0] = edges[1]
                else:
                    original.data.entry_point_name = "UnrelatedPresentation"
                with self.assertRaises(ValueError):
                    nf._boss_warp_grant(out, row)

    def test_swapping_two_boss_portals_is_not_a_valid_grant(self):
        _, rows, _ = callbacks({"Queen Gohma": reward(), "Barinade": reward()})
        out = chart()
        a, b = [add_warp(out, row).data.cases for row in rows]
        a[1], b[1] = b[1], a[1]
        for row in rows:
            with self.subTest(name=row["name"]), self.assertRaises(ValueError):
                nf._boss_warp_grant(out, row)


if __name__ == "__main__":
    unittest.main()
