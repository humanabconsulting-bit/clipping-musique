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

/** Vérifie UNE fois que la session est valide. Sinon : SessionExpiree (aucun nouvel essai). */
async function verifierSession(s) {
  let json = null;
  try {
    const rep = await s.page.goto(`${s.base}/api/auth/session`, { waitUntil: 'load' });
    if (estPageConnexion(s.page.url())) throw new SessionExpiree();
    json = rep ? await rep.json().catch(() => null) : null;
  } catch (e) {
    if (e instanceof Erreur2424) throw e;
    throw new Erreur2424('RESEAU', '2424media injoignable (aucun nouvel essai).');
  }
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
  } catch (e) {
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

module.exports = { NOM_COOKIE, sourceSession, sessionValide, estPageConnexion, ouvrir, verifierSession, verifierArret,
  autoriserChemin, allerA, fermer };
