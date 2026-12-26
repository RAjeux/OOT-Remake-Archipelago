"""Keep Jabu's fish cutscene on the same destination as its shuffled doorway."""
from pathlib import Path

FLOW = "Get_StoneOfWater"
FILE = "Event/EventFlow/" + FLOW + ".bfevfl.zs"
BANC = "Banc/ZoraFountain/ZoraFountain_Child_Static.bcett.byml.zs"
ACTOR = 4228704915231375030
PREFIX = "OOTRR_APEntrance_Jabu"
REST = "System/Resource/ResourceSizeTable.Product.111.Nin_Ounce_NVN2.rsizetable.zs"


def _invalid():
    return ValueError("Unsupported Jabu fish entrance transition layout.")


def destination(raw):
    from oot_rando.formats.byml_codec import load
    actors = [a for a in load(raw)["root"].get("Actors", []) if a.get("Hash") == ACTOR]
    if len(actors) != 1 or actors[0].get("Gyaml") != "FieldAndDungeonEntranceEventRequestActor":
        raise _invalid()
    d = actors[0].get("Dynamic", {})
    keys = ("NextBancParamNameChild", "NextStartPosName", "NextEventName")
    if any(not isinstance(d.get(k), str) or not d[k] for k in keys):
        raise _invalid()
    init = d.get("InitEventName", ""), d.get("InitEventFlag", "")
    if any(not isinstance(x, str) for x in init) or bool(init[0]) != bool(init[1]):
        raise _invalid()
    return dict(banc=d[keys[0]], start=d[keys[1]], boot=d[keys[2]], init=init[0], flag=init[1])


def patch_fish_entrance(raw, dest):
    from evfl.event import ActionEvent, SwitchEvent
    from oot_rando.patching.event_info import reachable
    from oot_rando.patching.progressive import FlowEditor, link

    editor = FlowEditor(raw, FLOW)
    if editor.chart.name != FLOW:
        raise _invalid()
    points = [p for p in editor.chart.entry_points if p.name == "StoneOfWater_JabuJabuEat"]
    if len(points) != 1:
        raise _invalid()
    events = reachable(points[0].main_event.v)
    warps = [e for e in events if isinstance(e.data, ActionEvent)
             and str(e.data.actor.v.identifier) == "GameSystemActor"
             and e.data.actor_action.v.v == "EventReserveBancChange"]
    old = [e for e in warps if e.name in ("Event1", PREFIX + "Patched")]
    if len(old) != 1 or old[0].data.nxt.v is not None:
        raise _invalid()
    warp = old[0]
    wanted = dict(NextBanc=dest["banc"], NextStartPos=dest["start"],
                  BootEventName=dest["boot"], EventStarterName=dest["start"])
    params = warp.data.params.data
    marked = [e for e in editor.chart.events if e.name.startswith(PREFIX)]
    if marked:
        # A cached overlay may be prepared twice, but never silently rebound.
        if any(params.get(k) != v for k, v in wanted.items()):
            raise _invalid()
        if dest["init"]:
            first = next((e for e in marked if e.name == PREFIX + "FirstVisit"), None)
            choice = next((e for e in marked if e.name == PREFIX + "HasVisited"), None)
            expected = dict(params, BootEventName=dest["init"])
            if (len(marked) != 2 or first is None or choice is None
                    or not isinstance(first.data, ActionEvent) or first.data.params.data != expected
                    or str(first.data.actor.v.identifier) != "GameSystemActor"
                    or first.data.actor_action.v.v != "EventReserveBancChange" or first.data.nxt.v is not None
                    or not isinstance(choice.data, SwitchEvent)
                    or str(choice.data.actor.v.identifier) != "GameDataActor"
                    or choice.data.actor_query.v.v != "EventQueryIsGameDataBool"
                    or choice.data.params.data != {"GameDataName": dest["flag"], "Index": -1}
                    or choice.data.cases[0].v is not warp or choice.data.cases[1].v is not first):
                raise _invalid()
        elif len(marked) != 1 or marked[0].name != PREFIX + "Patched":
            raise _invalid()
        return raw
    if (len(warps) != 1 or params.get("NextBanc") != "InsideJabuJabuBelly"
            or params.get("NextStartPos") != "InsideJabuJabuBelly_FromZoraFountain"
            or params.get("BootEventName") != "Get_StoneOfWater_ArriveJabuJabuBelly"):
        raise _invalid()
    incoming = [e for e in events if getattr(getattr(e.data, "nxt", None), "v", None) is warp]
    if len(incoming) != 1:
        raise _invalid()
    params.update(wanted)
    editor.expected[warp.name] = dict(params)
    if dest["init"]:
        first = editor.action(PREFIX + "FirstVisit", "GameSystemActor", "EventReserveBancChange",
                              dict(params, BootEventName=dest["init"]))
        choice = editor.switch(PREFIX + "HasVisited", "GameDataActor", "EventQueryIsGameDataBool",
                               {"GameDataName": dest["flag"], "Index": -1}, warp, first)
        link(incoming[0], choice)
    else:
        del editor.expected[warp.name]
        warp.name = PREFIX + "Patched"
        editor.expected[warp.name] = dict(params)
    return editor.write("Jabu fish entrance")[0]


def prepare_entrance_events(romfs, mod, data):
    entrances = data.get("seed_file", {}).get("entrances", {})
    if entrances.get("Jabu Jabus Belly", "Jabu Jabus Belly") == "Jabu Jabus Belly":
        return {"files": 0}
    from .mod_codec import Codec
    from oot_rando.game.resource_allocations import grow_resources
    romfs, mod = Path(romfs), Path(mod)
    if mod.name != "romfs" or mod.parent.name != "Archipelago":
        raise _invalid()
    codec = Codec((romfs / "Pack/ZsDic.pack.zs").read_bytes())
    def frame(path):
        p = mod / path
        return (p if p.is_file() else romfs / path).read_bytes()
    old = frame(FILE)
    before = codec.decode(old)
    dest = destination(codec.decode(frame(BANC)))
    from .network_placement import DUNGEON_FOLDERS
    if DUNGEON_FOLDERS.get(dest["banc"]) != entrances["Jabu Jabus Belly"]:
        raise _invalid()
    after = patch_fish_entrance(before, dest)
    if after == before:
        return {"files": 0, "destination": dest}
    encoded = {FILE: codec.encode(after, old)}
    growth = max(0, len(after) - len(before))
    if growth:
        table_frame = frame(REST)
        table, _ = grow_resources(codec.decode(table_frame), {FILE: growth})
        encoded[REST] = codec.encode(table, table_frame)
    for path, content in encoded.items():
        target = mod / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return {"files": len(encoded), "destination": dest}
