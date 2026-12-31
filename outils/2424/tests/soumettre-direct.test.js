'use strict';
// Envoi réel sur le FAUX site local (adresses et textes du vrai site, relevé du 31/12) + faux GitHub en mémoire.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('path');
const F = require('./faux-site');
const G = require('./faux-github');
const C = require('../commun');
const S = require('../actions/soumettre-video');
const ID = 'fauxrejointe00001';
const LIEN = 'https://www.tiktok.com/@clipgamebybon4/video/7000000000000000009';
const h = (n) => new Date(Date.now() + n * 3600e3).toISOString();
test.after(() => F.nettoyer());

/** o.auto : mode automatique ; o.reel : état du faux site ; o.gh : pannes GitHub ; o.prepare(data, w) : cas particulier. */
async function essai(t, o, auCas) {
  const reel = { videos: [], ...o.reel };
  const site = await F.demarrer({ reel });
  try {
    const dir = F.preparerDonnees({ auto: { actif: true, dry_run: false } });
    F.environnement(dir, site.base, { DRY_RUN: 'false', STUDIO_AUTO_REV: o.auto ? 'R' : '' });
    const jour = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Paris' }).format(new Date());
    const w = (n, d) => C.ecrireJSON(path.join(dir, 'data', `${n}.json`), d);
    const data = {
      campagnes: { version: 1, campagnes: { [ID]: { statut: 'REJOINTE', statut_site: 'en_cours', budget_restant: 100,
        ...(o.auto ? {} : { autorisation_soumission: { par: 'proprietaire', le: jour } }) } } },
      publications_2424: { version: 1, publications: {} },
      clips: [{ id: 'x', code: 'M9999' }],
      decisions: { x: { statut: 'publie', campagne: ID, chaine: '@clipgamebybon4', lien_tiktok: LIEN, soumission_2424: 'A_SOUMETTRE',
        publie_le: h(-2), lien_verifie_le: h(-1) } },
      soumissions_2424: { demande: { id: jour, statut: 'EN_ATTENTE', items: [{ campagne: ID, code: 'M9999', lien: LIEN, date_fin: '2099-01-09' }] } },
      commandes_studio: { commandes: o.auto ? [] : [{ action: 'soumettre_2424', source: 'studio', par: 'proprietaire', demande: jour,
        le: h(o.age || -0.1), codes: ['M9999'], selection: { M9999: [ID, LIEN] } }] },
      mode_soumission: { auto: !!o.auto, source: 'studio', par: 'proprietaire', revision: 'R', le: h(-3) },
    };
    for (const [n, d] of Object.entries(data)) w(n, d);
    const gh = G.brancher(t, dir, o.gh);
    if (o.prepare) o.prepare({ data, w, gh, reel });
    const lancer = () => S.principal({ argv: [ID, LIEN, '--confirmer', LIEN], env: process.env, sortie: () => {}, sortir: false });
    const r = o.deux ? await Promise.all([lancer(), lancer()]) : await lancer();
    const p = C.lireJSON(path.join(dir, 'data', 'publications_2424.json'), {}).publications[LIEN];
    await auCas({ r, p, gh, w, data, lancer, reel, envois: () => site.requetes.filter((x) => x.chemin === '/api/soumettre').length });
  } finally { await site.arreter(); }
}
const bloque = (motif) => ({ r, p, envois }) => {
  assert.equal(r.ok, false); assert.match(r.erreur.message, motif); assert.equal(envois(), 0); assert.equal(p, undefined);
};

for (const auto of [false, true]) {
  test(`envoi ${auto ? 'automatique (ON)' : 'manuel (autorisé dans Studio)'} : un clic, vu dans « Mes vidéos », reçu complet`,
    (t) => essai(t, { auto }, ({ r, p, gh, envois }) => {
      assert.ok(r.ok, JSON.stringify(r.erreur));
      assert.equal(envois(), 1);
      assert.deepEqual([p.statut, p.mode, p.code, p.compte], ['SOUMISE', auto ? 'auto' : 'manuel', 'M9999', '@clipgamebybon4']);
      assert.deepEqual(gh.reservation(), ['TENTATIVE']);
    }));
}
test('déjà dans « Mes vidéos » : notée soumise, AUCUN envoi', (t) => essai(t, { reel: { videos: [LIEN] } }, ({ r, p, envois }) => {
  assert.ok(r.ok, JSON.stringify(r.erreur)); assert.equal(envois(), 0);
  assert.deepEqual([p.statut, p.statut_site], ['SOUMISE', 'deja_soumise']);
}));
test('même vidéo sous un autre compte dans « Mes vidéos » : bloquée', (t) => essai(t,
  { reel: { videos: [LIEN.replace('bon4', 'bon1')] } }, bloque(/Compte à vérifier/)));
test('OFF : aucune autorisation automatique', (t) => essai(t, { auto: true,
  prepare: ({ data, w }) => w('mode_soumission', { ...data.mode_soumission, auto: false }) }, bloque(/Contrôle final/)));
test('publication antérieure à l\'activation : jamais rattrapée', (t) => essai(t, { auto: true,
  prepare: ({ data, w }) => w('mode_soumission', { ...data.mode_soumission, le: h(-1.5) }) }, bloque(/Contrôle final/)));
test('autorisation manuelle de plus de 48 h : expirée', (t) => essai(t, { age: -49 }, bloque(/validation Studio absente/)));
test('OFF juste avant le clic : rien envoyé, réservation annulée, reprise possible après ON', (t) => {
  let couper;
  return essai(t, { auto: true, gh: { apresReservation: () => couper?.() }, prepare: ({ data, w }) => {
    couper = () => { couper = null; w('mode_soumission', { ...data.mode_soumission, auto: false }); };
  } }, async ({ r, p, gh, envois, w, data, lancer }) => {
    bloque(/Contrôle final/)({ r, p, envois });
    assert.deepEqual(gh.reservation(), ['ANNULEE']);
    w('mode_soumission', data.mode_soumission);
    assert.ok((await lancer()).ok); assert.equal(envois(), 1);
  });
});
test('refus du propriétaire juste avant le clic (envoi manuel) : rien envoyé', (t) => {
  let refuser;
  return essai(t, { gh: { apresReservation: () => refuser?.() }, prepare: ({ data, w }) => {
    refuser = () => { refuser = null; w('commandes_studio', { commandes: [...data.commandes_studio.commandes, { action: 'refuser_soumission_2424', codes: ['M9999'], le: h(0) }] }); };
  } }, bloque(/validation Studio absente/));
});
test('deux tentatives simultanées : un seul envoi', (t) => essai(t, { deux: true }, ({ r, envois }) => {
  assert.equal(envois(), 1); assert.equal(r.filter((x) => x.ok).length, 1);
}));
test('réservation d\'un autre passage restée sans suite : bloquée, à vérifier', (t) => essai(t, { prepare: ({ gh }) => {
  gh.fichiers['main:data/tentatives_2424/7000000000000000009.json'] = { sha: 'z', texte: '{"statut":"TENTATIVE"}' };
} }, bloque(/RESERVATION_EXISTANTE/)));
test('GitHub en panne : rien envoyé', (t) => essai(t, { gh: { panne: true } }, bloque(/illisibles/)));
test('écriture sur main interdite : réservation sur la branche commune, un seul envoi', (t) => essai(t, { gh: { mainInterdit: true } },
  ({ r, gh, envois }) => { assert.ok(r.ok, JSON.stringify(r.erreur)); assert.equal(envois(), 1); assert.match(Object.keys(gh.fichiers)[0], /^claude\/reservations-2424:/); }));
test('commit simultané sur main (409) : réservation réessayée', (t) => essai(t, { gh: { conflits: 2 } },
  ({ r, envois }) => { assert.ok(r.ok, JSON.stringify(r.erreur)); assert.equal(envois(), 1); }));
for (const [nom, reel, motif] of [['budget épuisé', { reste: '0,00' }, /budget restant/], ['campagne terminée', { etat: 'Terminée' }, /plus en cours/],
  ['soumissions fermées', { fermee: true }, /suspendues ou fermées/]]) {
  test(`${nom} sur le site : rien envoyé`, (t) => essai(t, { reel }, bloque(motif)));
}
test('campagne fermée entre l\'aperçu et l\'envoi : rien envoyé', (t) => essai(t, { reel: { avantPage: (o, r) => { if (o === '/submit') r.etat = 'Terminée'; } } },
  bloque(/plus en cours/)));
test('bouton désactivé : rien envoyé, reprise possible', (t) => essai(t, { reel: { desactive: true } }, (x) => {
  bloque(/désactivé/)(x); assert.deepEqual(x.gh.reservation(), ['ANNULEE']);
}));
test('réseau coupé après le clic, vidéo reçue quand même : confirmée par « Mes vidéos »', (t) => essai(t, { reel: { reponse: 'coupee' } },
  ({ r, p, envois }) => { assert.ok(r.ok, JSON.stringify(r.erreur)); assert.equal(envois(), 1); assert.equal(p.statut, 'SOUMISE'); }));
test('aucun reçu après le clic : « à vérifier », jamais renvoyée', (t) => essai(t, { reel: { reponse: 'perdue' } },
  async ({ r, p, envois, lancer }) => {
    assert.equal(r.ok, false); assert.equal(p.statut, 'A_VERIFIER');
    const n = envois(); assert.equal((await lancer()).ok, false); assert.equal(envois(), n);
  }));
