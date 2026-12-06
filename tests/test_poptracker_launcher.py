"""Version migration preserves manual tracker progress and viewing preferences."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT/'tools'))
from poptracker_migration import migrate_saves, remap_state
from poptracker import preferred_variant


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.old, self.new = self.root/'old', self.root/'new'
        for pack, version, name in ((self.old, '0.2.0', 'Bow'), (self.new, '0.3.0', 'Arc')):
            (pack/'data').mkdir(parents=True)
            (pack/'scripts').mkdir()
            (pack/'manifest.json').write_text(json.dumps({'package_uid':'ootrr_remake_ap',
                'package_version':version,'variants':{'full':{},'compact':{}}}))
            (pack/'data/items.json').write_text(json.dumps([
                {'type':'toggle','name':name,'codes':'ootrr_item_1'},
                {'type':'progressive','name':'Force','stages':[{'codes':'ootrr_item_2'}]},
            ]))
            caption = 'Enfant uniquement' if pack == self.old else 'Checks enfant uniquement'
            (pack/'scripts/controls.lua').write_text('{key = "child", name = "'+caption+'"}',encoding='utf-8')
        self.value = {'pack':{'uid':'ootrr_remake_ap','version':'0.2.0','variant':'full','path':'old'},
            'extra':{'window':{'width':1000}},'ui_hints':[['ActivateTab','Hyrule']],
            'tracker':{'format_version':1,'json_item_ids':{'1':'toggle:Bow','2':'progressive:Force'},
                'json_items':{'1':{'state':[1,0]},'2':{'state':[1,2]}},
                'lua_item_ids':{'9':'custom:Enfant uniquement@6dde1db'},
                'lua_items':{'9':{'age':'child','follow':False,'show_purchases':False}},
                'sections':{'Forêt Kokiri/Coffres/KF Midos Top Left Chest':{'cleared':True}}}}

    def test_remaps_display_derived_ids_by_ap_codes_without_moving_numeric_state(self):
        original = copy.deepcopy(self.value)
        result = remap_state(self.value,self.old,self.new,'compact',self.old)
        self.assertEqual(self.value, original)
        self.assertEqual(result['pack']['version'],'0.3.0')
        self.assertEqual(result['pack']['variant'],'compact')
        self.assertEqual(result['tracker']['json_item_ids']['1'],'toggle:Arc')
        self.assertEqual(result['tracker']['lua_item_ids']['9'],'custom:Checks enfant uniquement@6dde1db')
        for field in ('json_items','lua_items','sections'):
            self.assertEqual(result['tracker'][field],original['tracker'][field])
        self.assertEqual(result['ui_hints'],original['ui_hints'])

    def test_copies_full_state_for_both_variants_and_preserves_every_original_byte(self):
        config = self.root/'config'
        source = config/'saves/ootrr_remake_ap/0.2.0/full/autosave.json'
        source.parent.mkdir(parents=True)
        raw = json.dumps(self.value,ensure_ascii=False).encode()
        source.write_bytes(raw)
        files = migrate_saves(self.root/'poptracker.exe',self.old,self.new,config_home=config)
        self.assertEqual(len(files),2)
        self.assertEqual(source.read_bytes(),raw)
        for path in files:
            saved = json.loads(Path(path).read_bytes())
            self.assertEqual(saved['tracker']['json_items'],self.value['tracker']['json_items'])
        self.assertEqual(migrate_saves(self.root/'poptracker.exe',self.old,self.new,config_home=config),[])

    def test_never_overwrites_current_user_state_or_migrates_another_pack(self):
        config = self.root/'config'
        source = config/'saves/ootrr_remake_ap/0.2.0/full/autosave.json'
        source.parent.mkdir(parents=True)
        source.write_text(json.dumps(self.value))
        target = config/'saves/ootrr_remake_ap/0.3.0/full/autosave.json'
        target.parent.mkdir(parents=True)
        target.write_bytes(b'CURRENT USER STATE')
        files = migrate_saves(self.root/'poptracker.exe',self.old,self.new,config_home=config)
        self.assertEqual(len(files),1)
        self.assertEqual(target.read_bytes(),b'CURRENT USER STATE')
        bad = copy.deepcopy(self.value);bad['pack']['uid']='another_game'
        with self.assertRaises(ValueError):
            remap_state(bad,self.old,self.new,'full',self.old)

    def test_incompatible_item_type_is_not_restored_into_a_different_object(self):
        data=json.loads((self.new/'data/items.json').read_text())
        data[0]['type']='consumable'
        (self.new/'data/items.json').write_text(json.dumps(data))
        result=remap_state(self.value,self.old,self.new,'full',self.old)
        self.assertEqual(result['tracker']['json_item_ids']['1'],'toggle:Bow')

    def test_auto_layout_uses_the_previous_trackers_monitor_not_just_the_primary_screen(self):
        config = self.root/'config'
        save = config/'saves/ootrr_remake_ap/0.3.0/full/autosave.json'
        save.parent.mkdir(parents=True)
        value = copy.deepcopy(self.value)
        value['extra']['window'] = {'pos':[1920,-1048], 'size':[1200,820]}
        save.write_text(json.dumps(value))
        heights = lambda point:720 if point is not None else 1080
        self.assertEqual(preferred_variant(self.root/'poptracker.exe',config_home=config,monitor_reader=heights),'compact')
        self.assertEqual(preferred_variant(self.root/'poptracker.exe','full',config_home=config,monitor_reader=heights),'full')
        self.assertEqual(preferred_variant(self.root/'poptracker.exe','compact',config_home=config,monitor_reader=heights),'compact')

    def test_auto_layout_respects_small_saved_windows_and_a_large_screen_default(self):
        config = self.root/'config'
        self.assertEqual(preferred_variant(self.root/'poptracker.exe',config_home=config,monitor_reader=lambda p:1080),'full')
        save = config/'saves/ootrr_remake_ap/0.3.0/full/autosave.json'
        save.parent.mkdir(parents=True)
        value = copy.deepcopy(self.value)
        value['extra']['window'] = {'pos':[10,10], 'size':[800,690]}
        save.write_text(json.dumps(value))
        self.assertEqual(preferred_variant(self.root/'poptracker.exe',config_home=config,monitor_reader=lambda p:1080),'compact')


if __name__ == '__main__':
    unittest.main()
