"""Initialize the optional key journal without announcing nine new quests.

Its nine challenge enums are intentionally unsaved. Starting each one in its
permanent Tracking state avoids automatic Ready announcements after a load;
the unchanged journal still reads live native key and boss-key counters.
"""
from pathlib import Path


TABLE = "GameData/GameDataList.Product.110.byml.zs"
REST = "System/Resource/ResourceSizeTable.Product.111.Nin_Ounce_NVN2.rsizetable.zs"
TRACKERS = (
    "OOTRR_DungeonKeys",
    "OOTRR_Keys_ForestTemple",
    "OOTRR_Keys_FireTemple",
    "OOTRR_Keys_WaterTemple",
    "OOTRR_Keys_ShadowTemple",
    "OOTRR_Keys_SpiritTemple",
    "OOTRR_Keys_BottomOfTheWell",
    "OOTRR_Keys_GerudoTrainingGround",
    "OOTRR_Keys_InsideGanonCastle",
)
FLAGS = tuple("Step_" + name for name in TRACKERS)
STEPS = ("NotReady", "Ready", "Tracking", "Complete")


def _invalid():
    return ValueError("Unsupported prepared dungeon-key tracker state layout.")


def _tracker_defaults(document):
    from oot_rando.formats import byml_codec
    from oot_rando.patching.soul_adapter import murmur3

    root = document.get("root")
    data = root.get("Data") if isinstance(root, dict) else None
    if not isinstance(data, dict):
        raise _invalid()
    rows = data.get("Enum", [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise _invalid()
    hashes = {murmur3(name) for name in FLAGS}
    values = [murmur3(step) for step in STEPS]
    found = {}
    for row in rows:
        name = row.get("Hash")
        if not isinstance(name, int) or isinstance(name, bool):
            raise _invalid()
        if name not in hashes:
            continue
        if type(name) is not byml_codec.U32 or name in found:
            raise _invalid()
        found[name] = row
    if not found:
        return []
    if found.keys() != hashes:
        raise _invalid()
    defaults = []
    # Validate all nine before changing anything. A compatible cache may have
    # either the historical default or the corrected one, but no saved row,
    # altered enum schema or unrelated state can be silently overwritten.
    for name in sorted(found):
        row = found[name]
        enums = row.get("Values")
        default = row.get("DefaultValue")
        if (type(row.get("SaveFileIndex")) is not int or row["SaveFileIndex"] != -1
                or row.get("RawValues") != list(STEPS)
                or not isinstance(enums, list) or len(enums) != len(values)
                or any(type(value) is not byml_codec.U64 for value in enums)
                or enums != values or type(default) is not byml_codec.U32
                or default not in (values[0], values[2])):
            raise _invalid()
        defaults.append(row)
    return defaults


def patch_key_tracker_notifications(raw):
    """Return the table and changed default count; preserve every other field."""
    from oot_rando.formats import byml_codec
    from oot_rando.patching.soul_adapter import murmur3

    document = byml_codec.load(raw)
    defaults = _tracker_defaults(document)
    tracking = byml_codec.U32(murmur3("Tracking"))
    changed = sum(row["DefaultValue"] != tracking for row in defaults)
    if not changed:
        return raw, 0
    for row in defaults:
        row["DefaultValue"] = tracking
    result = byml_codec.dump(document)
    if byml_codec.load(result) != document:
        raise _invalid()
    return result, changed


def prepare_key_tracker_notifications(romfs, mod):
    """Repair staged unsaved tracker defaults, including prepared caches."""
    from .mod_codec import Codec

    romfs, mod = Path(romfs), Path(mod)
    if mod.name != "romfs" or mod.parent.name != "Archipelago":
        raise _invalid()
    target = mod / TABLE
    empty = dict(version=1, defaults=0, files=0, allocations=0)
    # Disabled and legacy rooms have no staged tracker table. Do not require
    # unrelated game resources, let alone add a tracker to those rooms.
    if not target.is_file():
        return empty
    codec = Codec((romfs / "Pack/ZsDic.pack.zs").read_bytes())
    frame = target.read_bytes()
    before = codec.decode(frame)
    after, changed = patch_key_tracker_notifications(before)
    if not changed:
        return empty
    encoded = {TABLE: codec.encode(after, frame)}
    allocations = []
    growth = max(0, len(after) - len(before))
    if growth:
        from oot_rando.game.resource_allocations import grow_resources
        resource = mod / REST
        resource_frame = (resource if resource.is_file() else romfs / REST).read_bytes()
        resource_before = codec.decode(resource_frame)
        resource_after, allocations = grow_resources(resource_before, {TABLE: growth})
        if resource_after != resource_before:
            encoded[REST] = codec.encode(resource_after, resource_frame)
    # Decode, validate, reserve and encode everything before the first write.
    for path, content in encoded.items():
        destination = mod / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
    return dict(version=1, defaults=changed, files=len(encoded), allocations=len(allocations))
