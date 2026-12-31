# Règles artistiques et de production — décisions définitives du propriétaire (31/12)

À appliquer sans reposer la question. Ce fichier est public : aucune donnée privée ici.

## 1. Extraits de séries
- **Acceptés** : Snowfall, MobLand et les futures séries de la banque, si la source est autorisée et adaptée à la campagne.
- **Une seule série par montage.** Jamais Snowfall et MobLand ensemble. Une série n'est utilisée qu'une fois par morceau.
- Réservés en priorité aux morceaux **sombres, hardcore, énervés**, ou quand les paroles parlent de leur univers
  (`univers.paroles_sombres` : au moins 2 mots différents ; un seul mot ne suffit pas).
- Les extraits choisis sont **mis en valeur** (priorité au montage) et changent d'une variante à l'autre.
- **Regarder le fichier avant de le classer** : le nom ne prouve rien. Une vidéo de ski ou de snowboard n'est pas Snowfall.
- Le droit d'utiliser se note fichier par fichier : `droits_valides: true` dans `banque.json`. Un extrait marqué
  `a_valider_droits` sans `droits_valides` n'est jamais choisi. **Doute → validation demandée dans Studio.**

## 2. Compositions possibles (pas obligatoires ; le moteur s'adapte à la matière)
| | Contenu |
|---|---|
| A | Artiste + une série + lifestyle |
| B | Artiste + lifestyle en alternance |
| C | Artiste + une AUTRE série + lifestyle |
| D | Artiste + une série seulement |
| E | Intro artiste, puis lifestyle |
| F | Clip officiel seul, avec les paroles |
| G | Artiste + football, un seul joueur (`musique/football.py`) |

- La composition change à chaque variante (`univers.choisir_variante`) ; matière insuffisante → composition plus simple.
- L'artiste revient au moins un plan sur trois dès qu'il a des images. `run.py --composition X` impose un choix.
- Attention : les lettres de `univers.COMPOSITIONS` (contrôle du 28/12) sont une liste de mélanges permis, pas ces variantes.

## 3. Toujours valable
Première image unique, artistes autorisés seulement, paroles vérifiées, références TIMAR.
Rose `ROSE_BPLUS_CODEX_MASTER_V1` = @clipgamebybon4 ; orange A6 = @clipsgamebybon1. Ne pas modifier.

## 4. Production
- Le **compte est choisi avant le montage** : il décide de l'écriture. Une vidéo ne part jamais sur l'autre compte.
- L'ambiance demandée (`--tags`) est une préférence : trop peu de plans → banque élargie, au lieu d'un échec.
- **Deux échecs identiques de suite → morceau arrêté**, motif affiché. Reprise seule si le moteur ou les images changent.
- **Paroles incertaines** : jamais publiées sans la case « J'ai relu les paroles » cochée dans Studio (`paroles_ok`).
  Une correction du propriétaire n'est jamais écrasée.
- **Master** supprimé seulement si la publication est prouvée (lien TikTok ou Buffer « sent ») et sans échec.
- Les pauses demandées dans Studio arrêtent aussi le chef d'agence.

## 5. Stock par compte
3 publications par jour et 3 morceaux différents par jour. Minimum 48 h = 6 vidéos, idéal 72 h = 9.
Huit vidéos du même morceau ne remplissent pas huit créneaux. `agence.stock_strict` reste désactivé sans accord.

## 6. Soumissions 2424
Autorisation manuelle dans Studio, valable 48 h, un seul envoi par lien, campagne relue en direct avant l'envoi.
Une simulation n'est jamais un envoi.

Déclenchement automatique : **préparé, NON activé** (accord requis). Étape à ajouter à la tâche planifiée qui détient déjà la
session 2424, une seule fois par passage, après la publication :

```bash
SESSION_2424_RESEAU=1 DRY_RUN=false DONNEES=../clipping-musique-donnees python3 -m musique.soumissions appliquer --ecrire
```

Sans autorisation valable dans Studio, cette commande n'envoie rien.
