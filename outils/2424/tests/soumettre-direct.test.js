'use strict';
// Envoi réel sur le FAUX site local : contrôle direct de « Mes vidéos » avant l'envoi (31/12).
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('path');
const F = require('./faux-site');
const C = require('../commun');
const S = require('../actions/soumettre-video');
const ID = 'fauxrejointe00001';
test.after(() => F.nettoyer());

async function essai(numero, auCas) {
  const lien = `https://www.tiktok.com/@compte.fictif/video/${numero}`;
  const site = await F.demarrer({});
  try {
    const dir = F.preparerDonnees({ auto: { actif: true, dry_run: false } });
    F.environnement(dir, site.base, { DRY_RUN: 'false' });
    const jour = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Paris' }).format(new Date());
    const w = (n, d) => C.ecrireJSON(path.join(dir, 'data', n), d);
    w('campagnes.json', { version: 1, campagnes: { [ID]: { statut: 'REJOINTE', statut_site: 'en_cours', budget_restant: 100,
      autorisation_soumission: { par: 'proprietaire', le: jour } } } });
    w('publications_2424.json', { version: 1, publications: {} });
    w('clips.json', [{ id: 'x', code: 'M9999' }]);
    w('decisions.json', { x: { statut: 'publie', campagne: ID, chaine: '@compte.fictif', lien_tiktok: lien, soumission_2424: 'A_SOUMETTRE' } });
    w('soumissions_2424.json', { demande: { id: jour, statut: 'EN_ATTENTE', items: [{ campagne: ID, code: 'M9999', lien, date_fin: jour }] } });
    w('commandes_studio.json', { commandes: [{ action: 'soumettre_2424', source: 'studio', par: 'proprietaire', demande: jour,
      le: new Date().toISOString(), codes: ['M9999'], selection: { M9999: [ID, lien] } }] });
    const r = await S.principal({ argv: [ID, lien, '--confirmer', lien], env: process.env, sortie: () => {}, sortir: false });
    const p = C.lireJSON(path.join(dir, 'data', 'publications_2424.json'), {}).publications[lien];
    await auCas(r, p, site.requetes.filter((x) => x.chemin === '/api/soumettre').length);
  } finally { await site.arreter(); }
}

test('déjà dans « Mes vidéos » : notée soumise, AUCUN envoi', () => essai('7000000000000000001', (r, p, envois) => {
  assert.ok(r.ok, JSON.stringify(r.erreur));
  assert.equal(envois, 0);
  assert.equal(p.statut, 'SOUMISE'); assert.equal(p.statut_site, 'deja_soumise');
}));
test('nouvelle vidéo non confirmée par le site : un seul essai, reste « à vérifier »', () => essai('7000000000000000009', (r, p, envois) => {
  assert.equal(r.ok, false);
  assert.ok(envois <= 1);
  assert.equal(p.statut, 'A_VERIFIER');
}));
