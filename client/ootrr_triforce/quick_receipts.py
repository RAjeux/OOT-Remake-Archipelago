"""Non-blocking pickups and a one-shot, cursor-bound catch-up for Triforce."""
from pathlib import Path
import re

from oot_rando.patching.event_info import analysis_scope
from . import shop_tracking as background
from .catalog import ITEM_DATA, ITEM_IDS, TRADE_CHECKS
from .native_presentations import append_recipe, append_tier_choice, copy_entry, receipt_style
from .receipt_events import CURSOR_PREFIX, FLOW_NAME, FLOW_PATH, REST, _action, event_name
from .trade_receipts import replay_event

MARKER = "Archipelago/quick-receipts-v1.txt"
POUCH = "RSDB/PouchActorInfo.Product.111.rstbl.byml.zs"
QUIET = "OOTRR_APQuiet_"
LAST = "OOTRR_APLast_"


def build_flow(raw, token, info):
    """Keep normal major presentations. Quiet paths return through the same inventory recipes."""
    from evfl.entry_point import EntryPoint
    from evfl.event import SubFlowEvent
    from evfl.util import make_index
    from oot_rando.patching.progressive import FlowEditor, link
    from .ap_skulls import _after_writes

    editor = FlowEditor(raw, FLOW_PATH)
    chart = editor.chart
    points = {point.name: point for point in chart.entry_points}
    cursor = {"GameDataName": CURSOR_PREFIX + token, "Index": -1, "Value": 1}
    original = [node for node in chart.events if node.name == "OOTRR_APVisualAcknowledge"]
    if (chart.name != FLOW_NAME or len(original) != 1
            or _action(original[0]) != "EventTriggerAddOrSubGameDataInt"
            or original[0].data.params.data != cursor or not re.fullmatch("[0-9a-f]{64}", token)
            or any(name.startswith((QUIET, LAST)) for name in points)):
        raise ValueError("Incompatible room for quick Archipelago receipts.")

    def entry(name, root):
        point = EntryPoint(name)
        point.main_event = make_index(root)
        chart.entry_points.append(point)

    # Do not let a silent delivery select a pending native get window. Retain
    # the exact native effects and equipment prerequisites of the visual grant.
    grant = copy_entry(chart, editor, "OOTRR_APVisualGrant", "OOTRR_APBulk",
                       skip=lambda node: _action(node) in {
                           "EventTriggerSetForGetWindow", "EventTriggerSetHavePlayedGetEvent"})
    ack = editor.action("OOTRR_APBulk_Ack", "GameDataActor", "EventTriggerAddOrSubGameDataInt", cursor)
    save = editor.action("OOTRR_APBulk_Save", "GameSystemActor", "EventTriggerRequestAutoSave", None)
    settled = _after_writes(editor, "OOTRR_APBulk_Settled", save)
    consumed = {row["required_actor"]: row["flag_name"] for row in TRADE_CHECKS.values()
                if row["required_actor"]}
    additions, background_ids = {}, set()
    for name, metadata in ITEM_DATA.items():
        item = ITEM_IDS[name]
        regular = event_name(item)
        quiet, last = QUIET + str(item), LAST + str(item)
        style = receipt_style(metadata, info)
        if style == "trap" and regular not in points:
            continue  # Older rooms have no native ice trap.
        if regular not in points or not points[regular].main_event.v:
            raise ValueError("Missing native receipt for " + name)
        additions[quiet] = additions[last] = regular
        if style == "trap":
            # A skip may never cancel the actual penalty or its save.
            for alias in (quiet, last):
                entry(alias, points[regular].main_event.v)
            continue

        core = quiet + "_Pouch"
        recipe = append_recipe(editor, metadata, core, grant, None, pickup=True)
        if isinstance(recipe.data, SubFlowEvent):
            recipe.data.params.data.update(IsShowNumDisplay=False, IsTreasureBox=False)
            editor.expected[recipe.name] = dict(recipe.data.params.data)
        entry(core, recipe)

        def give(branch, actor):
            call = editor.subflow(branch + "_Give", "", core, {"ActorName": actor})
            link(call, ack)
            return call

        root = append_tier_choice(editor, metadata, quiet, give, no_ammo=ack)
        if replay_event(item) in points:
            root = editor.switch(quiet + "_Spent", "GameDataActor", "EventQueryIsGameDataBool",
                                 {"GameDataName": consumed[metadata["actor"]], "Index": -1}, ack, root)
        entry(quiet, root)
        # Only the last item requests an autosave. Every item still advances
        # the saved cursor itself, after its effect and before the next grant.
        finish = editor.subflow(last + "_Grant", "", quiet, None)
        link(finish, settled)
        entry(last, finish)
        background_ids.update((quiet, last))
        if style in ("pickup", "medium"):
            background_ids.add(regular)
        if style == "medium":
            # Short gets (notably repeated tokens) also used to take control
            # of Link. Use the same non-modal pickup window as loose items.
            actor = metadata["actor"]
            show = editor.subflow(quiet + "_Normal", "", quiet, None)
            tail = settled
            if not info[actor].get("IsNotOpenStockNumDisplay", False):
                tail = editor.action(quiet + "_Popup", "UISystemActor",
                                     "EventTriggerRequestOpenPickUpWindow", {"ActorName": actor})
                link(tail, settled)
            link(show, tail)
            points[regular].main_event = make_index(show)
    if max(len(chart.events), len(chart.entry_points)) >= 65535:
        raise ValueError("Quick receipts exceed the native EventFlow capacity.")
    return editor.write("Quick Archipelago receipts")[0], additions, background_ids


def _register(modified, read, additions, background_ids):
    from oot_rando.formats import byml_codec as by
    from oot_rando.patching.chest_flags import EVENT_SETTINGS, ANALYZED
    from .restoration import _register_restorations, PREFIX as RESTORE
    from .trade_receipts import PREFIX as REPLAY

    # Reuse actual flow dependency analysis, including nested native calls.
    _register_restorations(modified, {name: name for name in additions}, read)
    for path in (EVENT_SETTINGS, ANALYZED):
        document = by.load(modified[path])
        rows = {row["__RowId"]: row for row in document["root"]}
        if not (set(additions.values()) | background_ids) <= rows.keys():
            raise ValueError("Incomplete native receipt registration.")
        for alias, original in additions.items():
            if alias not in background_ids:  # Trap aliases still need the native main event.
                rows[alias].update(rows[original], __RowId=alias)
                if path == EVENT_SETTINGS:
                    rows[alias]["EntryPointName"] = alias
            elif alias.startswith(QUIET) and original in background_ids and path == ANALYZED:
                # Neither the short pickup nor its quiet equivalent needs a camera.
                rows[original].clear()
                rows[original].update(rows[alias], __RowId=original)
        if path == EVENT_SETTINGS:
            for name, row in rows.items():
                if name in background_ids or name.startswith((RESTORE, REPLAY)):
                    if (row.get("EntryPointName") != name
                            or row.get("FlowchartFileName") != "Work/Event/EventFlow/GetPouchContent.evfc"):
                        raise ValueError("Unexpected native receipt registration for " + name)
                    row.update(EventSettingComponentList=background.EVENT_COMPONENTS,
                               EventSoundSetting=background.EVENT_SOUND)
        modified[path] = by.dump(document)


def _ensure_component(romfs, mod, codec, table, encoded):
    from oot_rando.game.resource_allocations import _allocation_index, add_resources
    path = background.COMPONENT_PATH
    component = background._background_component(romfs, mod)
    current = _allocation_index(table)(path)
    if (mod / path).exists():
        if (mod / path).read_bytes() != component or not current or current[1] < len(component):
            raise ValueError("Incompatible Archipelago background event component.")
        return table
    slots = _allocation_index(codec.decode((romfs / REST).read_bytes()))
    peer = slots(background.NATIVE_COMPONENT)
    if current or (romfs / path).exists() or slots(path) or not peer:
        raise ValueError("Unexpected Archipelago background event allocation.")
    encoded[path] = component
    return add_resources(table, {path: peer[1] + len(component) + 1024})[0]


@analysis_scope()
def prepare_quick_receipts(romfs, mod):
    """Prepare a staged native room, publishing the token only after all assets are sealed."""
    from oot_rando.formats import byml_codec as by
    from oot_rando.game.resource_allocations import grow_resources
    from .mod_codec import Codec
    from .native_setup import MARKER as ROOM
    from .save_bridge import atomic
    from .trade_receipts import finalize_trade_receipts, prepared_trade_receipts
    romfs, mod = Path(romfs), Path(mod)
    if not (mod / ROOM).is_file():
        return {"files": 0}
    token = (mod / ROOM).read_text(encoding="ascii").strip()
    if (not re.fullmatch("[0-9a-f]{64}", token) or mod.name != "romfs" or mod.parent.name != "Archipelago"
            or mod.resolve().is_relative_to(romfs.resolve()) or romfs.resolve().is_relative_to(mod.resolve())):
        raise ValueError("Invalid native room for quick receipts.")
    trade = prepared_trade_receipts(mod, token)
    if (mod / MARKER).is_file():
        if (mod / MARKER).read_bytes() != token.encode("ascii"):
            raise ValueError("Quick receipts belong to a different room.")
        return {"files": 0}
    codec = Codec((romfs / "Pack/ZsDic.pack.zs").read_bytes())

    def source(path):
        return ((mod / path) if (mod / path).is_file() else romfs / path).read_bytes()

    def read(path):
        return codec.decode(source(path))

    info = {row["__RowId"]: row for row in by.load(read(POUCH))["root"]}
    flow, additions, ids = build_flow(read(FLOW_PATH), token, info)
    modified = {FLOW_PATH: flow}
    _register(modified, read, additions, ids)
    table, _ = grow_resources(read(REST), {path: max(0, len(raw) - len(read(path)))
                                          for path, raw in modified.items()})
    encoded = {}
    modified[REST] = _ensure_component(romfs, mod, codec, table, encoded)
    encoded.update({path: codec.encode(raw, source(path)) for path, raw in modified.items()})
    for path, data in encoded.items():
        (mod / path).parent.mkdir(exist_ok=True, parents=True)
        atomic(mod / path, data)
    if trade:
        finalize_trade_receipts(romfs, mod, token)
    atomic(mod / MARKER, token.encode("ascii"))
    return {"files": len(encoded) + 1 + bool(trade), "items": len(additions) // 2, "background": len(ids)}
