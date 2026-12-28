# Clipping Musique — règles pour Claude

## RÈGLES PERMANENTES (28/11, demandées par le propriétaire — toujours les appliquer)
1. **Numéro de série** : chaque vidéo fabriquée reçoit son propre numéro (M0001, M0002…), jamais réutilisé ;
   refaire une vidéo donne un NOUVEAU numéro (l'ancienne n'est jamais écrasée). Fichier : `<numéro>_<artiste>_<son>.mp4`.
2. **Couleurs de marque : blanc + bleu Tiffany (#81D8D0)** — salle de projection, visuels. **Paroles : ROSE depuis le 16/12** (voir règle 8).
3. **Écriture ultra raffinée, rendu « super HD »** : lettres parfaitement nettes (aucun flou ni contour sur la lettre),
   léger espacement, ombre douce, EFFET BRILLANT (29/11) : halo néon de la couleur du mot + reflet de lumière qui
   balaie chaque mot à son apparition — STYLE VALIDÉ le 30/11 (M0017, M0018) : on le garde tel quel. Toujours vérifier une image
   en pleine résolution avant d'envoyer.
4. **Rien d'écrit sur la vidéo pour l'artiste** (pas de @LaFouine…) : les @ et hashtags restent dans la LÉGENDE.
5. **Accords (30/11)** : le propriétaire a les accords des artistes qu'il donne — NE PLUS LUI POSER LA QUESTION.
   Quand il annonce un artiste, mettre `accord: true` avec la note « accord confirmé par le propriétaire le <date> ».
6. Les raisons de refus de la salle de projection sont lues et corrigées (ex. paroles : `corrections` de l'artiste,
   mots ou phrases entières).

7. **Publication AUTO de nouveau depuis le 13/12** : Buffer programme les vidéos VALIDÉES sur TikTok, 3 par jour à 15 h 30, 18 h 30 et 21 h (heure de France, demande du 16/12 ; créneaux "HH:MM" acceptés dans `heures`), `publication_auto: true`. Ce qui suit (07/12) reste valable pour les vidéos que le propriétaire poste lui-même.
   **Publication à la main (07/12)** : le propriétaire poste LUI-MÊME sur TikTok (pour choisir le son TikTok).
   `publication_auto: false` (Buffer coupé). Pour chaque vidéo à poster : version HD ≤ 14 Mo (`<code>_hd.mp4`,
   2 passes, 1080×1920) envoyée dans la salle (Artifact asset:true, noter avec `sync_artifact.py assets` → clé `hd`),
   légende dans `decisions[code].legende`, son dans `decisions[code].son_tiktok` → la salle affiche
   « Télécharger (HD) » + « Copier la légende » + lien du son. Montage : `transition_fondu` 0,25 s, `--tags`
   pour choisir les ambiances, vidéos collées aux paroles (THEMES dans visuels.py), `--rapide` disponible.

8. **Rendu (08/12)** : TOUJOURS l'effet sombre (étalonnage « sombre », il cache la faible qualité des vidéos) ;
   **ÉCRITURE (16/12, validée sur M0050) : style « calligraphie »** (`neon_intensite: calligraphie`) = même modèle que
   « padres » (un mot à la fois au milieu, montage et effet sombre inchangés) mais police calligraphie **Monsieur La Doulaise**
   (gratuite, OFL, proche de Bickham Script), lettres rose pastel #FFB6D5 + petit halo rose poudré #DA76A2, majuscule ornée
   au début de chaque mot (pas tout en majuscules), petits mots sur la MÊME ligne, ~660 px de large max, lettres un peu
   épaissies (\bord1.6). Refusés : fond blanc, défilement de phrases de bas en haut.
   Ancien style (avant le 16/12) : style « padres » (09/12, photos du propriétaire) : police Kanit SemiBold, TOUS les
   mots en bleu Tiffany, PLUS PETITS que « forte » (jugé trop grand), rendu BRUT (09/12 : juste un TOUT PETIT halo néon, pas de reflet ;
   juste une ombre légère pour la lisibilité) (`neon_intensite: padres`) ;
   vidéos lifestyle DIFFÉRENTES à chaque vidéo (09/12 : une vidéo DIFFÉRENTE à chaque extrait, celles des 4 dernières vidéos passent derrière toutes les autres ; `part_extraits` 0,45).
   Paroles d'une exclu : relevées sur une vidéo de référence → `.lrc` mot à mot + `--paroles-exactes`
   (pas de réalignement) ; sinon `--decalage-paroles` pour corriger un décalage.

9. **Qualité TikTok (20/12)** : TOUJOURS envoyer à Buffer la VERSION MAÎTRE (CRF 17, ~50 Mo), jamais la version allégée de 13 Mo
   (elle ne sert qu'à l'aperçu dans le chat). TikTok ne permet pas de remplacer la vidéo d'un post publié : il faut le supprimer
   dans l'appli puis republier.

10. **Début / miniature (20/12)** : deux vidéos ne doivent JAMAIS commencer par la même image (la 1re image sert de miniature
   TikTok). Le 1er plan de chaque vidéo est un extrait DIFFÉRENT de toutes les vidéos déjà faites pour le même son.

## Règle d'or (demandée par le propriétaire)
**Rien de payant sans son accord explicite, AVANT de le faire.** Aucune API d'IA payante, aucun abonnement,
aucune option payante (Buffer, Pexels, GitHub, hébergeurs…). En cas de doute : demander d'abord, ne rien lancer.
Tout tourne avec des outils gratuits : librosa, faster-whisper, MediaPipe, PySceneDetect, NudeNet, ffmpeg,
API Pexels gratuite, plan gratuit Buffer, GitHub Actions gratuit.

## Tout dans le cloud (le propriétaire ne veut RIEN sur son ordinateur)
- Le CODE est dans le dépôt **public** `humanabconsulting-bit/clipping-musique` → minutes GitHub Actions
  **gratuites et illimitées** (les 2 000 min/mois des dépôts privés sont déjà presque toutes utilisées par le stream).
- Les DONNÉES sont dans le dépôt **privé** `humanabconsulting-bit/clipping-musique-donnees` :
  `config/reglages.json`, `data/*.json`, et les Releases (`entrees`, `banque`, `clips-AAAA-MM`, `recuperees`).
  Les workflows le récupèrent avec le secret `DONNEES_TOKEN` dans le dossier `donnees/` (variable `DONNEES`).
- Ne jamais écrire de données privées (accords, buffer_id, légendes à venir) dans le dépôt public.
- Les journaux des workflows sont publics : ne jamais y afficher de secret.
- Liens YouTube : YouTube bloque les serveurs du cloud → le propriétaire dépose les FICHIERS dans la Release
  `entrees` (ou les envoie à Claude dans le chat, et Claude les dépose).
- NE JAMAIS modifier le dépôt `clipping-auto` (programme stream) : on copie, on n'importe pas.

## Façon de travailler avec le propriétaire
- Français simple (il écrit souvent en darija). Une seule étape à la fois (deux au maximum), puis attendre « c'est fait ».
- Ne jamais lui demander de coller des clés ou mots de passe dans le chat (secrets GitHub uniquement).
- Horaires toujours en heure de France (Europe/Paris).

## Droits d'auteur (important)
- Visuels autorisés UNIQUEMENT : banque lifestyle du propriétaire, clip officiel du MÊME artiste que le son
  (nom de fichier commençant par la clé de l'artiste), vidéos libres de droits Pexels. Jamais le clip d'un autre
  artiste, jamais une autre musique.
- Chaque artiste a `accord` (true/false) + `accord_note` dans `config/reglages.json` : **publication refusée**
  tant que `accord` n'est pas `true` (vérifié au planning ET juste avant l'envoi à Buffer).
- `contenu_de_marque` (false par défaut) : si true → « Publicité » dans la légende + rappel de cocher l'option
  « contenu de marque » à la main dans TikTok (l'API Buffer ne le permet pas à notre connaissance).

## Dossiers et mode react
- Releases : `sons` (morceaux), `entrees` (paroles, vidéos à découper), `banque-generale` (lifestyle, tous les artistes),
  `banque-reacts` (`<cle>__<streamer>_….mp4`, seulement pour cet artiste), `banque-<cle>` (anciennes vidéos de l'artiste).
- Mode `react` : streamer en haut (1/3, recadré sur sa caméra), vidéos de l'artiste / lifestyle en bas (2/3) sur le beat,
  paroles au milieu, son du morceau. Jamais le react d'un autre artiste ; streamer crédité dans la légende.

## Mode `base` (demandé le 24/11 — à retenir)
- Le propriétaire donne UNE vidéo (souvent par WeTransfer) : elle sert de BASE, avec SON PROPRE SON.
- Montage : la base reste le fil conducteur, images synchronisées avec le son ; ~30 % des mesures (`part_extraits`)
  sont remplacées par de petits extraits (banque de l'artiste + banque générale), jamais deux extraits de suite,
  jamais sur le 1er plan ; paroles de la vidéo au MILIEU, style néon blanc / bleu Tiffany, image assombrie.
- Lancement : workflow « Clips musique », mode `base`, source = le fichier déposé dans `entrees`.

## Crédit sur la vidéo
- 24/11 : plus de @artiste écrit sur la vidéo (`credit_sur_video: ""`) ; il sera remplacé par le nom de la chaîne
  quand elle existera (mettre "@nomdelachaine"). La légende TikTok garde la mention @artiste.

## Produire une vidéo en peu d'étapes (économie de tokens, 04/12)
1. `python3 outils/produire.py monter --mode son --source <fichier> --artiste <cle> --titre "<son>" --passage 0:28-1:10`
   (lance, attend, résume en ~8 lignes, fabrique les aperçus, affiche DOSSIER et A_ENVOYER) ;
2. Artifact publish asset:true avec les fichiers A_ENVOYER → écrire le résultat dans <DOSSIER>/assets.txt ;
3. ArtifactData get etat/resume (pour sa version) → `python3 outils/produire.py salle <DOSSIER> <DOSSIER>/assets.txt <version>`
   → passer le JSON affiché à ArtifactData batch. Ne pas relire les journaux complets.

## Salle de projection (tableau de bord)
- Artifact : https://claude.ai/artifact/DkaXyHfxBeniePiM27KAxT (page : `artifact/salle-de-projection.html`).
- Le propriétaire y regarde chaque vidéo (aperçu 720p), valide ou refuse avec raisons + explication ; planning des
  créneaux TikTok calculé dans la page ; onglets Artistes (accords) / Matière (banques, HD) / Règles.
- Après chaque montage, et quand il le demande : synchroniser avec `outils/sync_artifact.py` (procédure en tête du
  fichier) : 1) ArtifactData list `decisions` → `rapatrier` ; 2) `apercus` + envoi des aperçus (Artifact asset:true)
  → `data/assets_artifact.json` ; 3) `ecritures` → ArtifactData batch. LIRE les raisons des refus et en tenir compte.

## Codes et réglages
- Codes courts `M0001`… dans `data/clips.json`. Clips 1080×1920, 30 i/s, ~16 Mo, 15–30 s par défaut.
- `auto_approuver: false` : rien ne part sans validation (tableau de bord, ou workflow « Valider ou rejeter »).
- Publication : TikTok **@clipgamebybon4** (décision du propriétaire le 30/11 : cette chaîne devient la chaîne musique,
  elle servait avant à la campagne CLIPUP du programme stream). Compte Buffer n°4 : secret `BUFFER_API_KEY_MUSIQUE`
  dans CE dépôt (même clé que `BUFFER_API_KEY_CLIPUP` du stream). Pour commencer : 1 seul créneau par jour, 19 h (heure de France, décision du 30/11).
  Dépôt public tampon `media-temp` partagé avec le stream, fichiers préfixés `musique-` (accès via DONNEES_TOKEN).
- Les décisions de la salle de projection n'arrivent dans le dépôt de données qu'à la synchro faite par Claude :
  synchroniser après chaque série de validations, sinon rien n'est planifié.

## Campagnes 2424media (phase 1 sécurisée, 22/12) — voir `outils/2424/README.md`
- Outils dans `outils/2424/` : `lecture/` (lecture seule, requêtes d'écriture bloquées) et `actions/` (participer,
  soumettre) verrouillées. Données dans le dépôt PRIVÉ : `data/campagnes.json`, `publications_2424.json`,
  `stats_2424.json`, `journal_2424.json` ; interrupteur `auto_2424` dans `config/reglages.json`.
- **Tout est arrêté par défaut** (`auto_2424.actif: false`) et **en simulation** (`dry_run: true`). Réglage manquant ou
  invalide = arrêté. Une action réelle exige `dry_run: false` ET `DRY_RUN=false` ET l'autorisation écrite ET `--confirmer`.
- **Jamais sans l'accord du propriétaire** : rejoindre une campagne (= contrat), soumettre un lien, activer
  l'automatisation, couper la simulation, créer un secret / une tâche planifiée / un workflow.
- Session : uniquement par le secret réseau de l'environnement (`SESSION_2424_RESEAU=1`). Ne jamais lire, copier ni
  réutiliser une session collée dans le chat ; ne jamais l'écrire dans un fichier, un commit ou un journal.
  Session expirée → verrou : demander au propriétaire de la renouveler, puis relancer une fois avec `--session-renouvelee`.
- Lecture : ne jamais cliquer « Non merci » / « Oui » sur la fenêtre « Bibliothèque de clips » (elle est cachée localement).
- Tests (faux site local) : `node --test --test-concurrency=1 outils/2424/tests/*.test.js`.

## Autonomie supervisée (23/12) — chef d'agence, récupération, centre de contrôle
Le propriétaire a demandé (23/12) que la production devienne autonome : il ne veut plus être sollicité pour les
décisions techniques ordinaires, seulement pour les résultats, les nouvelles campagnes, les publications, les gains
et les vrais problèmes. **Ces autorisations ne s'appliquent qu'après sa validation finale** : jusque-là tout reste
arrêté / en simulation. Une fois activées, elles REMPLACENT, dans leurs limites, l'ancienne règle « son accord pour
chaque campagne et chaque publication » :
- **Campagnes** (`musique/agence.py`, toutes les 3 h) : anciennes campagnes actives gardées (jamais abandonnées pour
  une nouvelle) ; nouvelle offre → PARTICIPER seulement si TOUS les critères de `agence.criteres` sont remplis
  (TikTok, rémunération, budget, dates, brief lu en entier, artiste avec `accord: true`, aucun mot bloquant) ;
  le moindre doute → A_EXAMINER (mise de côté et signalée, jamais rejointe seule) ; clôturée / épuisée → ARRETER.
  « X interdit » dans un brief est une CONTRAINTE de montage, pas un refus.
- **Production** : 3–4 variantes au départ par campagne, puis stock entretenu (vidéos faites, programmées, publiées
  comptées ; refusées non comptées) ; montage différent à chaque variante ; une source manquante ne bloque que sa campagne.
- **Comptes** : 3–4 vidéos par compte et par jour, jamais le même son deux fois le même jour sur un compte, charge répartie.
- **Validation par exception** : notification (campagne, vidéos, aperçus, compte, planning, avertissements) ; si elle
  a été DÉLIVRÉE, sans opposition pendant le délai (2 h) et tous les contrôles bons → approuvée. Toute situation
  ambiguë ou non conforme reste bloquée. Contenu de marque à cocher, son TikTok imposé : jamais en automatique.
- **Après publication** (`musique/suivi.py`) : lien TikTok récupéré par Buffer et vérifié, échecs et doublons
  signalés, file « à soumettre » ; la soumission reste l'action verrouillée de `outils/2424/actions/`.
- **Interrupteurs** (`config/reglages.json` → `agence`, tous `false` par défaut ; réglage manquant = arrêté) :
  `actif`, `participation_auto`, `production_auto`, `validation_par_exception.actif`, `pause`, `campagnes_en_pause`,
  `comptes_en_pause`. Le centre de contrôle écrit aussi des ordres dans `data/commandes.json` (pause générale /
  campagne / compte, refuser, approuver, annuler une publication pas encore faite), appliqués par la publication.
- **Récupération des sons et clips** (`musique/sources.py`) : banque → ressources de la campagne → liens directs
  (Drive, WeTransfer, SwissTransfer, Dropbox…) → recherche du clip officiel (YouTube Data API officielle avec une clé
  gratuite, sinon MusicBrainz) → demande du fichier à l'artiste / au label → import manuel. **Pas de téléchargement
  automatique depuis YouTube** (conditions de YouTube, même avec l'accord de l'artiste) ni de service type Loader.to.
  Chaque fichier : contrôle, son vérifié, morceau identifié contre le master, son extrait par FFmpeg s'il manque.
- **Centre de contrôle** : page de l'agent du Mac http://127.0.0.1:8766 (vue générale, campagnes, salle, planning
  multi-comptes, production, erreurs, ordres). Ne publie rien elle-même.
- Restent TOUJOURS interdits sans accord : payer quoi que ce soit, contourner une protection, acheter des vues /
  faux engagement, réutiliser une session exposée, publier sans les contrôles.

## Dépôt de fichiers
- Le propriétaire donne la matière par artiste (clips, vidéos) : lien WeTransfer / Drive dans le chat, ou fichiers.
- Claude écrit le lien dans `a-deposer/<dossier>/lien.txt` du dépôt PRIVÉ (ou les fichiers dans ce dossier),
  pousse, puis lance le workflow « Déposer des fichiers » (dossier + artiste). Jamais de lien dans un champ de
  workflow : les journaux du dépôt public sont visibles par tous.

## Retours du propriétaire (24/11) — à faire
- ✅ Typographie : style « neon » d'après son exemple (vibe lyrics) : UN mot à la fois, Montserrat Black énorme,
  blanc / bleu Tiffany (#81D8D0, choisi le 28/11 — remplace le turquoise) en alternance avec halo, images assombries (étalonnage « sombre »), pas d'accroche.
  Réglages : styles_paroles, couleurs_neon, etalonnage. Pas encore fait : la texture « usée » des lettres.
- Paroles (24/11) : 1) fichier fourni ; 2) son déjà sorti → paroles cherchées sur LRCLIB / lyrics.ovh (gratuits) ;
  les deux sont VÉRIFIÉES contre ce qui est entendu (≥ 35 % de mots communs) ; 3) sinon Whisper large-v3-turbo sur la
  voix séparée (Demucs), consigne avec le nom de l'artiste + `vocabulaire`, mots incertains cachés, `corrections`
  (général et par artiste) appliquées. Claude peut relire la transcription et proposer des corrections.
- Qualité (24/11) : « de bonnes vidéos ou rien » → `qualite_min_px` (720) écarte les sources trop petites ;
  encodage CRF 17 preset slow (plus de plafond 16 Mo) ; pas de zoom (tremblements) ; texte néon sans contour sombre.
  Les vidéos WhatsApp et les clips 640×360 de La Fouine sont SOUS ce seuil.
- Façon de travailler : il annonce l'artiste, donne la matière (vidéos, clips), puis Claude lance le montage.

## Diagnostic d'accès autonome aux données privées
- En cas d'erreur `could not read Username for github.com` dans une session Claude neuve, lancer `python3 outils/acces_donnees.py` depuis le dépôt de code. Ce test ne publie rien et ne modifie aucun dépôt distant.
- `GIT_OK` : l'accès Git en lecture fonctionne déjà. `GH_HELPER_OK` : l'accès GitHub CLI fonctionne et peut fournir les identifiants à Git sans les afficher. Pour récupérer une copie de travail de lecture absente, relancer avec `--clone <nouveau-dossier-local>` (ne jamais écraser un dossier existant). Le helper n'est pas persisté dans la configuration Git.
- `ACCES_NON_VERIFIE` ou `API_OK_GIT_ECHEC` : signaler le résultat, ne pas demander de jeton dans le chat, ne pas répéter en boucle. Faire effectuer les opérations distantes par les workflows existants qui utilisent DONNEES_TOKEN. Le diagnostic ne prouve pas les droits d'écriture de la session Claude.
- Le workflow `Diagnostic privé (lecture seule)` peut être lancé manuellement pour contrôler le secret existant dans GitHub Actions, sans montage, publication, participation ni soumission. Ne pas dupliquer les tâches de production. Aucun contenu privé n'est affiché dans les journaux.

## Bibliothèque de clips 2424 — procédure pour les montages déjà fournis
- Lors de la lecture de la fiche après participation et des campagnes déjà rejointes, conserver uniquement
  le signal `bibliotheque_proposee` dans les données privées. La carte permanente « Ouvrir la bibliothèque »
  est aussi un signal. Ne jamais copier le code personnel, les liens privés ou le bloc d'accès dans le brief,
  les journaux, les captures, les messages, le dépôt ou un service tiers. En lecture, ne répondre à aucune invitation.
- Le propriétaire ouvre lui-même la bibliothèque avec son code personnel sur le site indiqué dans la campagne.
  Utiliser les fichiers autorisés déposés localement. Le connecteur de projection ne se connecte pas à la bibliothèque.
  **Remplacé le 25/12 (« Option B automatique »)** : voir « Connecteur de la bibliothèque 2424 » plus bas.
- Le Mac prépare un dossier par campagne active signalée dont le budget restant atteint 100 €.
  Ne pas envoyer les prêts-à-poster dans la banque Lifestyle ni les traiter comme des masters audio.
  Priorité à la version sans texte pour l'adaptation. Garder les originaux intacts. Conserver les crédits.
- Si l'écriture est incrustée, demander une version sans texte si nécessaire. Ne pas recouvrir, effacer ou
  doubler l'écriture. Si les droits de modification, le son ou les mots restent incertains, laisser en contrôle.
  La calligraphie rose ne s'applique qu'aux sources Full HD confirmées sans texte, avec adaptation autorisée,
  paroles vérifiées et minutées et contrôle OCR sans alerte. Ne jamais inventer un mot.
- Relire le brief intégral, vérifier la musique imposée, les voix, les formats interdits, les doublons, les images
  sensibles, la miniature et les droits. Le contrôle automatique ne certifie pas ces points.
  Aucun aperçu local n'est une validation. Ne jamais l'envoyer directement à Buffer ou à 2424.
  Voir agent/BIBLIOTHEQUE.md pour les formats et les tests.

## Reprise locale et identification
- Vérifier les fichiers disponibles dans les bibliothèques autorisées avant de demander une nouvelle copie.
- Une égalité entre plusieurs candidats ISRC se résout automatiquement uniquement si leurs contenus sont identiques.
- À la synchronisation, réutiliser la tâche locale de la même campagne si une source disparue revient avec la même empreinte. Préserver les autres erreurs et les validations.
- Garder les aperçus locaux distincts des masters. Vérifier le brief de chaque campagne même pour une source partagée.

## Améliorations du 25/12 (validées par le propriétaire)
- **Buffer** : contrôle de connexion toutes les heures (`comptes-buffer.yml`, état dans `data/comptes_buffer.json`) ; un compte
  refusé (401) sort de la capacité et du planning ; une NOUVELLE panne fait échouer le passage → e-mail GitHub + ligne 🔴 dans la notification.
- **Dépôt Google Drive** (`musique/drive.py`, `drive.yml` toutes les 30 min, même Mac éteint) : `Clipping Musique/Campagnes/<Artiste>/<Campagne>/{Audio,Clips,Rushs}`,
  `Lifestyle/`, `Archives/`. Dossiers créés pour chaque campagne active, archivés (déplacés) à la fin, rien supprimé. Accès : secret `GDRIVE_SA_JSON`
  (compte de service gratuit, dossier partagé en Éditeur). État : `data/drive.json` ; réglage `drive.actif` / `drive.racine`.
- **Ressources** : une seule ressource suffisante lance la production ; albums → seulement 3–5 titres prioritaires demandés (`prioriser_titres`).
  Demandes regroupées en UN message court (`agence demandes`), seulement ce qui bloque, jamais répété (`demandes-detail` = version longue).
- **Budget non confirmé** (0 € lu juste après une lecture > 50 %) → EN_ATTENTE_BUDGET, pas de production.
- **Campagne terminée** : posts Buffer FUTURS annulés automatiquement si la fin est formelle (`annulation_auto_campagnes_finies`) ;
  jamais un post parti ni à moins de 15 min ; doute → signalé seulement.
- **Statistiques** (`performances.py`) : chiffres à 24 h / 48 h / 7 j, par compte, horaire, durée, montage, ambiance, début, campagne ;
  `preferences` (seulement si prouvé) → horaires proposés, ambiances (1 variante sur 2) et durée cible (toujours dans 30–45 s).

## Connecteur de la bibliothèque 2424 (25/12, « Option B automatique » validée par le propriétaire)
- `outils/2424/bibliotheque/connecteur.js` : sur une campagne REJOINTE, seule exception à la lecture seule = l'action du site
  qui charge la carte « Bibliothèque » (identifiant `40a5cfb0…`, corps exactement `[id]`) ; si l'identifiant change → arrêt
  `ACTION_CHANGEE`. Le code personnel reste EN MÉMOIRE (jamais écrit, masqué dans les erreurs) ; aucun lien de téléchargement
  stocké. Sur le portail : seulement GET + POST `/connexion`. Téléchargement par l'événement `download`, version SANS sous-titres,
  jamais les onglets au son modifié (speed up, slowed).
- `musique/bibliotheque.py passage --a-deposer` (tâche planifiée 2424, étape 4 sexies) : campagnes rejointes, budget ≥ 100 €,
  réserve < 6 vidéos « à habiller » ; 4 fichiers max par passage ; campagne sans bibliothèque revue une fois par jour.
  Classement `a_habiller` / `matiere` / `inutilisable` (champ `classe_bibliotheque`, type `bibliotheque_2424`), doublons par sha256.
  La session Claude ne peut pas envoyer de gros fichiers dans les Releases : fichiers poussés dans `a-deposer/<release>/` du dépôt
  privé, puis workflow `deposer.yml` (dossier + artiste, lignes `A_DEPOSER`) qui les range et note `emplacements`.
- Chef d'agence : sans son complet, une vidéo `a_habiller` de la bibliothèque sert de BASE (son d'origine du titre).
- État : `data/bibliotheque_2424.json` (onglets, inventaire, fichiers déjà pris — jamais de code ni de lien).

## Rallonge intelligente (25/12, demandée par le propriétaire — réflexe permanent)
- Une vidéo avec son un peu trop courte (ex. 29 s de la bibliothèque 2424) n'est plus refusée : `musique/rallonge.py`
  (appelé par run.py en mode base) la garde jusqu'au dernier temps, colle un plan LIFESTYLE (banque générale, qualité,
  luminosité proche de la fin, pas vu dans les 4 dernières vidéos) et prolonge le son en reprenant les dernières mesures
  entières sur le tempo (raccord 30 ms, fondu de sortie) jusqu'à 30 + 2 s. Pas de silence, pas de ralenti.
- Au plus 12 s à combler. Au-delà (ou rallonge impossible) : le son complet est demandé au propriétaire en UNE
  notification courte (campagne, titre, dossier Drive où le déposer) ; une fois déposé, le montage repart seul.

## Banque lifestyle intelligente (25/12)
- `musique/plans.py` : une vidéo de la banque générale de plus de 20 s est découpée en PLANS de 3–8 s (changements de scène
  PySceneDetect, 8 plans max par minute, les meilleurs : netteté, lumière, mouvement), classés (ambiance nuit / jour / intérieur,
  énergie, émotion, tempos compatibles, teinte) ; doublons écartés par empreinte d'image. Aucun fichier copié : un plan =
  `source` + `debut` / `fin` dans `data/banque.json` (la fiche d'origine est marquée `decoupee`). Pas de reconnaissance faciale.
- Fait à l'indexation des nouvelles vidéos ; pour les anciennes : `python -m musique.banque decouper`.
- Le montage (et la rallonge) lisent le plan dans le fichier d'origine au bon moment.

## Transfert des bibliothèques et passage 2424 sans répétition (28/12)
- **Autorisation du propriétaire (28/12)** : les fichiers des bibliothèques 2424 peuvent être écrits directement sur `main` du dépôt
  PRIVÉ, seulement pour leur récupération, leur classement et leur indexation. Validation des publications et soumission : inchangées.
- La session planifiée laisse les vidéos et leur fiche sur sa branche `claude/*` ; ne plus faire de « retrait provisoire ».
  `musique/transfert.py` (workflow `deposer.yml`, toutes les 3 h, sans Claude) contrôle l'empreinte, écarte les doublons, envoie dans
  la Release, RELIT la Release (taille + sha256), puis seulement inscrit la fiche et le « déjà téléchargé » sur `main`.
  Anciens commits à reprendre : champ `commits` du workflow. Mémoire des erreurs : `data/blocages.json`.
- `outils/consolider_branches.py` accepte `a-deposer/` et les fiches de bibliothèque ; tout autre fichier inattendu arrête encore la consolidation.
- Pas de nouveau téléchargement pour une campagne tant que des fichiers attendent leur rangement.
- `outils/2424/passage.py` : tout le passage planifié en UNE commande ; message final + `NOTIFIER oui|non`. Un blocage est annoncé une
  seule fois (`blocage_signale` / `blocage_resolu` dans le journal), réessayé en silence, clos seul.
- Page de campagne illisible (`PAGE_CHANGEE`) : un essai par jour avec le même lecteur ; reprise immédiate si le programme est corrigé.
- Campagne payée à la vidéo (ex. Fabregas, 1 € dès 500 vues) : lue, mais laissée `A_EXAMINER` (critères écrits seulement pour un prix aux 1000 vues).
