"""Install and launch the OoT Remake pack with its read-only local companion."""
import argparse
import ctypes
from datetime import datetime
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
from ootrr_triforce.poptracker_bridge import APP, PORT, base_key, main as bridge_main
from ootrr_triforce.app_runtime import spawn_process

UID = "ootrr_remake_ap"
PACK = ROOT / "tracker/poptracker"


def find_poptracker(explicit=None):
    if explicit:
        candidate = Path(explicit).expanduser().resolve()
        if candidate.is_dir():
            candidate = candidate / "poptracker.exe"
        if not candidate.is_file():
            raise RuntimeError("PopTracker introuvable à cet emplacement.")
        return candidate
    found = sorted((Path.home() / "Downloads").glob("poptracker*/poptracker/poptracker.exe"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    found += [Path.home()/"PopTracker/poptracker.exe", Path.home()/"Downloads/poptracker/poptracker.exe"]
    for candidate in found:
        if candidate.is_file():
            return candidate.resolve()
    raise RuntimeError("PopTracker introuvable. Utilise --poptracker avec le chemin de son exécutable.")


def monitor_height(point=None):
    if os.name != 'nt':
        return None
    from ctypes import wintypes
    user = ctypes.WinDLL('user32')
    if point is None:
        return user.GetSystemMetrics(1)
    class MonitorInfo(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('monitor', wintypes.RECT),
                    ('work', wintypes.RECT), ('flags', wintypes.DWORD)]
    user.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user.MonitorFromPoint.restype = wintypes.HANDLE
    user.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
    handle = user.MonitorFromPoint(wintypes.POINT(*point), 2)
    info = MonitorInfo()
    info.size = ctypes.sizeof(info)
    if handle and user.GetMonitorInfoW(handle, ctypes.byref(info)):
        return info.work.bottom - info.work.top
    return None


def preferred_variant(executable, requested='auto', *, config_home=None, monitor_reader=monitor_height):
    if requested in ('full', 'compact'):
        return requested
    if requested != 'auto':
        raise ValueError('Unknown tracker variant')
    if config_home is None:
        config_home = (executable.parent/'portable-config/PopTracker' if (executable.parent/'portable.txt').exists()
                       else Path(os.environ.get('APPDATA', Path.home()))/'PopTracker')
    candidates = list((Path(config_home)/'saves'/UID).glob('*/*/autosave.json'))
    for path in sorted(candidates, key=lambda p:p.stat().st_mtime_ns, reverse=True):
        try:
            value = json.loads(path.read_text(encoding='utf-8'))
            if value.get('pack', {}).get('uid') != UID:
                continue
            window = value.get('extra', {}).get('window', {})
            point, size = window.get('pos'), window.get('size')
            valid = lambda v: isinstance(v, list) and len(v) == 2 and all(type(n) is int for n in v)
            height = monitor_reader(point) if valid(point) else None
            if height is not None and height < 800:
                return 'compact'
            if valid(size) and size[1] < 740:
                return 'compact'
            if height is not None:
                return 'full'
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    height = monitor_reader(None)
    return 'compact' if height is not None and height < 800 else 'full'


def health(port=PORT):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        connection.request("GET", "/health")
        reply = connection.getresponse()
        if reply.status != 200:
            return None
        data = json.loads(reply.read(8192))
        return data if data.get("app") == APP else None
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        connection.close()


def prepare_pack(base=None):
    """Rebuild private maps and inventory icons from this PC's game files."""
    base = Path(base) if base is not None else Path(os.environ.get("LOCALAPPDATA", Path.home())) / "OOTRR-Archipelago"
    workspace = base/'poptracker/generated' if getattr(sys, 'frozen', False) else ROOT/'build'
    try:
        settings = json.loads((base / 'outils.json').read_text(encoding='utf-8'))
        game = Path(settings.get('romfs', ''))
    except (OSError, ValueError, TypeError):
        return PACK
    if not (game/'Game/MapMenuInfo/MapMenuInfo.game__ui__MapMenuInfo.bgyml').is_file():
        return PACK
    from poptracker_map_data import extract
    from poptracker_item_icons import extract_item_icons
    from build_poptracker import build
    native = extract(game, workspace/'private-map-cache')
    icons = extract_item_icons(game, workspace/'private-item-icon-cache')
    target = workspace/'poptracker-native'
    stamp = workspace/'poptracker-native-build.json'
    digest = hashlib.sha256()
    for path in sorted(PACK.rglob('*')):
        if path.is_file():
            digest.update(path.relative_to(PACK).as_posix().encode())
            digest.update(path.read_bytes())
    for name in ('build_poptracker.py','poptracker_ui.py','poptracker_maps.py','poptracker_map_data.py','poptracker_item_icons.py'):
        digest.update((ROOT/'tools'/name).read_bytes())
    digest.update(native['signature'].encode())
    digest.update(icons['signature'].encode())
    # A repaired decoder/dependency can turn a previous fallback into native
    # artwork without changing the source files' signature.
    digest.update(json.dumps(icons['items'], sort_keys=True).encode())
    fingerprint = digest.hexdigest()
    try:
        if json.loads(stamp.read_text(encoding='utf-8')).get('fingerprint') == fingerprint and (target/'manifest.json').is_file():
            return target
    except (OSError, ValueError):
        pass
    build(target, native, icons)
    stamp.write_text(json.dumps({'fingerprint':fingerprint}), encoding='utf-8')
    return target


def install_pack(executable, source=PACK):
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("package_uid") != UID or not (source / "data/locations.json").is_file():
        raise RuntimeError("Pack incomplet : exécute tools/build_poptracker.py.")
    parent = executable.parent / "packs"
    parent.mkdir(exist_ok=True)
    target = parent / UID
    if not target.resolve().is_relative_to(parent.resolve()):
        raise RuntimeError("Destination de pack invalide.")
    backup = None
    previous = None
    if target.is_dir():
        expected = {p.relative_to(source).as_posix():p for p in source.rglob('*') if p.is_file()}
        actual = {p.relative_to(target).as_posix():p for p in target.rglob('*') if p.is_file()}
        if expected.keys() == actual.keys() and all(actual[name].read_bytes() == path.read_bytes() for name,path in expected.items()):
            return target
    stage = parent / (".ootrr-stage-" + uuid.uuid4().hex[:12])
    if not stage.resolve().is_relative_to(parent.resolve()):
        raise RuntimeError("Destination temporaire invalide.")
    shutil.copytree(source, stage)
    try:
        if target.exists():
            old = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
            if old.get("package_uid") != UID:
                raise RuntimeError("Un autre pack utilise déjà cette destination.")
            from poptracker_migration import migrate_saves
            migrate_saves(executable, target, source)
            backup_base = (Path(os.environ.get("LOCALAPPDATA", Path.home())) / "OOTRR-Archipelago/poptracker/backups").resolve()
            backup = (backup_base / datetime.now().strftime("%Y%m%d-%H%M%S-%f")).resolve()
            if not backup.is_relative_to(backup_base):
                raise RuntimeError("Destination de sauvegarde du pack invalide.")
            backup.parent.mkdir(parents=True, exist_ok=True)
            # Backups may be on C: while PopTracker is installed on D:. Copy
            # and verify first; the atomic switch/rollback stays beside packs.
            shutil.copytree(target, backup)
            originals = {p.relative_to(target).as_posix():p for p in target.rglob('*') if p.is_file()}
            copied = {p.relative_to(backup).as_posix():p for p in backup.rglob('*') if p.is_file()}
            if originals.keys() != copied.keys() or any(originals[name].read_bytes() != copied[name].read_bytes() for name in originals):
                raise RuntimeError("La sauvegarde du pack est incomplete. Le pack installe est conserve.")
            previous = parent / ('.ootrr-previous-' + uuid.uuid4().hex[:12])
            if not previous.resolve().is_relative_to(parent.resolve()):
                raise RuntimeError("Destination de restauration invalide.")
            target.rename(previous)
        stage.rename(target)
    except BaseException:
        if previous is not None and previous.exists() and not target.exists():
            previous.rename(target)
        raise
    finally:
        if previous is not None and previous.exists() and target.exists() and previous.resolve().is_relative_to(parent.resolve()):
            shutil.rmtree(previous)
        if stage.exists() and stage.resolve().is_relative_to(parent.resolve()):
            shutil.rmtree(stage)
    return target


def start_bridge(port=PORT, base=None):
    existing = health(port)
    if existing:
        if existing.get('base_key') != base_key(base):
            raise RuntimeError("Ferme l'ancienne liaison PopTracker avant d'ouvrir un autre profil.")
        return existing
    base = Path(base) if base is not None else Path(os.environ.get("LOCALAPPDATA", Path.home())) / "OOTRR-Archipelago"
    folder = base / 'poptracker'
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / "bridge.log"
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    with log.open("a", encoding="utf-8") as output:
        command = ([sys.executable, '--poptracker-bridge', '--tracker-base', str(base), '--tracker-port', str(port)]
                   if getattr(sys, 'frozen', False) else
                   [sys.executable, str(Path(__file__)), '--bridge', '--base', str(base), '--port', str(port)])
        environment = dict(os.environ)
        if getattr(sys, 'frozen', False):
            environment['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
        process = spawn_process(command, env=environment,
                                   cwd=folder, stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                                   creationflags=flags)
    for _ in range(60):
        state = health(port)
        if state:
            if state.get('base_key') != base_key(base):
                raise RuntimeError("Une autre liaison PopTracker utilise deja ce port.")
            return state
        if process.poll() is not None:
            raise RuntimeError("La liaison locale n’a pas pu démarrer. Vérifie que le port UAT 65399 est libre.")
        time.sleep(0.1)
    raise RuntimeError("La liaison locale met trop de temps à démarrer.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--poptracker", type=Path)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--install-only", action="store_true")
    parser.add_argument("--launch", action="store_true")
    parser.add_argument("--variant", choices=("auto", "full", "compact"), default="auto")
    parser.add_argument("--bridge", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--snapshot", action="store_true")
    args = parser.parse_args(argv)
    if args.bridge:
        return bridge_main(["--port", str(args.port), *(['--base', str(args.base)] if args.base else [])])
    if args.snapshot:
        return bridge_main(["--once", *(['--base', str(args.base)] if args.base else [])])
    if args.port != PORT:
        raise RuntimeError("Le lancement automatique utilise le port UAT standard 65399.")
    executable = find_poptracker(args.poptracker)
    target = install_pack(executable, prepare_pack(args.base))
    if args.install_only:
        print(target)
        return 0
    start_bridge(args.port, args.base)
    variant = preferred_variant(executable, args.variant)
    spawn_process([str(executable), "--no-console", "--pack-variant", variant, str(target)],
                     cwd=executable.parent, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        message = str(error)
        if os.name == "nt" and Path(sys.executable).stem.lower().startswith("pythonw"):
            ctypes.windll.user32.MessageBoxW(None, message, "OoT Remake · PopTracker", 0x10)
        else:
            print(message, file=sys.stderr)
        raise SystemExit(1)
