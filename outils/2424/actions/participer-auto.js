#!/usr/bin/env node
// ACTION VERROUILLÉE — rejoindre les campagnes que le chef d'agence a marquées « autorisation prédéfinie ».
// Usage : node outils/2424/actions/participer-auto.js [--max N]  (limite du jour calculée par le chef d'agence)
//
// Pour chaque campagne au statut EN_ATTENTE_PARTICIPATION avec autorisation_participation.par = "proprietaire",
// on revérifie les critères les plus sensibles sur les données du jour (budget restant ≥ minimum, date de fin,
// TikTok), puis on appelle participer() exactement comme à la main (mêmes verrous : auto_2424.dry_run = false
// ET DRY_RUN=false, sinon simple simulation). Une campagne en échec n'arrête pas les autres. Aucun nouvel essai.
'use strict';

const C = require('../commun');
const { vide } = require('../donnees');
const { executer } = require('../lancer');
const { participer } = require('./participer');

function criteres(reglagesComplets) {
  const a = (reglagesComplets && reglagesComplets.agence) || {};
  const c = a.criteres || {};
  return { actif: a.participation_auto === true, max: Number(a.participation_plafond_jour || 5),
    budgetMin: Number(c.budget_restant_min ?? 100), joursMin: Number(c.jours_restants_min ?? 3),
    lectureMaxH: Number(c.lecture_max_heures ?? 12) };
}

function aRejoindre(campagnes, crit, maintenant = new Date()) {
  const out = [];
  for (const [id, c] of Object.entries(campagnes)) {
    if (c.statut !== 'EN_ATTENTE_PARTICIPATION') continue;
    const a = c.autorisation_participation || {};
    if (a.par !== 'proprietaire' || !a.le) continue;
    const motifs = [];
    if (typeof c.budget_restant !== 'number' || c.budget_restant < crit.budgetMin) motifs.push(`budget restant ${c.budget_restant} € < ${crit.budgetMin} €`);
    const jours = c.date_fin ? Math.floor((new Date(c.date_fin.slice(0, 10)) - maintenant) / 864e5) : -1;
    if (jours < crit.joursMin) motifs.push(`${jours} jour(s) restant(s)`);
    if (Array.isArray(c.plateformes) && c.plateformes.length && !c.plateformes.some((p) => /tiktok/i.test(p))) motifs.push('pas de TikTok');
    // 02/01 : les chiffres revérifiés ici ne valent que si la lecture du site est récente (lecture en panne ou offre
    // disparue de la liste = fiche figée). Fiche jamais écrite par la lecture du site (champ absent) : non concernée.
    if (c.derniere_verification !== undefined && c.derniere_verification !== null) {
      const age = (maintenant - new Date(c.derniere_verification)) / 36e5;
      if (!Number.isFinite(age) || age > (crit.lectureMaxH ?? 12)) motifs.push('lecture du site trop ancienne ou illisible');
    }
    out.push({ id, titre: c.titre, motifs });
  }
  return out;
}

async function participerAuto({ opts, journal, simulation, env, chromium }) {
  const reglagesComplets = C.lireJSON(C.FICHIERS.reglages(), {});
  const crit = criteres(reglagesComplets);
  const campagnes = C.lireJSON(C.FICHIERS.campagnes(), vide.campagnes()).campagnes;
  const liste = aRejoindre(campagnes, crit);
  const auto = liste.filter((x) => (campagnes[x.id].autorisation_participation || {}).mode === 'autorisation_predefinie');
  const max = Number(opts.max || crit.max);
  const faits = [];
  for (const x of liste.slice(0, max)) {
    if (auto.includes(x) && !crit.actif) { journal('participation_ignoree', { campagne: x.id, motif: 'participation_auto coupée' }); continue; }
    if (x.motifs.length) { journal('participation_ignoree', { campagne: x.id, motif: x.motifs.join(', ') }); continue; }
    try {
      faits.push(await participer(x.id, { opts: { ...opts, confirmer: x.id }, journal, simulation, env, chromium }));
    } catch (e) {
      journal('participation_echec', { campagne: x.id, code: e.code || e.name, message: String(e.message).slice(0, 200) });
      if (e instanceof C.SessionExpiree) throw e;  // plus de session : on arrête tout, sans nouvel essai
    }
  }
  journal('participations', { candidates: liste.length, faites: faits.filter((f) => !f.simulation).length,
    simulees: faits.filter((f) => f.simulation).length });
  return faits;
}

async function principal({ argv, env, sortie, chromium, sortir } = {}) {
  return executer('participer-auto', (ctx) => participerAuto({ ...ctx, chromium }), { argv, env, sortie, sortir });
}

if (require.main === module) principal();
module.exports = { criteres, aRejoindre, participerAuto, principal };
