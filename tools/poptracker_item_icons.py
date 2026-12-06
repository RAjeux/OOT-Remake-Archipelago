"""Read native item UI textures into the local tracker's private cache.

The catalogue contains reward actors, which are not always the inventory actors.
ActorInfo.ActorName and PouchActorInfo.BundleActor provide the game's own links
to the icon names. Shared UI textures follow the native web tracker icon map.
The game files are only read; callers receive paths to raw transparent PNGs.
"""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
from ootrr_triforce.catalog import ITEM_DATA, ITEM_IDS

VERSION = 1
ICON_DIR = "UI/Tex/Icon"
COMMON = "UI/Layout2Archive/Common.Product.100.Nin_Ounce_NVN2.bntx.zs"
ACTOR_TABLE = "RSDB/ActorInfo.Product.111.rstbl.byml.zs"
POUCH_TABLE = "RSDB/PouchActorInfo.Product.111.rstbl.byml.zs"

# The first six songs have their original UI colors. The warp-song masks are
# tinted with the same RGB values as web/src/tracker/icon_map.rs.
SHARED = {
    "Item_Stone_Forest": ("DataFileImportantIcon_00", None),
    "Item_Stone_Fire": ("DataFileImportantIcon_01", None),
    "Item_Stone_Water": ("DataFileImportantIcon_02", None),
    "Item_Medal_Light": ("DataFileImportantIcon_03", None),
    "Item_Medal_Forest": ("DataFileImportantIcon_04", None),
    "Item_Medal_Fire": ("DataFileImportantIcon_05", None),
    "Item_Medal_Water": ("DataFileImportantIcon_06", None),
    "Item_Medal_Spirit": ("DataFileImportantIcon_07", None),
    "Item_Medal_Shadow": ("DataFileImportantIcon_08", None),
    "Obj_Heart_Piece": ("CollectHeartBase_00", None),
    "Item_Melody_ZeldaLullaby": ("OcarinaMelodyIcon_00", None),
    "Item_Melody_EponaSong": ("OcarinaMelodyIcon_01", None),
    "Item_Melody_SariaSong": ("OcarinaMelodyIcon_02", None),
    "Item_Melody_SunSong": ("OcarinaMelodyIcon_03", None),
    "Item_Melody_TimeSong": ("OcarinaMelodyIcon_04", None),
    "Item_Melody_StormSong": ("OcarinaMelodyIcon_05", None),
    "Item_Melody_ScarecrowSong": ("OcarinaMelodyIcon_06", None),
    "Item_Melody_ForestMinuet": ("OcarinaMelodyIcon_07", (112, 214, 110)),
    "Item_Melody_FireBolero": ("OcarinaMelodyIcon_08", (240, 104, 84)),
    "Item_Melody_WaterSerenade": ("OcarinaMelodyIcon_09", (110, 160, 250)),
    "Item_Melody_SpiritRequiem": ("OcarinaMelodyIcon_10", (244, 160, 82)),
    "Item_Melody_ShadowNocturne": ("OcarinaMelodyIcon_11", (184, 128, 240)),
    "Item_Melody_LightPrelude": ("OcarinaMelodyIcon_12", (240, 220, 100)),
}

# The remake distinguishes pickup meshes from the inventory artwork of arrows
# and the hammer. The treasure-game key has the ordinary small-key appearance.
ICON_ALIASES = {
    "Item_Arrow_Fire": "Item_Arrow_Fire_PouchIcon",
    "Item_Arrow_Ice": "Item_Arrow_Ice_PouchIcon",
    "Item_Arrow_Light": "Item_Arrow_Light_PouchIcon",
    "Item_Hammer": "Item_Hammer_PouchIcon",
    "Obj_MiniGame_SmallKey": "Item_Dungeon_SmallKey",
}


def _signature(game):
    digest = hashlib.sha256()
    for path in (Path(__file__), ROOT / "tools/poptracker_map_data.py",
                 ROOT / "client/ootrr_triforce/catalog.py"):
        digest.update(path.read_bytes())
    sources = [game / rel for rel in (COMMON, ACTOR_TABLE, POUCH_TABLE,
                                      "Pack/ZsDic.pack.zs")]
    sources.extend(sorted((game / ICON_DIR).glob("*.bntx.zs")))
    for path in sources:
        digest.update(str(path).encode("utf-8"))
        try:
            stat = path.stat()
            digest.update(f":{stat.st_size}:{stat.st_mtime_ns}\n".encode("ascii"))
        except OSError:
            digest.update(b":missing\n")
    return digest.hexdigest()


def _cached(output, signature):
    try:
        value = json.loads(output.read_text(encoding="utf-8"))
        if value.get("format") != VERSION or value.get("signature") != signature:
            return None
        if set(value["items"]) != {str(n) for n in ITEM_IDS.values()}:
            return None
        for item in value["items"].values():
            for path in [item["base"], *item["stages"]]:
                if path is not None and not Path(path).is_file():
                    return None
        # A partial decode should be retried on the next launch, rather than
        # permanently retaining an error after a missing dependency is repaired.
        return value if not value.get("errors") else None
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _actor_from_path(value):
    if not isinstance(value, str):
        return None
    return value.rsplit("/", 1)[-1].removesuffix(".engine__actor__ActorParam.gyml")


def _resolve_source(game, actor, actors, pouch, seen=None):
    """Return (relative BNTX, texture name, RGB tint), following native links."""
    if not isinstance(actor, str) or not actor:
        return None
    seen = set() if seen is None else seen
    if actor in seen:
        return None
    seen.add(actor)
    if actor in SHARED:
        texture, tint = SHARED[actor]
        return COMMON, texture, tint
    alias = ICON_ALIASES.get(actor)
    if alias:
        source = _resolve_source(game, alias, actors, pouch, seen)
        if source:
            return source
    relative = f"{ICON_DIR}/{actor}.bntx.zs"
    if (game / relative).is_file():
        return relative, actor, None
    native_name = actors.get(actor, {}).get("ActorName")
    if native_name and native_name != actor:
        source = _resolve_source(game, native_name, actors, pouch, seen)
        if source:
            return source
    bundle = _actor_from_path(pouch.get(actor, {}).get("BundleActor"))
    if bundle:
        return _resolve_source(game, bundle, actors, pouch, seen)
    return None


def _tint(image, tint):
    if tint is None:
        return image
    from PIL import Image
    channels = image.convert("RGBA").split()
    rgb = [channel.point([(n * color + 127) // 255 for n in range(256)])
           for channel, color in zip(channels[:3], tint)]
    return Image.merge("RGBA", (*rgb, channels[3]))


def _coverage(items):
    missing = [name for name, number in ITEM_IDS.items()
               if items[str(number)]["base"] is None]
    stages = [path for item in items.values() for path in item["stages"]]
    return {
        "items_total": len(items),
        "items_native": len(items) - len(missing),
        "items_fallback": len(missing),
        "stages_total": len(stages),
        "stages_native": sum(path is not None for path in stages),
        "missing_names": missing,
    }


def extract_item_icons(game, cache, *, refresh=False):
    """Extract raw PNGs and return stable AP-ID to native-art references.

    ``items[str(AP id)]`` contains ``base`` (path or None) and ``stages``
    (one path/None per progressive tier, or [] for ordinary items). A missing
    native texture remains None so the renderer can retain its original icon.
    The manifest and all PNGs are written inside ``cache`` only.
    """
    from poptracker_map_data import _codec, _read, _decode_bntx_texture

    game, cache = Path(game).resolve(), Path(cache).resolve()
    if cache.is_relative_to(game):
        raise ValueError("The item icon cache must be outside the game folder.")
    signature = _signature(game)
    output = cache / "item-icons.json"
    if not refresh:
        prior = _cached(output, signature)
        if prior is not None:
            return prior
    cache.mkdir(parents=True, exist_ok=True)
    codec = _codec(game)
    errors = []

    def table(relative):
        try:
            return {row["__RowId"]: row for row in _read(game, codec, relative)}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors.append(f"{relative}: {exc}")
            return {}

    actors, pouch = table(ACTOR_TABLE), table(POUCH_TABLE)
    references, wanted = {}, defaultdict(set)
    for name, number in ITEM_IDS.items():
        item = ITEM_DATA[name]
        tiers = item.get("tiers") or []
        # A trap's reward actor is a disguise, not an icon for the trap itself.
        targets = tiers or [item.get("actor")]
        sources = [None if item.get("mode") == "trap" else
                   _resolve_source(game, actor, actors, pouch) for actor in targets]
        references[str(number)] = sources, bool(tiers)
        for source in sources:
            if source:
                wanted[source[0]].add(source)

    rendered = {}
    for relative, sources in sorted(wanted.items()):
        try:
            # COMMON is large. Decode this archive once, produce its selected
            # textures, then release it before reading the next source file.
            data = codec.decode((game / relative).read_bytes())
            for source in sorted(sources):
                _, texture, tint = source
                name = texture + ("_" + "_".join(map(str, tint)) if tint else "")
                png = cache / "art" / f"{name}.png"
                try:
                    image = _tint(_decode_bntx_texture(data, texture, label=relative), tint)
                    png.parent.mkdir(parents=True, exist_ok=True)
                    temporary = png.with_suffix(".tmp")
                    image.save(temporary, format="PNG")
                    temporary.replace(png)
                    rendered[source] = str(png.resolve())
                except (ImportError, OSError, ValueError, TypeError) as exc:
                    errors.append(f"{relative} / {texture}: {exc}")
            del data
        except (ImportError, OSError, ValueError, TypeError) as exc:
            errors.append(f"{relative}: {exc}")

    items = {}
    for number, (sources, is_progressive) in references.items():
        paths = [rendered.get(source) for source in sources]
        items[number] = {"base": paths[0], "stages": paths if is_progressive else []}
    result = {"format": VERSION, "signature": signature, "items": items,
              "errors": errors, "coverage": _coverage(items)}
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(output)
    return result
