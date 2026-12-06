"""Synthetic native-icon decoding checks; never opens game or save files."""
from pathlib import Path
from contextlib import contextmanager
import importlib.util
import math
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ootrr_icon_decoder', ROOT/'tools/poptracker_map_data.py')
maps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(maps)
sys.path.append(str(ROOT/'tools'))
import poptracker_map_data as icon_maps
import poptracker_item_icons as icons


def void_block(color):
    """An ASTC LDR void-extent block with an exact constant RGBA value."""
    value = 0xDFC | 0xFFFFFFFFFFFFF000
    for channel, component in enumerate(color):
        value |= (component * 257) << (64 + 16 * channel)
    return value.to_bytes(16, 'little')


def fixture(*textures):
    """Small BNTX containers with independent block colors and real tiling."""
    array = 0x40
    start = array + 8 * len(textures)
    data = bytearray(start + 0x100 * len(textures))
    data[:4] = b'BNTX'
    struct.pack_into('<I', data, 0x24, len(textures))
    struct.pack_into('<Q', data, 0x28, array)
    for index, texture in enumerate(textures):
        header = start + 0x100 * index
        struct.pack_into('<Q', data, array + index * 8, header)
        data[header:header+4] = b'BRTI'
        width, height = texture.get('size', (8, 4))
        layout = texture.get('layout', 0)
        struct.pack_into('<I', data, header+0x1C, texture.get('format', 0x2D01))
        struct.pack_into('<II', data, header+0x24, width, height)
        struct.pack_into('<I', data, header+0x34, layout)
        data[header+0x58:header+0x5C] = bytes(texture.get('components', (2, 3, 4, 5)))
        name = texture['name'].encode('utf-8')
        struct.pack_into('<Q', data, header+0x60, header+0x80)
        struct.pack_into('<H', data, header+0x80, len(name))
        data[header+0x82:header+0x82+len(name)] = name
        struct.pack_into('<Q', data, header+0x70, header+0xF0)
        struct.pack_into('<Q', data, header+0xF0, len(data))
        columns, rows, gobs = math.ceil(width/4), math.ceil(height/4), 1 << (layout & 7)
        span = math.ceil(rows/(8*gobs)) * 512*gobs * math.ceil(columns/4)
        struct.pack_into('<I', data, header+0x50, span)
        offset = len(data)
        data.extend(bytes(span))
        color = texture.get('color', lambda x, y: (32+x*20, 64+y*20, 128, 200))
        for by in range(rows):
            for bx in range(columns):
                # Tegra block-linear addressing, written separately from the decoder.
                address = (by//(8*gobs))*512*gobs*math.ceil(columns/4)
                address += (bx//4)*512*gobs + ((by % (8*gobs))//8)*512
                address += (by % 2)*16 + ((by//2) % 2)*32
                address += (bx % 2)*64 + ((by//4) % 2)*128 + ((bx//2) % 2)*256
                data[offset+address:offset+address+16] = void_block(color(bx, by))
    return bytes(data)


class NativeIconDecoderTests(unittest.TestCase):
    def test_exact_named_selection_reads_second_texture_without_decoding_first(self):
        data = fixture({'name': 'Unsupported_first', 'format': 0x1D01},
                       {'name': 'Item_Hookshot', 'color': lambda x, y: (15, 90, 180, 120)})
        image = maps._decode_bntx_texture(data, texture='Item_Hookshot')
        self.assertEqual(image.mode, 'RGBA')
        self.assertEqual(image.size, (8, 4))
        self.assertEqual(image.getpixel((7, 3)), (15, 90, 180, 120))
        with self.assertRaises(ValueError):
            maps._decode_bntx_texture(data, texture='item_hookshot')
        with self.assertRaises(ValueError):
            maps._decode_bntx_texture(data)

    def test_default_texture_keeps_rgba_channels_and_alpha(self):
        data = fixture({'name': 'First', 'color': lambda x, y: (200, 30, 70, 64)},
                       {'name': 'Second', 'color': lambda x, y: (2, 4, 8, 255)})
        image = maps._decode_bntx_texture(data)
        self.assertEqual(image.getpixel((0, 0)), (200, 30, 70, 64))
        self.assertEqual(image.tobytes(), maps._decode_bntx_texture(data, texture='First').tobytes())

    def test_block_linear_positions_and_partial_edges_survive_decoding(self):
        data = fixture({'name': 'Grid', 'size': (21, 37), 'layout': 1,
                        'color': lambda x, y: (x*30, y*20, 7, 255 if (x+y) % 2 == 0 else 64)})
        image = maps._decode_bntx_texture(data, texture='Grid')
        self.assertEqual(image.size, (21, 37))
        for x, y, expected in ((0, 0, (0, 0, 7, 255)),
                                (20, 36, (150, 180, 7, 255)),
                                (4, 32, (30, 160, 7, 64)),
                                (16, 20, (120, 100, 7, 64))):
            self.assertEqual(image.getpixel((x, y)), expected)

    def test_component_swizzle_supports_repeated_channels_and_constant_alpha(self):
        data = fixture({'name': 'Gray', 'color': lambda x, y: (23, 45, 67, 89),
                        'components': (2, 2, 2, 1)})
        self.assertEqual(maps._decode_bntx_texture(data).getpixel((0, 0)), (23, 23, 23, 255))
        data = fixture({'name': 'Reordered', 'color': lambda x, y: (23, 45, 67, 89),
                        'components': (4, 3, 2, 0)})
        self.assertEqual(maps._decode_bntx_texture(data).getpixel((0, 0)), (67, 45, 23, 0))

    def test_malformed_headers_pointers_names_and_pixel_payload_are_rejected(self):
        good = fixture({'name': 'Valid'})
        header = struct.unpack_from('<Q', good, 0x40)[0]
        corruptions = [b'NOPE', good[:0x30], good[:-512]]
        for offset, fmt, value in ((0x28, '<Q', len(good)+1),
                                   (0x40, '<Q', len(good)+1),
                                   (0x24, '<I', 0),
                                   (header+0x24, '<I', 0),
                                   (header+0x28, '<I', 8193),
                                   (header+0x60, '<Q', len(good)+1),
                                   (header+0x70, '<Q', len(good)+1),
                                   (header+0x80, '<H', 0xFFFF)):
            data = bytearray(good)
            struct.pack_into(fmt, data, offset, value)
            corruptions.append(bytes(data))
        for index, data in enumerate(corruptions):
            with self.subTest(index=index), self.assertRaises(ValueError):
                maps._decode_bntx_texture(data, texture='Valid')

    def test_file_wrapper_only_reads_source_and_passes_through_codec(self):
        data = fixture({'name': 'First', 'color': lambda x, y: (11, 22, 33, 44)})

        class FakeCodec:
            def __init__(self):
                self.seen = []

            def decode(self, value):
                self.seen.append(value)
                return data

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'icon.bntx.zs'
            source.write_bytes(b'packed synthetic resource')
            before = source.read_bytes()
            codec = FakeCodec()
            image = maps._decode_texture(root, codec, source.name)
            self.assertEqual(image.getpixel((0, 0)), (11, 22, 33, 44))
            self.assertEqual(codec.seen, [before])
            self.assertEqual(source.read_bytes(), before)
            self.assertEqual(list(root.iterdir()), [source])


@contextmanager
def synthetic_game():
    catalog = {
        'Bunny Hood': {'actor': 'Item_Mask_Bunny', 'mode': 'actor'},
        'Progressive Hookshot': {'actor': 'Item_Hookshot', 'mode': 'tiers',
                                'tiers': ['Item_Hookshot', 'Item_Longshot']},
        'Bombs (5)': {'actor': 'TBox_BombBundle', 'mode': 'bundle'},
        'Bolero of Fire': {'actor': 'Item_Melody_FireBolero', 'mode': 'actor'},
        'Ice Trap': {'actor': 'Item_Hookshot', 'mode': 'trap'},
    }
    ids = {name: 100+index for index, name in enumerate(catalog)}
    tables = {
        icons.ACTOR_TABLE: [{'__RowId': 'Item_Mask_Bunny', 'ActorName': 'Armor_Child_Mask_Bunny'}],
        icons.POUCH_TABLE: [{'__RowId': 'TBox_BombBundle',
                             'BundleActor': 'Work/Actor/Item_Bomb.engine__actor__ActorParam.gyml'}],
    }

    class Codec:
        def __init__(self):
            self.inputs = []

        def decode(self, value):
            self.inputs.append(value)
            return value

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        game, cache = root/'game', root/'cache'
        for relative in (*tables, 'Pack/ZsDic.pack.zs'):
            path = game/relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'synthetic table')
        for name, color in [('Armor_Child_Mask_Bunny', (240, 220, 30, 200)),
                             ('Item_Hookshot', (20, 100, 200, 255)),
                             ('Item_Longshot', (180, 90, 40, 255)),
                             ('Item_Bomb', (30, 40, 160, 255))]:
            path = game/icons.ICON_DIR/(name+'.bntx.zs')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(fixture({'name': name, 'color': lambda x, y, c=color: c}))
        shared = game/icons.COMMON
        shared.parent.mkdir(parents=True, exist_ok=True)
        shared.write_bytes(fixture({'name': 'Unrelated', 'format': 0x1D01},
                                   {'name': 'OcarinaMelodyIcon_08', 'color': lambda x, y: (255, 255, 255, 128)}))
        codec = Codec()
        with patch.object(icons, 'ITEM_DATA', catalog), patch.object(icons, 'ITEM_IDS', ids), \
                patch.object(icon_maps, '_codec', return_value=codec) as codec_factory, \
                patch.object(icon_maps, '_read', side_effect=lambda g, c, relative: tables[relative]) as reader:
            yield game, cache, codec, codec_factory, reader, ids


class NativeIconExtractionTests(unittest.TestCase):
    def assert_icons_in_cache(self, data, cache):
        canonical_cache = Path(cache).resolve()
        for item in data['items'].values():
            for path in [item['base'], *item['stages']]:
                if path is not None:
                    self.assertTrue(Path(path).resolve().is_relative_to(canonical_cache), path)

    def test_native_alias_bundle_progressive_shared_and_trap_mapping_is_read_only(self):
        with synthetic_game() as (game, cache, codec, factory, reader, ids):
            before = {p.relative_to(game): p.read_bytes() for p in game.rglob('*') if p.is_file()}
            data = icons.extract_item_icons(game, cache)
            self.assertEqual(data['errors'], [])
            self.assertEqual(data['coverage']['items_native'], 4)
            self.assertEqual(data['coverage']['items_fallback'], 1)
            self.assertEqual(data['coverage']['missing_names'], ['Ice Trap'])
            self.assertEqual(data['coverage']['stages_native'], 2)
            mask = data['items'][str(ids['Bunny Hood'])]
            self.assertEqual(Path(mask['base']).name, 'Armor_Child_Mask_Bunny.png')
            self.assertEqual(mask['stages'], [])
            progressive = data['items'][str(ids['Progressive Hookshot'])]
            self.assertEqual(progressive['base'], progressive['stages'][0])
            self.assertEqual([Path(p).name for p in progressive['stages']], ['Item_Hookshot.png', 'Item_Longshot.png'])
            self.assertEqual(Path(data['items'][str(ids['Bombs (5)'])]['base']).name, 'Item_Bomb.png')
            self.assertEqual(data['items'][str(ids['Ice Trap'])], {'base': None, 'stages': []})
            with Image.open(data['items'][str(ids['Bolero of Fire'])]['base']) as image:
                self.assertEqual(image.getpixel((0, 0)), (240, 104, 84, 128))
            self.assertEqual(len(codec.inputs), 5, 'Each archive should be decompressed once.')
            self.assertEqual({p.relative_to(game): p.read_bytes() for p in game.rglob('*') if p.is_file()}, before)
            self.assert_icons_in_cache(data, cache)
            self.assertFalse(list(cache.rglob('*.tmp')))
            with self.assertRaises(ValueError):
                icons.extract_item_icons(game, game/'bad-cache')

    def test_cache_path_alias_preserves_the_resolved_private_boundary(self):
        with synthetic_game() as (game, cache, codec, factory, reader, ids):
            before = {p.relative_to(game): p.read_bytes() for p in game.rglob('*') if p.is_file()}
            via = cache.parent/'existing-alias-component'
            via.mkdir()
            alias = via/'..'/cache.name
            self.assertNotEqual(alias, alias.resolve())
            data = icons.extract_item_icons(game, alias)
            self.assertEqual(data['errors'], [])
            self.assert_icons_in_cache(data, alias)
            self.assertTrue((cache/'item-icons.json').is_file())
            forbidden = via/'..'/game.name/'bad-cache'
            with self.assertRaises(ValueError):
                icons.extract_item_icons(game, forbidden)
            self.assertFalse(forbidden.exists())
            self.assertEqual({p.relative_to(game): p.read_bytes() for p in game.rglob('*') if p.is_file()}, before)

    def test_healthy_cache_is_reused_and_missing_png_forces_repair(self):
        with synthetic_game() as (game, cache, codec, factory, reader, ids):
            first = icons.extract_item_icons(game, cache)
            calls = len(codec.inputs)
            second = icons.extract_item_icons(game, cache)
            self.assertEqual(second, first)
            self.assertEqual(len(codec.inputs), calls)
            self.assertEqual(factory.call_count, 1)
            self.assertEqual(reader.call_count, 2)
            missing = Path(first['items'][str(ids['Bunny Hood'])]['base'])
            missing.unlink()
            repaired = icons.extract_item_icons(game, cache)
            self.assertEqual(repaired['errors'], [])
            self.assertTrue(missing.is_file())
            self.assertGreater(len(codec.inputs), calls)

    def test_source_change_invalidates_cached_art(self):
        with synthetic_game() as (game, cache, codec, factory, reader, ids):
            first = icons.extract_item_icons(game, cache)
            source = game/icons.ICON_DIR/'Item_Bomb.bntx.zs'
            source.write_bytes(fixture({'name': 'Item_Bomb', 'size': (12, 4),
                                        'color': lambda x, y: (99, 88, 77, 66)}))
            second = icons.extract_item_icons(game, cache)
            self.assertNotEqual(second['signature'], first['signature'])
            with Image.open(second['items'][str(ids['Bombs (5)'])]['base']) as image:
                self.assertEqual(image.size, (12, 4))
                self.assertEqual(image.getpixel((0, 0)), (99, 88, 77, 66))

    def test_transient_decode_error_is_retried_without_a_source_change(self):
        with synthetic_game() as (game, cache, codec, factory, reader, ids):
            original = icon_maps._decode_bntx_texture

            def failing(data, texture=None, label='BNTX'):
                if texture == 'Item_Longshot':
                    raise ValueError('synthetic temporary decoder failure')
                return original(data, texture, label=label)

            with patch.object(icon_maps, '_decode_bntx_texture', side_effect=failing):
                first = icons.extract_item_icons(game, cache)
            self.assertTrue(first['errors'])
            progressive = str(ids['Progressive Hookshot'])
            self.assertIsNone(first['items'][progressive]['stages'][1])
            second = icons.extract_item_icons(game, cache)
            self.assertEqual(second['signature'], first['signature'])
            self.assertEqual(second['errors'], [])
            self.assertTrue(Path(second['items'][progressive]['stages'][1]).is_file())


if __name__ == '__main__':
    unittest.main()
