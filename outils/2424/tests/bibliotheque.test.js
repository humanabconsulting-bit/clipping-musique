'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { choisir, masquer } = require('../bibliotheque/connecteur');

test('le code personnel est toujours masqué', () => {
  assert.strictEqual(masquer('code ABCD-12EF-XY34 ok'), 'code <code> ok');
});

test('choix tour à tour par onglet, jamais deux fois le même fichier, jamais un son modifié', () => {
  const listes = [{ onglet: 'Ambiance', fichiers: [{ nom: 'a1' }, { nom: 'a2' }, { nom: 'a3' }] },
    { onglet: 'Speed up', fichiers: [{ nom: 's1' }] }, { onglet: 'Dessin animé', fichiers: [{ nom: 'd1' }] }];
  const r = choisir(listes, new Set(['Ambiance/a1']), 3).map((f) => `${f.onglet}/${f.nom}`);
  assert.deepStrictEqual(r, ['Ambiance/a2', 'Dessin animé/d1', 'Ambiance/a3']);
});
