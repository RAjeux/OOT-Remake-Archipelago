"""Public tracker resources shared by source, standalone and developer builds."""
from pathlib import Path

TOOLS = ('poptracker.py', 'build_poptracker.py', 'poptracker_ui.py', 'poptracker_maps.py',
         'poptracker_map_data.py', 'poptracker_item_icons.py', 'poptracker_migration.py')


def tracker_files(root):
    root = Path(root)
    pack = root / 'tracker/poptracker'
    if not pack.is_dir():
        return {}
    files = {'tracker/poptracker/' + path.relative_to(pack).as_posix(): path
             for path in pack.rglob('*') if path.is_file() and '__pycache__' not in path.parts}
    files.update({'tools/' + name: root / 'tools' / name for name in TOOLS})
    # These are reviewed source identifiers and code, never extracted game data.
    for name in ('moteur/ootrr-ap/data/locations.json', 'moteur/ootrr-ap/data/tracker_targets.json',
                 'client/ootrr_triforce/catalog.py', 'client/ootrr_triforce/network_sources.json',
                 'client/ootrr_triforce/additional_sources.json'):
        files[name] = root / name
    return files
