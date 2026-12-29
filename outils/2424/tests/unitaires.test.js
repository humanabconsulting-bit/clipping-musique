// Tests sans navigateur : réglages, statuts, analyse de texte, fusion, masquage des secrets, séparation lecture/actions.
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const C = require('../commun');
const S = require('../statuts');
const An = require('../analyse');
const D = require('../donnees');
const { preparerDonnees, FAUSSE_SESSION, nettoyer } = require('./faux-site');
const Fi = require('../filtre');

test.after(() => nettoyer());

const REF = new Date('2026-12-20T12:00:00Z');

test('interrupteur : réglage manquant, invalide ou faux → arrêté et en simulation', () => {
  const cas = [
    [null, 'manquant'], [{ actif: 'true', dry_run: false }, 'texte au lieu de vrai'], [{ actif: false, dry_run: false }, 'actif false'],
  ];
  for (const [auto, nom] of cas) {
    const dir = preparerDonnees({ auto });
    const r = C.reglages2424(path.join(dir, 'config', 'reglages.json'));
    assert.throws(() => C.verifierActif(r), C.ArretDemande, nom);
  }
  const casse = preparerDonnees({ reglagesBruts: '{ pas du json' });
  const r = C.reglages2424(path.join(casse, 'config', 'reglages.json'));
  assert.equal(r.actif, false); assert.equal(r.dry_run, true);
  assert.throws(() => C.verifierActif(r), C.ArretDemande);
  assert.equal(C.reglages2424('/inexistant/reglages.json').dry_run, true);
});

test('DRY_RUN : actif par défaut ; ne se coupe que si la variable ET le réglage disent false', () => {
  const ouvert = { actif: true, dry_run: false, reglage_valide: true };
  assert.equal(C.enSimulation(ouvert, {}), true, 'variable absente');
  assert.equal(C.enSimulation(ouvert, { DRY_RUN: 'FALSE' }), true, 'mauvaise casse');
  assert.equal(C.enSimulation(ouvert, { DRY_RUN: '0' }), true);
  assert.equal(C.enSimulation({ ...ouvert, dry_run: true }, { DRY_RUN: 'false' }), true, 'réglage true');
  assert.equal(C.enSimulation(ouvert, { DRY_RUN: 'false' }), false, 'seul cas réel');
});

test('statuts : 16 statuts ; impossible de rejoindre sans passer par EN_ATTENTE_PARTICIPATION', () => {
  assert.equal(S.STATUTS.length, 16);
  for (const s of S.STATUTS) assert.ok(S.PASSAGES[s], s);
  const f = { statut: 'ELIGIBLE' };
  assert.throws(() => S.changerStatut(f, 'REJOINTE'), /Passage interdit/);
  S.changerStatut(f, 'EN_ATTENTE_PARTICIPATION', 'proposée');
  S.changerStatut(f, 'REJOINTE', 'accord');
  assert.equal(f.historique.length, 2);
  assert.throws(() => S.changerStatut({ statut: 'TERMINEE' }, 'SOUMISE'), /Passage interdit/);
  assert.throws(() => S.changerStatut({}, 'INVENTE'), /inconnu/);
});

test('analyse : nombres, dates et rémunérations en français', () => {
  assert.equal(An.nombreFr('1 064,36 €'), 1064.36);
  assert.equal(An.nombreFr('7,6 k'), 7600);
  assert.equal(An.dateFr('9 janv.', REF), '2027-01-09');
  assert.equal(An.dateFr('20 déc.', REF), '2026-12-20');
  // 23/12 : changements d'année et dates ambiguës (référence 23/12/2026)
  const R = new Date(Date.UTC(2026, 11, 23));
  assert.equal(An.dateFr('9 janvier', R), '2027-01-09', '« jusqu\'au 9 janvier » = l\'année suivante');
  assert.equal(An.dateFr('1 janv.', R), '2027-01-01');
  assert.equal(An.dateFr('31 déc.', R), '2026-12-31', 'fin d\'année : même année');
  assert.equal(An.dateFr('23 déc.', R), '2026-12-23', 'aujourd\'hui');
  assert.equal(An.dateFr('10 déc.', R), '2026-12-10', 'campagne finie il y a moins d\'un mois : pas d\'année suivante');
  assert.equal(An.dateFr('9 janv. 2027', R), '2027-01-09', 'année écrite : gardée');
  assert.equal(An.dateFr('29 févr.', new Date(Date.UTC(2027, 11, 1))) !== null, true);
  assert.deepEqual(An.remuneration('0,50 € / 1 000 vues'), { type: 'vues', montant: 0.5, pour_vues: 1000 });
  assert.deepEqual(An.remuneration('1 € / vidéo dès 500 vues'), { type: 'video', montant: 1, seuil_vues: 500 });
});

test('fusion : campagne déjà enregistrée → mise à jour sans doublon, décisions gardées', () => {
  const f = D.vide.campagnes();
  const lue = { id: 'fauxoffre00000001', titre: 'ARTISTE - SON', budget_restant: 774, statut_site: 'offre' };
  assert.deepEqual(D.fusionnerCampagnes(f, [lue], 't1').ajoutees, ['fauxoffre00000001']);
  f.campagnes.fauxoffre00000001.statut = 'ELIGIBLE';
  f.campagnes.fauxoffre00000001.score = 72;
  const b = D.fusionnerCampagnes(f, [{ ...lue, budget_restant: 700 }, lue], 't2');
  assert.equal(b.ajoutees.length, 0);
  assert.equal(Object.keys(f.campagnes).length, 1);
  const c = f.campagnes.fauxoffre00000001;
  assert.equal(c.budget_restant, 774); assert.equal(c.statut, 'ELIGIBLE'); assert.equal(c.score, 72);
  assert.equal(c.artiste_ou_streamer, 'ARTISTE');
  for (const k of ['id', 'titre', 'artiste_ou_streamer', 'type', 'remuneration', 'budget_total', 'budget_restant',
    'pourcentage_utilise', 'date_fin', 'brief', 'plateformes', 'ressources', 'comptes_compatibles', 'statut', 'score',
    'motifs_score', 'derniere_verification']) assert.ok(k in c, `champ ${k}`);
});

test('secrets : la session, les cookies et les e-mails sont masqués dans le journal', () => {
  process.env.SESSION_2424 = FAUSSE_SESSION;
  const vu = [];
  const j = C.creerJournal((l) => vu.push(l));
  j('essai', { message: `cookie __Secure-next-auth.session-token=${FAUSSE_SESSION}; mail personne@exemple.fr`,
    brut: FAUSSE_SESSION, entete: 'Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGH' });
  const tout = vu.join('\n') + JSON.stringify(j.lignes);
  assert.ok(!tout.includes(FAUSSE_SESSION));
  assert.ok(!tout.includes('FAUSSE-SESSION'));
  assert.ok(!tout.includes('personne@exemple.fr'));
  assert.ok(!tout.includes('abcdefghijklmnopqrstuvwxyz0123456789'));
  delete process.env.SESSION_2424;
});

test('séparation : la lecture ne charge jamais les actions ni leurs boutons', () => {
  const dossier = path.join(__dirname, '..', 'lecture');
  const communs = ['commun.js', 'authentification.js', 'navigation.js', 'analyse.js', 'donnees.js', 'statuts.js', 'lancer.js',
    'filtre.js']
    .map((f) => path.join(__dirname, '..', f));
  for (const f of fs.readdirSync(dossier).map((x) => path.join(dossier, x)).concat(communs)) {
    const code = fs.readFileSync(f, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '');
    assert.ok(!/require\([^)]*actions/.test(code), `${path.basename(f)} importe actions/`);
    assert.ok(!/'Participer'|"Participer"|Soumettre la vid|Non merci|je veux y acc/.test(code), `${path.basename(f)} vise un bouton d'action`);
  }
  const { ONGLETS_AUTORISES } = require('../navigation');
  assert.deepEqual([...ONGLETS_AUTORISES], ['Aperçu', 'Soumettre', 'Mes vidéos', 'Mes gains']);
  assert.ok(Object.isFrozen(ONGLETS_AUTORISES));
});

// ------------------------------ Corrections après le premier test réel (22/12) ------------------------------
const BASE = 'https://site-fictif.invalid';
const dec = (methode, chemin, extra = {}, regle = {}) => Fi.decider({ methode, url: chemin.startsWith('http') ? chemin : BASE + chemin, ...extra },
  { base: BASE, ...regle });

test('liste blanche : pages autorisées, pages sensibles et préchargements bloqués', () => {
  for (const p of ['/api/auth/session', '/clipper/campaigns', '/login']) assert.equal(dec('GET', p).ok, true, p);
  for (const p of ['/clipper/settings', '/clipper/payments', '/clipper/documents', '/clipper/accounts', '/clipper/parrainage',
    '/api/auth/signout', '/clipper/offres/fauxoffre00000002', '/clipper/campaigns/fauxrejointe00001', '/terms']) {
    assert.deepEqual(dec('GET', p), { ok: false, motif: 'page_non_autorisee' }, p);
  }
  const offre = { chemins: new Set(['/clipper/offres/fauxoffre00000001']) };
  assert.equal(dec('GET', '/clipper/offres/fauxoffre00000001', {}, offre).ok, true, 'offre explicitement demandée');
  assert.equal(dec('GET', '/clipper/offres/fauxoffre00000002', {}, offre).ok, false, 'autre offre');
  const pf = { entetes: { rsc: '1', 'next-router-prefetch': '1' } };
  assert.equal(dec('GET', '/clipper/campaigns?_rsc=x', pf).motif, 'prechargement', 'préchargement même d\'une page permise');
  assert.equal(dec('GET', '/clipper/settings?_rsc=x', pf).motif, 'prechargement');
  assert.equal(dec('GET', '/clipper/payments', { entetes: { 'sec-purpose': 'prefetch' } }).motif, 'prechargement');
  assert.equal(dec('GET', '/_next/data/abc/clipper/settings.json').motif, 'prechargement');
  const onglets = { chemins: new Set(['/clipper/campaigns/fauxrejointe00001/*']) };
  assert.equal(dec('GET', '/clipper/campaigns/fauxrejointe00001/videos', {}, onglets).ok, true, 'onglet de LA campagne');
  assert.equal(dec('GET', '/clipper/campaigns/fauxrejointe00002', {}, onglets).ok, false);
  assert.equal(dec('GET', '/clipper/campaigns/fauxrejointe00001x', {}, onglets).ok, false, 'préfixe strict');
});

test('liste blanche : ressources techniques permises, mesure d\'audience et autres domaines bloqués', () => {
  for (const p of ['/_next/static/chunks/a.js', '/_next/static/css/b.css', '/_next/static/media/c.woff2', '/_next/image?url=x',
    '/favicon.ico', '/cdn-cgi/challenge-platform/scripts/jsd/main.js']) assert.equal(dec('GET', p).ok, true, p);
  assert.equal(dec('GET', '/clipper/settings.js').ok, false, 'pas de détour par une extension');
  assert.equal(dec('GET', 'https://fonts.fictif.invalid/f.woff2', { type: 'font' }).ok, true);
  assert.equal(dec('GET', 'https://cdn.fictif.invalid/s.css', { type: 'stylesheet' }).ok, true);
  assert.equal(dec('GET', 'https://static.cloudflareinsights.com/beacon.min.js', { type: 'script' }).motif, 'mesure_audience');
  assert.equal(dec('GET', 'https://autre.invalid/page', { type: 'document' }).motif, 'hors_site');
  assert.equal(dec('GET', 'https://autre.invalid/api', { type: 'fetch' }).motif, 'hors_site');
});

test('écritures : seul le POST du contrôle Cloudflare passe ; hors liste exacte → arrêt ; PUT/PATCH/DELETE jamais', () => {
  assert.deepEqual(dec('POST', '/cdn-cgi/challenge-platform/h/b/jsd/oneshot/x/0.1/y'),
    { ok: true, motif: 'cloudflare_controle', journaliser: true });
  for (const p of ['/cdn-cgi/rum', '/cdn-cgi/challenge-platformX', 'https://challenges.cloudflare.com/cdn-cgi/challenge-platform/x',
    'https://autre.invalid/cdn-cgi/challenge-platform/x', 'https://cloudflareinsights.com/cdn-cgi/rum']) {
    const d = dec('POST', p);
    assert.equal(d.ok, false, p); assert.equal(d.arret, true, p);
  }
  for (const p of ['/api/participer', '/clipper/offres/x', '/api/auth/signout', '/api/auth/_log']) {
    assert.deepEqual(dec('POST', p), { ok: false, motif: 'ecriture_bloquee' }, p);
  }
  for (const m of ['PUT', 'PATCH', 'DELETE']) {
    assert.equal(dec(m, '/api/x').motif, 'methode_interdite');
    assert.equal(dec(m, '/api/x', {}, { lectureSeule: false }).motif, 'methode_interdite', `${m} même en mode action`);
  }
  assert.equal(dec('POST', '/api/participer', {}, { lectureSeule: false }).ok, true, 'mode action (verrouillé ailleurs)');
  assert.deepEqual(Fi.cheminJournal(`${BASE}/cdn-cgi/challenge-platform/h/b/jsd/oneshot/JETON?x=1`),
    { hote: 'site-fictif.invalid', chemin: '/cdn-cgi/challenge-platform/…' });
  assert.deepEqual(Fi.cheminJournal(`${BASE}/clipper/campaigns?callbackUrl=secret`), { hote: 'site-fictif.invalid', chemin: '/clipper/campaigns' });
});

test('carte : date, pourcentage, budget restant sur une seule ligne ; libellés jamais pris pour un titre', () => {
  const c = An.analyserCarte(['✨ NOUVEAU', 'Offre ouverte', '★ À LA UNE', 'ARTISTE FICTIF - SON TEST', 'BUDGET', '940 €',
    '1,10 € / 1000 vues', 'Il reste 774,50 €', '18 % utilisé', 'Jusqu\'au 9 janv.', 'Voir l\'offre et participer'].join('\n'),
  '/clipper/offres/fauxoffre00000001', REF);
  assert.equal(c.titre, 'ARTISTE FICTIF - SON TEST'); assert.equal(c.statut_site, 'offre');
  assert.equal(c.nouveau, true); assert.equal(c.a_la_une, true);
  assert.equal(c.budget_total, 940); assert.equal(c.budget_restant, 774.5); assert.equal(c.pourcentage_utilise, 18);
  assert.equal(c.date_fin, '2027-01-09'); assert.deepEqual(c.remuneration, { type: 'vues', montant: 1.1, pour_vues: 1000 });
  assert.equal(c.incomplete, undefined);
  // Ancien format sur deux lignes : toujours compris.
  const d = An.analyserCarte('En cours\nARTISTE REJOINT - SON SUIVI\nBudget\n1 000 €\n23\n% utilisé\nJusqu\'au\n14 janv.\n2 vidéos\nGagné\n0,45 €',
    '/clipper/campaigns/fauxrejointe00001', REF);
  assert.equal(d.statut_site, 'en_cours'); assert.equal(d.pourcentage_utilise, 23); assert.equal(d.date_fin, '2027-01-14');
  assert.equal(d.videos_soumises, 2); assert.equal(d.gains, 0.45); assert.equal(d.budget_restant, null, 'absent → null');
});

test('badges (« 🔥 PRESQUE ÉPUISÉ », ✨, ★…) jamais pris pour un titre', () => {
  for (const badge of ['🔥 PRESQUE ÉPUISÉ', 'PRESQUE ÉPUISÉ', '⚡ DERNIERS JOURS', '★ À LA UNE', '✨ NOUVEAU']) {
    const c = An.analyserCarte(`En cours\n${badge}\nARTISTE FICTIF - SON\nBUDGET\n1 000 €`, '/clipper/campaigns/fauxrejointe00001', REF);
    assert.equal(c.titre, 'ARTISTE FICTIF - SON', badge);
  }
  const seul = An.analyserCarte('En cours\n🔥 PRESQUE ÉPUISÉ\nBUDGET\n1 000 €', '/clipper/campaigns/fauxrejointe00001', REF);
  assert.equal(seul.titre, null); assert.equal(seul.incomplete, true, 'badge seul → carte incomplète, pas de faux titre');
});

test('carte incomplète ou incorrecte : notée en erreur, les autres cartes sont quand même lues', () => {
  const cartes = [
    { texte: 'Offre ouverte\nBUDGET\n300 €', href: '/clipper/offres/fauxoffre00000003' },
    { texte: '', href: '/clipper/campaigns/fauxterminee0001/earnings' },
    { texte: 'Offre ouverte\nARTISTE FICTIF - SON TEST\nBUDGET\n940 €', href: '/clipper/offres/fauxoffre00000001' },
    { texte: 'Terminée\nANCIEN FICTIF - FINI\nVoir mes gains', href: '/clipper/campaigns/fauxterminee0002/earnings' },
  ];
  const L = An.analyserListe(cartes, 'Mes campagnes\n2 nouvelles offres à découvrir', REF);
  assert.equal(L.campagnes.length, 4);
  assert.deepEqual(L.erreurs.map((e) => [e.id, e.statut_site]),
    [['fauxoffre00000003', 'offre'], ['fauxterminee0001', 'terminee']]);
  const inc = L.campagnes.find((c) => c.id === 'fauxterminee0001');
  assert.equal(inc.titre, null); assert.equal(inc.incomplete, true); assert.equal(inc.budget_total, null);
  assert.equal(L.terminees.length, 2); assert.equal(L.offres.length, 2); assert.deepEqual(L.avertissements, []);
  assert.equal(L.campagnes.find((c) => c.id === 'fauxoffre00000001').titre, 'ARTISTE FICTIF - SON TEST');
  // Fusion dans le fichier : aucune fiche créée pour une carte sans titre.
  const f = D.vide.campagnes();
  const b = D.fusionnerCampagnes(f, L.campagnes, 't');
  assert.deepEqual(Object.keys(f.campagnes).sort(), ['fauxoffre00000001', 'fauxterminee0002']);
  assert.deepEqual(b.ignorees.sort(), ['fauxoffre00000003', 'fauxterminee0001']);
});

test('fusion liste + détail : par identifiant seulement, champs de chaque côté, écarts signalés', () => {
  const carte = { id: 'fauxoffre00000001', titre: 'ARTISTE FICTIF - SON TEST', statut_site: 'offre', budget_total: 940,
    budget_restant: 774, pourcentage_utilise: 18, date_fin: '2027-01-09', remuneration: { type: 'vues', montant: 1.1, pour_vues: 1000 } };
  const detail = { id: 'fauxoffre00000001', titre: 'ARTISTE FICTIF - SON TEST', statut_site: 'offre', budget_total: 950,
    budget_restant: null, pourcentage_utilise: null, date_fin: '2027-01-09', remuneration: { type: 'vues', montant: 1.1, pour_vues: 1000 },
    brief: 'Brief fictif', brief_complet: true, plateformes: ['TikTok'], ressources: [{ nom: 'X', url: 'https://exemple.invalid/x' }],
    mise_en_ligne: 'Jusqu\'à la clôture', seuil_par_video: null, plafond_par_video: null };
  const m = An.fusionnerListeDetail(carte, detail);
  assert.equal(m.budget_restant, 774); assert.equal(m.pourcentage_utilise, 18); assert.equal(m.statut_site, 'offre');
  assert.equal(m.brief, 'Brief fictif'); assert.deepEqual(m.plateformes, ['TikTok']); assert.equal(m.seuil_par_video, null);
  assert.equal(m.budget_total, 950);
  assert.deepEqual(m.ecarts, [{ champ: 'budget_total', liste: 940, detail: 950 }]);
  assert.throws(() => An.fusionnerListeDetail(carte, { ...detail, id: 'fauxoffre00000002' }), /identifiants/);
  assert.throws(() => An.fusionnerListeDetail({ ...carte, id: undefined }, detail), /identifiants/);
});

test('aucune vraie donnée de campagne dans les tests', () => {
  const dossier = __dirname;
  const fichiers = [...fs.readdirSync(dossier).filter((f) => f.endsWith('.js')).map((f) => path.join(dossier, f)),
    ...fs.readdirSync(path.join(dossier, 'pages')).map((f) => path.join(dossier, 'pages', f))];
  const tout = fichiers.map((f) => fs.readFileSync(f, 'utf8')).join('\n');
  // Identifiants des tests : tous préfixés « faux » ou « inconnue » / « absente ».
  for (const m of tout.matchAll(/\/clipper\/(?:offres|campaigns)\/([a-z0-9]{12,40})/gi)) {
    assert.match(m[1], /^(faux|inconnue|absente)/, `identifiant non fictif : ${m[1]}`);
  }
  // Liens de ressources : seulement des domaines .invalid réservés aux exemples.
  for (const m of tout.matchAll(/https?:\/\/([a-z0-9.-]+)/gi)) {
    assert.ok(/\.invalid$|^localhost$|^127\.0\.0\.1$|^www\.tiktok\.com$|^static\.cloudflareinsights\.com$|^cloudflareinsights\.com$|^challenges\.cloudflare\.com$|^x$/.test(m[1]),
      `domaine non fictif : ${m[1]}`);
  }
  const sansCeTest = fichiers.filter((f) => f !== __filename).map((f) => fs.readFileSync(f, 'utf8')).join('\n');
  assert.ok(!/we\.tl|f\.io|drive\.google|@gmail|cm[a-z0-9]{20,}/i.test(sansCeTest), 'aucune vraie ressource ni identifiant réel');
});


test('date de fin passée sur une campagne ouverte → année suivante, valeur lue gardée (cas Dakeez)', () => {
  const R = new Date(Date.UTC(2026, 11, 23));
  const c = An.corrigerDateFin({ id: 'fauxoffre00000009', statut_site: 'offre', date_fin: '2026-01-09' }, R);
  assert.equal(c.date_fin, '2027-01-09');
  assert.equal(c.date_fin_lue, '2026-01-09');
  assert.match(c.date_fin_corrigee, /année suivante/);
  const enCours = An.corrigerDateFin({ statut_site: 'en_cours', date_fin: '2025-12-30' }, R);
  assert.equal(enCours.date_fin, '2026-12-30', 'hier + 1 an = dans le passé : on monte jusqu\'à une date valable');
  assert.equal(An.corrigerDateFin({ statut_site: 'en_cours', date_fin: '2026-12-22' }, R).date_fin, '2026-12-22',
    'hier : tolérance d\'un jour, pas de correction');
  const finie = { statut_site: 'terminee', date_fin: '2026-01-09' };
  assert.deepEqual(An.corrigerDateFin(finie, R), finie, 'campagne terminée : jamais touchée');
  const ok = { statut_site: 'offre', date_fin: '2027-01-13' };
  assert.deepEqual(An.corrigerDateFin(ok, R), ok);
  assert.deepEqual(An.corrigerDateFin({ statut_site: 'offre', date_fin: null }, R), { statut_site: 'offre', date_fin: null });
  const tresVieille = An.corrigerDateFin({ statut_site: 'offre', date_fin: '2023-05-01' }, R);
  assert.equal(tresVieille.date_fin, '2023-05-01'); assert.match(tresVieille.date_fin_corrigee, /à vérifier/);
});

test('page d\'une campagne terminée (plus de rémunération ni budget) → statut terminee, pas PAGE_CHANGEE', () => {
  const texte = ['Mes campagnes', 'ARTISTEA - EMISSION', 'Terminée', 'Aperçu', 'Soumettre', 'Mes vidéos', 'Mes gains',
    'Comment tu es payé', 'Aucune rémunération aux vues ouverte pour l\'instant.', 'Brief de la campagne',
    'À respecter pour que tes vues soient rémunérées (contrat, art. 4).', 'Clipping libre autour de l\'émission.',
    'Mis à jour il y a 1h'].join('\n');
  const d = An.analyserDetail(texte, { id: 'fauxtermine0000001', titreH1: 'ARTISTEA - EMISSION', boutons: ['Soumettre'] });
  assert.equal(d.statut_site, 'terminee');
  assert.match(d.brief, /Clipping libre/);
  assert.throws(() => An.analyserDetail('Rien\nici', { id: 'x', titreH1: 'X' }), /ni rémunération ni budget/);
});

test('bibliothèque : seul le signal persiste, même après une nouvelle lecture', () => {
  const d = require('../donnees');
  const f = d.vide.campagnes();
  const carte = { id: 'fauxrejointe00001', titre: 'ARTISTE FICTIF' };
  d.fusionnerCampagnes(f, [carte]);
  assert.equal(f.campagnes[carte.id].bibliotheque_proposee, undefined);
  d.fusionnerCampagnes(f, [{...carte, bibliotheque_proposee: true, code_acces: 'FAUX_SECRET'}]);
  d.fusionnerCampagnes(f, [carte]);
  assert.equal(f.campagnes[carte.id].bibliotheque_proposee, true);
  assert.ok(!JSON.stringify(f).includes('FAUX_SECRET'));
});

test('carte permanente et lien bibliothèque masqués avant extraction, structure inconnue refusée', async () => {
  const N = require('../navigation');
  const carte = { style: {}, querySelector: () => null };
  const lien = { style: {}, innerText: 'Ouvrir la bibliothèque' };
  const titre = { innerText: 'Bibliothèque de clips · ton code personnel', parentElement: carte };
  const precedent = global.document;
  try {
    global.document = {
      querySelectorAll: s => s === 'p' ? [titre] : s === 'a[href]' ? [lien] : [],
      querySelector: () => null,
      body: {style: {}, get innerText() { return carte.style.display === 'none' ? 'Brief public' : titre.innerText; }},
    };
    const page = { evaluate: async f => f() };
    await assert.rejects(N.texte(page), /Bloc privé/);
    assert.ok(await N.masquerFenetreBibliotheque(page));
    assert.equal(await N.texte(page), 'Brief public');
    assert.equal(lien.style.display, 'none');
  } finally { global.document = precedent; }
});

// ---------------------------------------------------------------- 28/12 : campagne payée à la vidéo (FABREGAS)
const FICHE_VIDEO = `Mes campagnes
Nouvelle offre
FABREGAS - MA MEJE
Conditions
Payé à la vidéo
1,00 € HT / vidéo

1,00 € par vidéo publiée pendant la campagne dès qu'elle atteint 500 vues, une seule fois par vidéo.
Condition par vidéo
500 vues
Période
du 15 déc. 2026 au 15 janv. 2027
Mise en ligne
Jusqu'à la clôture
Plateforme
TikTok
Brief de la campagne
Clipping libre autour du morceau
LIEN DU CLIP
Participer`;

test('fiche payée à la vidéo « 1,00 € HT / vidéo » : lue en entier, budget absent laissé vide', () => {
  const d = An.analyserDetail(FICHE_VIDEO, { id: 'cmxovv2dg1niiid0c1qkivpgq', titreH1: 'FABREGAS - MA MEJE', boutons: ['Participer'], reference: REF });
  assert.deepEqual(d.remuneration, { type: 'video', montant: 1, seuil_vues: 500 });
  assert.equal(d.budget_total, null);
  assert.equal(d.statut_site, 'offre');
  assert.equal(d.date_fin, '2027-01-15');
  assert.deepEqual(d.plateformes, ['TikTok']);
  assert.equal(d.brief, 'Clipping libre autour du morceau');
  assert.equal(d.brief_complet, true);
  assert.throws(() => An.analyserDetail('Page sans prix', { id: 'x', titreH1: 'T' }), C.PageChangee);
});

test('page illisible : un essai par jour avec le même lecteur, reprise si le lecteur change ou si la lecture réussit', () => {
  const { blocageConnu } = require('../lecture/lire-campagne');
  const err = { t: '2026-12-28T10:00:00Z', evenement: 'erreur', details: { campagne: 'a', code: 'PAGE_CHANGEE', lecteur: 'v1' } };
  assert.equal(blocageConnu([err], 'a', 'v1'), err.t);
  assert.equal(blocageConnu([err], 'a', 'v2'), null, 'programme corrigé');
  assert.equal(blocageConnu([err], 'b', 'v1'), null, 'autre campagne');
  assert.equal(blocageConnu([err, { evenement: 'campagne_lue', details: { id: 'a' } }], 'a', 'v1'), null);
});

test('journal : 2 000 lignes gardées, mais jamais d\'oubli d\'un blocage déjà annoncé', () => {
  const dir = preparerDonnees({ auto: null });
  const f = path.join(dir, 'data', 'j.json');
  C.sauverJournal([{ evenement: 'blocage_signale' }, ...Array.from({ length: 2500 }, () => ({ evenement: 'x' }))], f);
  const { entrees } = C.lireJSON(f, {});
  assert.equal(entrees.length, 2001);
  assert.equal(entrees[0].evenement, 'blocage_signale');
});
