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
const { preparerDonnees, FAUSSE_SESSION } = require('./faux-site');
const Fi = require('../filtre');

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
