# Comptes multiples — audit du moteur et modèle de compte (chantier 6, complément « comptes »)

Lecture du code et des workflows de la branche principale, sans donnée privée. Les comptes sont désignés par leur
rôle (« compte rose », « compte orange », « nouveau compte »), jamais par un identifiant de canal ni une clé.

Rien de ce document n'est en service : les nouveautés de cette branche sont des modules à part, coupés par défaut.

## 1. Ce qui marche déjà avec N comptes

Vérifié par `tests/test_comptes_multiples.py` avec 2, 3, 5 et 10 comptes fictifs.

| Sujet | Où | Constat |
|---|---|---|
| Liste des comptes | `config/reglages.json` → `chaines` (dépôt privé) | Liste libre : un compte = une entrée (`nom`, `buffer_cle`, `buffer_id`, `actif`, `par_jour`, `heures`). |
| Clé Buffer par compte | `publier.py`, `comptes.py`, `exploitation.py` | `buffer.CLE` est réglé compte par compte sur le NOM du secret (`buffer_cle`). La clé n'est jamais écrite. |
| Contrôle de connexion | `comptes.verifier` | Boucle sur tous les comptes actifs ; un compte en panne sort seul de la capacité. |
| Planning | `chef.planning`, `publier.planifier` | Créneaux de chaque compte (`heures`, `par_jour`), tous comptes ensemble. Une vidéo = un créneau = un compte. |
| Choix du compte | `agence.choisir_compte`, `agence.attribuer_comptes` | Charge répartie, `par_jour` respecté, comptes en pause écartés. |
| Capacité de participation | `agence.limite_participations` | Somme des `par_jour` des comptes actifs. |
| Répétitions | `registre.du_jour`, `registre.collisions` | « Un autre compte » = n'importe quel autre compte : même extrait musical ou mêmes images, jamais le même jour sur deux comptes ; le même morceau reste autorisé. |
| Réservation avant montage | `registre.concurrentes`, `registre.passages_pris`, `registre.reserver` | Passages et extraits pris par TOUS les autres comptes, réservation atomique dans le dépôt privé (6 h). |
| File Buffer | `publier.py` (`buffer_file_max`) | Comptée par canal. |
| Pause / reprise d'un compte | `agence.comptes_en_pause`, `chaines[].actif`, ordres du centre de contrôle | Indépendante par compte. |
| Validation automatique | `validation.reglage(cfg, compte)` | Réglage par compte déjà prévu (`validation_auto.comptes`). |
| Statistiques | `performances.calculer` | Groupes `par_compte`, `par_compte_heure`, `par_style` : ouverts à tout compte. |
| Comptes permis par campagne | `comptes_compatibles` de la campagne | Liste libre. |

Les commentaires du code disent souvent « l'autre compte » ou « les deux comptes » (`registre.py`, `run.py`,
`publier.py`) : c'est le vocabulaire qui date, le calcul porte bien sur tous les autres comptes.

## 2. Ce qui suppose deux comptes ou nomme un compte en dur

Chaque ligne est un endroit à modifier (dans le code ou un workflow) avant qu'un troisième compte fonctionne de bout
en bout. Aucune n'est modifiée par cette branche.

| Endroit | Ce qui est en dur | Conséquence pour un nouveau compte |
|---|---|---|
| `musique/suivi2424.py` → `COMPTES_MUSIQUE` | Les deux comptes actuels | Un lien publié par un autre compte n'entre pas dans la file « à soumettre ». |
| `outils/2424/finale.js` → `COMPTES_MUSIQUE` | Idem | Le contrôle final de soumission refuse (veto) tout autre compte. |
| `musique/controles.py` → `COMPTES_DU_STYLE` | rose → compte rose, orange → compte orange | Une écriture nouvelle n'appartient à aucun compte : le garde-fou « écriture du compte X prévue sur Y » ne la protège pas. |
| `musique/controle_typo.py` → `REFERENCES` | Référence typographique des deux comptes | Pas de référence pour un troisième compte (diagnostic « compte à vérifier »). |
| `musique/run.py` (preuve typographique) | Référence choisie d'après le nom des deux comptes | Aucune preuve typographique attachée pour un autre compte. |
| `musique/run.py` → `identite_du_compte` | Compte sans identité ACTIVE → style rose | **Un nouveau compte sans entrée `identites` active monterait en rose.** |
| `musique/texte.py`, `rose_codex.py`, `neon.py`, `kinetique.py` | Styles rose et orange seulement | Aucun style bleu dans le moteur de production. Style proposé pour le montage bleu : `BLEU_A6` (`musique/bleu_a6.py`, écriture du compte orange A6, seule la couleur change ; trois teintes en démonstration, `outils/demo_bleu_a6.py`). `bleu_codex.py` (calligraphie bleue) : première démonstration, non retenue, gardée en archive. |
| `musique/comptes.py` → `verifier` | Deux comptes actifs sur le même secret = erreur | Voir §4. |
| `musique/buffer.py`, `publier.py`, `exploitation.py` | `organisations()[0]` | Un compte Buffer à plusieurs organisations : seule la première est lue. |
| `musique/exploitation.py` → `audit_buffer` | `ch["buffer_cle"]` sans valeur par défaut | Un compte sans `buffer_cle` fait échouer l'audit (les autres fonctions ont un défaut). |
| `musique/publier.py` | Horaire par défaut `[18]` | Sans `heures`, un seul créneau à 18 h ; `agence.creneau_libre` prend, lui, trois horaires par défaut. Toujours écrire `heures`. |
| `agence.DEFAUT` → `par_compte_par_jour: 4` | Plafond commun | `par_jour` d'un compte est plafonné à 4 par `choisir_compte`. |
| `agence.chef.objectifs` | Réserve commune (heures de couverture) | Pas de réserve propre à un compte : même objectif pour tous. |
| Workflows `agence.yml`, `publier.yml`, `drive.yml`, `comptes-buffer.yml`, `buffer.yml` | Les deux secrets Buffer, cités par leur nom | Un secret nouveau n'est transmis à aucune tâche tant que ces cinq fichiers ne le citent pas. |
| `buffer.yml` | Boucle sur les deux noms de secrets | Idem pour la vérification manuelle. |
| `musique/bibliotheque.py`, connecteur `outils/2424/bibliotheque/connecteur.js` | Version « sans » sous-titres uniquement ; « avec » : « jamais publiée telle quelle » | La stratégie « bibliothèque native » demande de faire lire la version « avec » et de changer cette règle écrite. |
| Règles permanentes (`CLAUDE.md`) | Une chaîne musique ; bibliothèque ouverte par le propriétaire ; aperçu jamais envoyé à Buffer | À mettre à jour par le propriétaire si la stratégie native est retenue. |

## 3. Ajouter un compte aujourd'hui : ce qui se fait à la main

1. **Buffer** : connecter le compte TikTok à un compte Buffer (nouveau canal). Manipulation du propriétaire.
2. **Secret** : si ce compte Buffer a sa propre clé, créer un secret GitHub `BUFFER_API_KEY_<NOM>` (propriétaire), puis
   ajouter ce nom dans les cinq workflows du §2 (modification de code).
3. **Réglages privés** : nouvelle entrée `chaines` (`nom`, `buffer_cle` = NOM du secret, `buffer_id`, `par_jour`,
   `heures`, `actif: false` d'abord) ; entrée `identites` (sinon le compte monte en rose).
4. **Code** : les listes en dur du §2 (`COMPTES_MUSIQUE` × 2, `COMPTES_DU_STYLE`, `REFERENCES`, preuve typographique).
5. **2424** : associer le compte sur la plateforme (propriétaire) ; `comptes_compatibles` des campagnes si nécessaire.
6. **Contrôle** : workflow « Contrôle des comptes Buffer » (lecture seule), puis `actif: true` sur décision du propriétaire.

Le moteur ne lit pas la photo de profil ; aucune API utilisée ici ne la fournit (à vérifier côté Buffer).

## 4. Un même compte Buffer peut-il porter deux canaux ?

- **Côté Buffer (API utilisée par le moteur)** : un compte Buffer expose des organisations, chaque organisation une
  liste de canaux (`buffer.canaux`). Plusieurs canaux sous une même clé sont donc prévus par l'API. Le nombre de
  canaux permis par le plan gratuit n'est écrit nulle part dans le dépôt : **à vérifier** dans le compte Buffer.
- **Côté moteur, aujourd'hui : non.** `comptes.verifier` déclare « mauvais compte » deux comptes ACTIFS qui ont le même
  `buffer_cle` (garde-fou contre une clé collée deux fois ; `tests/test_chantier1.py::test_02c`). Les deux sortent
  alors du planning.
- **Avec le réglage `comptes.cle_partagee: true` (ajouté ici, coupé par défaut)** : deux comptes peuvent partager un
  secret s'ils ont chacun leur `buffer_id`. Chaque canal reste contrôlé un par un (présent dans ce compte Buffer,
  bon nom, connecté, non verrouillé). Deux comptes sur le MÊME canal restent refusés. Intérêt : aucun secret nouveau,
  donc aucun des cinq workflows à modifier. Le reste de la chaîne (`publier`, `exploitation`) lit déjà les posts canal
  par canal et compte la file par canal ; à confirmer par un essai réel en lecture seule avant activation.

## 5. Modèle de compte généralisé (`musique/fiches_comptes.py`)

Une fiche par compte, LUE dans les réglages existants. Un réglage sans aucun champ nouveau donne le comportement
d'aujourd'hui (montage personnalisé, pas de stratégie secondaire) — prouvé par test.

| Rubrique | Champs de la fiche | Source dans les réglages |
|---|---|---|
| Identité | `nom`, plateforme, service, url, photo | `chaines[]` |
| Connexions | `buffer.secret` (NOM du secret), `buffer.canal_configure` (oui / non), `clipping.<plateforme>.associe` | `chaines[].buffer_cle`, présence de `buffer_id`, `chaines[].clipping` (nouveau, facultatif) |
| Direction artistique | `profil`, `variante`, `par_defaut` | `identites[nom]` (inchangé) |
| Stratégie | `principale`, `secondaire` (`montage_personnalise`, `bibliotheque_native`) | `chaines[].strategie` (nouveau, facultatif) |
| Couleur préférée | `couleur_preferee` (jamais bloquante) | `chaines[].couleur_preferee` (nouveau, facultatif) |
| Fréquence, horaires | `par_jour`, `heures`, créneaux par semaine | `chaines[].par_jour`, `heures` |
| Réserve | `jours` | `chaines[].reserve_jours` (nouveau), sinon objectif commun du chef |
| État | `actif` / `suspendu` | `chaines[].actif` et `agence.comptes_en_pause` |

Fonctions (pures : aucune écriture, aucun appel à un service) :
`lire`, `valider`, `dupliquer` (configuration éditoriale seulement : ni secret, ni canal, ni url, ni note, ni
historique ; toujours suspendue), `ajouter` (compte créé suspendu, comptes existants inchangés), `activer`,
`suspendre`, `parcours` (étapes du bouton « Ajouter un compte » : qui fait quoi, liens officiels, ce qui est fait),
`sans_secret` (garde avant affichage). Une valeur qui ressemble à une clé à la place d'un nom de secret est refusée.

Plusieurs plateformes de clipping : `connexions.clipping` est un dictionnaire par plateforme ; le moteur actuel n'en
connaît qu'une.

## 6. Réglages ajoutés (tous absents = comportement actuel)

| Réglage | Défaut | Effet quand il est allumé |
|---|---|---|
| `comptes.cle_partagee` | `false` | Autorise un secret Buffer commun à plusieurs comptes ayant chacun leur canal (§4). |
| `comptes.bibliotheque_native.actif` | `false` | Autorise `bibliotheque_native.decider` à répondre autre chose que « montage personnalisé ». |
| `comptes.bibliotheque_native.couleur_preferee` | `"bleu"` | Départage à qualité égale ; jamais bloquante. |
| `comptes.bibliotheque_native.echecs_avant_bascule` / `heures_avant_bascule` | `3` / `24` | Seuil « durablement inaccessible ». |
| `comptes.bibliotheque_native.sons_modifies` | `false` | Onglets à son modifié écartés, comme aujourd'hui. |
| `comptes.bibliotheque_native.par_passage` | `4` | Téléchargements au plus par passage (valeur du connecteur actuel). |
| `chaines[].strategie`, `couleur_preferee`, `reserve_jours`, `clipping` | absents | Lus par la fiche ; ignorés par le reste du moteur. |
| `campagne.bibliotheque.publication_directe` | absent = inconnue = bloquée | Autorisation explicite de publier une vidéo native. |
| `campagne.limites` (`videos_total`, `videos_par_compte`, `videos_par_jour`, `duree_min`, `duree_max`) | absent = aucune limite ajoutée | Limites propres à la campagne pour les vidéos natives. |

## 7. Stratégie « bibliothèque native » (`musique/bibliotheque_native.py`)

Module de DÉCISION sur un inventaire fourni ; il ne se connecte à rien et n'est appelé par aucune tâche.

- Ne retient que la version « avec » sous-titres, avec les seuils techniques de `bibliotheque.classer`.
- Ordre : qualité, puis paroles animées au milieu, puis couleur préférée. Sans vidéo bleue, les autres sortent.
- Publication directe : autorisation explicite exigée ; inconnue → rien en natif, question posée au propriétaire, le
  compte continue avec sa stratégie secondaire.
- Bascule vers le montage personnalisé : bibliothèque absente, vide, durablement inaccessible, sans vidéo exploitable.
  Inaccessible une fois : on réessaie au passage suivant.
- Entre comptes : une vidéo réservée ou sortie n'est plus proposée à personne (identité par contenu quand elle est
  connue) ; même morceau le même jour sur un autre compte seulement si les passages sont prouvés distincts.
- États : `prevue`, `validee`, `programmee_buffer` (post Buffer noté), `publiee` (lien TikTok), `soumise`.
- Après téléchargement : `controler` réutilise `bibliotheque.classer` et `controles.publiable` (accord de l'artiste,
  nudité, passage muet). L'écriture d'origine n'est jamais retouchée.

Reste à faire avant tout usage réel : faire lire la version « avec » au connecteur, alimenter l'inventaire (position,
animation et couleur des paroles ne sont pas mesurées aujourd'hui), brancher la décision dans le chef d'agence et le
planning, écrire le registre natif dans le dépôt privé avec le verrou Git existant, relire le brief pour
l'autorisation de publication directe, mettre à jour la règle permanente sur la bibliothèque.

## 8. Comparaisons de performances (section 8 du cahier)

`performances.calculer` groupe déjà par compte, style, horaire, durée, mode et campagne. Manquent pour comparer natif
et montage : la stratégie d'origine de chaque vidéo, la couleur de l'écriture, et le délai entre la détection de la
campagne et la publication. Ces trois champs ne sont pas enregistrés aujourd'hui (non développé ici).

## 9. Préparation du troisième compte (02/01) — ce qui a changé sur cette branche

Plus aucune liste de comptes dans le code : tout vient des réglages (`musique/comptes_regles.py`).

| Avant (en dur) | Maintenant |
|---|---|
| `suivi2424.COMPTES_MUSIQUE`, `finale.js COMPTES_MUSIQUE` | Comptes de `chaines` (réglages relus sur la branche principale des données au moment de l'envoi). Compte absent des réglages, ou réglages illisibles : rien n'est soumis. |
| `controles.COMPTES_DU_STYLE` | `identites` : écriture actuelle du compte + ses anciennes écritures notées dans sa fiche. |
| `controle_typo.REFERENCES`, preuve de `run.py` | Référence d'après l'écriture du compte (rose → M0176, orange → A6, bleu → sa teinte). |
| Compte sans identité active → rose | **Montage refusé** avec le motif ; le chef ne commande rien pour lui (alerte « identité »). Sans compte demandé : style habituel, comme avant. |
| `organisations()[0]` | `buffer.organisation_de` : une seule organisation = même appel qu'avant ; plusieurs = celle qui porte la chaîne. |
| Horaire par défaut `[18]` de `publier.py` | `agence.HEURES_DEFAUT` (15:30, 18:30, 21:00), le même pour le planning et la publication. |
| Deux noms de secrets dans cinq workflows | `BUFFER_API_KEY_COMPTE3` … `COMPTE10` réservés d'avance (secret absent = vide, sans effet). |

Identité bleue : `{"profil": "neon_bleu", "variante": "A6", "teinte": "BLEU_A6_ELECTRIQUE", "actif": true}`. Même moteur et mêmes
réglages que l'orange A6 ; référence figée (`tests/test_compte3.py`), preuve typographique et contrôle de l'export propres.
Seule la teinte retenue est acceptée.

Réglages nouveaux, tous facultatifs (absents = comportement d'avant) :
- `chaines[].production_apres_les_autres: true` — à chaque passage, le chef sert d'abord les autres comptes (un compte neuf a
  une réserve vide : sans cela son besoin prend tout le passage).
- Compte inactif avec son `buffer_cle` : le contrôle horaire des comptes note dans `data/comptes_a_connecter.json` (dépôt privé)
  si la clé est acceptée et l'identifiant de la chaîne du même nom. Rien de tel n'est écrit dans un journal public.

Pourquoi pas une transmission automatique de tous les secrets (`toJSON(secrets)`) : elle donnerait à chaque tâche TOUS les
secrets du dépôt (jeton des données compris), dans un dépôt dont les journaux sont publics. Des noms réservés d'avance donnent le
même confort (aucun fichier à modifier pour un nouveau compte) sans élargir ce que chaque tâche reçoit.

## 10. Stratégie hybride (02/01) — `musique/hybride.py`

Ne concerne que les comptes dont `chaines[].strategie.principale` vaut `bibliotheque_native`. Aucun compte de ce type
(cas des réglages d'aujourd'hui) = rien n'est lu ni modifié.

| Situation du compte | Ce que fait le chef |
|---|---|
| interrupteur `comptes.bibliotheque_native.actif` absent ou coupé | aucun montage commandé, alerte « stratégie » avec le motif |
| interrupteur ouvert, connecteur sans version « avec » (`bibliotheque_native.CONNECTEUR_AVEC` à `False`, cas actuel) | aucun montage commandé, alerte avec le motif |
| opérationnelle, vidéos natives conformes et autorisées | natives d'abord ; aucun montage pour cette campagne |
| bibliothèque absente, vide, durablement inaccessible, rien d'exploitable, publication directe interdite | montage de secours pour CETTE campagne seulement |
| publication directe inconnue | bloquée, question posée (alerte), aucune bascule |
| bibliothèque passagèrement inaccessible, version « avec » pas encore inventoriée (`inventaire_avec` absent) | on attend, aucune bascule |

La couleur préférée (bleu) ne départage que des vidéos de qualité égale : elle n'écarte ni ne retarde jamais une vidéo.
`CONNECTEUR_AVEC` passe à `True` dans le même changement que la lecture de la version « avec » par le connecteur, qui
devra écrire l'inventaire vidéo par vidéo dans `inventaire_avec` (nom, onglet, version, taille, durée, son, texte).

Réglages ajoutés sur une chaîne (tous absents = comportement d'avant) :

- `reserve_jours` : réserve propre au compte (7 jours × 3 par jour = 21 créneaux). Absente : objectif commun
  `agence.chef.objectifs.couverture_heures`. Les marges communes `disponibles` et `preparation` s'ajoutent comme pour
  les autres comptes.
- `priorite_nouvelles_campagnes: {"jours": N, "bonus": B}` : pour ce compte, la note d'une campagne détectée
  (`decouverte_le`) depuis moins de N jours est multipliée par `1 + B × (1 − âge / N)`. Une campagne plus ancienne garde
  sa note entière : elle reste servie. Sans ce réglage, le chef classe les campagnes sans tenir compte de leur date de
  détection (potentiel, rémunération, urgence de fin, matière, historique, budget).
- `production_apres_les_autres` (déjà décrit au § 9) : la place « découverte » du passage se calcule désormais sans le
  besoin de ce compte, et ses montages sont rangés après ceux des autres comptes.

Vidéo pilote : `--identite <profil>` pose `essai` sur la vidéo (`musique/run.py`) ; une vidéo d'essai n'est jamais
planifiée (`exploitation.diagnostic` → « essai »), jamais envoyée à Buffer (`controles.publiable`), rattachée à aucun
compte (`controles.compte_du_style`) et n'a donc jamais de lien à soumettre.

## 11. Version « avec » sous-titres : inventaire, téléchargement unitaire, entrée dans la chaîne (02/01)

Tout est coupé par défaut ; `CONNECTEUR_AVEC` reste à `False` tant que la liste ci-dessous n'est pas close.

- **Connecteur** (`outils/2424/bibliotheque/connecteur.js`) : `--inventaire-avec [N]` écrit `inventaire_avec`
  (une entrée par vidéo : `onglet`, `nom`, `version`, `legende`, `position`, empreinte de l'image d'aperçu) sans
  télécharger de vidéo ; `--telecharger-avec "Onglet/nom.mp4" --dossier D` télécharge cette vidéo et aucune autre.
  Sans ces options, rien ne change. « Tout télécharger » n'est jamais utilisé. Taille, durée, son et texte ne sont
  connus qu'après le téléchargement (sonde) : ils sont ajoutés à l'entrée, jamais devinés.
- **Passage planifié** (`musique/bibliotheque_avec.py`, appelé par `musique/bibliotheque.passage`) :
  `comptes.bibliotheque_native.inventaire_avec: true` → inventaire progressif ; `telechargement_avec: true` +
  `exploration_bibliotheque.actif: true` + publication directe autorisée → au plus
  `telechargements_par_passage` vidéos, une par une, sous le plafond d'octets. Mémoire :
  `data/exploration_bibliotheque.json`.
- **Entrée dans la chaîne** (`musique/native_entree.py`) : contrôles (stratégie, campagne rejointe, publication
  directe autorisée, 1080×1920 vertical, durée, son retrouvé dans le morceau, même fichier jamais deux fois, même
  morceau le même jour sur un autre compte, limites de la campagne, accord, nudité, silence), puis numéro M,
  `mode: "native"`, `compte_cible`, légende de la bibliothèque, décision sans statut. La vidéo passe ensuite par la
  salle, la validation (`validation.niveau` : jamais « vert » ; automatique seulement avec
  `comptes.bibliotheque_native.validation_auto: true`), le planning et l'envoi habituels, avec le fichier d'origine.
- **Publication directe** : lue dans `campagne.bibliotheque.publication_directe` (`true` / `false`). Aucun outil ne
  l'écrit seul : elle est notée à la main après lecture du brief ou décision du propriétaire, avec une note datée.
- **Reste à faire avant `CONNECTEUR_AVEC = True`** : dépôt automatique du fichier maître dans la Release du mois et
  appel de `native_entree` depuis le passage planifié ; consommation de `decider().a_telecharger` par le passage ;
  couleur et position du texte lues sur l'aperçu ; un essai complet jusqu'à Buffer sur une vidéo réelle.
