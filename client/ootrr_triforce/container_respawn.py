"""Use the native renewable holder until the separate AP pickup flag is set.

A saved broken pot can survive a reload of the same map. Like the game's
renewable pots, these variants ignore the native death bit. The inverted
Presence test on each placement still hides a collected reward in every age.
"""
from collections import defaultdict
from pathlib import Path

from oot_rando.formats import byml_codec as by
from oot_rando.formats.inspect_resources import sarc
from oot_rando.game.resource_allocations import add_resources, allocation, grow_resources, reserve_packed_resources
from .mod_codec import Codec
from .network_containers import CLASSES, REST, _actor, container_records
from .presentation_models import TABLES

NATIVE = {"Obj_Pot_A_02", "Obj_Pot_A_05", "Obj_Pot_A_07", "Obj_Pot_A_08", "Obj_Plant_Grass_A_01"}
ACTOR = "Actor/{}.engine__actor__ActorParam.bgyml"
PACK = "Pack/Actor/{}.pack.zs"
ALWAYS = "?Component/ActorGameDataSetting/AlwaysRespawn.game__component__ActorGameDataSetting.bgyml"
DEATH = "Component/DeathParam/{}.game__component__DeathParam.bgyml"
ALLOW = "Obj_AllowDeathDuringEventIfNotAffiliationAIGroup"
PROCEDURE = "Work/System/CombinationDataTableData/Default_AlwaysRespawn_game__death__DeathReasonProcedures.pp__CombinationDataTableData.gyml"


def respawn_actor(original):
    return original + ("_Respawn" if original in NATIVE else "_APRespawn")


def _placement(actor, record):
    allowed = CLASSES[record["metadata"]["native_kind"]]
    original = next((name for name in allowed if actor["Gyaml"] in (name, respawn_actor(name))), None)
    if (original is None or actor.get("Dynamic", {}).get("Drop__DropActor") != record["pickup"]
            or actor.get("Presence") != dict(FlagName=record["flag_name"], IsCheckLazy=False, IsNegation=True)):
        raise ValueError("Unexpected AP container or collection gate: " + record["name"])
    return original


def _variant(original, raw, donor, death):
    """Derive a holder from its effective pack, including any seed-specific drops."""
    files = sarc(raw)
    name = respawn_actor(original)
    leaf = ACTOR.format(name)
    if leaf in files or ACTOR.format(original) not in files:
        raise ValueError("Incompatible AP container template: " + original)
    # Keep the original object's event-death policy. The two native death
    # profiles differ by whether destruction is allowed during a cutscene.
    members = [DEATH.format(death + "_AlwaysRespawn")]
    if death == ALLOW:
        members.append(DEATH.format(ALLOW))
    for member in members:
        if member in files and files[member] != donor[member]:
            raise ValueError("Conflicting native container member: " + member)
        files[member] = donor[member]
    if by.load(files[members[0]])["root"].get("DeathProcedures") != PROCEDURE:
        raise ValueError("Unexpected native container death procedure.")
    root = {"$parent": f"Work/Actor/{original}.engine__actor__ActorParam.gyml",
            "Components": {"ActorGameDataSetting": ALWAYS, "DeathRef": "?" + members[0]}}
    files[leaf] = by.dump(dict(version=7, endian="<", root=root))
    return by.build_sarc(files), files[leaf]


def prepare_respawn(romfs, mod, records):
    """Apply to validated maps in a private stage. Leave save keys and links intact."""
    jobs = defaultdict(list)
    for record in container_records(records):
        for variant in record["metadata"]["variants"]:
            jobs[variant["file"]].append((int(variant["actor"]), record))
    if not jobs:
        return 0
    romfs, mod = Path(romfs), Path(mod)
    if (mod.name != "romfs" or mod.parent.name != "Archipelago"
            or mod.resolve().is_relative_to(romfs.resolve()) or romfs.resolve().is_relative_to(mod.resolve())):
        raise ValueError("Expected a staged Archipelago mod for container respawn.")
    codec = Codec((romfs / "Pack/ZsDic.pack.zs").read_bytes())
    changed, growth, aliases = {}, {}, set()
    count = 0
    for path, group in jobs.items():
        frame = (mod / path).read_bytes()
        raw = codec.decode(frame)
        doc = by.load(raw)
        edits = 0
        for actor_hash, record in group:
            actor = _actor(doc, actor_hash)
            original = _placement(actor, record)
            name = respawn_actor(original)
            if actor["Gyaml"] != name:
                actor["Gyaml"] = name
                aliases.add(original)
                edits += 1
        if edits:
            updated = by.dump(doc)
            growth[path] = max(0, len(updated) - len(raw))
            changed[path] = codec.encode(updated, frame)
            count += edits
    if not count:
        return 0

    def effective(path):
        return ((mod / path) if (mod / path).is_file() else (romfs / path)).read_bytes()

    native_rest = codec.decode((romfs / REST).read_bytes())
    rest_frame = (mod / REST).read_bytes()
    rest = codec.decode(rest_frame)
    fresh, members, donors = {}, [], {}
    generated = sorted(aliases - NATIVE)
    for original in generated:
        name = respawn_actor(original)
        path, template = PACK.format(name), PACK.format(original)
        if (mod / path).exists() or (romfs / path).exists():
            raise ValueError("AP respawning container already exists: " + name)
        # Rocks and pots allow destruction during an event. The other
        # holders inherit the default policy from their native packs.
        use_allow = original in CLASSES["pot"] | CLASSES["rock"]
        donor = "Obj_Pot_A_02_Respawn" if use_allow else "Obj_HrlCity_Shop_MovingObstacle_A_01"
        if donor not in donors:
            donors[donor] = sarc(codec.decode((romfs / PACK.format(donor)).read_bytes()))
        frame = effective(template)
        raw = codec.decode(frame)
        updated, leaf = _variant(original, raw, donors[donor], ALLOW if use_allow else "Default")
        peer = ACTOR.format(original)
        members.append(dict(path=ACTOR.format(name), data=leaf, peer=peer,
                            peer_data=sarc(codec.decode((romfs / template).read_bytes()))[peer]))
        fresh[path] = max(allocation(rest, template) or 0, len(raw)) + max(0, len(updated) - len(raw)) + 4096
        changed[path] = codec.encode(updated, frame)

    for key in ("ActorInfo", "GameActorInfo"):
        path = TABLES[key]
        frame = effective(path)
        raw = codec.decode(frame)
        table = by.load(raw)
        rows = table["root"]
        indexed = {r["__RowId"]: r for r in rows}
        for original in generated:
            name = respawn_actor(original)
            if name in indexed:
                raise ValueError("AP container actor already registered: " + name)
            row = dict(indexed[original], __RowId=name)
            if key == "GameActorInfo":
                row.pop("IsRespawn", None)
            else:
                row["InstanceHeapSize"] += 4096
            rows.append(row)
        if generated:
            rows.sort(key=lambda r: r["__RowId"])
            updated = by.dump(table)
            growth[path] = max(0, len(updated) - len(raw))
            changed[path] = codec.encode(updated, frame)

    rest, _ = grow_resources(rest, growth)
    if fresh:
        rest, _ = add_resources(rest, fresh)
        rest, _ = reserve_packed_resources(rest, native_rest, members)
    changed[REST] = codec.encode(rest, rest_frame)
    for path, content in changed.items():
        target = mod / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return count
