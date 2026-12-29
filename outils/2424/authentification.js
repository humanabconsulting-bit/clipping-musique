// Connexion à 2424media : session prise dans un secret, jamais écrite nulle part ; navigateur « lecture seule ».
//
// Deux façons de fournir la session (aucune n'écrit la valeur dans un fichier ou un journal) :
//  1. Secret réseau de l'environnement cloud Claude (choix du 22/12) : le proxy ajoute lui-même l'en-tête
//     Cookie aux requêtes vers 2424media.com. Le programme ne voit jamais la valeur. Activer avec
//     SESSION_2424_RESEAU=1.
//  2. Variable d'environnement SESSION_2424 (valeur du cookie __Secure-next-auth.session-token), par exemple
//     depuis un secret GitHub. Gardée en mémoire seulement.
// Sans l'un des deux : arrêt immédiat (SessionExpiree), sans connexion.
'use strict';

const { SessionExpiree, Erreur2424, base2424 } = require('./commun');
const { decider, cheminJournal, cheminAutorise } = require('./filtre');

const NOM_COOKIE = '__Secure-next-auth.session-token';

// Marqueurs d'une page de « défi » Cloudflare (interstitiel, PAS la vraie page).
const MARQUEURS_DEFI = /just a moment|un instant|attention required|cf-chl|challenge-platform|checking your browser/i;

/** La réponse / page affichée est-elle un défi Cloudflare (et non la vraie page) ? */
async function estDefiCloudflare(page, rep) {
  try {
    if (rep && (rep.status() === 403 || rep.status() === 429 || rep.status() === 503)) return true;
    const h = rep ? rep.headers() : {};
    if (h['cf-mitigated']) return true;
    const titre = await page.title().catch(() => '');
    if (MARQUEURS_DEFI.test(titre)) return true;
  } catch (e) { /* ignore */ }
  return false;
}

/**
 * Laisse le défi « managé » de Cloudflare se résoudre DANS LE VRAI NAVIGATEUR : le navigateur exécute
 * lui-même le JavaScript de Cloudflare (les POST /cdn-cgi/challenge-platform/ sont autorisés par la liste
 * blanche), Cloudflare pose alors la clearance et recharge la vraie page. On se contente d'ATTENDRE que ce
 * soit terminé — AUCUN outil furtif, aucun solveur, aucune falsification. Renvoie true si la page n'est plus
 * un défi avant la fin du délai.
 */
async function attendreDefiCloudflare(page, timeout = Number(process.env.DEFI_TIMEOUT_MS) || 30000) {
  const fin = Date.now() + timeout;
  while (Date.now() < fin) {
    const titre = await page.title().catch(() => '');
    if (!MARQUEURS_DEFI.test(titre)) return true;
    await page.waitForTimeout(2000);
  }
  const titre = await page.title().catch(() => '');
  return !MARQUEURS_DEFI.test(titre);
}

function sourceSession(env = process.env) {
  if (env.SESSION_2424_RESEAU === '1') return { mode: 'reseau' };
  if (env.SESSION_2424 && env.SESSION_2424.trim().length >= 20) return { mode: 'variable', valeur: env.SESSION_2424.trim() };
  return { mode: 'absente' };
}

/** La réponse de /api/auth/session décrit-elle un compte connecté ? */
function sessionValide(json) {
  return !!(json && typeof json === 'object' && json.user && typeof json.user === 'object');
}

/** La page affichée est-elle la page de connexion (session expirée) ? */
function estPageConnexion(url) {
  try {
    return /^\/(login|signin|connexion)(\/|$)/i.test(new URL(url).pathname) || /\/api\/auth\/signin/i.test(url);
  } catch (e) {
    return false;
  }
}

/**
 * Ouvre un navigateur dont CHAQUE requête passe par la liste blanche de filtre.js :
 *  - lectureSeule=true (par défaut) : aucune écriture (POST/PUT/PATCH/DELETE) sauf le contrôle technique Cloudflare ;
 *  - toujours : seules les pages autorisées + `chemins` (pages explicitement demandées) sont chargées ;
 *    Paramètres, Paiements, Documents, Comptes, Parrainage, Déconnexion, autres campagnes et préchargements Next.js
 *    sont bloqués. Un POST « Cloudflare » hors liste exacte → bloqué ET arrêt (s.arret, voir verifierArret).
 * Journal : méthode, domaine, chemin, motif (et statut pour Cloudflare) — jamais d'en-tête, de cookie ni de contenu.
 */
async function ouvrir({ lectureSeule = true, chemins = [], journal = () => {}, env = process.env, chromium } = {}) {
  const src = sourceSession(env);
  if (src.mode === 'absente') throw new SessionExpiree();
  chromium = chromium || require('playwright').chromium;
  const base = base2424(env);
  const navigateur = await chromium.launch();
  const contexte = await navigateur.newContext({ viewport: { width: 1280, height: 900 }, locale: 'fr-FR',
    serviceWorkers: 'block' }); // un service worker échapperait au filtre
  if (src.mode === 'variable') {
    await contexte.addCookies([{ name: NOM_COOKIE, value: src.valeur, domain: new URL(base).hostname, path: '/',
      secure: true, httpOnly: true, sameSite: 'Lax' }]); // « __Secure- » exige secure (localhost accepté pour les tests)
  }
  const s = { navigateur, contexte, base, lectureSeule, mode: src.mode, chemins: new Set(chemins),
    bloquees: [], autorisees: 0, cloudflare: [], arret: null, ecritures_tentees: 0 };
  const suivies = new WeakSet();
  await contexte.route('**/*', (route) => {
    const req = route.request();
    const d = decider({ methode: req.method(), url: req.url(), type: req.resourceType(), entetes: req.headers() },
      { base, chemins: s.chemins, lectureSeule });
    const { hote, chemin } = cheminJournal(req.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(req.method()) && d.motif !== 'cloudflare_controle') s.ecritures_tentees++;
    if (d.ok) {
      s.autorisees++;
      if (d.journaliser) suivies.add(req);
      return route.continue();
    }
    s.bloquees.push({ methode: req.method(), hote, chemin, motif: d.motif });
    journal('requete_bloquee', { methode: req.method(), hote, chemin, motif: d.motif });
    if (d.arret && !s.arret) s.arret = { methode: req.method(), hote, chemin, motif: d.motif };
    return route.abort('blockedbyclient');
  });
  const noter = (req, statut) => {
    if (!suivies.has(req)) return;
    suivies.delete(req);
    const { hote, chemin } = cheminJournal(req.url());
    const ligne = { methode: req.method(), hote, chemin, statut };
    s.cloudflare.push(ligne);
    journal('requete_ecriture_autorisee', ligne);
  };
  contexte.on('response', (rep) => noter(rep.request(), rep.status()));
  contexte.on('requestfailed', (req) => noter(req, null));
  s.page = await contexte.newPage();
  return s;
}

/** Arrête le lancement si le filtre a vu une requête interdite qui exige l'arrêt (Cloudflare hors liste). */
function verifierArret(s) {
  if (s && s.arret) {
    throw new Erreur2424('REQUETE_INTERDITE', `Requête ${s.arret.methode} vers ${s.arret.hote}${s.arret.chemin} hors de la `
      + 'liste Cloudflare autorisée : bloquée, lancement arrêté (aucune donnée enregistrée).');
  }
}

/** Ajoute une page explicitement demandée à la liste blanche (ex. « /clipper/offres/<id> »). */
function autoriserChemin(s, chemin) {
  s.chemins.add(chemin);
}

/**
 * Vérifie UNE fois l'état de l'accès. Distingue quatre cas, sans jamais contourner Cloudflare :
 *  - BLOQUE_CLOUDFLARE : un défi est présenté et le vrai navigateur n'arrive pas à le terminer ;
 *  - SESSION_EXPIREE   : le site répond mais renvoie vers la connexion / aucun compte ;
 *  - RESEAU            : site injoignable ;
 *  - (ok)              : session valide → true.
 * Un défi « managé » ne se résout pas sur l'API JSON (pas d'interstitiel) : on passe donc d'abord par une
 * PAGE HTML pour laisser Cloudflare poser la clearance dans le contexte, puis on lit l'API de session.
 */
async function verifierSession(s) {
  const lireApi = async () => {
    const rep = await s.page.goto(`${s.base}/api/auth/session`, { waitUntil: 'load', timeout: 30000 });
    const texte = rep ? await rep.text().catch(() => '') : '';
    return { rep, texte };
  };
  let rep;
  let texte;
  try {
    ({ rep, texte } = await lireApi());
  } catch (e) {
    throw new Erreur2424('RESEAU', '2424media injoignable (aucun nouvel essai).');
  }
  // Défi Cloudflare ? SEULEMENT dans ce cas on passe par une PAGE HTML pour laisser le vrai navigateur le
  // terminer (son JS pose la clearance), puis on relit l'API. Sans défi, le comportement ne change pas.
  if ((rep && rep.status() === 403) || MARQUEURS_DEFI.test(texte)) {
    try {
      const repPage = await s.page.goto(`${s.base}/clipper/campaigns`, { waitUntil: 'domcontentloaded', timeout: 45000 });
      if (await estDefiCloudflare(s.page, repPage) && !(await attendreDefiCloudflare(s.page))) {
        throw new Erreur2424('BLOQUE_CLOUDFLARE', 'Cloudflare a présenté un défi que le vrai navigateur n\'a pas pu '
          + 'terminer (aucun contournement tenté).');
      }
      verifierArret(s);
      if (estPageConnexion(s.page.url())) throw new SessionExpiree();
      ({ rep, texte } = await lireApi());
    } catch (e) {
      if (e instanceof Erreur2424) throw e;
      throw new Erreur2424('RESEAU', '2424media injoignable (aucun nouvel essai).');
    }
    if ((rep && rep.status() === 403) || MARQUEURS_DEFI.test(texte)) {
      throw new Erreur2424('BLOQUE_CLOUDFLARE', 'Cloudflare bloque l\'API de session (aucun contournement tenté).');
    }
  }
  if (estPageConnexion(s.page.url())) throw new SessionExpiree();
  let json = null;
  try { json = JSON.parse(texte); } catch (e) { json = null; }
  if (!sessionValide(json)) throw new SessionExpiree();
  return true;
}

/** Va sur une page du site ; renvoi vers la connexion → SessionExpiree. */
async function allerA(s, chemin) {
  const url = chemin.startsWith('http') ? chemin : `${s.base}${chemin}`;
  if (new URL(url).origin !== new URL(s.base).origin) throw new Erreur2424('HORS_SITE', 'Adresse hors de 2424media refusée.');
  const p = new URL(url).pathname;
  if (!cheminAutorise(p, s.chemins)) {
    throw new Erreur2424('HORS_LISTE', `Page non autorisée par la liste blanche : ${p}`);
  }
  let rep;
  try {
    rep = await s.page.goto(url, { waitUntil: 'networkidle', timeout: 45000 });
    if (await estDefiCloudflare(s.page, rep)) {
      if (!(await attendreDefiCloudflare(s.page))) {
        throw new Erreur2424('BLOQUE_CLOUDFLARE', 'Cloudflare a présenté un défi que le vrai navigateur n\'a pas pu '
          + 'terminer (aucun contournement tenté).');
      }
      rep = await s.page.goto(url, { waitUntil: 'networkidle', timeout: 45000 }).catch(() => rep); // vraie page après clearance
    }
  } catch (e) {
    if (e instanceof Erreur2424) throw e;
    throw new Erreur2424('RESEAU', `Page 2424media injoignable : ${new URL(url).pathname} (aucun nouvel essai).`);
  }
  verifierArret(s);
  if (estPageConnexion(s.page.url())) throw new SessionExpiree();
  if (rep && rep.status() === 404) throw new Erreur2424('INCONNUE', `Page inconnue sur 2424media : ${new URL(url).pathname}`);
  if (rep && rep.status() >= 500) throw new Erreur2424('RESEAU', `2424media a répondu ${rep.status()} (aucun nouvel essai).`);
  return rep;
}

async function fermer(s) {
  if (s && s.navigateur) await s.navigateur.close().catch(() => {});
}

module.exports = { NOM_COOKIE, MARQUEURS_DEFI, sourceSession, sessionValide, estPageConnexion, estDefiCloudflare,
  attendreDefiCloudflare, ouvrir, verifierSession, verifierArret, autoriserChemin, allerA, fermer };
