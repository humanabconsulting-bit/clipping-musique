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

// Sonde : distingue clairement QUATRE états, sans jamais contourner Cloudflare.
//   LECTURE_OK        : vraie page atteinte + session valide.
//   BLOQUE_CLOUDFLARE : défi Cloudflare présent et non terminé par le vrai navigateur.
//   SESSION_EXPIREE   : site atteint (défi absent ou résolu) mais renvoi connexion / aucun compte.
//   ERREUR_RESEAU     : site injoignable / erreur technique.
// On passe par une PAGE HTML (où le défi « managé » peut se terminer dans le vrai navigateur) avant l'API JSON.
// Ne garde que statut et indices, jamais le contenu ni la session.
const entete = (rep, nom) => { try { return rep ? (rep.headers()[nom] || null) : null; } catch (e) { return null; } };
const marqueDefi = (t) => /just a moment|cf-chl|challenge-platform|attention required|checking your browser/i.test(t || '');

async function sonder(env) {
  let s;
  try {
    s = await A.ouvrir({ lectureSeule: true, env });
    let defi_vu = false;
    let defi_resolu = null;
    const repPage = await s.page.goto(`${s.base}/clipper/campaigns`, { waitUntil: 'domcontentloaded', timeout: 45000 })
      .catch(() => null);
    if (!repPage) return { diagnostic: 'ERREUR_RESEAU', statut: null, defi_cloudflare: false, json: false, connecte: false };
    const statutPage = repPage.status();
    if (await A.estDefiCloudflare(s.page, repPage)) {
      defi_vu = true;
      defi_resolu = await A.attendreDefiCloudflare(s.page);
      if (!defi_resolu) {
        return { diagnostic: 'BLOQUE_CLOUDFLARE', statut: statutPage, cf_mitigated: entete(repPage, 'cf-mitigated'),
          defi_cloudflare: true, defi_resolu: false, json: false, connecte: false };
      }
    }
    if (A.estPageConnexion(s.page.url())) {
      return { diagnostic: 'SESSION_EXPIREE', statut: statutPage, defi_cloudflare: defi_vu, defi_resolu,
        json: false, connecte: false };
    }
    const rep = await s.page.goto(`${s.base}/api/auth/session`, { waitUntil: 'load', timeout: 30000 }).catch(() => null);
    const statut = rep ? rep.status() : null;
    const texte = rep ? await rep.text().catch(() => '') : '';
    let json = null;
    try { json = JSON.parse(texte); } catch (e) { /* pas du JSON */ }
    if ((statut && statut === 403) || marqueDefi(texte)) {
      return { diagnostic: 'BLOQUE_CLOUDFLARE', statut, cf_mitigated: entete(rep, 'cf-mitigated'),
        defi_cloudflare: true, defi_resolu, json: json !== null, connecte: false };
    }
    const connecte = A.sessionValide(json);
    return { diagnostic: connecte ? 'LECTURE_OK' : 'SESSION_EXPIREE', statut, cf_mitigated: entete(rep, 'cf-mitigated'),
      serveur: entete(rep, 'server'), defi_cloudflare: defi_vu, defi_resolu, json: json !== null, connecte };
  } catch (e) {
    const code = e && e.code ? e.code : (e && e.constructor && e.constructor.name ? e.constructor.name : 'Erreur');
    const diagnostic = code === 'SESSION_EXPIREE' || code === 'SessionExpiree' ? 'SESSION_EXPIREE'
      : code === 'BLOQUE_CLOUDFLARE' ? 'BLOQUE_CLOUDFLARE' : 'ERREUR_RESEAU';
    return { diagnostic, erreur: code, defi_cloudflare: diagnostic === 'BLOQUE_CLOUDFLARE', json: false, connecte: false };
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
  console.log(`[essai] diagnostic=${sonde.diagnostic} ok=${bilan.ok} code=${bilan.code} duree=${bilan.duree_s}s` +
    ` campagnes=${bilan.campagnes.length} cloudflare=${(bilan.cloudflare || []).length} bloquees=${bilan.requetes_bloquees}` +
    ` sonde_statut=${sonde.statut} defi=${sonde.defi_cloudflare} defi_resolu=${sonde.defi_resolu} connecte=${sonde.connecte}`);
}

if (require.main === module) {
  principal().catch((e) => { console.error('[essai] erreur inattendue'); process.exitCode = 1; });
}

module.exports = { sonder };
