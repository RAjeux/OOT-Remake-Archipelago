"""Private models for AP containers. Native scenery keeps its textures."""
import struct

from oot_rando.formats import byml_codec as by
from oot_rando.formats.inspect_resources import sarc
from oot_rando.game.resource_allocations import allocation
from .container_respawn import ACTOR, PACK, respawn_actor
from .network_containers import CLASSES, REST
from .presentation_models import _model_path

INFO = "Component/ModelInfo/{}.engine__component__ModelInfo.bgyml"
MODEL = "Model/{}.{}.bfres.zs"
TEXTURE = "Tex/{}.bntx.zs"
FLYING = "Enemy_FlyingPot"
PALETTE = "Work/Model/Enemy/Enemy_FlyingPot/output/Enemy_FlyingPot_Color.fmab"

# Actor names and visible meshes differ for the wooden box and the grass.
# The grass billboard has its own albedo at a distance.
MODELS = {
    "Obj_BrokenBox_A_01": ("Obj_BrokenBox_A", "Obj_BrokenBox_A_04", ("Obj_BrokenBox_A_04_Alb",)),
    "Obj_BrokenBox_A_03": ("Obj_BrokenBox_A", "Obj_BrokenBox_A_03", ("Stone_BrokenBox_A_Alb",)),
    "Obj_LiftRock_A_01": ("Obj_Rock_A", "Obj_LiftRock_A_01", ("MT_Rock_LiftRock_A_01_Alb",)),
    "Obj_Plant_Grass_A_01": ("Obj_Plant_A", "Obj_Plant_Grass_A_02",
                             ("Plant_LiftGrass_A_02_Alb", "Obj_Plant_A_BillBoard_Alb")),
}
for _i in range(1, 9):
    _pot = f"Obj_Pot_A_{_i:02}"
    MODELS[_pot] = ("Obj_Pot_A", _pot, ("Rock_Pot_A_Alb" if _i == 1 else f"Rock_Pot_A_{_i:02}_Alb",))
for _enemy in CLASSES["flying_pot"]:
    MODELS[_enemy] = (FLYING, FLYING, ("Rock_Pot_A_Alb",))


def colored_actor(original):
    return original + "_APTint"


def _flying_model(files, variant):
    # A temple-specific frame swaps the pot's texture at runtime. Both the
    # variant and its parent select a frame, so give the copy a standalone
    # model. Enemy_FlyingPot_Animation is a separate, unchanged component.
    source = INFO.format(FLYING)
    doc = by.load(files[source])
    for model in (variant, doc["root"]):
        anims = model.get("ModelVariationAnims", [])
        if len(anims) != 1 or anims[0].get("Fmab") != PALETTE:
            raise ValueError("Unexpected flying pot colour animation.")
    if (set(variant) != {"$parent", "ModelVariationAnims"}
            or variant["$parent"] != "Work/" + source.removesuffix(".bgyml") + ".gyml"):
        raise ValueError("Unexpected flying pot model inheritance.")
    del doc["root"]["ModelVariationAnims"]
    return source, doc


def _pack(raw, native, original, parent, project):
    """Keep the entire actor, including its effective drops and physics."""
    files = sarc(raw)
    alias = colored_actor(original)
    actor, info = ACTOR.format(alias), INFO.format(alias)
    peer = ACTOR.format(original)
    if actor in files or info in files or ACTOR.format(parent) not in files:
        raise ValueError("Incompatible AP container model template: " + parent)
    source = _model_path(files, parent, by)
    if source != _model_path(native, original, by):
        raise ValueError("Unexpected AP container model reference: " + parent)
    doc = by.load(files[source])
    if original in CLASSES["flying_pot"]:
        source, doc = _flying_model(files, doc["root"])
    model = doc["root"]
    if (model.get("ModelProjectName"), model.get("FmdbName")) != MODELS[original][:2]:
        raise ValueError("Unexpected AP container mesh: " + parent)
    model["ModelProjectName"] = project
    files[info] = by.dump(doc)
    root = {"$parent": f"Work/Actor/{parent}.engine__actor__ActorParam.gyml",
            "Components": {"ModelInfoRef": "?" + info}}
    files[actor] = by.dump(dict(version=7, endian="<", root=root))
    return by.build_sarc(files), [
        dict(path=actor, data=files[actor], peer=peer, peer_data=native[peer]),
        dict(path=info, data=files[info], peer=source, peer_data=native[source]),
    ]


def prepare_models(romfs, mod, codec, parents, changed, fresh, members):
    """Stage private packs and models. The engine recolours the returned textures."""
    if not parents:
        return {}, []
    if not parents.keys() <= MODELS.keys() or any(
            parent not in (name, respawn_actor(name)) for name, parent in parents.items()):
        raise ValueError("Unsupported AP container model.")

    def effective(path):
        if path in changed:
            return changed[path]
        return ((mod / path) if (mod / path).is_file() else (romfs / path)).read_bytes()

    rest = codec.decode(effective(REST))
    outputs, budgets, reservations = {}, {}, []
    projects, textures = {}, {}

    def reserve(source, target, size, growth=0, peer=None):
        if (target in changed or target in fresh or target in budgets
                or (mod / target).exists() or (romfs / target).exists()):
            raise ValueError("AP container resource already exists: " + target)
        budget = fresh.get(source) or allocation(rest, source)
        if not budget:
            budget = allocation(codec.decode((romfs / REST).read_bytes()), peer or source)
        budgets[target] = max(budget or 0, size) + max(growth, 0) + 4096

    for original, parent in sorted(parents.items()):
        project, mesh, albedos = MODELS[original]
        alias = colored_actor(original)
        # All three flying pots share one mesh, also using the first pot's albedo.
        projects[original] = colored_actor(FLYING) if original in CLASSES["flying_pot"] else alias
        source, target = PACK.format(parent), PACK.format(alias)
        frame = effective(source)
        raw = codec.decode(frame)
        native = sarc(codec.decode((romfs / PACK.format(original)).read_bytes()))
        updated, packed = _pack(raw, native, original, parent, projects[original])
        reserve(source, target, len(raw), len(updated) - len(raw), peer=PACK.format(original))
        outputs[target] = codec.encode(updated, frame)
        reservations.extend(packed)

        source, target = MODEL.format(project, mesh), MODEL.format(projects[original], mesh)
        if target in outputs:
            continue
        frame = effective(source)
        model = codec.decode(frame)
        if not model.startswith(b"FRES"):
            raise ValueError("Invalid AP container model: " + source)
        reserve(source, target, len(model))
        for old in albedos:
            # Preserve the BFRES string length, the texture lookup suffix and
            # every reference to the original normal, roughness and mask maps.
            new = "AP" + old[2:]
            prefix = struct.pack("<H", len(old))
            entry = prefix + old.encode("ascii") + b"\0"
            if model.count(entry) != 1:
                raise ValueError("Unexpected AP container albedo: " + old)
            model = model.replace(entry, prefix + new.encode("ascii") + b"\0")
            if old in textures:
                continue
            texture, copy = TEXTURE.format(old), TEXTURE.format(new)
            data = codec.decode((romfs / texture).read_bytes())
            if not data.startswith(b"BNTX") or data.count(entry) != 1:
                raise ValueError("Invalid AP container texture: " + texture)
            reserve(texture, copy, len(data))
            textures[old] = dict(source=texture, target=copy, old=old, new=new)
        outputs[target] = codec.encode(model, frame)

    changed.update(outputs)
    fresh.update(budgets)
    members.extend(reservations)
    return projects, list(textures.values())
