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

spec = importlib.util.spec_from_file_location('ootrr_map_renderer',
    Path(__file__).resolve().parents[1] / 'tools/poptracker_maps.py')
renderer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renderer)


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

    def test_scanner_uses_confirmed_room_and_keeps_game_files_read_only(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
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
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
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
