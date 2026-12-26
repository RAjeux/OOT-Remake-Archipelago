"""Exercise the final Triforce receipt graph with a synthetic native pouch."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
sys.path.insert(0, str(ROOT / "tests"))
from oot_rando.formats import byml_codec as by
from oot_rando.patching import chest_flags, event_info
from oot_rando.patching.progressive import FlowEditor
from ootrr_triforce import quick_receipts as quick
from ootrr_triforce.catalog import ITEM_DATA, ITEM_IDS
from ootrr_triforce.native_presentations import AMMO_BAGS, PRESENTER_NAME, receipt_style
from ootrr_triforce.receipt_events import FLOW_NAME, FLOW_PATH, build_presented_receipts, event_name
from test_presented_receipts import (SceneRun, CURSOR, TOKEN, native_flow, native_ground_camera,
                                     native_presenter)


class QuickReceipts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.info = json.loads((ROOT / "tests/fixtures/pouch-presentation-info.json").read_bytes())["actors"]
        cls.raw, presenter, cls.regular = build_presented_receipts(
            native_flow(), native_presenter(), TOKEN, native_info=cls.info, ground_raw=native_ground_camera())
        cls.flow, cls.entries, cls.background = quick.build_flow(cls.raw, TOKEN, cls.info)
        cls.charts = {FLOW_NAME: FlowEditor(cls.flow, "quick").chart,
                      PRESENTER_NAME: FlowEditor(presenter, "presenter").chart}
        cls.presenter = presenter

    def deliver(self, item, prefix, owned=None):
        run = SceneRun(self.charts, owned=owned)
        trace = run.run(FLOW_NAME, prefix + str(ITEM_IDS[item]))
        ack = [i for i, (action, params) in enumerate(trace)
               if action == "EventTriggerAddOrSubGameDataInt" and params.get("GameDataName") == CURSOR]
        self.assertEqual(len(ack), 1)
        self.assertEqual(trace[ack[0]][1], {"GameDataName": CURSOR, "Index": -1, "Value": 1})
        saves = [i for i, (action, _) in enumerate(trace) if action == "EventTriggerRequestAutoSave"]
        self.assertEqual(len(saves), int(prefix != quick.QUIET or item == "Ice Trap"))
        self.assertTrue(all(i > ack[0] for i in saves))
        return trace[:ack[0]], trace[ack[0] + 1:]

    def test_whole_catalogue_uses_identical_effects_with_and_without_final_save(self):
        self.assertEqual(len(self.entries), 2 * len(ITEM_IDS))
        bags = {bag for family in AMMO_BAGS.values() for bag in family}
        for item, metadata in ITEM_DATA.items():
            with self.subTest(item=item):
                effects, _ = self.deliver(item, quick.QUIET, bags.copy())
                last, _ = self.deliver(item, quick.LAST, bags.copy())
                self.assertEqual(effects, last)
                self.assertTrue(effects)
                self.assertFalse(any(action in {"FixtureNativeModel", "FixtureItemWindow", "EventTalk",
                    "EventTriggerSetForGetWindow", "EventTriggerRequestOpenPickUpWindow",
                    "EventPlayerPlayASForFlowchart", "EventTriggerCameraSavePoint"} for action, _ in effects))
                if metadata.get("mode") == "trap":
                    self.assertEqual(effects, [("FixtureNativeIceTrap", {})])
                if metadata["actor"] in AMMO_BAGS:
                    self.assertEqual(self.deliver(item, quick.QUIET)[0], [])

    def test_progressive_and_heart_effects(self):
        owned = set()
        tiers = ITEM_DATA["Progressive Hookshot"]["tiers"]
        for actor in (*tiers, tiers[-1]):
            effects, _ = self.deliver("Progressive Hookshot", quick.QUIET, owned)
            self.assertEqual([p["Actor"] for a, p in effects if a == "EventTriggerAddOrRemovePouchContent"], [actor])
        for item in ("Heart Container", "Piece of Heart"):
            effects, _ = self.deliver(item, quick.LAST)
            self.assertEqual([p["IsGetEvent"] for a, p in effects if a == "EventTriggerAddOrRemovePouchContent"], [False])
            self.assertNotIn("EventTriggerRecoverByCureItem", dict(effects))

    def test_regular_pickups_and_short_gets_never_take_control(self):
        for item, data in ITEM_DATA.items():
            entry = event_name(ITEM_IDS[item])
            background = receipt_style(data, self.info) in ("pickup", "medium")
            self.assertEqual(entry in self.background, background)
            if background:
                before, after = self.deliver(item, "OOTRR_APReceive_")
                self.assertFalse({"FixtureNativeModel", "EventTalk", "FixtureItemWindow",
                                  "EventPlayerPlayASForFlowchart"}.intersection(dict(before + after)))
        for item in ("Rupees (5)", "Gold Skulltula Token"):
            _, after = self.deliver(item, "OOTRR_APReceive_")
            self.assertIn("EventTriggerRequestOpenPickUpWindow", dict(after))

    @event_info.analysis_scope()
    def test_registration_matches_effects_and_keeps_real_traps(self):
        settings, analyzed = chest_flags.EVENT_SETTINGS, chest_flags.ANALYZED
        tables = {}
        for path in (settings, analyzed):
            root = [{"__RowId": name, "EntryPointName": name,
                     "FlowchartFileName": "Work/Event/EventFlow/GetPouchContent.evfc",
                     "EventSettingComponentList": "native"} for name in ("Dm_SY_Get", *self.regular.values())]
            tables[path] = by.dump(dict(version=7, endian="<", root=root))
        tables[event_info.flow_path(PRESENTER_NAME)] = self.presenter
        changed = {FLOW_PATH: self.flow}
        quick._register(changed, tables.__getitem__, self.entries, self.background)
        settings, analyzed = [{row["__RowId"]: row for row in by.load(changed[path])["root"]}
                              for path in (settings, analyzed)]
        for name in self.background:
            self.assertEqual(settings[name]["EventSettingComponentList"], quick.background.EVENT_COMPONENTS)
            self.assertEqual(settings[name]["EventSoundSetting"], quick.background.EVENT_SOUND)
            self.assertEqual(analyzed[name]["SubFlowList"], [FLOW_NAME])
            self.assertFalse(analyzed[name]["IsPlayerWarpFirstFrame"])
        for prefix in (quick.LAST, quick.QUIET):
            name = prefix + str(ITEM_IDS["Ice Trap"])
            self.assertEqual(settings[name]["EventSettingComponentList"], "native")
            self.assertEqual(settings[name]["EntryPointName"], name)

    def test_wrong_room_and_already_patched_graph_are_rejected(self):
        for flow, token in ((self.raw, "f" * 64), (self.flow, TOKEN)):
            with self.assertRaises(ValueError):
                quick.build_flow(flow, token, self.info)


if __name__ == "__main__":
    unittest.main()
