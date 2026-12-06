# Licence et références

Le code de ce pack et ses illustrations de navigation sont créés pour le projet
OOT Remake Archipelago, sous **GPL-3.0-or-later**, comme le dépôt parent.
La licence complète figure dans [LICENSE](LICENSE).

Les schémas de navigation, icônes et symboles ont été dessinés par les générateurs
`tools/build_poptracker.py` et `tools/poptracker_maps.py`. Aucune image de jeu ou
d’un autre pack n’est incluse dans le dépôt ou le ZIP portable.
Les noms de Zelda et de ses objets servent à identifier le jeu et ses checks.

Lors de l’installation, `tools/poptracker_map_data.py` lit les cartes et positions
de la copie locale du jeu. `tools/poptracker_item_icons.py` lit également ses
icônes d’inventaire et ses textures de chants et de récompenses. Ces
illustrations appartiennent à leurs ayants droit ;
elles ne sont pas couvertes par la licence du code. Leur cache et le pack privé
restent sur le PC du joueur, hors du dépôt et du ZIP portable. La projection et
la sélection d’étages suivent le tracker natif de ce projet (`project.rs`).

Références primaires consultées pour les interfaces et l’organisation :

- [PopTracker — documentation des packs](https://github.com/black-sliver/PopTracker/blob/master/doc/PACKS.md)
- [PopTracker — autotracking AP et UAT](https://github.com/black-sliver/PopTracker/blob/master/doc/AUTOTRACKING.md)
- [Exemple UAT officiel](https://github.com/black-sliver/PopTracker/tree/master/examples/uat-example)
- [Hamsda — OoT Randomizer Map Tracker](https://github.com/Hamsda/EmoTrackerPacks)
- [Cyb3RGER — Super Metroid AP tracker](https://github.com/Cyb3RGER/sm_ap_tracker)
- [Stripes — OoT tracker, disposition des objets et variantes](https://github.com/StripesOO7/oot-tracker/blob/main/layouts/tracker.jsonc)
- [Ship of Harkinian AP — outils de carte et filtres indépendants](https://github.com/Brian0255/ship-of-harkinian-ap-tracker/blob/main/layouts/map_tools.json)
- [Wind Waker — vues séparées de carte et donjons](https://github.com/Mysteryem/ww-poptracker/blob/main/layouts/tracker.json)
- [A Link Between Worlds — filtres et explications des checks masqués](https://github.com/arborelia/albw-poptracker)

Les packs cités ont servi de références de structure. Leur code et leurs
illustrations ne sont pas redistribués dans ce pack. Les constantes, noms et
appels d’API PopTracker suivent la documentation officielle.
