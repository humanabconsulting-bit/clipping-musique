#!/usr/bin/env node
// LECTURE SEULE — onglet « Mes vidéos » d'une campagne rejointe : vues, likes, commentaires, partages, statut
// → data/publications_2424.json + un relevé dans data/stats_2424.json.
// Usage : node outils/2424/lecture/lire-publications.js <identifiant> [--sans-ecrire]
'use strict';

const C = require('../commun');
const A = require('../authentification');
const N = require('../navigation');
const { analyserPublications } = require('../analyse');
const { fusionnerPublications, vide } = require('../donnees');
const { executer } = require('../lancer');

async function lirePublications(id, { journal, env, chromium, reference = new Date() }) {
  if (!/^[a-z0-9]{12,40}$/i.test(String(id || ''))) throw new C.Erreur2424('INCONNUE', 'Identifiant de campagne invalide.');
  const s = await A.ouvrir({ lectureSeule: true, journal, env, chromium, chemins: [`/clipper/campaigns/${id}/*`] });
  try {
    await A.verifierSession(s);
    await A.allerA(s, `/clipper/campaigns/${id}`);
    await N.cliquerOnglet(s.page, 'Mes vidéos');
    const liens = await s.page.$$eval('a[href*="tiktok.com/"]', (as) => as.map((a) => a.href));
    const pubs = analyserPublications(await N.texte(s.page), [...new Set(liens)], reference);
    return { publications: pubs, requetes_bloquees: s.bloquees.length };
  } finally {
    await A.fermer(s);
  }
}

async function principal({ argv, env, sortie, chromium, sortir } = {}) {
  return executer('lire-publications', async ({ opts, journal }) => {
    const id = opts._[0];
    const { publications, requetes_bloquees } = await lirePublications(id, { journal, env, chromium });
    journal('publications_lues', { campagne: id, nombre: publications.length, requetes_bloquees });
    if (opts['sans-ecrire']) return { publications };
    const P = C.lireJSON(C.FICHIERS.publications(), vide.publications());
    const S = C.lireJSON(C.FICHIERS.stats(), vide.stats());
    const bilan = fusionnerPublications(P, S, id, publications);
    C.ecrireJSON(C.FICHIERS.publications(), P);
    C.ecrireJSON(C.FICHIERS.stats(), S);
    journal('publications_enregistrees', { ajoutees: bilan.ajoutees.length, mises_a_jour: bilan.mises_a_jour.length });
    return { publications, bilan };
  }, { argv, env, sortie, sortir });
}

if (require.main === module) principal();
module.exports = { lirePublications, principal };
