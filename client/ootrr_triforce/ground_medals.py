"""Keep a foreign pickup's disc above the floor without moving the pickup.

The held Item_AP actor, shop shelves and hanging tokens share the centred
model. Give only the loose Obj_AP pickups their own model and ModelInfo.
"""
import hashlib
from pathlib import Path
import re
import struct

from oot_rando.formats import byml_codec as by
from oot_rando.formats.inspect_resources import sarc
from oot_rando.game.resource_allocations import add_resources, allocation, grow_resources, reserve_packed_resources
from oot_rando.patching import ap_item
from .medallions import REST
from .mod_codec import Codec
from .network_rewards import pickup_actor
from .presentation_models import TABLES

LIFT = 0.20  # metres, with a 0.183 m radius at the coarsest level of detail
PROJECT = "Item_Medal_Lift"
MODEL_FILE = f"Model/{PROJECT}.{ap_item.MODEL_ACTOR}.bfres.zs"
INFO = "Component/ModelInfo/{}.engine__component__ModelInfo.bgyml"
MODEL_INFO_PATH = INFO.format("Obj_AP_WorldMedal_GH")
MODEL_INFO = by.dump(dict(endian="<", version=7, root=dict(ap_item.MODEL_INFO, ModelProjectName=PROJECT)))


def _lift_model(raw):
    """Raise only the rest pose. Rotate_GetDemo supplies its own Root translation."""
    from .shop_layout import profiles
    if hashlib.sha256(raw).hexdigest() != profiles()["foreign"]["stage_model_sha256"]:
        raise ValueError("Unsupported Archipelago ground medal model.")
    def pointer(offset):
        return struct.unpack_from("<Q", raw, offset)[0]

    model = pointer(0x28)
    skeleton = pointer(model + 24)
    root = pointer(skeleton + 16)
    name = pointer(root)
    flags = struct.unpack_from("<I", raw, root + 44)[0]
    if (raw[name:name + 6] != b"\x04\x00Root" or struct.unpack_from("<h", raw, root + 34)[0] != -1
            or struct.unpack_from("<3f", raw, root + 76) != (0., 0., 0.) or not flags & (1 << 27)):
        raise ValueError("Unexpected Archipelago ground medal root.")
    # All LODs and their local bounds follow the same bone. Clear TranslateZero
    # so the renderer applies the non-zero rest translation before collection.
    result = bytearray(raw)
    struct.pack_into("<I", result, root + 44, flags & ~(1 << 27))
    struct.pack_into("<f", result, root + 80, LIFT)
    return bytes(result)


def _pickup_pack(raw, pickup, actor):
    files = sarc(raw)
    path = f"Actor/{pickup}.engine__actor__ActorParam.bgyml"
    original = INFO.format(actor)
    doc = by.load(files[path])
    components = doc["root"]["Components"]
    if (components.get("ModelInfoRef") != "?" + original or MODEL_INFO_PATH in files
            or by.load(files[original])["root"] != ap_item.MODEL_INFO):
        raise ValueError("Unexpected foreign pickup model: " + pickup)
    # A packed member name can be shared across actors only with identical
    # contents. Never replace the held item's ModelInfo under its original key.
    del files[original]
    components["ModelInfoRef"] = "?" + MODEL_INFO_PATH
    files[path] = by.dump(doc)
    files[MODEL_INFO_PATH] = MODEL_INFO
    return by.build_sarc(files)


def prepare_ground_medals(romfs, mod, records):
    """Apply once to a private stage after the engine creates the pickup packs."""
    targets = {}
    for record in records:
        if record["metadata"]["kind"] not in {"pickup", "container"} or "local_item" in record:
            continue
        actor, pickup = record["actor"], record["pickup"]
        if (record.get("display_actor") != actor or not re.fullmatch(r"Item_AP_[0-9a-f]{12}", actor)
                or pickup != pickup_actor(actor, record["metadata"]["kind"]) or pickup in targets):
            raise ValueError("Invalid foreign ground pickup identity.")
        targets[pickup] = actor
    if not targets:
        return 0

    romfs, mod = Path(romfs), Path(mod)
    if (mod / MODEL_FILE).exists() or (romfs / MODEL_FILE).exists():
        raise ValueError("Archipelago ground medal model already exists.")
    codec = Codec((romfs / "Pack/ZsDic.pack.zs").read_bytes())
    frame = (mod / ap_item.NEW_MODEL_FILE).read_bytes()
    model = _lift_model(codec.decode(frame))
    outputs = {MODEL_FILE: codec.encode(model, frame)}
    table_path = TABLES["ActorInfo"]
    table_frame = (mod / table_path).read_bytes()
    raw_table = codec.decode(table_frame)
    table = by.load(raw_table)
    rows = {r["__RowId"]: r for r in table["root"] if r["__RowId"] in targets}
    growth = {}
    for pickup, actor in targets.items():
        row = rows.get(pickup)
        if (not row or row.get("ActorName") != actor
                or any(row.get(k) != v for k, v in ap_item.MODEL_INFO.items())):
            raise ValueError("Unexpected foreign ground pickup row: " + pickup)
        row["ModelProjectName"] = PROJECT
        # Cover both the raised idle model and the original get-item pose.
        upper = row["ModelAabbMax"]
        row["ModelAabbMax"] = dict(upper, Y=upper["Y"] + LIFT)
        path = f"Pack/Actor/{pickup}.pack.zs"
        origin = (mod / path).read_bytes()
        raw = codec.decode(origin)
        updated = _pickup_pack(raw, pickup, actor)
        growth[path] = max(0, len(updated) - len(raw))
        outputs[path] = codec.encode(updated, origin)
    new_table = by.dump(table)
    growth[table_path] = max(0, len(new_table) - len(raw_table))
    outputs[table_path] = codec.encode(new_table, table_frame)
    rest_frame = (mod / REST).read_bytes()
    rest, _ = grow_resources(codec.decode(rest_frame), growth)
    budget = max((len(model) + 8191) & ~4095, allocation(rest, ap_item.NEW_MODEL_FILE) or 0)
    rest, _ = add_resources(rest, {MODEL_FILE: budget})
    peer = INFO.format(ap_item.MODEL_ACTOR)
    native = sarc(codec.decode((romfs / f"Pack/Actor/{ap_item.MODEL_ACTOR}.pack.zs").read_bytes()))
    rest, _ = reserve_packed_resources(rest, codec.decode((romfs / REST).read_bytes()), [
        dict(path=MODEL_INFO_PATH, data=MODEL_INFO, peer=peer, peer_data=native[peer])])
    outputs[REST] = codec.encode(rest, rest_frame)
    for path, content in outputs.items():
        (mod / path).write_bytes(content)
    return len(targets)
