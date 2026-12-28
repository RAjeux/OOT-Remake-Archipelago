"""Attach the moat's idle light to submerged AP pickups, never to the map."""
from pathlib import Path
import tempfile

from oot_rando.formats import byml_codec as by
from oot_rando.formats.inspect_resources import sarc
from oot_rando.game.resource_allocations import add_resources, allocation, grow_resources
from .engine import run_engine
from .mod_codec import Codec
from .network_containers import REST, presence_records
from .presentation_models import TABLES
from .water_glow_effect import DONOR, USER, glow_effect

# Verified against v1.1.1 water surfaces for every layout of each location.
# Several Hyrule Field pickups have misleading area names. The shallow puddles,
# the ledges on Zora's River and the heart behind the waterfall are dry targets.
SUBMERGED = frozenset({
    *(f"Zora River Remake Rupee {i}" for i in range(1, 21)),
    *(f"ZF Underwater Adult Remake Rupee {i}" for i in range(1, 17)),
    "ZF Bottom Freestanding PoH",
    "LH Underwater Item", "Hyrule Field Adult Remake Rupee 1",
    "LH Lab Remake Rupee 1", "LH Lab Remake Rupee 2",
    *(f"LH Lab Child Remake Rupee {i}" for i in range(1, 4)),
    *(f"Lake Hylia Child Remake Rupee {i}" for i in range(1, 9)),
    *(f"Lake Hylia Adult Remake Rupee {i}" for i in range(1, 5)),
    "Kokiri Forest Child Remake Rupee 2", "Kokiri Forest Child Remake Rupee 3",
    *(f"Deku Tree Before Boss Remake Heart {i}" for i in (1, 3, 6)),
})

LINKS = "ELink2/elink2.Product.110.belnk.zs"
EFFECT = "Effect/{}.Nin_Ounce_NVN2.vsetb.byml.zs"
PARAM = "Component/ELink/{}.engine__component__ELinkParam.bgyml"
XLINK = "?Component/XLink/ActorBasic.engine__component__XLinkParam.bgyml"
ACTOR = "Actor/{}.engine__actor__ActorParam.bgyml"
PACK = "Pack/Actor/{}.pack.zs"


def _links(raw):
    # Only the effective link table is exposed to the engine. A vanilla copy
    # would discard the other ELink changes already applied to this room.
    with tempfile.TemporaryDirectory(prefix="ap-glow-") as tmp:
        stage = Path(tmp)
        (stage / "links.bin").write_bytes(raw)
        run_engine("water-glow", {}, stage)
        return (stage / "with-glow.bin").read_bytes()


def _attach(raw, pickup, param):
    files = sarc(raw)
    path = ACTOR.format(pickup)
    actor = by.load(files[path])
    components = actor["root"]["Components"]
    if (components.get("ELinkRef") or components.get("XLinkRef") not in (None, XLINK)
            or PARAM.format(USER) in files):
        raise ValueError("Unexpected existing AP pickup effect.")
    components.update(ELinkRef="?" + PARAM.format(USER), XLinkRef=XLINK)
    original_size = len(files[path])
    files[path] = by.dump(actor)
    files[PARAM.format(USER)] = param
    return by.build_sarc(files), max(0, len(files[path]) - original_size)


def prepare_water_glow(romfs, mod, records):
    """Apply once to the private stage after the engine assigns unique pickup packs."""
    pickups = set()
    seen = set()
    for record in presence_records(records):
        pickup = record["pickup"]
        if pickup in seen:
            raise ValueError("Shared AP pickup identity for underwater effects.")
        seen.add(pickup)
        if record["name"] in SUBMERGED:
            pickups.add(pickup)
    if not pickups:
        return 0

    romfs, mod = Path(romfs).resolve(), Path(mod).resolve()
    if (mod.name != "romfs" or mod.parent.name != "Archipelago"
            or mod.is_relative_to(romfs) or romfs.is_relative_to(mod)):
        raise ValueError("Expected a staged Archipelago mod for underwater effects.")
    effect_path = EFFECT.format(USER)
    if (romfs / effect_path).exists() or (mod / effect_path).exists():
        raise ValueError("Underwater AP effect already exists.")
    codec = Codec((romfs / "Pack/ZsDic.pack.zs").read_bytes())
    changed, growth = {}, {}

    def replace(path, frame, raw, updated):
        changed[path] = codec.encode(updated, frame)
        growth[path] = max(0, len(updated) - len(raw))

    donor = sarc(codec.decode((romfs / PACK.format(DONOR)).read_bytes()))
    param = by.load(donor[PARAM.format(DONOR)])
    if (param["root"] != {"UserName": DONOR} or
            by.load(donor[ACTOR.format(DONOR)])["root"]["Components"]["XLinkRef"] != XLINK):
        raise ValueError("Unexpected native underwater effect.")
    param["root"]["UserName"] = USER
    param = by.dump(param)
    frame = (romfs / EFFECT.format(DONOR)).read_bytes()
    changed[effect_path] = codec.encode(glow_effect(codec.decode(frame)), frame)

    table_path = TABLES["ActorInfo"]
    frame = (mod / table_path).read_bytes()
    raw = codec.decode(frame)
    table = by.load(raw)
    rows = {r["__RowId"]: r for r in table["root"] if r["__RowId"] in pickups}
    if set(rows) != pickups or any(row.get("ELinkUserName") for row in rows.values()):
        raise ValueError("Unexpected AP underwater pickup registration.")
    for row in rows.values():
        row["ELinkUserName"] = USER
        row["InstanceHeapSize"] += 8192
    replace(table_path, frame, raw, by.dump(table))

    for pickup in sorted(pickups):
        path = PACK.format(pickup)
        frame = (mod / path).read_bytes()
        raw = codec.decode(frame)
        updated, growth[ACTOR.format(pickup)] = _attach(raw, pickup, param)
        replace(path, frame, raw, updated)

    frame = ((mod / LINKS) if (mod / LINKS).is_file() else (romfs / LINKS)).read_bytes()
    raw = codec.decode(frame)
    replace(LINKS, frame, raw, _links(raw))
    rest_frame = (mod / REST).read_bytes()
    rest, _ = grow_resources(codec.decode(rest_frame), growth)
    # Both private names have the donor's byte length. The effect and
    # parameter require exactly the same allocations as their native peers.
    native = codec.decode((romfs / REST).read_bytes())
    sizes = {pattern.format(USER): allocation(native, pattern.format(DONOR))
             for pattern in (PARAM, EFFECT)}
    rest, _ = add_resources(rest, sizes)
    changed[REST] = codec.encode(rest, rest_frame)
    for path, data in changed.items():
        target = mod / path
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(data)
    return len(pickups)
