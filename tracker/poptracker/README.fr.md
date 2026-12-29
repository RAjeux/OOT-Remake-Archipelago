# OoT Remake — PopTracker Archipelago

Pack français pour **Ocarina of Time Remake**, avec suivi des objets et des
checks de l’intégration Archipelago native. Pack **0.4.2**, PopTracker **0.36.0** minimum.

## Depuis le launcher

Avec OOT Remake Archipelago **0.10.4-alpha.19 ou plus récent**, prépare ta salle,
puis clique sur **Accueil → PopTracker**. Le launcher installe ou met à jour le
pack, construit les plans et icônes depuis tes fichiers du jeu et démarre la
liaison avec la sauvegarde de ta salle. PopTracker doit déjà être installé ;
sélectionne son exécutable s'il n'est pas détecté. Le raccourci du dépôt reste
utilisable sur une installation de développement.

À partir de l’alpha.20 sous Windows, ouvre **Accueil → PopTracker**
une première fois pour chaque port de jeu. Ensuite, **Jouer** démarre aussi la
liaison UAT en arrière-plan. Tu peux ouvrir directement PopTracker plus tard
ou le rouvrir pendant ta partie. Si tu démarres Zelda en dehors du launcher
ou si tu utilises l’alpha.19, passe par **Accueil → PopTracker** à chaque session.

Le suivi lit les fichiers de sauvegarde et le journal AP. Il ne modifie ni la
sauvegarde, ni l’inventaire, ni la salle. Les changements apparaissent après la
sauvegarde automatique ou manuelle du jeu ; ce n’est pas une lecture de mémoire.

## Retrouver un hint

Connecte le bouton **AP** de PopTracker à ta salle avec ton propre slot.
Les hints déjà connus et les nouveaux apparaissent sur les checks de ton
monde, y compris quand un autre joueur cherche son objet chez toi.
Garde la liaison à la sauvegarde **UAT** active pour connaître les accès.

| Halo du repère et fond du coffre au survol | Accès au check |
| --- | --- |
| Doré | Accessible avec l’âge et l’équipement sélectionnés |
| Bleu-violet | Bloqué, le centre du repère reste rouge pour un check isolé |
| Blanc | À confirmer, notamment si la liaison à la sauvegarde est coupée |

Si un repère regroupe plusieurs checks, regarde le fond de chaque coffre.
Survole **HINTS** ou le bandeau de la zone pour lire le nom du check,
l’objet, son destinataire et son accès. Le premier compteur indique le
nombre de hints visibles sur le total restant. Un clic droit passe à la
page suivante quand la liste dépasse six entrées.

Clique sur **HINTS** pour isoler les checks signalés ou revenir à la vue
précédente. Les filtres d’âge, d’achats et d’accès restent actifs.
**TOUT** réinitialise ces filtres. Un check terminé perd son halo.
Le pack consulte les hints existants sans dépenser de points.

## Lire le tracker

- **Vert** : accessible selon les règles de ta salle et les objets enregistrés.
- **Rouge** : équipement ou accès encore manquant.
- **Bleu** : accès à confirmer, ou événement déjà visité sans validation AP.
- **Gris** : check terminé. PopTracker peut masquer ces points.

Sur les plans de Cocorico et du cimetière, le cœur du moulin et celui de la
corniche figurent uniquement sur le plan adulte, même en mode **2 ÂGES**.
Le premier suit le passage depuis la tombe d’Igor. Le second vérifie que le
haricot du cimetière est planté dans la sauvegarde, y compris si la partie le
préplante.

Au cimetière, les deux coffres sont placés sur leurs pierres tombales. En
venant de Cocorico, dans la rangée de droite, la deuxième pierre depuis le
chemin mène à la tombe du bouclier d’Hylia et la dernière à celle du quart de
cœur. Cette dernière ne demande pas le Chant du Soleil dans le remake.
À la rivière Zora, chaque âge a quatre pots dans la grotte du Chant des
Tempêtes. Son repère est distinct de celui de la grotte ouverte.

Au lac Hylia, les rubis 7 et 8 se récupèrent enfant avec l’Écaille d’argent
ou d’or. Les deux rubis du bassin du laboratoire demandent l’Écaille d’or
aux deux âges, ou les Bottes de plomb à l’âge adulte. Leurs repères sont
séparés de la caisse du bassin, du cœur en hauteur et du défi de plongée.

Les nouvelles salles générées avec l’APWorld alpha.21 excluent les petits
cubes d’interrupteur de Jabu-Jabu et du temple du Feu.
Si ta salle plus ancienne contient les deux checks de Jabu-Jabu, ramasse
les deux objets au sol. Celui du sud reste disponible
même si l’interrupteur est déjà activé. Pour celui près de l’interrupteur,
active-le avec un cube, puis quitte la salle et reviens. Chaque objet valide
son propre check.

Dans le labyrinthe de la Cité Goron, **GC Boulder Maze Crate** est réservé à
Link enfant. La première caisse libère une Skulltula d’or. Bats-la, ramasse
son jeton ou sa récompense, puis quitte la Cité et reviens au même endroit
pour casser la caisse de remplacement. Ramasse son contenu pour valider la
caisse. La Skulltula et le coffre central ont chacun leur propre suivi.
Le plan signale aussi les caisses de remplacement du cratère, du marché,
du bassin du laboratoire et de la grotte de la vache.

À la Cité Goron, les titres des repères indiquent la position des pots dans
le remake. Les noms anglais des checks Archipelago restent inchangés.

| Emplacement | Checks |
|---|---|
| Chambre de Darunia, à gauche en entrant | GC Darunia Pot 1 |
| Chambre de Darunia, à droite en entrant | GC Upper Staircase Pot 1 et 2 |
| Palier sud près du lit | GC Darunia Pot 2 aux deux âges, GC Darunia Pot 3 enfant et GC Lower Staircase Pot 2 adulte |
| Palier supérieur ouest | GC Lower Staircase Pot 1 et GC Medigoron Pot |
| Passage de Médigoron, derrière les murs fissurés | GC Upper Staircase Pot 3 |

Les trois pots de la chambre existent uniquement enfant. Pour ouvrir la
porte, joue la Berceuse de Zelda à l’ocarina. Le tracker tient aussi compte
de l’ouverture enregistrée. Les pots des paliers sont accessibles sans chant.

Les corrections confirmées par le joueur sont conservées pour sa salle dans
`poptracker-review.json`, à côté du journal de la partie. Elles peuvent cocher
un point localement, signaler un accès bloqué ou demander une vérification.
Le compteur distingue les **faits déclarés** des checks confirmés par AP ; une
coche locale ne valide aucun check Archipelago. Les blocages liés aux clés
peuvent expirer quand le nombre de clés enregistré change.

Les boutons **ENFANT**, **ADULTE** et **2 ÂGES** choisissent les checks à consulter.
**AUTO** suit uniquement l’âge enregistré ; **SUIVI ZONE** suit le lieu. Ces deux
réglages sont indépendants : tu peux consulter les checks enfant pendant que
Link adulte change de zone.

Si l’Épée de légende est mélangée, tu peux changer d’âge dès que tu peux
atteindre le piédestal. Le tracker tient aussi compte d’un passage à l’âge
adulte déjà enregistré. Les checks adultes gardent leurs propres conditions
d’accès et l’épée reste absente de l’inventaire jusqu’à sa réception.

**ACHATS** affiche les boutiques, les marchands et les ventes des Pestes Mojo.
Active **ACHATS** pour voir **HF Deku Scrub Grotto** aux deux âges. Le repère
est vert dès que tu peux réaliser toutes les étapes avec ton équipement actuel.
Si tu n’as pas encore lu la note près de la grotte, lis-la avec Link adulte,
puis reviens enfant pour acheter l’objet.

Au fond du puits, les deux coffres immergés nécessitent un ocarina et la
Berceuse de Zelda, sauf si l'eau intérieure est déjà baissée. Dans les salles
qui ne placent aucun objet AP près de la cage, le repère **local, hors AP**
suit l'ouverture du coffre sans changer les totaux de la salle.

**TERMINÉS** montre ou cache les checks faits. **ACCÈS** filtre
les checks à faire selon la logique connue ; sans liaison, les points à vérifier
restent visibles. **TOUT** affiche les deux âges, achats et terminés de ta salle.
**HYRULE** ouvre la vue d’ensemble ; **RECENTRER** revient au lieu enregistré et
réinitialise le zoom. **AIDE** explique les couleurs et les commandes.

**Partie** compte toute la salle ; **Vue** compte les checks retenus par les
filtres. Chaque lieu possède aussi son compteur et explique les vues vides.
La date et la position sont celles de la dernière sauvegarde : ce suivi n’est
pas une position en direct. Une lecture interrompue conserve le dernier état
valide et indique que la liaison est en pause.

L’inventaire sépare **Objets**, **Chants** (avec magie et médaillons), **Quêtes**,
**Donjons** et **Aide**. Les niveaux des objets progressifs ont un badge distinct.
Sur ce PC, les véritables icônes sont lues depuis les fichiers du jeu : les
différents niveaux du grappin, des bourses et des autres améliorations ont leur
propre image. Un pictogramme reste utilisé si aucune icône exacte n’est trouvée.
Les compteurs de petites clés conservent les clés déjà utilisées.
La variante **Compact • petites fenêtres** réduit la place prise par l’inventaire.

Survole un carré pour afficher ses checks. Le nom AP original est conservé
pour identifier chaque emplacement. Le raccourci construit les **plans locaux
du jeu**, avec les variantes enfant/adulte et les étages des donjons. Les
positions proviennent des acteurs du jeu. Des objets très proches partagent
un carré. Les groupes déplacés pour éviter les chevauchements ont un petit trait
vers leur position mesurée. Les événements sans position fiable restent dans les repères
**À situer**, sous le plan ; aucun check sélectionné n’est supprimé.
Certains noms AP désignent un secteur différent du lieu physique dans le remake.
Leur carré apparaît sur le plan mesuré ; une référence **Voir <lieu>** reste dans
le secteur d’origine. Ces deux références partagent la même coche.

La vue d’ensemble d’Hyrule représente les liaisons entre lieux. Ses repères
référencent les mêmes checks que les plans détaillés.

Le catalogue comprend 206 identifiants d’objets et 1 240 identifiants de checks.
La liaison masque les sources désactivées dans ta salle : une salle à 460
checks reste une salle à 460 checks. Le filtre enfant ne suppose pas que les
actions réservées à l’adulte ont déjà été réalisées.

## Utiliser le pack ailleurs

Glisse le ZIP dans PopTracker, ou copie ce dossier dans son dossier `packs`.
Le ZIP portable contient les illustrations originales de navigation et les
listes de checks. Les plans et icônes du jeu sont construits **localement** depuis le
RomFS configuré dans le lanceur Archipelago ; ils ne sont pas redistribués
dans le ZIP ou le dépôt. Ouvre PopTracker depuis le launcher pour les obtenir.
Le pack fonctionne manuellement et prend en charge le bouton **AP** de
PopTracker. Le suivi AP seul confirme les checks et les objets du réseau ; la
liaison locale ajoute l’inventaire réellement sauvegardé et le calcul des accès.
Sans liaison locale, le bleu est volontaire : le pack ne devine pas la logique.

Pour lancer la liaison depuis ce dépôt :

```powershell
.\.venv\Scripts\python.exe tools/poptracker.py --launch
```

Pour une petite fenêtre :

```powershell
.\.venv\Scripts\python.exe tools/poptracker.py --launch --variant compact
```

Pour sélectionner une autre installation :

```powershell
.\.venv\Scripts\python.exe tools/poptracker.py --poptracker 'C:\chemin\poptracker.exe'
```

La liaison écoute uniquement sur `127.0.0.1:65399` avec le protocole UAT.
La liaison reste disponible tant que le mod de ce profil est actif sous Windows.
Elle s’arrête quand le jeu est fermé et que PopTracker est déconnecté depuis
au moins 90 secondes. Le pack n’envoie jamais de checks, d’indices ou de commandes au jeu.
Le ZIP ne contient aucune donnée de partie, adresse de salle ou mot de passe.

## Développement et références

Les données sont générées depuis les identifiants stables de ce dépôt :

```powershell
.\.venv\Scripts\python.exe tools/build_poptracker.py --zip build/ootrr_remake_ap-0.4.2.zip
.\.venv\Scripts\python.exe tests/test_poptracker_state.py
.\.venv\Scripts\python.exe tests/test_poptracker_pack.py
.\.venv\Scripts\python.exe tests/test_poptracker_bridge.py
.\.venv\Scripts\python.exe tools/test_poptracker_pack.py --poptracker 'C:\chemin\poptracker.exe'
```

Le test moteur utilise une copie privée de PopTracker et une salle UAT synthétique.
L’option `--screenshots --window-size 1000 780` contrôle aussi le rendu des fenêtres.
Les vérifications couvrent filtres, modes manuel/AP/sauvegarde, niveaux progressifs,
identité de salle, préférences, coupure/reconnexion et accès inconnus.

Voir [ATTRIBUTION.md](ATTRIBUTION.md) pour les références GitHub et la licence.

Pour reconstruire explicitement un pack privé avec les plans de ta copie du jeu :

```powershell
.\.venv\Scripts\python.exe tools/build_poptracker.py --native-game 'C:\chemin\romfs' --output build/poptracker-native
```

Le launcher conserve les cartes et icônes dans le cache privé du profil,
sous LocalAppData. Les commandes de développement gardent leurs caches et leur
pack privé dans `build`, hors du dépôt.
