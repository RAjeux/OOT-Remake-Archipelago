-- A local save is authoritative. AP alone cannot see physically awarded items.
OOTRR_STATE = {
    options = {age = "child", follow = true, follow_age = true, show_purchases = false,
               show_completed = true, reachable_only = false},
    local_state = nil,
    ap = {items = {}, checked = {}, seen = {}, enabled = nil, connected = false},
    dirty = true,
    elapsed = 0,
    since_snapshot = 100000,
    revision = 1,
    backend_uat = -1,
    backend_ap = -1,
    controls = {},
    labels = {},
    region_labels = {}
}
local S = OOTRR_STATE
local H = OOTRR_HELPERS

function S.age()
    if S.options.follow_age and S.local_state and S.local_state.age == "adult" then return "adult" end
    if S.options.follow_age then return "child" end
    return S.options.age
end

function S.healthy()
    return S.local_state ~= nil and S.local_state.ready and S.backend_uat == 3 and S.since_snapshot < 10
end

function S.bump()
    S.cached_regions, S.cached_totals = nil, nil
    S.revision = S.revision + 1
    if S.refresh_item then S.refresh_item:Set("revision", S.revision) end
    S.dirty = true
end

function S.enabled(id)
    if S.local_state then return S.local_state.enabled[id] == true end
    if S.ap.enabled ~= nil then return S.ap.enabled[id] == true end
    return true
end

function S.checked(id)
    if S.local_state then
        return S.local_state.checked[id] == true or (S.local_state.marked or {})[id] == true
            or (S.ap_matches_local() and S.ap.checked[id] == true)
    end
    if S.ap.checked[id] then return true end
    return H.location_checked(id)
end

local function matches_ap(room, player, profile)
    return room ~= "" and player > 0 and S.ap.room == room and S.ap.player == player
        and (S.ap.profile == "" or S.ap.profile == profile)
end

function S.ap_matches_local()
    local local_state = S.local_state
    return local_state ~= nil and matches_ap(local_state.room, local_state.player, local_state.profile)
end

-- Referencing the hidden provider makes changing filters/snapshots invalidate rules.
function S.base_visible_id(id)
    local row = OOTRR_DATA.locations[id]
    if not row or not S.enabled(id) then return false end
    if not S.options.show_purchases and H.purchased(row) then return false end
    return H.age_allowed(row, S.age())
end

function S.reachability(id, checked)
    if checked == nil then checked = S.checked(id) end
    if checked then return AccessibilityLevel.Cleared end
    -- A consumed native scene without its AP confirmation needs inspection.
    if S.local_state and S.local_state.visited[id] then return AccessibilityLevel.Inspect end
    if not S.healthy() then return AccessibilityLevel.Inspect end
    local age = S.age()
    local child = S.local_state.child[id]
    local adult = S.local_state.adult[id]
    local reachable
    if age == "child" then reachable = child
    elseif age == "adult" then reachable = adult
    elseif child == true or adult == true then reachable = true
    elseif child == false and adult == false then reachable = false
    end
    if reachable == nil then return AccessibilityLevel.Inspect end
    return reachable and AccessibilityLevel.Normal or AccessibilityLevel.None
end

function S.visible_id(id, checked)
    if not S.base_visible_id(id) then return false end
    if checked == nil then checked = S.checked(id) end
    if S.hints_only and (checked or not S.ap.hints or not S.ap.hints[id] or
        (S.local_state and not S.ap_matches_local())) then return false end
    if not S.options.show_completed and checked then return false end
    -- An offline tracker cannot identify the reachable subset. Keep unknown checks visible.
    if S.options.reachable_only and S.healthy() and not checked
        and S.reachability(id, checked) ~= AccessibilityLevel.Normal then return false end
    return true
end

function S.access_id(id)
    if not S.visible_id(id) then return AccessibilityLevel.None end
    return S.reachability(id)
end

function ootrr_visible(raw_id)
    Tracker:ProviderCountForCode("ootrr_refresh")
    return S.visible_id(tonumber(raw_id))
end

function ootrr_access(raw_id)
    Tracker:ProviderCountForCode("ootrr_refresh")
    return S.access_id(tonumber(raw_id))
end

-- Older rooms left this submerged chest vanilla. Its own section follows
-- the save, without masquerading as an AP location or changing room totals.
function ootrr_well_local_visible()
    Tracker:ProviderCountForCode("ootrr_refresh")
    local well = S.local_state and S.local_state.local_well
    if S.hints_only or not well or S.enabled(OOTRR_DATA.well_side_id) or S.age() == "adult" then return false end
    if well.checked then return S.options.show_completed end
    return not S.options.reachable_only or not S.healthy() or well.reachable == true
end

function ootrr_well_local_access()
    if not ootrr_well_local_visible() then return AccessibilityLevel.None end
    local well = S.local_state.local_well
    if well.checked then return AccessibilityLevel.Cleared end
    if not S.healthy() or well.reachable == nil then return AccessibilityLevel.Inspect end
    return well.reachable and AccessibilityLevel.Normal or AccessibilityLevel.None
end

local function update_well_section(well)
    if not OOTRR_DATA.local_well then return end
    local section = H.object(OOTRR_DATA.local_well)
    if not section then return end
    local available = well and well.checked and 0 or section.ChestCount
    if section.AvailableChestCount ~= available then section.AvailableChestCount = available end
end

function S.reset_objects()
    H.batch(function()
        for id in pairs(OOTRR_DATA.items) do H.set_item(id, 0) end
        for id in pairs(OOTRR_DATA.locations) do H.set_location(id, false) end
        update_well_section(nil)
    end)
end

function S.snapshot(store)
    local function read(name) return store:ReadVariable(name) end
    if read("ootrr_snapshot") == nil then return end
    S.transport_status = H.text(read("ootrr_status"))
    S.transport_error = H.text(read("ootrr_error"))
    local profile = H.text(read("ootrr_profile_id"))
    local ready = H.boolean(read("ootrr_ready"))
    if profile == "" then
        if S.local_state then S.local_state.ready = false end
        S.since_snapshot = 0
        S.bump()
        return
    end
    if S.local_state and S.local_state.profile ~= profile then
        S.local_state = nil
        -- AP can finish connecting to the new room before its first save arrives.
        if not matches_ap(H.text(read("ootrr_room")), H.number(read("ootrr_player")), profile) then
            S.ap = {items = {}, checked = {}, seen = {}, enabled = nil, connected = false}
        end
        S.hints_only = false
        -- A room change resets tracked objects; viewing preferences belong to the user.
        S.focused_region = nil
        S.reset_objects()
    end
    if not ready then
        if S.local_state then S.local_state.ready = false end
        S.since_snapshot = 0
        S.bump()
        return
    end
    local draft = {
        profile = profile, ready = true, room = H.text(read("ootrr_room")), player = H.number(read("ootrr_player")),
        slot = H.text(read("ootrr_slot")), map = H.text(read("ootrr_map")),
        region = H.text(read("ootrr_region")), age = H.text(read("ootrr_age"), "child"),
        caption = H.text(read("ootrr_saved_at"), H.text(read("ootrr_caption"))), hearts = tonumber(read("ootrr_hearts")),
        entrances = type(read("ootrr_entrances")) == "table" and read("ootrr_entrances") or {},
        rupees = H.number(read("ootrr_rupees")), items = {}, checked = {}, enabled = {},
        child = {}, adult = {}, visited = {}, marked = {}
    }
    -- Read into a draft first: a malformed update cannot leave half a new room.
    for id in pairs(OOTRR_DATA.items) do draft.items[id] = H.number(read("ootrr_item_" .. id)) end
    for id in pairs(OOTRR_DATA.locations) do
        draft.enabled[id] = H.boolean(read("ootrr_enabled_" .. id))
        if draft.enabled[id] then
            draft.checked[id] = H.boolean(read("ootrr_location_" .. id))
            draft.marked[id] = H.boolean(read("ootrr_marked_" .. id))
            draft.child[id] = H.optional_boolean(read("ootrr_reach_child_" .. id))
            draft.adult[id] = H.optional_boolean(read("ootrr_reach_adult_" .. id))
            draft.visited[id] = H.boolean(read("ootrr_visited_" .. id))
        end
    end
    local well = read("ootrr_local_well")
    if type(well) == "table" and well.checked ~= nil and not draft.enabled[OOTRR_DATA.well_side_id] then
        draft.local_well = {checked = H.boolean(well.checked), reachable = H.optional_boolean(well.reachable)}
    end
    S.local_state = draft
    S.since_snapshot = 0
    S.backend_uat = H.backend("UAT")
    H.batch(function()
        for id, count in pairs(draft.items) do H.set_item(id, count) end
        for id in pairs(OOTRR_DATA.locations) do H.set_location(id, S.checked(id)) end
        update_well_section(draft.local_well)
        S.bump()
    end)
    S.focus_region()
end

function S.ap_clear(slot_data)
    S.hints_only, S.hint_page = false, 1
    S.ap = {items = {}, checked = {}, seen = {}, enabled = nil, connected = true}
    if Archipelago then
        S.ap.room = H.text(Archipelago.Seed)
        S.ap.player = H.number(Archipelago.PlayerNumber)
    end
    S.ap.profile = type(slot_data) == "table" and H.text(slot_data.token) or ""
    local selected = type(slot_data) == "table" and slot_data.checks or nil
    if type(selected) == "table" then
        S.ap.enabled = {}
        for _, value in pairs(selected) do
            local id = tonumber(value)
            if id then S.ap.enabled[id] = true end
        end
    elseif Archipelago and Archipelago.MissingLocations then
        S.ap.enabled = {}
        for _, value in pairs(Archipelago.MissingLocations) do
            local id = tonumber(value)
            if id then S.ap.enabled[id] = true end
        end
        for _, value in pairs(Archipelago.CheckedLocations or {}) do
            local id = tonumber(value)
            if id then S.ap.enabled[id] = true end
        end
    end
    -- Connecting AP is never allowed to erase inventory read from the save.
    if not S.local_state then S.reset_objects()
    else H.batch(function()
        for id in pairs(OOTRR_DATA.locations) do H.set_location(id, S.checked(id)) end
    end) end
    S.bump()
end

function S.ap_item(index, raw_id)
    local id = tonumber(raw_id)
    if not id or not OOTRR_DATA.items[id] or S.ap.seen[index] then return end
    S.ap.seen[index] = id
    S.ap.items[id] = (S.ap.items[id] or 0) + 1
    if not S.local_state then H.set_item(id, S.ap.items[id]) end
    S.bump()
end

function S.ap_location(raw_id)
    local id = tonumber(raw_id)
    if not id or not OOTRR_DATA.locations[id] then return end
    S.ap.checked[id] = true
    if not S.local_state or S.ap_matches_local() then H.set_location(id, true) end
    S.bump()
end

function S.focus_region(force)
    if (not force and not S.options.follow) or not S.local_state then return end
    local region = H.region(S.local_state.region)
    if not region then return end
    local age = S.age()
    if age == "both" then age = H.text(S.local_state.age, "unknown") end
    local identity = region.id .. ":" .. age
    if not force and S.focused_region == identity then return end
    if region.group then Tracker:UiHint("ActivateTab", region.group) end
    Tracker:UiHint("ActivateTab", region.tab or region.name)
    local age_tab = type(region.age_tabs) == "table" and region.age_tabs[age] or nil
    if type(age_tab) == "string" and age_tab ~= "" then Tracker:UiHint("ActivateTab", age_tab) end
    S.focused_region = identity
end

function S.regional_counts()
    if S.cached_regions and not S.dirty then return S.cached_regions, S.cached_totals end
    local result = {}
    local totals = {selected_room = 0, room_done = 0, visible = 0, done = 0, remaining = 0, reachable = 0,
                    ap_done = 0, marked_done = 0}
    for _, region in ipairs(OOTRR_DATA.regions or {}) do
        result[region.id] = {selected_room = 0, visible = 0, done = 0, remaining = 0, hidden = 0,
                             room_done = 0, reachable = 0}
    end
    for id, row in pairs(OOTRR_DATA.locations) do
        if S.enabled(id) then
            local checked = S.checked(id)
            local visible = S.visible_id(id, checked)
            local reachable = visible and not checked and S.reachability(id, checked) == AccessibilityLevel.Normal
            -- A physical check can appear on a neighbouring plan and in its
            -- canonical sector's reference list. Global totals count it once.
            totals.selected_room = totals.selected_room + 1
            if checked then totals.room_done = totals.room_done + 1 end
            local confirmed = (S.local_state and S.local_state.checked[id] == true)
                or ((not S.local_state or S.ap_matches_local()) and S.ap.checked[id] == true)
            if confirmed then totals.ap_done = totals.ap_done + 1
            elseif checked and S.local_state then totals.marked_done = totals.marked_done + 1 end
            if visible then
                totals.visible = totals.visible + 1
                if checked then totals.done = totals.done + 1
                else
                    totals.remaining = totals.remaining + 1
                    if reachable then totals.reachable = totals.reachable + 1 end
                end
            end
            for _, region_id in ipairs(row.regions or {row.region}) do
                local counts = result[region_id]
                if counts then
                    counts.selected_room = counts.selected_room + 1
                    if checked then counts.room_done = counts.room_done + 1 end
                    if visible then
                        counts.visible = counts.visible + 1
                        if checked then counts.done = counts.done + 1
                        else
                            counts.remaining = counts.remaining + 1
                            if reachable then counts.reachable = counts.reachable + 1 end
                            if S.hint_lines[id] then
                                counts.hints = counts.hints or {}
                                counts.hints[#counts.hints + 1] = S.hint_lines[id]
                            end
                        end
                    else counts.hidden = counts.hidden + 1 end
                end
            end
        end
    end
    S.cached_regions, S.cached_totals = result, totals
    return result, totals
end

function S.region_counts(region_id)
    return S.regional_counts()[region_id]
        or {selected_room = 0, visible = 0, done = 0, remaining = 0, hidden = 0}
end

function S.region_status(counts)
    if counts.hints and #counts.hints > 0 then
        return string.format("HINTS · %d   |   %d checks restants · %d masqués", #counts.hints,
                             counts.remaining, counts.hidden), "#FFD76D"
    end
    if counts.selected_room == 0 then
        return "Aucun check AP sélectionné · voir les autres lieux", "#A4B5C5"
    end
    if counts.room_done == counts.selected_room then
        return string.format("Zone terminée · %d / %d checks", counts.room_done, counts.selected_room), "#7BE3B0"
    end
    if counts.visible == 0 then
        return string.format("Tout est masqué par les filtres · %d checks · bouton TOUT", counts.hidden), "#F1C879"
    end
    if counts.remaining == 0 then
        return string.format("Vue terminée · %d faits · %d masqués", counts.done, counts.hidden), "#7BE3B0"
    end
    return string.format("%d checks affichés · %d restants · %d masqués",
                         counts.visible, counts.remaining, counts.hidden), "#E8E8D6"
end

function S.counts()
    local _, totals = S.regional_counts()
    return totals.visible, totals.done, totals.reachable
end

function S.refresh()
    if not S.dirty then return end
    S.cached_regions, S.cached_totals = nil, nil
    S.dirty = false
    S.refresh_hints()
    if S.update_controls then S.update_controls() end
    local regional_counts, totals = S.regional_counts()
    local total, done, reachable = totals.visible, totals.done, totals.reachable
    local source, color = "Mode manuel • accès à confirmer", "#A4B5C5"
    if S.healthy() then source, color = "Sauvegarde reliée · lecture seule", "#7BE3B0"
    elseif S.local_state then source, color = "Dernier état conservé · liaison en pause", "#F1C879"
    elseif S.backend_ap == 3 then source, color = "Archipelago · inventaire partiel", "#95C6F0"
    elseif S.ap.connected then source, color = "Dernier état AP · hors ligne", "#F1C879" end
    H.overlay(S.labels.source, source, color)
    local age = S.age() == "adult" and "Adulte" or S.age() == "both" and "Les deux âges" or "Enfant"
    local place = S.local_state and S.local_state.map or "Position non synchronisée"
    local region = S.local_state and H.region(S.local_state.region)
    if region then place = region.name end
    H.overlay(S.labels.position, place .. " · " .. age, "#E8E8D6")
    local caption = S.local_state and H.text(S.local_state.caption) or ""
    local y, m, d, h, minute = caption:match("(%d%d%d%d)%-(%d%d)%-(%d%d) (%d%d):(%d%d)")
    if y then caption = d .. "/" .. m .. " à " .. h .. ":" .. minute end
    H.overlay(S.labels.saved, caption ~= "" and ("Enregistrée le " .. caption) or "En attente d’une sauvegarde", "#AFC4D2")
    if S.labels.position and S.local_state then
        local details = "Dernière sauvegarde : " .. H.text(S.local_state.caption, "date inconnue")
        if S.local_state.hearts then details = details .. "\nCœurs maximum : " .. tostring(S.local_state.hearts) end
        details = details .. "\nZone du jeu : " .. S.local_state.map
        S.labels.position.Name = details
    end
    local room_total, room_done = totals.selected_room, totals.room_done
    local count_text = string.format("Partie : %d / %d · %d restants", room_done, room_total, room_total - room_done)
    if totals.marked_done > 0 then
        count_text = string.format("AP : %d / %d · %d faits déclarés", totals.ap_done, room_total, totals.marked_done)
    end
    if not S.local_state and S.ap.enabled == nil then count_text = "Catalogue manuel : " .. room_total .. " checks" end
    H.overlay(S.labels.count, count_text, "#E8E8D6")
    if S.labels.count then
        S.labels.count.Name = string.format("Checks confirmés par AP ou la sauvegarde : %d / %d\nFaits déclarés : %d (suivi local, sans validation Archipelago)",
                                           totals.ap_done, room_total, totals.marked_done)
    end
    if S.healthy() then
        H.overlay(S.labels.logic, string.format("Vue : %d · %d accessibles · %d rubis", total, reachable, S.local_state.rupees), "#7BE3B0")
    else H.overlay(S.labels.logic, "Vue : " .. total .. " · accès à confirmer", "#95C6F0") end
    if S.labels.source then
        local detail = S.local_state and ("Joueur : " .. S.local_state.slot .. "\nSalle : " .. S.local_state.room)
            or "La liaison à la sauvegarde suit aussi les objets obtenus dans ton propre monde."
        local errors = {no_profile = "Aucune partie préparée trouvée.", room_unavailable = "Fichier de partie indisponible.",
            room_mismatch = "La sauvegarde appartient à une autre partie.", save_unavailable = "Sauvegarde indisponible.",
            save_changing = "Le jeu écrit la sauvegarde. Nouvelle lecture automatique en cours.",
            invalid_save = "Lecture de sauvegarde invalide. Le dernier état valide est conservé.",
            read_error = "Lecture temporairement impossible. Nouvelle tentative automatique."}
        detail = detail .. "\nSuivi des fichiers enregistrés, après une sauvegarde du jeu."
        if errors[S.transport_error] then detail = detail .. "\n" .. errors[S.transport_error] end
        S.labels.source.Name = detail
    end
    local entrance_keys = {}
    for key, destination in pairs(S.local_state and S.local_state.entrances or {}) do
        if type(key) == "string" and type(destination) == "string" then entrance_keys[#entrance_keys + 1] = key end
    end
    table.sort(entrance_keys)
    H.overlay(S.labels.entrances, #entrance_keys > 0 and "Entrées mélangées · survoler" or "Entrées : en attente du suivi", "#B8CFDA")
    if S.labels.entrances then
        local function french(name)
            for _, row in ipairs(OOTRR_DATA.regions or {}) do
                if row.english == name then return row.name end
            end
            return tostring(name)
        end
        local lines = {"Entrée habituelle → Donjon de cette salle"}
        for _, name in ipairs(entrance_keys) do
            lines[#lines + 1] = french(name) .. " → " .. french(S.local_state.entrances[name])
        end
        if #entrance_keys == 0 then lines = {"Relie la sauvegarde pour afficher les entrées de ta salle."} end
        S.labels.entrances.Name = table.concat(lines, "\n")
    end
    for _, row in ipairs(OOTRR_DATA.regions or {}) do
        local item, counts = S.region_labels[row.id], regional_counts[row.id]
        if item and counts then
            local text, status_color = S.region_status(counts)
            H.overlay(item, text, status_color)
            local detail = string.format("%s\nChecks sélectionnés dans la partie : %d\nAffichés : %d · Faits : %d · Restants : %d\nMasqués par les filtres : %d\nTOUT affiche les deux âges, achats et checks terminés.",
                                      row.name, counts.selected_room, counts.visible, counts.done, counts.remaining, counts.hidden)
            if counts.hints then
                table.sort(counts.hints)
                detail = detail .. "\n" .. table.concat(counts.hints, "\n")
            end
            item.Name = detail
        end
    end
end

function S.frame(elapsed)
    elapsed = tonumber(elapsed) or 0
    S.elapsed = S.elapsed + elapsed
    S.since_snapshot = S.since_snapshot + elapsed
    if S.elapsed < 0.25 then return end
    S.elapsed = 0
    local uat, ap = H.backend("UAT"), H.backend("AP")
    if uat ~= S.backend_uat or ap ~= S.backend_ap then
        S.backend_uat, S.backend_ap = uat, ap
        S.bump()
    end
    if S.was_healthy ~= S.healthy() then S.was_healthy = S.healthy(); S.bump() end
    S.refresh()
end
