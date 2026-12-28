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

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

/** Empreinte du lecteur de page : elle change dès que le programme est corrigé → la lecture reprend aussitôt. */
const LECTEUR = ['analyse.js', 'navigation.js', 'lecture/lire-campagne.js'].reduce((h, f) =>
  h.update(fs.readFileSync(path.join(__dirname, '..', f))), crypto.createHash('sha256')).digest('hex').slice(0, 12);
const REESSAI_MS = 23 * 36e5; // même lecteur, même page illisible : un seul essai par jour

/** Dernière PAGE_CHANGEE de cette campagne avec CE lecteur, si aucune lecture n'a réussi depuis ; sinon null. */
function blocageConnu(entrees, id, lecteur = LECTEUR) {
  let bloc = null;
  for (const { t, evenement, details: d } of entrees || []) {
    if (evenement === 'campagne_lue' && d && d.id === id) bloc = null;
    if (evenement === 'erreur' && d && d.campagne === id && d.code === 'PAGE_CHANGEE' && d.lecteur === lecteur) bloc = t;
  }
  return bloc;
}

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
        if (!/\/clipper\/campaigns\/?$/.test(new URL(s.page.url()).pathname)) { trouvee = true; break; }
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
    const id = opts._[0];
    const bloc = blocageConnu(C.lireJSON(C.FICHIERS.journal(), {}).entrees, id);
    if (bloc && opts.planifie && Date.now() - Date.parse(bloc) < REESSAI_MS) {
      journal('lecture_suspendue', { campagne: id, code: 'PAGE_CHANGEE', depuis: bloc });
      return { suspendue: true };
    }
    let lu;
    try {
      lu = await lireCampagne(id, { journal, env, chromium });
    } catch (e) {
      if (e instanceof C.PageChangee) e.contexte = { campagne: id, lecteur: LECTEUR };
      throw e;
    }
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
module.exports = { LECTEUR, blocageConnu, lireCampagne, principal };
