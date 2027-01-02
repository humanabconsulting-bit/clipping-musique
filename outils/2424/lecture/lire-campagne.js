#!/usr/bin/env node
// LECTURE SEULE — détail d'une campagne (tarif, budget, fin, brief, ressources) → data/campagnes.json.
// Usage : node outils/2424/lecture/lire-campagne.js <identifiant> [--sans-ecrire]
'use strict';

const C = require('../commun');
const A = require('../authentification');
const N = require('../navigation');
const { analyserDetail, corrigerDateFin } = require('../analyse');
const { fusionnerCampagnes, vide } = require('../donnees');
const { executer } = require('../lancer');

const RE_ID = /^[a-z0-9]{12,40}$/i;

async function lireCampagne(id, { journal, env, chromium, reference = new Date() }) {
  if (!RE_ID.test(String(id || ''))) throw new C.Erreur2424('INCONNUE', 'Identifiant de campagne invalide.');
  const s = await A.ouvrir({ lectureSeule: true, journal, env, chromium,
    chemins: [`/clipper/campaigns/${id}`, `/clipper/offres/${id}`] }); // seule cette campagne
  try {
    await A.verifierSession(s);
    // Campagne rejointe d'abord, sinon offre ouverte.
    let trouvee = false;
    for (const chemin of [`/clipper/campaigns/${id}`, `/clipper/offres/${id}`]) {
      try {
        await A.allerA(s, chemin);
        // 02/01 : il faut être arrivé sur la page de CETTE campagne ; tout renvoi ailleurs (liste, accueil…) = pas trouvée.
        if (N.estPageCampagne(s.page.url(), id)) { trouvee = true; break; }
      } catch (e) {
        if (!(e instanceof C.Erreur2424) || e.code !== 'INCONNUE') throw e;
      }
    }
    if (!trouvee) throw new C.Erreur2424('INCONNUE', `Campagne inconnue sur 2424media : ${id}`);
    const invitation = await N.masquerFenetreBibliotheque(s.page);
    const voirPlus = await N.developperBrief(s, journal);
    A.verifierArret(s);
    const titreH1 = await s.page.locator('h1').first().innerText().catch(() => '');
    const detail = analyserDetail(await N.texte(s.page), {
      id, titreH1, liensRessources: await N.liensExternes(s.page), boutons: await N.boutons(s.page), reference,
      briefDeveloppe: voirPlus.developpe,
    });
    const campagne = corrigerDateFin(detail, reference);
    A.verifierArret(s);
    if (invitation) campagne.bibliotheque_proposee = true;
    return { campagne, voir_plus: voirPlus, requetes_bloquees: s.bloquees.length, bloquees: s.bloquees,
      cloudflare: s.cloudflare };
  } finally {
    await A.fermer(s);
  }
}

async function principal({ argv, env, sortie, chromium, sortir } = {}) {
  return executer('lire-campagne', async ({ opts, journal }) => {
    const lu = await lireCampagne(opts._[0], { journal, env, chromium });
    const { campagne, requetes_bloquees } = lu;
    journal('campagne_lue', { id: campagne.id, statut_site: campagne.statut_site, brief_complet: campagne.brief_complet,
      requetes_bloquees });
    if (opts['sans-ecrire']) return lu;
    const fichier = C.lireJSON(C.FICHIERS.campagnes(), vide.campagnes());
    const bilan = fusionnerCampagnes(fichier, [campagne]);
    C.ecrireJSON(C.FICHIERS.campagnes(), fichier);
    journal('campagne_enregistree', bilan);
    return { campagne, bilan };
  }, { argv, env, sortie, sortir });
}

if (require.main === module) principal();
module.exports = { lireCampagne, principal };
