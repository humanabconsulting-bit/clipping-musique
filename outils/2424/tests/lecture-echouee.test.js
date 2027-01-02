'use strict';
// 02/01 — Une LECTURE ÉCHOUÉE n'est jamais une décision : ni campagne terminée, ni budget épuisé, ni participation.
// Reproduit l'anomalie du journal (« lire-campagne / PAGE_CHANGEE : ni rémunération ni budget trouvés ») sur un faux
// site local, puis chaque façon connue de mal lire une page. Noms fictifs, aucune connexion à Internet.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const F = require('./faux-site');
const C = require('../commun');
const An = require('../analyse');
const N = require('../navigation');
const D = require('../donnees');
const lireCampagne = require('../lecture/lire-campagne');
const lireCampagnes = require('../lecture/lire-campagnes');
const auto = require('../actions/participer-auto');

const lancer = (mod, argv, extra = {}) => mod.principal({ argv, env: process.env, sortie: () => {}, sortir: false, ...extra });
const dans = (j) => new Date(Date.now() + j * 864e5).toISOString().slice(0, 10);
const OFFRE = 'fauxoffre00000001';
const REJOINTE = 'fauxrejointe00001';
const FRAIS = () => new Date().toISOString();

async function avecSite(options, f) {
  const site = await F.demarrer(options);
  try { return await f(site); } finally { await site.arreter(); F.nettoyer(); }
}

/** Fichier de campagnes comme après des lectures réussies : une offre suivie, une campagne rejointe avec du budget. */
function donnees(base, campagnes = {}) {
  const dir = F.preparerDonnees({ reglagesBruts: JSON.stringify({ auto_2424: { actif: true, dry_run: false },
    agence: { participation_auto: true, participation_plafond_jour: 5 } }) });
  F.environnement(dir, base);
  const f = { version: 1, maj: FRAIS(), campagnes: {
    [OFFRE]: { id: OFFRE, titre: 'ARTISTE FICTIF - SON TEST', statut: 'DECOUVERTE', statut_site: 'offre', budget_total: 300,
      budget_restant: 202, pourcentage_utilise: 33, date_fin: dans(13), brief_complet: null, plateformes: [],
      remuneration: { type: 'video', montant: 1, seuil_vues: 500 }, derniere_verification: FRAIS(), historique: [] },
    [REJOINTE]: { id: REJOINTE, titre: 'ARTISTE REJOINT - SON SUIVI', statut: 'REJOINTE', statut_site: 'en_cours', budget_total: 940,
      budget_restant: 672.03, pourcentage_utilise: 29, date_fin: dans(20), brief_complet: true, plateformes: ['TikTok'],
      remuneration: { type: 'vues', montant: 1.1, pour_vues: 1000 }, derniere_verification: FRAIS(), historique: [] },
    ...campagnes } };
  const fichier = path.join(dir, 'data', 'campagnes.json');
  C.ecrireJSON(fichier, f);
  return { dir, fichier, avant: fs.readFileSync(fichier, 'utf8') };
}

const journal = (dir) => JSON.parse(fs.readFileSync(path.join(dir, 'data', 'journal_2424.json'), 'utf8')).entrees;

test('anomalie du 02/01 : offre « payée à la vidéo » (« € HT / vidéo », pas de budget affiché) → lue, sans aucun constat', async () => {
  await avecSite({ offre: 'offre-a-la-video.html' }, async (site) => {
    const d = donnees(site.base);
    const r = await lancer(lireCampagne, [OFFRE]);
    assert.ok(r.ok, JSON.stringify(r.erreur));
    const c = r.resultat.campagne;
    assert.deepEqual(c.remuneration, { type: 'video', montant: 1, seuil_vues: 500 });
    assert.equal(c.statut_site, 'offre'); assert.deepEqual(c.plateformes, ['TikTok']); assert.equal(c.brief_complet, true);
    assert.equal(c.budget_total, null, 'budget absent de la page : null, jamais 0');
    assert.deepEqual(r.resultat.bilan.constats, []);
    const f = JSON.parse(fs.readFileSync(d.fichier, 'utf8')).campagnes[OFFRE];
    assert.equal(f.statut, 'DECOUVERTE'); assert.equal(f.budget_restant, 202, 'valeur de la liste gardée');
    assert.equal(f.budget_total, 300); assert.equal(f.autorisation_participation, undefined);
    assert.equal(site.ecritures().length, 0);
  });
});

test('page illisible (ni rémunération ni budget) : PAGE_CHANGEE, fichier des campagnes inchangé à l\'octet près', async () => {
  await avecSite({ offre: 'offre-illisible.html' }, async (site) => {
    const d = donnees(site.base);
    const r = await lancer(lireCampagne, [OFFRE]);
    assert.equal(r.ok, false); assert.equal(r.erreur.code, 'PAGE_CHANGEE');
    assert.equal(fs.readFileSync(d.fichier, 'utf8'), d.avant, 'rien d\'enregistré');
    const j = journal(d.dir);
    assert.ok(j.some((e) => e.evenement === 'erreur' && e.details.code === 'PAGE_CHANGEE'));
    assert.ok(!j.some((e) => ['campagne_lue', 'campagne_enregistree'].includes(e.evenement)));
    assert.ok(!j.some((e) => e.session_expiree_le), 'une page illisible ne pose pas le verrou de session');
    // Le passage continue comme la tâche planifiée : participation automatique EN RÉEL juste après.
    process.env.DRY_RUN = 'false';
    const p = await lancer(auto, [], { chromium: F.NAVIGATEUR_INTERDIT });
    assert.ok(p.ok, JSON.stringify(p.erreur));
    assert.deepEqual(p.resultat, [], 'aucune participation tentée');
    assert.equal(fs.readFileSync(d.fichier, 'utf8'), d.avant, 'toujours rien de changé');
    assert.equal(site.ecritures().length, 0);
  });
});

test('le site renvoie vers la liste au lieu de la campagne : jamais lue comme « terminée », rien d\'enregistré', async () => {
  // La liste fictive contient des cartes « Terminée » et des tarifs d'autres campagnes : lue comme un détail, elle
  // donnerait statut_site = terminee et le tarif d'une autre campagne à la campagne demandée.
  const renvois = { [`/clipper/campaigns/${REJOINTE}`]: '/clipper/campaigns', [`/clipper/offres/${REJOINTE}`]: '/clipper/campaigns' };
  await avecSite({ renvois }, async (site) => {
    const d = donnees(site.base);
    const r = await lancer(lireCampagne, [REJOINTE]);
    assert.equal(r.ok, false); assert.equal(r.erreur.code, 'INCONNUE');
    assert.equal(fs.readFileSync(d.fichier, 'utf8'), d.avant);
    const r2 = await lancer(lireCampagnes, ['--detail', REJOINTE, '--sans-ecrire']);
    assert.equal(r2.ok, false); assert.equal(r2.erreur.code, 'PAGE_CHANGEE');
    assert.match(r2.erreur.message, /renvoi vers une autre page/);
    assert.equal(fs.readFileSync(d.fichier, 'utf8'), d.avant);
    assert.equal(JSON.parse(d.avant).campagnes[REJOINTE].statut, 'REJOINTE');
  });
});

test('panne du site (500) ou page disparue (404) pendant la lecture du détail : erreur, rien d\'enregistré', async () => {
  for (const [code, attendu] of [[500, 'RESEAU'], [404, 'INCONNUE']]) {
    await avecSite({ codes: { [`/clipper/campaigns/${REJOINTE}`]: code, [`/clipper/offres/${REJOINTE}`]: code } }, async (site) => {
      const d = donnees(site.base);
      const r = await lancer(lireCampagne, [REJOINTE]);
      assert.equal(r.ok, false); assert.equal(r.erreur.code, attendu);
      assert.equal(fs.readFileSync(d.fichier, 'utf8'), d.avant);
    });
  }
});

test('session expirée pendant la lecture : verrou posé, aucune campagne modifiée', async () => {
  await avecSite({ session: false }, async (site) => {
    const d = donnees(site.base);
    const r = await lancer(lireCampagne, [REJOINTE]);
    assert.equal(r.ok, false); assert.equal(r.erreur.code, 'SESSION_EXPIREE');
    assert.equal(fs.readFileSync(d.fichier, 'utf8'), d.avant);
  });
});

test('analyse pure : une page de liste, une page vide ou tronquée ne donne jamais un détail de campagne', () => {
  const liste = ['Mes campagnes', '1 nouvelle offre', 'AUTRE - SON', 'Offre ouverte', '0,50 € / 1 000 vues', 'Budget', '0 €',
    'VIEUX - SON', 'Terminée', 'Voir mes gains'].join('\n');
  assert.throws(() => An.analyserDetail(liste, { id: 'cible0000000001', titreH1: 'Mes campagnes', boutons: [] }), /page de liste/);
  assert.throws(() => An.analyserDetail('', { id: 'cible0000000001', titreH1: 'ARTISTE - SON' }), /ni rémunération ni budget/);
  assert.throws(() => An.analyserDetail('Chargement…', { id: 'cible0000000001', titreH1: '' }), /titre de la campagne absent/);
  // page coupée après le tarif : lue, mais budget et statut restent « inconnus » (null), jamais 0 ni « terminée »
  const d = An.analyserDetail('ARTISTE - SON\n0,50 € HT\npour 1 000 vues valides', { id: 'cible0000000001', titreH1: 'ARTISTE - SON' });
  assert.equal(d.budget_restant, null); assert.equal(d.pourcentage_utilise, null); assert.equal(d.statut_site, 'inconnu');
  assert.deepEqual(An.remuneration('Payé à la vidéo\n1,00 € HT / vidéo\n1,00 € par vidéo dès qu\'elle atteint 500 vues'),
    { type: 'video', montant: 1, seuil_vues: 500 });
  assert.deepEqual(An.remuneration('2,50 € HT / vidéo\nCondition par vidéo\n1 000 vues'), { type: 'video', montant: 2.5, seuil_vues: 1000 });
  assert.deepEqual(An.remuneration('1 € / vidéo dès 500 vues'), { type: 'video', montant: 1, seuil_vues: 500 });
});

test('identité de la page : seule l\'adresse de CETTE campagne est acceptée', () => {
  const id = 'fauxoffre00000001';
  for (const u of [`https://x.invalid/clipper/offres/${id}`, `https://x.invalid/clipper/campaigns/${id}`, `https://x.invalid/clipper/campaigns/${id}/videos`]) {
    assert.equal(N.estPageCampagne(u, id), true, u);
  }
  for (const u of ['https://x.invalid/clipper/campaigns', 'https://x.invalid/clipper/campaigns/', 'https://x.invalid/clipper',
    'https://x.invalid/clipper/offres/fauxoffre00000002', `https://x.invalid/clipper/concours/${id}`, `https://x.invalid/?suite=/clipper/offres/${id}`, 'pas une adresse']) {
    assert.equal(N.estPageCampagne(u, id), false, u);
  }
});

test('fusion : une valeur non lue (null) n\'efface rien ; une campagne absente de la lecture n\'est pas touchée', () => {
  const f = { version: 1, campagnes: {
    a: { id: 'a', statut: 'REJOINTE', statut_site: 'en_cours', budget_restant: 500, pourcentage_utilise: 40, date_fin: '2099-01-01', brief_complet: true, plateformes: ['TikTok'], ressources: [{ nom: 'r', url: 'https://exemple.invalid/r' }] },
    b: { id: 'b', statut: 'REJOINTE', statut_site: 'en_cours', budget_restant: 300, derniere_verification: '2026-12-01T00:00:00.000Z' } } };
  const avantB = JSON.stringify(f.campagnes.b);
  const bilan = D.fusionnerCampagnes(f, [{ id: 'a', titre: 'A', statut_site: 'inconnu', budget_restant: null, pourcentage_utilise: null,
    date_fin: null, brief_complet: null, plateformes: [], ressources: [] }]);
  assert.deepEqual(bilan.constats, []);
  const a = f.campagnes.a;
  assert.deepEqual([a.statut, a.budget_restant, a.pourcentage_utilise, a.date_fin, a.brief_complet], ['REJOINTE', 500, 40, '2099-01-01', true]);
  assert.deepEqual(a.plateformes, ['TikTok']); assert.equal(a.ressources.length, 1);
  assert.equal(JSON.stringify(f.campagnes.b), avantB, 'absente de la lecture : ni terminée, ni modifiée, ni « vérifiée »');
  // carte incomplète (sans titre) d'une campagne connue : aucun changement de statut non plus
  D.fusionnerCampagnes(f, [{ id: 'b', incomplete: true, titre: null, statut_site: 'inconnu', budget_restant: null }]);
  assert.equal(f.campagnes.b.statut, 'REJOINTE'); assert.equal(f.campagnes.b.budget_restant, 300);
});

test('participation automatique : une fiche dont la lecture est trop ancienne ou illisible n\'est jamais rejointe', async () => {
  const crit = { actif: true, max: 5, budgetMin: 100, joursMin: 3, lectureMaxH: 12 };
  const base = { statut: 'EN_ATTENTE_PARTICIPATION', autorisation_participation: { par: 'proprietaire', le: 'x', mode: 'autorisation_predefinie' },
    budget_restant: 500, date_fin: dans(20), plateformes: ['TikTok'] };
  const il_y_a = (h) => new Date(Date.now() - h * 36e5).toISOString();
  const l = auto.aRejoindre({ fraiche: { ...base, derniere_verification: il_y_a(1) }, ancienne: { ...base, derniere_verification: il_y_a(13) },
    illisible: { ...base, derniere_verification: 'pas une date' }, futur: { ...base, derniere_verification: il_y_a(-1) } }, crit);
  assert.deepEqual(l.map((x) => [x.id, x.motifs.length === 0]), [['fraiche', true], ['ancienne', false], ['illisible', false], ['futur', true]]);
  assert.match(l[1].motifs.join(), /lecture du site trop ancienne/);
  assert.equal(auto.criteres({ agence: { criteres: { lecture_max_heures: 6 } } }).lectureMaxH, 6);
  assert.equal(auto.criteres({}).lectureMaxH, 12);
  // Bout en bout, EN RÉEL (DRY_RUN=false) : la fiche figée est ignorée avant toute ouverture de navigateur.
  const d = donnees('http://127.0.0.1:9', { fauxoffre00000002: { id: 'fauxoffre00000002', ...base, derniere_verification: il_y_a(30) } });
  process.env.DRY_RUN = 'false';
  const lignes = [];
  const r = await auto.principal({ argv: [], env: process.env, sortie: (x) => lignes.push(x), sortir: false, chromium: F.NAVIGATEUR_INTERDIT });
  assert.ok(r.ok, JSON.stringify(r.erreur));
  assert.deepEqual(r.resultat, []);
  assert.ok(lignes.some((x) => x.includes('participation_ignoree') && x.includes('lecture du site trop ancienne')));
  assert.equal(fs.readFileSync(d.fichier, 'utf8'), d.avant);
});
