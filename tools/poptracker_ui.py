"""Compact native PopTracker layouts and original, labelled control artwork."""
import json

from PIL import Image, ImageDraw, ImageFont


BUTTONS = {
    'age_auto': 'AUTO', 'child': 'ENFANT', 'adult': 'ADULTE', 'both': '2 ÂGES',
    'shops': 'ACHATS', 'completed': 'TERMINÉS', 'reachable': 'ACCÈS',
    'follow': 'SUIVI ZONE', 'current': 'RECENTRER', 'reset': 'TOUT',
    'home': 'HYRULE', 'help': 'AIDE',
}
SHORT_TABS = {'meadow': 'Bosquet', 'deku': 'Mojo', 'forest': 'Temple Forêt',
    'field': 'Plaine', 'ranch': 'Ranch', 'market': 'Marché', 'castle': 'Château', 'time': 'Temps',
    'trail': 'Mont Péril', 'goron': 'Gorons', 'crater': 'Cratère', 'dodongo': 'Dodongo',
    'fire': 'Feu', 'well': 'Puits', 'shadow': 'Ombre', 'river': 'Rivière', 'domain': 'Domaine',
    'fountain': 'Fontaine', 'lake': 'Lac Hylia', 'jabu': 'Jabu-Jabu', 'ice': 'Polaire', 'water': 'Eau',
    'valley': 'Vallée', 'fortress': 'Forteresse', 'hideout': 'Repaire', 'wasteland': 'Désert',
    'colossus': 'Colosse', 'spirit': 'Esprit', 'training': 'Gymnase'}


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def text(value, margin='3,2'):
    return {'type': 'text', 'text': value, 'margin': margin}


def group(title, content):
    return {'type': 'group', 'header': title, 'header_background': '#183741',
            'background': '#10232D', 'margin': '0,3,0,2', 'content': content}


def grid(rows, size=34):
    return {'type': 'itemgrid', 'item_size': f'{size},{size}', 'item_margin': '2,2',
            'margin': '0,1', 'rows': rows}


def vertical(children, **options):
    return {'type': 'array', 'orientation': 'vertical', 'margin': '0', 'content': children, **options}


def inventory(ids, rows, compact=False):
    size = 28 if compact else 34

    def codes(names, columns=6):
        found = [f'ootrr_item_{ids[n]}' for n in names if n in ids]
        return [found[i:i+columns] for i in range(0, len(found), columns)]

    def panel(title, names, columns=6):
        return group(title, grid(codes(names, columns), size))

    gear = vertical([
        group('Équipement', grid(rows[:4], size)),
        panel('Exploration', ['Gold Skulltula Token', 'Stone of Agony', 'Gerudo Membership Card', 'Magic Bean']),
        group('Clés trouvées', grid(codes(['Small Key ('+name+')' for name in (
            'Forest Temple', 'Fire Temple', 'Water Temple', 'Shadow Temple', 'Spirit Temple',
            'Bottom of the Well', 'Gerudo Training Ground', 'Ganons Castle')], 8), 23 if compact else 26)),
    ])
    songs = vertical([
        group('Chants', grid(rows[5:7], size)),
        panel('Pierres et médaillons', ['Kokiri Emerald', 'Goron Ruby', 'Zora Sapphire',
            'Forest Medallion', 'Fire Medallion', 'Water Medallion', 'Spirit Medallion', 'Shadow Medallion', 'Light Medallion']),
        group('Magie et flèches', grid(rows[4:5], size)),
    ])
    quest_panels = [
        panel('Échanges adultes', ['Pocket Egg', 'Pocket Cucco', 'Cojiro', 'Odd Mushroom', 'Odd Potion',
            'Poachers Saw', 'Broken Sword', 'Prescription', 'Eyeball Frog', 'Eyedrops', 'Claim Check']),
        panel('Masques', ['Keaton Mask', 'Skull Mask', 'Spooky Mask', 'Bunny Hood', 'Goron Mask', 'Zora Mask', 'Gerudo Mask', 'Mask of Truth']),
        panel('Bouteilles', ['Bottle', 'Rutos Letter', 'Bottle with Bugs', 'Bottle with Fish', 'Bottle with Fairy',
            'Bottle with Milk', 'Bottle with Blue Fire', 'Bottle with Red Potion', 'Bottle with Green Potion',
            'Bottle with Blue Potion', 'Bottle with Poe', 'Bottle with Big Poe']),
        panel('Quête enfant', ['Zeldas Letter', 'Magic Bean']),
    ]
    quests = {'type':'tabbed', 'tabs':[
        {'title':'Échanges','content':vertical([quest_panels[0], quest_panels[3]])},
        {'title':'Masques','content':quest_panels[1]},
        {'title':'Bouteilles','content':quest_panels[2]},
    ]}
    dungeons = {'type': 'tabbed', 'tabs': [
        {'title': 'Clés', 'content': vertical([
            panel('Petites clés trouvées', [n for n in ids if n.startswith('Small Key (')]),
            panel('Clés de boss', [n for n in ids if n.startswith('Boss Key (')]),
            text('Le compteur conserve les clés déjà utilisées.'),
        ])},
        {'title': 'Plans', 'content': vertical([
            panel('Cartes', [n for n in ids if n.startswith('Map (')]),
            panel('Boussoles', [n for n in ids if n.startswith('Compass (')]),
        ])},
    ]}
    help_panel = vertical([
        group('Le suivi', vertical([text('Mis à jour après sauvegarde.'), text('AP seul : inventaire partiel.'),
                                     text('AUTO : âge · SUIVI ZONE : lieu.')])),
        group('La carte', vertical([text('Survol : détail des checks.'), text('Molette : zoom / dézoom.'),
                                    text('RECENTRER : zone et zoom.'), text('TOUT : afficher tous les checks.')])),
        group('Les couleurs', vertical([text('Vert : accessible · rouge : bloqué.'),
                                       text('Bleu : à vérifier · gris : terminé.'),
                                       text('HINTS · relie le bouton AP.'),
                                       text('Or · accessible. Violet · bloqué.'),
                                       text('Blanc · accès à confirmer.'),
                                       text('Survole HINTS ou clique pour isoler.')])),
    ])
    return {'type': 'tabbed', 'tabs': [
        {'title': 'Objets', 'content': gear}, {'title': 'Chants', 'content': songs},
        {'title': 'Quêtes', 'content': quests}, {'title': 'Donjons', 'content': dungeons},
        {'title': 'Aide', 'content': help_panel},
    ]}


def layouts(compact=False):
    width = 254 if compact else 302
    inner = width - 12
    label = lambda key: {'type': 'item', 'item': 'ootrr_status_' + key,
                         'item_size': f'{inner},24', 'margin': '0'}
    controls = group('FILTRES ET NAVIGATION', vertical([
        grid([['ootrr_control_' + k for k in ('age_auto', 'child', 'adult', 'both')]], 30),
        {'type': 'itemgrid', 'item_size': f'{(inner-12)//3},26', 'item_margin': '2,2', 'margin': '0',
         'rows': [['ootrr_control_' + k for k in line] for line in (
            ('shops', 'completed', 'reachable'), ('follow', 'current', 'reset'), ('home', 'help'))]},
    ]))
    # Age controls are labelled pills rather than tiny, grey letter icons.
    controls['content']['content'][0]['item_size'] = f'{(inner-16)//4},26'
    sidebar = vertical([
        vertical([label(k) for k in ('source', 'position', 'saved', 'count', 'logic', 'hints', 'entrances')]),
        controls,
        {'type': 'layout', 'key': 'ootrr_inventory_compact' if compact else 'ootrr_inventory', 'margin': '0,4,0,0'},
        vertical([text('Vert : accès · Bleu : à vérifier', '2,1')] if compact else [
            text('Vert : accessible · Rouge : bloqué', '2,1'), text('Bleu : à vérifier · Gris : terminé', '2,1')]),
    ], max_width=width, background='#10232D')
    sidebar['margin'] = '6,5,4,5'
    default = {'type': 'dock', 'background': '#09131D', 'margin': '0', 'content': [
        {'type': 'container', 'dock': 'left', 'margin': '0', 'content': sidebar},
        {'type': 'layout', 'key': 'ootrr_regions', 'margin': '5,6,6,5'},
    ]}
    return {'tracker_default': default, 'tracker_broadcast': vertical([
        {'type': 'layout', 'key': 'ootrr_inventory_compact' if compact else 'ootrr_inventory'}])}


def build_ui(pack, ids, rows, font):
    write(pack/'layouts/inventory.json', {'ootrr_inventory': inventory(ids, rows),
                                         'ootrr_inventory_compact': inventory(ids, rows, True)})
    write(pack/'layouts/layouts.json', layouts())
    write(pack/'layouts/compact.json', layouts(True))
    folder = pack/'images/ui'
    folder.mkdir(parents=True, exist_ok=True)
    for key, title in BUTTONS.items():
        for active in (False, True):
            width = 224 if key in ('age_auto', 'child', 'adult', 'both') else 264
            image = Image.new('RGBA', (width, 84))
            draw = ImageDraw.Draw(image)
            draw.rounded_rectangle((2, 2, width-3, 81), radius=16,
                fill='#20484D' if active else '#172C38', outline='#83D5C1' if active else '#54717E', width=4)
            draw.text((width/2, 41), title, font=font(38, True), anchor='mm', fill='#FFF1CA' if active else '#D6E4E8')
            image.save(folder/(key + ('_on' if active else '') + '.png'))
    for name, width, height in [('status', 290, 24), ('status_compact', 242, 24), ('region_status', 420, 26)]:
        image = Image.new('RGBA', (width, height))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((0, 0, width-1, height-1), radius=5, fill='#162D3A')
        image.save(folder/(name+'.png'))
