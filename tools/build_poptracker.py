"""Build the native OoT Remake PopTracker catalogue and original artwork."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import shutil
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
from ootrr_triforce.catalog import ITEM_DATA, ITEM_IDS, LOCATION_IDS
from ootrr_triforce.network_catalog import SOURCES
from ootrr_triforce.well_water import LEFT as WELL_SIDE
from ootrr_triforce.item_names import item_name
from PIL import Image, ImageDraw, ImageFont, ImageOps
from poptracker_maps import ADULT_ONLY, display_region, render_maps, section_reference
from poptracker_ui import SHORT_TABS, build_ui

REGIONS = [
    ("kokiri", "Forêt Kokiri", "Kokiri Forest", "Forêt"),
    ("woods", "Bois Perdus", "Lost Woods", "Forêt"),
    ("meadow", "Bosquet Sacré", "Sacred Forest Meadow", "Forêt"),
    ("deku", "Arbre Mojo", "Deku Tree", "Forêt"),
    ("forest", "Temple de la Forêt", "Forest Temple", "Forêt"),
    ("field", "Plaine d’Hyrule", "Hyrule Field", "Centre"),
    ("ranch", "Ranch Lon Lon", "Lon Lon Ranch", "Centre"),
    ("market", "Place du Marché", "Market", "Centre"),
    ("castle", "Château d’Hyrule", "Hyrule Castle", "Centre"),
    ("time", "Temple du Temps", "Temple of Time", "Centre"),
    ("kakariko", "Cocorico", "Kakariko Village", "Montagne"),
    ("graveyard", "Cimetière", "Graveyard", "Montagne"),
    ("trail", "Mont Péril", "Death Mountain Trail", "Montagne"),
    ("goron", "Village Goron", "Goron City", "Montagne"),
    ("crater", "Cratère du Péril", "Death Mountain Crater", "Montagne"),
    ("dodongo", "Caverne Dodongo", "Dodongos Cavern", "Montagne"),
    ("fire", "Temple du Feu", "Fire Temple", "Montagne"),
    ("well", "Fond du Puits", "Bottom of the Well", "Montagne"),
    ("shadow", "Temple de l’Ombre", "Shadow Temple", "Montagne"),
    ("river", "Rivière Zora", "Zora River", "Zora"),
    ("domain", "Domaine Zora", "Zoras Domain", "Zora"),
    ("fountain", "Fontaine Zora", "Zoras Fountain", "Zora"),
    ("lake", "Lac Hylia", "Lake Hylia", "Zora"),
    ("jabu", "Ventre de Jabu-Jabu", "Jabu Jabus Belly", "Zora"),
    ("ice", "Caverne Polaire", "Ice Cavern", "Zora"),
    ("water", "Temple de l’Eau", "Water Temple", "Zora"),
    ("valley", "Vallée Gerudo", "Gerudo Valley", "Gerudo"),
    ("fortress", "Forteresse Gerudo", "Gerudo Fortress", "Gerudo"),
    ("hideout", "Repaire des voleurs", "Thieves Hideout", "Gerudo"),
    ("wasteland", "Désert Hanté", "Haunted Wasteland", "Gerudo"),
    ("colossus", "Colosse du Désert", "Desert Colossus", "Gerudo"),
    ("spirit", "Temple de l’Esprit", "Spirit Temple", "Gerudo"),
    ("training", "Gymnase Gerudo", "Gerudo Training Ground", "Gerudo"),
    ("ganon", "Château de Ganon", "Ganons Castle", "Ganon"),
]
PREFIXES = {"KF ": "kokiri", "LW ": "woods", "SFM ": "meadow", "HF ": "field",
    "LLR ": "ranch", "Market ": "market", "HC ": "castle", "ToT ": "time",
    "Kak ": "kakariko", "Graveyard ": "graveyard", "DMT ": "trail", "GC ": "goron",
    "DMC ": "crater", "ZR ": "river", "ZD ": "domain", "ZF ": "fountain",
    "LH ": "lake", "GV ": "valley", "GF ": "fortress", "Hideout ": "hideout",
    "Wasteland ": "wasteland", "Colossus ": "colossus", "OGC ": "ganon",
    "Ganons Tower ": "ganon", "Deku Theater ": "woods", "Death Mountain ": "trail",
    "Adult Spirit Temple ": "spirit", "Child Spirit Temple ": "spirit"}
SPECIAL = {"Queen Gohma": "deku", "King Dodongo": "dodongo", "Barinade": "jabu",
    "Phantom Ganon": "forest", "Volvagia": "fire", "Morpha": "water", "Bongo Bongo": "shadow",
    "Twinrova": "spirit", "Song from Saria": "meadow", "Song from Malon": "ranch",
    "Song from Impa": "castle", "Song from Ocarina of Time": "field",
    "Song from Windmill": "kakariko", "Song from Composer Grave": "graveyard", "Song from Royal Familys Tomb": "graveyard",
    "Sheik in Forest": "meadow", "Sheik in Crater": "crater", "Sheik in Ice Cavern": "ice",
    "Sheik at Colossus": "colossus", "Sheik in Kakariko": "kakariko", "Sheik at Temple": "time",
    "ToT Master Sword": "time"}
CATEGORIES = {
    "chest": ("chests", "Coffres"), "gs": ("skulls", "Skulltulas"),
    "song": ("songs", "Chants"), "minigame": ("games", "Mini-jeux"),
    "heart": ("ground", "Objets au sol"), "freestanding": ("ground", "Objets au sol"),
    "bossheart": ("bosses", "Boss et récompenses"), "dungeon_reward": ("bosses", "Boss et récompenses"),
    "shelf": ("purchases", "Achats"), "shop": ("purchases", "Achats"),
    "scrub_sale": ("purchases", "Achats"), "scrub_menu": ("purchases", "Achats"),
    "potion_shop": ("purchases", "Achats"),
}
CONTAINERS = {"pot", "flying_pot", "crate", "rock", "grass", "beehive"}
BG, PANEL, EDGE, TEXT, MUTED, GOLD, TEAL = "#101b25", "#1c2b37", "#344c5a", "#e7e4d8", "#9baeb7", "#e7bf6b", "#65c6b8"


def canonical(value):
    return re.sub(r"[^a-z0-9]", "", value.lower())


def region_for(name, metadata, native):
    if name in SPECIAL:
        return SPECIAL[name]
    area = metadata.get("area") or native.get(name, {}).get("area")
    if area:
        area = canonical(area)
        for rid, _, english, _ in REGIONS:
            if canonical(english) == area:
                return rid
        aliases = {"gerudosfortress": "fortress", "ganonstower": "ganon", "jabuJabusbelly".lower(): "jabu"}
        if area in aliases:
            return aliases[area]
    for prefix, rid in PREFIXES.items():
        if name.startswith(prefix):
            return rid
    for rid, _, english, _ in sorted(REGIONS, key=lambda row: -len(row[2])):
        if canonical(name).startswith(canonical(english)):
            return rid
    raise ValueError("Unmapped region: " + name)


def font(size, bold=False):
    for name in (["C:/Windows/Fonts/seguisb.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"] if bold else
                 ["C:/Windows/Fonts/segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]):
        if Path(name).is_file():
            return ImageFont.truetype(name, size)
    return ImageFont.load_default()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def centred(draw, xy, text, size, color=TEXT, bold=False):
    draw.text(xy, text, font=font(size, bold), fill=color, anchor="mm")


def icon(path, name, accent=TEAL):
    """Original geometric symbols; no game sprites or extracted assets."""
    im = Image.new("RGBA", (96, 96), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.rounded_rectangle((4, 4, 92, 92), radius=20, fill=PANEL, outline=EDGE, width=2)
    n = name.lower(); a = accent
    if "sword" in n:
        d.polygon([(43, 61), (43, 24), (48, 12), (53, 24), (53, 61)], fill="#d9e8ed")
        d.line((48, 25, 48, 61), fill=a, width=3); d.rounded_rectangle((28, 59, 68, 66), radius=3, fill=GOLD)
        d.rectangle((43, 66, 53, 80), fill=a); d.ellipse((41, 79, 55, 85), fill=GOLD)
    elif "shield" in n:
        d.polygon([(23, 24), (48, 16), (73, 24), (68, 61), (48, 82), (28, 61)], fill=a, outline=GOLD, width=3)
        d.polygon([(48, 32), (35, 57), (61, 57)], fill=GOLD)
    elif "ocarina" in n:
        d.ellipse((20, 33, 75, 67), fill="#6aa6db"); d.polygon([(58, 38), (76, 19), (83, 25), (72, 49)], fill="#6aa6db")
        for x, y in [(33, 45), (46, 43), (59, 46), (40, 56), (54, 57)]:d.ellipse((x-3, y-3, x+3, y+3), fill=BG)
    elif "slingshot" in n:
        d.line([(48, 80), (48, 47), (25, 21)], fill=GOLD, width=11); d.line((48, 47, 72, 21), fill=GOLD, width=11)
        d.line([(25, 21), (48, 35), (72, 21)], fill="#d9e8ed", width=3)
    elif "boomerang" in n:
        d.line([(18, 30), (49, 56), (79, 27)], fill=GOLD, width=15);d.line([(18, 30), (49, 56), (79, 27)], fill="#b87b41", width=4)
    elif "bomb" in n and "bag" not in n:
        d.ellipse((23, 34, 73, 82), fill="#466aa8", outline="#9bbae9", width=3);d.line([(48, 35), (48, 21), (63, 17)], fill=GOLD, width=4)
        d.line((66, 11, 72, 5), fill="#ec9b62", width=4)
    elif "bow" in n or "quiver" in n:
        d.arc((12, 12, 76, 84), -85, 85, fill=GOLD, width=7);d.line((47, 13, 47, 83), fill=TEXT, width=2)
        d.line((20, 48, 81, 48), fill=a, width=4);d.polygon([(83, 48), (71, 41), (71, 55)], fill=a)
    elif "hookshot" in n:
        d.rounded_rectangle((28, 47, 68, 79), radius=7, fill="#608eaa");d.line((48, 47, 48, 21), fill=TEXT, width=5)
        d.arc((30, 12, 63, 43), 180, 350, fill=TEXT, width=5)
    elif "bag" in n or "wallet" in n:
        d.rounded_rectangle((24, 32, 72, 81), radius=15, fill="#b58d57", outline=GOLD, width=3)
        d.polygon([(32, 34), (27, 16), (69, 16), (64, 34)], fill="#b58d57", outline=GOLD)
        d.line((27, 33, 69, 33), fill=TEXT, width=4)
        if "bomb" in n:d.ellipse((36, 45, 60, 69), fill="#405d91");d.line((48, 45, 54, 39), fill=TEXT, width=3)
        else:d.polygon([(48, 43), (58, 55), (48, 69), (38, 55)], fill=TEAL)
    elif "strength" in n:
        d.rounded_rectangle((29, 38, 69, 73),radius=8,fill=GOLD)
        for x,y in [(27,28),(38,21),(49,19),(60,24)]:d.rounded_rectangle((x,y,x+10,53),radius=4,fill=GOLD,outline=PANEL,width=2)
        d.polygon([(31,44),(18,37),(14,45),(27,65)],fill=GOLD);d.rectangle((34,73,64,83),fill=a)
    elif "magic meter" in n:
        d.rounded_rectangle((21,35,75,60),radius=12,outline=GOLD,width=4);d.rounded_rectangle((27,41,66,54),radius=5,fill=TEAL)
        d.line((48,14,48,26),fill=GOLD,width=3);d.line((42,20,54,20),fill=GOLD,width=3)
    elif "dins fire" in n:
        d.polygon([(48,14),(59,42),(70,33),(73,66),(59,80),(36,80),(22,63),(31,39),(36,53)],fill="#d48170")
        d.polygon([(49,41),(62,65),(53,76),(42,76),(35,65)],fill=GOLD)
    elif "farores wind" in n:
        d.arc((20,18,77,76),20,320,fill=TEAL,width=5);d.arc((30,29,67,65),55,320,fill=TEAL,width=4)
        d.polygon([(74,27),(85,31),(80,16)],fill=TEAL)
    elif "nayrus love" in n:
        d.polygon([(48,15),(72,39),(63,70),(48,83),(33,70),(24,39)],outline="#aab7ec",fill="#54638e",width=3)
        d.polygon([(48,30),(59,49),(48,68),(37,49)],fill="#aab7ec")
    elif "arrows" in n:
        d.line((25,76,68,25),fill=TEXT,width=5);d.polygon([(75,17),(68,43),(52,29)],fill=a)
        d.line((27,63,18,66,22,78,35,80),fill=GOLD,width=3)
    elif "membership card" in n:
        d.rounded_rectangle((18,28,78,71),radius=6,fill=GOLD);d.ellipse((25,36,43,54),fill=PANEL)
        d.line((51,40,69,40),fill=PANEL,width=3);d.line((51,49,69,49),fill=PANEL,width=3);d.line((26,61,69,61),fill=PANEL,width=3)
    elif "hammer" in n:
        d.line((48, 78, 48, 36), fill=GOLD, width=8);d.rounded_rectangle((19, 20, 77, 43), radius=4, fill="#b2bdc7", outline=EDGE, width=3)
    elif "lens" in n:
        d.ellipse((17, 26, 79, 65), outline="#c19bde", width=5);d.ellipse((37, 32, 59, 58), fill="#c19bde");d.line((65, 66, 80, 84), fill=GOLD, width=8)
    elif "bottle" in n or "potion" in n:
        d.rounded_rectangle((32, 32, 64, 81), radius=10, outline=TEXT, width=3);d.rectangle((40, 18, 56, 35), fill=PANEL, outline=TEXT, width=3)
        d.rectangle((38, 13, 58, 22), fill=GOLD);d.rounded_rectangle((36, 54, 60, 76), radius=5, fill=a)
    elif any(x in n for x in ["song", "lullaby", "serenade", "minuet", "bolero", "requiem", "nocturne", "prelude"]):
        d.line((42, 68, 42, 25, 71, 18, 71, 58), fill=a, width=5);d.ellipse((25, 62, 44, 77), fill=a);d.ellipse((55, 52, 73, 66), fill=a)
    elif "key" in n:
        d.ellipse((20, 21, 49, 50), outline=GOLD, width=6);d.line((43, 45, 73, 76), fill=GOLD, width=7)
        d.line((61, 63, 68, 56), fill=GOLD, width=5);d.line((70, 72, 77, 65), fill=GOLD, width=5)
    elif "token" in n:
        d.ellipse((28, 29, 68, 74), fill=GOLD);d.ellipse((32, 17, 64, 44), fill=GOLD)
        for y in [36, 48, 60]:d.line((15, y-8, 30, y, 15, y+9), fill=GOLD, width=3);d.line((81, y-8, 66, y, 81, y+9), fill=GOLD, width=3)
        d.ellipse((37, 27, 43, 34), fill=BG);d.ellipse((53, 27, 59, 34), fill=BG)
    elif "tunic" in n:
        d.polygon([(30, 20), (41, 20), (48, 29), (55, 20), (66, 20), (83, 42), (68, 52), (63, 43), (66, 80), (30, 80), (33, 43), (28, 52), (13, 42)], fill=a)
        d.line((31, 59, 65, 59), fill=GOLD, width=6)
    elif "boot" in n:
        for dx in [0, 31]:d.polygon([(20+dx, 22), (40+dx, 22), (40+dx, 59), (49+dx, 68), (49+dx, 79), (18+dx, 79), (18+dx, 64)], fill=a, outline=GOLD, width=2)
    elif "stone" in n or "ruby" in n or "sapphire" in n or "emerald" in n or "scale" in n:
        d.polygon([(48, 15), (74, 39), (62, 73), (34, 73), (22, 39)], fill=a, outline=GOLD, width=3)
        d.line((48, 15, 48, 73), fill=TEXT, width=2);d.line((22, 39, 74, 39), fill=TEXT, width=2)
    elif "heart" in n:
        d.ellipse((21, 22, 50, 52), fill="#db7a80");d.ellipse((46, 22, 75, 52), fill="#db7a80");d.polygon([(22, 40), (74, 40), (48, 77)], fill="#db7a80")
    elif "medallion" in n:
        d.ellipse((18, 18, 78, 78), fill=a, outline=GOLD, width=4);d.polygon([(48, 29), (64, 61), (32, 61)], outline=TEXT, fill=None, width=3)
    elif 'mask' in n:
        d.rounded_rectangle((22, 22, 74, 74), radius=20, fill=a, outline=GOLD, width=3)
        d.ellipse((30, 37, 42, 49), fill=BG);d.ellipse((54, 37, 66, 49), fill=BG)
        d.line((38, 61, 58, 61), fill=BG, width=3)
    elif 'egg' in n:
        d.ellipse((29, 18, 68, 80), fill='#e9dcb6', outline=GOLD, width=3)
        d.line((33, 54, 41, 46, 49, 56, 59, 47, 65, 53), fill=a, width=3)
    elif 'bean' in n:
        d.ellipse((24, 21, 64, 77), fill=TEAL, outline=GOLD, width=3)
        d.arc((25, 30, 69, 72), 70, 260, fill=TEXT, width=3)
    else:
        initials = "".join(w[0] for w in re.findall(r"[A-Za-z]+", name)[:2]).upper()
        centred(d, (48, 47), initials, 27, a, True)
    item_badges(im, name, a)
    path.parent.mkdir(parents=True, exist_ok=True);im.save(path)


def item_badges(image, name, accent=TEAL):
    """Keep shared keys and song tiles identifiable at small inventory sizes."""
    d = ImageDraw.Draw(image)
    labels = {'Zeldas Lullaby': 'ZL', 'Eponas Song': 'ÉP', 'Sarias Song': 'SA', 'Suns Song': 'SO',
        'Song of Time': 'TE', 'Song of Storms': 'TP', 'Minuet of Forest': 'ME', 'Bolero of Fire': 'BO',
        'Serenade of Water': 'SE', 'Requiem of Spirit': 'RE', 'Nocturne of Shadow': 'NO', 'Prelude of Light': 'PR'}
    badge = labels.get(name)
    if name.startswith(('Small Key (', 'Boss Key (', 'Map (', 'Compass (')):
        badge = {'Forest Temple':'FO','Fire Temple':'FE','Water Temple':'EA','Shadow Temple':'OM',
            'Spirit Temple':'ES','Ganons Castle':'GA','Bottom of the Well':'PU','Gerudo Training Ground':'GY',
            'Deku Tree':'MO','Dodongos Cavern':'DO','Jabu Jabus Belly':'JA','Ice Cavern':'PO'}.get(name.split('(',1)[1].rstrip(')'))
    if badge:
        d.rounded_rectangle((8, 65, 54, 89), radius=5, fill=BG, outline=accent, width=1)
        centred(d, (31, 76), badge, 19, TEXT, True)


def native_item_icon(path, source, name, tier=None):
    """Frame an icon read from this player's game without changing its colors."""
    with Image.open(source) as image:
        image = image.convert('RGBA')
    bounds = image.getchannel('A').getbbox()
    if bounds is None:
        raise ValueError(f'Empty native item icon: {name}')
    image = ImageOps.contain(image.crop(bounds), (82, 82), Image.Resampling.LANCZOS)
    tile = Image.new('RGBA', (96, 96))
    draw = ImageDraw.Draw(tile)
    draw.rounded_rectangle((4, 4, 92, 92), radius=20, fill=PANEL, outline=EDGE, width=2)
    tile.alpha_composite(image, ((96-image.width)//2, (96-image.height)//2))
    item_badges(tile, name)
    if tier is not None:
        draw.rounded_rectangle((65, 5, 92, 32), radius=7, fill=GOLD, outline=TEXT, width=1)
        centred(draw, (78, 18), str(tier), 21, BG, True)
    tile.save(path)


def stage_icon(path, source, tier):
    with Image.open(source) as image:
        image = image.convert('RGBA')
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((62, 5, 92, 36), radius=8, fill=GOLD, outline=TEXT, width=2)
    centred(draw, (77, 20), str(tier), 23, BG, True)
    image.save(path)


def build(pack, native_maps=None, native_icons=None):
    template = ROOT/'tracker/poptracker'
    if native_icons is not None and pack.resolve().is_relative_to((ROOT/'tracker').resolve()):
        raise ValueError('Native item icons belong in a private output directory, outside tracker/.')
    if pack.resolve() != template.resolve():
        shutil.copytree(template, pack, dirs_exist_ok=True)
    pack.mkdir(parents=True, exist_ok=True)
    native={x['name']:x for x in json.loads((ROOT/'moteur/ootrr-ap/data/locations.json').read_text())['locations']}
    grouped=defaultdict(lambda:defaultdict(list));locations_meta={};items_meta={};item_definitions=[]
    fr={'Ocarina':'Ocarina','Bomb Bag':'Sac de bombes','Boomerang':'Boomerang','Slingshot':'Lance-pierre','Bow':'Arc',
        'Progressive Hookshot':'Grappin / super-grappin','Progressive Strength Upgrade':'Force','Progressive Scale':'Écaille',
        'Progressive Wallet':'Bourse','Magic Meter':'Magie','Lens of Truth':'Monocle de vérité','Megaton Hammer':'Masse des Titans',
        'Kokiri Sword':'Épée Kokiri','Master Sword':'Épée de légende','Biggoron Sword':'Épée Biggoron','Deku Shield':'Bouclier Mojo',
        'Hylian Shield':'Bouclier Hylien','Mirror Shield':'Bouclier miroir','Gold Skulltula Token':'Jetons Skulltula',
        'Bottle':'Bouteille','Song of Time':'Chant du Temps','Song of Storms':'Chant des Tempêtes','Zeldas Lullaby':'Berceuse de Zelda',
        'Sarias Song':'Chant de Saria','Eponas Song':'Chant d’Épona','Suns Song':'Chant du Soleil'}
    for name,number in sorted(ITEM_IDS.items(),key=lambda x:x[1]):
        metadata=ITEM_DATA[name];mode=metadata.get('mode');code=f'ootrr_item_{number}';maximum=len(metadata.get('tiers',[]))
        kind='progressive' if maximum else 'consumable' if ('Token' in name or name.startswith('Small Key (') or name=='Bottle') else 'toggle'
        display = fr.get(name, item_name(name, 'fr'))
        row={'name':display,'type':kind,'codes':code,'img':f'images/items/{number}.png'}
        if kind=='progressive':
            row.pop('img');row['stages']=[{'img':f'images/items/{number}_{i+1}.png','codes':code,'name':display+f' · niveau {i+1}/{maximum}'} for i in range(maximum)];row['loop']=False
        elif kind=='consumable':row.update(max_quantity=100 if 'Token' in name else 30,overlay_font_size=15)
        item_definitions.append(row);items_meta[number]={'code':code,'type':kind,'max':maximum or (100 if 'Token' in name else 30),'name':name}
        color='#77b8b0'
        if any(s in name for s in ['Fire','Goron','Ruby','Din']):color='#d48170'
        if any(s in name for s in ['Water','Zora','Sapphire','Serenade']):color='#7bace0'
        if any(s in name for s in ['Shadow','Nocturne','Nayru']):color='#b699d4'
        if any(s in name for s in ['Spirit','Requiem','Light','Prelude']):color=GOLD
        icon(pack/f'images/items/{number}.png',name,color)
        for tier in range(1, maximum+1):
            stage_icon(pack/f'images/items/{number}_{tier}.png', pack/f'images/items/{number}.png', tier)
        if native_icons is not None:
            images = native_icons['items'].get(str(number), {})
            if images.get('base'):
                native_item_icon(pack/f'images/items/{number}.png', images['base'], name)
            for tier, source in enumerate(images.get('stages', []), 1):
                if source:
                    native_item_icon(pack/f'images/items/{number}_{tier}.png', source, name, tier)
    for name,number in sorted(LOCATION_IDS.items(),key=lambda x:x[1]):
        meta=SOURCES.get(name,{});kind=meta.get('native_kind', 'npc_gift');rid=region_for(name,meta,native)
        category='Contenants et décor' if kind in CONTAINERS else CATEGORIES.get(kind,('rewards','Personnages et quêtes'))[1]
        grouped[rid][category].append((name,number,meta,kind))
    maps,overview,markers,map_views,map_info=render_maps(pack,grouped,REGIONS,native_maps)
    reference_regions = defaultdict(list)
    for rid, details in map_info.items():
        for reference in details.get('map_refs', []):
            reference_regions[reference].append(rid)
    regions=[];location_definitions=[]
    overview_sections = defaultdict(list)
    local_well = None
    for rid,label,english,group in REGIONS:
        regions.append({'id':rid,'name':label,'tab':SHORT_TABS.get(rid,label),'english':english,'map':map_info[rid]['map'],'group':group,
                        'age_tabs':map_info[rid]['age_tabs'], 'surface_tabs':map_info[rid].get('surface_tabs', []),
                        'positioned_locations':map_info[rid].get('positioned_locations', 0),
                        'unpositioned_locations':map_info[rid].get('unpositioned_locations', 0)})
        root={'name':label,'children':[]}
        for category,rows in sorted(grouped[rid].items()):
            child={'name':category,'sections':[]}
            for name,number,meta,kind in rows:
                age=native.get(name,{}).get('age')
                files=[x.get('file','') for x in meta.get('variants',[])]
                if age not in {'child','adult','both'}:
                    has_child=any('_Child' in p for p in files);has_adult=any('_Adult' in p for p in files)
                    age='both' if has_child==has_adult else 'child' if has_child else 'adult'
                if 'as Adult' in name or kind=='trade' or name.startswith('Adult '):age='adult'
                if 'as Child' in name or name.startswith('Child '):age='child'
                if name in {'HC Malon Egg','HC Zeldas Letter','LW Gift from Saria','HF Ocarina of Time Item',
                            'Song from Impa','Song from Malon','Song from Ocarina of Time','Song from Saria'}:age='child'
                if name in ADULT_ONLY:age='adult'
                # The adult reads the note and the child makes the purchase.
                if name == 'HF Deku Scrub Grotto':age='both'
                if name == WELL_SIDE:age='child'
                code=f'@{label}/{category}/{name}';purchase=category=='Achats'
                shown_region = display_region(name, rid)
                locations_meta[number]={'code':code,'name':name,'region':shown_region,
                    'regions':reference_regions.get(code[1:]) or [shown_region],'shop':kind in {'shelf','shop','potion_shop'},
                    'purchase':purchase,'kind':kind,'ages':['child','adult'] if age=='both' else [age]}
                child['sections'].append({'name':name,'item_count':1,'clear_as_group':False,
                    'access_rules':[f'^$ootrr_access|{number}'],'visibility_rules':[f'$ootrr_visible|{number}']})
                if name == WELL_SIDE:
                    # The mutually exclusive old-room section shares the
                    # measured pin, never a network ID or an AP total.
                    title = 'Coffre immergé près de la cage (local, hors AP)'
                    local_well = f'@{label}/{category}/{title}'
                    child['sections'].append({'name':title,'item_count':1,'clear_as_group':False,
                        'access_rules':['^$ootrr_well_local_access'],
                        'visibility_rules':['$ootrr_well_local_visible']})
                    for marker in markers[rid]:
                        if {'ref':code[1:]} in marker['sections']:
                            marker['sections'].append({'ref':local_well[1:]})
                overview_sections[shown_region].append(section_reference(code[1:]))
            root['children'].append(child)
        root['children'].append({'name':'Vue d’ensemble',
            'map_locations':[{'map':'hyrule','x':overview[rid][0],'y':overview[rid][1],'size':22}],
            'sections':overview_sections[rid]})
        root['children'].extend(markers[rid])
        location_definitions.append(root)
    visible_rows=[['Kokiri Sword','Master Sword','Biggoron Sword','Deku Shield','Hylian Shield','Mirror Shield'],
        ['Ocarina','Slingshot','Boomerang','Bomb Bag','Bombchus','Bow'],
        ['Progressive Hookshot','Megaton Hammer','Lens of Truth','Magic Meter','Progressive Strength Upgrade','Progressive Scale'],
        ['Goron Tunic','Zora Tunic','Iron Boots','Hover Boots','Progressive Wallet','Bottle'],
        ['Dins Fire','Farores Wind','Nayrus Love','Fire Arrows','Ice Arrows','Light Arrows'],
        ['Zeldas Lullaby','Eponas Song','Sarias Song','Suns Song','Song of Time','Song of Storms'],
        ['Minuet of Forest','Bolero of Fire','Serenade of Water','Requiem of Spirit','Nocturne of Shadow','Prelude of Light'],
        ['Kokiri Emerald','Goron Ruby','Zora Sapphire','Forest Medallion','Fire Medallion','Water Medallion'],
        ['Spirit Medallion','Shadow Medallion','Light Medallion','Gold Skulltula Token','Stone of Agony','Gerudo Membership Card']]
    item_rows=[[f'ootrr_item_{ITEM_IDS[n]}' for n in row if n in ITEM_IDS] for row in visible_rows]
    tabs=[{'title':'Hyrule','content':{'type':'map','maps':['hyrule']}}]
    for group in dict.fromkeys(r['group'] for r in regions):
        selected=[r for r in regions if r['group']==group]
        tabs.append({'title':group,'content':{'type':'tabbed','tabs':[{'title':r['tab'],'content':map_views[r['id']]} for r in selected]}})
    write_json(pack/'data/items.json',item_definitions);write_json(pack/'data/locations.json',location_definitions);write_json(pack/'data/maps.json',maps)
    write_json(pack/'layouts/regions.json',{'ootrr_regions':{'type':'tabbed','tabs':tabs}})
    map_sizes = {}
    for surface in maps:
        with Image.open(pack/surface['img']) as bitmap:
            map_sizes[surface['name']] = list(bitmap.size)
    generated={'items':items_meta,'locations':locations_meta,'regions':regions,'item_rows':item_rows,'map_sizes':map_sizes}
    if local_well:
        generated['local_well'] = local_well
        generated['well_side_id'] = LOCATION_IDS[WELL_SIDE]
    def lua(value):
        if isinstance(value,dict):return '{'+','.join('['+lua(k)+']='+lua(v) for k,v in value.items())+'}'
        if isinstance(value,list):return '{'+','.join(lua(v) for v in value)+'}'
        if isinstance(value,bool):return 'true' if value else 'false'
        if isinstance(value,(int,float)):return str(value)
        return json.dumps(value,ensure_ascii=False)
    (pack/'scripts').mkdir(exist_ok=True);(pack/'scripts/generated.lua').write_text('-- Generated by tools/build_poptracker.py. Stable AP identities.\nOOTRR_DATA = '+lua(generated)+'\n',encoding='utf-8')
    build_ui(pack, ITEM_IDS, item_rows, font)
    shutil.copy2(ROOT/'LICENSE',pack/'LICENSE')
    write_json(pack/'data/catalogue.json',{'items':len(items_meta),'locations':len(locations_meta),'regions':len(regions),'schema':2,
        'maps':len(maps),'native_maps':native_maps is not None,
        'cross_region_locations':sum(len(row['regions']) > 1 for row in locations_meta.values()),
        'native_item_icons':native_icons is not None,
        'item_icon_coverage':native_icons.get('coverage', {}) if native_icons is not None else {}})
    used_images={Path(m['img']).name for m in maps}
    map_folder=(pack/'images/maps').resolve()
    for old in map_folder.glob('*.png'):
        if old.name not in used_images and old.resolve().is_relative_to(map_folder):
            old.unlink()
    return {'items':len(items_meta),'locations':len(locations_meta),'regions':len(regions),'maps':len(maps),
            'native_maps':native_maps is not None,'native_item_icons':native_icons is not None,'pack':str(pack)}


def archive(pack, destination):
    destination.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED) as z:
        for p in sorted(pack.rglob('*')):
            if p.is_file():z.write(p,p.relative_to(pack).as_posix())


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,default=ROOT/'tracker/poptracker');parser.add_argument('--zip',type=Path)
    parser.add_argument('--native-game',type=Path,help='Read local game maps into a private output directory.')
    parser.add_argument('--map-cache',type=Path,default=ROOT/'build/private-map-cache')
    args=parser.parse_args()
    native_maps=None;native_icons=None
    if args.native_game:
        if args.output.resolve().is_relative_to((ROOT/'tracker').resolve()):
            parser.error('Native game artwork must stay in a private output directory, outside tracker/.')
        if args.zip:
            parser.error('The portable ZIP excludes locally extracted game artwork.')
        from poptracker_map_data import extract
        from poptracker_item_icons import extract_item_icons
        native_maps=extract(args.native_game,args.map_cache)
        native_icons=extract_item_icons(args.native_game,ROOT/'build/private-item-icon-cache')
    print(json.dumps(build(args.output,native_maps,native_icons),indent=2))
    if args.zip:archive(args.output,args.zip);print(args.zip)
