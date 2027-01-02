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
  const site = await F.demarrer({ reel, session: o.session });
  try {
    const dir = F.preparerDonnees({ auto: { actif: true, dry_run: false }, chaines: o.chaines || [{ nom: '@clipgamebybon4', service: 'tiktok' }] });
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
    const lancer = () => S.principal({ argv: [ID, LIEN, '--confirmer', LIEN], env: process.env, sortie: () => {}, sortir: false,
      fetcher: async () => { if (o.tiktok === 'panne') throw new Error('réseau'); return { ok: !o.tiktok, status: o.tiktok || 200, json: async () => ({ author_unique_id: o.auteur || 'clipgamebybon4' }) }; } });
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
test('rattrapage : vidéo publiée avant l\'activation, encore éligible → envoyée une fois', (t) => essai(t, { auto: true,
  prepare: ({ data, w }) => w('mode_soumission', { ...data.mode_soumission, le: h(-0.5) }) },
  ({ r, p, envois }) => { assert.ok(r.ok, JSON.stringify(r.erreur)); assert.equal(envois(), 1); assert.equal(p.mode, 'auto'); }));
test('compte exclu du mode automatique : rien envoyé', (t) => essai(t, { auto: true,
  prepare: ({ data, w }) => w('mode_soumission', { ...data.mode_soumission, comptes_exclus: ['@clipgamebybon4'] }) }, bloque(/Contrôle final/)));
for (const [nom, cmd, ok] of [['refus antérieur', { action: 'refuser_soumission_2424' }, false], ['report sans date', { action: 'reporter_soumission_2424' }, false],
  ['report encore valable', { action: 'reporter_soumission_2424', jusqu_au: h(5) }, false], ['report terminé', { action: 'reporter_soumission_2424', jusqu_au: h(-1) }, true]]) {
  test(`mode ON et ${nom} : ${ok ? 'envoi permis' : 'rien envoyé'}`, (t) => essai(t, { auto: true,
    prepare: ({ w }) => w('commandes_studio', { commandes: [{ ...cmd, codes: ['M9999'], le: h(-10) }] }) },
  ok ? ({ r, envois }) => { assert.ok(r.ok, JSON.stringify(r.erreur)); assert.equal(envois(), 1); } : bloque(/validation Studio absente/)));
}
test('vidéo supprimée de TikTok : rien envoyé', (t) => essai(t, { auto: true, tiktok: 404 }, bloque(/indisponible/)));
test('lien TikTok d\'un autre auteur : rien envoyé', (t) => essai(t, { auteur: 'autre' }, bloque(/autre compte/)));
test('TikTok injoignable : contrôle récent accepté, contrôle ancien refusé (mode ON)', async (t) => {
  await essai(t, { auto: true, tiktok: 'panne' }, ({ envois }) => assert.equal(envois(), 1));
  t.mock.restoreAll();
  await essai(t, { auto: true, tiktok: 'panne', prepare: ({ data, w }) =>
    w('decisions', { x: { ...data.decisions.x, publie_le: h(-200), lien_verifie_le: h(-199) } }) }, bloque(/non vérifiable/));
});
test('lien TikTok modifié dans nos données après l\'autorisation : rien envoyé', (t) => essai(t, { prepare: ({ data, w }) =>
  w('decisions', { x: { ...data.decisions.x, lien_tiktok: LIEN.replace(/9$/, '8') } }) }, bloque(/validation Studio absente/)));
test('participation pas acceptée : rien envoyé', (t) => essai(t, { prepare: ({ data, w }) => { data.campagnes.campagnes[ID].statut = 'EN_ATTENTE_PARTICIPATION'; w('campagnes', data.campagnes); } },
  bloque(/pas rejointe/)));
test('session 2424 expirée : rien envoyé, verrou posé', (t) => essai(t, { session: false }, bloque(/reconnecte-toi/)));
test('coupure avant le clic (page « Soumettre » injoignable) : rien envoyé, rien réservé', (t) => essai(t, { reel: { coupe: '/submit' } }, (x) => {
  assert.equal(x.r.ok, false); assert.equal(x.envois(), 0); assert.equal(x.p, undefined); assert.deepEqual(x.gh.reservation(), []);
}));
test('redémarrage après une interruption : la réservation sur GitHub empêche un 2e envoi', (t) => essai(t, { reel: { reponse: 'perdue' } },
  async ({ w, lancer, envois }) => {
    const n = envois();
    w('publications_2424', { version: 1, publications: {} });      // nouvelle machine : registre local perdu
    const r = await lancer();
    assert.match(r.erreur.message, /RESERVATION_EXISTANTE/); assert.equal(envois(), n);
  }));
test('autorisation manuelle de plus de 48 h : expirée', (t) => essai(t, { age: -49 }, bloque(/validation Studio absente/)));
test('arrêt d\'urgence « soumissions » ou fichier illisible : rien envoyé, même autorisé', async (t) => {
  for (const composants of [{ soumissions: { suspendu: true } }, { ensemble: { suspendu: true } }, 'cassé'])
    await essai(t, { prepare: ({ w }) => w('suspensions', { composants }) }, bloque(/suspendu dans Clipping Studio/));
});
test('arrêt d\'urgence arrivé pendant le passage : relu sur GitHub juste avant le clic, rien envoyé', (t) => {
  let n = 0;
  return essai(t, { prepare: ({ gh, w }) => {
    gh.avantLecture = (f) => { if (f.endsWith('suspensions.json') && ++n === 2) w('suspensions', { composants: { soumissions: { suspendu: true } } }); };
  } }, bloque(/suspendu dans Clipping Studio/));
});
test('un autre composant suspendu ne bloque pas l\'envoi autorisé', (t) => essai(t, { prepare: ({ w }) =>
  w('suspensions', { composants: { production: { suspendu: true }, soumissions: { suspendu: false } } }) }, ({ r, envois }) => {
  assert.ok(r.ok, JSON.stringify(r.erreur)); assert.equal(envois(), 1);
}));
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
