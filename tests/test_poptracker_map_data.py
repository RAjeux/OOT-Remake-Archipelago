"""Synthetic geometry checks; no game, save, profile or network access."""
from pathlib import Path
from collections import defaultdict
import importlib.util
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

spec = importlib.util.spec_from_file_location('ootrr_map_geometry',
    Path(__file__).resolve().parents[1] / 'tools/poptracker_map_data.py')
maps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(maps)
sys.path.insert(0, str(maps.ROOT / 'client'))

spec = importlib.util.spec_from_file_location('ootrr_map_renderer',
    Path(__file__).resolve().parents[1] / 'tools/poptracker_maps.py')
renderer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renderer)

TRAIL_RUPEES = ('DMT Rock Red Rupee', *(f'Death Mountain Remake Rupee {n}' for n in range(1, 6)))
FIELD_RUPEES = tuple(f'Lake Hylia Remake Rupee {n}' for n in range(1, 4))
RANCH_POTS = ('LLR Rain Shed Pot 2', 'LLR Rain Shed Pot 1', 'LLR Rain Shed Pot 3', 'LLR Front Pot 4')


class GeographicMapTests(unittest.TestCase):
    def test_camera_projection_retains_native_aspect(self):
        cap = {"x": -5, "z": -12, "h": 300}
        self.assertEqual(maps._uv(cap, (-5, 999, -12)), (0.5, 0.5))
        u, v = maps._uv(cap, (145, 0, 96))
        self.assertAlmostEqual(u, 1)
        self.assertAlmostEqual(v, 1)
        u, v = maps._uv(cap, (-155, 0, -120))
        self.assertAlmostEqual(u, 0)
        self.assertAlmostEqual(v, 0)

    def test_floors_handle_basements_height_tolerance_and_rooms(self):
        floors = {"min": -2, "ys": [45, 73, 93.5, 106.5, 118]}
        self.assertEqual(maps.floor_index(floors, 100), 2)
        self.assertEqual(maps.floor_index(floors, 106.1), 3)
        self.assertEqual(maps.floor_index(floors, 200, [-2]), 0)
        self.assertEqual(maps.floor_index(floors, 95, [-1, 1]), 1)
        self.assertEqual(maps.floor_index(floors, 200, [-1, 1]), 3)
        self.assertEqual(maps.floor_label(floors, 0), "B2")
        self.assertEqual(maps.floor_label(floors, 2), "1F")
        self.assertIsNone(maps.floor_index(None, 100))

    def test_variant_file_names_preserve_gameplay_age(self):
        self.assertEqual(maps._map_id("Banc/KakarikoVillage/KakarikoVillage_Adult_Alternative_Static.bcett.byml.zs"),
                         "KakarikoVillage_Adult")
        self.assertEqual(maps._age("KakarikoVillage_Adult"), "adult")
        self.assertEqual(maps._age("KakarikoVillage_Child"), "child")
        self.assertIsNone(maps._age("WaterTemple"))

    def test_exact_native_room_corrects_elevated_rewards_without_guessing_aliases(self):
        variant = {'file': 'Banc/TestTemple/TestTemple_Static.bcett.byml.zs', 'actor': '123'}
        target = {'id': 'chest:123', 'scene': 'TestTemple', 'kind': 'chest', 'room': 4, 'grade': 'CONFIRMED'}
        self.assertEqual(maps._variant_room(variant, [target]), 4)
        self.assertEqual(maps._target_anchor(target), '123')
        self.assertEqual(maps._target_anchor(dict(target, anchor='456')), '456')
        floors = {'min': -2, 'ys': [0, 10, 20]}
        self.assertEqual(maps.floor_index(floors, 14), 1)
        self.assertEqual(maps.floor_index(floors, 14, [-2]), 0)
        for change in ({'grade': 'GUESS'}, {'scene': 'OtherTemple'}, {'id': 'chest:456'}):
            self.assertIsNone(maps._variant_room(variant, [dict(target, **change)]))
        self.assertIsNone(maps._variant_room(variant, [target, dict(target, room=5)]))
        self.assertIsNone(maps._target_anchor({'kind': 'gift', 'id': 'gift:npc'}))

    def test_native_texture_unswizzle_addresses_are_unique(self):
        for width, height, gobs in [(1, 1, 1), (5, 9, 1), (27, 27, 4), (400, 288, 16)]:
            addresses = [maps._gob_addr(x, y, width, gobs)
                         for y in range(height) for x in range(width)]
            self.assertEqual(len(addresses), len(set(addresses)))
            self.assertTrue(all(p % 16 == 0 for p in addresses))
            allocation = ((height + 8 * gobs - 1) // (8 * gobs)
                          * 512 * gobs * ((width + 3) // 4))
            self.assertLessEqual(max(addresses) + 16, allocation)

    def test_surface_entrances_use_the_matching_age_and_distinct_graves_and_grottos(self):
        names = ('Graveyard Shield Grave Chest', 'Graveyard Heart Piece Grave Chest', 'ZR Open Grotto Chest')
        cow_grotto = ('HF Cow Grotto Cow', 'HF Cow Grotto Pot 2', 'LLR Talons House Pot 1')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = root/'game'
            docs = {maps.CAPTURE: {'MapCaptureParamArray': []}, maps.MENU: {'MapMenuParamArray': []},
                    maps.PARAM: {}}
            sources = json.loads(maps.SOURCE.read_bytes())['sources']
            expected = {}
            for age in ('Child', 'Adult'):
                pots = tuple(f'Zora River {age} Remake Pot {n}' for n in range(1, 5))
                groups = [(name,) for name in names] + [pots, cow_grotto, TRAIL_RUPEES, FIELD_RUPEES]
                pool = tuple(f'Lon Lon Ranch {age} Remake Crate {n}'
                             for n in range(1, 4 if age == 'Child' else 3))
                groups.append(pool)
                if age == 'Child':
                    groups.append(RANCH_POTS)
                for i, group in enumerate(groups):
                    pos = [i * 3, 100, int(age == 'Adult')]
                    for name in group:
                        variant, = (v for v in sources[name]['variants'] if '_' + age in v['file'])
                        file = variant['file']
                        docs.setdefault(file, {'Actors': []})['Actors'].append(
                            {'Hash': int(variant['actor']), 'Gyaml': 'Reward', 'Translate': [0, 80, 0]})
                        expected[name, age.lower()] = pos
                    static = file.replace('_Dynamic.bcett', '_Static.bcett')
                    if group == TRAIL_RUPEES:
                        anchor = '6854357539893764747' if age == 'Child' else '16532786447176481332'
                    elif group == FIELD_RUPEES:
                        anchor = '7887082139448367154' if age == 'Child' else '15815128506208790747'
                    elif group == RANCH_POTS:
                        anchor = '10956081412177794257'
                    elif group == pool:
                        anchor = '4214786986057507022' if age == 'Child' else '5725189644076114201'
                    else:
                        anchor = maps.SURFACE_ENTRANCES[group[0]][maps._map_id(static)]
                    docs.setdefault(static, {'Actors': []})['Actors'].append(
                        {'Hash': int(anchor), 'Gyaml': 'DestinationAnchor',
                         'Name': 'HidingHole_FieldEntranceGo', 'Translate': pos})
            for file in docs:
                path = game/file
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            with patch.object(maps, '_codec', return_value=object()), \
                    patch.object(maps, '_read', side_effect=lambda game, codec, path: docs[path]):
                pins = maps.extract(game, root/'cache', native_art=False)['locations']
            for (name, age), pos in expected.items():
                pin, = (p for p in pins[name] if p['age'] == age)
                self.assertEqual(pin['provenance'], 'grotto_entrance')
                self.assertEqual(pin['pos'], pos)

    def test_field_grass_overlapping_inset_cameras_stays_on_the_field(self):
        examples = {
            'HF Child Grass 19': ('HyruleField_Child', 44.53, 142.72),
            'HF Child Grass 20': ('HyruleField_Child', 44.64, 144.40),
            'HF Adult Grass 10': ('HyruleField_Adult', -151.96, 330.33),
            'HF Adult Grass 12': ('HyruleField_Adult', 3.90, 358.56),
            'HF Child Grass 2': ('LakeHylia_Child', -232.54, 577.06),
            'LLR Rain Shed Pot 1': ('LonLonRanch_Child', -47.50, 306.11),
        }
        captures, menu = [], []
        for area, x, z, height in (('HyruleField', -23, 197, 736), ('LonLonRanch', -86, 239, 276),
                                   ('LakeHylia', -200, 490, 422)):
            captures.append({'CameraPos': {'X': x, 'Z': z}, 'Height': height})
            menu.append({'LocationName': area, 'BancName': [area + '_Child', area + '_Adult']})
        docs = {maps.CAPTURE: {'MapCaptureParamArray': captures},
                maps.MENU: {'MapMenuParamArray': menu}, maps.PARAM: {}}
        sources = json.loads(maps.SOURCE.read_bytes())['sources']
        for name, (_, x, z) in examples.items():
            variant, = sources[name]['variants']
            docs.setdefault(variant['file'], {'Actors': []})['Actors'].append(
                {'Hash': int(variant['actor']), 'Gyaml': 'Plant', 'Translate': [x, 150, z]})
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in docs:
                path = root/'game'/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            with patch.object(maps, '_codec', return_value=object()), \
                    patch.object(maps, '_read', side_effect=lambda game, codec, path: docs[path]):
                native = maps.extract(root/'game', root/'cache', native_art=False)
            for name, (area, _, _) in examples.items():
                pin, = native['locations'][name]
                self.assertEqual(pin['map'], area, name)
                self.assertFalse(pin['tray'], name)
            tree = ['HF Child Grass 19', 'HF Child Grass 20']
            grouped = {'field': {'Test': [(n, i, {}, 'grass') for i, n in enumerate(tree)]}, 'ranch': {}}
            regions = [('field', 'Plaine', 'Field', 'Test'), ('ranch', 'Ranch', 'Ranch', 'Test')]
            with patch.object(renderer, 'overview', return_value={}):
                _, _, nodes, _, _ = renderer.render_maps(root, grouped, regions, native)
            self.assertFalse(nodes['ranch'])
            marker, = nodes['field']
            pin, = marker['map_locations']
            self.assertEqual((pin['map'], pin['x'], pin['y']), ('field__1_0', 672, 391))
            self.assertIn('arbre isolé', marker['name'])
            self.assertEqual([s['ref'] for s in marker['sections']], ['Plaine/Test/' + n for n in tree])
            self.assertIn('nord', marker['sections'][0]['name'])
            self.assertIn('sud', marker['sections'][1]['name'])

    def test_deku_slingshot_pit_grass_uses_its_room_map_without_moving_lobby_grass(self):
        scene = 'InsideTheDekuTree'
        floors = [45, 73, 93.5, 106.5, 118]
        pit, lobby = (6, 10, 11), (16, 17, 18)
        sources = json.loads(maps.SOURCE.read_bytes())['sources']
        docs = {
            maps.CAPTURE: {'MapCaptureParamArray': [{'CameraPos': {'X': 0, 'Z': 0}, 'Height': 125}]},
            maps.MENU: {'MapMenuParamArray': [{'LocationName': scene, 'BancName': [scene]}]},
            maps.PARAM: {scene: {'MinFloor': -2, 'Floor': [{'TransY': y} for y in floors],
                                'Room': [{'Floor': [0, 1, 2]}, {'Floor': [1]}, {'Floor': [1]}]}},
        }
        for i in pit + lobby:
            variant, = sources[f'Deku Tree Grass {i}']['variants']
            y = 104.9 if i in pit else 100.0
            docs.setdefault(variant['file'], {'Actors': []})['Actors'].append(
                {'Hash': int(variant['actor']), 'Gyaml': 'Grass', 'Translate': [i, y, 0]})
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = root/'game'
            for name in docs:
                path = game/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            with patch.object(maps, '_codec', return_value=object()), \
                    patch.object(maps, '_read', side_effect=lambda _game, _codec, path: docs[path]):
                pins = maps.extract(game, root/'cache', native_art=False)['locations']
        for i in pit + lobby:
            pin, = pins[f'Deku Tree Grass {i}']
            self.assertEqual((pin['map'], pin['floor'], pin['provenance']),
                             (scene, 3 if i in pit else 2, 'variant'))

    def test_scanner_uses_confirmed_room_and_keeps_game_files_read_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game, cache = root/'game', root/'cache'
            banc = 'Banc/TestTemple/TestTemple_Static.bcett.byml.zs'
            documents = {
                maps.CAPTURE: {'MapCaptureParamArray': [{'CameraPos': {'X': 0, 'Z': 0}, 'Height': 100}]},
                maps.MENU: {'MapMenuParamArray': [{'LocationName': 'TestTemple', 'BancName': ['TestTemple']}]},
                maps.PARAM: {'TestTemple': {'MinFloor': -1, 'Floor': [{'TransY': 0}, {'TransY': 10}],
                                             'Room': [{'Floor': [-1]}]}},
                banc: {'Actors': [{'Hash': 101, 'Gyaml': 'TestChest', 'Translate': [0, 14, 0]}]}}
            for name in documents:
                path = game/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'synthetic resource')
            source, targets = root/'sources.json', root/'targets.json'
            source.write_text(json.dumps({'sources': {'Room Reward': {'variants': [{'file': banc, 'actor': '101'}]}}}), encoding='utf-8')
            target = {'id': 'chest:101', 'ootr': 'Room Reward', 'scene': 'TestTemple',
                      'kind': 'chest', 'room': 0, 'grade': 'CONFIRMED'}
            targets.write_text(json.dumps({'targets': [target]}), encoding='utf-8')
            before = {p.relative_to(game): p.read_bytes() for p in game.rglob('*') if p.is_file()}
            with patch.object(maps, 'SOURCE', source), patch.object(maps, 'TARGETS', targets), \
                    patch.object(maps, '_codec', return_value=object()), \
                    patch.object(maps, '_read', side_effect=lambda _game, _codec, path: documents[path]):
                data = maps.extract(game, cache, native_art=False)
                self.assertEqual(data['locations']['Room Reward'][0]['floor'], 0)
                self.assertEqual(data['locations']['Room Reward'][0]['provenance'], 'variant')
                target['grade'] = 'GUESS'
                targets.write_text(json.dumps({'targets': [target]}), encoding='utf-8')
                uncertain = maps.extract(game, cache, native_art=False, refresh=True)
                self.assertEqual(uncertain['locations']['Room Reward'][0]['floor'], 1)
            self.assertEqual({p.relative_to(game): p.read_bytes() for p in game.rglob('*') if p.is_file()}, before)


    def test_key_based_target_keeps_its_child_and_adult_physical_actors(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game, cache = root/'game', root/'cache'
            documents = {
                maps.CAPTURE: {'MapCaptureParamArray': [{'CameraPos': {'X': 0, 'Z': 0}, 'Height': 100}]},
                maps.MENU: {'MapMenuParamArray': [{'LocationName': 'TestForest',
                    'BancName': ['TestForest_Child', 'TestForest_Adult']}]},
                maps.PARAM: {},
            }
            for age, actor in (('Child', 101), ('Adult', 202)):
                documents[f'Banc/TestForest/TestForest_{age}_Static.bcett.byml.zs'] = {
                    'Actors': [{'Hash': actor, 'Gyaml': 'Enemy_Scrub_Business', 'Translate': [0, 0, 0]}]}
            for name in documents:
                path = game/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'synthetic resource')
            source, targets = root/'sources.json', root/'targets.json'
            source.write_text(json.dumps({'sources': {'Merchant': {'variants': []}}}))
            targets.write_text(json.dumps({'targets': [{'id': 'scrub:101', 'scene': 'TestForest',
                'ootr': 'Merchant', 'kind': 'scrub', 'how': 'key', 'keys': ['101', '202'], 'grade': 'LIKELY'}]}))
            with patch.object(maps, 'SOURCE', source), patch.object(maps, 'TARGETS', targets), \
                    patch.object(maps, '_codec', return_value=object()), \
                    patch.object(maps, '_read', side_effect=lambda _game, _codec, path: documents[path]):
                data = maps.extract(game, cache, native_art=False)
            self.assertEqual({p['map'] for p in data['locations']['Merchant']},
                             {'TestForest_Child', 'TestForest_Adult'})
            self.assertEqual(len(data['locations']['Merchant']), 2)


class MapPresentationTests(unittest.TestCase):
    def test_ranch_pots_share_the_child_entrance_in_left_to_right_order(self):
        names = sorted(RANCH_POTS)
        grouped = {'ranch': {'Pots': [(name, i, {}, 'test') for i, name in enumerate(names)]}}
        native = {'maps': [{'id': f'LonLonRanch_{age.title()}', 'age': age, 'art': []}
                           for age in ('child', 'adult')],
                  'locations': {n: [{'map': 'LonLonRanch_Child', 'floor': None, 'u': .68, 'v': .76,
                                     'provenance': 'grotto_entrance'}] for n in names}}
        with tempfile.TemporaryDirectory() as temp, patch.object(renderer, 'overview', return_value={}):
            _, _, nodes, _, _ = renderer.render_maps(
                Path(temp), grouped, [('ranch', 'Ranch', 'Ranch', 'Test')], native)
        marker, = nodes['ranch']
        self.assertIn('sol à bombarder', marker['name'])
        pin, = marker['map_locations']
        self.assertEqual((pin['map'], pin['x'], pin['y']), ('ranch__1_0', 760, 651))
        self.assertEqual([s['ref'] for s in marker['sections']], ['Ranch/Pots/' + n for n in RANCH_POTS])
        labels = [s['name'] for s in marker['sections']]
        self.assertTrue(all('gauche' in name for name in labels[:2]))
        self.assertTrue(all('droite' in name for name in labels[2:]))
        self.assertEqual(len(set(labels)), 4)

    def test_trail_storms_grotto_has_one_pin_per_age_separate_from_surface_rocks(self):
        rock = 'DMT Surface Rock'
        names = TRAIL_RUPEES + (rock,)
        grouped = {'trail': {'Test': [(name, i, {}, 'test') for i, name in enumerate(names)]}}
        surfaces = [{'id': f'DeathMountainTrail_{age.title()}', 'age': age, 'art': []} for age in ('child', 'adult')]
        native = {'maps': surfaces, 'locations': {
            name: [{'map': s['id'], 'floor': None, 'u': .55, 'v': .535,
                    'provenance': 'variant' if name == rock else 'grotto_entrance'} for s in surfaces]
            for name in names}}
        with tempfile.TemporaryDirectory() as temp, patch.object(renderer, 'overview', return_value={}):
            _, _, nodes, _, _ = renderer.render_maps(
                Path(temp), grouped, [('trail', 'Sentier', 'Trail', 'Test')], native)
        for surface, age in (('trail__1_0', 'Enfant'), ('trail__0_0', 'Adulte')):
            pins = [node for node in nodes['trail'] if node['map_locations'][0]['map'] == surface]
            self.assertEqual(len(pins), 2)
            grotto, = (node for node in pins if 'Grotte du Chant des Tempêtes · six rubis · ' + age == node['name'])
            self.assertCountEqual([s['ref'] for s in grotto['sections']], ['Sentier/Test/' + n for n in TRAIL_RUPEES])
            other, = (node for node in pins if node != grotto)
            self.assertEqual(other['sections'], [{'ref': 'Sentier/Test/' + rock}])
            a, b = (node['map_locations'][0] for node in pins)
            self.assertGreaterEqual(max(abs(a[k] - b[k]) for k in ('x', 'y')), renderer.MARKER_GAP)

    def test_jabu_floor_pickups_keep_their_own_pins_and_original_crate_paths(self):
        main = 'Jabu Jabus Belly Main Remake Crate 1'
        switch = 'Jabu Jabus Belly Before Boss Remake Crate 1'
        spider = 'Jabu Jabus Belly GS Near Boss'
        positions = {main: (578, 640), switch: (609, 588), spider: (700, 595)}
        grouped = {'jabu': {'Test': [(name, i, {}, 'test') for i, name in enumerate(positions)]}}
        scene = 'InsideJabuJabuBelly'
        native = {'maps': [{'id': scene, 'age': None, 'floors': {'min': -1, 'ys': [66, 88, 96]}, 'art': []}],
                  'locations': {name: [{'map': scene, 'floor': 2, 'u': (x-80)/1000, 'v': (y-104)/720}]
                                for name, (x, y) in positions.items()}}
        with tempfile.TemporaryDirectory() as temp, patch.object(renderer, 'overview', return_value={}):
            _, _, nodes, _, _ = renderer.render_maps(
                Path(temp), grouped, [('jabu', 'Jabu', 'Jabu', 'Test')], native)
        self.assertEqual(len(nodes['jabu']), 3)
        titles, labels = {}, {}
        for node in nodes['jabu']:
            section, = node['sections']
            key = section['ref'].removeprefix('Jabu/Test/')
            pin, = node['map_locations']
            self.assertEqual((pin['map'], pin['x'], pin['y']), ('jabu__0_2', *positions[key]))
            titles[key] = node['name']
            labels[key] = section.get('name')
        self.assertIn('Au sud · objet au sol dès l’entrée', titles[main])
        self.assertIn('Objet au sol · active l’interrupteur puis reviens', titles[switch])
        self.assertEqual(labels[main], 'Au sud · objet au sol, même après activation')
        self.assertEqual(labels[switch], 'Près de l’interrupteur · objet au sol au retour')
        self.assertIsNone(labels[spider])
        self.assertTrue(titles[spider].startswith('Repère '))
        self.assertTrue(all('Étage 1' in titles[key] for key in (main, switch)))

    def test_cow_grotto_pots_share_a_field_pin_separate_from_cow_and_surface_rocks(self):
        cow, pot, ranch = 'HF Cow Grotto Cow', 'HF Cow Grotto Pot 2', 'LLR Talons House Pot 1'
        rock = 'HF Surface Rock'
        regions = [('field', 'Plaine', 'Field', 'Test'), ('ranch', 'Ranch', 'Ranch', 'Test')]
        grouped = {'field': {'Test': [(name, i, {}, 'test') for i, name in enumerate((cow, pot, rock))]},
                   'ranch': {'Test': [(ranch, 3, {}, 'test')]}}
        surfaces = [{'id': f'HyruleField_{age.title()}', 'age': age, 'art': []} for age in ('child', 'adult')]
        native = {'maps': surfaces, 'locations': {
            name: [{'map': s['id'], 'floor': None, 'u': .18, 'v': .3899 if name == rock else .39,
                    'provenance': 'variant' if name == rock else 'grotto_entrance'} for s in surfaces]
            for name in (cow, pot, ranch, rock)}}
        with tempfile.TemporaryDirectory() as temp, patch.object(renderer, 'overview', return_value={}):
            _, _, nodes, _, _ = renderer.render_maps(Path(temp), grouped, regions, native)
        for surface in ('field__0_0', 'field__1_0'):
            pins = [node for node in nodes['field'] if node['map_locations'][0]['map'] == surface]
            self.assertEqual(len(pins), 3)
            pots, = (node for node in pins if 'toile sud-est' in node['name'])
            self.assertEqual({s['ref'] for s in pots['sections']}, {'Plaine/Test/' + pot, 'Ranch/Test/' + ranch})
            animal, = (node for node in pins if 'galerie nord' in node['name'])
            self.assertEqual(animal['sections'], [{'ref': 'Plaine/Test/' + cow}])
            rocks, = (node for node in pins if node not in (animal, pots))
            y = rocks['map_locations'][0]['y']
            self.assertLessEqual(animal['map_locations'][0]['y'], y - renderer.MARKER_GAP)
            self.assertGreaterEqual(pots['map_locations'][0]['y'], y + renderer.MARKER_GAP)

    def test_goron_crate_hint_is_separate_from_the_spider_and_center_chest(self):
        crate, spider, chest = 'GC Boulder Maze Crate', 'GC GS Boulder Maze', 'GC Maze Center Chest'
        positions = {crate: (303, 414), spider: (303, 414), chest: (309, 431)}
        grouped = {'goron': {'Test': [(name, i, {}, 'test') for i, name in enumerate(positions)]}}
        native = {'maps': [{'id': 'GoronCity_Child', 'age': 'child', 'art': []}], 'locations': {
            name: [{'map': 'GoronCity_Child', 'floor': None, 'u': (x-80)/1000, 'v': (y-104)/720}]
            for name, (x, y) in positions.items()}}
        with tempfile.TemporaryDirectory() as temp, patch.object(renderer, 'overview', return_value={}):
            _, _, nodes, _, _ = renderer.render_maps(
                Path(temp), grouped, [('goron', 'Goron', 'Goron', 'Test')], native)
        self.assertEqual(len(nodes['goron']), 3)
        pins = {}
        for node in nodes['goron']:
            section, = node['sections']
            key = section['ref'].split('/')[-1]
            pins[key], = node['map_locations']
            if key == crate:
                self.assertIn('Skulltula', node['name'])
                self.assertIn('revenir', node['name'])
        self.assertEqual(set(pins), set(positions))
        for key in (spider, chest):
            self.assertGreaterEqual(max(abs(pins[crate][k] - pins[key][k]) for k in ('x', 'y')),
                                    renderer.MARKER_GAP)

    def test_lab_and_lake_pins_separate_submerged_rewards_from_neighbours(self):
        for age in ('child', 'adult'):
            surface = 'LakeHylia_' + age.title()
            crate = 'Lake Hylia Child Remake Crate 1' if age == 'child' else 'LH Lab Adult Remake Crate 1'
            pool = {'LH Lab Remake Rupee 1', 'LH Lab Remake Rupee 2'}
            shallows = {f'Lake Hylia Child Remake Rupee {n}' for n in (7, 8)}
            neighbours = {'LH Lab Dive', 'LH Freestanding PoH'}
            coords = {name: (.55, .27) for name in sorted(pool | neighbours | {crate})}
            if age == 'child':
                coords.update({name: (.62, .39) for name in sorted(shallows | {'LH Underwater Item'})})
            native = {'maps': [{'id': surface, 'age': age, 'art': []}], 'locations': {
                name: [{'map': surface, 'floor': None, 'u': u, 'v': v}] for name, (u, v) in coords.items()}}
            grouped = {'lake': {'Test': [(name, i, {}, 'heart') for i, name in enumerate(coords)]}}
            with tempfile.TemporaryDirectory() as temp, patch.object(renderer, 'overview', return_value={}):
                _, _, nodes, _, _ = renderer.render_maps(
                    Path(temp), grouped, [('lake', 'Lake', 'Lake', 'Test')], native)
            groups = [{s['ref'].split('/')[-1] for s in n['sections']} for n in nodes['lake']]
            self.assertIn(pool, groups)
            self.assertIn({crate}, groups)
            if age == 'child':
                self.assertIn(shallows, groups)
                self.assertIn({'LH Underwater Item'}, groups)
            pins = [node['map_locations'][0] for node in nodes['lake']]
            for i, pin in enumerate(pins):
                for other in pins[i+1:]:
                    self.assertGreaterEqual(max(abs(pin[k] - other[k]) for k in ('x', 'y')), renderer.MARKER_GAP)

    def test_storms_pots_share_one_entrance_but_never_a_surface_rock(self):
        rocks = {(x, y): [str((x, y))] for x in (204, 215) for y in (451, 463)}
        pots = [f'Pot {i}' for i in range(1, 5)]
        groups = renderer.surface_markers(rocks, {(209, 457): pots})
        self.assertEqual(len(groups), 5)
        self.assertEqual([anchor for _, refs, anchor in groups if refs == pots], [(209, 457)])
        for i, ((x, y), _, _) in enumerate(groups):
            for (a, b), _, _ in groups[i+1:]:
                self.assertGreaterEqual(max(abs(x - a), abs(y - b)), renderer.MARKER_GAP)

    def test_shared_actors_do_not_put_adult_checks_on_child_maps_in_both_age_mode(self):
        for rid, scene, name in (('kakariko', 'KakarikoVillage', 'Kak Windmill Freestanding PoH'),
                                 ('graveyard', 'Graveyard', 'Graveyard Freestanding PoH')):
            surfaces = [{'id': f'{scene}_{a.title()}', 'age': a, 'art': []} for a in ('child', 'adult')]
            native = {'maps': surfaces, 'locations': {name: [
                {'map': s['id'], 'floor': None, 'u': .25, 'v': .5} for s in surfaces]}}
            grouped = {rid: {'Hearts': [(name, 1, {}, 'heart')]}}
            with tempfile.TemporaryDirectory() as temp, patch.object(renderer, 'overview', return_value={}):
                _, _, nodes, _, info = renderer.render_maps(
                    Path(temp), grouped, [(rid, 'Test', 'Test', 'Test')], native)
            self.assertEqual(info[rid]['positioned'], 1)
            self.assertEqual(len(nodes[rid]), 1)
            self.assertEqual(nodes[rid][0]['map_locations'][0]['map'], rid + '__0_0')
            self.assertEqual(nodes[rid][0]['sections'], [{'ref': 'Test/Hearts/' + name}])

    def test_trays_use_four_readable_columns_and_wide_slots_for_long_labels(self):
        draw = ImageDraw.Draw(Image.new('RGB', (renderer.W, renderer.H)))
        categories = [('Achats', ['a']), ('Coffres', ['b']), ('Contenants et décor', list(range(45))),
                      ('Objets au sol', list(range(24))), ('Personnages et quêtes', list(range(13))),
                      ('Skulltulas', ['s'])]
        slots = renderer.tray_slots(draw, categories)
        self.assertEqual(len(slots), 6)
        self.assertEqual([s['column'] for s in slots[:4]], [0, 1, 2, 3])
        wide = next(s for s in slots if s['category'] == 'Personnages et quêtes')
        self.assertEqual(wide['span'], 2)
        self.assertEqual(wide['row'], 1)
        self.assertTrue(all(s['size'] >= 21 for s in slots))
        for i, slot in enumerate(slots):
            self.assertLessEqual(draw.textlength(slot['label'], font=renderer.font(slot['size'])), slot['width'])
            self.assertIn(f"({len(slot['refs'])})", slot['label'])
            self.assertLessEqual(slot['x']+slot['span']*285-30, renderer.W-24)
            self.assertLessEqual(slot['y']+22, 1020)
            for other in slots[i+1:]:
                if slot['row'] == other['row']:
                    self.assertLessEqual(slot['column']+slot['span'], other['column'])
        self.assertEqual([s['refs'] for s in slots], [refs for _, refs in categories])

    def test_nearby_markers_merge_across_old_snap_boundaries_and_keep_every_ref(self):
        points = {(109.9, 110): ['a'], (110.1, 110): ['b', 'a'],
                  (136, 110): ['c'], (250.125, 310.5): ['d']}
        groups = renderer.cluster_markers(points)
        self.assertEqual(len(groups), 3)
        self.assertEqual(set(ref for _, refs, _ in groups for ref in refs), {'a', 'b', 'c', 'd'})
        self.assertTrue(any(pos == (250.125, 310.5) and refs == ['d'] and anchor == pos
                            for pos, refs, anchor in groups))
        self.assertEqual(sum(refs.count('a') for _, refs, _ in groups), 1)
        for i, (left, _, _) in enumerate(groups):
            for right, _, _ in groups[i+1:]:
                self.assertTrue(abs(left[0]-right[0]) >= renderer.MARKER_GAP
                                or abs(left[1]-right[1]) >= renderer.MARKER_GAP)

    def test_clustered_markers_remain_inside_measurements_and_never_overlap(self):
        points = {(80 + x * 7.1, 104 + y * 11.3): [f'{x}:{y}']
                  for x in range(9) for y in range(6)}
        groups = renderer.cluster_markers(points)
        self.assertEqual(set(ref for _, refs, _ in groups for ref in refs),
                         set(ref for refs in points.values() for ref in refs))
        self.assertLessEqual(max(len(refs) for _, refs, _ in groups), 18)
        for i, ((x, y), _, anchor) in enumerate(groups):
            self.assertTrue(80 <= anchor[0] <= 80 + 8*7.1 and 104 <= anchor[1] <= 104+5*11.3)
            self.assertTrue(abs(x-anchor[0]) <= renderer.MARKER_GAP/2
                            and abs(y-anchor[1]) <= renderer.MARKER_GAP/2)
            for (a, b), _, _ in groups[i+1:]:
                self.assertTrue(abs(a-x) >= renderer.MARKER_GAP or abs(b-y) >= renderer.MARKER_GAP)

    def test_rendered_floor_age_navigation_and_unresolved_trays_preserve_check_paths(self):
        regions = [('kokiri', 'Forêt test', 'Test Forest', 'Forêt'),
                   ('deku', 'Donjon test', 'Test Dungeon', 'Forêt')]
        grouped = defaultdict(lambda: defaultdict(list))
        grouped['kokiri']['Coffres'] = [('Shared Check', 1, {}, 'chest'), ('Unknown Check', 2, {}, 'chest')]
        grouped['deku']['Skulltulas'] = [('Basement Check', 3, {}, 'gs')]
        native = {'maps': [
            {'id': 'KokiriForest_Adult', 'age': 'adult', 'art': []},
            {'id': 'KokiriForest_Child', 'age': 'child', 'art': []},
            {'id': 'InsideTheDekuTree', 'age': None, 'floors': {'min': -1, 'ys': [0, 20]}, 'art': []}],
            'locations': {'Shared Check': [
                {'map': 'KokiriForest_Adult', 'floor': None, 'u': .25, 'v': .5},
                {'map': 'KokiriForest_Child', 'floor': None, 'u': .75, 'v': .5}],
                'Basement Check': [{'map': 'InsideTheDekuTree', 'floor': 0, 'u': .5, 'v': .5}]}}

        def surface(pack, name, *_args):
            Image.new('RGB', (renderer.W, renderer.H), '#101b25').save(pack/f'images/maps/{name}.png')

        with tempfile.TemporaryDirectory() as temp, \
                patch.object(renderer, 'overview', return_value={}), \
                patch.object(renderer, 'draw_surface', side_effect=surface):
            definitions, _, nodes, views, info = renderer.render_maps(Path(temp), grouped, regions, native)
        self.assertEqual(info['kokiri']['age_tabs']['child'], 'Forêt test · Enfant')
        self.assertEqual(views['kokiri']['content'][1]['tabs'][0]['title'], 'Forêt test · Enfant')
        self.assertEqual(info['kokiri']['surface_tabs'][0]['map'], 'KokiriForest_Child')
        self.assertEqual(info['kokiri']['map'], 'kokiri__1_0')
        self.assertEqual({d['name'] for d in definitions},
                         {'hyrule', 'kokiri__0_0', 'kokiri__1_0', 'deku__0_0', 'deku__0_1'})
        self.assertEqual(info['kokiri']['positioned_locations'], 1)
        self.assertEqual(info['kokiri']['unpositioned_locations'], 1)
        self.assertEqual(info['deku']['surface_tabs'][0],
                         {'map': 'InsideTheDekuTree', 'floor': 0, 'native_floor': -1,
                          'age': None, 'title': 'Sous-sol 1'})
        self.assertEqual(info['deku']['surface_tabs'][1]['title'], 'RDC')
        unknown = [n for n in nodes['kokiri'] if n['name'].startswith('À situer')]
        self.assertEqual(len(unknown), 2)
        self.assertTrue(all(n['sections'] == [{'ref': 'Forêt test/Coffres/Unknown Check'}] for n in unknown))
        basement = [n for n in nodes['deku'] if n['sections'] == [{'ref': 'Donjon test/Skulltulas/Basement Check'}]]
        self.assertEqual(len(basement), 1)
        self.assertEqual(basement[0]['map_locations'][0]['map'], 'deku__0_0')
        # 0.36 accepts only JSON integers; even whole-valued floats such as
        # 580.0 silently render at the origin. Test the native projection path.
        for region_nodes in nodes.values():
            for node in region_nodes:
                for pin in node['map_locations']:
                    self.assertIs(type(pin['x']), int)
                    self.assertIs(type(pin['y']), int)
        self.assertEqual((basement[0]['map_locations'][0]['x'],
                          basement[0]['map_locations'][0]['y']), (580, 464))
        self.assertEqual(views['deku']['content'][0]['item_size'], '420,26')

    def test_foreign_physical_markers_keep_canonical_paths_and_explain_their_destination(self):
        regions = [('field', 'Plaine', 'Hyrule Field', 'Centre'),
                   ('lake', 'Lac Hylia', 'Lake Hylia', 'Centre')]
        grouped = defaultdict(lambda: defaultdict(list))
        grouped['field']['Coffres'] = [('Native Field Check', 1, {}, 'chest'),
                                       ('AP Field Physical Lake', 2, {}, 'chest')]
        grouped['lake']['Personnages'] = [('Unknown Lake Event', 3, {}, 'npc_gift')]
        native = {'maps': [
            {'id': 'HyruleField_Child', 'age': 'child', 'art': []},
            {'id': 'LakeHylia_Child', 'age': 'child', 'art': []}],
            'locations': {
                'Native Field Check': [{'map': 'HyruleField_Child', 'floor': None, 'u': .5, 'v': .5}],
                'AP Field Physical Lake': [{'map': 'LakeHylia_Child', 'floor': None, 'u': .37, 'v': .42}]}}

        def surface(pack, name, *_args):
            Image.new('RGB', (renderer.W, renderer.H), '#101b25').save(pack/f'images/maps/{name}.png')

        with tempfile.TemporaryDirectory() as temp, \
                patch.object(renderer, 'overview', return_value={}), \
                patch.object(renderer, 'draw_surface', side_effect=surface):
            _, _, nodes, _, info = renderer.render_maps(Path(temp), grouped, regions, native)
        canonical = 'Plaine/Coffres/AP Field Physical Lake'
        foreign = [n for n in nodes['lake'] if n['sections'] == [{'ref': canonical}]]
        self.assertEqual(len(foreign), 1)
        self.assertTrue(foreign[0]['name'].startswith('Repère'))
        self.assertEqual(foreign[0]['map_locations'], [{'map': 'lake', 'x': 450, 'y': 406}])
        links = [n for n in nodes['field'] if n['name'].startswith('Hors plan')]
        self.assertEqual(len(links), 1)
        self.assertIn('Voir Lac Hylia', links[0]['name'])
        self.assertEqual(links[0]['sections'], [{'ref': canonical}])
        self.assertFalse(any(n['name'].startswith('À situer') for n in nodes['field']))
        self.assertEqual(info['field']['positioned_locations'], 1)
        self.assertEqual(info['field']['elsewhere_locations'], 1)
        self.assertEqual(info['field']['unpositioned_locations'], 0)
        self.assertEqual(info['lake']['positioned_locations'], 1)
        self.assertEqual(info['lake']['unpositioned_locations'], 1)
        self.assertEqual(set(info['field']['map_refs']),
                         {canonical, 'Plaine/Coffres/Native Field Check'})
        self.assertEqual(set(info['lake']['map_refs']),
                         {canonical, 'Lac Hylia/Personnages/Unknown Lake Event'})


if __name__ == "__main__":
    unittest.main()
