# OoT Remake — PopTracker Archipelago

Pack français pour **Ocarina of Time Remake**, avec suivi des objets et des
checks de l’intégration Archipelago native. Pack **0.4.0**, PopTracker **0.36.0** minimum.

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

## Lire le tracker

- **Vert** : accessible selon les règles de ta salle et les objets enregistrés.
- **Rouge** : équipement ou accès encore manquant.
- **Bleu** : accès à confirmer, ou événement déjà visité sans validation AP.
- **Gris** : check terminé. PopTracker peut masquer ces points.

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
.\.venv\Scripts\python.exe tools/build_poptracker.py --zip build/ootrr_remake_ap-0.4.0.zip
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
