# Les images suivent l'interprète — état et préparation du chantier 7

Règle permanente du propriétaire (02/01), pour tous les comptes et tous les montages personnalisés : quand un artiste
chante, ce sont ses images qui passent ; jamais un autre artiste à l'image pendant ses paroles ; l'ouverture montre
l'interprète du début de l'extrait ; les incertitudes sont signalées, jamais devinées.

## 1. Ce que le moteur sait aujourd'hui

| Information | Où | Limite |
|---|---|---|
| Artistes autorisés d'un morceau (principal + invités du titre ou de la campagne) | `musique/artistes_sources.py` | par MORCEAU, pas par passage |
| Artistes montrés par un fichier source (annotation, usage comme vidéo de base, nom du fichier) | `artistes_sources.profil_fichier`, `data/sources_artistes.json` | un fichier partagé avec un artiste étranger au morceau est écarté en entier tant qu'il n'est pas annoté passage par passage |
| Banque d'un invité lue sur place, sans copie | `visuels.invites_du_son`, `visuels.plans_banque` | les vidéos de l'invité et celles du principal sont mélangées sans regarder qui chante |
| Qui chante quand (analyse de voix) | `musique/analyse_son.py` → `data/analyses/` | heuristique, faite pour quelques morceaux seulement : une indication, pas une preuve |
| Paroles vérifiées mot à mot | `data/paroles_verifiees.json` | aucun champ « interprète » |
| Ouverture sur l'artiste | `run._ouvrir_sur_artiste`, `musique/ouverture.py` | toujours l'artiste principal, même si l'invité ouvre l'extrait |
| Netteté | `banque.analyser` (médiane du fichier), `qualite.palier` | voir § 4 |

Ce qui manquait : aucune donnée ne dit qui chante un PASSAGE, et rien ne reliait le choix des images à l'interprète.

## 2. Ce qui est codé (coupé par défaut) — `musique/interprete.py`

Réglage `images_interprete: {"actif": true}` dans les réglages. Absent ou autre valeur : aucun changement (prouvé par
`tests/test_interprete.py`).

- Interprète du passage, seulement d'après ce qui est écrit : champ `interpretes` de la fiche du morceau
  (`data/morceaux.json`) : `[{"debut": 0, "fin": 60, "artistes": ["cle"]}]`, en secondes du son ; ou morceau sans
  invité → artiste principal. Featuring sans indication, fiche incomplète (début non couvert, plus de 40 % du passage
  sans indication) ou nom inconnu → « incertain » : rien n'est modifié, l'alerte est écrite.
- Certain : les plans venant de la banque d'un artiste qui ne chante pas le passage sont retirés ; les plans lifestyle
  restent ; l'ouverture se fait sur l'interprète du début (sa banque, lue sur place) ; la vidéo note `interprete`
  (état, interprètes, source, plans retirés, manque) et la banque de chaque plan.
- Aucune image utilisable de l'interprète : le manque est écrit avec le nombre de fichiers de sa banque et le motif de
  chaque mise à l'écart ; personne d'autre n'est mis à sa place.
- Contrôle avant la salle : une vidéo dont l'interprète est certain et qui contient un plan de la banque d'un autre
  artiste est écartée.

## 3. Reste à faire au chantier 7

1. Saisie de `interpretes` dans Studio (par couplet / refrain), avec la source de l'information (paroles structurées,
   indications de couplets, ressources officielles, clip) et une validation du propriétaire ; proposition automatique à
   partir de l'analyse de voix, toujours à confirmer.
2. Changement d'images au changement d'interprète À L'INTÉRIEUR d'un extrait (aujourd'hui : les deux interprètes sont
   gardés pour tout l'extrait, sans placement dans le temps).
3. Annotation passage par passage des fichiers partagés (clip d'un autre featuring) pour récupérer les moments où
   l'artiste est seul ; sans elle ces fichiers restent écartés en entier.
4. Recherche d'autres images autorisées quand la banque de l'interprète est vide (ressources de campagne, clip
   officiel du même artiste), puis signalement dans l'application.
5. Plans lifestyle choisis selon le sens des paroles de l'interprète (déjà : thèmes par mots), à relier aux segments.
6. Affichage du manque et de l'incertitude dans l'application, et décision du propriétaire (attendre, produire sans
   l'artiste, fournir des images).
7. Même règle pour les modes `base` et `react`, non couverts ici.

## 4. Netteté : ce que le cas d'origine a montré

- `qualite.palier` ne regarde la netteté que pour les sources de 480 à 719 px ; une source 4K est classée « hd » quelle
  que soit sa netteté.
- La netteté enregistrée est une médiane sur tout le fichier : un moment flou (bougé, mise au point) dans un fichier
  par ailleurs correct n'est pas vu. Dans le cas d'origine, la source avait une netteté de fichier au-dessus du seuil
  existant : appliquer ce seuil aux sources HD ne l'aurait pas écartée.
- À faire (sans abaisser aucun seuil) : mesurer la netteté de CHAQUE extrait retenu, sur ses propres images, et
  refuser ou remplacer l'extrait sous un seuil à étalonner sur des exemples validés par le propriétaire.
