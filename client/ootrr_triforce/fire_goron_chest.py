"""Unlock the omitted boss-key cell chest when its Goron has been removed."""
import copy
from pathlib import Path

CHEST = "Logic/FireTemple_Level_Room_17_Prefab_a4ce.logic.module.ainb"
GORON = "Logic/FireTemple_Level_Room_17_Prefab_68e8.logic.module.ainb"
INSTANCE = "Obj_TBox_A_03_30dc"
REST = "System/Resource/ResourceSizeTable.Product.111.Nin_Ounce_NVN2.rsizetable.zs"
CONSTANT = {"Name": "Unlock", "Default Value": True, "Node Index": -1,
            "Output Index": 0, "Flags": ["Uses Default", "Is Output"]}


def _invalid():
    return ValueError("Unsupported Fire Temple boss-key cell chest layout.")


def _actor(doc, kind, instance):
    found = [n for n in doc.get("Nodes", []) if n.get("Name") == kind and
             any(p.get("Name") == "InstanceName" and p.get("Default Value") == instance
                 for p in n.get("Properties", {}).get("String", []))]
    if len(found) != 1:
        raise _invalid()
    return found[0]


def patch_document(original):
    doc = copy.deepcopy(original)
    if (doc.get("Version") != 1032 or doc.get("Category") != "Logic"
            or doc.get("Filename") != Path(CHEST).stem or len(doc.get("Nodes", [])) != 5):
        raise _invalid()
    actor = _actor(doc, "ActorLogicTreasureBox", INSTANCE)
    inputs = actor.get("Parameters", {}).get("Inputs", {}).get("Bool", [])
    unlocks = [p for p in inputs if p.get("Name") == "Unlock"]
    if len(unlocks) != 1:
        raise _invalid()
    unlock = unlocks[0]
    plugs = actor.get("Plugs", {}).get("Generic", [])
    if unlock == CONSTANT:
        if any(p.get("Name") == "Unlock" for p in plugs):
            raise _invalid()
        return doc, False
    if (unlock != {"Name": "Unlock", "Default Value": True, "Node Index": 4, "Output Index": 1, "Flags": []}
            or plugs != [{"Node Index": 4, "Name": "Unlock"}]):
        raise _invalid()
    unlock.clear()
    unlock.update(CONSTANT)
    del actor["Plugs"]["Generic"]
    return doc, True


def patch_fire_boss_chest(raw):
    from ainb import AINB
    original = AINB.from_binary(raw)
    doc, changed = patch_document(original.as_dict())
    if not changed:
        return raw
    updated = AINB.from_dict(doc)
    updated.blackboard = original.blackboard
    result = updated.to_binary()
    if AINB.from_binary(result).as_dict() != doc:
        raise _invalid()
    return result


def prepare_fire_goron_chest(romfs, mod):
    from ainb import AINB
    from .mod_codec import Codec
    from .save_bridge import atomic
    romfs, mod = Path(romfs), Path(mod)
    # Native Gorons still present: retain the original talk-to-free interaction.
    if not (mod / GORON).is_file():
        return {"files": 0}
    goron = _actor(AINB.from_binary((mod / GORON).read_bytes()).as_dict(),
                   "ActorLogicNpc", "Npc_Goron_010_Adult_FireTemple_e8eb")
    deletes = [p for p in goron.get("Parameters", {}).get("Inputs", {}).get("Bool", []) if p.get("Name") == "Logic_Delete"]
    if len(deletes) != 1:
        raise _invalid()
    if deletes[0] != {"Name": "Logic_Delete", "Default Value": True, "Node Index": -1,
                      "Output Index": 0, "Flags": ["Uses Default", "Is Output"]}:
        return {"files": 0}
    target = mod / CHEST
    before = (target if target.is_file() else romfs / CHEST).read_bytes()
    after = patch_fire_boss_chest(before)
    if after == before:
        return {"files": 0}
    encoded = {CHEST: after}
    if len(after) > len(before):
        from oot_rando.game.resource_allocations import grow_resources
        codec = Codec((romfs / "Pack/ZsDic.pack.zs").read_bytes())
        table = mod / REST
        frame = (table if table.is_file() else romfs / REST).read_bytes()
        updated, _ = grow_resources(codec.decode(frame), {CHEST: len(after) - len(before)})
        encoded[REST] = codec.encode(updated, frame)
    for path, content in encoded.items():
        destination = mod / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        atomic(destination, content)
    return {"files": len(encoded), "bytes_before": len(before), "bytes_after": len(after)}
