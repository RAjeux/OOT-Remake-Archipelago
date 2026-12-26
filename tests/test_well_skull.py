"""Exercise the Like Like cage and the Spirit Temple fence in synthetic maps."""
import copy
import itertools
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
sys.path.insert(0, str(ROOT / "tests"))
from oot_rando.formats import byml_codec as byml
from oot_rando.formats.inspect_resources import sarc
from ootrr_triforce.catalog import ITEM_IDS
from ootrr_triforce.network_containers import presence_expression
from ootrr_triforce.network_catalog import SOURCES, murmur3
from ootrr_triforce.network_rewards import source_records
from ootrr_triforce.well_skull import (BANC, DATA, DONOR, DROP_PARAM, EMPTY_SUB, EMPTY_TABLE,
                                       FENCE, LOCATION, PACK, REST, TOKEN_TABLE, WELL, patch_banc,
                                       patch_drop_pack, patch_gamedata, prepare_wall_skulls, prepare_well_skull)
from test_network_containers import expression_value, gamedata, record_of


CAGE = 3889761319471426870
WEB = 508250349860857127
PICKUP = "Obj_AP_0123456789ab_GH"
GATE = presence_expression("Archipelago.Source.7303817", {
    "FlagName": "IsGoldSkullDead.IsGoldSkullDead_3889761319471426870",
    "IsCheckLazy": False, "IsNegation": False,
})


def _byml(root):
    return byml.dump({"version": 7, "endian": "<", "root": root})


def _packs():
    pack = byml.build_sarc({
        DROP_PARAM: _byml({"DropTableResourceList": [TOKEN_TABLE], "Other": "preserve"}),
        "AI/already_modified.ainb": b"seed difficulty",
        "Drop/DropTable/DropTable_Token_Gold.game__drop__DropTable.bgyml": b"real token",
    })
    donor = byml.build_sarc({
        EMPTY_TABLE: _byml({"DropTableName": "None", "SubTableList": [
            "Work/Drop/DropSubTable/DropTable_None.game__drop__DropSubTable.gyml"]}),
        EMPTY_SUB: _byml({"Items": []}),
    })
    return pack, donor


def _table(*paths):
    paths = (*paths, PACK, DROP_PARAM)
    return b"RESTBL" + struct.pack("<IIII", 1, 160, len(paths), 0) + b"".join(
        struct.pack("<II", zlib.crc32(path.removesuffix(".zs").encode()), 8192) for path in paths)


def cage_actor():
    # Hand-written placement fields with a synthetic, per-room reward identity.
    return {
        "Gyaml": "Enemy_Skulltula_Gold",
        "Hash": byml.U64(CAGE),
        "Phive": {"Placement": {"ID": byml.U64(CAGE)}},
        "Dynamic": {"DefaultDungeonRoomIndex": 7, "Drop__DropActor": PICKUP},
        "Presence": {"FlagName": "Archipelago.Source.7303817", "IsCheckLazy": False, "IsNegation": True},
        "Rotate": [0.0, -1.570796251296997, 1.5707963705062866],
        "SRTHash": byml.U32(2818863747),
        "Translate": [31.99060821533203, 104.80044555664062, -14.920162200927734],
    }


def banc(cage):
    web = {
        "Gyaml": "Land_SkulltulaGold_SpiderWeb_A_01", "Bakeable": True,
        "Hash": byml.U64(WEB), "Phive": {"Placement": {"ID": byml.U64(WEB)}},
        "Rotate": [0.0, -1.570796251296997, 1.5707963705062866],
        "SRTHash": byml.U32(380042843),
        "Translate": [32.28885269165039, 104.80044555664062, -14.848580360412598],
    }
    actors = [web]
    for key, room, location in ((7460556442932201772, 5, 7303816), (12165938013608963606, 4, 7303818)):
        actors.append({
            "Gyaml": "Enemy_Skulltula_Gold", "Hash": byml.U64(key),
            "Dynamic": {"DefaultDungeonRoomIndex": room, "Drop__DropActor": f"Obj_AP_{room:012x}_GH"},
            "Presence": {"FlagName": f"Archipelago.Source.{location}", "IsCheckLazy": False, "IsNegation": True},
        })
    actors.insert(1, cage)
    pair = [byml.U64(WEB), byml.U64(CAGE)]
    return byml.dump({"version": 7, "endian": "<", "root": {
        "Actors": actors, "SimultaneousGroups": [pair], "FarDeleteGroups": [pair],
        "AiGroups": [{"References": [{"Reference": key} for key in pair]}],
    }})


class WellSkullBancTests(unittest.TestCase):
    def test_only_the_cage_drop_becomes_a_separate_conditional_pickup(self):
        for identity in (PICKUP, "Obj_AP_97fedcba4321_GH"):
            with self.subTest(identity=identity):
                cage = cage_actor()
                cage["Dynamic"]["Drop__DropActor"] = identity
                raw = banc(cage)
                patched = patch_banc(raw)
                self.assertEqual(patch_banc(patched), patched)
                before, after = byml.load(raw), byml.load(patched)
                actors = after["root"]["Actors"]
                self.assertEqual(len(actors), len(before["root"]["Actors"]) + 1)
                self.assertEqual(len({a["Hash"] for a in actors}), len(actors))
                pickup, = [a for a in actors if a["Gyaml"] == identity]
                self.assertIsInstance(pickup["Hash"], byml.U64)
                self.assertEqual(pickup["Phive"]["Placement"]["ID"], pickup["Hash"])
                self.assertEqual(pickup["Dynamic"]["DefaultDungeonRoomIndex"], 7)
                self.assertEqual(pickup["Presence"]["FlagName"], GATE)
                self.assertIs(pickup["Presence"]["IsNegation"], False)
                self.assertIs(pickup["Presence"]["IsCheckLazy"], False)
                # The cage wall is on the +X side. Keep the pickup in front
                # of the wall and near the original boomerang target.
                x, y, z = pickup["Translate"]
                sx, sy, sz = cage["Translate"]
                self.assertTrue(sx - 1.0 < x < sx)
                self.assertLess(abs(y - sy), 0.5)
                self.assertLess(abs(z - sz), 0.5)
                # All other placements, target transform, AP gate and group links must survive.
                actors.remove(pickup)
                expected = next(a for a in before["root"]["Actors"] if a["Hash"] == CAGE)
                del expected["Dynamic"]["Drop__DropActor"]
                expected["Dynamic"]["Drop__DropTable"] = "None"
                self.assertEqual(after, before)

    def test_existing_actor_with_pickup_hash_is_never_overwritten(self):
        raw = banc(cage_actor())
        patched = byml.load(patch_banc(raw))
        pickup, = [a for a in patched["root"]["Actors"] if a["Gyaml"] == PICKUP]
        conflict = byml.load(raw)
        conflict["root"]["Actors"].append({
            "Gyaml": "Obj_Pot_A_08", "Hash": pickup["Hash"],
            "Dynamic": {"DefaultDungeonRoomIndex": 7},
            "Phive": {"Placement": {"ID": pickup["Hash"]}},
            "Translate": [21.125, 100.0, -12.1875],
        })
        with self.assertRaises(ValueError):
            patch_banc(byml.dump(conflict))

    def test_same_room_and_reward_on_a_different_actor_do_not_trigger_the_patch(self):
        actor = cage_actor()
        actor["Hash"] = actor["Phive"]["Placement"]["ID"] = byml.U64(CAGE + 1)
        raw = banc(actor)
        self.assertEqual(patch_banc(raw), raw)

    def test_vanilla_and_non_ap_rewards_are_untouched(self):
        for reward in (None, "Obj_Token_Gold"):
            with self.subTest(reward=reward):
                actor = cage_actor()
                actor.pop("Presence")
                if reward is None:
                    del actor["Dynamic"]["Drop__DropActor"]
                else:
                    actor["Dynamic"]["Drop__DropActor"] = reward
                raw = banc(actor)
                self.assertEqual(patch_banc(raw), raw)

    def test_ap_reward_requires_the_gold_skulltula_and_its_own_presence_gate(self):
        cage = cage_actor()
        for field, value in (("Gyaml", "Enemy_Skulltula"), ("Presence", None),
                             ("Presence", dict(cage["Presence"], FlagName="Archipelago.Source.7303816")),
                             ("Presence", dict(cage["Presence"], IsNegation=False))):
            with self.subTest(field=field, value=value):
                actor = copy.deepcopy(cage)
                if value is None:
                    del actor[field]
                else:
                    actor[field] = value
                with self.assertRaises(ValueError):
                    patch_banc(banc(actor))

    def test_unexpected_room_is_never_rewritten(self):
        actor = cage_actor()
        actor["Dynamic"]["DefaultDungeonRoomIndex"] = 6
        with self.assertRaises(ValueError):
            patch_banc(banc(actor))

    def test_explicit_reward_rejects_another_room_before_and_after_patching(self):
        raw = banc(cage_actor())
        patched = patch_banc(raw, PICKUP)
        self.assertEqual(patch_banc(patched, PICKUP), patched)
        for data in (raw, patched):
            with self.assertRaises(ValueError):
                patch_banc(data, "Obj_AP_97fedcba4321_GH")

    def test_repatch_rejects_a_pickup_whose_presence_gate_was_removed(self):
        doc = byml.load(patch_banc(banc(cage_actor())))
        pickup, = [a for a in doc["root"]["Actors"] if a["Gyaml"] == PICKUP]
        del pickup["Presence"]
        with self.assertRaises(ValueError):
            patch_banc(byml.dump(doc))


def well_data():
    raw = gamedata([record_of(SOURCES[LOCATION])], existing=True)
    doc = byml.load(raw)
    doc["root"]["Data"]["Bool"].append({
        "Hash": byml.U32(57481597), "DefaultValue": False, "ResetTypeValue": 25, "SaveFileIndex": -1,
    })
    return doc


class WellSkullPresenceTests(unittest.TestCase):
    def test_only_visible_after_kill_until_first_pickup_without_changing_saved_data(self):
        doc = well_data()
        raw = patch_gamedata(byml.dump(doc), PICKUP)
        self.assertEqual(patch_gamedata(raw, PICKUP), raw)
        result = byml.load(raw)
        gate, = result["root"]["Data"]["BoolExp"]
        self.assertEqual(gate["Hash"], murmur3(GATE))
        self.assertEqual(gate["SaveFileIndex"], -1)
        for dead, collected in itertools.product((False, True), repeat=2):
            self.assertEqual(expression_value(gate, {57481597: dead, 2567329880: collected}),
                             dead and not collected)
        result["root"]["Data"]["BoolExp"].clear()
        self.assertEqual(result, doc)

    def test_missing_flags_persistent_kill_and_hash_collision_are_rejected(self):
        for remove in (-1, -2):
            doc = well_data()
            doc["root"]["Data"]["Bool"].pop(remove)
            with self.assertRaises(ValueError):
                patch_gamedata(byml.dump(doc), PICKUP)
        doc = well_data()
        doc["root"]["Data"]["Bool"][-1]["SaveFileIndex"] = 0
        with self.assertRaises(ValueError):
            patch_gamedata(byml.dump(doc), PICKUP)
        doc = well_data()
        doc["root"]["Data"]["Int"][0]["Hash"] = byml.U32(murmur3(GATE))
        with self.assertRaises(ValueError):
            patch_gamedata(byml.dump(doc), PICKUP)

    def test_legacy_or_inactive_rooms_require_no_resources(self):
        for settings, roster in (({}, {LOCATION: {}}), ({"network_sources": {}}, {LOCATION: {}}),
                                 ({"network_sources": {LOCATION: {}}}, {})):
            self.assertEqual(prepare_well_skull("missing", "missing", settings, roster), {"files": 0})

    def test_prepare_once_for_own_and_foreign_items_and_reuse_cache(self):
        settings = {"network_sources_schema": 2, "network_sources": {LOCATION: SOURCES[LOCATION]}}
        for local in (False, True):
            with self.subTest(local=local), tempfile.TemporaryDirectory() as folder:
                rom = Path(folder) / "game"
                mod = Path(folder) / "Archipelago/romfs"
                item = "Gold Skulltula Token" if local else "Other game's reward"
                roster = {LOCATION: {"item": item, "local": local, "player": "Player",
                                     "item_id": ITEM_IDS.get(item, 1)}}
                pickup = source_records(roster, settings)[0]["pickup"]
                cage = cage_actor()
                cage["Dynamic"]["Drop__DropActor"] = pickup
                table = _table(BANC, DATA)
                pack, donor = _packs()
                for path, content in ((rom / "Pack/ZsDic.pack.zs", b"dictionary"),
                                      (rom / PACK, pack), (rom / DONOR, donor),
                                      (mod / f"Pack/Actor/{pickup}.pack.zs", b"pickup"),
                                      (mod / BANC, banc(cage)), (mod / DATA, byml.dump(well_data())),
                                      (mod / REST, table)):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content)
                with patch("ootrr_triforce.mod_codec.Codec") as codec:
                    codec.return_value.decode.side_effect = lambda value: value
                    codec.return_value.encode.side_effect = lambda value, frame: value
                    self.assertEqual(prepare_well_skull(rom, mod, settings, roster), {"files": 4})
                    self.assertEqual(prepare_well_skull(rom, mod, settings, roster), {"files": 0})
                actors = byml.load((mod / BANC).read_bytes())["root"]["Actors"]
                self.assertEqual(actors[-1]["Gyaml"], pickup)
                self.assertEqual((mod / f"Pack/Actor/{pickup}.pack.zs").read_bytes(), b"pickup")


def metal_fence(pickup=PICKUP):
    enemy = byml.U64(10530233152473742636)
    web = byml.U64(10681691710935270697)
    actors = [
        {"Gyaml": "Enemy_Skulltula_Gold", "Hash": enemy,
         "Phive": {"Placement": {"ID": enemy}},
         "Dynamic": {"DefaultDungeonRoomIndex": 4, "Drop__DropActor": pickup},
         "Presence": {"FlagName": "Archipelago.Source.7303900", "IsCheckLazy": False, "IsNegation": True},
         "Translate": [-9.585224, 107.42215, -55.997498], "Rotate": [1.570796, 0.0, -3.141592]},
        {"Gyaml": "Land_SkulltulaGold_SpiderWeb_A_01", "Hash": web,
         "Translate": [-9.657, 107.422, -56.296]},
        {"Gyaml": "Obj_RupeeToken_Silver", "Hash": byml.U64(42),
         "Translate": [-9.61, 110.11, -56.71]},
    ]
    return byml.dump({"version": 7, "endian": "<", "root": {
        "Actors": actors, "SimultaneousGroups": [[enemy, web]], "FarDeleteGroups": [[enemy, web]],
        "AiGroups": [{"References": [{"Reference": enemy}, {"Reference": web}]}]}})


class SpiritFenceTests(unittest.TestCase):
    def test_real_empty_table_prevents_a_second_token_and_preserves_every_other_drop(self):
        pack, donor = _packs()
        raw, growth = patch_drop_pack(pack, donor)
        self.assertEqual(patch_drop_pack(raw, donor), (raw, 0))
        entries = sarc(raw)
        original = sarc(pack)
        for field in (EMPTY_TABLE, EMPTY_SUB):
            self.assertEqual(entries.pop(field), sarc(donor)[field])
        self.assertEqual(growth, len(entries[DROP_PARAM]) - len(original[DROP_PARAM]))
        param = byml.load(entries.pop(DROP_PARAM))["root"]
        self.assertEqual(param["DropTableResourceList"].pop(),
                         "Work/Drop/DropTable/DropTable_None.game__drop__DropTable.gyml")
        self.assertEqual(param, byml.load(original.pop(DROP_PARAM))["root"])
        self.assertEqual(entries, original)
        broken = sarc(donor)
        broken[EMPTY_SUB] = _byml({"Items": ["extra token"]})
        with self.assertRaises(ValueError):
            patch_drop_pack(pack, byml.build_sarc(broken))
        partial = sarc(raw)
        del partial[EMPTY_TABLE]
        with self.assertRaises(ValueError):
            patch_drop_pack(byml.build_sarc(partial), donor)

    def test_one_fixed_reward_in_front_of_mesh_with_native_groups_unchanged(self):
        source = metal_fence()
        result = patch_banc(source, PICKUP, site=FENCE)
        self.assertEqual(patch_banc(result, PICKUP, site=FENCE), result)
        before, after = byml.load(source), byml.load(result)
        pickup = after["root"]["Actors"].pop()
        self.assertEqual(pickup["Gyaml"], PICKUP)
        self.assertEqual(pickup["Dynamic"]["DefaultDungeonRoomIndex"], 4)
        self.assertEqual(pickup["Presence"], {"FlagName": FENCE.gate, "IsNegation": False, "IsCheckLazy": False})
        self.assertNotEqual(pickup["Hash"], WELL.placement)
        x, y, z = pickup["Translate"]
        self.assertAlmostEqual(x, -9.585, delta=0.25)
        self.assertAlmostEqual(y, 107.422, delta=0.25)
        self.assertTrue(-55.85 < z < -55.1)
        dynamic = before["root"]["Actors"][0]["Dynamic"]
        del dynamic["Drop__DropActor"]
        dynamic["Drop__DropTable"] = "None"
        self.assertEqual(before, after)

    def test_unrelated_room_layout_and_second_drop_are_rejected(self):
        original = metal_fence()
        self.assertEqual(patch_banc(original), original)
        for error in ("moved", "substitute", "duplicate", "wrong_room"):
            doc = byml.load(original)
            actors = doc["root"]["Actors"]
            if error == "moved":
                actors[0]["Translate"][2] += 5.0
            elif error == "substitute":
                actors[0]["Dynamic"]["Drop__DropActor_Substitute"] = "Obj_Token_Gold"
            elif error == "duplicate":
                actors.append({"Gyaml": PICKUP, "Hash": byml.U64(1)})
            else:
                actors[0]["Dynamic"]["DefaultDungeonRoomIndex"] = 3
            with self.subTest(error=error), self.assertRaises(ValueError):
                patch_banc(byml.dump(doc), PICKUP, site=FENCE)

    def test_combined_room_and_already_patched_well_keep_independent_collection(self):
        sites = (WELL, FENCE)
        sources = {site.location: SOURCES[site.location] for site in sites}
        settings = {"network_sources_schema": 2, "network_sources": sources}
        for local in (True, False):
            with self.subTest(local=local), tempfile.TemporaryDirectory() as folder:
                item = "Gold Skulltula Token" if local else "Foreign item"
                roster = {name: {"item": item, "local": local, "item_id": ITEM_IDS.get(item, 1),
                                 "player": "Player"} for name in sources}
                records = source_records(roster, settings)
                pickups = {row["name"]: row["pickup"] for row in records}
                cage = cage_actor()
                cage["Dynamic"]["Drop__DropActor"] = pickups[LOCATION]
                maps = {BANC: banc(cage), FENCE.banc: metal_fence(pickups[FENCE.location])}
                doc = byml.load(gamedata(records, existing=True))
                for death in (57481597, 2493198332):
                    doc["root"]["Data"]["Bool"].append({
                        "Hash": byml.U32(death), "DefaultValue": False, "ResetTypeValue": 25, "SaveFileIndex": -1})
                table = _table(*maps, DATA)
                pack, donor = _packs()
                rom, mod = Path(folder)/"game", Path(folder)/"Archipelago/romfs"
                frames = {**maps, DATA: byml.dump(doc), REST: table, PACK: pack}
                frames.update({f"Pack/Actor/{name}.pack.zs": b"reward" for name in pickups.values()})
                for path, data in [(rom/"Pack/ZsDic.pack.zs", b"dictionary"), (rom/DONOR, donor),
                                   *((mod/key, value) for key, value in frames.items())]:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
                with patch("ootrr_triforce.mod_codec.Codec") as codec:
                    codec.return_value.decode.side_effect = lambda value: value
                    codec.return_value.encode.side_effect = lambda value, frame: value
                    if local:
                        prepare_wall_skulls(rom, mod, settings, {LOCATION: roster[LOCATION]})
                        self.assertEqual((mod/FENCE.banc).read_bytes(), maps[FENCE.banc])
                    self.assertEqual(prepare_wall_skulls(rom, mod, settings, roster)["files"], 3 if local else 5)
                    self.assertEqual(prepare_wall_skulls(rom, mod, settings, roster)["files"], 0)
                after = byml.load((mod/DATA).read_bytes())
                gates = {r["Hash"]: r for r in after["root"]["Data"]["BoolExp"]}
                self.assertEqual(set(gates), {murmur3(site.gate) for site in sites})
                for site, dead, checked in ((WELL, 57481597, 2567329880), (FENCE, 2493198332, 2317872203)):
                    gate = gates[murmur3(site.gate)]
                    self.assertEqual(gate["SaveFileIndex"], -1)
                    for killed, taken in itertools.product((False, True), repeat=2):
                        self.assertEqual(expression_value(gate, {dead: killed, checked: taken}), killed and not taken)
                    placed = byml.load((mod/site.banc).read_bytes())["root"]["Actors"][-1]
                    self.assertEqual(placed["Gyaml"], pickups[site.location])
                after["root"]["Data"]["BoolExp"].clear()
                self.assertEqual(after, doc)


if __name__ == "__main__":
    unittest.main()
