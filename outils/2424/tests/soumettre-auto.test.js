'use strict';
// Soumission automatique : coupée par défaut, anti-doublon, publication vérifiée, simulation (noms fictifs).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const F = require('./faux-site');
const C = require('../commun');
const auto = require('../actions/soumettre-auto');

const sortie = [];
const L1 = 'https://www.tiktok.com/@comptetest/video/7000000000000000001';
const L2 = 'https://www.tiktok.com/@comptetest/video/7000000000000000002';
const L3 = 'https://www.tiktok.com/@autrecompte/video/7000000000000000003';
const regl = { actif: true, max: 10, comptes: ['comptetest'] };
const camps = { fauxoffre00000001: { statut: 'REJOINTE', autorisation_participation: { par: 'proprietaire', le: 'x' } },
  fauxoffre00000002: { statut: 'ELIGIBLE' } };

test('file : doublons, déjà soumis, compte inconnu et campagne sans accord écartés', () => {
  const l = auto.file({
    a: { soumission_2424: 'A_SOUMETTRE', lien_tiktok: L1, campagne: 'fauxoffre00000001', code: 'M1' },
    b: { soumission_2424: 'A_SOUMETTRE', lien_tiktok: L1, campagne: 'fauxoffre00000001', code: 'M2' },
    c: { soumission_2424: 'A_SOUMETTRE', lien_tiktok: L2, campagne: 'fauxoffre00000001', code: 'M3' },
    d: { soumission_2424: 'A_SOUMETTRE', lien_tiktok: L3, campagne: 'fauxoffre00000001', code: 'M4' },
    e: { soumission_2424: 'A_SOUMETTRE', lien_tiktok: L2.replace('02', '05'), campagne: 'fauxoffre00000002', code: 'M5' },
    f: { soumission_2424: 'SOUMISE', lien_tiktok: L2, campagne: 'fauxoffre00000001', code: 'M6' },
  }, camps, { publications: { [L2]: {} } }, regl);
  assert.deepEqual(l.map((x) => [x.code, x.motifs.length === 0]),
    [['M1', true], ['M2', false], ['M3', false], ['M4', false], ['M5', false]]);
});

test('publication effective : oEmbed refusé ou auteur différent → pas prête', async () => {
  const rep = (status, corps) => async () => ({ ok: status === 200, status, json: async () => corps });
  assert.deepEqual(await auto.publique(L1, rep(200, { author_unique_id: 'comptetest' })), { ok: true });
  assert.equal((await auto.publique(L1, rep(404, {}))).ok, false);
  assert.equal((await auto.publique(L1, rep(200, { author_url: 'https://www.tiktok.com/@quelquun' }))).ok, false);
});

test('adresse sans « www » : contrôlée avec « www » (TikTok répond 400 sinon, vu en réel le 31/12)', async () => {
  const vues = [];
  const tiktok = async (u) => { vues.push(new URL(u).searchParams.get('url')); return { ok: true, status: 200, json: async () => ({ author_unique_id: 'comptetest' }) }; };
  for (const h of ['tiktok.com', 'm.tiktok.com', 'www.tiktok.com']) assert.deepEqual(await auto.publique(`https://${h}/@comptetest/video/7`, tiktok), { ok: true });
  assert.deepEqual([...new Set(vues)], ['https://www.tiktok.com/@comptetest/video/7']);
});

function donnees(agence) {
  const dir = F.preparerDonnees({ reglagesBruts: JSON.stringify({ auto_2424: { actif: true, dry_run: false }, agence,
    chaines: [{ nom: '@comptetest', actif: true }] }) });
  C.ecrireJSON(path.join(dir, 'data', 'campagnes.json'), { version: 1, campagnes: camps });
  C.ecrireJSON(path.join(dir, 'data', 'decisions.json'), {
    a: { soumission_2424: 'A_SOUMETTRE', lien_tiktok: L1, campagne: 'fauxoffre00000001', code: 'M1' } });
  return dir;
}

test('soumission_auto absente : coupée, rien soumis, aucun navigateur', async () => {
  const dir = donnees({});
  F.environnement(dir, 'http://127.0.0.1:9', { DRY_RUN: 'false' });
  sortie.length = 0;
  const r = await auto.principal({ argv: [], env: process.env, sortie: (l) => sortie.push(l), sortir: false,
    chromium: F.NAVIGATEUR_INTERDIT, fetcher: async () => { throw new Error('RESEAU_INTERDIT'); } });
  assert.ok(r.ok, JSON.stringify(r.erreur));
  assert.equal(r.resultat.coupee, true);
  assert.ok(sortie.some((l) => l.includes('soumission_auto_coupee')));
  assert.equal(JSON.parse(fs.readFileSync(path.join(dir, 'data', 'decisions.json'))).a.soumission_2424, 'A_SOUMETTRE');
});

test('soumission_auto active mais DRY_RUN absent : simulation, rien écrit', async () => {
  const dir = donnees({ soumission_auto: true });
  F.environnement(dir, 'http://127.0.0.1:9');
  sortie.length = 0;
  const r = await auto.principal({ argv: [], env: process.env, sortie: (l) => sortie.push(l), sortir: false,
    chromium: F.NAVIGATEUR_INTERDIT, fetcher: async () => ({ ok: true, status: 200, json: async () => ({ author_unique_id: 'comptetest' }) }) });
  assert.ok(r.ok, JSON.stringify(r.erreur));
  assert.equal(r.resultat.faits[0].simulation, true);
  assert.ok(sortie.some((l) => l.includes('simulation_soumission')));
  const c = JSON.parse(fs.readFileSync(path.join(dir, 'data', 'campagnes.json'))).campagnes.fauxoffre00000001;
  assert.equal(c.autorisation_soumission, undefined);
  assert.equal(JSON.parse(fs.readFileSync(path.join(dir, 'data', 'decisions.json'))).a.soumission_2424, 'A_SOUMETTRE');
});

test.after(() => F.nettoyer());
