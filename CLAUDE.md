# Clipping Musique — règles pour Claude (version courte du 29/12)
Détail et historique de chaque décision : `HISTORIQUE.md` (à lire seulement si besoin). Docs : `outils/2424/README.md`, `agent/BIBLIOTHEQUE.md`.

## Interdits absolus (sans accord explicite du propriétaire, AVANT)
- Rien de payant (API d'IA, abonnement, option Buffer/Pexels/GitHub/hébergeur). Outils gratuits seulement.
- Aucune suppression irréversible ; ne jamais supprimer ses originaux ni une vidéo publiée ; ne jamais écraser une vidéo.
- Ne contourner aucune protection (CAPTCHA, DRM, anti-robot) ; pas de téléchargement YouTube / Instagram ni service type Loader.to.
- Pas d'achat de vues ni de faux engagement. Publier seulement après les contrôles. Vidéos d'essai (`essai: true`) jamais publiées.
- Secrets : jamais dans le chat, le code, un commit, un journal (journaux du dépôt public = visibles par tous). Ne jamais
  réutiliser une session ou un code personnel collé dans le chat ; jamais de lien privé dans un champ de workflow.
- NE JAMAIS modifier le dépôt `clipping-auto` (on copie, on n'importe pas). Ne pas changer un réglage graphique validé sans accord.

## Façon de travailler
- Français simple (il écrit souvent en darija). Une étape à la fois (deux max), puis attendre « c'est fait ». Heures de France.
- Accords des artistes : il les a (30/11) — ne plus demander ; mettre `accord: true` + note « accord confirmé par le propriétaire le <date> ».
- Lire et corriger les raisons de refus de la salle. Vérifier une image en pleine résolution avant d'envoyer.
- Économie de tokens : utiliser les scripts qui résument (`outils/produire.py`), ne pas relire les journaux complets.

## Dépôts
- Code : dépôt PUBLIC `humanabconsulting-bit/clipping-musique` (Actions gratuites). Données : dépôt PRIVÉ
  `humanabconsulting-bit/clipping-musique-donnees` (`config/reglages.json`, `data/*.json`, Releases `sons`, `entrees`,
  `banque-generale`, `banque-<cle>`, `banque-reacts`, `clips-AAAA-MM`, `recuperees`), lu par les workflows via `DONNEES_TOKEN`.
- Aucune donnée privée (accords, buffer_id, légendes à venir) dans le dépôt public.
- Accès refusé (`could not read Username`) : `python3 outils/acces_donnees.py` ; sinon passer par les workflows, ne pas boucler.
- Dépôt de fichiers : lien dans `a-deposer/<dossier>/lien.txt` du dépôt PRIVÉ, push, puis workflow « Déposer des fichiers ».
  YouTube bloque le cloud : le propriétaire dépose les FICHIERS.

## Montage (règles permanentes)
1. Numéro M0001… unique, jamais réutilisé ; refaire = NOUVEAU numéro. Fichier `<numéro>_<artiste>_<son>.mp4` (`data/clips.json`).
2. Toujours l'effet sombre (étalonnage « sombre », appliqué AVANT le texte). Pas de zoom. `qualite_min_px` 720.
3. Rien d'écrit pour l'artiste sur la vidéo (@ et hashtags dans la LÉGENDE). Pas d'accroche.
4. Deux vidéos ne commencent jamais par la même image ; 1er plan différent de toutes les vidéos du même son.
5. Vidéos lifestyle différentes à chaque extrait (celles des 4 dernières vidéos en dernier).
6. Maître libx264 CRF 17 preset slow ; c'est TOUJOURS lui qu'on envoie à Buffer (la version 13 Mo = aperçu seulement).
6 bis. **Séries, compositions A–G, stock, paroles, comptes : décisions définitives du 31/12 dans `docs/REGLES_ARTISTIQUES.md`.
   Le lire avant tout montage ; NE PLUS reposer ces questions au propriétaire.**
7. Droits : extraits de séries acceptés (Snowfall, MobLand : `droits_valides`) ; sinon seulement banque lifestyle du propriétaire, clip officiel du MÊME artiste (fichier préfixé par sa clé), Pexels libre.
   Jamais le clip d'un autre artiste ni une autre musique. Publication refusée tant que `accord` n'est pas `true`.
   `contenu_de_marque: true` → « Publicité » dans la légende + rappel de cocher l'option à la main.
8. Paroles : fichier fourni > LRCLIB / lyrics.ovh vérifiées (≥ 35 % de mots entendus) > Whisper large-v3-turbo sur la voix
   (Demucs), mots incertains cachés, `corrections` appliquées. Exclu : `.lrc` + `--paroles-exactes`. Ne jamais inventer un mot.
9. Modes : `son`, `base` (la vidéo fournie reste le fil conducteur avec son son, ~30 % d'extraits, jamais 2 de suite ni au
   1er plan), `react` (streamer en haut 1/3, jamais le react d'un autre artiste). Rallonge auto ≤ 12 s (`musique/rallonge.py`).

## Chef d'agence V2 et extraits entre comptes (31/12)
- Interrupteur `agence.chef_v2` (`config/reglages.json`, dépôt privé) ; `false` = retour immédiat à l'ancien chef.
- Par compte : 3 vidéos par jour, 9 utilisables pour 72 h dont 6 validées pour 48 h (`musique/chef.py`).
- Même morceau ou même passage plusieurs fois, même le même jour : permis si 1re image différente et ≥ 80 % de plans différents
  (`agence.strategie`, décision du 02/01 : `docs/REGLES_ARTISTIQUES.md` § 2 bis ; contrôle `musique/registre.py`).
- Une seule définition du stock (`musique/exploitation.py`) ; albums : `musique/albums.py` ; la clé Buffer doit ouvrir la
  chaîne exacte du compte (`musique/comptes.py`). Essai sans rien lancer : `outils/simulation_chantier1.py`.

## Écritures par compte (validées — ne pas modifier sans accord)
- **@clipgamebybon4 : calligraphie rose** (16/12, M0050) ; référence de qualité = **M0176** (28/12). Monsieur La Doulaise,
  lettres #FFB6D5, halo #DA76A2, un mot à la fois, ~660 px max, `\bord1.6`, x 540 ; texte dessiné en 2× puis réduit
  (`texte_superechantillonnage: 2`). Figé par `tests/test_reference_texte.py`.
  **Référence officielle (30/12) = `ROSE_BPLUS_CODEX_MASTER_V1`** (cœur #FF80BF, glow NumPy, voir `docs/ROSE_BPLUS_CODEX_MASTER_V1.md`, code `musique/rose_codex.py`) : futures productions @clipgamebybon4 uniquement, chantier esthétique CLOS.
- **@clipsgamebybon1 : blanc / orange, variante A6** (validée le 29/12, essais M0178 / M0183) : couleurs de A5 (#FF4D00),
  taille mesurée avec la vraie police, halo en 2 couches, apparition 107 %→100 % sur tous les mots, paroles au CENTRE
  EXACT (540 px, 820 px max). Retour possible : `variante: A5`. Figé par `tests/test_reference_orange.py`.

## Salle de projection et publication
- Salle : https://claude.ai/artifact/DkaXyHfxBeniePiM27KAxT — synchro par `outils/sync_artifact.py` (procédure en tête) après
  chaque montage et chaque série de validations (sinon rien n'est planifié). `auto_approuver: false`.
- Produire en peu d'étapes : `python3 outils/produire.py monter …` puis `salle` (voir l'en-tête du script).
- Publication auto Buffer des vidéos VALIDÉES, TikTok @clipgamebybon4 (secret `BUFFER_API_KEY_MUSIQUE`), créneaux 15 h 30,
  18 h 30, 21 h. Tampon public `media-temp` (fichiers `musique-…`). TikTok ne remplace pas une vidéo publiée : supprimer puis republier.
- Buffer contrôlé chaque heure (`data/comptes_buffer.json`). Annulation auto des posts FUTURS seulement si campagne
  officiellement finie ou budget épuisé confirmé par 2 lectures ; jamais sur erreur de lecture ; notifier + proposer un remplaçant.

## Agence et campagnes 2424media (détails : HISTORIQUE.md, `outils/2424/README.md`)
- Interrupteurs dans `config/reglages.json` (`agence`, `auto_2424`) ; réglage manquant ou invalide = ARRÊTÉ.
- Participation auto seulement si TOUS les critères `agence.criteres` sont remplis ; le moindre doute → A_EXAMINER.
  « X interdit » dans un brief = contrainte de montage. Anciennes campagnes gardées.
- Soumission auto (28/12) des vidéos publiées sur NOS comptes et rattachées à une campagne rejointe ; notée SOUMISE seulement
  après l'avoir vue dans « Mes vidéos » ; « soumissions suspendues » → en attente. **Coupée depuis le 02/01**
  (`agence.soumission_auto: false`) : ne la rallumer que sur activation personnelle du propriétaire.
- Session 2424 uniquement par le secret réseau (`SESSION_2424_RESEAU=1`) ; expirée → demander au propriétaire, relancer une fois.
- Bibliothèque de clips : code personnel en mémoire seulement, jamais écrit ; version sans sous-titres ; ne jamais recouvrir
  une écriture incrustée ; jamais cliquer « Non merci » / « Oui » sur la fenêtre « Bibliothèque de clips ».
- Récupération des sources (`musique/sources.py`) : banque → ressources → liens directs → YouTube Data API / MusicBrainz
  (recherche seulement) → demande à l'artiste. Drive : `musique/drive.py` (rien supprimé, archivage par déplacement).
- Tests 2424 : `node --test --test-concurrency=1 outils/2424/tests/*.test.js`. Tests Python : `python3 -m pytest -q tests`.

## Validation automatique (activée par le propriétaire le 01/01/2027 à 18 h 24)
La validation personnelle du propriétaire est devenue FACULTATIVE (elle remplace l'ancienne règle « rien ne part sans
validation ») ; ses décisions restent toujours prioritaires.
- Code : `musique/validation.py`. Chaque vidéo reçoit un niveau : **vert** (tout conforme), **orange** (petite incertitude,
  publiable avec avertissement), **rouge** (défaut bloquant ou contrôle obligatoire absent : jamais publiée seule).
- Interrupteur : `validation_auto.actif` dans `config/reglages.json` (dépôt privé). Le couper arrête tout ; les vidéos déjà
  dans Buffer y restent. Studio (`data/validation_auto.json`) peut seulement COUPER (général ou par compte), jamais allumer.
- Une validation automatique (`approuve_par: "auto"`) est recontrôlée à chaque passage et juste avant l'envoi, et retirée si
  elle ne tient plus. Une validation, un refus ou un blocage du propriétaire n'est jamais remplacé ni réactivé.
- Le début avec l'artiste doit être PROUVÉ sur le fichier exporté (refus de M0233 le 01/01).
- Réserve : `agence.chef.objectifs` (`couverture_heures` 168, `disponibles` 6, `preparation` 3) ; `fenetre_heures` 24.
- `correction: false` : la correction automatique reste coupée (avec `agence.remontage_auto`) jusqu'à la décision du
  propriétaire après l'observation du chantier 3. Les soumissions 2424 ne sont PAS concernées (interrupteur à part).

## Import Google Drive : erreurs, doublons, bilan (01/01/2027)
- `musique/drive.py` : format réel par type Google + ffprobe ; l'extension est remise sur la COPIE temporaire (l'original Drive
  n'est jamais modifié ni supprimé) ; doublons vérifiés avant l'envoi (md5 Drive, sha256 des Releases, registre) ; copie comparée
  à la taille et au md5 de Drive.
- Registre privé `data/drive.json` : `erreurs` (fichier, cause réelle, dates, tentatives, consigne), `fichiers`, `synchro`
  (`reussie` / `partielle` / `echouee` : échouée seulement si le dossier n'a pas pu être lu), `volume` des dossiers surveillés.
  Erreur permanente (format, taille, qualité, fichier vide) : jamais retentée seule. Erreur passagère : 5 essais espacés au plus.
- Actions de Studio : `data/drive_actions.json` (`reessayer`, `ignorer`), appliquées une fois par demande.
- Journaux publics : compteurs et codes de cause seulement. Un passage « vert » avec erreurs affiche un avertissement ;
  Studio ne montre plus Google Drive « en ordre » tant qu'un import attend une décision.
- Étapes d'une vidéo (`exploitation.etape`) : contrôle qualité, validée auto / personnellement, programmation prévue, envoyée à
  Buffer, programmation confirmée (file Buffer relue), à confirmer sur TikTok, publication confirmée (lien TikTok), soumission
  confirmée. Le statut « publie » des décisions est posé dès l'envoi à Buffer : il ne prouve PAS la publication.
- GitHub ne garantit pas les horaires planifiés (constat du 01/01 : 3 à 4 passages par jour au lieu de 48 pour Drive).

## Première image non confirmée (décision du propriétaire, 01/01/2027)
- `validation_auto.ouverture_artiste_seul` (coupé par défaut, réglage privé) : une vidéo dont la 1re image attend « confirmer que
  c'est bien l'artiste » devient ORANGE (publiable) seulement si UNE seule personne s'y voit, si le fichier source est le clip
  ou la banque du seul artiste (aucun invité connu sur ce fichier, aucune annotation par passage) et si un visage est retrouvé
  au début du fichier exporté. Plusieurs visages, clip avec un invité, photo, doute ou lecture impossible = reste rouge.
- Une validation automatique ne « confirme » jamais une source : seules les validations du propriétaire le font.

## Vidéos rouges et production (décisions du propriétaire, 01/01/2027 au soir)
- Une vidéo rouge ne compte jamais dans la réserve. Le chef d'agence classe le stock de chaque compte : publiables, programmées,
  publiées, en fabrication, corrigeables (correction automatique allumée), en attente du propriétaire, inutilisables (`chef.sante`).
- Un morceau dont 2 vidéos échouent pour la même raison sur un compte (ou 3 toutes raisons confondues) est mis en attente sur CE
  compte seulement ; les autres morceaux et l'autre compte continuent. Il reprend seul dès que ses vidéos bloquées sont réglées
  (validées, refusées, corrigées), ou par `agence.chef.stock.reprises`.
- 2 morceaux d'un même artiste suspendus pour la même raison sur un compte (ex. plus d'ouverture propre) : l'artiste y est mis
  en attente pour cette raison ; les autres artistes et l'autre compte continuent.
- Des vidéos qui attendent le propriétaire n'arrêtent JAMAIS un compte entier (pas de plafond par défaut, `attente_max_par_compte: 0`).
- Réglages : `agence.chef.stock` (`rouges_meme_cause`, `rouges_max_par_piste`, `morceaux_meme_cause_artiste`,
  `attente_max_par_compte`, `reprises`).
## Bibliothèque des ressources (chantier 3.1, 01/01/2027) — SIMULATION, aucune suppression
- `musique/bibliotheque.py` complète le registre `data/medias.json` (pas de second registre) : chaque ressource reçoit sa classe,
  son expiration, ses dépendances et son utilisation. Le module ne sait PAS supprimer (test `test_aucune_suppression_possible`).
- **Permanentes** (jamais proposées) : choisies par le propriétaire (`data/bibliotheque.json` → `permanents`), banques
  (`banque-*`, lifestyle, football, séries, références, musiques), dossier permanent de Google Drive. 3 à 5 par artiste (`quotas`).
  Le programme peut SUGGÉRER (`suggestions`), le propriétaire choisit.
- **Éphémères** (clips officiels, rushes, sons promotionnels, teasers d'une campagne) : proposables 5 jours après la fin
  OFFICIELLE de leur DERNIÈRE campagne (constat « terminée » du site), préavis de 24 h, prolongation et protection possibles.
  Une campagne en cours, suspendue, inaccessible ou inconnue n'est JAMAIS considérée comme terminée.
- Retenue tant qu'il reste : référence protégée, remontage demandé, vidéo validée non publiée, publication programmée,
  publication sans soumission confirmée, montage en cours, passage à conserver pas encore extrait, fichier absent ou empreinte non prouvée.
- Vue privée pour Studio : `python -m musique.bibliotheque --ecrire` → `data/bibliotheque_vue.json` (branchée sur aucun workflow
  tant que le propriétaire n'a pas validé la mise en service). Journaux : compteurs seulement.
- Conditions STRICTES (01/01 au soir, `validation.ouverture_refus`), toutes exigées : une seule personne ; visage ≥ 0,20 de la
  hauteur au montage (`ouverture_visage_min`) ; `net` vrai dans la fiche (fiche ancienne sans `net` = non prouvé) ; visage ≥ 0,12
  sur la PREMIÈRE image du fichier exporté (`ouverture_visage_export_min`) ; miniature non remplacée après le montage ; passage
  jamais corrigé par le propriétaire. Ces seuils ont un plancher : on peut les durcir dans les réglages, jamais les baisser.
- Identité : « confirmee » (validée par le propriétaire, ou annotation) n'est jamais confondue avec « probable » (acceptée par la
  règle) : écrit dans `niveau()["ouverture"]`, `controle_auto.ouverture` et `validation_auto.ouverture` de la décision.
- Bibliothèque durable `data/ouvertures_validees.json` (dépôt PRIVÉ, `musique/ouvertures_validees.py`) : passages validés
  personnellement par le propriétaire et passages qu'il a corrigés (« ce n'est pas l'artiste »), jamais retirés, jamais
  alimentés par une validation automatique. Mise à jour : `python -m musique.ouvertures_validees`.
- Au montage, une ouverture propre est cherchée dans TOUTE la matière de l'artiste avant d'en rendre une incertaine ; s'il n'en
  reste aucune, la fiche porte `ouverture.epuisee` (jamais de correction automatique en boucle). `ouvertures_validees.restantes(clé)`
  donne le nombre maximum d'ouvertures propres encore libres (None = inconnu).

## Avant tout montage : contrôle préalable, paroles, passages répétés (02/01/2027)
- `avant_montage.controle_prealable` : vert / orange / rouge pour (campagne, compte, morceau, passage) avec contrôles, motifs et
  résolutions dans l'ordre. Branché dans l'agence (`agence.retirer_prealable`) derrière `controle_avant_montage.actif` (COUPÉ par
  défaut ; `prealable: false` le coupe seul). Rouge = montage non commandé pour CETTE piste seulement ; compteur persistant
  `montages_evites` dans `data/agence.json` (total, par cause, une fois par jour et par piste).
- Recherche de paroles tracée : `recherche_paroles.rechercher` ; sites interrogés ou non et pourquoi : `docs/SOURCES_PAROLES.md` ;
  historique `data/recherches_paroles.json` (`paroles_recherche.delai_heures`, 24 h). Les `.lrc` / `.txt` du dossier `paroles/` des
  données sont branchés sur la bibliothèque des morceaux (source `fichier_local`) après vérification du morceau et de la version.
  Une transcription à l'écoute seule porte le statut `ecoute_seule` : jamais « vérifiée ».
- `musique/passages_repetes.py` : sections répétées d'une transcription du morceau entier, consensus par ligne, question unique
  (lignes divergentes seulement), comparaison des occurrences du refrain, fin sans paroles retirée. Dans `run.py` derrière
  `choix_passage.actif` (COUPÉ par défaut ; `fin_sans_paroles_max` 4 s).
