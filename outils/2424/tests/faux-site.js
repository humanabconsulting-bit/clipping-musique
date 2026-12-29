// Faux 2424media local pour les tests (127.0.0.1, port au hasard). Aucune connexion à Internet.
// Note chaque requête reçue pour vérifier qu'AUCUNE écriture (POST…) n'arrive quand elle est interdite.
'use strict';

const http = require('http');
const fs = require('fs');
const path = require('path');
const os = require('os');

const PAGES = path.join(__dirname, 'pages');
const FAUSSE_SESSION = 'eyJhbGciOiJkaXIiLCJlbmMiOiJBMjU2R0NNIn0.FAUSSE-SESSION-DE-TEST-0123456789abcdef.zzz';

// `defi` simule un défi « managé » Cloudflare SANS rien contourner côté test :
//   'resoluble' : tant que le cookie cf_clearance=ok est absent, toute page renvoie un interstitiel 403
//                 « Just a moment » dont le script (exécuté par un VRAI navigateur) pose le cookie puis recharge ;
//   'permanent' : interstitiel qui ne se résout jamais (pour tester l'état BLOQUE_CLOUDFLARE).
function demarrer({ session = true, liste = 'liste.html', offre = 'offre.html', rejointe = 'campagne-rejointe.html',
  defi = null } = {}) {
  const requetes = [];
  const serveur = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://x');
    requetes.push({ methode: req.method, chemin: url.pathname });
    const connecte = session && (req.headers.cookie || '').includes(FAUSSE_SESSION);
    const aClearance = (req.headers.cookie || '').includes('cf_clearance=ok');
    const envoyer = (fichier, code = 200) => {
      res.writeHead(code, { 'content-type': 'text/html; charset=utf-8' });
      res.end(fs.readFileSync(path.join(PAGES, fichier)));
    };
    if (req.method !== 'GET' && req.method !== 'HEAD') { res.writeHead(200); return res.end('{}'); }
    if (url.pathname.startsWith('/_next/static/')) {
      res.writeHead(200, { 'content-type': url.pathname.endsWith('.css') ? 'text/css' : 'text/javascript' });
      return res.end(url.pathname.endsWith('.css') ? 'body{margin:0}' : '/* script fictif */');
    }
    // Défi Cloudflare : devant TOUT (pages HTML ET API) tant que la clearance n'est pas posée.
    if (defi && !aClearance && !url.pathname.startsWith('/cdn-cgi/')) {
      res.writeHead(403, { 'content-type': 'text/html; charset=utf-8', 'cf-mitigated': 'challenge' });
      const script = defi === 'resoluble'
        ? '<script>document.cookie="cf_clearance=ok; path=/";location.reload();</script>'
        : '';
      return res.end(`<!doctype html><html><head><title>Just a moment...</title></head>`
        + `<body>checking your browser before accessing${script}</body></html>`);
    }
    if (url.pathname === '/api/auth/session') {
      res.writeHead(200, { 'content-type': 'application/json' });
      return res.end(JSON.stringify(connecte ? { user: { name: 'Compte fictif' }, expires: '2099-01-01' } : {}));
    }
    if (url.pathname === '/login') return envoyer('login.html');
    if (!connecte) { res.writeHead(307, { location: '/login?callbackUrl=x' }); return res.end(); }
    if (url.pathname === '/clipper/campaigns') return envoyer(liste);
    if (url.pathname === '/clipper/offres/fauxoffre00000001') return envoyer(offre);
    if (url.pathname === '/clipper/offres/fauxoffre00000002') return envoyer('offre.html');
    if (url.pathname === '/clipper/campaigns/fauxrejointe00001') return envoyer(rejointe);
    res.writeHead(404, { 'content-type': 'text/html' });
    return res.end('<h1>404</h1>');
  });
  return new Promise((ok) => serveur.listen(0, '127.0.0.1', () => {
    const base = `http://localhost:${serveur.address().port}`;
    ok({ base, requetes, ecritures: () => requetes.filter((r) => r.methode !== 'GET' && r.methode !== 'HEAD'),
      arreter: () => new Promise((f) => { serveur.close(f); serveur.closeAllConnections(); }) });
  }));
}

// Dossiers temporaires créés par les tests : effacés par nettoyer() et, au plus tard, à la fin du processus.
const PREFIXE_TEMP = path.join(os.tmpdir(), 'donnees-2424-');
const crees = new Set();
function nettoyer() {
  for (const dir of crees) {
    if (dir.startsWith(PREFIXE_TEMP) && dir.length > PREFIXE_TEMP.length) fs.rmSync(dir, { recursive: true, force: true });
    crees.delete(dir);
  }
}
process.on('exit', nettoyer);

/** Dossier de données temporaire (copie vide du dépôt privé) + variables d'environnement de test. */
function preparerDonnees({ auto = { actif: true, dry_run: true }, reglagesBruts } = {}) {
  const dir = fs.mkdtempSync(PREFIXE_TEMP);
  crees.add(dir);
  fs.mkdirSync(path.join(dir, 'config'));
  fs.mkdirSync(path.join(dir, 'data'));
  const contenu = reglagesBruts !== undefined ? reglagesBruts : JSON.stringify(auto === null ? {} : { auto_2424: auto });
  fs.writeFileSync(path.join(dir, 'config', 'reglages.json'), contenu);
  return dir;
}

function environnement(dir, base, extra = {}) {
  for (const k of ['DRY_RUN', 'SESSION_2424', 'SESSION_2424_RESEAU', 'BASE_2424']) delete process.env[k];
  Object.assign(process.env, { DONNEES: dir, BASE_2424: base, SESSION_2424: FAUSSE_SESSION }, extra);
  return process.env;
}

const NAVIGATEUR_INTERDIT = { launch: async () => { throw new Error('NAVIGATEUR_LANCE_ALORS_QUE_INTERDIT'); } };

module.exports = { FAUSSE_SESSION, PREFIXE_TEMP, demarrer, preparerDonnees, nettoyer, dossiersCrees: () => [...crees],
  environnement, NAVIGATEUR_INTERDIT };
