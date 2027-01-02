'use strict';
// Participation automatique : tri des campagnes, revérification des critères, simulation par défaut (noms fictifs).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const F = require('./faux-site');
const C = require('../commun');
const auto = require('../actions/participer-auto');

const sortie = [];
const lancer = (argv, extra = {}) => auto.principal({ argv, env: process.env, sortie: (l) => sortie.push(l), sortir: false, ...extra });
const crit = { actif: true, max: 5, budgetMin: 100, joursMin: 3 };
const dans = (j) => new Date(Date.now() + j * 864e5).toISOString().slice(0, 10);

test('seules les campagnes autorisées et encore dans les critères sont retenues', () => {
  const l = auto.aRejoindre({
    a: { statut: 'EN_ATTENTE_PARTICIPATION', autorisation_participation: { par: 'proprietaire', le: 'x' }, budget_restant: 500, date_fin: dans(20), plateformes: ['TikTok'] },
    b: { statut: 'EN_ATTENTE_PARTICIPATION', autorisation_participation: { par: 'proprietaire', le: 'x' }, budget_restant: 80, date_fin: dans(20) },
    c: { statut: 'EN_ATTENTE_PARTICIPATION', autorisation_participation: { par: 'proprietaire', le: 'x' }, budget_restant: 500, date_fin: dans(1) },
    d: { statut: 'ELIGIBLE', autorisation_participation: { par: 'proprietaire', le: 'x' }, budget_restant: 500, date_fin: dans(20) },
    e: { statut: 'EN_ATTENTE_PARTICIPATION', budget_restant: 500, date_fin: dans(20) },
  }, crit);
  assert.deepEqual(l.map((x) => [x.id, x.motifs.length === 0]), [['a', true], ['b', false], ['c', false]]);
});

test('sans DRY_RUN=false : simulation seulement, aucun navigateur ouvert', async () => {
  const dir = F.preparerDonnees({ reglagesBruts: JSON.stringify({ auto_2424: { actif: true, dry_run: false },
    agence: { participation_auto: true, participation_plafond_jour: 5 } }) });
  F.environnement(dir, 'http://127.0.0.1:9');
  C.ecrireJSON(path.join(dir, 'data', 'campagnes.json'), { version: 1, campagnes: {
    fauxoffre00000001: { id: 'fauxoffre00000001', statut: 'EN_ATTENTE_PARTICIPATION', budget_restant: 400, date_fin: dans(15),
      plateformes: ['TikTok'], autorisation_participation: { par: 'proprietaire', le: '2026-12-24', mode: 'autorisation_predefinie' } } } });
  const r = await lancer([], { chromium: F.NAVIGATEUR_INTERDIT });
  assert.ok(r.ok, JSON.stringify(r.erreur));
  assert.equal(r.resultat[0].simulation, true);
  assert.ok(sortie.some((l) => l.includes('simulation_participation')));
  assert.equal(JSON.parse(fs.readFileSync(path.join(dir, 'data', 'campagnes.json'))).campagnes.fauxoffre00000001.statut, 'EN_ATTENTE_PARTICIPATION');
});

test('autorisation prédéfinie mais participation_auto coupée : rien', async () => {
  const dir = F.preparerDonnees({ reglagesBruts: JSON.stringify({ auto_2424: { actif: true, dry_run: false }, agence: {} }) });
  F.environnement(dir, 'http://127.0.0.1:9', { DRY_RUN: 'false' });
  C.ecrireJSON(path.join(dir, 'data', 'campagnes.json'), { version: 1, campagnes: {
    fauxoffre00000001: { id: 'fauxoffre00000001', statut: 'EN_ATTENTE_PARTICIPATION', budget_restant: 400, date_fin: dans(15),
      autorisation_participation: { par: 'proprietaire', le: '2026-12-24', mode: 'autorisation_predefinie' } } } });
  sortie.length = 0;
  const r = await lancer([], { chromium: F.NAVIGATEUR_INTERDIT });
  assert.ok(r.ok);
  assert.ok(sortie.some((l) => l.includes('participation_auto coupée')));
});

test('arrêt d\'urgence « participation » : aucune offre ouverte', async () => {
  const dir = F.preparerDonnees({ reglagesBruts: JSON.stringify({ auto_2424: { actif: true, dry_run: false },
    agence: { participation_auto: true, participation_plafond_jour: 5 } }) });
  F.environnement(dir, 'http://127.0.0.1:9', { DRY_RUN: 'false' });
  C.ecrireJSON(path.join(dir, 'data', 'suspensions.json'), { composants: { participation: { suspendu: true } } });
  C.ecrireJSON(path.join(dir, 'data', 'campagnes.json'), { version: 1, campagnes: {
    fauxoffre00000001: { id: 'fauxoffre00000001', statut: 'EN_ATTENTE_PARTICIPATION', budget_restant: 400, date_fin: dans(15),
      plateformes: ['TikTok'], autorisation_participation: { par: 'proprietaire', le: '2026-12-24', mode: 'autorisation_predefinie' } } } });
  await lancer([], { chromium: F.NAVIGATEUR_INTERDIT });
  assert.equal(JSON.parse(fs.readFileSync(path.join(dir, 'data', 'campagnes.json'))).campagnes.fauxoffre00000001.statut, 'EN_ATTENTE_PARTICIPATION');
});

test('arrêts d\'urgence : jamais initialisés = actif, disparus après initialisation = tout attend', () => {
  for (const [cfg, bloque] of [['{}', false], ['{"suspensions_initialisees":true}', true], ['{cassé', true]]) {
    const dir = F.preparerDonnees({ reglagesBruts: cfg });
    F.environnement(dir, 'http://127.0.0.1:9', { DRY_RUN: 'false' });
    for (const c of ['participation', 'soumissions']) {
      if (bloque) assert.throws(() => C.verifierSuspension(c), /suspendu/); else C.verifierSuspension(c);
    }
  }
});

test('lectures coupées une par une : seulement sur demande explicite, aucun navigateur ouvert', async () => {
  const dir = F.preparerDonnees({});
  F.environnement(dir, 'http://127.0.0.1:9', {});
  const poser = (c) => C.ecrireJSON(path.join(dir, 'data', 'suspensions.json'), { composants: c });
  poser({ campagnes: { suspendu: true } });
  for (const n of ['lire-campagnes', 'lire-campagne']) assert.throws(() => C.verifierLecture(n), C.ArretDemande);
  for (const n of ['lire-gains', 'lire-publications', 'lire-essai', 'participer']) C.verifierLecture(n);
  poser({ statistiques: { suspendu: true }, campagnes: { suspendu: false } });
  for (const n of ['lire-gains', 'lire-publications']) assert.throws(() => C.verifierLecture(n), C.ArretDemande);
  C.verifierLecture('lire-campagnes');
  poser({ ensemble: { suspendu: true } });
  C.verifierLecture('lire-gains');
  let lance = false;
  poser({ statistiques: { suspendu: true } });
  const r = await require('../lancer').executer('lire-gains', async () => { lance = true; }, { argv: [], sortie: () => {}, sortir: false });
  assert.equal(r.ok, false); assert.equal(r.erreur.code, 'ARRET'); assert.equal(lance, false);
});
