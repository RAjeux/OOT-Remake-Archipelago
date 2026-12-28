"""Apply versioned additions only to a private, staged native AP mod."""
from pathlib import Path

from .engine import run_engine
from .feature_settings import read_features

GAME_OVER = "Event/EventFlow/DmF_SY_GameOver.bfevfl.zs"


def prepare_retry(romfs, mod, data):
    """Keep the shuffled fanfare, but don't hold Retry until a long jingle ends."""
    features = read_features(data.get("features"))
    if not features or features["settings"].get("shuffle_music", "off") == "off":
        return
    from oot_rando.patching.event_patch import _flow, patch_event_params
    from .mod_codec import Codec
    from .save_bridge import atomic
    romfs, mod = Path(romfs).resolve(), Path(mod).resolve()
    if mod == romfs or mod.is_relative_to(romfs):
        raise ValueError("Expected a staged mod for the Game Over flow.")
    target = mod / GAME_OVER
    frame = (target if target.is_file() else romfs / GAME_OVER).read_bytes()
    codec = Codec((romfs / "Pack/ZsDic.pack.zs").read_bytes())
    raw = codec.decode(frame)
    # Read the effective flow, including any fairy or difficulty edits. Match
    # only the wait that leads directly into the native Game Over pause.
    chart = _flow(raw).flowchart
    waits = [e for e in chart.events if getattr(e.data, "actor_action", None)
             and e.data.actor_action.v.v == "EventSoundWaitForBgmLayerSetFinished"
             and e.data.params and e.data.params.data.get("LayerSetName") == "FanfareLayerSet"]
    if len(waits) != 1:
        raise ValueError("Unexpected Game Over fanfare.")
    wait = waits[0]
    pause = wait.data.nxt.v
    if (chart.name != "DmF_SY_GameOver" or not pause or not getattr(pause.data, "actor_action", None)
            or pause.data.actor_action.v.v != "EventTriggerPauseMgrRequestPause"
            or not pause.data.params or pause.data.params.data.get("PauseType") != "GameOverPause"):
        raise ValueError("Unexpected Game Over pause.")
    if wait.data.params.data.get("TimeoutFrame") == 1:
        return
    # Zero can mean no timeout. A positive one-frame limit keeps the native
    # audio action, its continuation and the resource allocation intact.
    updated = patch_event_params(raw, [(wait.name, "TimeoutFrame", 480, 1)])
    if len(updated) != len(raw):
        raise ValueError("Unexpected Game Over resource size.")
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic(target, codec.encode(updated, frame))


def prepare_features(romfs, mod, data):
    features = read_features(data.get("features"))
    if features is None:
        if data.get("additional_sources"):
            raise ValueError("Additional native sources require versioned feature settings.")
        return None
    request = {"features": features, "seed": data["seed_file"]["seed"],
               "settings": data["seed_file"]["settings"],
               "additional_sources": data.get("additional_sources", [])}
    protected = {}
    for source in data.get("network_sources", {}).values():
        for variant in source.get("variants", []):
            protected.setdefault(variant["file"], set()).add(variant["actor"])
    request["protected_sources"] = {name: sorted(actors) for name, actors in sorted(protected.items())}
    if features["settings"].get("dungeon_key_tracker"):
        caps = data.get("key_caps")
        if (not isinstance(caps, list) or len(caps) != 8
                or any(type(n) is not int or not 0 <= n <= 2**31 - 1 for n in caps)):
            raise ValueError("The room is missing its dungeon-key totals.")
        request["key_caps"] = list(caps)
    print(run_engine("features", request, romfs, mod).strip(), flush=True)
    # Shuffled castle rewards are already handled by AP's opening reconciliation.
    if ("Zeldas Letter" in data.get("access_logic", {}).get("skipped_letters", [])
            and "HC Zeldas Letter" not in data.get("network_sources", {})):
        from .opening_rewards import suppress_fixed_zelda_letter
        suppress_fixed_zelda_letter(romfs, mod)
    return features


def prepare_cosmetics(romfs, mod, data):
    features = read_features(data.get("features"))
    if features is None:
        return None
    choices = features["settings"]
    if not (choices.get("cosmetic_color_mode", "off") != "off"
            or choices.get("shuffle_music", "off") != "off"
            or choices.get("shuffle_sfx", "off") != "off"):
        return features
    # A preparation retry must reproduce its appearance. It must never reroll
    # gameplay or replace the AP title graphic.
    seed = "AP-cosmetics-" + data["token"]
    print(run_engine("cosmetics", {"features": features, "seed": seed}, romfs, mod).strip(), flush=True)
    prepare_retry(romfs, mod, data)
    return features
