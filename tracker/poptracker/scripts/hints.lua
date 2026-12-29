-- AP supplies a complete snapshot for both Get and SetNotify. Only the
-- finding slot owns a marker. A receiver can be playing a different game.
local S, H = OOTRR_STATE, OOTRR_HELPERS
local PAGE_SIZE = 6
S.hint_lines, S.hint_count, S.restore_highlights = {}, 0, true

local function display_name(value, fallback)
    if type(value) ~= "string" or value == "" or value == "Unknown" then return fallback end
    return (value:gsub("%c", " "))
end

local function describe(api, hint)
    local receiver, item = tonumber(hint.receiving_player), tonumber(hint.item)
    local player = receiver and ("Joueur " .. receiver) or "destinataire inconnu"
    local name = item and ("Objet " .. item) or "Objet inconnu"
    -- Some games' data packages can still be loading at login.
    if receiver and receiver > 0 then
        local ok, alias = pcall(function() return api:GetPlayerAlias(receiver) end)
        if ok then player = display_name(alias, player) end
        if item then
            local resolved, label = pcall(function()
                local game = api:GetPlayerGame(receiver)
                if game and game ~= "" then return api:GetItemName(item, game) end
            end)
            if resolved then name = display_name(label, name) end
        end
    end
    return name .. " → " .. player
end

function S.bind_hints(api)
    local function receive(key, value)
        if not S.ap.hint_key or key ~= S.ap.hint_key or type(value) ~= "table" then return end
        local pending = {}
        for _, hint in pairs(value) do
            if type(hint) == "table" and tonumber(hint.finding_player) == S.ap.player
                and not H.boolean(hint.found) and tonumber(hint.status) ~= 40 then
                local id = tonumber(hint.location)
                if id and OOTRR_DATA.locations[id] and (not S.ap.enabled or S.ap.enabled[id]) then
                    pending[id] = describe(api, hint)
                end
            end
        end
        S.ap.hints = pending
        S.bump()
    end
    api:AddRetrievedHandler("OOT Remake hints", receive)
    api:AddSetReplyHandler("OOT Remake hint updates", receive)
end

function S.start_hints(api)
    local team, slot = tonumber(api.TeamNumber), tonumber(api.PlayerNumber)
    if not team or team < 0 or not slot or slot <= 0 or slot ~= S.ap.player then return end
    local key = string.format("_read_hints_%d_%d", team, slot)
    S.ap.hint_key = key
    -- Subscribe first so a new hint cannot fall between the snapshot and the watch.
    api:SetNotify({key})
    api:Get({key})
end

local function style(id)
    local access = S.reachability(id, false)
    if access == AccessibilityLevel.Normal then return Highlight.Priority, "accessible" end
    if access == AccessibilityLevel.None then return Highlight.NoPriority, "bloqué" end
    return Highlight.Unspecified, "accès à confirmer"
end

local function set_highlight(id, color)
    local section = H.object(OOTRR_DATA.locations[id].code)
    if section and section.Highlight ~= color then section.Highlight = color end
end

function S.refresh_hints()
    local matching = not S.local_state or S.ap_matches_local()
    local pending = matching and S.ap.hints or nil
    local lines, visible, count, accessible = {}, {}, 0, 0
    for id, description in pairs(pending or {}) do
        if S.enabled(id) and not S.checked(id) then
            count = count + 1
            if S.visible_id(id, false) then
                local color, status = style(id)
                set_highlight(id, color)
                if color == Highlight.Priority then accessible = accessible + 1 end
                local row = OOTRR_DATA.locations[id]
                local line = "HINT · " .. row.name .. " · " .. status .. "\n    " .. description
                lines[id] = line
                visible[#visible + 1] = line
            end
        end
    end
    -- PopTracker serializes section highlights in its autosave. Reconcile
    -- once after loading, then touch only markers that were active before.
    for id in pairs(S.restore_highlights and OOTRR_DATA.locations or S.hint_lines) do
        if not lines[id] then set_highlight(id, Highlight.None) end
    end
    S.restore_highlights, S.hint_lines, S.hint_count = false, lines, count
    if count == 0 and S.hints_only then S.hints_only = false; S.bump() end

    local label = S.labels.hints
    local title, detail, color = "HINTS · connecter AP", "Connecte le bouton AP à ta salle pour voir ses hints.", "#AFC4D2"
    if S.ap.hint_key and not matching then
        title, detail = "HINTS · autre partie", "La salle ou le joueur AP diffère de la sauvegarde."
    elseif pending then
        title, detail = "HINTS · aucun en attente", "Aucun hint en attente dans ton monde."
        if count > 0 then
            table.sort(visible)
            local pages = math.max(1, math.ceil(#visible / PAGE_SIZE))
            local page = ((S.hint_page or 1) - 1) % pages + 1
            S.hint_page = page
            local heading = S.hints_only and "HINTS SEULS" or "HINTS"
            title = string.format("%s · %d/%d", heading, #visible, count)
            if S.healthy() then
                title = title .. string.format(" · %d accessible%s", accessible, accessible == 1 and "" or "s")
            end
            color = "#FFD76D"
            local text = {string.format("Hints visibles · %d / %d", #visible, count),
                          "Or · accessible     Bleu-violet · bloqué     Blanc · à confirmer",
                          S.hints_only and "Clic pour réafficher les autres checks." or "Clic pour isoler les hints sur la carte."}
            if #visible < count then text[#text + 1] = "TOUT affiche aussi les hints masqués par les filtres." end
            if pages > 1 then text[#text + 1] = string.format("Page %d/%d · clic droit pour la suite", page, pages) end
            for n = (page - 1) * PAGE_SIZE + 1, math.min(page * PAGE_SIZE, #visible) do
                text[#text + 1] = visible[n]
            end
            detail = table.concat(text, "\n")
        end
    elseif S.ap.hint_key then
        title, detail = "HINTS · synchronisation", "En attente des hints d’Archipelago."
    end
    if S.ap.hint_key and S.backend_ap ~= 3 and matching then
        detail = "AP hors ligne · dernière liste reçue\n" .. detail
    end
    H.overlay(label, title, color)
    label.Name = detail
end
