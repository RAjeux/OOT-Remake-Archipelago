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
    source_rows = [(name, ident, category, rid, label)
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
        positioned, unpositioned, elsewhere, map_refs = set(), set(), set(), set()
        for surface in surfaces:
            sid = surface['id']
            geo = defaultdict(list)
            tray = defaultdict(list)
            leaders = []
            for name,ident,category,owner,owner_label in regional_rows:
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
                        tray[category].append(reference)
                        unpositioned.add(name)
                    map_refs.add(reference)
            for (x,y),refs,anchor in cluster_markers(geo):
                nodes.append({'name':f'Repère {sid} {len(nodes)+1}',
                              # PopTracker 0.36's to_int rejects JSON floats and
                              # silently substitutes zero, even for 123.0.
                              'map_locations':[{'map':sid,'x':int(round(x)),'y':int(round(y))}],
                              'sections':[{'ref':ref} for ref in dict.fromkeys(refs)]})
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
                              'sections':[{'ref':ref} for ref in refs]})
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
                     'surfaces':len(surfaces),'positioned':sum(1 for n in nodes if n['name'].startswith('Repère')),
                     'positioned_locations':len(positioned),'unpositioned_locations':len(unpositioned),
                     'elsewhere_locations':len(elsewhere),'map_refs':sorted(map_refs),
                     'surface_tabs':[{'map':s['map']['id'] if s['map'] else None,
                         'floor':s['floor'],'native_floor':s['native_floor'],'age':s['age'],
                         'title':label+' · '+s['title'] if s['age'] else s['title']} for s in surfaces]}
    return maps,points,marker_nodes,views,info
