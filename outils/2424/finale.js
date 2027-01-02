// Derniers contrôles juste avant un envoi à 2424media (31/12) : réglage Studio, page réelle, réservation unique.
'use strict';

const cp = require('node:child_process');
const { ActionBloquee, suspensionsInitialisees } = require('./commun');
const { analyserDetail, corrigerDateFin, lignes } = require('./analyse');

const DEPOT = 'repos/humanabconsulting-bit/clipping-musique-donnees';
const BRANCHE_SECOURS = 'claude/reservations-2424';   // si la session n'a pas le droit d'écrire sur main

function stop(motif = 'Contrôle final 2424 incomplet ou autorisation modifiée') { throw new ActionBloquee(motif); }

/** Réglage « soumission automatique » de Studio : anciennes vidéos comprises (01/01), comptes exclus jamais. */
/** Comptes TikTok des réglages (`chaines`), comme musique/comptes_regles.py : plus de liste écrite dans le code (02/01).
 *  Réglages illisibles ou sans compte = aucun compte connu, donc aucun envoi. */
function comptesMusique(reglages) {
  const ch = Array.isArray(reglages?.chaines) ? reglages.chaines : [];
  return ch.filter((c) => typeof c?.nom === 'string' && c.nom.startsWith('@') && (c.service ?? 'tiktok') === 'tiktok')
    .map((c) => c.nom.toLowerCase());
}

function modeValide(m, rev, d, now, comptes = []) {
  const [active, publiee, verifiee] = [m?.le, d?.publie_le, d?.lien_verifie_le].map((x) => Date.parse(x));
  const exclus = m?.comptes_exclus ?? [];
  if (!rev || m?.auto !== true || m.source !== 'studio' || m.par !== 'proprietaire' || m.revision !== rev
    || !Array.isArray(exclus) || exclus.some((x) => String(x).toLowerCase() === String(d.chaine).toLowerCase())
    || !comptes.includes(String(d.chaine).toLowerCase()) || d.echec_publication || d.indisponible_le || d.verification_requise
    || !(active <= +now && publiee <= verifiee && verifiee <= +now)) stop();
}

/** Dernière décision du propriétaire qui interdit l'envoi automatique (même règle que veto() dans musique/suivi2424.py). */
function veto(commandes, code, now) {
  const d = commandes.filter((x) => (['refuser_soumission_2424', 'reporter_soumission_2424'].includes(x?.action)
    ? !Array.isArray(x.codes) || x.codes.includes(code)
    : x?.action === 'soumettre_2424' && Array.isArray(x.codes) && x.codes.includes(code))).at(-1);
  if (!d || d.action === 'soumettre_2424') return false;
  return d.action === 'refuser_soumission_2424' || !(Date.parse(d.jusqu_au) <= +now);
}

/** Vidéo publique ? oEmbed officiel de TikTok (sans session, lecture seule). `absente` = réponse nette, pas une panne. */
async function publique(lien, fetcher = fetch) {
  const compte = (String(lien).match(/tiktok\.com\/@([^/]+)\//) || [])[1]?.toLowerCase() || '';
  // 31/12 : TikTok répond « 400 » à une adresse sans « www » (forme donnée par Buffer) alors que la vidéo est en ligne.
  const adresse = String(lien).replace(/^https:\/\/(?:m\.)?tiktok\.com\//i, 'https://www.tiktok.com/');
  try {
    const r = await fetcher(`https://www.tiktok.com/oembed?url=${encodeURIComponent(adresse)}`, { signal: AbortSignal.timeout(20000) });
    if (!r.ok) return { ok: false, raison: `oEmbed ${r.status}`, ...([400, 404, 410].includes(r.status) ? { absente: true } : {}) };
    const j = await r.json();
    const auteur = String(j.author_unique_id || (String(j.author_url || '').match(/@([^/?]+)/) || [])[1] || '').toLowerCase();
    if (auteur && auteur !== compte) return { ok: false, raison: 'auteur différent du lien', absente: true };
    return { ok: true };
  } catch (e) {
    return { ok: false, raison: `oEmbed injoignable (${e.name})` };
  }
}

/** Encore en ligne ? TikTok injoignable d'ici : le mode automatique exige un contrôle de moins de 72 h (fait par GitHub). */
async function verifierPublique(lien, controleLe, auto, fetcher, now = new Date()) {
  const v = await publique(lien, fetcher);
  if (v.absente) stop(`vidéo TikTok indisponible ou d'un autre compte (${v.raison})`);
  if (!v.ok && auto && !(+now - Date.parse(controleLe) <= 72 * 3600e3)) stop('présence de la vidéo sur TikTok non vérifiable');
}

const chemin = (url) => new URL(url).pathname.replace(/\/$/, '');

/** Page « Aperçu » : seule page qui montre le budget et la date de fin. */
function verifierApercu(texte, id, titre, url, jour, reference = new Date()) {
  if (chemin(url) !== `/clipper/campaigns/${id}`) stop('page de la campagne inattendue');
  if (/soumissions?\s+(suspendues?|ferm[ée]es?)|participation refus[ée]e|en attente de d[ée]cision/i.test(texte)) {
    stop('campagne suspendue ou fermée sur 2424media');
  }
  // Même correction que la lecture habituelle : le site affiche parfois une année passée pour une campagne ouverte.
  const c = corrigerDateFin(analyserDetail(texte, { id, titreH1: titre, reference }), reference);
  if (c.statut_site !== 'en_cours') stop('campagne qui n\'est plus en cours sur 2424media');
  if (!(c.budget_restant > 0)) stop('budget restant absent ou épuisé sur 2424media');
  if (!c.date_fin || c.date_fin < jour) stop('date de fin absente ou dépassée sur 2424media');
}

/** Page « Soumettre » (…/submit) : même campagne, toujours ouverte. Elle n'affiche ni budget ni date. */
function verifierEnvoi(texte, id, titre, titreApercu, url) {
  const base = `/clipper/campaigns/${id}`;
  const L = lignes(texte);
  if (![base, `${base}/submit`].includes(chemin(url)) || !titre || titre !== titreApercu) stop('page d\'envoi inattendue');
  if (/soumissions?\s+(suspendues?|ferm[ée]es?)/i.test(texte)) stop('soumissions suspendues ou fermées par 2424media');
  if (!L.some((l) => /^en cours$/i.test(l)) || L.some((l) => /^termin[ée]e$/i.test(l))) stop('campagne qui n\'est plus en cours sur 2424media');
}

function gh(args, input) {
  return cp.execFileSync('gh', ['api', ...args], { encoding: 'utf8', timeout: 15000, maxBuffer: 32e6,
    stdio: ['pipe', 'pipe', 'pipe'], ...(input ? { input: JSON.stringify(input) } : {}) });
}
const codeHttp = (e) => Number((String(e?.stderr || '').match(/HTTP (\d{3})/) || [])[1]) || 0;

/** Version de `main` lue à l'instant : la copie locale peut dater du début du passage (OFF ou refus arrivé entre-temps). */
function distant(nom, dossier = 'data') {
  try {
    return JSON.parse(gh([`${DEPOT}/contents/${dossier}/${nom}.json?ref=main`, '-H', 'Accept: application/vnd.github.raw+json']));
  } catch { return stop('réglages Studio illisibles au moment de l\'envoi'); }
}

/** Arrêts d'urgence relus sur main. Jamais initialisé = rien n'est suspendu ; disparu ou toute autre erreur = on n'envoie pas. */
function suspensions() {
  try {
    return JSON.parse(gh([`${DEPOT}/contents/data/suspensions.json?ref=main`, '-H', 'Accept: application/vnd.github.raw+json']));
  } catch (e) {
    if (codeHttp(e) === 404 && !suspensionsInitialisees()) return { composants: {} };
    return stop('arrêts d\'urgence illisibles au moment de l\'envoi');
  }
}

function lireReservation(fichier, branche) {
  try {
    const r = JSON.parse(gh([`${DEPOT}/contents/${fichier}?ref=${encodeURIComponent(branche)}`]));
    return { sha: r.sha, ...JSON.parse(Buffer.from(r.content, 'base64').toString('utf8')) };
  } catch (e) {
    if (codeHttp(e) === 404) return null;
    return stop('réservation illisible : rien envoyé');
  }
}

/**
 * Réservation unique d'une vidéo AVANT le clic : création atomique du fichier (GitHub refuse un 2e fichier du même nom).
 * Deux passages simultanés → un seul continue. Une réservation « ANNULEE » (arrêt certain avant le clic) peut resservir ;
 * une « TENTATIVE » sans suite reste bloquée : à vérifier dans « Mes vidéos », jamais renvoyée seule.
 */
function reserver(id, lien, rev) {
  const numero = lien.split('/').pop();
  if (!/^\d{15,22}$/.test(numero)) stop();
  const fichier = `data/tentatives_2424/${numero}.json`;
  const fiche = { campagne: id, lien, revision: rev || null, le: new Date().toISOString(), statut: 'TENTATIVE' };
  let connue = null;
  for (const branche of ['main', BRANCHE_SECOURS]) {
    const r = lireReservation(fichier, branche);
    if (!r) continue;
    if (r.statut !== 'ANNULEE') stop('RESERVATION_EXISTANTE : envoi déjà tenté, à vérifier dans « Mes vidéos »');
    connue = { branche, sha: r.sha };
  }
  const ecrire = (branche, sha, contenu) => JSON.parse(gh(['--method', 'PUT', `${DEPOT}/contents/${fichier}`, '--input', '-'],
    { branch: branche, message: 'Réservation unique 2424', ...(sha ? { sha } : {}),
      content: Buffer.from(JSON.stringify(contenu)).toString('base64') })).content.sha;
  let branche = connue ? connue.branche : 'main';
  let sha = null;
  for (let essai = 0; !sha; essai++) {
    try {
      sha = ecrire(branche, connue?.sha, fiche);
    } catch (e) {
      const code = codeHttp(e);
      if (code === 403 && branche === 'main' && !connue) {        // main interdit à cette session : branche commune
        branche = BRANCHE_SECOURS;
        try {
          const tete = JSON.parse(gh([`${DEPOT}/git/ref/heads/main`])).object.sha;
          gh(['--method', 'POST', `${DEPOT}/git/refs`, '--input', '-'], { ref: `refs/heads/${BRANCHE_SECOURS}`, sha: tete });
        } catch (x) { if (codeHttp(x) !== 422) stop('réservation impossible : rien envoyé'); }   // 422 = existe déjà
        continue;
      }
      // 409 = un autre commit au même instant : on revérifie que personne n'a réservé, puis on réessaie
      if (code === 409 && essai < 3 && (!lireReservation(fichier, branche) || connue)) continue;
      stop('RESERVATION_NON_CONFIRMEE : rien envoyé, à vérifier dans « Mes vidéos »');
    }
  }
  return {
    /** Arrêt certain AVANT le clic : la vidéo pourra être reprise. En cas d'échec, elle reste simplement bloquée. */
    annuler(motif) {
      try { ecrire(branche, sha, { ...fiche, statut: 'ANNULEE', motif: String(motif || '').slice(0, 160), annulee_le: new Date().toISOString() }); return true; } catch { return false; }
    },
  };
}

module.exports = { comptesMusique, BRANCHE_SECOURS, veto, publique, verifierPublique, modeValide, verifierApercu, verifierEnvoi, distant, suspensions, reserver };
