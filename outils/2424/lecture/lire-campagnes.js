#!/usr/bin/env node
// LECTURE SEULE — liste des campagnes (offres ouvertes, rejointes, terminées) → data/campagnes.json.
// Usage : node outils/2424/lecture/lire-campagnes.js [--sans-ecrire]
// Ne peut ni rejoindre ni soumettre : navigateur en lecture seule (requêtes d'écriture bloquées).
'use strict';

const C = require('../commun');
const A = require('../authentification');
const N = require('../navigation');
const { analyserListe } = require('../analyse');
const { fusionnerCampagnes, vide } = require('../donnees');
const { executer } = require('../lancer');

async function lireCampagnes({ journal, env, chromium, reference = new Date() }) {
  const s = await A.ouvrir({ lectureSeule: true, journal, env, chromium });
  try {
    await A.verifierSession(s);
    await A.allerA(s, '/clipper/campaigns');
    await N.masquerFenetreBibliotheque(s.page);
    const cartes = await N.cartesCampagnes(s.page);
    const liste = analyserListe(cartes, await N.texte(s.page), reference);
    A.verifierArret(s);
    return { campagnes: liste, requetes_bloquees: s.bloquees.length, bloquees: s.bloquees, cloudflare: s.cloudflare };
  } finally {
    await A.fermer(s);
  }
}

async function principal({ argv, env, sortie, chromium, sortir } = {}) {
  return executer('lire-campagnes', async ({ opts, journal }) => {
    const lu = await lireCampagnes({ journal, env, chromium });
    const { campagnes, requetes_bloquees } = lu;
    journal('campagnes_lues', { nombre: campagnes.length, requetes_bloquees });
    if (opts['sans-ecrire']) return lu;
    const fichier = C.lireJSON(C.FICHIERS.campagnes(), vide.campagnes());
    const bilan = fusionnerCampagnes(fichier, campagnes);
    C.ecrireJSON(C.FICHIERS.campagnes(), fichier);
    journal('campagnes_enregistrees', bilan);
    return { campagnes, bilan };
  }, { argv, env, sortie, sortir });
}

if (require.main === module) principal();
module.exports = { lireCampagnes, principal };
