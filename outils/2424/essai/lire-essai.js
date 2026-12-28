#!/usr/bin/env node
// ESSAI D'AUTONOMIE (72 h, décidé le 28/12) — LECTURE SEULE de la liste des campagnes 2424 depuis GitHub Actions.
// Ne participe, ne soumet, ne publie rien et n'écrit AUCUN fichier de production (campagnes.json n'est pas touché) :
// le résultat va seulement dans le fichier donné par ESSAI_SORTIE (dossier temporaire du passage).
// Session : variable SESSION_2424 (secret GitHub), gardée en mémoire seulement (voir authentification.js).
'use strict';

const fs = require('fs');
const { lireCampagnes } = require('../lecture/lire-campagnes');
const { executer } = require('../lancer');
const A = require('../authentification');

// Sonde Cloudflare : une seule page permise (/api/auth/session), pour distinguer « bloqué par Cloudflare »
// de « session expirée » (les deux font échouer la lecture). Ne garde que statut et indices, jamais le contenu.
async function sonder(env) {
  let s;
  try {
    s = await A.ouvrir({ lectureSeule: true, env });
    const rep = await s.page.goto(`${s.base}/api/auth/session`, { waitUntil: 'load', timeout: 45000 });
    const texte = rep ? await rep.text().catch(() => '') : '';
    const h = rep ? rep.headers() : {};
    let json = null;
    try { json = JSON.parse(texte); } catch (e) { /* pas du JSON */ }
    return { statut: rep ? rep.status() : null, cf_mitigated: h['cf-mitigated'] || null,
      serveur: h.server || null, defi_cloudflare: /just a moment|cf-chl|challenge-platform|attention required/i.test(texte),
      json: json !== null, connecte: A.sessionValide(json) };
  } catch (e) {
    return { erreur: e.constructor && e.constructor.name ? e.constructor.name : 'Erreur' };
  } finally {
    await A.fermer(s);
  }
}

async function principal() {
  const sortie = process.env.ESSAI_SORTIE;
  if (!sortie) throw new Error('ESSAI_SORTIE manquant');
  const debut = Date.now();
  const sonde = await sonder(process.env);
  // nom « lire-… » + --planifie : un seul essai, même si un verrou de session existe (comme la tâche Claude)
  const res = await executer('lire-essai', ({ journal, env }) => lireCampagnes({ journal, env }),
    { argv: ['--planifie'], sortir: false });
  const r = res.ok ? res.resultat : null;
  const fiche = (c) => ({ id: c.id, titre: c.titre || null, statut_site: c.statut_site || null,
    budget_restant: c.budget_restant ?? null, pourcentage_utilise: c.pourcentage_utilise ?? null,
    date_fin: c.date_fin || null, incomplete: !!c.incomplete });
  const bilan = {
    le: new Date().toISOString(),
    ok: res.ok,
    code: res.ok ? null : res.erreur.code,
    message: res.ok ? null : res.erreur.message, // déjà passé par masquer()
    sonde,
    duree_s: Math.round((Date.now() - debut) / 1000),
    campagnes: r ? r.campagnes.filter((c) => c.id).map(fiche) : [],
    cartes_incompletes: r ? r.erreurs.length : null,
    requetes_bloquees: r ? r.requetes_bloquees : null,
    cloudflare: r ? r.cloudflare : null,
  };
  fs.writeFileSync(sortie, JSON.stringify(bilan, null, 2));
  // journal public : compteurs seulement
  console.log(`[essai] ok=${bilan.ok} code=${bilan.code} duree=${bilan.duree_s}s campagnes=${bilan.campagnes.length}` +
    ` cloudflare=${(bilan.cloudflare || []).length} bloquees=${bilan.requetes_bloquees}` +
    ` sonde_statut=${sonde.statut} defi_cloudflare=${sonde.defi_cloudflare} connecte=${sonde.connecte}`);
}

principal().catch((e) => { console.error('[essai] erreur inattendue'); process.exitCode = 1; });
