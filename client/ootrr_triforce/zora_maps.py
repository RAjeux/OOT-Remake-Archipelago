"""Let LocationArea register a visit even if the story intro never ran."""
from pathlib import Path

from oot_rando.formats.byml_writer import _array_slots, _dict_entry
from oot_rando.formats.inspect_resources import Byml

from .mod_codec import Codec
from .save_bridge import atomic

LOCATION_TABLE = "RSDB/Location.Product.111.rstbl.byml.zs"
INTRO_ONLY = "IsShowLocationUIFirstTimeInDemo"
AREAS = frozenset(f"Work/Location/{name}.game__location__Location.gyml"
                  for name in ("ZoraDomain", "InsideJabuJabuBelly"))


def patch_locations(raw):
    # Alternate entrances can miss Goto_ZoraDomain. The water quest may
    # already be past the Jabu arrival scene. Changing the display policy
    # lets the native area sensor record the actual visit in either case.
    table = Byml(raw)
    output = bytearray(raw)
    seen = set()
    for row, (kind, slot) in zip(table.root, _array_slots(table, table.u32(12)), strict=True):
        if kind != 0xc1:
            raise ValueError("Invalid location table row.")
        name = row.get("__RowId")
        if name not in AREAS:
            continue
        field = _dict_entry(table, table.u32(slot), INTRO_ONLY)
        if name in seen or not field or field[0] != 0xd0 or table.u32(field[1]) not in (0, 1):
            raise ValueError("Unexpected Zora location display setting.")
        seen.add(name)
        output[field[1]:field[1] + 4] = bytes(4)
        row[INTRO_ONLY] = False
    result = bytes(output)
    if seen != AREAS or Byml(result).root != table.root:
        raise ValueError("Cannot verify Zora location table.")
    return result


def prepare_zora_maps(romfs, mod):
    romfs, mod = Path(romfs).resolve(), Path(mod).resolve()
    if mod == romfs or mod.is_relative_to(romfs):
        raise ValueError("Expected a staged mod for the location table.")
    target = mod / LOCATION_TABLE
    original = target if target.is_file() else romfs / LOCATION_TABLE
    codec = Codec((romfs / "Pack/ZsDic.pack.zs").read_bytes())
    frame = original.read_bytes()
    raw = codec.decode(frame)
    patched = patch_locations(raw)
    if patched != raw:
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic(target, codec.encode(patched, frame))
