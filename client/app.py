"""Windowed entry point for the standalone Windows application."""
import argparse
import hashlib
from importlib import resources
import json
import logging
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile


def self_test(destination):
    """Exercise the frozen runtime without a room, game dump or connection."""
    from ootrr_triforce import app_runtime
    from ootrr_triforce.catalog import DEFAULT_SETTINGS, ITEM_DATA
    from ootrr_triforce.engine import run_engine
    from ootrr_triforce.mod_codec import Codec
    from oot_rando.formats.byml_codec import build_sarc
    import ctypes
    import tkinter as tk
    from tkinter import ttk
    from ootrr_triforce.ui_theme import apply_theme, COLORS
    import zstandard

    at = app_runtime.resource_root()
    manifest = json.loads((at / "app-manifest.json").read_bytes())
    assert manifest["platform"] == "windows-x64"
    from ootrr_triforce import update_service
    assert update_service.current_version() == manifest["version"]
    assert update_service.compare_versions(manifest["version"], manifest["version"]) == 0
    if getattr(sys, "frozen", False):
        assert update_service._file_version(Path(sys.executable)) == {
            "ProductName": "OOT Remake Archipelago", "ProductVersion": manifest["version"]}
    for name, digest in manifest["payload"].items():
        assert hashlib.sha256((at / name).read_bytes()).hexdigest() == digest, name
    for name in ("ootrr_ap_hookshot.inc", "ootrr_ap_hookshot_menu.inc"):
        assert "native/" + name in manifest["payload"] and (at / "native" / name).is_file(), name
    library = ctypes.CDLL(str(at / "native/archipelago.dll"))
    for symbol in ("AP_Start", "AP_ConnectionInfo", "AP_ReceiptReplay"):
        assert getattr(library, symbol)
    settings = json.loads(run_engine("settings", {"settings": DEFAULT_SETTINGS}))
    assert settings["settings_string"].startswith("OOTRR1-")
    from ootrr_triforce.network_catalog import SCHEMA, SOURCES
    from ootrr_triforce.poptracker_launcher import verify_resources
    assert verify_resources()
    native_catalog = json.loads(run_engine("catalog", {}))
    assert native_catalog == {"schema": SCHEMA, "sources": SOURCES}
    frame = zstandard.ZstdCompressor().compress(build_sarc({"probe": b"synthetic"}))
    codec = Codec(frame)
    value = b"Standalone codec round trip."
    assert codec.decode(codec.encode(value, frame)) == value
    for language in ("i18n_fr.json", "settings_fr.json"):
        assert json.loads(resources.files("ootrr_triforce").joinpath(language).read_bytes())
    from ootrr_triforce.shop_layout import profiles as shop_profiles
    shop_geometry = shop_profiles()
    expected_models = {actor for item in ITEM_DATA.values()
                       for actor in (item["actor"], *item.get("tiers", []))}
    assert set(shop_geometry["actors"]) == expected_models
    assert shop_geometry["foreign"]["preserve_native"] is True
    from ootrr_triforce.dungeon_messages import message_id as dungeon_message
    dungeon_messages = {dungeon_message(item) for item in ITEM_DATA.values()} - {None}
    assert len(dungeon_messages) == 35
    assert dungeon_message(ITEM_DATA["Small Key (Forest Temple)"]) != dungeon_message(ITEM_DATA["Small Key (Fire Temple)"])
    assert dungeon_message(ITEM_DATA["Small Key (Treasure Chest Game)"]) is None
    from ootrr_triforce.held_framing import compensate_position
    held_position = compensate_position({"ItemPos": [0., .05, 0.]}, [0., .2, 0.])
    assert held_position == [0., .25, 0.]
    window = tk.Tk()
    window.withdraw()
    apply_theme(window)
    assert window.cget("background") == COLORS["bg"]
    assert ttk.Style(window).lookup("App.Primary.TButton", "background") == COLORS["gold"]
    ttk.Label(window, text="Runtime verification").pack()
    window.update_idletasks()
    from ootrr_triforce.settings import OPTION_SPECS, validate_options
    from ootrr_triforce.settings_window import SettingsWindow
    from ootrr_triforce.yaml_import import parse_yaml, render_imported_yaml
    import yaml
    sample = {"name": "ImportTest", "game": "Ocarina of Time Remake",
              "description": "Synthetic import verification",
              "Ocarina of Time Remake": {"shuffle_skulltulas": {"off": 20, "matched": 80},
                                         "death_link": False, "accessibility": "items"}}
    imported = parse_yaml(yaml.safe_dump(sample))
    revised = render_imported_yaml(imported, "ImportTest", dict(imported.values, death_link=True),
                                   changed_keys={"death_link"})
    expected = dict(sample)
    expected["Ocarina of Time Remake"] = dict(sample["Ocarina of Time Remake"], death_link=True)
    assert yaml.safe_load(revised) == expected
    old = dict(sample, **{"Ocarina of Time Remake": {"ootrr_settings": DEFAULT_SETTINGS}})
    migrated = parse_yaml(yaml.safe_dump(old))
    assert migrated.legacy_settings == DEFAULT_SETTINGS and not migrated.invalid_options
    migrated_text = render_imported_yaml(migrated, migrated.name, migrated.values)
    assert "ootrr_settings" not in yaml.safe_load(migrated_text)["Ocarina of Time Remake"]
    for language in ("en", "fr"):
        editor = SettingsWindow(window, language=language)
        assert len(editor.controls) == len(OPTION_SPECS)
        editor.search_var.set("skull")
        window.update_idletasks()
        assert "shuffle_skulltulas" in editor.visible_names
        assert editor.selected_values() == validate_options({})
        editor.close()
    window.destroy()
    temporary_root = Path(tempfile.gettempdir()).resolve()
    with tempfile.TemporaryDirectory(prefix="ootrr-app-check-", dir=temporary_root) as temporary:
        work = Path(temporary).resolve()
        assert work.is_relative_to(temporary_root)
        worlds = work / "custom_worlds"
        worlds.mkdir()
        previous = b"Previous synthetic APWorld"
        (worlds / "ootrr_remake.apworld").write_bytes(previous)
        installed = app_runtime.install_apworld(worlds, base=work / "local")
        assert hashlib.sha256(installed.read_bytes()).hexdigest() == manifest["payload"]["ootrr_remake.apworld"]
        backup, = (work / "local/backups/apworld").glob("*.apworld")
        assert backup.read_bytes() == previous
        assert app_runtime.discover_apworld_targets(base=work / "local")[0] == worlds.resolve()
        node = work / "local/tools" / ("node-v" + manifest["node_version"]) / "node.exe"
        assert hashlib.sha256(node.read_bytes()).hexdigest() == manifest["payload"]["runtime/node/node.exe"]
        assert node.with_name("LICENSE").read_bytes() == (at / "runtime/node/LICENSE").read_bytes()
        with ZipFile(installed) as world:
            assert {name.split("/")[0] for name in world.namelist()} == {"ootrr_remake"}
            legacy = json.loads(world.read("ootrr_remake/network_sources.json"))
            additions = json.loads(world.read("ootrr_remake/additional_sources.json"))
            assert legacy["schema"] == 1 and additions["schema"] == SCHEMA
            assert {"schema": SCHEMA, "sources": dict(legacy["sources"], **additions["sources"])} == native_catalog
            for name in ("engine.cjs", "engine.wasm"):
                (work / name).write_bytes(world.read("ootrr_remake/" + name))
        run = app_runtime.run_process([str(node), "--no-warnings", str(work / "engine.cjs"),
                                      str(work / "engine.wasm"), "settings"],
                                     input=json.dumps({"settings": DEFAULT_SETTINGS}).encode(),
                                     capture_output=True, check=True, timeout=30)
        assert json.loads(run.stdout)["settings_string"].startswith("OOTRR1-")
    result = dict(result="PASS", frozen=bool(getattr(sys, "frozen", False)),
                  version=manifest["version"], node=manifest["node_version"],
                  wasm_settings=True, zstd_round_trip=True, native_exports=True,
                  tkinter=True, translations=True, payload_hashes=True, poptracker_resources=True,
                  desktop_theme=True,
                  updater=True, windows_version_metadata=bool(getattr(sys, "frozen", False)),
                  hookshot_resources=True,
                  apworld_install=True, previous_apworld_preserved=True,
                  persistent_node_engine=True,
                  network_catalogue=True, native_sources=len(SOURCES),
                  shop_display_models=len(expected_models),
                  dungeon_item_messages=len(dungeon_messages),
                  yaml_editor_languages=["en", "fr"], yaml_editor_controls=len(OPTION_SPECS),
                  yaml_import=True, yaml_import_preserves_weights=True,
                  yaml_import_legacy_decoder=True,
                  game_started=False, server_connected=False)
    Path(destination).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


def main():
    parser = argparse.ArgumentParser(add_help=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--self-test", type=Path, help=argparse.SUPPRESS)
    mode.add_argument("--apply-update", type=Path, help=argparse.SUPPRESS)
    mode.add_argument("--finalize-update", type=Path, help=argparse.SUPPRESS)
    mode.add_argument("--complete-update", type=Path, help=argparse.SUPPRESS)
    mode.add_argument("--poptracker-bridge", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--tracker-base", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--tracker-port", type=int, default=65399, help=argparse.SUPPRESS)
    options = parser.parse_args()
    try:
        # A detached helper must not open Tk or initialize the old app's Node
        # and log files while it waits for the original executable to close.
        if options.apply_update:
            from ootrr_triforce.update_service import helper_main
            return helper_main(options.apply_update)
        if options.finalize_update:
            from ootrr_triforce.update_finalize import helper_main
            return helper_main(options.finalize_update)
        if options.poptracker_bridge:
            from ootrr_triforce.poptracker_bridge import main as bridge_main
            args = ['--port', str(options.tracker_port)]
            if options.tracker_base is not None:
                args.extend(('--base', str(options.tracker_base)))
            return bridge_main(args)
        from ootrr_triforce import app_runtime
        app_runtime.initialize()
        if options.self_test:
            return self_test(options.self_test)
        startup_notice = None
        if options.complete_update:
            try:
                from ootrr_triforce.update_service import complete_update
                startup_notice = complete_update(options.complete_update)
                if startup_notice.get("restart_scheduled"):
                    return 0
            except Exception:
                logging.exception("Update completion could not be recorded")
                startup_notice = dict(world_updated=False, error_code="update_completion_failed", completion_failed=True)
        from ootrr_triforce.app_window import main as open_window
        open_window(startup_notice=startup_notice)
        return 0
    except Exception as exc:
        if options.poptracker_bridge:
            logging.exception('PopTracker companion could not start')
            return 1
        if options.apply_update or options.finalize_update:
            # A helper can fail after the parent window has closed. Keep its
            # traceback in the same persistent log exposed by Help, without
            # initializing Tk, Node or the old extraction directory.
            try:
                import traceback
                from ootrr_triforce.app_runtime import log_path
                target = log_path()
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("a", encoding="utf-8") as output:
                    output.write("\nLauncher update helper failed:\n")
                    traceback.print_exception(type(exc), exc, exc.__traceback__, file=output)
            except Exception:
                pass
            return 1
        logging.exception("Application startup failed")
        if options.self_test:
            options.self_test.write_text(json.dumps(dict(result="FAIL", error_type=type(exc).__name__,
                                                         error=str(exc)), indent=2) + "\n", encoding="utf-8")
        elif sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,
                "Unable to open OOT Remake Archipelago. Download the application again from the project's GitHub releases.",
                "OOT Remake Archipelago", 16)
        return 1


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    raise SystemExit(main())
