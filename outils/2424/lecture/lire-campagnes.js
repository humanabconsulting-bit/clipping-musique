#!/usr/bin/env node
// LECTURE SEULE — liste des campagnes (nouvelles offres, en cours, terminées) → data/campagnes.json.
// Usage : node outils/2424/lecture/lire-campagnes.js [--detail <identifiant>] [--sans-ecrire]
//   --detail : lit aussi CETTE offre (et aucune autre) dans le même navigateur, puis fusionne liste + détail.
// Ne peut ni rejoindre ni soumettre : navigateur en lecture seule (requêtes d'écriture bloquées, liste blanche).
'use strict';

const C = require('../commun');
const A = require('../authentification');
const N = require('../navigation');
const { analyserListe, analyserDetail, fusionnerListeDetail } = require('../analyse');
const { fusionnerCampagnes, vide } = require('../donnees');
const { executer } = require('../lancer');
const { releverGains } = require('./lire-gains');

async function lireCampagnes({ journal, env, chromium, detail = null, reference = new Date() }) {
  if (detail !== null && !/^[a-z0-9]{12,40}$/i.test(String(detail))) {
    throw new C.Erreur2424('INCONNUE', 'Identifiant de campagne invalide.');
  }
  const s = await A.ouvrir({ lectureSeule: true, journal, env, chromium });
  try {
    await A.verifierSession(s);
    await A.allerA(s, '/clipper/campaigns');
    await N.masquerFenetreBibliotheque(s.page);
    const cartes = await N.cartesCampagnes(s.page);
    const liste = analyserListe(cartes, await N.texte(s.page), reference);
    A.verifierArret(s);
    for (const e of liste.erreurs) journal('carte_incomplete', e);
    const res = { ...liste };
    if (detail) {
      const carte = liste.campagnes.find((c) => c.id === detail);
      if (!carte) throw new C.Erreur2424('INCONNUE', `Campagne absente de la liste : ${detail}`);
      const chemin = carte.statut_site === 'offre' ? `/clipper/offres/${detail}` : `/clipper/campaigns/${detail}`;
      A.autoriserChemin(s, chemin); // seule page de campagne ajoutée à la liste blanche
      await A.allerA(s, chemin);
      if (!N.estPageCampagne(s.page.url(), detail)) throw new C.PageChangee('renvoi vers une autre page que la campagne demandée');
      const invitation = await N.masquerFenetreBibliotheque(s.page);
      const voirPlus = await N.developperBrief(s, journal);
      A.verifierArret(s);
      const titreH1 = await s.page.locator('h1').first().innerText().catch(() => '');
      const det = analyserDetail(await N.texte(s.page), { id: detail, titreH1, reference,
        liensRessources: await N.liensExternes(s.page), boutons: await N.boutons(s.page), briefDeveloppe: voirPlus.developpe });
      A.verifierArret(s);
      res.detail = fusionnerListeDetail(carte, det, reference);
      if (invitation) res.detail.bibliotheque_proposee = true;
      res.voir_plus = voirPlus;
    }
    res.requetes_bloquees = s.bloquees.length;
    res.bloquees = s.bloquees;
    res.cloudflare = s.cloudflare;
    return res;
  } finally {
    await A.fermer(s);
  }
}

async function principal({ argv, env, sortie, chromium, sortir } = {}) {
  return executer('lire-campagnes', async ({ opts, journal }) => {
    const lu = await lireCampagnes({ journal, env, chromium, detail: typeof opts.detail === 'string' ? opts.detail : null });
    journal('campagnes_lues', { offres: lu.offres.length, en_cours: lu.en_cours.length, terminees: lu.terminees.length,
      incompletes: lu.erreurs.length, requetes_bloquees: lu.requetes_bloquees });
    if (opts['sans-ecrire']) return lu;
    const lues = lu.detail ? lu.campagnes.map((c) => (c.id === lu.detail.id ? lu.detail : c)) : lu.campagnes;
    const fichier = C.lireJSON(C.FICHIERS.campagnes(), vide.campagnes());
    const bilan = fusionnerCampagnes(fichier, lues);
    C.ecrireJSON(C.FICHIERS.campagnes(), fichier);
    journal('campagnes_enregistrees', bilan);
    // 31/12 : la même tâche planifiée relève aussi « Mes gains » ; un échec ici ne touche jamais la lecture des campagnes.
    if (opts.planifie) {
      try { await releverGains({ journal, env, chromium }); } catch (e) { journal('gains_non_lus', { code: e.code || 'INATTENDUE', message: e.message }); }
    }
    return { ...lu, bilan };
  }, { argv, env, sortie, sortir });
}

if (require.main === module) principal();
module.exports = { lireCampagnes, principal };
