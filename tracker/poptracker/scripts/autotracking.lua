local S, H = OOTRR_STATE, OOTRR_HELPERS

if ScriptHost.AddVariableWatch then
    -- The bridge commits one full UAT variable batch and increments this last key.
    ScriptHost:AddVariableWatch("OOT Remake snapshot", {"ootrr_snapshot"}, function(store)
        local ok, problem = pcall(function() S.snapshot(store) end)
        if not ok then
            if S.local_state then S.local_state.ready = false end
            print("[OOT Remake] Sauvegarde non synchronisée : " .. tostring(problem))
            S.bump()
        end
        S.refresh()
    end, 100)
end

if Archipelago then
    S.bind_hints(Archipelago)
    Archipelago:AddClearHandler("OOT Remake room", function(slot_data)
        S.ap_clear(slot_data)
        S.start_hints(Archipelago)
    end)
    Archipelago:AddItemHandler("OOT Remake items", function(index, id) S.ap_item(index, id) end)
    Archipelago:AddLocationHandler("OOT Remake checks", function(id) S.ap_location(id) end)
end

ScriptHost:AddOnFrameHandler("OOT Remake status", function(elapsed) S.frame(elapsed) end)
ScriptHost:AddOnLocationSectionChangedHandler("OOT Remake manual checks", function() S.dirty = true end)

-- These hooks are observation-only. The pack never submits checks or scouts.
S.backend_uat, S.backend_ap = H.backend("UAT"), H.backend("AP")
S.refresh()
