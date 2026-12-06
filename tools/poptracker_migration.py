"""Copy tracker autosaves across pack versions using unchanged AP item codes.

PopTracker 0.36.0 restores objects by display-derived stable IDs. Numeric IDs
are deliberately retained as serialization keys, never used to guess an object.
Only this pack's tracker state is copied; native game saves are not involved.
"""
import copy
import json
import os
from pathlib import Path
import re

UID = 'ootrr_remake_ap'


def item_identifiers(pack):
    result, seen = {}, {}
    for row in json.loads((pack/'data/items.json').read_text(encoding='utf-8')):
        codes = set(str(row.get('codes', '')).split(',')) - {''}
        for stage in row.get('stages', []):
            codes.update(set(str(stage.get('codes', '')).split(',')) - {''})
        base = row['type'] + ':' + row['name']
        seen[base] = seen.get(base, 0) + 1
        stable = base + (f'#{seen[base]}' if seen[base] > 1 else '')
        result[frozenset(codes)] = (row['type'], stable)
    return result


def control_names(pack):
    script = (pack/'scripts/controls.lua').read_text(encoding='utf-8')
    return dict(re.findall(r'\{key\s*=\s*"([a-z_]+)",\s*name\s*=\s*"([^"\n]+)"', script))


def remap_state(value, old_pack, new_pack, variant, installed_path):
    old_meta = json.loads((old_pack/'manifest.json').read_text(encoding='utf-8'))
    new_meta = json.loads((new_pack/'manifest.json').read_text(encoding='utf-8'))
    if not isinstance(value, dict) or not isinstance(value.get('pack'), dict) or not isinstance(value.get('tracker'), dict):
        raise ValueError('Malformed tracker state')
    if (value.get('pack', {}).get('uid') != UID or old_meta.get('package_uid') != UID
            or new_meta.get('package_uid') != UID or value['pack'].get('version') != old_meta['package_version']):
        raise ValueError('Tracker state belongs to another pack or version')
    before, after = item_identifiers(old_pack), item_identifiers(new_pack)
    rename = {old[1]: after[codes][1] for codes, old in before.items()
              if codes and codes in after and old[0] == after[codes][0]}
    old_controls, new_controls = control_names(old_pack), control_names(new_pack)
    control_rename = {name: new_controls[key] for key, name in old_controls.items() if key in new_controls}
    result = copy.deepcopy(value)
    result['pack'].update(version=new_meta['package_version'], variant=variant, path=str(installed_path))
    tracker = result['tracker']
    for number, stable in tracker.get('json_item_ids', {}).items():
        tracker['json_item_ids'][number] = rename.get(stable, stable)
    for number, stable in tracker.get('lua_item_ids', {}).items():
        if not isinstance(stable, str) or not stable.startswith('custom:') or '@' not in stable:
            continue
        name, suffix = stable[7:].rsplit('@', 1)
        if name in control_rename:
            tracker['lua_item_ids'][number] = 'custom:' + control_rename[name] + '@' + suffix
    # This release keeps all canonical section paths unchanged. Do not remap
    # group-marker numbers or invent a correspondence for unknown sections.
    return result


def migrate_saves(executable, old_pack, new_pack, *, config_home=None):
    executable, old_pack, new_pack = map(Path, (executable, old_pack, new_pack))
    before = json.loads((old_pack/'manifest.json').read_text(encoding='utf-8'))
    after = json.loads((new_pack/'manifest.json').read_text(encoding='utf-8'))
    if before.get('package_uid') != UID or after.get('package_uid') != UID:
        return []
    if before['package_version'] == after['package_version']:
        return []
    if config_home is None:
        config_home = (executable.parent/'portable-config/PopTracker' if (executable.parent/'portable.txt').exists()
                       else Path(os.environ.get('APPDATA', Path.home()))/'PopTracker')
    home = Path(config_home)/'saves'/UID
    migrated = []
    for variant in after['variants']:
        original = home/before['package_version']/variant
        if not original.is_dir():
            original = home/before['package_version']/'full'
        for source in sorted(original.glob('*.json')):
            target = home/after['package_version']/variant/source.name
            if target.exists():
                continue
            try:
                value = remap_state(json.loads(source.read_text(encoding='utf-8')), old_pack, new_pack, variant, old_pack)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            # Exclusive create preserves existing user choices, including races.
            try:
                with target.open('x', encoding='utf-8') as stream:
                    json.dump(value, stream, ensure_ascii=False, indent=2)
                    stream.write('\n')
            except FileExistsError:
                continue
            migrated.append(str(target))
    return migrated
