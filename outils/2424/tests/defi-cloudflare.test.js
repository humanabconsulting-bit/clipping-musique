// Défi Cloudflare simulé sur le FAUX 2424media local (127.0.0.1) avec un VRAI navigateur Chromium.
// Vérifie qu'on laisse le défi « managé » se terminer tout seul (aucun contournement) et que la sonde
// distingue bien les 4 états : LECTURE_OK / BLOQUE_CLOUDFLARE / SESSION_EXPIREE / ERREUR_RESEAU.
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const F = require('./faux-site');
const A = require('../authentification');
const { sonder } = require('../essai/lire-essai');
const lireCampagnes = require('../lecture/lire-campagnes');

const sortie = [];
const lancer = (mod, argv, extra = {}) => mod.principal({ argv, env: process.env, sortie: (l) => sortie.push(l), sortir: false, ...extra });

test.after(() => F.nettoyer());

async function avecSite(opts, fn) {
  const site = await F.demarrer(opts);
  try { return await fn(site); } finally { await site.arreter(); }
}

test('défi Cloudflare résolu par le vrai navigateur → LECTURE_OK', async () => {
  await avecSite({ defi: 'resoluble' }, async (site) => {
    F.environnement(F.preparerDonnees(), site.base, { DEFI_TIMEOUT_MS: '8000' });
    const s = await sonder(process.env);
    assert.equal(s.diagnostic, 'LECTURE_OK', JSON.stringify(s));
    assert.equal(s.defi_cloudflare, true, 'un défi a bien été rencontré');
    assert.equal(s.defi_resolu, true, 'puis résolu en laissant tourner le JS de Cloudflare');
    assert.equal(s.connecte, true);
  });
});

test('défi Cloudflare résolu mais session absente → SESSION_EXPIREE', async () => {
  await avecSite({ defi: 'resoluble', session: false }, async (site) => {
    F.environnement(F.preparerDonnees(), site.base, { DEFI_TIMEOUT_MS: '8000' });
    const s = await sonder(process.env);
    assert.equal(s.diagnostic, 'SESSION_EXPIREE', JSON.stringify(s));
  });
});

test('défi Cloudflare permanent → BLOQUE_CLOUDFLARE (jamais contourné)', async () => {
  await avecSite({ defi: 'permanent' }, async (site) => {
    F.environnement(F.preparerDonnees(), site.base, { DEFI_TIMEOUT_MS: '3000' });
    const s = await sonder(process.env);
    assert.equal(s.diagnostic, 'BLOQUE_CLOUDFLARE', JSON.stringify(s));
    assert.equal(s.defi_resolu, false);
    assert.equal(s.connecte, false);
  });
});

test('site injoignable → ERREUR_RESEAU', async () => {
  const dir = F.preparerDonnees();
  F.environnement(dir, 'http://127.0.0.1:1', { DEFI_TIMEOUT_MS: '3000' }); // port fermé
  const s = await sonder(process.env);
  assert.equal(s.diagnostic, 'ERREUR_RESEAU', JSON.stringify(s));
});

test('défi résolu : la lecture des campagnes fonctionne ensuite (vraie page servie)', async () => {
  await avecSite({ defi: 'resoluble' }, async (site) => {
    F.environnement(F.preparerDonnees(), site.base, { DEFI_TIMEOUT_MS: '8000' });
    const r = await lancer(lireCampagnes, []);
    assert.ok(r.ok, JSON.stringify(r.erreur));
    assert.equal(r.resultat.campagnes.length, 8);
    assert.equal(site.ecritures().length, 0, 'aucune écriture envoyée pendant la résolution du défi');
  });
});
