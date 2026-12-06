"""The skipped bridge scene must collect Saria's assigned AP source exactly once."""
import copy
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
from evfl.common import Argument
from evfl.actor import Actor
from evfl.common import ActorIdentifier
from evfl.entry_point import EntryPoint
from evfl.event import SubFlowEvent
from evfl.util import make_index
from oot_rando.patching.event_info import reachable
from oot_rando.formats import byml_codec
from oot_rando.patching import chest_flags
from oot_rando.patching.progressive import FlowEditor, link
from ootrr_triforce import network_flows
from ootrr_triforce.catalog import ITEM_DATA
from ootrr_triforce.receipt_events import DUNGEONS
from test_network_flows import editor
from test_network_rewards import callbacks
from test_receipt_registration import IdentityCodec
from test_restoration import reward
from test_skull_events import Pickup

LOCATION = "LW Gift from Saria"
BRIDGE = "Event/EventFlow/Goto_HyruleCastle.bfevfl.zs"
SHORT = "Event/EventFlow/Dm_Kokiri_0155.bfevfl.zs"
POUCH = "Event/EventFlow/GetPouchContent.bfevfl.zs"
ENTRY = "KokiriForest_ArriveLostWood"


def add_entry(out, name, first):
    point = EntryPoint(name)
    point.main_event = make_index(first)
    out.chart.entry_points.append(point)
    return point


def bridge(donor="Rupees (20)", *, skipped=True, malformed=False):
    out = editor("Goto_HyruleCastle")
    system = Actor()
    system.identifier = ActorIdentifier("EventSystemActor")
    out.chart.actors.append(system)
    after = out.action("NativeCleanup", "GameDataActor", "EventTriggerSetGameDataBool",
                       {"GameDataName": "Native.AfterBridge", "Value": True, "Index": -1})
    if not skipped:
        transition = out.action("NativeTransition", "EventSystemActor", "EventTransition",
                                {"EventName": "Dm_Kokiri_0155"})
        link(transition, after)
        add_entry(out, ENTRY, transition)
        return out.write("Native bridge scene fixture")[0]
    metadata = ITEM_DATA[donor]
    tiered = metadata["mode"] == "tiers"
    continuation, presentation = after, "GetInEvent_NotTurn_NotNpc"
    if metadata["mode"] == "generic":
        text = Actor()
        text.identifier = ActorIdentifier("SystemTextNPC")
        out.chart.actors.append(text)
        dungeon = DUNGEONS[metadata["dungeon"]]
        continuation = out.action("Key204", "SystemTextNPC", "EventTalk",
                                  {"MessageId": "EventFlowMsg/Dm_SY_Get:OOTRR_SmallKey_" + dungeon})
        link(continuation, after)
        writes = [("EventTriggerAddOrSubGameDataInt", "SmallKeyNum", 1),
                  ("EventTriggerAddOrSubGameDataInt", "SmallKeyTotalNum", 1),
                  ("EventTriggerSetGameDataBool", "IsGetSmallKeyOnce", True)]
        for i, (action, member, value) in reversed(list(enumerate(writes))):
            node = out.action("Key" + str(201 + i), "GameDataActor", action,
                              {"GameDataName": "DungeonInfo." + dungeon + "." + member, "Index": -1, "Value": value})
            link(node, continuation)
            continuation = node
        presentation = "OOTRR_K_" + presentation
    give = out.subflow("Tier1" if tiered else "OOTRRSariaGive", "Dm_SY_GetInEvent", presentation,
                       {"ActorName": ITEM_DATA[donor]["actor"]})
    link(give, continuation)
    if tiered:
        second = out.subflow("Tier2", "Dm_SY_GetInEvent", "GetInEvent_NotTurn_NotNpc",
                             {"ActorName": ITEM_DATA[donor]["tiers"][1]})
        link(second, after)
        give = out.switch("OOTRRSariaGive", "GameDataActor", "EventQueryCheckIsGet",
                          {"ActorName": ITEM_DATA[donor]["actor"]}, second, give)
    first = give
    for i, scene in enumerate(("Dm_Kokiri_0155", "Dm_Kokiri_0150")):
        flag = out.action("OOTRRSariaGivePlayed" + str(i), "GameDataActor", "EventTriggerSetGameDataBool",
                          {"GameDataName": "HavePlayedEvent." + scene, "Value": not malformed, "Index": -1})
        link(flag, first)
        first = flag
    add_entry(out, ENTRY, first)
    return out.write("Skipped bridge fixture")[0]


def short_scene():
    out = editor("Dm_Kokiri_0155")
    give = out.action("Event68", "PouchSystemActor", "EventTriggerAddOrRemovePouchContent",
                      {"Actor": "Item_Ocarina_Fairy", "Num": 1})
    show = out.subflow("Event77", "GetPouchContent", "DisplayGetByActorName",
                       {"ActorName": "Item_Ocarina_Fairy"})
    link(show, give)
    add_entry(out, "EntryPoint0", show)
    add_entry(out, "C01", show)
    return out.write("Saria short scene fixture")[0]


def presenter():
    out = editor("Dm_SY_GetInEvent")
    give = out.subflow("NativeGive", "GetPouchContent", "GetPouchContent",
                      {"ActorName": Argument("ActorName"), "IsGetInEvent": False,
                       "IsShowNumDisplay": True, "IsTreasureBox": False})
    add_entry(out, "GetInEvent_NotTurn_NotNpc", give)
    return out.write("Native handover fixture")[0]


def restable(paths):
    rows = sorted((zlib.crc32(path.removesuffix(".zs").encode()), 1048576) for path in paths)
    return b"RESTBL" + struct.pack("<IIII", 1, 160, len(rows), 0) + b"".join(struct.pack("<II", *row) for row in rows)


def document(rows):
    return byml_codec.dump({"root": rows, "endian": "<", "version": 7})


class SariaBridgeTests(unittest.TestCase):
    def prepare(self, item="Bomb Bag", local=True, *, skipped=True, malformed=False, donor="Rupees (20)"):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        romfs, mod = Path(temporary.name) / "game", Path(temporary.name) / "Archipelago/romfs"
        pouch, records, effects = callbacks({LOCATION: reward(item, local)})
        records[0]["generated_item"] = donor
        files = {BRIDGE: bridge(donor, skipped=skipped, malformed=malformed), SHORT: short_scene(),
                 POUCH: pouch, "Event/EventFlow/Dm_SY_GetInEvent.bfevfl.zs": presenter(),
                 "Pack/ZsDic.pack.zs": b"fixture",
                 chest_flags.EVENT_SETTINGS: document([{"__RowId": ENTRY, "EntryPointName": ENTRY,
                     "FlowchartFileName": "Work/Event/EventFlow/Goto_HyruleCastle.evfc"}]),
                 chest_flags.ANALYZED: document([{"__RowId": ENTRY, "SubFlowList": ["Dm_SY_GetInEvent"],
                     "IsPlayerWarpFirstFrame": False}, {"__RowId": "AP_QuietRestore", "SubFlowList": ["GetPouchContent"]}]),
                 network_flows.REST: restable([BRIDGE, SHORT, chest_flags.ANALYZED])}
        for path, data in files.items():
            target = romfs / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        mod.mkdir(parents=True)
        with patch.object(network_flows, "Codec", IdentityCodec):
            network_flows.prepare_flow_rewards(romfs, mod, records, {}, effects)
        return romfs, mod, records[0], effects

    def run_sources(self, romfs, mod):
        charts = {}
        for path in (BRIDGE, SHORT, POUCH, "Event/EventFlow/Dm_SY_GetInEvent.bfevfl.zs"):
            target = mod / path
            charts[Path(path).name.removesuffix(".bfevfl.zs")] = (target if target.is_file() else romfs / path).read_bytes()
        # Both authored short-scene display and handover use this native alias.
        pouch = FlowEditor(charts["GetPouchContent"], "fixture native alias")
        add_entry(pouch, "GetPouchContentByActorName", next(p.main_event.v for p in pouch.chart.entry_points if p.name == "GetPouchContent"))
        add_entry(pouch, "DisplayGetByActorName", None)
        charts["GetPouchContent"] = pouch.write("fixture aliases")[0]
        return Pickup(charts)

    def test_normal_preparation_collects_assigned_local_or_foreign_reward_once_across_both_routes(self):
        for item, local in (("Bomb Bag", True), ("Bow", True), ("Small Key (Spirit Temple)", True),
                            ("Rupees (5)", False)):
            with self.subTest(item=item, local=local):
                romfs, mod, record, _ = self.prepare(item, local)
                run = self.run_sources(romfs, mod)
                run.call(ENTRY, {}, "Goto_HyruleCastle")
                self.assertTrue(run.values.get(record["flag_name"]), "The real bridge route must commit the AP source.")
                self.assertTrue(run.values.get("Native.AfterBridge"))
                trace = copy.deepcopy(run.trace)
                run.call("EntryPoint0", {}, "Dm_Kokiri_0155")
                run.call(ENTRY, {}, "Goto_HyruleCastle")
                later = run.trace[len(trace):]
                self.assertFalse(any(command == "EventTriggerAddOrRemovePouchContent" for command, _ in later))
                grants = [args["Actor"] for command, args in trace if command == "EventTriggerAddOrRemovePouchContent"]
                self.assertNotIn("TBox_Rupee_Red", grants, "The native donor must never survive replacement.")
                if local and item == "Small Key (Spirit Temple)":
                    self.assertEqual(run.values["DungeonInfo.SpiritTemple.SmallKeyTotalNum"], 1)
                if not local:
                    self.assertEqual(grants, [record["actor"]], "A foreign source grants only its location token.")
                self.assertFalse(any(str(args.get("GameDataName", "")).startswith("Archipelago.ReceivedIndex.") for _, args in run.trace))

    def test_retains_native_transition_when_long_scene_is_enabled(self):
        romfs, mod, record, _ = self.prepare(skipped=False)
        self.assertFalse((mod / BRIDGE).exists(), "A native scene transition already reaches the adapted short scene.")

    def test_existing_short_scene_completion_also_deduplicates_the_bridge(self):
        romfs, mod, record, _ = self.prepare("Rupees (5)", False)
        run = self.run_sources(romfs, mod)
        run.call("EntryPoint0", {}, "Dm_Kokiri_0155")
        self.assertTrue(run.values.get(record["flag_name"]))
        before = len(run.trace)
        run.call(ENTRY, {}, "Goto_HyruleCastle")
        self.assertTrue(run.values.get("Native.AfterBridge"))
        self.assertFalse(any(command == "EventTriggerAddOrRemovePouchContent" for command, _ in run.trace[before:]))

    def test_rooms_without_a_saria_ap_source_require_no_resources_or_changes(self):
        self.assertEqual(network_flows.prepare_saria_bridge_reward("missing-base", "missing-stage", []),
                         {"changed": False})

    def test_refuses_a_malformed_bridge_instead_of_silently_preparing_untracked_grants(self):
        with self.assertRaisesRegex(ValueError, "Saria.*bridge|bridge.*Saria"):
            self.prepare(malformed=True)

    def test_progressive_donor_is_replaced_as_a_whole(self):
        romfs, mod, record, _ = self.prepare("Bomb Bag", donor="Bow")
        run = self.run_sources(romfs, mod)
        run.call(ENTRY, {}, "Goto_HyruleCastle")
        self.assertTrue(run.values.get(record["flag_name"]))
        self.assertIn("Item_BombBag_Small", run.held)
        self.assertNotIn("Weapon_Range_Bow", run.held)

    def test_native_dungeon_donor_credit_and_message_are_suppressed_for_a_foreign_assignment(self):
        romfs, mod, record, _ = self.prepare("Rupees (5)", False, donor="Small Key (Spirit Temple)")
        run = self.run_sources(romfs, mod)
        run.call(ENTRY, {}, "Goto_HyruleCastle")
        self.assertTrue(run.values.get(record["flag_name"]))
        self.assertNotIn("DungeonInfo.SpiritTemple.SmallKeyTotalNum", run.values)
        self.assertFalse(any(command == "EventTalk" for command, _ in run.trace))

    def test_retrofits_an_old_prepared_copy_and_preserves_existing_callbacks_and_recovery_metadata(self):
        romfs, mod, record, _ = self.prepare("Rupees (5)", False)
        # Reproduce the released layout: AP-adapted short scene and pouch,
        # but an unadapted bridge and its original preload metadata.
        for path in (BRIDGE, chest_flags.ANALYZED):
            (mod / path).write_bytes((romfs / path).read_bytes())
        unchanged = {path: ((mod / path) if (mod / path).is_file() else romfs / path).read_bytes()
                     for path in (SHORT, POUCH)}
        with patch.object(network_flows, "Codec", IdentityCodec):
            report = network_flows.prepare_saria_bridge_reward(romfs, mod, [record])
        self.assertTrue(report["changed"])
        self.assertEqual(report["preloads"], 1)
        self.assertTrue(report["allocations"])
        rows = {row["__RowId"]: row for row in byml_codec.load((mod / chest_flags.ANALYZED).read_bytes())["root"]}
        self.assertEqual(rows["AP_QuietRestore"], {"__RowId": "AP_QuietRestore", "SubFlowList": ["GetPouchContent"]})
        self.assertTrue({"Dm_SY_GetInEvent", "GetPouchContent"} <= set(rows[ENTRY]["SubFlowList"]))
        run = self.run_sources(romfs, mod)
        run.call(ENTRY, {}, "Goto_HyruleCastle")
        self.assertTrue(run.values.get(record["flag_name"]))
        for path, before in unchanged.items():
            self.assertEqual(before, ((mod / path) if (mod / path).is_file() else romfs / path).read_bytes())
        files = {path.relative_to(mod): path.read_bytes() for path in mod.rglob("*") if path.is_file()}
        with patch.object(network_flows, "Codec", IdentityCodec):
            self.assertFalse(network_flows.prepare_saria_bridge_reward(romfs, mod, [record])["changed"])
        self.assertEqual(files, {path.relative_to(mod): path.read_bytes() for path in mod.rglob("*") if path.is_file()})

    def test_repairing_prepared_copy_is_idempotent_and_preserves_receipt_and_source_callbacks(self):
        romfs, mod, record, _ = self.prepare()
        files = {path.relative_to(mod): path.read_bytes() for path in mod.rglob("*") if path.is_file()}
        with patch.object(network_flows, "Codec", IdentityCodec):
            report = network_flows.prepare_saria_bridge_reward(romfs, mod, [record])
        self.assertFalse(report["changed"])
        self.assertEqual(files, {path.relative_to(mod): path.read_bytes() for path in mod.rglob("*") if path.is_file()})
        chart = FlowEditor((mod / BRIDGE).read_bytes(), "prepared bridge").chart
        entry = next(p for p in chart.entry_points if p.name == ENTRY)
        indices = {chart.events.index(e) for e in reachable(entry.main_event.v)
                   if isinstance(e.data, SubFlowEvent) and e.name.startswith(network_flows.PREFIX)}
        self.assertTrue(indices <= set(entry._sub_flow_event_indices))


if __name__ == "__main__":
    unittest.main()
