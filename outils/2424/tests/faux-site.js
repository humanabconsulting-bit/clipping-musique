// Faux 2424media local pour les tests (127.0.0.1, port au hasard). Aucune connexion à Internet.
// Note chaque requête reçue pour vérifier qu'AUCUNE écriture (POST…) n'arrive quand elle est interdite.
'use strict';

const http = require('http');
const fs = require('fs');
const path = require('path');
const os = require('os');

const PAGES = path.join(__dirname, 'pages');
const FAUSSE_SESSION = 'eyJhbGciOiJkaXIiLCJlbmMiOiJBMjU2R0NNIn0.FAUSSE-SESSION-DE-TEST-0123456789abcdef.zzz';

/** Pages d'une campagne comme sur le vrai site (relevé du 31/12/2026) : une adresse par onglet. */
function pageReelle(onglet, r) {
  const base = '/clipper/campaigns/fauxrejointe00001';
  const d = (...l) => l.map((x) => `<div>${x}</div>`).join('');
  const corps = {
    '': d('Fin de campagne prévue', 'Peut être plus tôt si le budget est atteint', r.fin || '09 janv. 2099', 'Budget de la campagne',
      '940,00 €', `Utilisé à 29 % · reste ${r.reste ?? '672,03'} €`, '1,10 €', 'pour 1 000 vues valides'),
    '/videos': r.tableau ? d(`${r.tableau.length} vidéos soumises`) + `<table>${r.tableau.map((v) => `<tr><td><p>Légende</p><a href="${v.lien}">Voir</a></td>${
      [v.vues, v.likes ?? 1, 0, 0, '44s', v.statut || 'Suivie', v.date || '31 déc. 2026'].map((x) => `<td>${x}</td>`).join('')}</tr>`).join('')}</table>`
      : r.videos.length ? d(`${r.videos.length} vidéos soumises`) + r.videos.map((v) => `<p><a href="${v}">Voir</a></p>`).join('')
      : d("Aucune vidéo pour l'instant"),
    '/submit': r.fermee ? d('Soumissions fermées') : `<div>Lien de la vidéo</div><input id="l" placeholder="https://www.tiktok.com/@pseudo/video/…">
      <button ${r.desactive ? 'disabled' : ''} onclick="fetch('/api/soumettre?lien='+encodeURIComponent(l.value),{method:'POST'}).catch(()=>{})">Soumettre la vidéo</button>`,
    '/earnings': r.gains || '',
  }[onglet];
  return `<!doctype html><html lang="fr"><meta charset="utf-8"><main><h1>${r.titre || 'ARTISTE - SON'}</h1><div>${r.etat || 'En cours'}</div>
    ${[['Aperçu', ''], ['Soumettre', '/submit'], ['Mes vidéos', '/videos'], ['Mes gains', '/earnings']].map(([t, u]) => `<div><a href="${base}${u}">${t}</a></div>`).join('')}
    ${corps}</main></html>`;
}

// `renvois` : { chemin: autre chemin } (le site renvoie ailleurs) ; `codes` : { chemin: code HTTP } ; `pages` : { chemin: fichier }.
function demarrer({ session = true, liste = 'liste.html', offre = 'offre.html', rejointe = 'campagne-rejointe.html', reel = null,
  renvois = {}, codes = {}, pages = {} } = {}) {
  const requetes = [];
  const serveur = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://x');
    requetes.push({ methode: req.method, chemin: url.pathname });
    const connecte = session && (req.headers.cookie || '').includes(FAUSSE_SESSION);
    const envoyer = (fichier, code = 200) => {
      res.writeHead(code, { 'content-type': 'text/html; charset=utf-8' });
      res.end(fs.readFileSync(path.join(PAGES, fichier)));
    };
    if (reel && req.method === 'POST' && url.pathname === '/api/soumettre') {
      if (reel.reponse !== 'perdue') reel.videos.push(url.searchParams.get('lien'));
      if (reel.reponse) {                                     // réseau coupé après le clic, réponse déjà commencée
        res.writeHead(200, { 'content-length': '99' });      // (coupure sans aucune réponse : Chromium rejoue seul la requête)
        res.write('x');
        return setTimeout(() => req.socket.destroy(), 50);
      }
      res.writeHead(200); return res.end('{}');
    }
    if (req.method !== 'GET' && req.method !== 'HEAD') { res.writeHead(200); return res.end('{}'); }
    if (url.pathname.startsWith('/_next/static/')) {
      res.writeHead(200, { 'content-type': url.pathname.endsWith('.css') ? 'text/css' : 'text/javascript' });
      return res.end(url.pathname.endsWith('.css') ? 'body{margin:0}' : '/* script fictif */');
    }
    if (url.pathname === '/api/auth/session') {
      res.writeHead(200, { 'content-type': 'application/json' });
      return res.end(JSON.stringify(connecte ? { user: { name: 'Compte fictif' }, expires: '2099-01-01' } : {}));
    }
    if (url.pathname === '/login') return envoyer('login.html');
    if (!connecte) { res.writeHead(307, { location: '/login?callbackUrl=x' }); return res.end(); }
    const page = reel && url.pathname.match(/^\/clipper\/campaigns\/fauxrejointe00001(\/submit|\/videos|\/earnings)?$/);
    if (page) {
      if (reel.coupe && reel.coupe === page[1]) return req.socket.destroy();
      if (reel.avantPage) reel.avantPage(page[1] || '', reel);
      res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
      return res.end(pageReelle(page[1] || '', reel));
    }
    if (renvois[url.pathname]) { res.writeHead(307, { location: renvois[url.pathname] }); return res.end(); }
    if (codes[url.pathname]) { res.writeHead(codes[url.pathname], { 'content-type': 'text/html' }); return res.end('<h1>erreur</h1>'); }
    if (pages[url.pathname]) return envoyer(pages[url.pathname]);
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
function preparerDonnees({ auto = { actif: true, dry_run: true }, reglagesBruts, chaines } = {}) {
  const dir = fs.mkdtempSync(PREFIXE_TEMP);
  crees.add(dir);
  fs.mkdirSync(path.join(dir, 'config'));
  fs.mkdirSync(path.join(dir, 'data'));
  const contenu = reglagesBruts !== undefined ? reglagesBruts : JSON.stringify(auto === null ? {} : { auto_2424: auto, ...(chaines ? { chaines } : {}) });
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
