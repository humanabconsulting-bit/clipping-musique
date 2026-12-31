#!/usr/bin/env node
// LECTURE SEULE — onglet « Mes vidéos » d'une campagne rejointe : vues, likes, commentaires, partages, statut
// → data/publications_2424.json + un relevé dans data/stats_2424.json.
// Usage : node outils/2424/lecture/lire-publications.js <identifiant> [--sans-ecrire]
'use strict';

const C = require('../commun');
const A = require('../authentification');
const N = require('../navigation');
const { analyserPublications } = require('../analyse');
const { fusionnerPublications, numeroVideo, vide } = require('../donnees');
const { executer } = require('../lancer');

const liensTikTok = (page) => page.$$eval('a[href*="tiktok.com/"]', (as) => as.map((a) => a.href));

/** Même lecture dans un navigateur déjà ouvert (passage planifié : un seul navigateur pour les gains et les vidéos). */
async function lireVideosDans(s, id, reference = new Date()) {
  await A.allerA(s, `/clipper/campaigns/${id}/videos`);
  await N.masquerFenetreBibliotheque(s.page);
  const pubs = analyserPublications(await N.texte(s.page), [...new Set((await liensTikTok(s.page)).map((u) => u.split(/[?#]/)[0]))], reference);
  A.verifierArret(s);
  if (pubs.some((p) => !numeroVideo(p.lien))) throw new C.PageChangee('lien TikTok absent dans « Mes vidéos »');
  return pubs;
}

/** Enregistre les lectures ; une campagne illisible garde ses données et note l'interruption de la collecte. */
function enregistrerVideos(lues, erreurs) {
  const lire = (f, d) => {                                 // un fichier existant abîmé n'est jamais écrasé
    if (!require('fs').existsSync(f)) return d;
    const x = C.lireJSON(f, null);
    if (!x) throw new C.Erreur2424('DONNEES', `${require('path').basename(f)} illisible : gardé tel quel.`);
    return x;
  };
  const P = lire(C.FICHIERS.publications(), vide.publications());
  const S = lire(C.FICHIERS.stats(), vide.stats());
  const total = { ajoutees: 0, confirmees: 0, absentes: 0 };
  for (const [id, x] of Object.entries(lues)) {
    const b = fusionnerPublications(P, S, id, x.pubs, x.le);
    for (const k of Object.keys(total)) total[k] += b[k].length;
  }
  for (const e of erreurs) P.lectures = { ...(P.lectures || {}), [e.campagne]: { ...(P.lectures?.[e.campagne] || {}), erreur_le: e.le, erreur: e.code } };
  C.ecrireJSON(C.FICHIERS.publications(), P);
  C.ecrireJSON(C.FICHIERS.stats(), S);
  return total;
}

async function lirePublications(id, { journal, env, chromium, reference = new Date() }) {
  if (!/^[a-z0-9]{12,40}$/i.test(String(id || ''))) throw new C.Erreur2424('INCONNUE', 'Identifiant de campagne invalide.');
  const s = await A.ouvrir({ lectureSeule: true, journal, env, chromium, chemins: [`/clipper/campaigns/${id}/*`] });
  try {
    await A.verifierSession(s);
    await A.allerA(s, `/clipper/campaigns/${id}`);
    await N.cliquerOnglet(s.page, 'Mes vidéos');
    const liens = await liensTikTok(s.page);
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
module.exports = { lireVideosDans, enregistrerVideos, lirePublications, principal };
