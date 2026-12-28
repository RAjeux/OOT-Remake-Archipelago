"""Separate Jabu's two AP pickups from the unbreakable switch weights.

Keep the original linked blocks, their placement identities and room logic.
Only the pickup has the AP condition. The switch-side item also requires a
return to room 17 after the native puzzle has been solved.
"""
from pathlib import Path

from oot_rando.formats import byml_codec as by
from oot_rando.game.resource_allocations import allocation, grow_resources
from .container_models import colored_actor
from .container_respawn import respawn_actor
from .mod_codec import Codec
from .network_containers import (DATA, REST, _actor, container_records,
                                 patch_network_presence_gamedata, presence_expression)
from .save_bridge import atomic

MAIN = "Jabu Jabus Belly Main Remake Crate 1"
BEFORE = "Jabu Jabus Belly Before Boss Remake Crate 1"
CRATE = "Obj_BrokenBox_A_03"
MAP = "Banc/InsideJabuJabuBelly/InsideJabuJabuBelly_Static.bcett.byml.zs"
SOLVED = {"FlagName": "Insidejabujabu_Room1_Cleared", "IsCheckLazy": False, "IsNegation": False}
# Room 17 walkable surfaces, about 20 cm above the floor, clear of the
# switch sensor, door and the original blocks. Use distinct SRTHashes too.
SITES = {
    MAIN: (0x4A41533141503031, (-1.5625, 101.0, -35.4375)),
    BEFORE: (0x4A41423241503032, (8.1875, 102.59375, -50.15625)),
}


def _invalid(detail):
    return ValueError("Unexpected Jabu room 17 crate puzzle: " + detail)


def _place(doc, native, record):
    name, flag = record["name"], record["flag_name"]
    variant, = record["metadata"]["variants"]
    if variant["file"] != MAP:
        raise _invalid("map")
    placement, position = SITES[name]
    original = _actor(native, int(variant["actor"]))
    holder = _actor(doc, int(variant["actor"]))
    if (original["Gyaml"] != CRATE or original["Dynamic"] != {"DefaultDungeonRoomIndex": 17}
            or original.get("Phive", {}).get("Placement", {}).get("ID") != original["Hash"]
            or len(original.get("Translate", [])) != 3 or "Presence" in original
            or any(abs(a - b) > 1.5 for a, b in zip(original["Translate"], position))):
        raise _invalid("block position")
    actors = doc["root"]["Actors"]
    matches = [a for a in actors if a.get("Hash") == placement or a.get("SRTHash") == placement >> 32]
    drop = holder.get("Dynamic", {}).get("Drop__DropActor")
    pickup = matches[0].get("Gyaml") if matches else drop
    # Retain the exact pack and callback, including legacy suspended pickups.
    if pickup not in (record["pickup"], record["pickup"].removesuffix("_GS") + "_GH"):
        raise _invalid("pickup identity")
    source = {"FlagName": flag, "IsCheckLazy": False, "IsNegation": True}
    presence = source if name == MAIN else dict(SOLVED, FlagName=presence_expression(flag, SOLVED))
    item = {
        "Gyaml": pickup, "Hash": by.U64(placement), "SRTHash": by.U32(placement >> 32),
        "Phive": {"Placement": {"ID": by.U64(placement)}},
        "Dynamic": {"DefaultDungeonRoomIndex": 17},
        "Presence": presence, "Translate": list(position),
    }
    if matches:
        if matches != [item] or holder != original:
            raise _invalid("conflicting pickup placement")
    else:
        if (holder.get("Gyaml") not in (CRATE, respawn_actor(CRATE), colored_actor(CRATE))
                or holder != dict(original, Gyaml=holder["Gyaml"], Presence=source,
                                  Dynamic=dict(original["Dynamic"], Drop__DropActor=pickup))):
            raise _invalid(name)
        # Revert only the AP override. The native AI spawns one block or the
        # other, independently of whether either AP item has been picked up.
        actors[actors.index(holder)] = original
        actors.append(item)
    if (sum(a.get("Gyaml") == pickup for a in actors) != 1
            or any(a.get("Dynamic", {}).get(k) == pickup for a in actors
                   for k in ("Drop__DropActor", "Drop__DropActor_Substitute"))):
        raise _invalid("duplicate reward")
    return not matches


def prepare_jabu_crates(romfs, mod, records):
    """Apply to a fresh or previously prepared private stage only."""
    selected = {r["name"]: r for r in container_records(records) if r["name"] in SITES}
    if not selected:
        return 0
    romfs, mod = Path(romfs).resolve(), Path(mod).resolve()
    if (mod.name != "romfs" or mod.parent.name != "Archipelago"
            or mod.is_relative_to(romfs) or romfs.is_relative_to(mod)):
        raise _invalid("expected a staged Archipelago mod")
    codec = Codec((romfs / "Pack/ZsDic.pack.zs").read_bytes())
    original = by.load(codec.decode((romfs / MAP).read_bytes()))
    frames = {path: (mod / path).read_bytes() for path in (MAP, REST)}
    raw = codec.decode(frames[MAP])
    doc = by.load(raw)
    changes, growth = {}, {}
    edited = False
    for record in selected.values():
        edited |= _place(doc, original, record)
    rest = codec.decode(frames[REST])
    if edited:
        updated = by.dump(doc)
        if by.load(updated) != doc:
            raise _invalid("map round trip")
        changes[MAP] = codec.encode(updated, frames[MAP])
        growth[MAP] = max(0, len(updated) - min(len(raw), allocation(rest, MAP) or len(raw)))
    if BEFORE in selected:
        record = selected[BEFORE]
        flag = record["flag_name"]
        rules = {presence_expression(flag, SOLVED): {"flag_name": flag, "vanilla": SOLVED}}
        frame = (mod / DATA).read_bytes()
        data = codec.decode(frame)
        gated = patch_network_presence_gamedata(data, [record], rules)
        if gated != data:
            changes[DATA] = codec.encode(gated, frame)
            growth[DATA] = max(0, len(gated) - min(len(data), allocation(rest, DATA) or len(data)))
    if changes:
        table, _ = grow_resources(rest, growth)
        if table != rest:
            atomic(mod / REST, codec.encode(table, frames[REST]))
        for path, content in changes.items():
            atomic(mod / path, content)
    return len(changes)
