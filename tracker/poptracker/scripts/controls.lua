local S, H = OOTRR_STATE, OOTRR_HELPERS

local function custom(code, name, image)
    local item = ScriptHost:CreateLuaItem()
    item.Name = name
    item.Icon = ImageReference:FromPackRelativePath(image)
    item.PotentialCodes = {code}
    item.CanProvideCodeFunc = function(_, candidate) return candidate == code end
    item.ProvidesCodeFunc = function(object, candidate)
        if candidate ~= code then return 0 end
        return H.boolean(object:Get("active")) and 1 or 0
    end
    item:Set("active", true)
    return item
end

local refresh = custom("ootrr_refresh", "État de la carte", "images/ui/status.png")
refresh.ProvidesCodeFunc = function(object) return H.number(object:Get("revision"), 1) end
refresh:Set("revision", 1)
S.refresh_item = refresh

for _, key in ipairs({"source", "position", "saved", "count", "logic", "entrances"}) do
    local image = Tracker.ActiveVariantUID == "compact" and "images/ui/status_compact.png" or "images/ui/status.png"
    local item = custom("ootrr_status_" .. key, "État du suivi", image)
    -- Some 0.36.0 binaries omit IgnoreUserInput on LuaItem despite their API file.
    item.OnLeftClickFunc = function() end
    item.OnRightClickFunc = function() end
    item:SetOverlayFontSize(12)
    item:SetOverlayAlign("left")
    S.labels[key] = item
end

-- Each map keeps its own header. Tab selection does not have to update a
-- shared label, and an empty view can explain its room/filter scope.
for _, region in ipairs(OOTRR_DATA.regions or {}) do
    local item = custom("ootrr_region_status_" .. region.id, region.name, "images/ui/region_status.png")
    item.OnLeftClickFunc = function() end
    item.OnRightClickFunc = function() end
    item:SetOverlayFontSize(12)
    item:SetOverlayAlign("left")
    S.region_labels[region.id] = item
end

function S.set_age(age)
    if age ~= "child" and age ~= "adult" and age ~= "both" then return end
    S.options.age, S.options.follow_age = age, false
    S.bump()
    S.focus_region()
    S.refresh()
end

function S.save_options()
    local result = {}
    for key, value in pairs(S.options) do result[key] = value end
    return result
end

function S.load_options(value)
    S.restore_highlights = true
    if type(value) ~= "table" then return end
    if value.age == "child" or value.age == "adult" or value.age == "both" then S.options.age = value.age end
    for _, key in ipairs({"follow", "follow_age", "show_purchases", "show_completed", "reachable_only"}) do
        if type(value[key]) == "boolean" then S.options[key] = value[key] end
    end
    -- Older packs stored one switch for both kinds of following.
    if value.follow_age == nil and type(value.follow) == "boolean" then S.options.follow_age = value.follow end
    S.focused_region = nil
    S.bump()
end

function S.show_all()
    S.hints_only = false
    S.options.age, S.options.follow_age = "both", false
    S.options.show_purchases, S.options.show_completed, S.options.reachable_only = true, true, false
    S.bump(); S.focus_region(); S.refresh()
end

function S.current_view()
    S.focus_region(true)
    for name, size in pairs(OOTRR_DATA.map_sizes or {}) do
        Tracker:UiHint("Zoom " .. name, "1")
        Tracker:UiHint("Pan " .. name, tostring(size[1] / 2) .. "," .. tostring(size[2] / 2))
    end
end

local definitions = {
    {key = "age_auto", name = "Âge automatique : suit l’âge enregistré dans la sauvegarde, sans changer le suivi de zone", click = function()
        S.options.follow_age = true; S.bump(); S.focus_region(); S.refresh()
    end},
    {key = "child", name = "Checks enfant uniquement · le suivi de zone reste indépendant", click = function() S.set_age("child") end},
    {key = "adult", name = "Checks adulte uniquement · le suivi de zone reste indépendant", click = function() S.set_age("adult") end},
    {key = "both", name = "Checks des deux âges · chaque plan enfant/adulte reste consultable", click = function() S.set_age("both") end},
    {key = "shops", name = "Afficher ou masquer les achats : boutiques, marchands et pestes Mojo", click = function()
        S.options.show_purchases = not S.options.show_purchases; S.bump(); S.refresh()
    end},
    {key = "completed", name = "Afficher ou masquer les checks terminés · ne modifie aucune collecte", click = function()
        S.options.show_completed = not S.options.show_completed; S.bump(); S.refresh()
    end},
    {key = "reachable", name = "Afficher seulement les checks accessibles avec les objets enregistrés · filtre suspendu sans liaison", click = function()
        S.options.reachable_only = not S.options.reachable_only; S.bump(); S.refresh()
    end},
    {key = "follow", name = "Suivre automatiquement la zone sauvegardée · indépendant du filtre d’âge", click = function()
        S.options.follow = not S.options.follow
        S.focused_region = nil; S.bump(); S.focus_region(); S.refresh()
    end},
    {key = "home", name = "Vue d’ensemble d’Hyrule · navigation entre les lieux", click = function() Tracker:UiHint("ActivateTab", "Hyrule") end},
    {key = "current", name = "Revenir à la zone sauvegardée et rétablir le zoom des cartes", click = function() S.current_view() end},
    {key = "reset", name = "TOUT : afficher les deux âges, achats et checks terminés de cette salle", click = function() S.show_all() end},
    {key = "help", name = "Aide, couleurs, raccourcis et limites du suivi de sauvegarde", click = function() Tracker:UiHint("ActivateTab", "Aide") end}
}

for _, definition in ipairs(definitions) do
    local key = definition.key
    local item = custom("ootrr_control_" .. key, definition.name, "images/ui/" .. key .. ".png")
    item.OnLeftClickFunc = definition.click
    item.OnRightClickFunc = definition.click
    item.SaveFunc = function() return S.save_options() end
    item.LoadFunc = function(_, value) S.load_options(value) end
    S.controls[key] = item
end

-- Append this after the existing controls so that their saved IDs stay stable.
local image = Tracker.ActiveVariantUID == "compact" and "images/ui/status_compact.png" or "images/ui/status.png"
local hints = custom("ootrr_status_hints", "Hints Archipelago", image)
hints:SetOverlayFontSize(12)
hints:SetOverlayAlign("left")
hints.OnLeftClickFunc = function()
    if not S.hints_only and S.hint_count == 0 then return end
    S.hints_only = not S.hints_only
    S.bump()
    S.refresh()
end
hints.OnRightClickFunc = function()
    S.hint_page = (S.hint_page or 1) + 1
    S.dirty = true
    S.refresh()
end
S.labels.hints = hints

function S.update_controls()
    local active_age = S.age()
    for key, item in pairs(S.controls) do
        local active = (key == active_age and not S.options.follow_age)
            or (key == "age_auto" and S.options.follow_age)
            or (key == "shops" and S.options.show_purchases)
            or (key == "completed" and S.options.show_completed)
            or (key == "reachable" and S.options.reachable_only)
            or (key == "follow" and S.options.follow)
        if item:Get("active") ~= active then item:Set("active", active) end
        local image = "images/ui/" .. key .. (active and "_on" or "") .. ".png"
        if item:Get("image") ~= image then
            item.Icon = ImageReference:FromPackRelativePath(image)
            item:Set("image", image)
        end
    end
end
