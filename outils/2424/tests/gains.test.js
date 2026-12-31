'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const F = require('./faux-site');
const C = require('../commun');
const { analyserGains, analyserPublications } = require('../analyse');
const { fusionnerGains, principal } = require('../lecture/lire-gains');
const ID = 'fauxrejointe00001';
test.after(() => F.nettoyer());
const l = (c, n) => `https://www.tiktok.com/@${c}/video/700000000000000000${n}`;
const LIENS = [l('compte.a', 1), l('compte.a', 2), l('compte.b', 3)];
const page = (total = '0,33 €') => ['Gains acquis · en attente de paiement', total, '0,33 € sur tes vues · 640 vues payées · 3 vidéos', 'Détail par vidéo',
  'Un', '+0,08 €', '174 vues payées.', 'Deux', '+0,10 €', '219 vues payées.', 'Trois', '+0,15 €', '247 vues payées.', 'Par compte TikTok',
  '@compte.a', '0,18 €', '2 vidéos · en cours, pas encore fixé', '@compte.b', '0,15 €', '1 vidéo · en cours, pas encore fixé', 'Total', total].join('\n');
const FIN = 'Total gagné sur cette campagne\n12.50€\nDéjà reçu : 10,00 € · À venir : 2,50 €. Le détail…';

test('campagne en cours : montants par compte et par vidéo, identifiant stable', () => {
  const g = analyserGains(page(), LIENS);
  assert.deepEqual([g.total, g.en_attente, g.recu, g.comptes], [33, 33, 0, { '@compte.a': 18, '@compte.b': 15 }]);
  assert.deepEqual(g.videos['7000000000000000003'], { compte: '@compte.b', centimes: 15, vues: 247 });
});
test('campagne terminée : reçu et à venir, sans inventer de détail par compte', () => {
  const g = analyserGains(FIN);
  assert.deepEqual([g.total, g.recu, g.a_venir, g.comptes], [1250, 1000, 250, null]);
});
test('page incohérente ou inconnue : rien d\'enregistré', () => {
  assert.throws(() => analyserGains(page('0,50 €'), LIENS), /somme par compte/);
  assert.throws(() => analyserGains(page(), LIENS.slice(1)), /gain\(s\) pour/);
  assert.throws(() => analyserGains('Autre page'), /absent/);
});
test('relevés : seulement les changements, jamais deux fois ; détail connu gardé à la clôture', () => {
  const doc = {};
  const lu = (a, b) => ({ etat: 'en_cours', total: a + b, comptes: { '@a': a, '@b': b } });
  fusionnerGains(doc, 'C', 'T', lu(10, 5), '1'); fusionnerGains(doc, 'C', 'T', lu(10, 5), '2'); fusionnerGains(doc, 'C', 'T', lu(12, 5), '3');
  assert.deepEqual(doc.releves.map((r) => [r.le, r.compte, r.centimes]), [['1', '@a', 10], ['1', '@b', 5], ['3', '@a', 12]]);
  const n = doc.releves.length;
  fusionnerGains(doc, 'C', 'T', { etat: 'terminee', total: 17, comptes: null }, '4');
  assert.equal(doc.releves.length, n);
  fusionnerGains(doc, 'C', 'T', { etat: 'terminee', total: 20, comptes: null }, '5');
  assert.deepEqual(doc.releves.at(-1), { le: '5', campagne: 'C', compte: '', centimes: 3 });
});
test('likes et taux collés par le site : séparés si une seule lecture est possible', () => {
  const t = (likes) => `1 vidéo soumise\nLégende\nVoir\n\t218\t${likes}\t0\t0\t44s\tSuivie\t31 déc. 2026\t`;
  assert.equal(analyserPublications(t('177.8%'))[0].likes, 17);
  assert.equal(analyserPublications(t('999.9%'))[0].likes, null);
  assert.equal(analyserPublications(t('17'))[0].likes, 17);
});
test('lecture complète : aucune écriture sur le site, coordonnées bancaires jamais gardées, fichier abîmé conservé', async () => {
  const gains = page().split('\n').map((x) => `<div>${x}</div>`).join('') + LIENS.map((x) => `<a href="${x}">v</a>`).join('')
    + '<div>Coordonnées de paiement</div><div>Compte bancaire</div><div>•••• 9876</div>';
  const site = await F.demarrer({ reel: { videos: [], gains } });
  try {
    const dir = F.preparerDonnees({});
    F.environnement(dir, site.base);
    C.ecrireJSON(C.FICHIERS.campagnes(), { campagnes: { [ID]: { titre: 'T', statut: 'SOUMISE' }, fauxoffre00000001: { statut: 'DECOUVERTE' } } });
    const sorties = [];
    const lancer = () => principal({ argv: ['--planifie'], env: process.env, sortie: (x) => sorties.push(x), sortir: false });
    const r = await lancer();
    assert.ok(r.ok, JSON.stringify(r.erreur));
    const f = path.join(dir, 'data', 'revenus_2424.json');
    const brut = fs.readFileSync(f, 'utf8');
    assert.equal(JSON.parse(brut).campagnes[ID].total, 33);
    assert.ok(!/9876|bancaire/i.test(brut) && !/9876|0,33/.test(sorties.join('')));
    assert.equal(site.ecritures().length, 0);
    fs.writeFileSync(f, '{');
    assert.equal((await lancer()).ok, false);
    assert.equal(fs.readFileSync(f, 'utf8'), '{');
  } finally { await site.arreter(); }
});
