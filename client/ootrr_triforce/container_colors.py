"""Tint just the randomized breakables selected by this player's YAML.

Match each drop and collection gate before changing its holder.
The object's placement, contents, physics and save flags are left intact.
"""
from collections import defaultdict
from pathlib import Path
import tempfile

from oot_rando.formats import byml_codec as by
from oot_rando.game.resource_allocations import add_resources, grow_resources, reserve_packed_resources
from . import container_respawn as respawn
from .container_models import colored_actor, prepare_models
from .engine import run_engine
from .mod_codec import Codec
from .network_containers import CLASSES, REST, _actor, container_records
from .presentation_models import TABLES


KINDS = {"pot", "flying_pot", "crate", "rock", "grass"}


def _register(rows, key, parents, projects):
    indexed = {row["__RowId"]: row for row in rows}
    for original, project in sorted(projects.items()):
        alias = colored_actor(original)
        if alias in indexed:
            raise ValueError("Duplicate colored container: " + alias)
        row = dict(indexed[parents[original]], __RowId=alias)
        if key == "ActorInfo":
            row["ModelProjectName"] = project
            row["InstanceHeapSize"] += 4096
        if original in CLASSES["flying_pot"]:
            # Only the palette animation would override the new albedo.
            # Movement, combat and destruction still use their native assets.
            for field in ("ModelVariationAnims", "ModelVariationFmabFrame", "ModelVariationFmabName"):
                row.pop(field, None)
        rows.append(row)
    rows.sort(key=lambda row: row["__RowId"])


def prepare_colors(romfs, mod, records):
    """Apply once to the private reward stage after preparing renewable holders."""
    jobs = defaultdict(list)
    for record in container_records(records):
        if record["metadata"]["native_kind"] in KINDS:
            for variant in record["metadata"]["variants"]:
                jobs[variant["file"]].append((int(variant["actor"]), record))
    if not jobs:
        return 0
    romfs, mod = Path(romfs).resolve(), Path(mod).resolve()
    if (mod.name != "romfs" or mod.parent.name != "Archipelago"
            or mod.is_relative_to(romfs) or romfs.is_relative_to(mod)):
        raise ValueError("Expected a staged Archipelago mod for container colors.")
    codec = Codec((romfs / "Pack/ZsDic.pack.zs").read_bytes())
    changed, fresh, growth, members = {}, {}, {}, []
    parents = {}

    def update(path, edit):
        frame = ((mod / path) if (mod / path).is_file() else (romfs / path)).read_bytes()
        raw = codec.decode(frame)
        doc = by.load(raw)
        edit(doc)
        updated = by.dump(doc)
        growth[path] = max(0, len(updated) - len(raw))
        changed[path] = codec.encode(updated, frame)

    def recolor(doc, group):
        for actor_hash, record in group:
            actor = _actor(doc, actor_hash)
            # Earlier rooms used a fixed pickup and the original holder.
            # Match that exact AP identity without upgrading its behaviour.
            parent = actor["Gyaml"]
            if parent in CLASSES[record["metadata"]["native_kind"]]:
                record = dict(record, pickup=record["pickup"].removesuffix("_GS") + "_GH")
            original = respawn._placement(actor, record)
            if parents.setdefault(original, parent) != parent:
                raise ValueError("Inconsistent AP holder across layouts.")
            actor["Gyaml"] = colored_actor(original)

    for path, group in jobs.items():
        update(path, lambda doc: recolor(doc, group))
    projects, textures = prepare_models(romfs, mod, codec, parents, changed, fresh, members)
    for key in ("ActorInfo", "GameActorInfo"):
        update(TABLES[key], lambda doc: _register(doc["root"], key, parents, projects))

    rest_frame = (mod / REST).read_bytes()
    rest, _ = grow_resources(codec.decode(rest_frame), growth)
    rest, _ = add_resources(rest, fresh)
    rest, _ = reserve_packed_resources(rest, codec.decode((romfs / REST).read_bytes()), members)
    changed[REST] = codec.encode(rest, rest_frame)

    # Give WASI only an empty output tree. No need to copy the whole mod into
    # the short Windows working directory just to build a handful of textures.
    with tempfile.TemporaryDirectory(prefix="ap-tint-") as tmp:
        output = Path(tmp) / "Archipelago/romfs"
        (output / "Tex").mkdir(parents=True)
        run_engine("container-colors", {"textures": textures}, romfs, output)
        for texture in textures:
            path = texture["target"]
            changed[path] = (output / path).read_bytes()
    for path, content in changed.items():
        target = mod / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return sum(map(len, jobs.values()))
