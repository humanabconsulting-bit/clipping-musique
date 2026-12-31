# Intégration 2424media (phase 1 — sécurisée)

Outils pour **lire** les campagnes 2424media et, plus tard, **rejoindre** une campagne ou **soumettre** un lien TikTok.
2424media n'a pas d'API officielle connue : on pilote un navigateur (Playwright/Chromium) avec la session du propriétaire.

**État au 22/12 : tout est arrêté** (`auto_2424.actif: false`) **et en simulation** (`dry_run: true`).
Aucune tâche planifiée et aucun workflow ne lancent ces outils.

## Règles de sécurité (dans le code, testées)

| Protection | Où |
|---|---|
| Interrupteur : rien ne démarre si `auto_2424.actif` n'est pas exactement `true` (manquant / invalide = arrêté) | `commun.js` → `verifierActif()` |
| Simulation (DRY_RUN) active par défaut : elle ne se coupe que si `DRY_RUN=false` **et** `auto_2424.dry_run: false` | `commun.js` → `enSimulation()` |
| En simulation, une action n'ouvre **même pas** le navigateur : elle écrit seulement « aurait fait … » dans le journal | `actions/*.js` |
| Lecture : navigateur qui **bloque toute requête d'écriture** (POST, PUT, PATCH, DELETE) — un clic par erreur ne peut rien envoyer | `authentification.js` → `ouvrir({ lectureSeule: true })` |
| Lecture : seuls les onglets Aperçu / Soumettre / Mes vidéos / Mes gains peuvent être cliqués ; le dossier `lecture/` n'importe jamais `actions/` | `navigation.js`, test « séparation » |
| Fenêtre « Bibliothèque de clips » : cachée **dans notre navigateur seulement**, jamais de clic « Non merci » / « Oui » | `navigation.js` |
| Rejoindre une campagne : statut `EN_ATTENTE_PARTICIPATION` + autorisation écrite du propriétaire + `--confirmer <id>` | `actions/participer.js` |
| Soumettre : campagne rejointe + autorisation de soumission écrite + lien TikTok valide, pas déjà soumis + `--confirmer <lien>` | `actions/soumettre-video.js` |
| Aucun secret dans le code ; journal qui masque session, cookies, en-têtes, e-mails, longs jetons | `commun.js` → `masquer()` |
| Session expirée : arrêt immédiat avec un message clair + **verrou** (plus aucun lancement tant que la session n'est pas renouvelée) | `lancer.js`, `commun.js` |
| Aucun nouvel essai automatique (ni sur erreur réseau, ni sur session expirée) | tout le dossier |

## Fichiers

```
outils/2424/
  commun.js              réglages, interrupteur, DRY_RUN, journal sans secret, verrou de session
  authentification.js    session (secret), navigateur lecture seule, détection de session expirée
  navigation.js          onglets autorisés, cartes de campagnes, fenêtre « Bibliothèque de clips »
  analyse.js             texte des pages → données (sans navigateur ; formats relevés le 20/12)
  statuts.js             16 statuts et passages autorisés
  donnees.js             modèle des fichiers privés + fusion sans doublon
  lancer.js              lanceur commun (protections, journal, code de sortie)
  lecture/               LECTURE SEULE : lire-campagnes, lire-campagne, lire-publications
  actions/               ACTIONS VERROUILLÉES : participer, soumettre-video
  tests/                 faux site local + fausses pages HTML + tests
```

Données (dépôt **privé** `clipping-musique-donnees`, variable `DONNEES`) :
`data/campagnes.json`, `data/publications_2424.json`, `data/stats_2424.json`, `data/journal_2424.json`,
et l'interrupteur `auto_2424` dans `config/reglages.json`.

## Statuts d'une campagne

`DECOUVERTE → ANALYSEE → ELIGIBLE → EN_ATTENTE_PARTICIPATION → REJOINTE → CONTENUS_DISPONIBLES → MONTAGE_EN_COURS →
EN_ATTENTE_VALIDATION → APPROUVEE → PROGRAMMEE → PUBLIEE → SOUMISE → SUIVIE → TERMINEE`, plus `IGNOREE` et `ERREUR`.
On ne peut pas passer à `REJOINTE` sans `EN_ATTENTE_PARTICIPATION` (= accord du propriétaire). Seule exception :
**constater** sur le site une campagne déjà rejointe (noté `origine: constat_site` dans l'historique).

## Lancer uniquement une lecture

Prérequis : session fournie (voir plus bas), `auto_2424.actif: true` dans le dépôt privé.

```bash
DONNEES=../clipping-musique-donnees node outils/2424/lecture/lire-campagnes.js
```
```bash
DONNEES=../clipping-musique-donnees node outils/2424/lecture/lire-campagne.js <identifiant>
```
```bash
DONNEES=../clipping-musique-donnees node outils/2424/lecture/lire-publications.js <identifiant>
```
Ajouter `--sans-ecrire` pour seulement afficher, sans toucher aux fichiers JSON.

## DRY_RUN (simulation)

- Par défaut tout est en simulation. Rien à faire pour la garder.
- Une action réelle exige **les deux** : `auto_2424.dry_run: false` dans le dépôt privé **et** `DRY_RUN=false` au lancement,
  plus l'autorisation écrite et `--confirmer`. Ne jamais faire ça sans l'accord du propriétaire.
- En simulation, le journal affiche par ex. `simulation_participation {"campagne":"…","aurait_fait":"…"}`.

## Fournir la session sans la partager

La valeur de session n'est **jamais** dans le code, le chat, un commit ou un journal.

1. **Secret réseau de l'environnement cloud (choix retenu)** : dans les réglages de l'environnement Claude
   (menu de l'environnement dans la barre de titre de la session → Modifier → « Network secrets »), ajouter :
   hôte `2424media.com`, en-tête `Cookie`, valeur `__Secure-next-auth.session-token=<valeur>`.
   Le proxy ajoute l'en-tête aux requêtes vers 2424media.com ; le programme ne voit jamais la valeur.
   Lancer avec `SESSION_2424_RESEAU=1`. *(Hypothèse à vérifier au 1er essai réel : que Chromium passe bien par le proxy.)*
2. Variante (non utilisée) : variable `SESSION_2424` remplie depuis un secret, gardée en mémoire seulement.

## Renouveler la connexion (session expirée ou exposée)

À faire **par le propriétaire**, sur son ordinateur :
1. Sur 2424media.com : menu du compte → **Se déconnecter** (et « déconnecter tous les appareils » si le site le propose).
2. Se reconnecter normalement.
3. Navigateur → outils de développement (F12) → Application/Stockage → Cookies → `https://2424media.com` →
   copier la valeur de `__Secure-next-auth.session-token` **directement** dans le secret réseau (étape 1 ci-dessus),
   jamais dans le chat.
4. Dire à Claude « session renouvelée » : Claude relance UNE fois avec `--session-renouvelee` (lève le verrou).

## Désactiver immédiatement

Dans le dépôt privé, `config/reglages.json` : `"auto_2424": { "actif": false, "dry_run": true }`.
Effet immédiat au prochain lancement : tout s'arrête (lecture comme action). Supprimer le secret réseau coupe aussi l'accès.

## Ce qui demande la validation du propriétaire

- Activer l'automatisation (`actif: true`) ou couper la simulation (`dry_run: false`).
- Rejoindre **chaque** campagne (= contrat) : autorisation écrite par campagne.
- Autoriser la soumission de liens pour une campagne.
- Créer ou modifier un secret, une tâche planifiée ou un workflow.
- Toute première lecture réelle de 2424media.

## Tests (faux site local, aucune connexion à 2424media)

```bash
node --test --test-concurrency=1 outils/2424/tests/unitaires.test.js outils/2424/tests/navigateur.test.js
```

## Limites connues

- Les formats de page (`analyse.js`) viennent du relevé du 20/12 : à confirmer à la 1re lecture réelle.
  Si la page change, le programme s'arrête avec `PAGE_CHANGEE` au lieu d'inventer des données.
- Les conditions d'utilisation de 2424media n'ont pas été lues : à vérifier avant d'automatiser les actions.

## Liste blanche des requêtes (22/12, après le premier test réel)
`filtre.js` décide de CHAQUE requête du navigateur (lecture et actions) :
- **pages permises** : `/api/auth/session`, `/clipper/campaigns`, `/login` (détection de session expirée), et seulement
  les pages demandées pour ce lancement (`/clipper/offres/<id>` ou `/clipper/campaigns/<id>`) ;
- **ressources techniques permises** : `/_next/static/…`, `/_next/image`, fichiers `.js .css .woff .png…`, scripts,
  styles, polices et images d'autres domaines (sauf mesure d'audience `cloudflareinsights.com`) ;
- **bloqué** : Paramètres, Paiements, Documents, Comptes, Parrainage, Déconnexion, toute autre campagne ou offre,
  tout préchargement Next.js (`Next-Router-Prefetch`, `/_next/data/`, `Sec-Purpose: prefetch`), toute autre page ;
- **écritures** : seul le POST du contrôle Cloudflare (`/cdn-cgi/challenge-platform/…` sur le domaine du site) passe,
  journalisé avec méthode, domaine, chemin raccourci et statut. Tout autre POST est bloqué ; un POST « Cloudflare »
  hors de cette règle exacte est bloqué ET arrête le lancement (`REQUETE_INTERDITE`). PUT / PATCH / DELETE : toujours bloqués.
- « Voir plus » : cliqué seulement s'il est purement local (pas un lien ni un bouton de formulaire) et s'il ne déclenche
  aucune requête ; sinon brief partiel avec `brief_complet: false` et un avertissement.
- `lire-campagnes.js --detail <id>` : liste + UNE offre dans le même navigateur, fusionnées par identifiant.

## Soumissions : mode auto, rattrapage et réception (chantier 2)
- **Réglage** : `data/mode_soumission.json`, écrit seulement par Clipping Studio (`auto`, `comptes_exclus`, `revision`).
  Absent, abîmé ou écrit par un autre : arrêté. Aucun script ne le modifie.
- **Règles** (`musique/suivi2424.py`) : à l'activation, les anciennes vidéos encore admissibles sont comprises.
  Un refus, un report en cours, un compte exclu ou un envoi au résultat incertain bloquent toujours.
- **Avant chaque envoi** (`finale.js`) : réglage, décision, lien, compte et campagne relus en direct.
- **Anti-doublon** : une réservation par numéro TikTok (`data/tentatives_2424/<numéro>.json`), posée avant le clic.
  Après le clic, un lien non retrouvé passe à `A_VERIFIER` et n'est jamais renvoyé seul.
- **Rapprochement** : à chaque consolidation, `data/rapprochement_2424.json` liste corrections certaines et divergences.
- **Collecte** : `lire-gains.js` lit aussi « Mes vidéos » (`stats_2424.json`) ; `session_2424.json` garde seulement l'état.
