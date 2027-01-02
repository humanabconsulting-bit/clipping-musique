'use strict';
// Version « avec » sous-titres de la bibliothèque : inventaire vidéo par vidéo (aperçus seulement) et UNE vidéo à la
// demande, sur un faux portail local. Aucun accès réel.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const K = require('../bibliotheque/connecteur');
const P = require('./faux-portail');

const ID = 'fauxcampagne0001';
function bac() {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'biblio-avec-'));
  fs.mkdirSync(path.join(d, 'data'));
  return d;
}
async function lancer(args, portail, donnees) {
  const avant = { DONNEES: process.env.DONNEES, log: console.log };
  process.env.DONNEES = donnees;
  console.log = () => {};
  try {
    return await K.principal([ID, ...args], { acces: async () => ({ disponible: true, code: portail.code, adresse: portail.adresse, fichiers: 95 }) });
  } finally {
    console.log = avant.log;
    if (avant.DONNEES === undefined) delete process.env.DONNEES; else process.env.DONNEES = avant.DONNEES;
  }
}
const fiche = (d) => JSON.parse(fs.readFileSync(path.join(d, 'data', 'bibliotheque_2424.json'), 'utf8')).campagnes[ID];

test('fusion de l’inventaire « avec » : rien n’est retiré, ce qui a été appris est gardé', () => {
  const ancien = [{ onglet: 'A', nom: 'v1.mp4', version: 'avec', largeur: 1080, telecharge: true, texte: { couleur: 'bleu' } },
    { onglet: 'A', nom: 'v2.mp4', version: 'avec' }];
  const r = K.fusionnerInventaireAvec(ancien, [{ onglet: 'A', nom: 'v1.mp4', version: 'avec', legende: 'neuve', apercu_fichier: 'x.jpg' },
    { onglet: 'A', nom: 'v3.mp4', version: 'avec' }, { onglet: 'A', nom: 'v9.mp4', version: 'sans' }]);
  assert.deepStrictEqual(r.map((v) => v.nom), ['v1.mp4', 'v2.mp4', 'v3.mp4']);
  assert.deepStrictEqual([r[0].largeur, r[0].telecharge, r[0].texte.couleur, r[0].legende, r[0].apercu_fichier],
    [1080, true, 'bleu', 'neuve', undefined]);
  assert.ok(r.every((v) => v.version === 'avec'));
  assert.strictEqual(K.sonModifie('Speed up'), true);
  assert.strictEqual(K.sonModifie('Ambiance'), false);
});

test('sans option : comportement d’avant, aucun inventaire « avec »', async () => {
  const portail = await P.demarrer();
  const d = bac();
  try {
    const r = await lancer([], portail, d);
    assert.strictEqual(r.bibliotheque, true);
    assert.strictEqual(r.inventaire, undefined);
    assert.strictEqual(fiche(d).inventaire_avec, undefined);
    assert.deepStrictEqual([portail.journal.telechargements.length, portail.journal.tout], [0, 0]);
  } finally { await portail.arreter(); }
});

test('inventaire « avec » progressif : aperçus seulement, plafonné, repris au passage suivant, doublons repérables', async () => {
  const portail = await P.demarrer();
  const d = bac();
  const apercus = path.join(d, 'apercus');
  try {
    const r1 = await lancer(['--inventaire-avec', '5', '--apercus', apercus], portail, d);
    const avec = r1.inventaire.filter((v) => v.version === 'avec');
    const sans = r1.inventaire.filter((v) => v.version === 'sans');
    assert.deepStrictEqual(avec.filter((v) => v.onglet === 'Ambiance').map((v) => v.nom), [1, 2, 3, 4, 5].map((i) => portail.nomDe('Ambiance', i)));
    assert.strictEqual(avec.filter((v) => v.onglet === 'Simples').length, 3);
    assert.ok(!r1.inventaire.some((v) => v.onglet === 'Speed up'), 'son modifié jamais inventorié');
    assert.strictEqual(sans.length, avec.length, 'les mêmes vidéos sont lues en version « sans »');
    const a2 = avec.find((v) => v.nom === portail.nomDe('Ambiance', 2));
    const s2 = sans.find((v) => v.nom === a2.nom && v.onglet === 'Ambiance');
    const a1 = avec.find((v) => v.nom === portail.nomDe('Ambiance', 1));
    const s1 = sans.find((v) => v.nom === a1.nom && v.onglet === 'Ambiance');
    assert.match(a2.apercu_sha256, /^[0-9a-f]{64}$/);
    assert.strictEqual(a2.apercu_sha256, s2.apercu_sha256);          // même image dans les deux versions
    assert.notStrictEqual(a1.apercu_sha256, s1.apercu_sha256);       // texte incrusté : aperçus différents
    assert.strictEqual(a2.legende, 'Titre fictif #exemple #essai');
    assert.ok(fs.existsSync(path.join(apercus, a2.apercu_fichier)));
    const f1 = fiche(d);
    assert.strictEqual(f1.inventaire_avec.length, 8);
    assert.ok(f1.inventaire_avec.every((v) => v.version === 'avec' && v.sous_titres === true && !('apercu_fichier' in v)));
    assert.deepStrictEqual([portail.journal.telechargements.length, portail.journal.tout], [0, 0]);
    assert.ok(!JSON.stringify(f1).includes(portail.code) && !JSON.stringify(r1).includes(portail.code));
    assert.ok(!/\/f\?|\/a\?/.test(JSON.stringify(f1)), 'aucun lien enregistré');

    const r2 = await lancer(['--inventaire-avec', '5'], portail, d);      // passage suivant : les 5 suivantes
    assert.deepStrictEqual(r2.inventaire.filter((v) => v.version === 'avec').map((v) => v.nom), [6, 7, 8, 9, 10].map((i) => portail.nomDe('Ambiance', i)));
    assert.strictEqual(fiche(d).inventaire_avec.length, 13);
    assert.strictEqual(portail.journal.telechargements.length, 0);
  } finally { await portail.arreter(); }
});

test('une seule vidéo « avec » à la demande, même loin dans l’onglet ; jamais « Tout télécharger »', async () => {
  const portail = await P.demarrer();
  const d = bac();
  const dossier = path.join(d, 'videos');
  try {
    const nom = portail.nomDe('Ambiance', 77);
    const r = await lancer(['--telecharger-avec', `Ambiance/${nom}`, '--dossier', dossier], portail, d);
    assert.strictEqual(r.erreur, undefined);
    assert.deepStrictEqual(portail.journal.telechargements, [`Ambiance/avec/${nom}`]);
    assert.strictEqual(portail.journal.tout, 0);
    assert.strictEqual(r.telecharge_avec.octets, 2048);
    assert.ok(fs.existsSync(r.telecharge_avec.fichier));
    const f = fiche(d);
    assert.deepStrictEqual(f.telecharges_avec, [`Ambiance/${nom}`]);
    assert.deepStrictEqual(f.telecharges, [], 'la liste des « sans » n’est pas touchée');
    const e = f.inventaire_avec.find((v) => v.nom === nom);
    assert.deepStrictEqual([e.telecharge, e.octets, e.version], [true, 2048, 'avec']);
  } finally { await portail.arreter(); }
});

test('vidéo mal désignée, absente ou à son modifié : rien n’est téléchargé', async () => {
  const portail = await P.demarrer();
  const d = bac();
  try {
    for (const cible of ['sansonglet.mp4', 'Inconnu/x.mp4', 'Ambiance/absente_999.mp4', 'Speed up/speedup_001.mp4', 'Ambiance/a/b.mp4']) {
      const r = await lancer(['--telecharger-avec', cible, '--dossier', path.join(d, 'v')], portail, d);
      assert.ok(r.erreur, cible);
      assert.strictEqual(r.telecharge_avec, undefined);
    }
    assert.deepStrictEqual([portail.journal.telechargements.length, portail.journal.tout], [0, 0]);
    assert.deepStrictEqual(portail.journal.posts.filter((x) => x !== '/connexion'), []);
  } finally { await portail.arreter(); }
});
