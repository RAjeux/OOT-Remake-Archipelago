"""Render PopTracker map surfaces and source-section references.

Native artwork and measurements are used only in the private install build.
The portable source pack contains original navigation artwork and explicit
unpositioned-check trays, so it never invents geographic coordinates.
"""
from collections import defaultdict
from pathlib import Path
import math
import re

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1200, 1040
PLOT = (80, 104, 1000, 720)
MARKER_SIZE, MARKER_GAP = 19, 28
BG, LAND, EDGE, TEXT, MUTED, GOLD = '#101b25', '#253d43', '#49636b', '#e7e4d8', '#9baeb7', '#e7bf6b'

# Actor variants describe where an object is drawn, not who can collect it.
# Also omit these pins from the child surface when the filter is "both".
ADULT_ONLY = {'Kak Windmill Freestanding PoH', 'Kak Windmill Roof Chest',
              'Song from Windmill', 'Graveyard Freestanding PoH'}
# Give each group its own pin even when another check shares the entrance.
GROUPED_TITLES = {
    'HF Child Grass 19': 'Plaine · arbre isolé au nord-est du ranch',
    'HF Child Grass 20': 'Plaine · arbre isolé au nord-est du ranch',
    'LH Lab Remake Rupee 1': 'Rubis du bassin du labo',
    'LH Lab Remake Rupee 2': 'Rubis du bassin du labo',
    'Lake Hylia Child Remake Crate 1': 'Caisse du bassin du labo',
    'Lake Hylia Child Remake Rupee 7': 'Rubis 7 et 8 du lac',
    'Lake Hylia Child Remake Rupee 8': 'Rubis 7 et 8 du lac',
    'HF Cow Grotto Pot 2': 'Grotte de la vache · pots derrière la toile sud-est',
    'LLR Talons House Pot 1': 'Grotte de la vache · pots derrière la toile sud-est',
}
# The native Skulltula puzzle has two boxes at the very same coordinates.
# Only the ordinary replacement box carries the AP drop. Keep its pin apart
# from the spider (when shuffled) and any adjacent chests or pots.
SKULL_CRATES = {
    'GC Boulder Maze Crate': 'Après la Skulltula, revenir casser la caisse',
    'DMC Upper Local Child Remake Crate 2': 'Après la Skulltula, revenir casser la caisse',
    'Market Dog Lady House Crate': 'Après la Skulltula, revenir casser la caisse',
    'LH Lab Adult Remake Crate 1': 'Bassin du labo · caisse après la Skulltula',
    'HF Cow Grotto Adult Remake Crate 1': 'Grotte de la vache · caisse après la Skulltula',
}
# Keep historical AP section names for saves. Titles describe the measured
# actor positions. The portable pack groups pins by access requirement.
GORON_POTS = {
    'GC Darunia Pot 1': ('Chambre de Darunia · à gauche', 'Pots de Darunia'),
    'GC Upper Staircase Pot 1': ('Chambre de Darunia · à droite', 'Pots de Darunia'),
    'GC Upper Staircase Pot 2': ('Chambre de Darunia · à droite', 'Pots de Darunia'),
    'GC Darunia Pot 2': ('Palier sud · près du lit', 'Pots des paliers'),
    'GC Darunia Pot 3': ('Palier sud · deuxième pot près du lit', 'Pots des paliers'),
    'GC Lower Staircase Pot 2': ('Palier sud · près du lit', 'Pots des paliers'),
    'GC Medigoron Pot': ('Palier supérieur · côté ouest', 'Pots des paliers'),
    'GC Lower Staircase Pot 1': ('Palier supérieur · côté ouest', 'Pots des paliers'),
    'GC Upper Staircase Pot 3': ('Passage de Médigoron · murs fissurés', 'Pot de Médigoron'),
}
# Section references can override the tooltip without renaming the section
# used by Lua, AP and existing PopTracker saves.
FIELD_GROTTO = {
    f'Lake Hylia Remake Rupee {n}': f'Plaine · bassin de droite · rubis {n} ({side})'
    for n, side in enumerate(('ouest', 'sud-est', 'nord-est'), 1)
}
FIELD_POOL_CRATES = {
    'Lon Lon Ranch Child Remake Crate 1': 'Bassin · caisse 1 au centre (enfant)',
    'Lon Lon Ranch Child Remake Crate 2': 'Bassin · caisse 2 au fond à droite (enfant)',
    'Lon Lon Ranch Child Remake Crate 3': 'Bassin · caisse 3 côté entrée (enfant)',
    'Lon Lon Ranch Adult Remake Crate 1': 'Bassin · caisse 1 au centre (adulte)',
    'Lon Lon Ranch Adult Remake Crate 2': 'Bassin · caisse 2 côté entrée (adulte)',
}
# Left to right when facing the three merchants from the entrance.
RANCH_GROTTO = {
    'LLR Rain Shed Pot 2': 'Grotte Mojo · pot tout à gauche',
    'LLR Rain Shed Pot 1': 'Grotte Mojo · pot à gauche du marchand central',
    'LLR Rain Shed Pot 3': 'Grotte Mojo · pot à droite du marchand central',
    'LLR Front Pot 4': 'Grotte Mojo · pot tout à droite',
}
FIELD_GRASS_LABELS = {
    'HF Child Grass 19': 'Herbe 19 · à l’est du tronc, côté nord',
    'HF Child Grass 20': 'Herbe 20 · à l’est du tronc, côté sud',
    'HF Adult Grass 10': 'Herbe 10 · au nord-est de la grotte',
    'HF Adult Grass 12': 'Herbe 12 · sur la rive sud',
}
# The heart pickup and the first blue warp have independent AP flags.
BOSS_HEARTS = {
    'Queen Gohma': 'Deku Tree Queen Gohma Heart',
    'King Dodongo': 'Dodongos Cavern King Dodongo Heart',
    'Barinade': 'Jabu Jabus Belly Barinade Heart',
    'Phantom Ganon': 'Forest Temple Phantom Ganon Heart',
    'Volvagia': 'Fire Temple Volvagia Heart',
    'Morpha': 'Water Temple Morpha Heart',
    'Bongo Bongo': 'Shadow Temple Bongo Bongo Heart',
    'Twinrova': 'Spirit Temple Twinrova Heart',
}
SECTION_LABELS = {
    **{boss: boss + ' · portail bleu' for boss in BOSS_HEARTS},
    **{heart: boss + ' · cœur dans la salle' for boss, heart in BOSS_HEARTS.items()},
    **FIELD_GRASS_LABELS,
    **FIELD_GROTTO,
    **FIELD_POOL_CRATES,
    **RANCH_GROTTO,
    'Jabu Jabus Belly Main Remake Crate 1': 'Au sud · objet au sol, même après activation',
    'Jabu Jabus Belly Before Boss Remake Crate 1': 'Près de l’interrupteur · objet au sol au retour',
    'GC Darunia Pot 1': 'Darunia · pot à gauche',
    'GC Upper Staircase Pot 1': 'Darunia · pot à droite côté porte',
    'GC Upper Staircase Pot 2': 'Darunia · pot à droite au fond',
    'GC Darunia Pot 2': 'Escalier sud · pot 1 près du lit',
    'GC Darunia Pot 3': 'Escalier sud · pot 2 près du lit (enfant)',
    'GC Lower Staircase Pot 2': 'Escalier sud · pot 2 près du lit (adulte)',
    'GC Lower Staircase Pot 1': 'Escalier ouest · pot côté centre',
    'GC Medigoron Pot': 'Escalier ouest · pot côté mur',
    'GC Upper Staircase Pot 3': 'Médigoron · pot derrière les murs fissurés',
}
PIN_TITLES = {
    **GROUPED_TITLES,
    **SKULL_CRATES,
    'HF Adult Grass 10': 'Plaine · au sud-ouest du ranch',
    'HF Adult Grass 12': 'Plaine · rivière au sud-est du ranch',
    **{name: title for name, (title, _) in GORON_POTS.items()},
    **{name: 'Grotte près de la rivière Zora · sol à bombarder' for name in FIELD_GROTTO},
    **{name: 'Grotte du Chant des tempêtes · bassin de 8 m' for name in FIELD_POOL_CRATES},
    **{name: 'Grotte des trois marchands Mojo · sol à bombarder' for name in RANCH_GROTTO},
    'GC Maze Center Chest': 'Coffre central du labyrinthe',
    'Graveyard Shield Grave Chest': 'Tombe du bouclier d’Hylia',
    'Graveyard Heart Piece Grave Chest': 'Tombe du quart de cœur',
    'Graveyard Freestanding PoH': 'Corniche du haricot',
    'Kak Windmill Freestanding PoH': 'Moulin · accès par la tombe d’Igor',
    'ZR Open Grotto Chest': 'Grotte ouverte',
    'HF Cow Grotto Cow': 'Grotte de la vache · galerie nord',
    'DMT Rock Red Rupee': 'Grotte du Chant des Tempêtes · six rubis',
    **{f'Death Mountain Remake Rupee {n}': 'Grotte du Chant des Tempêtes · six rubis' for n in range(1, 6)},
    **{f'Zora River {age} Remake Pot {n}': 'Grotte du Chant des Tempêtes'
       for age in ('Child', 'Adult') for n in range(1, 5)},
}
TRAY_TITLES = {
    # Keep grass in the existing container group on the portable map.
    **{name: title for name, title in PIN_TITLES.items() if name not in FIELD_GRASS_LABELS},
    **{name: title for name, (_, title) in GORON_POTS.items()},
    **{name: 'Grotte de la plaine' for name in FIELD_GROTTO},
    **{name: 'Bassin · Tempêtes' for name in FIELD_POOL_CRATES},
    **{name: 'Grotte des Mojo' for name in RANCH_GROTTO},
    'GC Maze Center Chest': 'Coffre central',
    'HF Cow Grotto Cow': 'Grotte · vache',
    'HF Cow Grotto Pot 2': 'Grotte vache · pot',
    'LLR Talons House Pot 1': 'Voir plaine · pot',
}
# Room 17 has two loose pickups beside the puzzle cubes. Only the switch
# pickup requires a return visit. Keep the portable tray grouped.
PIN_TITLES.update({
    'Jabu Jabus Belly Main Remake Crate 1': 'Au sud · objet au sol dès l’entrée',
    'Jabu Jabus Belly Before Boss Remake Crate 1': 'Objet au sol · active l’interrupteur puis reviens',
})

NATIVE_REGIONS = {
    'KokiriForest': 'kokiri', 'LostWood': 'woods', 'SacredForestMeadow': 'meadow',
    'InsideTheDekuTree': 'deku', 'ForestTemple': 'forest', 'HyruleField': 'field',
    'LonLonRanch': 'ranch', 'Market': 'market', 'HyruleCastle': 'castle', 'TimeTemple': 'time', 'TempleOfTime': 'time',
    'KakarikoVillage': 'kakariko', 'Graveyard': 'graveyard', 'DeathMountainTrail': 'trail',
    'GoronCity': 'goron', 'DeathMountainCrater': 'crater', 'DodongoCavern': 'dodongo',
    'FireTemple': 'fire', 'BottomOfTheWell': 'well', 'ShadowTemple': 'shadow',
    'ZoraRiver': 'river', 'ZoraDomain': 'domain', 'ZoraFountain': 'fountain', 'LakeHylia': 'lake',
    'InsideJabuJabuBelly': 'jabu', 'IceCavern': 'ice', 'WaterTemple': 'water',
    'GerudoValley': 'valley', 'GerudoFortress': 'fortress', 'ThievesHideout': 'hideout',
    'HountedWasteland': 'wasteland', 'HauntedWasteland': 'wasteland', 'DesertColossus': 'colossus',
    'SpiritTemple': 'spirit', 'GerudoTrainingGround': 'training', 'InsideGanonCastle': 'ganon',
    'GanonCastle': 'ganon', 'GanonTower': 'ganon', 'DodongoStage': 'dodongo', 'GohmaStage': 'deku',
}


def native_region(name):
    for prefix in sorted(NATIVE_REGIONS, key=len, reverse=True):
        if name.startswith(prefix):
            return NATIVE_REGIONS[prefix]
    return None


def font(size, bold=False):
    choices = (['C:/Windows/Fonts/seguisb.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf']
               if bold else ['C:/Windows/Fonts/segoeui.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'])
    return next((ImageFont.truetype(p, size) for p in choices if Path(p).is_file()), ImageFont.load_default())


def wrapped(draw, text, xy, width, size=17, fill=TEXT, bold=False):
    words = text.split()
    lines, line = [], ''
    f = font(size, bold)
    for word in words:
        candidate = (line + ' ' + word).strip()
        if line and draw.textlength(candidate, font=f) > width:
            lines.append(line)
            line = word
        else:
            line = candidate
    lines.append(line)
    for i, line in enumerate(lines):
        draw.text((xy[0], xy[1] + i*(size+4)), line, font=f, fill=fill)


def section_path(label, category, name):
    return '/'.join((label, category, name))


def display_region(name, region):
    return 'field' if name in FIELD_GROTTO or name in FIELD_POOL_CRATES else region


def section_reference(path):
    label = SECTION_LABELS.get(path.rsplit('/', 1)[-1])
    return {'ref': path, 'name': label} if label else {'ref': path}


def pin_sections(refs):
    by_name = {ref.rsplit('/', 1)[-1]: ref for ref in refs}
    if by_name.keys() <= RANCH_GROTTO.keys():
        return [section_reference(by_name[name]) for name in RANCH_GROTTO if name in by_name]
    return [section_reference(ref) for ref in dict.fromkeys(refs)]


def map_definition(name):
    return {'name': name, 'img': f'images/maps/{name}.png', 'location_size': MARKER_SIZE,
            'location_border_thickness': 2}


def floor_label(minimum, index):
    floor = minimum + index
    return f'Sous-sol {-floor}' if floor < 0 else ('RDC' if floor == 0 else f'Étage {floor}')


def cluster_markers(points):
    """Bound groups to small cells; retain true centers for short leader lines."""
    cells = defaultdict(list)
    for (x, y), refs in sorted(points.items()):
        cells[round(x/MARKER_GAP), round(y/MARKER_GAP)].append(((x, y), refs))
    groups = []
    for cell, entries in sorted(cells.items()):
        anchor = tuple(sum(p[0][i] for p in entries)/len(entries) for i in (0, 1))
        groups.append({'anchor': anchor, 'pos': anchor,
                       'cell': tuple(i*MARKER_GAP for i in cell),
                       'refs': list(dict.fromkeys(ref for _, refs in entries for ref in refs))})
    while True:
        moved = False
        for i, left in enumerate(groups):
            x, y = left['pos']
            for right in groups[i+1:]:
                a, b = right['pos']
                if abs(a - x) < MARKER_GAP and abs(b - y) < MARKER_GAP:
                    left['pos'], right['pos'] = left['cell'], right['cell']
                    moved = True
                    break
            if moved:
                break
        if not moved:
            return [(group['pos'], group['refs'], group['anchor']) for group in groups]


def surface_markers(points, isolated, named_groups=None):
    """Keep puzzle, underground and submerged checks apart from their neighbours."""
    groups = cluster_markers(points)
    separate = list(isolated.items())
    # Nearby actors can be several floors apart or in separate cave branches.
    for rows in (named_groups or {}).values():
        midpoint = tuple(sum(pos[i] for pos, _ in rows) / len(rows) for i in (0, 1))
        separate.append((midpoint, [ref for _, ref in rows]))
    for (x, y), refs in separate:
        # A displaced marker gets a leader to the measured position below.
        def free(a, b):
            # PopTracker renders integer pixels. A subpixel offset between a
            # cave entrance and its surface rocks should not swap the branches.
            return (PLOT[0] <= a <= PLOT[0] + PLOT[2] and PLOT[1] <= b <= PLOT[1] + PLOT[3]
                    and all(abs(round(a) - round(u)) >= MARKER_GAP or abs(round(b) - round(v)) >= MARKER_GAP
                            for (u, v), _, _ in groups))

        candidates = ((x + dx, y + dy) for d in range(0, max(PLOT[2:]), MARKER_GAP // 2)
                      for dx, dy in ((0, -d), (0, d), (-d, 0), (d, 0)))
        pos = next((p for p in candidates if free(*p)), (x, y))
        groups.append((pos, refs, (x, y)))
    return groups


def tray_slots(draw, categories):
    slots, column, row = [], 0, 0
    for category, refs in categories:
        text = f'{category} ({len(refs)})'
        size = 22
        if draw.textlength(text, font=font(size)) > 237:
            size = 21
        span = 2 if draw.textlength(text, font=font(size)) > 237 else 1
        if column + span > 4:
            column, row = 0, row + 1
        width = 285*span - 48
        suffix = f' ({len(refs)})'
        label = category
        while label and draw.textlength(label + suffix, font=font(size)) > width:
            label = label[:-1]
            suffix = f'… ({len(refs)})'
        slots.append({'category': category, 'refs': refs, 'label': label + suffix,
                      'size': size, 'span': span, 'column': column, 'row': row,
                      'width': width})
        column += span
        if column == 4:
            column, row = 0, row + 1
    rows = max((s['row'] for s in slots), default=0) + 1
    for slot in slots:
        slot['x'] = 55 + slot['column']*285
        slot['y'] = 931 + slot['row']*46 if rows <= 2 else 925 + slot['row']*34
    return slots


def render_shape(image, shapes, floor):
    """Original geometry symbols from the locally measured actor occupancy grid."""
    shape = next((s for s in shapes if s.get('floor') == floor), None)
    if not shape:
        shape = next((s for s in shapes if s.get('floor') is None), None)
    rows = (shape or {}).get('rows') or []
    if not rows:
        return False
    height, width = len(rows), len(rows[0])*4
    mask = Image.new('L', (width, height))
    pixels = mask.load()
    for y, row in enumerate(rows):
        for x in range(width):
            if int(row[x//4], 16) & (8 >> (x % 4)):
                pixels[x, y] = 255
    # Join nearby landmarks, preserving isolated islands rather than a false route.
    mask = mask.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(3))
    mask = mask.resize(PLOT[2:], Image.Resampling.LANCZOS)
    mask = mask.filter(ImageFilter.GaussianBlur(2))
    outline = mask.filter(ImageFilter.MaxFilter(7))
    image.paste(EDGE, PLOT[:2], outline)
    image.paste(LAND, PLOT[:2], mask)
    return True


def draw_surface(pack, name, label, subtitle, native_map=None, floor=None):
    image = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(image)
    d.text((40, 24), label, font=font(30, True), fill=TEXT)
    d.text((41, 66), subtitle, font=font(17), fill=GOLD)
    x, y, w, h = PLOT
    for gx in range(x, x+w+1, 100):
        d.line((gx, y, gx, y+h), fill='#1a2b35')
    for gy in range(y, y+h+1, 100):
        d.line((x, gy, x+w, gy), fill='#1a2b35')
    artwork = None
    if native_map:
        arts = native_map.get('art') or []
        index = floor if floor is not None else 0
        if 0 <= index < len(arts) and arts[index] and Path(arts[index]).is_file():
            artwork = Path(arts[index])
    if artwork:
        with Image.open(artwork) as source:
            layer = source.convert('RGBA').resize((w, h), Image.Resampling.LANCZOS)
        image.paste(layer, (x, y), layer)
    elif native_map:
        shapes = native_map.get('shapes') or []
        if render_shape(image, shapes, floor):
            d.text((x+12, y+12), 'Repères mesurés · fond du plan indisponible', font=font(15), fill=MUTED)
        else:
            d.text((x+25, y+h//2), 'Positions mesurées dans ce lieu', font=font(25), fill=MUTED)
    else:
        wrapped(d, 'Le plan de ce lieu se construit depuis les fichiers du jeu.',
                (x+140, y+260), 740, size=28, fill=TEXT)
        wrapped(d, 'Lance le raccourci OoT Remake - PopTracker pour charger les plans locaux. '
                'Les checks restent disponibles dans les repères ci-dessous.',
                (x+140, y+350), 740, size=20, fill=MUTED)
    d.rounded_rectangle((24, 850, W-24, 1020), radius=14, outline=EDGE, width=2)
    d.text((42, 860), 'À SITUER OU SUR UN AUTRE PLAN', font=font(15, True), fill=GOLD)
    d.text((42, 886), 'Sans position précise ici ; « Voir » indique le plan où le repère est placé. Survole les carrés.',
           font=font(15), fill=MUTED)
    d.text((40, 1022), 'Repères proches regroupés : survole un carré pour voir ses checks. Les filtres peuvent en masquer.',
           font=font(14), fill=MUTED)
    image.save(pack/f'images/maps/{name}.png')


def overview(pack, regions):
    """Original network navigation drawing; coordinates here are illustrative."""
    positions = {
        'field': (540, 535), 'ranch': (555, 655), 'lake': (530, 865), 'water': (735, 920),
        'market': (510, 355), 'castle': (475, 215), 'time': (625, 290), 'ganon': (320, 175),
        'kokiri': (890, 670), 'woods': (1000, 545), 'meadow': (1025, 400), 'deku': (1040, 800), 'forest': (1085, 280),
        'kakariko': (745, 365), 'graveyard': (880, 300), 'well': (745, 460), 'shadow': (970, 230),
        'trail': (720, 230), 'goron': (650, 100), 'crater': (825, 100), 'dodongo': (595, 190), 'fire': (975, 95),
        'river': (820, 560), 'domain': (1030, 175), 'fountain': (1110, 120), 'jabu': (1120, 45), 'ice': (1110, 335),
        'valley': (280, 680), 'fortress': (230, 475), 'hideout': (360, 410), 'training': (180, 600),
        'wasteland': (140, 320), 'colossus': (115, 165), 'spirit': (180, 70),
    }
    links = [('field','market'),('market','castle'),('market','time'),('castle','ganon'),('field','ranch'),
             ('field','lake'),('lake','water'),('field','kokiri'),('kokiri','deku'),('kokiri','woods'),
             ('woods','meadow'),('meadow','forest'),('field','kakariko'),('kakariko','graveyard'),
             ('graveyard','shadow'),('kakariko','well'),('kakariko','trail'),('trail','goron'),
             ('trail','dodongo'),('goron','crater'),('crater','fire'),('field','river'),('river','domain'),
             ('domain','fountain'),('fountain','jabu'),('fountain','ice'),('field','valley'),
             ('valley','fortress'),('fortress','hideout'),('fortress','training'),('fortress','wasteland'),
             ('wasteland','colossus'),('colossus','spirit')]
    image = Image.new('RGB', (1200, 1180), BG)
    d = ImageDraw.Draw(image)
    d.text((38, 20), 'HYRULE · RÉSEAU DES LIEUX', font=font(29, True), fill=TEXT)
    d.text((39, 62), 'Vue de navigation schématique · ouvre les onglets pour consulter les plans détaillés.', font=font(16), fill=MUTED)
    # Leave the top 100 pixels for the title; use uniform original network spacing.
    positions = {key: (int(40+x*.94), int(115+y*.96)) for key,(x,y) in positions.items()}
    for left,right in links:
        d.line((*positions[left], *positions[right]), fill='#42666b', width=4)
    for rid,label,_,_ in regions:
        x,y = positions[rid]
        d.ellipse((x-18,y-18,x+18,y+18), fill=LAND, outline=GOLD, width=2)
        wrapped(d, label, (max(12,x-66), y+25), 145, size=15, bold=True)
    d.text((40, 1128), 'Un lieu sans carré reste sur la carte : aucun check sélectionné ou filtre actif.', font=font(16), fill=MUTED)
    image.save(pack/'images/maps/hyrule.png')
    return positions


def render_maps(pack, grouped, regions, native=None):
    (pack/'images/maps').mkdir(parents=True, exist_ok=True)
    maps = [map_definition('hyrule')]
    points = overview(pack, regions)
    native = native or {'maps': [], 'locations': {}}
    all_maps = native.get('maps') or []
    # Accept both the scanner's by-map shape payload and its top-level form.
    for m in all_maps:
        if 'shapes' not in m:
            m['shapes'] = [s for s in native.get('shapes',[]) if s.get('map') == m['id']]
    marker_nodes, views, info = {}, {}, {}
    labels = {rid: label for rid, label, _, _ in regions}
    source_rows = [(name, ident, category, display_region(name, rid), label)
                   for rid, label, _, _ in regions
                   for category, rows in grouped[rid].items()
                   for name, ident, _, _ in rows]
    supported_global = {(m['id'], fi if (m.get('floors') or {}).get('ys') else None)
                        for m in all_maps if native_region(m['id']) in labels
                        for fi in range(max(1, len((m.get('floors') or {}).get('ys') or [])))}

    def valid_pin(pin):
        u, v = pin.get('u'), pin.get('v')
        return ((pin.get('map'), pin.get('floor')) in supported_global
                and not pin.get('tray') and isinstance(u, (int, float))
                and isinstance(v, (int, float)) and math.isfinite(u) and math.isfinite(v)
                and 0 <= u <= 1 and 0 <= v <= 1)

    placements_by_name = {name: [p for p in native.get('locations', {}).get(name, []) if valid_pin(p)]
                          for name, _, _, _, _ in source_rows}
    for rid,label,_,_ in regions:
        candidates = [m for m in all_maps if native_region(m['id']) == rid]
        # A hideout uses the fortress interior plan when the native menu shares it.
        if not candidates and rid == 'hideout':
            candidates = [m for m in all_maps if native_region(m['id']) == 'fortress']
        candidates.sort(key=lambda m:(m.get('age') or '', m['id']))
        if not candidates:
            candidates = [None]
        surfaces, surface_for = [], {}
        for mi,m in enumerate(candidates):
            fs = (m or {}).get('floors') or {}
            ys = fs.get('ys') or []
            n = max(1,len(ys))
            for fi in range(n):
                floor = fi if ys else None
                suffix = f'__{mi}_{fi}'
                sid = rid if len(candidates)==1 and n==1 else rid+suffix
                flabel = floor_label(fs.get('min',0),fi) if ys else ''
                age = (m or {}).get('age')
                age_label = {'child':'Enfant','adult':'Adulte'}.get(age,'')
                title = ' · '.join(x for x in [age_label,flabel] if x) or 'Plan'
                if len(candidates)>1 and not age_label:
                    native_id = (m or {}).get('id','')
                    if native_id.endswith('Stage'):
                        title = 'Salle du boss'
                    elif rid == 'ganon':
                        title = ' · '.join(x for x in [('Intérieur' if native_id.startswith('Inside') else 'Extérieur'),flabel] if x)
                    else:
                        title = flabel or ('Plan' if mi == 0 else f'Annexe {mi+1}')
                surfaces.append({'id':sid,'map':m,'floor':floor,'title':title, 'age':age,
                                 'native_floor':fs.get('min',0)+fi if ys else None})
                if m:
                    surface_for[m['id'],floor] = sid
                draw_surface(pack,sid,label,' · '.join(x for x in ['PLAN DU LIEU',age_label,flabel] if x),m,floor)
                maps.append(map_definition(sid))
        surfaces.sort(key=lambda s:({'child': 0, 'adult': 1}.get(s['age'], 2),
                                    (s['map'] or {}).get('id', ''), s['floor'] or 0))
        supported = {(s['map']['id'], s['floor']) for s in surfaces if s['map']}
        # AP names describe the original game's regions. The remake can place
        # the same reward in another physical area; its section identity stays
        # canonical while its geographical marker follows the measured actor.
        regional_rows = [row for row in source_rows if row[3] == rid or any(
            native_region(p['map']) == rid for p in placements_by_name[row[0]])]
        nodes = []
        pin_count = 0
        positioned, unpositioned, elsewhere, map_refs = set(), set(), set(), set()
        for surface in surfaces:
            sid = surface['id']
            geo = defaultdict(list)
            isolated = defaultdict(list)
            named_groups = defaultdict(list)
            tray = defaultdict(list)
            leaders = []
            for name,ident,category,owner,owner_label in regional_rows:
                if surface['age'] == 'child' and (name in ADULT_ONLY or name.startswith('Graveyard Dampe Race ')):
                    continue
                placements = placements_by_name[name]
                reference = section_path(owner_label, category, name)
                placed = False
                for p in placements:
                    if not surface['map'] or p.get('map') != surface['map']['id']:
                        continue
                    if p.get('floor') != surface['floor']:
                        continue
                    u,v = p.get('u'),p.get('v')
                    if p.get('tray') or not isinstance(u,(int,float)) or not isinstance(v,(int,float)):
                        continue
                    if not (math.isfinite(u) and math.isfinite(v) and 0 <= u <= 1 and 0 <= v <= 1):
                        continue
                    x,y = PLOT[0]+u*PLOT[2], PLOT[1]+v*PLOT[3]
                    key = (x, y)
                    if name in GROUPED_TITLES:
                        named_groups[GROUPED_TITLES[name]].append((key, reference))
                    elif name in SKULL_CRATES or name == 'GC Maze Center Chest' or p.get('provenance') == 'grotto_entrance':
                        isolated[key].append(reference)
                    else:
                        geo[key].append(reference)
                    map_refs.add(reference)
                    placed = True
                    positioned.add(name)
                # Keep a canonical-region reference for discoverability, but
                # distinguish a known position on another map from missing data.
                has_any_position = any((p['map'], p.get('floor')) in supported for p in placements)
                if owner == rid and not placed and not has_any_position:
                    if placements:
                        destinations = sorted({labels[native_region(p['map'])] for p in placements})
                        tray['Voir ' + ' / '.join(destinations)].append(reference)
                        elsewhere.add(name)
                    else:
                        tray[TRAY_TITLES.get(name, category)].append(reference)
                        unpositioned.add(name)
                    map_refs.add(reference)
            for (x,y),refs,anchor in surface_markers(geo, isolated, named_groups):
                pin_count += 1
                # Keep the canonical section paths (and saved progress) intact.
                titles = {PIN_TITLES.get(ref.rsplit('/', 1)[-1]) for ref in refs}
                title = next(iter(titles)) if len(titles) == 1 else None
                # PopTracker 0.36 silently replaces JSON floats with zero.
                pin = {'map':sid,'x':int(round(x)),'y':int(round(y))}
                label_pin = f'Repère {sid} {len(nodes)+1}'
                if title:
                    pin['size'] = 23
                    label_pin = f"{title} · {surface['title']}"
                    if any(node['name'] == label_pin for node in nodes):
                        label_pin += f' · {len(nodes)+1}'
                nodes.append({'name':label_pin,
                              'map_locations':[pin],
                              'sections':pin_sections(refs)})
                if math.dist((x,y),anchor)>1:
                    leaders.append(((x,y),anchor))
            with Image.open(pack/f'images/maps/{sid}.png') as bitmap:
                bitmap = bitmap.convert('RGB')
            d = ImageDraw.Draw(bitmap)
            for point,anchor in leaders:
                d.line((*point,*anchor),fill=GOLD,width=2)
                d.ellipse((anchor[0]-2,anchor[1]-2,anchor[0]+2,anchor[1]+2),fill=GOLD)
            for ti,slot in enumerate(tray_slots(d,sorted(tray.items()))):
                x,y,refs = slot['x'],slot['y'],slot['refs']
                d.rounded_rectangle((x-12,y-15,x+slot['span']*285-30,y+22),radius=6,fill='#1c2b37',outline=EDGE)
                d.text((x+18,y-11),slot['label'],font=font(slot['size']),fill=TEXT)
                node_name = (f"Hors plan {sid} · {slot['category']}" if slot['category'].startswith('Voir ')
                             else f'À situer {sid} {ti+1}')
                nodes.append({'name':node_name,
                              'map_locations':[{'map':sid,'x':x,'y':y,'size':18}],
                              'sections':pin_sections(refs)})
            if not tray:
                d.text((55, 938), 'Tous les checks de ce lieu ont un repère géographique.',
                       font=font(18), fill=MUTED)
            bitmap.save(pack/f'images/maps/{sid}.png')
        marker_nodes[rid] = nodes
        status = {'type':'item','item':'ootrr_region_status_'+rid,'item_size':'420,26','margin':'4,0'}
        if len(surfaces)==1:
            content = {'type':'map','maps':[surfaces[0]['id']]}
        else:
            content = {'type':'tabbed','tabs':[{'title':(label+' · '+s['title'] if s['age'] else s['title']),
                        'content':{'type':'map','maps':[s['id']]}} for s in surfaces]}
        views[rid] = {'type':'array','orientation':'vertical','content':[status,content]}
        age_tabs = {}
        for s in surfaces:
            if s['age'] and s['age'] not in age_tabs:
                age_tabs[s['age']] = label+' · '+s['title']
        info[rid] = {'map':surfaces[0]['id'],'age_tabs':age_tabs,
                     'surfaces':len(surfaces),'positioned':pin_count,
                     'positioned_locations':len(positioned),'unpositioned_locations':len(unpositioned),
                     'elsewhere_locations':len(elsewhere),'map_refs':sorted(map_refs),
                     'surface_tabs':[{'map':s['map']['id'] if s['map'] else None,
                         'floor':s['floor'],'native_floor':s['native_floor'],'age':s['age'],
                         'title':label+' · '+s['title'] if s['age'] else s['title']} for s in surfaces]}
    return maps,points,marker_nodes,views,info
