#!/usr/bin/env node
// LECTURE SEULE — onglet « Mes gains » des campagnes rejointes et terminées → data/revenus_2424.json (privé).
// Usage : node outils/2424/lecture/lire-gains.js [--planifie] [--sans-ecrire]
// Montants tels qu'affichés par 2424media, en centimes : par campagne, par compte, par vidéo. Jamais de prorata.
// 2424 ne donne pas la date de chaque gain : `releves` garde le total à chaque lecture où il a changé, ce qui permet de
// montrer l'évolution constatée entre deux lectures. Les coordonnées bancaires ne quittent jamais le navigateur.
'use strict';

const path = require('path');
const C = require('../commun');
const A = require('../authentification');
const N = require('../navigation');
const { analyserGains } = require('../analyse');
const { executer } = require('../lancer');

const SUIVIES = new Set(['REJOINTE', 'CONTENUS_DISPONIBLES', 'MONTAGE_EN_COURS', 'EN_ATTENTE_VALIDATION', 'APPROUVEE',
  'PROGRAMMEE', 'PUBLIEE', 'SOUMISE', 'SUIVIE', 'TERMINEE']);
const fichier = () => path.join(path.dirname(C.FICHIERS.campagnes()), 'revenus_2424.json');

/** Fusionne une lecture : dernier état par campagne + relevé seulement quand un montant change. */
function fusionnerGains(doc, id, titre, lu, le) {
  doc.version = 1;
  doc.campagnes = doc.campagnes || {};
  doc.releves = doc.releves || [];
  doc.campagnes[id] = { titre, lu_le: le, ...lu };
  const montants = lu.comptes || { '': lu.total };            // « '' » : 2424 ne détaille pas par compte
  // Campagne finie : le dernier détail par compte connu reste valable tant que le total n'a pas bougé.
  const dernier = {};
  for (const r of doc.releves) if (r.campagne === id) dernier[r.compte] = r.centimes;
  const connu = Object.values(dernier).reduce((a, x) => a + x, 0);
  if (!lu.comptes && Object.keys(dernier).length && connu === lu.total) return doc;
  if (!lu.comptes && Object.keys(dernier).some((c) => c)) montants[''] = lu.total - (connu - (dernier[''] || 0));
  const cles = new Set([...Object.keys(montants), ...(lu.comptes ? Object.keys(dernier) : [])]);
  for (const compte of cles) {
    const centimes = montants[compte] ?? 0;
    if (dernier[compte] !== centimes) doc.releves.push({ le, campagne: id, compte, centimes });
  }
  return doc;
}

async function lireGains({ journal, env, chromium }) {
  const camps = (C.lireJSON(C.FICHIERS.campagnes(), {}) || {}).campagnes || {};
  const ids = Object.keys(camps).filter((i) => /^[a-z0-9]{12,40}$/i.test(i) && SUIVIES.has(camps[i].statut));
  const res = { lus: {}, erreurs: [] };
  if (!ids.length) return res;
  const s = await A.ouvrir({ lectureSeule: true, journal, env, chromium,
    chemins: ids.map((i) => `/clipper/campaigns/${i}/earnings`) });
  try {
    await A.verifierSession(s);
    for (const id of ids) {
      try {
        await A.allerA(s, `/clipper/campaigns/${id}/earnings`);
        await N.masquerFenetreBibliotheque(s.page);
        const { texte, liens } = await N.texteGains(s.page);
        A.verifierArret(s);
        res.lus[id] = { titre: camps[id].titre || null, le: new Date().toISOString(), ...{ gains: analyserGains(texte, liens) } };
      } catch (e) {
        if (['SESSION_EXPIREE', 'REQUETE_INTERDITE'].includes(e.code)) throw e;
        res.erreurs.push({ campagne: id, code: e.code || 'INATTENDUE', motif: C.masquer(e.message).slice(0, 160) });
      }
    }
    return res;
  } finally {
    await A.fermer(s);
  }
}

/** Lit et enregistre. Une campagne illisible garde son dernier état connu ; un fichier existant abîmé n'est jamais écrasé. */
async function releverGains({ journal, env, chromium, ecrire = true }) {
  const fs = require('fs');
  const doc = fs.existsSync(fichier()) ? C.lireJSON(fichier(), null) : {};
  if (!doc || typeof doc !== 'object') throw new C.Erreur2424('DONNEES', 'revenus_2424.json illisible : gardé tel quel.');
  const { lus, erreurs } = await lireGains({ journal, env, chromium });
  for (const [id, x] of Object.entries(lus)) fusionnerGains(doc, id, x.titre, x.gains, x.le);
  doc.erreurs = erreurs;
  if (Object.keys(lus).length) doc.maj = new Date().toISOString();
  if (ecrire) C.ecrireJSON(fichier(), doc);
  journal('gains_releves', { campagnes: Object.keys(lus).length, erreurs: erreurs.length });   // aucun montant au journal
  return doc;
}

async function principal({ argv, env, sortie, chromium, sortir } = {}) {
  return executer('lire-gains', ({ opts, journal }) => releverGains({ journal, env, chromium, ecrire: !opts['sans-ecrire'] }),
    { argv, env, sortie, sortir });
}

if (require.main === module) principal();
module.exports = { SUIVIES, fusionnerGains, lireGains, releverGains, principal };
