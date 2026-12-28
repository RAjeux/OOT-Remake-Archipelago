"""Read geographic tracker data from the player's own extracted game.

This module ships code and identifier references only. Its JSON, map textures and
actor occupancy grids belong in a private cache, never in the portable pack or
the source tree. ``extract(game, cache)`` is the public generator interface.
Projection and floor selection follow the native web tracker's project.rs.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
ASPECT = 2000 / 1440
GRID_W, GRID_H = 100, 72
VERSION = 10
# The rectangular ranch and lake cameras overlap open terrain in the field.
# Keep the tree pair and the two adult grasses on their measured field map.
FIELD_SURFACE_GRASS = {
    ("HyruleField_Child", "3749373667484950216"),
    ("HyruleField_Child", "15154370679873778361"),
    ("HyruleField_Adult", "11631894770326169336"),
    ("HyruleField_Adult", "9279676533195108628"),
}
# The scrub stands underground, offset from the hole on the surface map.
# Each age has its own HidingHole_FieldEntranceGo for the same AP check.
FIELD_SCRUB_ENTRANCES = {
    ("HyruleField_Child", "10364468093017215295"): "7531871516513968842",
    ("HyruleField_Adult", "1888007325063123154"): "14026572260168065670",
}
# Underground rewards can be several rooms away from the headstone or
# opening on the surface map. These are the two age-specific entry anchors,
# not reward actors. Both static and dynamic rewards use the static anchor.
SURFACE_ENTRANCES = {
    "Graveyard Shield Grave Chest": {
        "Graveyard_Child": "6920353977227857821", "Graveyard_Adult": "11486233462066044705"},
    "Graveyard Heart Piece Grave Chest": {
        "Graveyard_Child": "1667711317365414556", "Graveyard_Adult": "4777034352979618426"},
    "ZR Open Grotto Chest": {
        "ZoraRiver_Child": "15446115664186718191", "ZoraRiver_Adult": "17321193928923817093"},
}
# Both pots sit behind the south-east web of the field grotto. The second
# still has its original ranch label in existing rooms and tracker saves.
for name in ("HF Cow Grotto Cow", "HF Cow Grotto Pot 2", "LLR Talons House Pot 1"):
    SURFACE_ENTRANCES[name] = {
        "HyruleField_Child": "15837244506098381796", "HyruleField_Adult": "10284190572877245537"}
for age, anchor in (("Child", "14165928604775575922"), ("Adult", "18421251603336269150")):
    for number in range(1, 5):
        SURFACE_ENTRANCES[f"Zora River {age} Remake Pot {number}"] = {f"ZoraRiver_{age}": anchor}
# The six rupees are underground in the same Storms grotto. The trail has
# no basement map, so both ages should point to the surface opening.
for name in ("DMT Rock Red Rupee", *(f"Death Mountain Remake Rupee {n}" for n in range(1, 6))):
    SURFACE_ENTRANCES[name] = {
        "DeathMountainTrail_Child": "6854357539893764747", "DeathMountainTrail_Adult": "16532786447176481332"}
# These three pickups are below the field. The similarly named Child rupees
# are in the pond outside and keep their own surface positions.
for number in range(1, 4):
    SURFACE_ENTRANCES[f"Lake Hylia Remake Rupee {number}"] = {
        "HyruleField_Child": "7887082139448367154", "HyruleField_Adult": "15815128506208790747"}
# Both pairs sit below the southeast edge of the ranch, past the entrance.
for name in ("LLR Front Pot 4", *(f"LLR Rain Shed Pot {n}" for n in range(1, 4))):
    SURFACE_ENTRANCES[name] = {"HyruleField_Child": "10956081412177794257"}
# These five age-specific pickups are on the bottom of the pool in the
# Storms grotto west of the market. LLR Child Crate is on the surface.
for age, count, anchor in (("Child", 3, "4214786986057507022"), ("Adult", 2, "5725189644076114201")):
    for number in range(1, count + 1):
        SURFACE_ENTRANCES[f"Lon Lon Ranch {age} Remake Crate {number}"] = {f"HyruleField_{age}": anchor}
CAPTURE = "Game/MapCaptureInfo/MapCaptureInfo.game__MapCaptureInfo.bgyml"
MENU = "Game/MapMenuInfo/MapMenuInfo.game__ui__MapMenuInfo.bgyml"
PARAM = "Banc/BancBasedResource/MapParam.byml.zs"
SOURCE = ROOT / "client/ootrr_triforce/network_sources.json"
ADDITIONAL_SOURCE = ROOT / "client/ootrr_triforce/additional_sources.json"
TARGETS = ROOT / "moteur/ootrr-ap/data/tracker_targets.json"
ASTC_BLOCKS = [(4, 4), (5, 4), (5, 5), (6, 5), (6, 6), (8, 5),
               (8, 6), (8, 8), (10, 5), (10, 6), (10, 8), (10, 10),
               (12, 10), (12, 12)]


def _age(map_id):
    if "_Child" in map_id:
        return "child"
    if "_Adult" in map_id:
        return "adult"
    return None


def _map_id(path):
    stem = Path(path).name.removesuffix(".bcett.byml.zs")
    for suffix in ("_Static", "_Dynamic"):
        if stem.endswith(suffix):
            return stem.removesuffix(suffix).removesuffix("_Alternative")
    return None


def _target_anchor(target):
    anchor = target.get("anchor")
    if anchor is None and target.get("kind") not in ("gift", "shop"):
        anchor = target["id"].split(":", 1)[-1]
    return anchor


def _variant_room(variant, targets):
    """Use a room constraint only when it names this exact physical actor."""
    scene = Path(variant["file"]).parent.name
    rooms = {t["room"] for t in targets if t.get("grade") != "GUESS"
             and t.get("scene") == scene and isinstance(t.get("room"), int)
             and str(_target_anchor(t)) == str(variant["actor"])}
    return next(iter(rooms)) if len(rooms) == 1 else None


def _uv(cap, pos):
    return (0.5 + (pos[0] - cap["x"]) / cap["h"],
            0.5 + (pos[2] - cap["z"]) / cap["h"] * ASPECT)


def floor_index(floors, y, room_floors=()):
    """Return a zero based array index; native labels use min + this index."""
    if not floors or not floors["ys"]:
        return None
    ys = floors["ys"]
    allowed = [x - floors["min"] for x in room_floors
               if 0 <= x - floors["min"] < len(ys)]
    def at_height(indices):
        found = [i for i in indices if ys[i] <= y + 0.5]
        return max(found, key=lambda i: ys[i]) if found else None
    plain = at_height(range(len(ys)))
    plain = 0 if plain is None else plain
    if not allowed or plain in allowed:
        return plain
    chosen = at_height(allowed)
    return allowed[0] if chosen is None else chosen


def floor_label(floors, index):
    n = floors["min"] + index
    return f"B{-n}" if n < 0 else f"{n + 1}F"


def _codec(game):
    sys.path.insert(0, str(ROOT / "client"))
    from ootrr_triforce import app_runtime
    from ootrr_triforce.mod_codec import Codec
    # Source checkouts keep the native decompression DLL in dist/runtime.
    if (ROOT / "dist/runtime/libzstd.dll").is_file():
        app_runtime._resource_override = ROOT / "dist"
    return Codec((game / "Pack/ZsDic.pack.zs").read_bytes())


def _read(game, codec, path):
    from oot_rando.formats.byml_codec import load
    packed = (game / path).read_bytes()
    return load(codec.decode(packed) if str(path).endswith(".zs") else packed)["root"]


def _gob_addr(x, y, width, gobs):
    stride = (width + 3) // 4
    return ((y // (8 * gobs)) * 512 * gobs * stride
            + (x // 4) * 512 * gobs + ((y % (8 * gobs)) // 8) * 512
            + (y & 1) * 16 + ((y >> 1) & 1) * 32 + (x & 1) * 64
            + ((y >> 2) & 1) * 128 + ((x >> 1) & 1) * 256)


def _decode_bntx_texture(b, texture=None, label='BNTX'):
    """Decode one exact texture from a BNTX, including shared UI archives."""
    from PIL import Image
    import texture2ddecoder

    def field(fmt, offset):
        if offset < 0 or offset + struct.calcsize(fmt) > len(b):
            raise ValueError(f"Texture field outside file: {label}")
        return struct.unpack_from(fmt, b, offset)[0]

    def pointer(offset):
        value = field('<Q', offset)
        if value >= len(b):
            raise ValueError(f"Texture pointer outside file: {label}")
        return value

    if len(b) < 0x40 or b[:4] != b"BNTX":
        raise ValueError(f"Not a BNTX texture: {label}")
    count = field('<I', 0x24)
    if not 0 < count <= 8192:
        raise ValueError(f"Unexpected texture count {count}: {label}")
    ptr = pointer(0x28)
    o = None
    for index in range(count if texture is not None else 1):
        candidate = pointer(ptr + 8 * index)
        if b[candidate:candidate + 4] != b'BRTI' or candidate + 0x78 > len(b):
            raise ValueError(f"Invalid texture header: {label}")
        if texture is None:
            o = candidate
            break
        name_ptr = pointer(candidate + 0x60)
        length = field('<H', name_ptr)
        if length > 256 or name_ptr + 2 + length > len(b):
            raise ValueError(f"Texture name outside file: {label}")
        name = b[name_ptr + 2:name_ptr + 2 + length].decode('utf-8', errors='replace')
        if name == texture:
            o = candidate
            break
    if o is None:
        raise ValueError(f"Missing texture {texture}: {label}")
    fmt, = struct.unpack_from("<I", b, o + 0x1C)
    w, h = struct.unpack_from("<II", b, o + 0x24)
    if not 0 < w <= 8192 or not 0 < h <= 8192:
        raise ValueError(f"Unexpected texture size {w}x{h}: {label}")
    block_type = (fmt >> 8) - 0x2D
    if not 0 <= block_type < len(ASTC_BLOCKS) or fmt & 0xFF not in (1, 6):
        raise ValueError(f"Unsupported BNTX format {fmt:#x}: {label}")
    bw, bh = ASTC_BLOCKS[block_type]
    layout, = struct.unpack_from("<I", b, o + 0x34)
    gobs = 1 << (layout & 7)
    mips = pointer(o + 0x70)
    offset = pointer(mips)
    allocation = field('<I', o + 0x50)
    cols, rows = math.ceil(w / bw), math.ceil(h / bh)
    linear = bytearray(cols * rows * 16)
    for y in range(rows):
        for x in range(cols):
            source = offset + _gob_addr(x, y, cols, gobs)
            dest = (y * cols + x) * 16
            block = b[source:source + 16]
            if len(block) != 16 or allocation and source + 16 > offset + allocation:
                raise ValueError(f"Texture block outside file: {label}")
            linear[dest:dest + 16] = block
    rgba = texture2ddecoder.decode_astc(bytes(linear), w, h, bw, bh)
    image = Image.frombytes("RGBA", (w, h), rgba, "raw", "BGRA")
    selectors = b[o + 0x58:o + 0x5C]
    if selectors != bytes((2, 3, 4, 5)):
        if any(s > 5 for s in selectors):
            raise ValueError(f"Unsupported texture component selector: {label}")
        channels = image.split()
        choices = (Image.new("L", image.size, 0), Image.new("L", image.size, 255), *channels)
        image = Image.merge("RGBA", tuple(choices[s] for s in selectors))
    return image


def _decode_texture(game, codec, relative):
    """Decode the first BNTX texture without modifying the game file."""
    return _decode_bntx_texture(codec.decode((game / relative).read_bytes()), label=str(relative))


def _texture_for(game, texture, floors, index):
    field = Path("UI/CustomTex/Map/Field") / f"{texture}.bntx.zs"
    if (game / field).is_file():
        return field
    if not floors:
        return None
    label = floor_label(floors, index)
    folder = game / "UI/CustomTex/Map/Dungeon"
    # Later state variants omit ceilings and dungeon puzzle obstructions. These
    # are illustrative maps only; availability comes from the save bridge.
    prefix = f"{texture}_{label}_"
    candidates = sorted(p for p in folder.glob(f"{prefix}*Main.bntx.zs"))
    if candidates:
        # Water-level art uses Lv1 for the dry floor plan, not flooded Lv3.
        dry = [p for p in candidates if "_Lv1_" in p.name]
        candidates = dry or candidates
        return candidates[-1].relative_to(game)
    return None


def _write_art(game, codec, maps, cache):
    errors = []
    for entry in maps.values():
        texture = entry.get("texture")
        count = len(entry["floors"]["ys"]) if entry["floors"] else 1
        entry["art"] = [None] * count
        if not texture:
            continue
        for index in range(count):
            relative = _texture_for(game, texture, entry["floors"], index)
            if relative is None:
                continue
            png = cache / "art" / f"{entry['id']}_{index}.png"
            png.parent.mkdir(parents=True, exist_ok=True)
            try:
                if not png.is_file() or png.stat().st_mtime < (game / relative).stat().st_mtime:
                    _decode_texture(game, codec, relative).save(png)
                entry["art"][index] = str(png.resolve())
            except (ImportError, ValueError, OSError) as exc:
                errors.append(f"{relative}: {exc}")
    return errors


def extract(game, cache, *, native_art=True, refresh=False):
    """Export calibrated maps and AP-name pins into an explicitly private cache.

    ``maps[].art`` is indexed by the same zero based floor index as each pin.
    Missing source positions remain absent; callers can present an honest list
    instead of assigning invented geographic coordinates.
    """
    game, cache = Path(game).resolve(), Path(cache).resolve()
    cache.mkdir(parents=True, exist_ok=True)
    if not (game / MENU).is_file():
        raise ValueError(f"Extracted game has no {MENU}: {game}")
    bancs = sorted((game / "Banc").rglob("*.bcett.byml.zs"))
    signature = hashlib.sha256(f"map-data-v{VERSION}\n".encode())
    for catalogue in (SOURCE, ADDITIONAL_SOURCE, TARGETS):
        signature.update(hashlib.sha256(catalogue.read_bytes()).digest())
    for p in [Path(__file__), *(game / x for x in (CAPTURE, MENU, PARAM)), *bancs]:
        st = p.stat()
        signature.update(f"{p}:{st.st_size}:{st.st_mtime_ns}\n".encode("utf-8"))
    digest = signature.hexdigest()
    output = cache / "map-data.json"
    if output.is_file() and not refresh:
        prior = json.loads(output.read_text(encoding="utf-8"))
        art_ok = (not native_art or (not prior.get("art_errors") and
                  all(Path(p).is_file() for m in prior.get("maps", [])
                      for p in m.get("art", []) if p)))
        if (prior.get("format") == VERSION and prior.get("signature") == digest
                and prior.get("native_art") == native_art and art_ok):
            return prior
    codec = _codec(game)
    captures = _read(game, codec, CAPTURE)["MapCaptureParamArray"]
    menu = _read(game, codec, MENU)["MapMenuParamArray"]
    params = _read(game, codec, PARAM)
    maps = {}
    # Prefer the dedicated entry over a child/adult alias in another menu row.
    # In particular GanonCastle also occurs in the HyruleCastle menu entry,
    # whose child camera is hundreds of metres away from the adult scene.
    for i, row in enumerate(menu):
        cap = captures[i]
        camera = cap.get("CameraPos", {})
        for j, map_id in enumerate(row.get("BancName", [])):
            if not map_id:
                continue
            if map_id in maps and (maps[map_id]["place"] == map_id
                                    or row["LocationName"] != map_id):
                continue
            p = params.get(map_id, {})
            ys = [f["TransY"] for f in p.get("Floor", []) if "TransY" in f]
            maps[map_id] = dict(id=map_id, place=row["LocationName"], age=_age(map_id),
                cap={"x": camera["X"], "z": camera["Z"], "h": cap["Height"]},
                floors={"min": p.get("MinFloor", 0), "ys": ys} if ys else None,
                texture=(row.get("TextureName", []) + [None] * 3)[j], art=[], shapes=[],
                calibration="native")
    sources = json.loads(SOURCE.read_text(encoding="utf-8"))["sources"]
    additions = json.loads(ADDITIONAL_SOURCE.read_text(encoding="utf-8"))["sources"]
    if sources.keys() & additions.keys():
        raise ValueError("Duplicate location in additional tracker sources")
    sources.update(additions)
    from ootrr_triforce.catalog import LOCATION_IDS
    for name in LOCATION_IDS:
        sources.setdefault(name, {})
    targets = json.loads(TARGETS.read_text(encoding="utf-8"))["targets"]
    target_names = defaultdict(list)
    slingshot_grass = defaultdict(list)
    for target in targets:
        if target.get("ootr"):
            target_names[target["ootr"]].append(target)
        elif (target.get("scene") == "InsideTheDekuTree" and target.get("room") == 2
              and target.get("kind") == "grass" and target.get("name")):
            # The pit lies below the floor threshold, but only the slingshot
            # room's map shows it. Native names can constrain an exact actor
            # here without becoming fallback aliases for unrelated checks.
            slingshot_grass[target["name"]].append(target)
    by_file_hash, by_scene_hash, by_file_actor, by_actor = {}, defaultdict(list), defaultdict(list), defaultdict(list)
    every = defaultdict(list)
    for path in bancs:
        map_id = _map_id(path)
        if (not map_id or path.parent.name in ("DreamWorld", "SageRoom")
                or map_id.startswith("Demo_")):
            continue
        relative = path.relative_to(game).as_posix()
        scene = path.parent.name
        document = _read(game, codec, relative)
        for actor in document.get("Actors", []):
            pos = actor.get("Translate")
            if not isinstance(pos, list) or len(pos) != 3:
                continue
            pos = [float(x) for x in pos]
            if not all(math.isfinite(x) for x in pos):
                continue
            spot = {"map": map_id, "pos": pos, "file": relative,
                    "actor": str(actor.get("Hash", "")), "gyaml": actor.get("Gyaml", "")}
            if spot["gyaml"] == "DestinationAnchor":
                spot["name"] = actor.get("Name")
            every[map_id].append(spot)
            by_file_hash[relative, spot["actor"]] = spot
            by_scene_hash[scene, spot["actor"]].append(spot)
            by_file_actor[relative, spot["gyaml"]].append(spot)
            by_actor[spot["gyaml"]].append(spot)
    # Some remake places (training ground, tower and small interiors) have no
    # menu illustration. An explicit actor-bounds map is still spatially true.
    for map_id, actors in every.items():
        if map_id in maps:
            continue
        xs, zs = [s["pos"][0] for s in actors], [s["pos"][2] for s in actors]
        p = params.get(map_id, {})
        ys = [f["TransY"] for f in p.get("Floor", []) if "TransY" in f]
        maps[map_id] = dict(id=map_id, place=re.sub(r"_(Adult|Child)$", "", map_id),
            age=_age(map_id), cap={"x": (min(xs) + max(xs)) / 2,
            "z": (min(zs) + max(zs)) / 2,
            "h": max(max(xs) - min(xs), (max(zs) - min(zs)) * ASPECT, 30) * 1.08},
            floors={"min": p.get("MinFloor", 0), "ys": ys} if ys else None,
            texture=None, art=[], shapes=[], calibration="actor_bounds")

    def pin(spot, room=None, provenance="variant"):
        map_id, pos = spot["map"], spot["pos"]
        if map_id.startswith("HyruleField_") and (map_id, spot["actor"]) not in FIELD_SURFACE_GRASS:
            suffix = map_id.removeprefix("HyruleField")
            for sub in ("LonLonRanch", "LakeHylia"):
                candidate = sub + suffix
                if candidate in maps:
                    u, v = _uv(maps[candidate]["cap"], pos)
                    if 0 <= u <= 1 and 0 <= v <= 1:
                        map_id = candidate
                        break
        m = maps[map_id]
        u, v = _uv(m["cap"], pos)
        room_floors = []
        rooms = params.get(map_id, {}).get("Room", [])
        if isinstance(room, int) and 0 <= room < len(rooms):
            room_floors = rooms[room].get("Floor", [])
        return dict(map=map_id, floor=floor_index(m["floors"], pos[1], room_floors),
                    u=round(u, 7), v=round(v, 7), tray=not (0 <= u <= 1 and 0 <= v <= 1),
                    pos=[round(x, 6) for x in pos], age=_age(spot["map"]), provenance=provenance)

    grids = {}
    for actors in every.values():
        for spot in actors:
            p = pin(spot)
            if p["tray"]:
                continue
            cells = grids.setdefault((p["map"], p["floor"]), bytearray(GRID_W * GRID_H))
            x, y = min(int(p["u"] * GRID_W), GRID_W - 1), min(int(p["v"] * GRID_H), GRID_H - 1)
            cells[y * GRID_W + x] = 1
    for (map_id, floor), cells in grids.items():
        rows = []
        for y in range(GRID_H):
            row = cells[y * GRID_W:(y + 1) * GRID_W]
            rows.append("".join(format(sum(row[x + i] << (3 - i) for i in range(4)), "x")
                                for x in range(0, GRID_W, 4)))
        maps[map_id]["shapes"].append({"floor": floor, "rows": rows})
    locations, missing = {}, []
    for name, source in sources.items():
        resolved = []
        for variant in source.get("variants", []):
            spot = by_file_hash.get((variant["file"], str(variant["actor"])))
            if spot:
                room_targets = target_names.get(name) or slingshot_grass.get(name, ())
                resolved.append((spot, _variant_room(variant, room_targets), "variant"))
        # Source metadata is authoritative. Old target aliases only supplement
        # flow rewards that have no physical placement variant.
        if not resolved:
            for target in target_names.get(name, []):
                # The older native table explicitly labels some OoTR aliases
                # GUESS. A known actor position does not confirm that alias.
                if target.get("grade") == "GUESS":
                    continue
                anchor = _target_anchor(target)
                # Key-based targets can name different physical actors for
                # child/adult. The primary ID alone drops the other age's pin.
                anchors = [anchor]
                if target.get('how') == 'key' and not target.get('anchor'):
                    anchors.extend(target.get('keys') or [])
                for physical in dict.fromkeys(str(a) for a in anchors if a is not None):
                    for spot in by_scene_hash.get((target.get("scene"), physical), []):
                        resolved.append((spot, target.get("room"), "target_anchor"))
        if not resolved:
            for keeper in source.get("keepers", []):
                for file in source.get("bancs", []):
                    resolved.extend((spot, None, "shopkeeper") for spot in by_file_actor.get((file, keeper), []))
        if not resolved:
            # Named NPC flows identify a physical actor without guessing a
            # reward's whereabouts from its item or its AP region label.
            npc_names = set()
            for flow in source.get("flow_edits", []):
                stem = Path(flow.get("file", "")).name.removesuffix(".bfevfl.zs")
                if stem.startswith("Npc_"):
                    npc_names.add(stem)
                npc_names.update(e for e in flow.get("entries", []) if e.startswith("Enemy_Scrub_Business_"))
            for actor in sorted(npc_names):
                resolved.extend((spot, None, "flow_actor") for spot in by_actor.get(actor, []))
        pins, seen = [], set()
        for spot, room, provenance in resolved:
            anchor = SURFACE_ENTRANCES.get(name, {}).get(spot["map"])
            anchor_file = spot["file"].replace("_Dynamic.bcett", "_Static.bcett")
            if name == "HF Deku Scrub Grotto" and spot["gyaml"] == "Enemy_Scrub_Business":
                anchor = FIELD_SCRUB_ENTRANCES.get((spot["map"], spot["actor"]))
                anchor_file = spot["file"]
            entrance = by_file_hash.get((anchor_file, anchor)) if anchor else None
            if entrance and entrance.get("name") == "HidingHole_FieldEntranceGo":
                spot, room, provenance = entrance, None, "grotto_entrance"
            p = pin(spot, room, provenance)
            key = p["map"], tuple(p["pos"])
            if key not in seen:
                seen.add(key)
                pins.append(p)
        locations[name] = pins
        if not pins:
            missing.append(name)
    errors = _write_art(game, codec, maps, cache) if native_art else []
    data = {"format": VERSION, "signature": digest, "native_art": native_art,
            "maps": list(maps.values()), "locations": locations,
            "missing": missing, "art_errors": errors,
            "notice": "PRIVATE local game-derived cache; exclude from source and portable archives."}
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(output)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path)
    parser.add_argument("--cache", type=Path, default=ROOT / "build/private-map-cache")
    parser.add_argument("--no-art", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    data = extract(args.game, args.cache, native_art=not args.no_art, refresh=args.refresh)
    print(json.dumps({"cache": str(args.cache / "map-data.json"), "maps": len(data["maps"]),
        "mapped_locations": sum(bool(p) for p in data["locations"].values()),
        "missing_locations": len(data["missing"]), "art_errors": data["art_errors"]}, ensure_ascii=True))


if __name__ == "__main__":
    main()
