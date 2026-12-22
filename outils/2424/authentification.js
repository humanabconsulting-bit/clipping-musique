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

const NOM_COOKIE = '__Secure-next-auth.session-token';
const METHODES_LECTURE = new Set(['GET', 'HEAD', 'OPTIONS']);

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
 * Ouvre un navigateur. lectureSeule=true (par défaut) : toute requête qui pourrait MODIFIER quelque chose
 * (POST, PUT, PATCH, DELETE — c'est ce qu'envoient « Participer » et « Soumettre ») est bloquée et notée.
 */
async function ouvrir({ lectureSeule = true, journal = () => {}, env = process.env, chromium } = {}) {
  const src = sourceSession(env);
  if (src.mode === 'absente') throw new SessionExpiree();
  chromium = chromium || require('playwright').chromium;
  const base = base2424(env);
  const navigateur = await chromium.launch();
  const contexte = await navigateur.newContext({ viewport: { width: 1280, height: 900 }, locale: 'fr-FR' });
  if (src.mode === 'variable') {
    await contexte.addCookies([{ name: NOM_COOKIE, value: src.valeur, domain: new URL(base).hostname, path: '/',
      secure: true, httpOnly: true, sameSite: 'Lax' }]); // « __Secure- » exige secure (localhost accepté pour les tests)
  }
  const bloquees = [];
  if (lectureSeule) {
    await contexte.route('**/*', (route) => {
      const req = route.request();
      if (METHODES_LECTURE.has(req.method())) return route.continue();
      const chemin = (() => { try { return new URL(req.url()).pathname; } catch (e) { return '?'; } })();
      bloquees.push({ methode: req.method(), chemin });
      journal('requete_bloquee_lecture_seule', { methode: req.method(), chemin });
      return route.abort('blockedbyclient');
    });
  }
  const page = await contexte.newPage();
  return { navigateur, contexte, page, base, bloquees, lectureSeule, mode: src.mode };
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
  let rep;
  try {
    rep = await s.page.goto(url, { waitUntil: 'networkidle', timeout: 45000 });
  } catch (e) {
    throw new Erreur2424('RESEAU', `Page 2424media injoignable : ${new URL(url).pathname} (aucun nouvel essai).`);
  }
  if (estPageConnexion(s.page.url())) throw new SessionExpiree();
  if (rep && rep.status() === 404) throw new Erreur2424('INCONNUE', `Page inconnue sur 2424media : ${new URL(url).pathname}`);
  if (rep && rep.status() >= 500) throw new Erreur2424('RESEAU', `2424media a répondu ${rep.status()} (aucun nouvel essai).`);
  return rep;
}

async function fermer(s) {
  if (s && s.navigateur) await s.navigateur.close().catch(() => {});
}

module.exports = { NOM_COOKIE, sourceSession, sessionValide, estPageConnexion, ouvrir, verifierSession, allerA, fermer };
