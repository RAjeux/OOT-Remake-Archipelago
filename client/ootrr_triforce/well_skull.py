"""Fixed AP pickups for wall Skulltulas whose dynamic drop can be lost."""
from dataclasses import dataclass
from pathlib import Path
import re

from oot_rando.formats import byml_codec as byml

from .network_catalog import SOURCES, flag_name, murmur3
from .network_containers import DATA, REST, patch_network_presence_gamedata, presence_expression


@dataclass(frozen=True)
class WallSkull:
    location: str
    room: int
    placement: int
    position: tuple[float, float, float]

    @property
    def banc(self):
        return SOURCES[self.location]["variants"][0]["file"]

    @property
    def enemy(self):
        return int(SOURCES[self.location]["variants"][0]["actor"])

    @property
    def source(self):
        return flag_name(self.location)

    @property
    def death(self):
        return {"FlagName": f"IsGoldSkullDead.IsGoldSkullDead_{self.enemy}",
                "IsCheckLazy": False, "IsNegation": False}

    @property
    def gate(self):
        return presence_expression(self.source, self.death)


# Leave the actor suspended on the exposed side of each wall. Both offsets
# keep it on the returning boomerang's path, away from the collision plane.
WELL = WallSkull("Bottom of the Well GS Like Like Cage", 7, 0x418EC1F00DE20340, (31.5, 104.75, -15.0))
FENCE = WallSkull("Spirit Temple GS Metal Fence", 4, 0xEEAF2285D937CD9B, (-9.625, 107.375, -55.5))
LOCATION, BANC = WELL.location, WELL.banc
PACK = "Pack/Actor/Enemy_Skulltula_Gold.pack.zs"
DONOR = "Pack/Actor/Enemy_Skullwalltula.pack.zs"
DROP_PARAM = "Component/DropParam/Enemy_Skulltula_Gold.game__component__DropParam.bgyml"
TOKEN_TABLE = "Work/Drop/DropTable/DropTable_Token_Gold.game__drop__DropTable.gyml"
EMPTY_TABLE = "Drop/DropTable/DropTable_None.game__drop__DropTable.bgyml"
EMPTY_SUB = "Drop/DropSubTable/DropTable_None.game__drop__DropSubTable.bgyml"


def _reference(path):
    return "Work/" + path.removesuffix(".bgyml") + ".gyml"


def patch_drop_pack(raw, donor):
    """Make the two map overrides resolve to a real empty native table.

    The gold enemy normally ships only its token table. A missing named
    override falls back to that first table and leaves an extra gold token.
    Preserve the default and the room's existing AI and difficulty edits.
    """
    from oot_rando.formats.inspect_resources import sarc
    members, native = sarc(raw), sarc(donor)
    if DROP_PARAM not in members:
        raise ValueError("Missing gold Skulltula drop parameters")
    param = byml.load(members[DROP_PARAM])
    tables = param["root"].get("DropTableResourceList")
    empty = _reference(EMPTY_TABLE)
    if tables not in ([TOKEN_TABLE], [TOKEN_TABLE, empty]):
        raise ValueError("Unexpected gold Skulltula drop tables")
    for path, expected in ((EMPTY_TABLE, {"DropTableName": "None", "SubTableList": [_reference(EMPTY_SUB)]}),
                           (EMPTY_SUB, {"Items": []})):
        if (path not in native or byml.load(native[path])["root"] != expected
                or path in members and members[path] != native[path]
                or (empty in tables) != (path in members)):
            raise ValueError("Inconsistent empty Skulltula drop table")
    if empty in tables:
        return raw, 0
    tables.append(empty)
    before = len(members[DROP_PARAM])
    members[DROP_PARAM] = byml.dump(param)
    members.update({key: native[key] for key in (EMPTY_TABLE, EMPTY_SUB)})
    result = byml.build_sarc(members)
    if sarc(result) != members:
        raise ValueError("Unexpected change to the Skulltula pack")
    return result, max(0, len(members[DROP_PARAM]) - before)


def _pickup(name, site):
    # Keep the room's generated pickup (including the original get callback)
    # just in front of the wall, within reach of the returning boomerang.
    return {
        "Gyaml": name, "Hash": byml.U64(site.placement),
        "Phive": {"Placement": {"ID": byml.U64(site.placement)}},
        "SRTHash": byml.U32(site.placement >> 32),
        "Dynamic": {"DefaultDungeonRoomIndex": site.room},
        "Presence": {"FlagName": site.gate, "IsCheckLazy": False, "IsNegation": False},
        "Rotate": [0.0, 0.0, 0.0], "Translate": list(site.position),
    }


def patch_banc(raw, expected=None, *, site=WELL):
    doc = byml.load(raw)
    actors = doc["root"]["Actors"]
    targets = [a for a in actors if a.get("Hash") == site.enemy]
    existing = [a for a in actors if a.get("Hash") == site.placement]
    if not targets and expected is None:
        return raw
    if len(targets) != 1:
        raise ValueError(f"Missing or ambiguous Skulltula at {site.location}")
    skull = targets[0]
    dynamic = skull.get("Dynamic", {})
    drop = dynamic.get("Drop__DropActor")
    if not existing and expected is None and not str(drop).startswith("Obj_AP_"):
        return raw
    name = drop if not existing else existing[0].get("Gyaml")
    if (skull.get("Gyaml") != "Enemy_Skulltula_Gold" or dynamic.get("DefaultDungeonRoomIndex") != site.room
            or "Drop__DropActor_Substitute" in dynamic
            or dynamic.get("Drop__DropTable") not in (None, "None")
            or skull.get("Presence") != {"FlagName": site.source, "IsCheckLazy": False, "IsNegation": True}
            or skull.get("Phive", {}).get("Placement", {}).get("ID") != site.enemy
            or len(skull.get("Translate", ())) != 3
            or any(abs(a-b) > 1 for a, b in zip(skull["Translate"], site.position))
            or not isinstance(name, str) or not re.fullmatch(r"Obj_AP_[A-Za-z0-9_]+_GH", name)
            or (expected is not None and name != expected)):
        raise ValueError(f"Unexpected actor or reward at {site.location}")
    pickup = _pickup(name, site)
    if any(a.get("Gyaml") == name and a.get("Hash") != site.placement for a in actors):
        raise ValueError(f"Duplicate pickup at {site.location}")
    if existing:
        if existing != [pickup] or drop is not None or dynamic.get("Drop__DropTable") != "None":
            raise ValueError(f"Conflicting pickup placement at {site.location}")
        return raw
    del dynamic["Drop__DropActor"]
    dynamic["Drop__DropTable"] = "None"
    actors.append(pickup)
    result = byml.dump(doc)
    if byml.load(result) != doc:
        raise ValueError(f"Invalid map encoding for {site.location}")
    return result


def patch_gamedata(raw, pickup, *, site=WELL):
    return _patch_gates(raw, {site: pickup})


def _patch_gates(raw, sites):
    # Use the engine's temporary kill flag AND NOT the existing saved AP
    # collection flag. No saved row, instant grant or new check is needed.
    rows = {row["Hash"]: row for row in byml.load(raw)["root"]["Data"]["Bool"]}
    records, expressions = [], {}
    for site, pickup in sites.items():
        death = rows.get(murmur3(site.death["FlagName"]), {})
        if (death.get("SaveFileIndex") != -1 or death.get("ResetTypeValue") != 25
                or death.get("DefaultValue") is not False
                or murmur3(site.source) not in rows):
            raise ValueError(f"Missing or unexpected presence flags for {site.location}")
        records.append(dict(name=site.location, metadata=SOURCES[site.location],
                            flag_name=site.source, pickup=pickup))
        expressions[site.gate] = {"flag_name": site.source, "vanilla": site.death}
    return patch_network_presence_gamedata(raw, records, expressions)


def prepare_wall_skulls(romfs, mod, settings, roster):
    """Patch the final room mod only, including rooms prepared by older builds."""
    sites = [site for site in (WELL, FENCE) if roster and site.location in roster
             and site.location in (settings.get("network_sources") or {})]
    if not sites:
        return {"files": 0}
    from oot_rando.game.resource_allocations import grow_resources
    from .mod_codec import Codec
    from .network_rewards import source_records
    from .save_bridge import atomic
    records = source_records({site.location: roster[site.location] for site in sites}, settings)
    pickups = {record["name"]: record["pickup"] for record in records}
    romfs, mod = Path(romfs), Path(mod)
    if (mod.name != "romfs" or mod.parent.name != "Archipelago"
            or mod.resolve().is_relative_to(romfs.resolve()) or romfs.resolve().is_relative_to(mod.resolve())
            or set(pickups) != {site.location for site in sites}
            or any(not (mod / f"Pack/Actor/{pickup}.pack.zs").is_file() for pickup in pickups.values())):
        raise ValueError("Invalid room mod for wall Skulltulas")
    codec = Codec((romfs / "Pack/ZsDic.pack.zs").read_bytes())
    maps = sorted({site.banc for site in sites})
    frames = {path: (mod / path).read_bytes() for path in (*maps, DATA, REST)}
    frames[PACK] = ((mod / PACK) if (mod / PACK).is_file() else romfs / PACK).read_bytes()
    original = {path: codec.decode(frame) for path, frame in frames.items()}
    updated = {path: original[path] for path in maps}
    for site in sites:
        pickup = pickups[site.location]
        updated[site.banc] = patch_banc(updated[site.banc], pickup, site=site)
    updated[DATA] = _patch_gates(original[DATA], {site: pickups[site.location] for site in sites})
    updated[PACK], inner_growth = patch_drop_pack(original[PACK], codec.decode((romfs / DONOR).read_bytes()))
    growth = {path: max(0, len(raw) - len(original[path])) for path, raw in updated.items()}
    growth[DROP_PARAM] = inner_growth
    updated[REST], _ = grow_resources(original[REST], growth)
    changes = {path: codec.encode(raw, frames[path]) for path, raw in updated.items() if raw != original[path]}
    # Make the condition and resource sizes available before enabling the map.
    for path in (REST, DATA, PACK, *maps):
        if path in changes:
            atomic(mod / path, changes[path])
    return {"files": len(changes)}


prepare_well_skull = prepare_wall_skulls
