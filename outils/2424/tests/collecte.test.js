'use strict';
// Collecte de « Mes vidéos » : relevés horodatés, sans doublon, rattachement par numéro de vidéo (faux site local).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const F = require('./faux-site');
const C = require('../commun');
const { fusionnerPublications, fusionnerCampagnes } = require('../donnees');
const { principal, videosALire } = require('../lecture/lire-gains');
const ID = 'fauxrejointe00001';
const L = (n, www = 'www.') => `https://${www}tiktok.com/@compte.fictif/video/700000000000000000${n}`;
const v = (n, vues, plus) => ({ lien: L(n), vues, likes: 1, commentaires: 0, partages: 0, statut_site: 'Suivie', soumise_le: '2031-01-01', ...plus });
test.after(() => F.nettoyer());

test('lien sans « www » : une seule fiche, code gardé, relevés horodatés sans doublon', () => {
  const P = { publications: { [L(1, '')]: { lien: L(1, ''), campagne: 'C', code: 'M1', statut: 'SOUMISE', historique: [] } } }, S = { releves: [] };
  fusionnerPublications(P, S, 'C', [v(1, 10), v(1, 10)], '2031-01-02T00:00:00Z');
  fusionnerPublications(P, S, 'C', [v(1, 10)], '2031-01-02T00:00:00Z');
  fusionnerPublications(P, S, 'C', [v(1, 10)], '2031-01-02T08:00:00Z');
  assert.deepEqual(Object.keys(P.publications), [L(1, '')]);
  assert.equal(P.publications[L(1, '')].code, 'M1');
  assert.deepEqual(S.releves.map((r) => r.le), ['2031-01-02T00:00:00Z', '2031-01-02T08:00:00Z']);
  fusionnerPublications(P, S, 'C', [v(1, 10)], '2031-01-20T00:00:00Z');
  fusionnerPublications(P, S, 'C', [v(1, 10)], '2031-01-20T08:00:00Z');   // ancienne et inchangée : un relevé par jour
  assert.equal(S.releves.length, 3);
});
test('réception confirmée malgré l\'interruption, puis refus et disparition signalés, rien d\'effacé', () => {
  const P = { publications: { [L(1)]: { lien: L(1), campagne: 'C', code: 'M1', statut: 'A_VERIFIER' } } };
  assert.equal(fusionnerPublications(P, null, 'C', [v(1, 1)], '2031-01-02T00:00:00Z').confirmees.length, 1);
  const x = P.publications[L(1)];
  assert.deepEqual([x.statut, x.code, x.historique.length], ['SOUMISE', 'M1', 1]);
  fusionnerPublications(P, null, 'C', [v(1, 1, { statut_site: 'Refusée' })], '2031-01-03T00:00:00Z');
  assert.deepEqual([x.statut_site, x.historique.length], ['Refusée', 2]);
  fusionnerPublications(P, null, 'C', [], '2031-01-04T00:00:00Z');
  assert.equal(x.absente_site_le, '2031-01-04T00:00:00Z');
  fusionnerPublications(P, null, 'C', [v(1, 1)], '2031-01-05T00:00:00Z');
  assert.equal(x.absente_site_le, undefined);
});
test('budget observé : un relevé seulement quand il change', () => {
  const f = { campagnes: { C: { id: 'C', statut: 'REJOINTE' } } };
  for (const [b, t] of [[100, '1'], [100, '2'], [80, '3']]) fusionnerCampagnes(f, [{ id: 'C', budget_restant: b }], t);
  assert.deepEqual(f.campagnes.C.budget_releves, [{ le: '1', restant: 100 }, { le: '3', restant: 80 }]);
});
test('campagne terminée : « Mes vidéos » lue une fois par jour au plus', () => {
  const c = { A: { statut: 'TERMINEE' }, B: { statut: 'REJOINTE' } }, now = Date.parse('2031-01-02T12:00:00Z');
  const p = (le) => ({ lectures: { A: { le }, B: { le } } });
  assert.deepEqual(['A', 'B'].map(videosALire(c, p('2031-01-02T08:00:00Z'), now)), [false, true]);
  assert.equal(videosALire(c, p('2031-01-01T08:00:00Z'), now)('A'), true);
  assert.equal(videosALire(c, null, now)('A'), true);
});
test('passage planifié : gains et vidéos dans le même navigateur, aucune écriture sur le site ; page illisible → données gardées', async () => {
  const reel = { videos: [], gains: '<div>rien</div>', tableau: [{ lien: L(1), vues: 1234 }, { lien: L(2), vues: 5 }] };
  const site = await F.demarrer({ reel });
  try {
    const dir = F.preparerDonnees({}); F.environnement(dir, site.base);
    const lire = (n) => JSON.parse(fs.readFileSync(path.join(dir, 'data', `${n}.json`), 'utf8'));
    C.ecrireJSON(C.FICHIERS.campagnes(), { campagnes: { [ID]: { titre: 'T', statut: 'SOUMISE' } } });
    const lancer = () => principal({ argv: [], env: process.env, sortie: () => {}, sortir: false });
    assert.ok((await lancer()).ok);
    assert.deepEqual(lire('stats_2424').releves.map((r) => r.vues), [1234, 5]);
    assert.equal(lire('publications_2424').lectures[ID].nombre, 2);
    reel.tableau = null; reel.videos = [L(1)];                 // le tableau attendu a disparu
    assert.ok((await lancer()).ok);
    assert.equal(lire('stats_2424').releves.length, 2);
    assert.equal(lire('publications_2424').lectures[ID].erreur, 'PAGE_CHANGEE');
    assert.equal(Object.values(lire('publications_2424').publications).filter((x) => x.absente_site_le).length, 0);
    assert.equal(site.ecritures().length, 0);
  } finally { await site.arreter(); }
});
