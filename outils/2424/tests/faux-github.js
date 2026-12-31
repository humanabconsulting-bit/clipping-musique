// Faux GitHub en mémoire pour les tests : remplace l'appel `gh api` (aucun accès réseau, aucune donnée réelle).
'use strict';
const cp = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

function erreur(code) { const e = new Error(`HTTP ${code}`); e.stderr = `gh: refus (HTTP ${code})`; return e; }

/** `dir` : dossier de données servant de branche main (réglages, décisions). `o` : pannes simulées. */
function brancher(t, dir, o = {}) {
  const f = { fichiers: {}, n: 0, puts: 0, ...o };          // fichiers : { '<branche>:<chemin>': {sha, texte} }
  t.mock.method(cp, 'execFileSync', (cmd, args, opt = {}) => {
    if (cmd !== 'gh' || args[0] !== 'api') throw new Error('commande inattendue');
    const url = args.find((a) => a.startsWith('repos/'));
    if (f.panne) throw erreur(502);
    if (url.endsWith('/git/ref/heads/main')) return JSON.stringify({ object: { sha: 'tete' } });
    if (url.endsWith('/git/refs')) return '{}';
    const [, fichier, branche] = url.match(/contents\/([^?]+)(?:\?ref=(.+))?$/);
    if (!args.includes('PUT')) {
      if (f.avantLecture) f.avantLecture(fichier);
      const x = f.fichiers[`${decodeURIComponent(branche)}:${fichier}`];
      if (x) return JSON.stringify({ sha: x.sha, content: Buffer.from(x.texte).toString('base64') });
      const local = path.join(dir, fichier);
      if (fichier.includes('tentatives') || !fs.existsSync(local)) throw erreur(404);
      return fs.readFileSync(local, 'utf8');
    }
    const b = JSON.parse(opt.input);
    f.puts++;
    if (f.mainInterdit && b.branch === 'main') throw erreur(403);
    if (f.conflits > 0) { f.conflits--; throw erreur(409); }
    const cle = `${b.branch}:${fichier}`;
    if (f.fichiers[cle] ? f.fichiers[cle].sha !== b.sha : b.sha) throw erreur(422);
    f.fichiers[cle] = { sha: `s${++f.n}`, texte: Buffer.from(b.content, 'base64').toString() };
    if (f.apresReservation) f.apresReservation();
    return JSON.stringify({ content: { sha: f.fichiers[cle].sha } });
  });
  f.reservation = () => Object.values(f.fichiers).map((x) => JSON.parse(x.texte).statut);
  return f;
}
module.exports = { brancher };
