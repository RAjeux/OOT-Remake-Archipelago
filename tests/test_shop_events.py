"""Run purchase hooks through authored shop paths and optionally a real staged flow."""
import copy
import hashlib
import io
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
from evfl import EventFlow
from evfl.actor import Actor
from evfl.common import ActorIdentifier, Argument
from evfl.container import Container
from evfl.entry_point import EntryPoint
from evfl.event import ActionEvent, SubFlowEvent, SwitchEvent
from evfl.flowchart import Flowchart
from evfl.util import make_index
from oot_rando.patching.event_patch import _flow
from oot_rando.patching.event_info import reachable
from oot_rando.patching.progressive import FlowEditor, link
from ootrr_triforce.shop_events import ENTRY, FLOW_PATH, PREFIX, SELECTED, patch_shop_flow, prepare_shop_events
from ootrr_triforce.catalog import ITEM_DATA, SHOP_CHECKS
from ootrr_triforce.receipt_events import DUNGEONS, OWNERS
from ootrr_triforce.native_presentations import AMMO_BAGS, STARTER_KITS, is_cure
from test_receipt_events import native_flow


def records():
    return [{"actor": "Item_AP_test" + str(row["slot"]), "flag_name": row["flag_name"],
             "shop": row["shop"], "counters": list(row["counters"]),
             "name": name, "price": 10 + 5 * row["slot"]}
            for name, row in SHOP_CHECKS.items() if row["shop"] == "KF Shop" and row["slot"] in (0, 7)]


def native_shop():
    flow = EventFlow(); flow.name = "DisplayShop"
    flow.flowchart = Flowchart(); flow.flowchart.name = flow.name
    for name in ("Npc_EventStarter", "GameSystemActor"):
        actor = Actor(); actor.identifier = ActorIdentifier(name)
        actor.params = Container(); actor.params.data = {"EventMemberCreateMethod": 0}
        flow.flowchart.actors.append(actor)
    stream = io.BytesIO(); assert flow.write(stream)
    editor = FlowEditor(stream.getvalue(), "fixture DisplayShop")
    for index in range(548):
        if index in (6, 170):
            editor.switch("Event77" if index == 6 else "Event303", "PouchSystemActor",
                          "EventQueryCanAddToPorchByGameData", {"GameDataForActorName": SELECTED}, None, None)
        elif index == 186:
            editor.switch("Event325", "PouchSystemActor", "EventQueryIsAnyBottleEmpty", None, None, None)
        elif index == 187:
            editor.action("Event240", "GameSystemActor", "EventWait", {"Frames": 0})
        elif index == 188:
            editor.action("Event333", "Npc_EventStarter", "EventTriggerShopItemSelect", None)
        elif index in (156, 461):
            editor.action("Event281" if index == 156 else "Event543", "Npc_EventStarter",
                          "EventTriggerGetItemAtShop", {"IsGetEvent": False})
        else:
            editor.action("Fixture" + str(index), "GameSystemActor", "EventWait", {"Frames": 0})
    events = editor.chart.events
    events[186].data.cases = {0: make_index(events[187]), 1: make_index(events[188])}
    for gate_index, money_index, pay_index, sold_index, grant_index, call_index, finish_index in (
            (6, 20, 21, 22, 156, 157, 158), (170, 25, 26, 27, 461, 462, 463)):
        money = editor.switch("Money" + str(gate_index), "Npc_EventStarter", "EventQueryHasRuppe", None, events[pay_index], events[finish_index])
        pay = editor.action("Pay" + str(gate_index), "Npc_EventStarter", "EventTriggerPayItemPriceAtShop", None)
        sold = editor.action("NativeSold" + str(gate_index), "Npc_EventStarter", "EventTriggerAddShopItemSoldNum", None)
        call = editor.subflow("ShelfGive" + str(gate_index), "", "OOTRR_ShelfGive", None)
        events[gate_index].data.cases = {0: make_index(money), 1: make_index(events[finish_index]), 2: make_index(events[finish_index])}
        link(events[pay_index], pay); link(pay, sold); link(sold, events[grant_index])
        link(events[grant_index], call); link(call, events[finish_index])
        entry = EntryPoint("FirstBuy" if gate_index == 6 else "RepeatBuy")
        entry.main_event = make_index(events[gate_index])
        entry._sub_flow_event_indices = [editor.chart.events.index(call)]
        editor.chart.entry_points.append(entry)
    shelf = editor.action("ShelfEffect", "GameDataActor", "EventTriggerSetGameDataBool",
                          {"GameDataName": "Fixture.ShelfGive", "Index": -1, "Value": True})
    entry = EntryPoint("OOTRR_ShelfGive"); entry.main_event = make_index(shelf)
    editor.chart.entry_points.append(entry)
    return editor.write("Synthetic DisplayShop")[0]


def native_no_dupe_shop(raw):
    """The reviewed Rust difficulty pass wraps the original empty-bottle YES."""
    editor = FlowEditor(raw, "native NoDupe fixture")
    empty = editor.chart.events[186]
    free, refusal = empty.data.cases[0].v, empty.data.cases[1].v
    goods = (("RedPotion", 0), ("GreenPotion", 1), ("BluePotion", 2),
             ("BlueFire", 3), ("Fish", 4), ("BigPoe", 6), ("Poe", 7),
             ("Bug", 8), ("Fairy", 9), ("Milk", 10), ("HalfMilk", 11))
    next_event = free
    for number, (actor, bottle) in reversed(list(enumerate(goods))):
        held = editor.switch(f"OOTRRNoDupeHas186_{number}", "PouchSystemActor",
                             "EventQueryIsExistBottleTypeInPouch", {"BottleItem": bottle}, refusal, free)
        next_event = editor.switch(f"OOTRRNoDupeIs186_{number}", "GameDataActor",
                                   "EventQueryIsGameDataString64",
                                   {"GameDataName": SELECTED, "Index": -1, "Value": "Item_Bottle_" + actor},
                                   held, next_event)
    empty.data.cases[0] = make_index(next_event)
    return editor.write("Native NoDupe bottle front")[0]


class Purchase:
    def __init__(self, raw, selected, money=100, capacity=2, *, rewards=None, owned=None, empty_bottle=True,
                 bottle_types=()):
        self.chart = _flow(raw).flowchart
        self.entries = {entry.name: entry.main_event.v for entry in self.chart.entry_points}
        self.selected, self.money, self.capacity = selected, money, capacity
        self.values, self.trace = {}, []
        self.rewards = records() if rewards is None else rewards
        self.owned = set() if owned is None else set(owned)
        self.empty_bottle = empty_bottle
        self.bottle_types = set(bottle_types)

    def run(self, entry, arguments=None):
        node = self.entries[entry]
        arguments = arguments or {}
        steps = 0
        while node is not None:
            steps += 1; assert steps < 2000, "Purchase hook loop"
            data = node.data
            params = {key: arguments[value] if isinstance(value, Argument) else value
                      for key, value in (data.params.data.items() if getattr(data, "params", None) else ())}
            if isinstance(data, SubFlowEvent):
                if (data.res_flowchart_name, data.entry_point_name) == ("Dm_SY_GetInEvent", "AP_IceTrap"):
                    self.trace.append(("FixtureNativeIceTrap", {}))
                else:
                    assert data.res_flowchart_name == "", "Unexpected external preload dependency"
                    self.run(data.entry_point_name, params)
                node = data.nxt.v
            elif isinstance(data, SwitchEvent):
                command = data.actor_query.v.v
                self.trace.append((command, dict(params)))
                if command == "EventQueryIsGameDataString64":
                    self.assert_selected(params); answer = 0 if self.selected == params["Value"] else 1
                elif command == "EventQueryCanAddToPorchByGameData":
                    answer = self.capacity
                elif command == "EventQueryHasRuppe":
                    answer = 0 if self.money >= self.price else 1
                elif command == "EventQueryCheckIsGet":
                    answer = 0 if params["ActorName"] in self.owned else 1
                elif command == "EventQueryIsGameDataBool":
                    value = self.values.get(params["GameDataName"], params["GameDataName"] == "Fixture.NativeHookEnabled")
                    answer = 0 if value else 1
                elif command == "EventQueryIsAnyBottleEmpty":
                    answer = 0 if self.empty_bottle else 1
                elif command == "EventQueryIsExistBottleTypeInPouch":
                    answer = 0 if params["BottleItem"] in self.bottle_types else 1
                else:
                    raise AssertionError(command)
                reference = data.cases.get(answer)
                node = reference.v if reference else None
            elif isinstance(data, ActionEvent):
                command = data.actor_action.v.v
                self.trace.append((command, dict(params)))
                if command == "EventTriggerPayItemPriceAtShop":
                    self.money -= self.price
                elif command in ("EventTriggerSetGameDataBool", "EventTriggerSetGameDataInt"):
                    self.values[params["GameDataName"]] = params["Value"]
                elif command == "EventTriggerAddOrSubGameDataInt":
                    key = params["GameDataName"]
                    self.values[key] = self.values.get(key, 0) + params["Value"]
                elif command == "EventTriggerAddOrRemovePouchContent":
                    actor = params.get("Actor", params.get("ActorName"))
                    self.owned.add(OWNERS.get(actor, actor))
                node = data.nxt.v
            else:
                raise AssertionError(type(data).__name__)

    @property
    def price(self):
        return next((record["price"] for record in self.rewards if record["actor"] == self.selected), 15)

    @staticmethod
    def assert_selected(params):
        assert params["GameDataName"] == SELECTED and params["Index"] == -1


class ShopEventTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = native_shop()
        cls.after = patch_shop_flow(cls.before, records())

    def test_both_success_paths_mark_only_the_selected_purchase_after_native_grant(self):
        for entry in ("FirstBuy", "RepeatBuy"):
            for selected in records():
                run = Purchase(self.after, selected["actor"], capacity=2)
                run.run(entry)
                self.assertEqual(run.money, 100 - selected["price"])
                self.assertTrue(run.values["Fixture.ShelfGive"], "Existing OOTRR continuation disappeared")
                self.assertTrue(run.values[selected["flag_name"]])
                self.assertTrue(all(run.values[counter] == 1 for counter in selected["counters"]))
                self.assertEqual(sum(command == "EventTriggerGetItemAtShop" for command, _ in run.trace), 1)
                self.assertFalse(any(command == "EventQueryCanAddToPorchByGameData" for command, _ in run.trace))
                grant = next(i for i, (command, _) in enumerate(run.trace) if command == "EventTriggerGetItemAtShop")
                mark = next(i for i, (_, params) in enumerate(run.trace) if params.get("GameDataName") == selected["flag_name"])
                self.assertLess(grant, mark)
                self.assertFalse(any(key.startswith("Archipelago.ReceivedIndex.") for key in run.values))
                self.assertFalse(any(command == "EventTriggerAddOrRemovePouchContent" for command, _ in run.trace))
                other = next(record for record in records() if record is not selected and record["actor"] != selected["actor"])
                self.assertNotIn(other["flag_name"], run.values)

    def test_money_and_non_ap_capacity_checks_are_preserved(self):
        for entry in ("FirstBuy", "RepeatBuy"):
            poor = Purchase(self.after, records()[0]["actor"], money=0, capacity=2)
            poor.run(entry)
            self.assertEqual(poor.money, 0); self.assertFalse(poor.values)
            self.assertFalse(any(command == "EventTriggerGetItemAtShop" for command, _ in poor.trace))
            full = Purchase(self.after, "Item_BombBundle_Small", capacity=1)
            full.run(entry)
            self.assertEqual(full.money, 100); self.assertFalse(full.values)
            self.assertTrue(any(command == "EventQueryCanAddToPorchByGameData" for command, _ in full.trace))
            normal = Purchase(self.after, "Item_BombBundle_Small", capacity=0)
            normal.run(entry)
            self.assertEqual(normal.money, 85)
            self.assertEqual(normal.values, {"Fixture.ShelfGive": True})

    def test_preloads_original_parameters_and_duplicate_rejection(self):
        before, after = _flow(self.before).flowchart, _flow(self.after).flowchart
        originals = {event.name: event for event in before.events}
        for event in after.events:
            if event.name in originals:
                old = originals[event.name]
                self.assertEqual(type(event.data), type(old.data))
                self.assertEqual(getattr(event.data, "params", None).data if getattr(event.data, "params", None) else None,
                                 getattr(old.data, "params", None).data if getattr(old.data, "params", None) else None)
        for point in after.entry_points:
            for event in reachable(point.main_event.v):
                if event.name.startswith(PREFIX) and isinstance(event.data, SubFlowEvent):
                    self.assertIn(after.events.index(event), point._sub_flow_event_indices)
        with self.assertRaises(ValueError): patch_shop_flow(self.after, records())
        invalid = records(); invalid[1]["actor"] = invalid[0]["actor"]
        with self.assertRaises(ValueError): patch_shop_flow(self.before, invalid)
        self.assertEqual(patch_shop_flow(self.before, []), self.before)

    def test_unknown_native_layout_and_shared_sale_identity_are_rejected(self):
        for target in ("grant", "capacity"):
            flow = _flow(self.before)
            if target == "grant":
                flow.flowchart.events[461].data.params.data["IsGetEvent"] = True
            else:
                flow.flowchart.events[6].data.params.data["GameDataForActorName"] = "UnexpectedItem"
            stream = io.BytesIO(); self.assertTrue(flow.write(stream))
            with self.assertRaises(ValueError): patch_shop_flow(stream.getvalue(), records())
        invalid = records(); invalid[1]["counters"][0] = invalid[0]["counters"][0]
        with self.assertRaises(ValueError): patch_shop_flow(self.before, invalid)
        invalid = records(); invalid[0]["flag_name"] = "Archipelago.Shop.KF.8"
        with self.assertRaises(ValueError): patch_shop_flow(self.before, invalid)

    def test_all_real_catalog_flags_can_be_hooked(self):
        from ootrr_triforce.catalog import SHOP_CHECKS
        native_records = [dict(record, name=name, actor="Item_AP_catalog" + str(index), price=15)
                          for index, (name, record) in enumerate(SHOP_CHECKS.items())]
        patched = _flow(patch_shop_flow(self.before, native_records)).flowchart
        flags = {event.data.params.data.get("GameDataName") for event in patched.events
                 if event.name.startswith(PREFIX + "Collected")}
        self.assertEqual(flags, {record["flag_name"] for record in SHOP_CHECKS.values()})

    def test_selected_deals_commit_each_shop_stock_and_replay_without_another_grant(self):
        shops = list(dict.fromkeys(row["shop"] for row in SHOP_CHECKS.values()))
        rewards = []
        for index, shop in enumerate(shops):
            name, metadata = next((name, row) for name, row in SHOP_CHECKS.items() if row["shop"] == shop)
            rewards.append(dict(metadata, name=name, actor="Item_AP_deal" + str(index), price=15,
                                local_item="Bow", native_actor=ITEM_DATA["Bow"]["actor"]))
        raw = patch_shop_flow(self.before, rewards, pouch_raw=native_flow())
        self.assertEqual({len(row["counters"]) for row in rewards}, {1, 2, 3})
        for row in rewards:
            with self.subTest(shop=row["shop"]):
                run = Purchase(raw, row["actor"], rewards=rewards)
                run.run("FirstBuy")
                self.assertEqual(run.money, 85)
                self.assertTrue(run.values[row["flag_name"]])
                self.assertTrue(all(run.values[counter] == 1 for counter in row["counters"]))
                grants = sum(command == "EventTriggerAddOrRemovePouchContent" for command, _ in run.trace)
                self.assertEqual([(values["Actor"], values["Num"]) for command, values in run.trace
                                  if command == "EventTriggerAddOrRemovePouchContent"],
                                 [("Item_Quiver_Small", 1), ("Item_Arrow_Normal", 30), ("Item_Range_Bow", 1)])
                for counter in row["counters"]:
                    run.values[counter] = 0
                run.run(ENTRY)
                self.assertTrue(all(run.values[counter] == 1 for counter in row["counters"]))
                self.assertEqual(sum(command == "EventTriggerAddOrRemovePouchContent" for command, _ in run.trace), grants)
                other_flags = {other["flag_name"] for other in rewards if other is not row}
                self.assertTrue(other_flags.isdisjoint(run.values))
        ordinary = Purchase(raw, "Shop_Heart", rewards=rewards, capacity=0)
        ordinary.run("FirstBuy")
        self.assertFalse(any(key.startswith("Archipelago.Shop.") for key in ordinary.values))
        self.assertEqual(ordinary.money, 85)

    def test_forged_or_truncated_stock_counters_are_rejected(self):
        for counters in (["Unrelated.GameData"], records()[0]["counters"][:-1], list(reversed(records()[0]["counters"]))):
            invalid = records()
            invalid[0]["counters"] = counters
            with self.subTest(counters=counters), self.assertRaises(ValueError):
                patch_shop_flow(self.before, invalid)

    def test_every_local_item_uses_one_native_effect_without_a_network_ack(self):
        from ootrr_triforce.catalog import SHOP_CHECKS
        catalogue = list(ITEM_DATA)
        for first in range(0, len(catalogue), 8):
            names = catalogue[first:first + 8]
            rewards = [dict(metadata, name=location, actor="Item_AP_local" + str(index), price=15,
                            local_item=name, native_actor=ITEM_DATA[name]["actor"])
                       for index, ((location, metadata), name) in enumerate(zip(SHOP_CHECKS.items(), names))]
            raw = patch_shop_flow(self.before, rewards, pouch_raw=native_flow())
            for row in rewards:
                with self.subTest(item=row["local_item"]):
                    run = Purchase(raw, row["actor"], rewards=rewards)
                    run.run("FirstBuy")
                    metadata = ITEM_DATA[row["local_item"]]
                    pouch = [values for command, values in run.trace if command == "EventTriggerAddOrRemovePouchContent"]
                    if metadata["mode"] == "trap":
                        self.assertFalse(pouch)
                        self.assertEqual(sum(command == "FixtureNativeIceTrap" for command, _ in run.trace), 1)
                    elif metadata["mode"] == "generic" or metadata["kind"] == "TCGSmallKey" or is_cure(metadata):
                        self.assertFalse(pouch)
                    elif metadata.get("bottle_item") and metadata.get("pouch_special") == "NotPushToPouch":
                        self.assertFalse(pouch)
                        self.assertEqual(sum(command == "EventTriggerPushToEmptyBottle" for command, _ in run.trace), 1)
                    elif metadata["actor"] in AMMO_BAGS:
                        self.assertFalse(pouch)
                    else:
                        actor = metadata["actor"]
                        expected = [(actor, 1)]
                        if actor in STARTER_KITS:
                            bags, ammo, amount = STARTER_KITS[actor]
                            expected = [(bags[0], 1), (ammo, amount), *expected]
                        self.assertEqual([(values["Actor"], values["Num"]) for values in pouch], expected)
                    if is_cure(metadata):
                        self.assertEqual([values["ActorName"] for command, values in run.trace
                                          if command == "EventTriggerRecoverByCureItem"], [metadata["actor"]])
                    if metadata["kind"] == "TCGSmallKey":
                        self.assertEqual(run.values["MiniGame_SmallKeyNum"], 1)
                        self.assertIs(run.values["UI_MiniGameGetSmallKeyOnce"], True)
                    if metadata.get("dungeon"):
                        dungeon = "DungeonInfo." + DUNGEONS[metadata["dungeon"]] + "."
                        self.assertTrue(any(key.startswith(dungeon) for key in run.values))
                        self.assertFalse(any(key.startswith("DungeonInfo.") and not key.startswith(dungeon) for key in run.values))
                    self.assertTrue(run.values[row["flag_name"]])
                    self.assertTrue(all(run.values[counter] == 1 for counter in row["counters"]))
                    self.assertEqual(run.money, 85)
                    self.assertFalse(any(key.startswith("Archipelago.ReceivedIndex.") for key in run.values))
                    self.assertEqual(sum(command == "EventTriggerGetItemAtShop" for command, _ in run.trace), 1)
                    save = next(index for index, (command, _) in enumerate(run.trace) if command == "EventTriggerRequestAutoSave")
                    commit = next(index for index, (_, values) in enumerate(run.trace) if values.get("GameDataName") == row["flag_name"])
                    self.assertLess(commit, save)
                    # Repeating a callback after its saved flag repairs stock
                    # counters without applying the local item again.
                    before = len(run.trace)
                    run.run(ENTRY)
                    replay = run.trace[before:]
                    self.assertFalse(any(command in {"EventTriggerAddOrRemovePouchContent", "EventTriggerRecoverByCureItem",
                                                     "EventTriggerPushToEmptyBottle", "EventTriggerAddOrSubGameDataInt"}
                                         for command, _ in replay))

    def test_local_progressive_tiers_and_failed_purchases_keep_native_rules(self):
        rewards = records()
        rewards[0].update(local_item="Bow", native_actor=ITEM_DATA["Bow"]["actor"])
        raw = patch_shop_flow(self.before, rewards, pouch_raw=native_flow())
        for index, actor in enumerate(ITEM_DATA["Bow"]["tiers"]):
            held = [OWNERS.get(tier, tier) for tier in ITEM_DATA["Bow"]["tiers"][:index]]
            for entry in ("FirstBuy", "RepeatBuy"):
                run = Purchase(raw, rewards[0]["actor"], rewards=rewards, owned=held)
                run.run(entry)
                expected = [(actor, 1)]
                if not index:
                    expected = [("Item_Quiver_Small", 1), ("Item_Arrow_Normal", 30), *expected]
                self.assertEqual([(values["Actor"], values["Num"]) for command, values in run.trace
                                  if command == "EventTriggerAddOrRemovePouchContent"], expected)
        poor = Purchase(raw, rewards[0]["actor"], money=0, rewards=rewards)
        poor.run("FirstBuy")
        self.assertFalse(poor.values)
        self.assertFalse(any(command.startswith("EventTriggerGetItem") or command == "EventTriggerAddOrRemovePouchContent"
                             for command, _ in poor.trace))
        remote = Purchase(raw, rewards[1]["actor"], rewards=rewards)
        remote.run("RepeatBuy")
        self.assertFalse(any(command == "EventTriggerAddOrRemovePouchContent" for command, _ in remote.trace))
        with self.assertRaises(ValueError):
            patch_shop_flow(self.before, rewards)
        invalid = copy.deepcopy(rewards)
        invalid[0]["native_actor"] = "Item_AP_wrong"
        with self.assertRaises(ValueError):
            patch_shop_flow(self.before, invalid, pouch_raw=native_flow())

    def test_local_bottle_refills_require_space_before_payment_or_check_commit(self):
        item = next(name for name, metadata in ITEM_DATA.items()
                    if metadata.get("bottle_item") == "BlueFire" and metadata.get("pouch_special") == "NotPushToPouch")
        rewards = records()
        rewards[0].update(local_item=item, native_actor=ITEM_DATA[item]["actor"])
        raw = patch_shop_flow(self.before, rewards, pouch_raw=native_flow())
        for entry in ("FirstBuy", "RepeatBuy"):
            full = Purchase(raw, rewards[0]["actor"], rewards=rewards, empty_bottle=False)
            full.run(entry)
            self.assertEqual(full.money, 100)
            self.assertFalse(full.values)
            self.assertTrue(any(command == "EventTriggerShopItemSelect" for command, _ in full.trace))
            self.assertFalse(any(command in {"EventTriggerPayItemPriceAtShop", "EventTriggerGetItemAtShop",
                                             "EventTriggerPushToEmptyBottle", "EventTriggerRequestAutoSave"}
                                 for command, _ in full.trace))
            empty = Purchase(raw, rewards[0]["actor"], rewards=rewards, empty_bottle=True)
            empty.run(entry)
            self.assertEqual(empty.money, 100 - rewards[0]["price"])
            self.assertEqual(sum(command == "EventTriggerPushToEmptyBottle" for command, _ in empty.trace), 1)
            self.assertTrue(empty.values[rewards[0]["flag_name"]])
            remote = Purchase(raw, rewards[1]["actor"], rewards=rewards, empty_bottle=False)
            remote.run(entry)
            self.assertEqual(remote.money, 100 - rewards[1]["price"])
            self.assertTrue(remote.values[rewards[1]["flag_name"]])
        broken = _flow(self.before)
        broken.flowchart.events[186].data.params = Container()
        broken.flowchart.events[186].data.params.data = {"Unexpected": 1}
        stream = io.BytesIO(); self.assertTrue(broken.write(stream))
        with self.assertRaises(ValueError):
            patch_shop_flow(stream.getvalue(), rewards, pouch_raw=native_flow())

    def test_native_no_dupe_refusals_apply_to_own_refills_without_blocking_other_ap_purchases(self):
        before = native_no_dupe_shop(self.before)
        from ootrr_triforce.native_presentations import BOTTLE_ITEMS
        for contents in ("RedPotion", "BlueFire", "HalfMilk"):
            item = next(name for name, row in ITEM_DATA.items()
                        if row.get("bottle_item") == contents and row.get("pouch_special") == "NotPushToPouch")
            rewards = records()
            rewards[0].update(local_item=item, native_actor=ITEM_DATA[item]["actor"])
            name, row = next((name, row) for name, row in SHOP_CHECKS.items()
                             if row["shop"] == "KF Shop" and row["slot"] == 1)
            rewards.append(dict(row, name=name, actor="Item_AP_testBow", price=15,
                                local_item="Bow", native_actor=ITEM_DATA["Bow"]["actor"]))
            raw = patch_shop_flow(before, rewards, pouch_raw=native_flow())
            native_nodes = {event.name: event for event in _flow(before).flowchart.events
                            if event.name.startswith("OOTRRNoDupe")}
            patched_nodes = {event.name: event for event in _flow(raw).flowchart.events
                             if event.name.startswith("OOTRRNoDupe")}
            self.assertEqual(set(native_nodes), set(patched_nodes))
            for name, event in native_nodes.items():
                self.assertEqual({key: ref.v.name for key, ref in event.data.cases.items()},
                                 {key: ref.v.name for key, ref in patched_nodes[name].data.cases.items()})
            for entry in ("FirstBuy", "RepeatBuy"):
                for empty, held in ((False, ()), (True, (BOTTLE_ITEMS[contents],))):
                    denied = Purchase(raw, rewards[0]["actor"], rewards=rewards,
                                      empty_bottle=empty, bottle_types=held)
                    denied.run(entry)
                    self.assertEqual(denied.money, 100)
                    self.assertFalse(denied.values)
                    self.assertTrue(any(command == "EventTriggerShopItemSelect" for command, _ in denied.trace))
                    self.assertFalse(any(command in {"EventTriggerPayItemPriceAtShop", "EventTriggerGetItemAtShop",
                                                     "EventTriggerPushToEmptyBottle", "EventTriggerRequestAutoSave"}
                                         for command, _ in denied.trace))
                allowed = Purchase(raw, rewards[0]["actor"], rewards=rewards, empty_bottle=True)
                allowed.run(entry)
                self.assertEqual(allowed.money, 100 - rewards[0]["price"])
                self.assertTrue(allowed.values[rewards[0]["flag_name"]])
                self.assertEqual(sum(command == "EventTriggerPushToEmptyBottle" for command, _ in allowed.trace), 1)
                for reward in rewards[1:]:
                    other = Purchase(raw, reward["actor"], rewards=rewards, empty_bottle=False,
                                     bottle_types=BOTTLE_ITEMS.values())
                    other.run(entry)
                    self.assertEqual(other.money, 100 - reward["price"])
                    self.assertTrue(other.values[reward["flag_name"]])
                    self.assertFalse(any(command in {"EventQueryIsAnyBottleEmpty", "EventQueryIsExistBottleTypeInPouch"}
                                         for command, _ in other.trace))

    def test_unrecognized_no_dupe_bottle_rewrites_are_rejected(self):
        rewards = records()
        item = next(name for name, row in ITEM_DATA.items()
                    if row.get("bottle_item") == "BlueFire" and row.get("pouch_special") == "NotPushToPouch")
        rewards[0].update(local_item=item, native_actor=ITEM_DATA[item]["actor"])
        for wrong in ("actor", "content", "refusal", "success", "tail", "unhook", "name"):
            flow = _flow(native_no_dupe_shop(self.before))
            nodes = {event.name: event for event in flow.flowchart.events}
            if wrong == "actor":
                nodes["OOTRRNoDupeIs186_3"].data.params.data["Value"] = "UnreviewedBottle"
            elif wrong == "content":
                nodes["OOTRRNoDupeHas186_3"].data.params.data["BottleItem"] = 4
            elif wrong == "refusal":
                nodes["OOTRRNoDupeHas186_3"].data.cases[0] = make_index(nodes["Event240"])
            elif wrong == "success":
                nodes["OOTRRNoDupeHas186_3"].data.cases[1] = make_index(nodes["Event333"])
            elif wrong == "tail":
                nodes["OOTRRNoDupeIs186_10"].data.cases[1] = make_index(nodes["OOTRRNoDupeIs186_0"])
            elif wrong == "unhook":
                nodes["Event325"].data.cases[0] = make_index(nodes["Event240"])
            else:
                nodes["OOTRRNoDupeIs186_3"].name = "OOTRRNoDupeUnknown"
            stream = io.BytesIO(); self.assertTrue(flow.write(stream))
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                patch_shop_flow(stream.getvalue(), rewards, pouch_raw=native_flow())

    def test_local_trap_preloads_its_flow_for_every_keeper_conversation(self):
        """An ice trap on a shelf must not leave unrelated shop talks waiting."""
        from types import SimpleNamespace
        from unittest import mock
        from oot_rando.formats import byml_codec
        from oot_rando.patching import event_info
        from ootrr_triforce import shop_events
        from ootrr_triforce.medallions import REST
        from ootrr_triforce.story_fixes import ANALYZED, SETTINGS

        def chart(name, entry, calls=()):
            flow = EventFlow(); flow.name = name
            flow.flowchart = Flowchart(); flow.flowchart.name = name
            actor = Actor(); actor.identifier = ActorIdentifier("GameSystemActor")
            actor.params = Container(); actor.params.data = {"EventMemberCreateMethod": 0}
            flow.flowchart.actors.append(actor)
            stream = io.BytesIO(); self.assertTrue(flow.write(stream))
            editor = FlowEditor(stream.getvalue(), name)
            node = editor.action("Root", "GameSystemActor", "EventTriggerRequestAutoSave", None)
            for number, (target, called) in enumerate(calls):
                call = editor.subflow("Call" + str(number), target, called, None)
                link(call, node); node = call
            point = EntryPoint(entry); point.main_event = make_index(node)
            editor.chart.entry_points.append(point)
            return editor.write(name)[0]

        def row(name, flow, entry):
            return {"__RowId": name, "FlowchartFileName": "Work/Event/EventFlow/" + flow + ".evfc", "EntryPointName": entry}

        trap = "Ice Trap"
        rewards = [{**records()[0], "local_item": trap, "native_actor": ITEM_DATA[trap]["actor"]}]
        table = lambda rows: byml_codec.dump(dict(version=7, endian="<", root=rows))
        resources = {
            "Pack/ZsDic.pack.zs": b"dictionary", REST: b"table",
            FLOW_PATH: native_shop(), shop_events.POUCH_FLOW_PATH: native_flow(),
            event_info.flow_path("Dm_SY_GetInEvent"): chart("Dm_SY_GetInEvent", "AP_IceTrap", (("ActionGuide", "Guide"),)),
            event_info.flow_path("ActionGuide"): chart("ActionGuide", "Guide"),
            event_info.flow_path("KeeperA"): chart("KeeperA", "Talk", (("DisplayShop", "Root_Buy"),)),
            event_info.flow_path("KeeperB"): chart("KeeperB", "Talk", (("DisplayShop", "Root_Buy"),)),
            event_info.flow_path("Bystander"): chart("Bystander", "Talk"),
            SETTINGS: table([row("KeeperA_T", "KeeperA", "Talk"), row("KeeperB_T", "KeeperB", "Talk"),
                             row("Bystander_T", "Bystander", "Talk")]),
            ANALYZED: table([{"SubFlowList": ["DisplayShop"], "__RowId": "KeeperA_T"},
                             {"SubFlowList": ["ActionGuide", "DisplayShop", "Dm_SY_GetInEvent"], "__RowId": "KeeperB_T"},
                             {"SubFlowList": ["ActionGuide"], "__RowId": "Bystander_T"}]),
        }
        plain = SimpleNamespace(decode=lambda frame: frame, encode=lambda raw, frame: raw)
        grown = {}

        def grow(raw, growth):
            grown.update(growth); return raw, {}

        with tempfile.TemporaryDirectory() as temporary, \
                mock.patch.object(shop_events, "Codec", return_value=plain), \
                mock.patch("oot_rando.game.resource_allocations.grow_resources", grow):
            game, stage = Path(temporary) / "game", Path(temporary) / "stage"
            for relative, content in resources.items():
                path = game / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            result = prepare_shop_events(game, stage, rewards)
            written = {path.relative_to(stage).as_posix() for path in stage.rglob("*") if path.is_file()}
            self.assertEqual(written, {FLOW_PATH, ANALYZED, REST})
            self.assertIn(ANALYZED, grown)
            lists = {item["__RowId"]: list(item["SubFlowList"])
                     for item in byml_codec.load((stage / ANALYZED).read_bytes())["root"]}
            self.assertEqual(lists, {"KeeperA_T": ["ActionGuide", "DisplayShop", "Dm_SY_GetInEvent"],
                                     "KeeperB_T": ["ActionGuide", "DisplayShop", "Dm_SY_GetInEvent"],
                                     "Bystander_T": ["ActionGuide"]})
            self.assertEqual(result["preloads"], 1)
            # A room without an external shop recipe keeps the native metadata.
            other = Path(temporary) / "other"
            self.assertEqual(prepare_shop_events(game, other, records())["preloads"], 0)
            self.assertFalse((other / ANALYZED).exists())

    def test_real_resources_only_write_flow_and_rest_in_temporary_stage(self):
        game = Path(os.environ.get("OOTRR_ROMFS", ""))
        if not (game / "Pack/ZsDic.pack.zs").is_file(): self.skipTest("Set OOTRR_ROMFS for the read-only resource check")
        before = {path: hashlib.sha256((game/path).read_bytes()).digest() for path in (FLOW_PATH, "Pack/ZsDic.pack.zs")}
        effective = Path(os.environ.get("OOTRR_MOD_ROMFS", ""))
        from ootrr_triforce.medallions import REST
        originals = {effective / relative: hashlib.sha256((effective / relative).read_bytes()).digest()
                     for relative in (FLOW_PATH, REST) if (effective / relative).is_file()}
        argv0 = sys.argv[0]
        try:
            sys.argv[0] = str(ROOT / "dist/Client-OOT-Remake.pyz")
            with tempfile.TemporaryDirectory() as temporary:
                for path in originals:
                    target = Path(temporary) / path.relative_to(effective)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, target)
                result = prepare_shop_events(game, Path(temporary), records())
                self.assertEqual(result["purchases"], 2)
                written = {path.relative_to(temporary).as_posix() for path in Path(temporary).rglob("*") if path.is_file()}
                self.assertEqual(written, {FLOW_PATH, REST})
        finally:
            sys.argv[0] = argv0
        self.assertEqual(before, {path: hashlib.sha256((game/path).read_bytes()).digest() for path in before})
        self.assertEqual(originals, {path: hashlib.sha256(path.read_bytes()).digest() for path in originals})


if __name__ == "__main__":
    unittest.main()
