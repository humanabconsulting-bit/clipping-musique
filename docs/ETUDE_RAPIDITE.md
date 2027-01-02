# Étude de rapidité — de l'apparition d'une campagne à la première publication (chantier 6)

Étude faite à partir du code et des workflows de la branche principale. **Aucune fréquence n'est modifiée par cette
branche.** Les horaires sont en heure de France. Tout chiffre qui ne se lit pas dans le dépôt est marqué
« à vérifier » ; aucun quota n'est supposé.

## 1. La chaîne actuelle, étape par étape

| # | Étape | Qui | Cadence écrite dans le dépôt | Attente ajoutée |
|---|---|---|---|---|
| 1 | Lecture des campagnes (détection) | Tâche planifiée Claude (hors dépôt de code) | « toutes les 3 h » (`CLAUDE.md`, note du réglage `auto_2424`) ; minute :47 d'après `essai-2424.yml` | 0 à 3 h, 1 h 30 en moyenne |
| 2 | Report dans les données principales | `consolider-donnees.yml` | cron `40 1-23/3` (toutes les 3 h) ; aussi fait au début de `agence.yml` et `publier.yml` | environ 50 min après la lecture (de :47 à :40) |
| 3 | Évaluation, décision de participer | `agence.yml` (chef d'agence) | cron `17 */3` (toutes les 3 h) | 0 à 3 h |
| 4 | Participation réelle sur le site | Outil verrouillé `outils/2424/actions/`, avec la session (tâche Claude) | au passage suivant de la tâche | 0 à 3 h (à vérifier : ordre exact dans la tâche) |
| 5 | Lecture de la fiche après participation, ressources, son | Tâche Claude, `ressources.yml`, `drive.yml` (cron `12,42`, toutes les 30 min) | selon la matière disponible | de quelques minutes à plusieurs jours si le son manque |
| 6 | Lancement du montage | `agence.yml` → `musique.yml` | au passage suivant du chef (3 h) | 0 à 3 h |
| 7 | Montage | `musique.yml` | `timeout-minutes: 90` ; budget `budget_montage_minutes` (50 par défaut) ; rendu rose ≈ 4–5 min par vidéo de 30–45 s (`docs/ROSE_BPLUS_CODEX_MASTER_V1.md`) | durée réelle d'un montage complet : à mesurer dans les journaux des workflows |
| 8 | Contrôle qualité, validation automatique | `validation.passer`, appelé par le chef et par la publication | 3 h ou 4 h | 0 à 4 h |
| 9 | Planning (créneau) | `publier.yml` | cron `37 1,5,9,13,17,21` UTC (toutes les 4 h) | 0 à 4 h |
| 10 | Attente du créneau | Horaires du compte (`heures`) | trois créneaux par jour sur les comptes actuels ; le chef ne place rien à moins de 40 min (`chef.DELAI_MIN`) | jusqu'à la nuit entière entre le dernier créneau du soir et le premier du lendemain |
| 11 | Envoi à Buffer | `publier.py` | seulement si le créneau est dans `fenetre_heures` et à plus de 10 min | compris dans l'étape 9 |
| 12 | Publication | Buffer, à l'heure du créneau | — | — |

Retards de GitHub : le dépôt note que « les tâches planifiées de GitHub partent souvent en retard » (`rapport.yml`) et
que « GitHub saute souvent le contrôle horaire » (`publier.py`, 31/12). Les cadences ci-dessus sont donc des minimums.

**Ordre de grandeur, sans aucun blocage** : la somme des attentes des étapes 1 à 9 va de quelques heures (tous les
passages tombent bien) à plus de vingt heures (chaque passage vient d'être manqué), avant même l'attente du créneau
(étape 10). Les délais réellement observés sont dans le bilan remis au propriétaire (données privées, non recopiées
ici).

## 2. Ce que change la bibliothèque native

Elle supprime les étapes 5 (son et matière à réunir), 6 et 7 (montage) : la vidéo existe déjà. Restent la détection, la
participation (la bibliothèque n'est visible qu'après avoir rejoint la campagne), le téléchargement, le contrôle, le
planning et Buffer.

Limites propres à la bibliothèque, lues dans le code : une campagne sans bibliothèque n'est revérifiée qu'une fois par
jour (`bibliotheque.a_visiter`), 4 téléchargements au plus par passage (`PAR_PASSAGE`), campagnes dont le budget
restant atteint 100 € seulement, et le connecteur ne lit aujourd'hui que la version sans sous-titres.

## 3. Pourquoi l'objectif de 30 minutes n'est pas atteignable aujourd'hui

« Première publication dans les 30 minutes suivant la détection » :

1. **Chaîne en relais.** Entre la détection et l'envoi à Buffer, il y a au moins quatre passages planifiés
   indépendants (report, chef, participation, publication), chacun toutes les 3 ou 4 h. Un seul suffit à dépasser 30 min.
2. **Créneaux fixes.** Une publication ne part qu'à un horaire du compte. Hors de ces horaires, rien ne sort.
3. **Délais de sécurité.** Le chef ne place rien à moins de 40 min (`DELAI_MIN`) ; l'envoi exige plus de 10 min
   d'avance. Avec ces deux gardes, le plus court possible dépasse déjà 30 min.
4. **Participation.** Elle passe par l'outil verrouillé et la session du site, pas par le chef d'agence.
5. **Autorisation de publication directe.** Elle doit être connue pour la campagne ; inconnue, rien ne part en natif.
6. **Contrôles.** Qualité, nudité (`controles.nudite`), passage muet : quelques minutes par vidéo (à mesurer).
7. **Transit du fichier.** Téléchargement depuis le portail, dépôt sur l'hébergement tampon, lecture par Buffer au
   moment de publier.

## 4. Ce qui le rendrait possible

### Sans coût (à valider avant tout développement)

| Piste | Principe | Gain | Contrainte |
|---|---|---|---|
| A. Passage enchaîné | Dès qu'une campagne nouvelle est lue, la même exécution fait l'évaluation, puis lance la suite par `workflow_dispatch` (déjà présent sur `agence.yml` et `publier.yml`) au lieu d'attendre les crons | Supprime les attentes des étapes 2, 3, 6, 8 et 9 | Le verrou `musique-donnees` met les passages en file ; à chaîner sans doublon |
| B. Voie rapide native | Pour un compte à stratégie native : participation → lecture de la bibliothèque → téléchargement du strict nécessaire → contrôles → programmation, dans un seul passage | Remplace le montage par quelques minutes | Connecteur à faire lire la version « avec » ; autorisation de publication directe connue |
| C. Créneau express | Publication exceptionnelle hors horaires, à « maintenant + délai de sécurité » (le moteur sait déjà publier tout de suite : `publier maintenant`) | Supprime l'attente du créneau | Plafonds à fixer (§5) ; garde des 10 min conservée |
| D. Lecture plus fréquente par GitHub | L'essai `essai-2424.yml` lit déjà la liste des campagnes depuis GitHub, en lecture seule. Le dépôt de code est public : minutes GitHub gratuites et illimitées (`CLAUDE.md`) | Détection plus proche de l'apparition | Pas nécessaire à l'objectif « après détection » ; charge sur le site et durée de vie de la session : à vérifier ; intervalle minimal des crons GitHub : à vérifier |
| E. Priorité aux campagnes récentes | Le chef classe déjà les campagnes (`chef.noter`) ; ajouter l'ancienneté de la détection au classement du compte natif | Bonne campagne servie d'abord | Réglage à ajouter, coupé par défaut |

Avec A + B + C, le délai après détection devient la somme : participation + lecture de la bibliothèque +
téléchargement + contrôles + garde avant envoi (10 min). Chacune de ces durées reste **à mesurer** sur un essai réel
autorisé ; aucune n'est chiffrée dans le dépôt. L'objectif de 30 min n'est donc ni prouvé ni exclu.

### Avec un coût possible

| Piste | Coût |
|---|---|
| Tâche planifiée Claude plus fréquente | coût à vérifier (usage de l'abonnement) |
| Plan Buffer payant (file plus longue, plus de canaux) | coût à vérifier ; aucun tarif dans le dépôt |
| Machine toujours allumée pour la détection en continu | coût à vérifier |

Aucune de ces pistes n'est nécessaire pour les pistes A, B et C.

## 5. Quotas et limites connus

| Limite | Valeur écrite dans le dépôt | Source |
|---|---|---|
| File Buffer par canal | 10 posts programmés (`buffer_file_max`) | `publier.py`, réglages d'exemple |
| Limite quotidienne Buffer par canal | lisible par l'API (`buffer.limites` → `dailyPostingLimits`), valeur non écrite | **à vérifier** par une lecture seule |
| Nombre de canaux du plan gratuit Buffer | non écrit | **à vérifier** |
| Limite quotidienne de TikTok pour les publications par API | non écrite | **à vérifier** |
| Publications par compte et par jour | `par_jour` du compte, plafonné par `agence.par_compte_par_jour` (4) | `agence.py` |
| Minutes GitHub Actions | gratuites et illimitées sur le dépôt de code public | `CLAUDE.md` |
| Téléchargements de bibliothèque | 4 par campagne et par passage | `bibliotheque.py` |

## 6. Publications supplémentaires exceptionnelles (proposition, non développée)

Réglage proposé, coupé par défaut, par compte :

- `express.actif: false` ;
- `express.par_jour: 1` et `express.par_semaine: 3` (plafonds durs, en plus de `par_jour`) ;
- `express.age_max_minutes` de la détection (au-delà, la vidéo prend un créneau normal) ;
- jamais au-dessus de la limite quotidienne lue dans Buffer ni de la file de 10 ;
- mêmes contrôles et mêmes protections entre comptes que le planning normal ;
- écart minimal avec les créneaux voisins du même compte.

## 7. Réorganiser le planning sans perdre de vidéo (proposition, non développée)

Le moteur sait déjà retirer un créneau sans toucher la vidéo (`collision` : le créneau est rendu, la vidéo est replacée
au planning suivant ; `ancien_creneau` garde la trace). Pour une campagne récente :

1. ne déplacer que des vidéos **pas encore envoyées à Buffer** (aucune suppression de post) ;
2. choisir la moins prioritaire du jour (classement existant du chef) et jamais une vidéo dont la campagne finit avant
   le créneau de remplacement ;
3. la vidéo déplacée retourne dans la réserve validée et reprend le premier créneau libre ;
4. aucune vidéo n'est supprimée, refusée ni refaite ; le déplacement est tracé.

## 8. Ce qui reste à vérifier avant toute décision

- durées réelles : participation, lecture de la bibliothèque, téléchargement, contrôles, montage complet ;
- limite quotidienne et nombre de canaux du plan Buffer en place ; limite TikTok ;
- ordre exact et horaires de la tâche planifiée Claude (hors dépôt de code) ;
- intervalle minimal et régularité des tâches planifiées GitHub ;
- présence, dans les briefs, d'une mention claire sur la publication directe des vidéos de bibliothèque.
