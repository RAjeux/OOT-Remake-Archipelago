"""Verify shipping and frozen tracker launch without modifying a real profile."""
import json
from pathlib import Path
import sys
import tempfile
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'client'), str(ROOT/'tools')]
import app
import poptracker
import poptracker_payload
from ootrr_triforce import app_runtime, poptracker_bridge, poptracker_launcher


class PopTrackerApplicationTests(unittest.TestCase):
    def test_game_launch_only_resumes_previous_uat_users_and_never_opens_the_pack(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(poptracker_launcher, '_tools') as tools:
            base = Path(temporary)/'host'
            poptracker_launcher.resume_bridge(base)
            tools.assert_not_called()
            self.assertFalse(base.exists())
            (base/'poptracker').mkdir(parents=True)
            (base/'poptracker/bridge.log').touch()
            poptracker_launcher.resume_bridge(base)
            tools.return_value.start_bridge.assert_called_once_with(base=base)
            tools.return_value.main.assert_not_called()
            tools.return_value.install_pack.assert_not_called()

    def test_game_launch_reuses_existing_uat_or_leaves_another_host_intact(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)/'host'
            (base/'poptracker').mkdir(parents=True)
            (base/'poptracker/bridge.log').touch()
            ready = {'app':poptracker.APP, 'base_key':poptracker_bridge.base_key(base)}
            with patch.object(poptracker, 'health', return_value=ready), \
                    patch.object(poptracker, 'spawn_process') as spawn:
                poptracker_launcher.resume_bridge(base)
                ready['base_key'] = poptracker_bridge.base_key(base/'other')
                with self.assertLogs(poptracker_launcher.__name__, 'WARNING') as logs:
                    poptracker_launcher.resume_bridge(base)
                self.assertNotIn(str(base), str(logs.output))
                spawn.assert_not_called()

    def test_public_payload_contains_the_tools_and_all_portable_pack_files(self):
        files = poptracker_payload.tracker_files(ROOT)
        for name in poptracker_payload.TOOLS:
            self.assertEqual(files['tools/'+name], ROOT/'tools'/name)
        self.assertIn('tracker/poptracker/manifest.json', files)
        self.assertIn('moteur/ootrr-ap/data/tracker_targets.json', files)
        self.assertTrue(all(path.is_file() for path in files.values()))
        self.assertFalse(any(name.startswith(('build/', 'seed_examiner/', 'romfs/', 'saves/')) for name in files))
        self.assertTrue(poptracker_launcher.verify_resources())

    def test_frozen_native_maps_use_persistent_profile_cache_and_reuse_unchanged_build(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)/'separate profile'
            base.mkdir()
            romfs = Path(temporary)/'synthetic romfs'
            menu = romfs/'Game/MapMenuInfo/MapMenuInfo.game__ui__MapMenuInfo.bgyml'
            menu.parent.mkdir(parents=True)
            menu.write_bytes(b'only path presence is needed; extraction is replaced')
            (base/'outils.json').write_text(json.dumps({'romfs': str(romfs)}))
            def build(target, maps, icons):
                target.mkdir(parents=True)
                (target/'manifest.json').write_text('{}')
            with patch.object(sys, 'frozen', True, create=True), \
                 patch('poptracker_map_data.extract', return_value={'signature':'maps'}) as maps, \
                 patch('poptracker_item_icons.extract_item_icons', return_value={'signature':'icons', 'items':{}}) as icons, \
                 patch('build_poptracker.build', side_effect=build) as builder:
                target = poptracker.prepare_pack(base)
                self.assertEqual(target, base/'poptracker/generated/poptracker-native')
                self.assertEqual(maps.call_args.args[1], base/'poptracker/generated/private-map-cache')
                self.assertEqual(icons.call_args.args[1], base/'poptracker/generated/private-item-icon-cache')
                self.assertEqual(poptracker.prepare_pack(base), target)
                builder.assert_called_once()

    def test_frozen_companion_gets_its_own_extraction_and_the_selected_base(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)/'custom base'
            ready = {'app':poptracker.APP, 'base_key':poptracker_bridge.base_key(base)}
            with patch.object(sys, 'frozen', True, create=True), \
                 patch.object(poptracker, 'health', side_effect=[None, ready]), \
                 patch.object(poptracker, 'spawn_process', return_value=SimpleNamespace(poll=lambda:None)) as spawn:
                self.assertEqual(poptracker.start_bridge(base=base), ready)
            command = spawn.call_args.args[0]
            self.assertIn('--poptracker-bridge', command)
            self.assertEqual(command[command.index('--tracker-base')+1], str(base))
            self.assertEqual(spawn.call_args.kwargs['env']['PYINSTALLER_RESET_ENVIRONMENT'], '1')
            self.assertEqual(spawn.call_args.kwargs['cwd'], base/'poptracker')

    def test_snapshot_cli_keeps_its_explicit_profile_namespace(self):
        with patch.object(poptracker, 'bridge_main', return_value=0) as bridge:
            self.assertEqual(poptracker.main(['--snapshot','--base','private-base']), 0)
            self.assertEqual(bridge.call_args.args[0], ['--once','--base','private-base'])

    def _installed_pack(self, root):
        executable = root/'external-volume/poptracker.exe'
        executable.parent.mkdir()
        executable.write_bytes(b'not launched')
        target = executable.parent/'packs'/poptracker.UID
        source = root/'new-pack'
        for folder, version, contents in ((target,'0.2.0',b'old'), (source,'0.3.0',b'new')):
            (folder/'data').mkdir(parents=True)
            (folder/'manifest.json').write_text(json.dumps({'package_uid':poptracker.UID,'package_version':version}))
            (folder/'data/locations.json').write_bytes(contents)
        return executable, target, source

    def test_pack_update_never_renames_across_the_backup_volume(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executable, target, source = self._installed_pack(root)
            backups = root/'appdata/OOTRR-Archipelago/poptracker/backups'
            rename = Path.rename
            def same_volume_only(path, destination):
                if Path(destination).resolve().is_relative_to(backups.resolve()):
                    raise OSError(18, 'cross-device rename')
                return rename(path, destination)
            with patch.dict('os.environ', LOCALAPPDATA=str(root/'appdata')), \
                 patch('poptracker_migration.migrate_saves', return_value=[]), \
                 patch.object(Path, 'rename', same_volume_only):
                self.assertEqual(poptracker.install_pack(executable, source), target)
            self.assertEqual((target/'data/locations.json').read_bytes(), b'new')
            self.assertEqual([p.read_bytes() for p in backups.glob('*/data/locations.json')], [b'old'])
            self.assertFalse(list(target.parent.glob('.ootrr-*')))

    def test_failed_atomic_pack_switch_restores_the_original_and_retains_backup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executable, target, source = self._installed_pack(root)
            rename = Path.rename
            def fail_stage(path, destination):
                if path.name.startswith('.ootrr-stage-'):
                    raise OSError('simulated installation failure')
                return rename(path, destination)
            with patch.dict('os.environ', LOCALAPPDATA=str(root/'appdata')), \
                 patch('poptracker_migration.migrate_saves', return_value=[]), \
                 patch.object(Path, 'rename', fail_stage):
                with self.assertRaises(OSError):
                    poptracker.install_pack(executable, source)
            self.assertEqual((target/'data/locations.json').read_bytes(), b'old')
            self.assertFalse(list(target.parent.glob('.ootrr-*')))

    def test_incomplete_backup_prevents_pack_replacement(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executable, target, source = self._installed_pack(root)
            copytree = shutil.copytree
            def incomplete(old, new, *args, **kwargs):
                result = copytree(old, new, *args, **kwargs)
                if old == target:
                    (new/'data/locations.json').unlink()
                return result
            with patch.dict('os.environ', LOCALAPPDATA=str(root/'appdata')), \
                 patch('poptracker_migration.migrate_saves', return_value=[]), \
                 patch.object(shutil, 'copytree', incomplete):
                with self.assertRaises(RuntimeError):
                    poptracker.install_pack(executable, source)
            self.assertEqual((target/'data/locations.json').read_bytes(), b'old')
            self.assertFalse(list(target.parent.glob('.ootrr-*')))

    def test_an_existing_companion_for_another_base_is_never_reused(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)/'custom base'
            for existing in ({'app':poptracker.APP},
                             {'app':poptracker.APP, 'base_key':poptracker_bridge.base_key(base/'other')}):
                with self.subTest(existing=existing), patch.object(poptracker, 'health', return_value=existing), \
                     patch.object(poptracker, 'spawn_process') as spawn:
                    with self.assertRaises(RuntimeError):
                        poptracker.start_bridge(base=base)
                    spawn.assert_not_called()
                    self.assertFalse(base.exists())

    def test_companion_cli_starts_without_initializing_gui_or_update_helpers(self):
        with patch.object(sys, 'argv', ['launcher', '--poptracker-bridge', '--tracker-base', 'private-base', '--tracker-port', '65405']), \
             patch.object(poptracker_bridge, 'main', return_value=0) as bridge, \
             patch.object(app_runtime, 'initialize') as initialize:
            self.assertEqual(app.main(), 0)
            initialize.assert_not_called()
            self.assertEqual(bridge.call_args.args[0], ['--port','65405','--base','private-base'])


if __name__ == '__main__':
    unittest.main()
