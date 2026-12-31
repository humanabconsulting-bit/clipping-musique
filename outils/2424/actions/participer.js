#!/usr/bin/env node
// ACTION VERROUILLÉE — rejoindre une campagne (= accepter un contrat sur 2424media).
// Usage : node outils/2424/actions/participer.js <identifiant> --confirmer <identifiant>
//
// Agit pour de vrai SEULEMENT si TOUT est vrai :
//   1. config/reglages.json → auto_2424.actif = true et auto_2424.dry_run = false
//   2. variable DRY_RUN=false
//   3. la campagne est au statut EN_ATTENTE_PARTICIPATION avec une autorisation écrite du propriétaire
//      (campagnes.json → autorisation_participation = { par: "proprietaire", le: "<date>" })
//   4. --confirmer répète exactement le même identifiant
// Sinon : rien n'est envoyé (en simulation, le journal dit seulement ce qui AURAIT été fait).
'use strict';

const C = require('../commun');
const A = require('../authentification');
const N = require('../navigation');
const { changerStatut } = require('../statuts');
const { vide } = require('../donnees');
const { executer } = require('../lancer');

function verifierAutorisation(fiche, id, confirmer) {
  if (!fiche) throw new C.ActionBloquee(`campagne ${id} absente de campagnes.json`);
  if (fiche.statut !== 'EN_ATTENTE_PARTICIPATION') throw new C.ActionBloquee(`statut ${fiche.statut} (EN_ATTENTE_PARTICIPATION attendu)`);
  const a = fiche.autorisation_participation;
  if (!a || a.par !== 'proprietaire' || !a.le) throw new C.ActionBloquee('aucune autorisation écrite du propriétaire');
  if (confirmer !== id) throw new C.ActionBloquee('--confirmer doit répéter exactement l\'identifiant');
}

async function participer(id, { opts, journal, simulation, env, chromium }) {
  const fichier = C.lireJSON(C.FICHIERS.campagnes(), vide.campagnes());
  const fiche = fichier.campagnes[id];
  verifierAutorisation(fiche, id, opts.confirmer);
  if (simulation) {
    journal('simulation_participation', { campagne: id, aurait_fait: 'ouvrir l\'offre et cliquer « Participer »' });
    return { simulation: true, campagne: id };
  }
  C.verifierSuspension('participation');
  const s = await A.ouvrir({ lectureSeule: false, journal, env, chromium,
    chemins: [`/clipper/offres/${id}`, `/clipper/campaigns/${id}`, `/clipper/campaigns/${id}/*`] });
  try {
    await A.verifierSession(s);
    await A.allerA(s, `/clipper/offres/${id}`);
    await N.masquerFenetreBibliotheque(s.page);
    const bouton = s.page.getByRole('button', { name: 'Participer', exact: true });
    if (!(await bouton.count())) throw new C.PageChangee('bouton « Participer » introuvable');
    await bouton.first().click();
    // 24/12 (1er essai réel) : après le clic, 2424media redirige vers /clipper/campaigns/<id>, où « Soumettre »
    // est un LIEN (pas un onglet) : on attend la redirection, puis on cherche onglet, bouton ou lien.
    await s.page.waitForURL(new RegExp(`/clipper/campaigns/${id}`), { timeout: 20000 }).catch(() => {});
    await s.page.waitForLoadState('networkidle').catch(() => {});
    const rejointe = async () => (await s.page.getByRole('tab', { name: 'Soumettre', exact: true })
      .or(s.page.getByRole('button', { name: 'Soumettre', exact: true }))
      .or(s.page.getByRole('link', { name: 'Soumettre', exact: true })).count()) > 0
      || /Mes vid[ée]os[\s\S]*Mes gains/i.test(await N.texte(s.page));
    let invitation = await N.masquerFenetreBibliotheque(s.page).catch(() => 0);
    let ok = await rejointe();
    if (!ok) {
      // 24/12 (2e essai réel) : la redirection n'arrive pas toujours ; on ouvre nous-mêmes la page de la campagne
      await A.allerA(s, `/clipper/campaigns/${id}`).catch(() => {});
      await s.page.waitForLoadState('networkidle').catch(() => {});
      invitation ||= await N.masquerFenetreBibliotheque(s.page).catch(() => 0);
      ok = await rejointe();
    }
    if (!ok) throw new C.PageChangee('participation non confirmée par la page (onglet « Soumettre » absent)');
    if (invitation) fiche.bibliotheque_proposee = true;
    changerStatut(fiche, 'REJOINTE', 'participation faite avec l\'autorisation du propriétaire');
    C.ecrireJSON(C.FICHIERS.campagnes(), fichier);
    journal('participation_faite', { campagne: id });
    return { simulation: false, campagne: id, bibliotheque_proposee: Boolean(invitation) };
  } finally {
    await A.fermer(s);
  }
}

async function principal({ argv, env, sortie, chromium, sortir } = {}) {
  return executer('participer', (ctx) => participer(ctx.opts._[0], { ...ctx, chromium }), { argv, env, sortie, sortir });
}

if (require.main === module) principal();
module.exports = { verifierAutorisation, participer, principal };
