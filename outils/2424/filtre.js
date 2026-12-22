// Liste blanche des requêtes du navigateur (lecture ET actions). Fonction PURE : testable sans navigateur.
//
// Autorisé :
//   - GET des pages : /api/auth/session, /clipper/campaigns, /login (pour détecter une session expirée),
//     et les pages EXPLICITEMENT demandées pendant le lancement (ex. /clipper/offres/<id>), y compris leur
//     version « RSC » de Next.js quand ce n'est PAS un préchargement ;
//   - GET des ressources techniques : /_next/static/…, /_next/image…, fichiers .js .css .woff .png …,
//     scripts / styles / polices / images d'autres domaines (sauf mesure d'audience) ;
//   - POST du contrôle technique Cloudflare : même domaine que le site ET chemin /cdn-cgi/challenge-platform/… ;
//   - en mode ACTION seulement : POST vers le site (participer / soumettre, déjà verrouillés ailleurs).
// Bloqué : tout le reste — Paramètres, Paiements, Documents, Comptes, Parrainage, Déconnexion, autres campagnes /
// offres, préchargements Next.js, PUT / PATCH / DELETE (toujours), POST hors Cloudflare en lecture.
// Un POST « Cloudflare » qui ne correspond pas exactement → bloqué ET arrêt du lancement.
'use strict';

const CHEMINS_TOUJOURS = new Set(['/api/auth/session', '/clipper/campaigns', '/login']);
const CHEMIN_CLOUDFLARE = '/cdn-cgi/challenge-platform/';
const STATIQUE = /\.(js|mjs|css|woff2?|ttf|otf|png|jpe?g|gif|webp|avif|svg|ico)$/i;
const TYPES_TECHNIQUES = new Set(['script', 'stylesheet', 'font', 'image']);
const MESURE_AUDIENCE = /(^|\.)cloudflareinsights\.com$/i;
const METHODES_LECTURE = new Set(['GET', 'HEAD', 'OPTIONS']);

/** Chemin sûr pour le journal : jamais de paramètres ; le chemin Cloudflare (jetons) est raccourci. */
function cheminJournal(url) {
  try {
    const u = new URL(url);
    const p = u.pathname.startsWith(CHEMIN_CLOUDFLARE) ? `${CHEMIN_CLOUDFLARE}…` : u.pathname;
    return { hote: u.host, chemin: p.length > 120 ? `${p.slice(0, 120)}…` : p };
  } catch (e) {
    return { hote: '?', chemin: '?' };
  }
}

/** Préchargement automatique (Next.js ou navigateur) : jamais autorisé, même vers une page de la liste. */
function estPrechargement(u, entetes) {
  return !!entetes['next-router-prefetch'] || !!entetes['next-router-segment-prefetch']
    || /prefetch/i.test(entetes.purpose || '') || /prefetch/i.test(entetes['sec-purpose'] || '')
    || u.pathname.startsWith('/_next/data/');
}

/** Page autorisée ? `chemins` : chemins exacts, ou « /préfixe/* » pour une page et ses sous-pages (onglets). */
function cheminAutorise(ch, chemins = new Set()) {
  if (CHEMINS_TOUJOURS.has(ch) || chemins.has(ch)) return true;
  for (const c of chemins) {
    if (c.endsWith('/*') && (ch === c.slice(0, -2) || ch.startsWith(c.slice(0, -1)))) return true;
  }
  return false;
}

/**
 * @param {{methode:string, url:string, type?:string, entetes?:object}} req
 * @param {{base:string, chemins?:Set<string>, lectureSeule?:boolean}} regle
 * @returns {{ok:boolean, motif:string, arret?:boolean, journaliser?:boolean}}
 */
function decider(req, { base, chemins = new Set(), lectureSeule = true }) {
  let u;
  let b;
  try { u = new URL(req.url); b = new URL(base); } catch (e) { return { ok: false, motif: 'adresse_invalide' }; }
  const methode = String(req.methode || '').toUpperCase();
  const entetes = req.entetes || {};
  const memeSite = u.host === b.host;
  const ch = u.pathname;

  if (methode === 'POST') {
    if (memeSite && ch.startsWith(CHEMIN_CLOUDFLARE)) return { ok: true, motif: 'cloudflare_controle', journaliser: true };
    if (ch.includes('/cdn-cgi/') || /cloudflare/i.test(u.host)) return { ok: false, motif: 'cloudflare_hors_liste', arret: true };
    if (!lectureSeule && memeSite) return { ok: true, motif: 'action_verrouillee', journaliser: true };
    return { ok: false, motif: lectureSeule ? 'ecriture_bloquee' : 'hors_site' };
  }
  if (!METHODES_LECTURE.has(methode)) return { ok: false, motif: 'methode_interdite' };

  if (memeSite) {
    if (ch.startsWith('/_next/static/') || ch.startsWith('/_next/image') || ch.startsWith(CHEMIN_CLOUDFLARE)) {
      return { ok: true, motif: 'technique' };
    }
    if (estPrechargement(u, entetes)) return { ok: false, motif: 'prechargement' };
    if (STATIQUE.test(ch) && !/^\/(clipper|api)\//.test(ch)) return { ok: true, motif: 'technique' };
    if (cheminAutorise(ch, chemins)) return { ok: true, motif: 'page_autorisee' };
    return { ok: false, motif: 'page_non_autorisee' };
  }
  if (MESURE_AUDIENCE.test(u.host)) return { ok: false, motif: 'mesure_audience' };
  if (TYPES_TECHNIQUES.has(req.type)) return { ok: true, motif: 'technique_externe' };
  return { ok: false, motif: 'hors_site' };
}

module.exports = { CHEMINS_TOUJOURS, CHEMIN_CLOUDFLARE, decider, cheminJournal, estPrechargement, cheminAutorise };
