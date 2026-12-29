"""Exercise the pack in a private copy of the real PopTracker application.

Uses a loopback UAT fixture, never a game save or an Archipelago server. By
default SDL's dummy driver runs the actual renderer/Lua engine without taking
focus. Optional Windows screenshots target only the privately launched PID.
PopTracker itself may check its public community-pack list when loading.
"""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed
from ootrr_triforce.catalog import ITEM_IDS, LOCATION_IDS


def capture_owned_window(pid, output, size):
    """Capture only the test process's window, without activating another app."""
    if os.name != "nt":
        raise RuntimeError("Window screenshots currently require Windows.")
    import ctypes
    from ctypes import wintypes
    from PIL import Image

    user, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    windows = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, unused):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(512)
            user.GetWindowTextW(hwnd, title, len(title))
            if title.value.startswith("PopTracker"):
                windows.append(hwnd)
        return True

    user.EnumWindows(visit, 0)
    if len(windows) != 1:
        raise RuntimeError(f"Expected one visible window owned by fixture PID {pid}; found {len(windows)}.")
    hwnd = windows[0]
    if size is not None:
        user.SetWindowPos(hwnd, 0, 0, 0, *size, 0x0016)  # no activation or z-order changes
        time.sleep(0.35)
    rect = wintypes.RECT()
    user.GetWindowRect(hwnd, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    user.GetWindowDC.restype, user.GetWindowDC.argtypes = wintypes.HDC, [wintypes.HWND]
    gdi.CreateCompatibleDC.restype, gdi.CreateCompatibleDC.argtypes = wintypes.HDC, [wintypes.HDC]
    gdi.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi.SelectObject.restype, gdi.SelectObject.argtypes = wintypes.HGDIOBJ, [wintypes.HDC, wintypes.HGDIOBJ]
    user.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    gdi.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                            ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    gdi.DeleteObject.argtypes, gdi.DeleteDC.argtypes = [wintypes.HGDIOBJ], [wintypes.HDC]
    user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]

    class Header(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG),
                    ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("compression", wintypes.DWORD),
                    ("image_size", wintypes.DWORD), ("x", wintypes.LONG), ("y", wintypes.LONG),
                    ("used", wintypes.DWORD), ("important", wintypes.DWORD)]

    dc = user.GetWindowDC(hwnd)
    mem = gdi.CreateCompatibleDC(dc)
    bitmap = gdi.CreateCompatibleBitmap(dc, width, height)
    previous = gdi.SelectObject(mem, bitmap)
    try:
        if not user.PrintWindow(hwnd, mem, 2):
            raise RuntimeError("The fixture window could not be captured.")
        header = Header(40, width, -height, 1, 32, 0, width * height * 4, 0, 0, 0, 0)
        pixels = ctypes.create_string_buffer(width * height * 4)
        if gdi.GetDIBits(mem, bitmap, 0, height, pixels, ctypes.byref(header), 0) != height:
            raise RuntimeError("The fixture screenshot is incomplete.")
        image = Image.frombuffer("RGB", (width, height), pixels.raw, "raw", "BGRX", 0, 1)
        if len(image.getcolors(maxcolors=64) or []) == 1:
            raise RuntimeError("The fixture screenshot contains a single color.")
        output.parent.mkdir(parents=True, exist_ok=True)
        image.save(output)
        return width, height
    finally:
        gdi.SelectObject(mem, previous)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(mem)
        user.ReleaseDC(hwnd, dc)


PROBE = r'''
local pending, elapsed, prepared = nil, 0, false
local displayed = setmetatable({}, {__mode = "k"})
local overlay = OOTRR_HELPERS.overlay
OOTRR_HELPERS.overlay = function(object, value, color)
    if object then displayed[object] = tostring(value) end
    return overlay(object, value, color)
end
local function check(condition, message)
    assert(condition, "OOTRR probe: " .. message)
end
-- Exercise the pack's registered data-storage handlers without an AP connection.
local hint_api
local function start_hints(S)
    local api = {TeamNumber = 2, PlayerNumber = 4, Seed = S.ap.room}
    function api:AddRetrievedHandler(_, callback) self.retrieved = callback end
    function api:AddSetReplyHandler(_, callback) self.reply = callback end
    function api:Get(keys)
        check(self.watched ~= nil, "fetch before subscribing to hint changes")
        self.requested = keys
    end
    function api:SetNotify(keys) self.watched = keys end
    function api:GetPlayerGame(slot) return ({[7] = "Adventure", [8] = "Quest"})[slot] end
    function api:GetPlayerAlias(slot) return ({[7] = "Jade", [8] = "Quartz"})[slot] end
    -- Same item id in two different games. Resolve it in the recipient's game.
    function api:GetItemName(id, game)
        if id == 91001 then return ({Adventure = "Opal Key", Quest = "Ruby Bell"})[game] end
    end
    S.bind_hints(api)
    S.start_hints(api)
    check(type(api.retrieved) == "function" and type(api.reply) == "function", "AP hint callbacks")
    for _, field in ipairs({"requested", "watched"}) do
        local keys = api[field]
        check(type(keys) == "table" and #keys == 1 and keys[1] == "_read_hints_2_4", "hint key " .. field)
    end
    return api
end
local function check_hint(S, id, object, value)
    check(Highlight[value.highlight] ~= nil and object.Highlight == Highlight[value.highlight],
          "expected " .. value.highlight .. " highlight on " .. id .. ", got " .. tostring(object.Highlight))
    local row = OOTRR_DATA.locations[id]
    check(S.labels.hints ~= nil, "missing hint status")
    for scope, label in pairs({global = S.labels.hints, region = S.region_labels[row.region]}) do
        local text = label.Name
        check((text:find(row.name, 1, true) ~= nil) == (value.hint ~= nil), scope .. " hint " .. row.name)
        for _, detail in ipairs(value.hint or {}) do
            check(text:find(detail, 1, true) ~= nil, scope .. " hint " .. row.name .. " missing " .. detail)
        end
    end
end
local function apply_actions(expected)
    local S, H = OOTRR_STATE, OOTRR_HELPERS
    for _, action in ipairs(expected.actions or {}) do
        if action.kind == "click" then
            local object = action.control == "hints" and S.labels.hints or S.controls[action.control]
            check(object ~= nil, "missing control " .. action.control)
            check(type(object.OnLeftClickFunc) == "function", "uncallable control " .. action.control)
            object.OnLeftClickFunc(object)
        elseif action.kind == "options" then
            check(type(S.load_options) == "function", "missing load_options")
            S.load_options(action.value)
        elseif action.kind == "persist" then
            local object = S.controls[action.control or "both"]
            local saved = object.SaveFunc(object)
            for key, value in pairs(action.expected) do
                check(saved[key] == value, "saved option " .. key)
            end
            S.load_options(action.change)
            object.LoadFunc(object, saved)
            for key, value in pairs(action.expected) do
                check(S.options[key] == value, "restored option " .. key)
            end
            S.load_options({age = "adult", follow = false})
            check(S.options.follow_age == false and S.options.follow == false and S.age() == "adult",
                  "legacy combined-follow preference migration")
            object.LoadFunc(object, saved)
        elseif action.kind == "item" then H.set_item(action.id, action.count)
        elseif action.kind == "location" then H.set_location(action.id, action.checked)
        elseif action.kind == "ap_clear" then S.ap_clear({checks = action.checks})
        elseif action.kind == "ap_item" then S.ap_item(action.index, action.id)
        elseif action.kind == "ap_location" then S.ap_location(action.id)
        elseif action.kind == "ap_identity" then
            S.ap.room, S.ap.player, S.ap.profile = action.room, action.player, action.profile
        elseif action.kind == "start_hints" then hint_api = start_hints(S)
        elseif action.kind == "hint_list" then
            hint_api[action.callback](action.key or hint_api.requested[1], action.value)
        elseif action.kind == "stale" then S.since_snapshot = 11
        elseif action.kind == "tab" then Tracker:UiHint("ActivateTab", action.name)
        else error("Unknown fixture action " .. tostring(action.kind)) end
    end
    if expected.actions then S.bump() end
end
ScriptHost:AddVariableWatch("OOTRR validation only", {"ootrr_test_expect"}, function(store)
    pending = store:ReadVariable("ootrr_test_expect")
    elapsed, prepared = 0, false
end)
ScriptHost:AddOnFrameHandler("OOTRR validation only", function(delta)
    if not pending then return end
    elapsed = elapsed + delta
    if elapsed < 0.6 then return end
    local expected = pending
    if not prepared and expected.actions and #expected.actions > 0 then
        local ok, problem = pcall(apply_actions, expected)
        if not ok then
            pending = nil
            print("OOTRR_POPTRACKER_TEST_FAIL " .. expected.phase .. " " .. tostring(problem))
            return
        end
        elapsed, prepared = 0, true
        return
    end
    pending = nil
    local ok, problem = pcall(function()
        local S = OOTRR_STATE
        check(not Tracker.BulkUpdate, "bulk updates left paused")
        for _, code in ipairs({"ootrr_refresh", "ootrr_status_source", "ootrr_status_position",
                "ootrr_status_count", "ootrr_status_logic", "ootrr_status_entrances",
                "ootrr_control_child", "ootrr_control_adult", "ootrr_control_both",
                "ootrr_control_shops", "ootrr_control_follow"}) do
            check(Tracker:FindObjectForCode(code) ~= nil, "missing UI object " .. code)
        end
        if S.options.follow_age ~= nil then
            for _, code in ipairs({"ootrr_status_saved", "ootrr_control_age_auto", "ootrr_control_completed",
                    "ootrr_control_reachable", "ootrr_control_home", "ootrr_control_current",
                    "ootrr_control_reset", "ootrr_control_help"}) do
                check(Tracker:FindObjectForCode(code) ~= nil, "missing new UI object " .. code)
            end
        end
        for id, row in pairs(OOTRR_DATA.items) do
            check(Tracker:FindObjectForCode(row.code) ~= nil, "missing item " .. id)
        end
        for id, row in pairs(OOTRR_DATA.locations) do
            check(Tracker:FindObjectForCode(row.code) ~= nil, "missing location " .. id)
        end
        for _, code in ipairs(OOTRR_TEST_MAP_MARKERS) do
            check(Tracker:FindObjectForCode(code) ~= nil, "missing map marker " .. code)
        end
        OOTRR_STATE.refresh()
        local regional = OOTRR_STATE.regional_counts()
        local _, totals = OOTRR_STATE.regional_counts()
        for key, value in pairs(expected.totals or {}) do
            check(totals[key] == value, "global unique count " .. key)
        end
        for _, region in ipairs(OOTRR_DATA.regions) do
            local label_code = "ootrr_region_status_" .. region.id
            local label = Tracker:FindObjectForCode(label_code)
            check(label ~= nil, "missing regional status " .. region.id)
            check(OOTRR_TEST_LAYOUT_STATUSES[label_code], "regional status omitted from layouts " .. region.id)
            local owned_label = OOTRR_STATE.region_labels[region.id]
            check(owned_label ~= nil, "regional status owner " .. region.id)
            local counts = regional[region.id]
            check(counts ~= nil and counts.selected_room == counts.visible + counts.hidden,
                  "selected/hidden regional totals " .. region.id)
            check(counts.visible == counts.done + counts.remaining, "visible regional totals " .. region.id)
            local text = OOTRR_STATE.region_status(counts)
            check(displayed[owned_label] == text, "regional status did not reach UI " .. region.id)
        end
        for region, fields in pairs(expected.regions or {}) do
            local counts = OOTRR_STATE.region_counts(region)
            for key, value in pairs(fields) do
                if key == "status_prefix" then
                    local text = OOTRR_STATE.region_status(counts)
                    check(text:sub(1, #value) == value, "regional status text " .. region)
                else check(counts[key] == value, "regional count " .. region .. "." .. key) end
            end
        end
        check(OOTRR_STATE.age() == expected.age, "effective age")
        check(OOTRR_STATE.healthy() == expected.healthy, "native bridge health")
        for key, value in pairs(expected.options or {}) do
            check(S.options[key] == value, "option " .. key)
        end
        for key, value in pairs(expected.label_contains or {}) do
            local label = S.labels[key]
            check(label ~= nil and displayed[label] ~= nil and displayed[label]:find(value, 1, true) ~= nil,
                  "status label " .. key)
        end
        for raw_id, value in pairs(expected.items or {}) do
            local id = tonumber(raw_id)
            local object = Tracker:FindObjectForCode(OOTRR_DATA.items[id].code)
            if value.active ~= nil then check(object.Active == value.active, "item active " .. id) end
            if value.stage ~= nil then check(object.CurrentStage == value.stage, "item stage " .. id) end
            if value.count ~= nil then check(object.AcquiredCount == value.count, "item count " .. id) end
        end
        for raw_id, value in pairs(expected.locations or {}) do
            local id = tonumber(raw_id)
            local object = Tracker:FindObjectForCode(OOTRR_DATA.locations[id].code)
            check(object.AvailableChestCount == value.remaining, "remaining checks " .. id)
            check(ootrr_visible(id) == value.visible, "visibility " .. id)
            check(ootrr_access(id) == AccessibilityLevel[value.access], "access " .. id)
            -- The engine short-circuits completed sections to Cleared before
            -- their access rules. Visibility independently hides done markers.
            local engine_access = value.remaining == 0 and "Cleared" or value.access
            check(object.AccessibilityLevel == AccessibilityLevel[engine_access], "cached engine access " .. id)
            if expected.check_hints then check_hint(S, id, object, value) end
        end
        if expected.well then
            local w = expected.well
            local object = Tracker:FindObjectForCode(OOTRR_DATA.local_well)
            check(object ~= nil, "missing local well marker")
            check(ootrr_well_local_visible() == w.visible, "local well visibility")
            check(ootrr_well_local_access() == AccessibilityLevel[w.access], "local well access")
            check(object.AvailableChestCount == w.remaining, "local well collection")
            check(object.AccessibilityLevel == AccessibilityLevel[w.access], "cached local well access")
        end
        if expected.ap_authority_probe then
            local id, item = expected.ap_authority_probe[1], expected.ap_authority_probe[2]
            local before = Tracker:FindObjectForCode(OOTRR_DATA.locations[id].code).AvailableChestCount
            local inventory = OOTRR_HELPERS.item_count(item)
            OOTRR_STATE.ap_clear({checks = {id}})
            OOTRR_STATE.ap_item(0, item)
            OOTRR_STATE.ap_item(0, item)
            OOTRR_STATE.ap_location(id)
            check(Tracker:FindObjectForCode(OOTRR_DATA.locations[id].code).AvailableChestCount == before,
                  "AP callback overwrote local checks")
            check(OOTRR_HELPERS.item_count(item) == inventory, "AP callback overwrote local inventory")
        end
    end)
    if ok then print("OOTRR_POPTRACKER_TEST_PASS " .. expected.phase)
    else print("OOTRR_POPTRACKER_TEST_FAIL " .. expected.phase .. " " .. tostring(problem)) end
end)
'''


def hashes(directory):
    result = {}
    for path in directory.rglob("*"):
        if path.is_file():
            with path.open("rb") as stream:
                result[path.relative_to(directory).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def map_marker_codes(pack):
    result = []

    def visit(nodes, parents=()):
        for node in nodes:
            path = parents + (node["name"],)
            if node.get("map_locations"):
                result.append("@" + "/".join(path))
                for pin in node['map_locations']:
                    if type(pin.get('x')) is not int or type(pin.get('y')) is not int:
                        raise ValueError(f'PopTracker 0.36 requires integer map coordinates: {path}')
            visit(node.get("children", []), path)

    visit(json.loads((pack / "data/locations.json").read_text(encoding="utf-8")))
    return result


def scenarios(extended=False):
    boomerang = ITEM_IDS["Boomerang"]
    wallet = ITEM_IDS["Progressive Wallet"]
    tokens = ITEM_IDS["Gold Skulltula Token"]
    left = LOCATION_IDS["KF Midos Top Left Chest"]
    right = LOCATION_IDS["KF Midos Top Right Chest"]
    grotto = LOCATION_IDS["Kak Open Grotto Chest"]
    shop = LOCATION_IDS["KF Shop Item 1"]
    adult_only = LOCATION_IDS["GC Rolling Goron as Adult"]
    completed = LOCATION_IDS["LLR Talons Chickens"]
    values = {"ootrr_ready": True, "ootrr_profile_id": "synthetic-profile-a", "ootrr_room": "synthetic-room",
              "ootrr_slot": "Synthetic player", "ootrr_player": 4,
              "ootrr_map": "KokiriForest_Child", "ootrr_region": "kokiri",
              "ootrr_age": "child", "ootrr_rupees": 118, "ootrr_caption": "2026-12-06 09:14:00",
              "ootrr_saved_at": "2026-12-06 09:14:00", "ootrr_status": "ready", "ootrr_error": ""}
    for item in ITEM_IDS.values():
        values["ootrr_item_" + str(item)] = 0
    for location in LOCATION_IDS.values():
        for key in ("enabled", "location", "marked", "visited", "reach_child", "reach_adult"):
            values[f"ootrr_{key}_{location}"] = False
    for location in (left, right, grotto, shop, adult_only, completed):
        values[f"ootrr_enabled_{location}"] = True
    values.update({f"ootrr_item_{boomerang}": 1, f"ootrr_item_{wallet}": 2, f"ootrr_item_{tokens}": 17,
                   f"ootrr_location_{left}": True, f"ootrr_reach_child_{right}": True,
                   f"ootrr_reach_adult_{grotto}": True, f"ootrr_location_{completed}": True,
                   f"ootrr_reach_adult_{adult_only}": True})

    def location(remaining=1, access="Normal", visible=True):
        return dict(remaining=remaining, access=access, visible=visible)

    expectations = dict(age="child", healthy=True,
                        items={boomerang: {"active": True}, wallet: {"stage": 2}, tokens: {"count": 17}},
                        locations={left: location(0, "Cleared"), right: location(),
                                   grotto: location(access="None"), shop: location(access="None", visible=False)},
                        regions={"kokiri": dict(selected_room=3, visible=2, done=1, remaining=1, hidden=1,
                                                status_prefix="2 checks affichés"),
                                 "hideout": dict(selected_room=0, visible=0, done=0, remaining=0, hidden=0,
                                                 status_prefix="Aucun check AP sélectionné"),
                                 "goron": dict(selected_room=1, visible=0, done=0, remaining=0, hidden=1,
                                               status_prefix="Tout est masqué par les filtres"),
                                 "ranch": dict(selected_room=1, visible=1, done=1, remaining=0, hidden=0,
                                               status_prefix="Vue terminée")},
                        ap_authority_probe=[right, boomerang])
    result = [(values.copy(), expectations)]
    adult = values | {"ootrr_age": "adult", "ootrr_map": "KokiriForest_Adult"}
    result.append((adult, dict(age="adult", healthy=True, items=expectations["items"],
                              locations={right: location(access="None"), grotto: location()},
                              regions={"goron": dict(selected_room=1, visible=1, done=0, remaining=1, hidden=0)})))
    result.append((values | {f"ootrr_visited_{right}": True},
                   dict(age="child", healthy=True, items=expectations["items"],
                        locations={right: location(access="Inspect")})))
    result.append((values | {f"ootrr_marked_{right}": True}, dict(
        name="player confirmed completion stays distinct from AP proof", age="child", healthy=True,
        locations={right: location(0, "Cleared")}, totals=dict(ap_done=2, marked_done=1),
        label_contains=dict(count="1 faits déclarés"))))
    result.append((values.copy(), dict(name="removing a local annotation restores the unchecked source",
        age="child", healthy=True, locations={right: location()}, totals=dict(ap_done=2, marked_done=0))))
    reset = values | {"ootrr_profile_id": "synthetic-profile-b", f"ootrr_item_{boomerang}": 0,
                      f"ootrr_item_{wallet}": 0, f"ootrr_item_{tokens}": 0,
                      f"ootrr_location_{left}": False, f"ootrr_reach_child_{left}": True,
                      f"ootrr_enabled_{right}": False}
    reset_expect = dict(age="child", healthy=True,
                        items={boomerang: {"active": False}, wallet: {"stage": 0}, tokens: {"count": 0}},
                        locations={left: location(), right: location(access="None", visible=False)},
                        regions={"kokiri": dict(selected_room=2, visible=1, done=0, remaining=1, hidden=1)})
    result.append((reset, reset_expect.copy()))
    result.append((reset | {"ootrr_ready": False}, reset_expect | {
        "healthy": False, "locations": {left: location(access="Inspect")}}))
    result.append((reset, reset_expect.copy()))
    result.append((None, dict(age="child", healthy=False, locations={left: location(access="Inspect")})))
    for (_, expected), name in zip(result, (
            "native child inventory and regional counts",
            "automatic age follows the adult snapshot",
            "consumed native event remains inspectable without AP proof",
            "player confirmed completion stays distinct from AP proof",
            "removing a local annotation restores the unchecked source",
            "native profile change resets tracked items and checks",
            "unavailable save retains the last inventory without green access",
            "valid save restores authoritative state",
            "UAT socket disconnect becomes inspectable")):
        expected.setdefault("name", name)
    if extended:
        # These actions call the same registered callbacks as the visible controls;
        # they run exclusively in the private validation copy of the pack.
        strength = ITEM_IDS["Progressive Strength Upgrade"]
        click = lambda control: {"kind": "click", "control": control}
        options = lambda **value: {"kind": "options", "value": value}
        def phase(name, *, actions=None, age="child", healthy=True, **expected):
            return (None if expected.pop("disconnect", False) else {},
                    dict(name=name, age=age, healthy=healthy, actions=actions or [], **expected))

        manual = phase("manual inventory and checks without a bridge", healthy=False,
                       actions=[{"kind": "item", "id": boomerang, "count": 1},
                                {"kind": "location", "id": right, "checked": True}],
                       items={boomerang: {"active": True}},
                       locations={left: location(access="Inspect"), right: location(0, "Cleared")})
        ap_only = phase("AP-only callbacks and duplicate item index", healthy=False,
                        actions=[{"kind": "ap_clear", "checks": [left, right]},
                                 {"kind": "ap_item", "id": wallet, "index": 0},
                                 {"kind": "ap_item", "id": wallet, "index": 0},
                                 {"kind": "ap_location", "id": left}],
                        items={boomerang: {"active": False}, wallet: {"stage": 1}},
                        locations={left: location(0, "Cleared"), right: location(access="Inspect")})
        ap_tiers = phase("maximum progressive tiers clamp safely", healthy=False,
                         actions=[{"kind": "ap_item", "id": wallet, "index": 1},
                                  {"kind": "ap_item", "id": wallet, "index": 2}] +
                                 [{"kind": "ap_item", "id": strength, "index": i} for i in range(3, 7)],
                         items={wallet: {"stage": 2}, strength: {"stage": 3}})
        # A packet containing only the expectation does not alter snapshot health.
        manual = (None, manual[1])
        ap_only = (None, ap_only[1])
        ap_tiers = (None, ap_tiers[1])
        for expected in (manual[1], ap_only[1], ap_tiers[1]):
            expected["keep_transport"] = True

        control_phases = [
            phase("adult selection preserves zone following", actions=[click("adult")], age="adult",
                  options=dict(follow=True, follow_age=False),
                  locations={right: location(access="None"), grotto: location()}),
            phase("both ages combine native reach", actions=[click("both")], age="both",
                  options=dict(follow=True, follow_age=False),
                  locations={right: location(), grotto: location(), adult_only: location()}),
            phase("purchase filter exposes hidden purchases", actions=[click("shops")], age="both",
                  options=dict(show_purchases=True), locations={shop: location(access="None")}),
            phase("completed filter retains native checked state", actions=[click("completed")], age="both",
                  options=dict(show_completed=False), locations={left: location(0, "None", False)},
                  regions={"kokiri": dict(selected_room=3, visible=2, done=0, remaining=2, hidden=1, room_done=1)}),
            phase("reachable filter hides blocked and completed checks", actions=[click("reachable")], age="both",
                  options=dict(reachable_only=True),
                  locations={right: location(), shop: location(access="None", visible=False)},
                  regions={"kokiri": dict(selected_room=3, visible=1, done=0, remaining=1, hidden=2, room_done=1)}),
            phase("all filter options survive save and restore", age="both", actions=[{
                "kind": "persist", "expected": dict(age="both", follow=True, follow_age=False,
                    show_purchases=True, show_completed=False, reachable_only=True),
                "change": dict(age="adult", follow=False, follow_age=True, show_purchases=False,
                    show_completed=True, reachable_only=False)}]),
            phase("zone follow toggles independently", actions=[click("follow")], age="both",
                  options=dict(follow=False, follow_age=False)),
            phase("age auto toggles independently", actions=[click("age_auto")],
                  options=dict(follow=False, follow_age=True)),
            phase("show all recovers an empty filtered view", actions=[click("reset")], age="both",
                  options=dict(follow_age=False, show_purchases=True, show_completed=True, reachable_only=False),
                  locations={left: location(0, "Cleared"), shop: location(access="None")}),
            phase("help opens without changing game state", actions=[click("help")], age="both"),
            phase("overview opens without changing filters", actions=[click("home")], age="both"),
            phase("current-place button returns from overview", actions=[click("current")], age="both"),
        ]
        # Avoid a synthetic snapshot for option-only phases. The real UAT store
        # remains connected, and the engine's frame loop still refreshes rules.
        control_phases = [(values.copy(), expected) for _, expected in control_phases]
        control_phases[5:5] = [
            (values | {"ootrr_ready": False, "ootrr_status": "saving", "ootrr_error": "save_changing"},
             dict(name="reachable filter pauses during save/unavailable state", age="both", healthy=False,
                  locations={right: location(access="Inspect"), shop: location(access="Inspect")},
                  regions={"kokiri": dict(selected_room=3, visible=2, done=0, remaining=2, hidden=1)})),
            (values.copy(), dict(name="reachable filter resumes after valid save", age="both", healthy=True,
                                 locations={right: location(), shop: location(access="None", visible=False)})),
        ]
        identity_phases = []
        for name, room, player, profile, matched in (
                ("wrong AP player cannot clear local check", "synthetic-room", 5, "synthetic-profile-a", False),
                ("wrong AP room cannot clear local check", "another-room", 4, "synthetic-profile-a", False),
                ("wrong AP profile cannot clear local check", "synthetic-room", 4, "another-profile", False),
                ("exact AP identity may merge checked proof", "synthetic-room", 4, "synthetic-profile-a", True)):
            identity_phases.append((values.copy(), dict(name=name, age="child", healthy=True,
                actions=[options(age="child", follow=True, follow_age=True, show_purchases=False,
                                 show_completed=True, reachable_only=False),
                         {"kind": "ap_clear", "checks": [left, right]},
                         {"kind": "ap_identity", "room": room, "player": player, "profile": profile},
                         {"kind": "ap_location", "id": right}],
                items=expectations["items"],
                locations={right: location(0, "Cleared") if matched else location()})))
        # Keep UI language free to improve while verifying the exact rendered
        # overlay against calculated regional totals in every phase.
        for _, expected in result:
            for fields in expected.get("regions", {}).values():
                fields.pop("status_prefix", None)
        result[0][1]["label_contains"] = {"saved": "06/12 à 09:14"}
        result[1][1]["actions"] = [{"kind": "ap_clear", "checks": [left, right]}]
        result[-1:-1] = [(None, dict(name="stale heartbeat cannot leave green checks", age="child", healthy=False,
                                    keep_transport=True, actions=[{"kind": "stale"}],
                                    locations={left: location(access="Inspect")})),
                          (reset, reset_expect | {"name": "fresh heartbeat restores reachability"})]
        result = [manual, ap_only, ap_tiers, result[0]] + control_phases + identity_phases + result[1:]
        result.append((reset, reset_expect | {"name": "UAT reconnect restores authoritative state", "reconnect": True}))
        result.append((None, dict(name="second disconnect becomes inspectable", age="child", healthy=False,
                                  locations={left: location(access="Inspect")})))
        # These are room selections, not just viewing filters. A disabled
        # source must stay absent even after TOUT, native collection or AP data.
        scrub = LOCATION_IDS["LW Deku Scrub Near Bridge"]
        skull = LOCATION_IDS["LW GS Bean Patch Near Bridge"]
        selected = values.copy()
        for id in LOCATION_IDS.values():
            selected[f"ootrr_enabled_{id}"] = False
        selected.update(ootrr_profile_id="synthetic-selection-matrix", ootrr_map="LostWoods_Child",
                        ootrr_region="woods", ootrr_age="child")
        selected[f"ootrr_enabled_{right}"] = True
        selected[f"ootrr_reach_child_{right}"] = True
        disabled = {shop: location(access="None", visible=False),
                    scrub: location(access="None", visible=False), skull: location(access="None", visible=False)}
        result.append((selected.copy(), dict(name="disabled shops scrubs and skulls stay hidden after show all",
            reconnect=True, age="both", healthy=True, actions=[click("reset")],
            totals=dict(selected_room=1, room_done=0, visible=1, done=0, remaining=1),
            locations=disabled | {right: location()})))
        selected[f"ootrr_enabled_{scrub}"] = True
        selected[f"ootrr_reach_child_{scrub}"] = True
        result.append((selected.copy(), dict(name="selected affordable scrub is accessible before purchase",
            age="child", healthy=True, actions=[click("child")],
            totals=dict(selected_room=2, room_done=0, visible=2, done=0, remaining=2),
            locations=disabled | {scrub: location(), right: location()})))
        selected[f"ootrr_location_{scrub}"] = True
        result.append((selected.copy(), dict(name="purchased scrub becomes completed only with checked proof",
            age="child", healthy=True,
            totals=dict(selected_room=2, room_done=1, visible=2, done=1, remaining=1),
            locations={scrub: location(0, "Cleared")})))
        result.append((selected.copy(), dict(name="hiding purchases preserves the purchased scrub proof",
            age="child", healthy=True, actions=[click("shops")],
            totals=dict(selected_room=2, room_done=1, visible=1, done=0, remaining=1),
            locations={scrub: location(0, "None", False)})))
        selected[f"ootrr_enabled_{skull}"] = True
        selected[f"ootrr_reach_child_{skull}"] = True
        result.append((selected.copy(), dict(name="selected skull remains visible independently of purchase filter",
            age="child", healthy=True,
            totals=dict(selected_room=3, room_done=1, visible=2, done=0, remaining=2),
            locations={skull: location(), shop: location(access="None", visible=False)})))
        result.append((selected.copy(), dict(name="manual adult filter survives an unrelated saved child zone",
            age="adult", healthy=True, actions=[click("adult"), click("follow")],
            options=dict(age="adult", follow_age=False, follow=False),
            locations={skull: location(access="None", visible=False)})))
        travelled = selected | {"ootrr_map": "HyruleField_Child", "ootrr_region": "field"}
        result.append((travelled, dict(name="travel does not change manual age or reenable hidden shops",
            age="adult", healthy=True, options=dict(age="adult", follow_age=False, follow=False,
                                                    show_purchases=False),
            locations={skull: location(access="None", visible=False), scrub: location(0, "None", False)})))
        result.append((travelled.copy(), dict(name="quest inventory tab remains usable with age filters",
            age="adult", healthy=True, actions=[{"kind": "tab", "name": "Quêtes"} ])))
        result.append((travelled.copy(), dict(name="dungeon inventory and spirit floor can be inspected manually",
            age="adult", healthy=True, actions=[{"kind": "tab", "name": "Donjons"},
                {"kind": "tab", "name": "Gerudo"}, {"kind": "tab", "name": "Esprit"},
                {"kind": "tab", "name": "RDC"} ])))
        field = LOCATION_IDS["HF Deku Scrub Grotto"]
        well = LOCATION_IDS["Bottom of the Well Underwater Left Chest"]
        quests = travelled | {f"ootrr_enabled_{field}": True, f"ootrr_reach_adult_{field}": True,
                              f"ootrr_reach_child_{field}": True, "ootrr_local_well": dict(checked=False, reachable=False)}
        result.append((quests, dict(name="reachable field scrub stays hidden with purchases off as adult",
            age="adult", healthy=True, locations={field: location(access="None", visible=False)},
            well=location(access="None", visible=False))))
        result.append((quests, dict(name="purchases expose the field scrub on the adult map",
            actions=[click("shops")], age="adult", healthy=True, locations={field: location()})))
        result.append((quests, dict(name="field scrub is also visible on the child map with purchases on",
            actions=[click("child")], age="child", healthy=True, locations={field: location()})))
        result.append((quests, dict(name="submerged native chest stays red and outside AP totals",
            actions=[click("shops")], age="child", healthy=True, totals=dict(selected_room=4, room_done=1),
            locations={field: location(access="None", visible=False), well: location(access="None", visible=False)},
            well=location(access="None"))))
        drained = quests | {"ootrr_local_well": dict(checked=False, reachable=True)}
        result.append((drained, dict(name="water lowered in old room", age="child", healthy=True,
            well=location())))
        result.append((drained | {"ootrr_local_well": dict(checked=True, reachable=True)},
            dict(name="native opening changes no AP count", age="child", healthy=True,
                 totals=dict(selected_room=4, room_done=1), well=location(0, "Cleared"))))
        network = drained | {f"ootrr_enabled_{well}": True, f"ootrr_reach_child_{well}": True,
                             "ootrr_profile_id": "new-water-room", "ootrr_local_well": {}}
        result.append((network, dict(name="new room replaces native well marker with one AP check",
            age="child", healthy=True, totals=dict(selected_room=5, room_done=1),
            locations={well: location()}, well=location(access="None", visible=False))))
    return result


def hint_scenarios(snapshot):
    """Data-storage lists in the finding player's world, on a fresh synthetic profile."""
    left = LOCATION_IDS["KF Midos Top Left Chest"]
    right = LOCATION_IDS["KF Midos Top Right Chest"]
    grotto = LOCATION_IDS["Kak Open Grotto Chest"]
    other = LOCATION_IDS["LLR Talons Chickens"]
    checks = [left, right, grotto, other]
    values = snapshot | {"ootrr_profile_id": "synthetic-hints", "ootrr_room": "hint-room",
                         "ootrr_player": 4, "ootrr_age": "child", f"ootrr_location_{other}": False,
                         f"ootrr_reach_child_{other}": True}
    for location in LOCATION_IDS.values():
        values[f"ootrr_enabled_{location}"] = location in checks

    def hint(location, recipient, *, finder=4, status=0):
        return dict(location=location, receiving_player=recipient, finding_player=finder, item=91001,
                    found=False, entrance="", item_flags=1, status=status)

    # AP priority is deliberately opposite to physical accessibility.
    key = hint(right, 7, status=10)
    bell = hint(grotto, 8, status=30)
    initial = [key, bell, hint(left, 7), hint(other, 4, finder=7)]
    start = [dict(kind="options", value=dict(age="child", follow_age=True, show_completed=True,
                                             show_purchases=False, reachable_only=False)),
             dict(kind="ap_clear", checks=checks),
             dict(kind="ap_identity", room=values["ootrr_room"], player=4, profile=values["ootrr_profile_id"]),
             dict(kind="start_hints"), dict(kind="hint_list", callback="retrieved", value=initial)]
    only = dict(kind="click", control="hints")
    reachable = dict(kind="click", control="reachable")

    def section(access="Normal", highlight="None", *, remaining=1, visible=True, hint=None):
        result = dict(remaining=remaining, access=access, visible=visible, highlight=highlight)
        if hint:
            result["hint"] = hint
        return result

    opened = section("Cleared", remaining=0)
    hidden = section("None", visible=False)
    accessible = section("Normal", "Priority", hint=["Opal Key", "Jade", "accessible"])
    blocked = section("None", "NoPriority", hint=["Ruby Bell", "Quartz", "bloqué"])
    inspect = section("Inspect", "Unspecified", hint=["Opal Key", "Jade", "à confirmer"])

    def phase(name, *, actions=(), state=values, chest=accessible, cave=blocked, filtered=False, show_all=False,
              reachable_only=False, visible=4, done=1, reachable_count=2, room_done=1):
        return state, dict(name=name, age="both" if show_all else "child", healthy=True,
            check_hints=True, actions=list(actions),
            options=dict(show_completed=True, reachable_only=reachable_only, show_purchases=show_all),
            locations={left: hidden | dict(remaining=0) if filtered else opened,
                       right: chest, grotto: cave, other: hidden if filtered else section()},
            totals=dict(selected_room=4, room_done=room_done, ap_done=room_done, marked_done=0,
                        visible=visible, done=done, remaining=visible - done, reachable=reachable_count))

    return [
        phase("retrieved hints follow access and ignore collected checks and foreign worlds", actions=start),
        phase("another slot's hint update cannot replace the local list",
              actions=[dict(kind="hint_list", callback="reply", key="_read_hints_2_7", value=[])]),
        phase("hints only hides unhinted and completed checks without changing room totals",
              actions=[only], filtered=True, visible=2, done=0, reachable_count=1),
        phase("show all cancels hints only and updates access for both ages",
              actions=[dict(kind="click", control="reset")], show_all=True, reachable_count=3,
              cave=section("Normal", "Priority", hint=["Ruby Bell", "Quartz", "accessible"])),
        phase("reachable filter also hides blocked hints from both tooltips", actions=[start[0], reachable],
              cave=hidden, reachable_only=True, visible=3),
        phase("unconfirmed event changes a hint to inspect without checking it", actions=[reachable],
              state=values | {f"ootrr_visited_{right}": True}, chest=inspect, reachable_count=1),
        phase("set reply replaces the full list and clears the removed highlight",
              actions=[dict(kind="hint_list", callback="reply", value=[key])], cave=section("None")),
        phase("found hints are not checked-location proof",
              actions=[dict(kind="hint_list", callback="reply",
                            value=[key, hint(other, 7) | dict(found=True), bell | dict(status=40)])],
              cave=section("None")),
        phase("collecting the last hint releases the hints-only filter",
              actions=[only, dict(kind="ap_location", id=right)], chest=opened, cave=section("None"),
              room_done=2, done=2, reachable_count=1),
        phase("a fresh reply cannot revive a checked hint",
              actions=[dict(kind="hint_list", callback="reply", value=[key, bell])],
              chest=opened, room_done=2, done=2, reachable_count=1),
        phase("new room clears all previous highlights and hint text",
              state=values | {"ootrr_profile_id": "synthetic-after-hints", "ootrr_room": "another-room"},
              chest=section(), cave=section("None")),
    ]


async def validate(args):
    pack, executable = args.pack.resolve(), args.poptracker.resolve()
    if not executable.is_file() or not (pack / "manifest.json").is_file():
        raise ValueError("Select an existing PopTracker executable and generated pack.")
    manifest = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))
    variant = args.variant or next(iter(manifest["variants"]))
    flags = manifest["variants"][variant].get("flags", [])
    if "uat" not in flags or any(flag in flags for flag in ("apmanual", "aphintgame")):
        raise ValueError("The tested variant must enable UAT and omit AP mutation capabilities.")
    original_hashes = hashes(pack)
    home = args.output.resolve() if args.output else Path(tempfile.mkdtemp(prefix="ootrr-poptracker-validation-"))
    home.mkdir(parents=True, exist_ok=True)
    runtime, copied_pack = home / "runtime", home / "pack"
    if runtime.exists() or copied_pack.exists():
        raise ValueError("Use a fresh output directory.")
    runtime.mkdir()
    shutil.copy2(executable, runtime / executable.name)
    shutil.copytree(executable.parent / "assets", runtime / "assets")
    shutil.copytree(pack, copied_pack)
    (runtime / "portable.txt").write_text("Private regression runtime\n", encoding="utf-8")
    config = runtime / "portable-config/PopTracker"
    config.mkdir(parents=True)
    (config / "PopTracker.json").write_text(json.dumps({
        "check_for_updates": False, "add_emo_packs": False, "do_not_track": True,
        "log": True, "debug": ["errors"], "software_renderer": True,
        "fps_limit": 30, "software_fps_limit": 30, "window": {"size": [1000, 780], "pos": [0, 0]}
    }), encoding="utf-8")
    marker_codes = map_marker_codes(pack)
    metadata = "OOTRR_TEST_MAP_MARKERS = {" + ",".join(json.dumps(code, ensure_ascii=False)
                                                       for code in marker_codes) + "}\n"
    status_codes = set()
    for path in (pack / "layouts").glob("*.json"):
        status_codes.update(re.findall(r"ootrr_region_status_[a-z0-9_]+", path.read_text(encoding="utf-8")))
    metadata += "OOTRR_TEST_LAYOUT_STATUSES = {" + ",".join("[" + json.dumps(code) + "]=true"
                                                           for code in sorted(status_codes)) + "}\n"
    (copied_pack / "scripts/ootrr_validation_only.lua").write_text(metadata + PROBE, encoding="utf-8")
    with (copied_pack / "scripts/init.lua").open("a", encoding="utf-8") as stream:
        stream.write('\nScriptHost:LoadScript("scripts/ootrr_validation_only.lua")\n')
    log_path = config / "log.txt"
    clients, traffic = set(), []
    version = tuple(int(part) for part in manifest.get("package_version", "0.0.0").split(".")[:3])
    phases = scenarios(extended=version >= (0, 3, 0))
    catalogue = json.loads((pack / 'data/catalogue.json').read_text(encoding='utf-8'))
    if catalogue.get('cross_region_locations', 0):
        # A check has one saved state but can be referenced by its original
        # sector and by its actual physical map. Global totals remain unique.
        values = phases[3][0].copy()
        for location in LOCATION_IDS.values():
            values[f'ootrr_enabled_{location}'] = False
        cross = LOCATION_IDS['HF Open Grotto Chest']
        values.update(ootrr_profile_id='synthetic-physical-references',
                      ootrr_map='LakeHylia_Child', ootrr_region='lake', ootrr_age='child')
        values[f'ootrr_enabled_{cross}'] = True
        values[f'ootrr_location_{cross}'] = True
        visible = dict(selected_room=1, visible=1, done=1, remaining=0, hidden=0, room_done=1)
        phases.append((values, dict(name='completed check on its physical map shares one canonical state',
            reconnect=True, age='child', healthy=True, regions={'field':visible, 'lake':visible},
            totals=dict(selected_room=1, room_done=1, visible=1, done=1, remaining=0),
            actions=[{'kind':'options', 'value':dict(age='child', follow_age=True,
                show_completed=True, reachable_only=False)}, {'kind':'click', 'control':'current'}],
            locations={cross:dict(remaining=0, access='Cleared', visible=True)})))
        hidden = visible | dict(visible=0, done=0, hidden=1)
        phases.append((values.copy(), dict(name='completed filter hides both map references without clearing progress',
            age='child', healthy=True, regions={'field':hidden, 'lake':hidden},
            totals=dict(selected_room=1, room_done=1, visible=0, done=0, remaining=0),
            actions=[{'kind':'click', 'control':'completed'}],
            locations={cross:dict(remaining=0, access='None', visible=False)})))
    if version >= (0, 4, 2):
        phases.extend(hint_scenarios(phases[3][0]))
    sync_phase = 0

    def packet(values, expected, phase):
        commands = [{"cmd": "Var", "name": name, "value": value} for name, value in (values or {}).items()]
        if values is not None:
            commands.append({"cmd": "Var", "name": "ootrr_snapshot", "value": phase})
        commands.append({"cmd": "Var", "name": "ootrr_test_expect", "value": expected | {"phase": phase}})
        return json.dumps(commands, allow_nan=False)

    async def handler(connection):
        clients.add(connection)
        try:
            await connection.send(json.dumps([{"cmd": "Info", "protocol": 0,
                                               "name": "OOTRR private fixture", "version": "1.0"}]))
            async for raw in connection:
                request = json.loads(raw)
                traffic.append(request)
                if any(command.get("cmd") == "Sync" for command in request):
                    await connection.send(packet(*phases[sync_phase], sync_phase + 1))
        except ConnectionClosed:
            pass
        finally:
            clients.discard(connection)

    server, process, passed, screenshots = None, None, [], []
    engine_output = (home / "engine-output.log").open("w", encoding="utf-8")
    started = time.monotonic()
    try:
        # Refuse an occupied port instead of interfering with another bridge.
        server = await serve(handler, "127.0.0.1", 65399)
        environment = os.environ.copy()
        environment.update(SDL_VIDEODRIVER="windows" if args.screenshots else "dummy",
                           SDL_RENDER_DRIVER="software", SDL_AUDIODRIVER="dummy")
        startup = None
        if os.name == "nt":
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = 4 if args.screenshots else 0  # show without activation
        process = subprocess.Popen([str(runtime / executable.name), "--no-console", "--yes", "--pack-variant",
                                    variant, str(copied_pack)], cwd=runtime, env=environment,
                                   stdin=subprocess.DEVNULL, stdout=engine_output, stderr=subprocess.STDOUT,
                                   startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        for index, (values, expected) in enumerate(phases, 1):
            sync_phase = index - 1
            if index > 1:
                if expected.get("reconnect") and server is None:
                    server = await serve(handler, "127.0.0.1", 65399)
                else:
                    if not clients:
                        raise RuntimeError("PopTracker disconnected before the next fixture phase.")
                    for connection in tuple(clients):
                        await connection.send(packet(values, expected, index))
                    if values is None and not expected.get("keep_transport"):
                        await asyncio.sleep(0.1)
                        server.close()
                        await server.wait_closed()
                        server = None
            deadline = time.monotonic() + args.timeout
            while time.monotonic() < deadline:
                await asyncio.sleep(0.1)
                text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
                errors = [line for line in text.splitlines() if any(marker in line for marker in (
                    'Error running "', 'Error loading "', 'Unknown property "', 'Unsupported layout',
                    'Unknown layout', 'Failed to load image', 'Failed to load font', 'Error calling ',
                    'Execution aborted. Limit reached.',
                    'WARNING: renaming duplicate location', 'WARNING: merging duplicate location',
                    'Location: Section: extra data', 'Location: invalid', 'MapLocation: invalid'))]
                if errors:
                    raise RuntimeError(errors[0])
                if f"OOTRR_POPTRACKER_TEST_FAIL {index} " in text:
                    raise RuntimeError(next(line for line in text.splitlines() if f"OOTRR_POPTRACKER_TEST_FAIL {index} " in line))
                if f"OOTRR_POPTRACKER_TEST_PASS {index}\n" in text:
                    passed.append(index)
                    requested_name = any(name in expected.get("name", "") for name in args.screenshot_name)
                    if args.screenshots and (not args.screenshot_phase and not args.screenshot_name
                                             or index in args.screenshot_phase or requested_name):
                        for width, height in args.window_size:
                            destination = home / "screenshots" / f"phase-{index:02d}-{width}x{height}.png"
                            actual_size = capture_owned_window(process.pid, destination, (width, height))
                            screenshots.append({"path": str(destination.relative_to(home)),
                                                "requested_size": [width, height], "actual_size": actual_size})
                    break
                if process.poll() is not None:
                    raise RuntimeError("PopTracker exited while loading the generated pack.")
            else:
                raise TimeoutError(f"PopTracker did not validate fixture phase {index}.")
        if hashes(pack) != original_hashes:
            raise RuntimeError("The source pack changed during validation.")
        result = {"result": "PASS", "phases": passed, "seconds": round(time.monotonic() - started, 3),
                  "scenarios": [expected.get("name", "native snapshot regression") for _, expected in phases],
                  "engine": str(executable), "pack": str(pack), "variant": variant,
                  "map_marker_objects": len(marker_codes),
                  "screenshots": screenshots,
                  "source_pack_unchanged": True, "real_game_or_ap_server_access": False,
                  "ap_coverage": "Registered AP callbacks with synthetic state; no AP protocol connection.",
                  "scope": "Actual PopTracker Lua/renderer and loopback UAT fixture; optional private-window screenshots; no gameplay test."}
        (home / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2))
        print("Report:", home)
        return 0
    except Exception as error:
        result = {"result": "FAIL", "phases": passed, "error": str(error)}
        (home / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2))
        if log_path.is_file():
            print(log_path.read_text(encoding="utf-8", errors="replace")[-6000:])
        print("Report:", home)
        return 1
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
        if process is not None:
            process.communicate(timeout=5)
        engine_output.close()
        if server is not None:
            server.close()
            await server.wait_closed()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack", type=Path, default=ROOT / "tracker/poptracker")
    parser.add_argument("--poptracker", type=Path, required=True)
    parser.add_argument("--variant")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--timeout", type=float, default=20, help="Maximum seconds for each fixture phase.")
    parser.add_argument("--screenshots", action="store_true", help="Render a private visible window and capture every phase by PID.")
    parser.add_argument("--screenshot-phase", type=int, action="append",
                        help="Capture selected phase numbers only; repeat (default: every phase).")
    parser.add_argument("--screenshot-name", action="append", default=[],
                        help="Capture scenarios whose name contains this text; repeat to select several.")
    parser.add_argument("--window-size", type=int, nargs=2, action="append", metavar=("WIDTH", "HEIGHT"),
                        help="Screenshot window size; repeat to compare layouts (default: 1000 780).")
    args = parser.parse_args()
    args.screenshot_phase = args.screenshot_phase or []
    args.window_size = args.window_size or [(1000, 780)]
    return asyncio.run(validate(args))


if __name__ == "__main__":
    raise SystemExit(main())
