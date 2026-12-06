-- Original pack implementation. API: black-sliver/PopTracker, docs/PACKS.md.
OOTRR_HELPERS = {}
local H = OOTRR_HELPERS
local objects = {}
local overlays = {}

function H.boolean(value)
    if type(value) == "boolean" then return value end
    if type(value) == "number" then return value > 0 end
    if type(value) == "string" then return value ~= "" and value ~= "0" and value ~= "false" end
    return false
end

function H.optional_boolean(value)
    if value == nil then return nil end
    return H.boolean(value)
end

function H.number(value, default)
    local n = tonumber(value)
    if n == nil or n ~= n or n == math.huge or n == -math.huge then return default or 0 end
    return math.max(0, math.floor(n))
end

function H.text(value, fallback)
    if type(value) ~= "string" or value == "" then return fallback or "" end
    return value
end

function H.object(code)
    if objects[code] == nil then objects[code] = Tracker:FindObjectForCode(code) or false end
    return objects[code] or nil
end

function H.item_count(id)
    local row = OOTRR_DATA.items[tonumber(id)]
    local object = row and H.object(row.code)
    if not object then return 0 end
    if row.type == "consumable" then return H.number(object.AcquiredCount) end
    if row.type == "progressive" or row.type == "progressive_toggle" then
        return H.number(object.CurrentStage)
    end
    return object.Active and 1 or 0
end

function H.set_item(id, count)
    local row = OOTRR_DATA.items[tonumber(id)]
    local object = row and H.object(row.code)
    if not object then return end
    count = H.number(count)
    if row.max and row.max > 0 then count = math.min(count, row.max) end
    if row.type == "consumable" then
        if object.AcquiredCount ~= count then object.AcquiredCount = count end
    elseif row.type == "progressive" or row.type == "progressive_toggle" then
        if object.CurrentStage ~= count then object.CurrentStage = count end
        if row.type == "progressive_toggle" then object.Active = count > 0 end
    else
        local active = count > 0
        if object.Active ~= active then object.Active = active end
    end
end

function H.set_location(id, checked)
    local row = OOTRR_DATA.locations[tonumber(id)]
    local section = row and H.object(row.code)
    if not section then return end
    local available = checked and 0 or section.ChestCount
    if section.AvailableChestCount ~= available then section.AvailableChestCount = available end
end

function H.location_checked(id)
    local row = OOTRR_DATA.locations[tonumber(id)]
    local section = row and H.object(row.code)
    return section ~= nil and section.AvailableChestCount == 0
end

function H.batch(callback)
    local previous = Tracker.BulkUpdate
    Tracker.BulkUpdate = true
    local success, problem = pcall(callback)
    Tracker.BulkUpdate = previous
    if not success then print("[OOT Remake] Mise à jour interrompue : " .. tostring(problem)) end
    return success
end

function H.overlay(object, value, color)
    if not object then return end
    value = tostring(value)
    if overlays[object] ~= value then object:SetOverlay(value); overlays[object] = value end
    if color then object:SetOverlayColor(color) end
end

function H.region(id)
    for _, region in ipairs(OOTRR_DATA.regions or {}) do
        if region.id == id then return region end
    end
    return nil
end

function H.age_allowed(row, selected)
    if selected == "both" then return true end
    if row.age then return row.age == selected or row.age == "both" end
    if type(row.ages) ~= "table" or #row.ages == 0 then return true end
    for _, age in ipairs(row.ages) do if age == selected then return true end end
    return false
end

function H.purchased(row)
    return row.purchase == true or row.shop == true
end

function H.backend(name)
    if not AutoTracker or not AutoTracker.GetConnectionState then return -1 end
    local ok, value = pcall(function() return AutoTracker:GetConnectionState(name) end)
    return ok and value or -1
end
