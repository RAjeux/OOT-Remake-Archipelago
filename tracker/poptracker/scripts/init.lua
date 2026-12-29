-- Ocarina of Time Remake / Archipelago, native PopTracker pack.
ScriptHost:LoadScript("scripts/generated.lua")
assert(type(OOTRR_DATA) == "table", "Catalogue OOT Remake absent")
assert(type(OOTRR_DATA.items) == "table" and type(OOTRR_DATA.locations) == "table", "Catalogue OOT Remake invalide")

Tracker:AddItems("data/items.json")
Tracker:AddMaps("data/maps.json")
ScriptHost:LoadScript("scripts/helpers.lua")
ScriptHost:LoadScript("scripts/state.lua")
ScriptHost:LoadScript("scripts/hints.lua")
ScriptHost:LoadScript("scripts/controls.lua")
Tracker:AddLocations("data/locations.json")
Tracker:AddLayouts("layouts/inventory.json")
Tracker:AddLayouts("layouts/regions.json")
Tracker:AddLayouts(Tracker.ActiveVariantUID == "compact" and "layouts/compact.json" or "layouts/layouts.json")
-- Start dungeon tabs on their ground floor; entering a region leaves manual floor browsing intact.
Tracker:UiHint("ActivateTab", "RDC")
ScriptHost:LoadScript("scripts/autotracking.lua")
