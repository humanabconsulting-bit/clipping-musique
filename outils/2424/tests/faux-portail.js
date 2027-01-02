// Faux portail de bibliothèque (tests) : même structure que le vrai — onglets « Nom (N) », choix avec / sans,
// cartes (vidéo + image d'aperçu + nom + légende + lien), « Afficher plus », « Tout télécharger » (piégé).
'use strict';
const http = require('http');

function demarrer({ onglets = { Ambiance: 90, Simples: 3, 'Speed up': 2 }, code = 'AAAA-BBBB-CCCC' } = {}) {
  const journal = { telechargements: [], apercus: 0, tout: 0, posts: [] };
  const nomDe = (o, i) => `${o.toLowerCase().replace(/\W+/g, '')}_${String(i).padStart(3, '0')}.mp4`;
  const page = `<!doctype html><meta charset="utf-8"><title>Campagne fictive</title>
<div id="onglets">${Object.entries(onglets).map(([o, n]) => `<button data-o="${o}">${o} (${n})</button>`).join('')}</div>
<label><input type="radio" name="v" value="avec" checked> Avec sous-titres</label>
<label><input type="radio" name="v" value="sans"> Sans sous-titres</label>
<button id="tout">Tout télécharger (cet onglet)</button>
<div id="cartes"></div><button id="plus">Afficher plus</button>
<script>
const T = ${JSON.stringify(onglets)}; let o = Object.keys(T)[0], n = 40;
const nom = (o, i) => o.toLowerCase().replace(/\\W+/g, '') + '_' + String(i).padStart(3, '0') + '.mp4';
function rendre() {
  const v = document.querySelector('input[name=v]:checked').value, total = T[o], c = document.getElementById('cartes');
  c.innerHTML = '';
  for (let i = 1; i <= Math.min(n, total); i++) {
    const f = nom(o, i), q = encodeURIComponent(o + '/' + v + '/' + f);
    c.insertAdjacentHTML('beforeend', '<div class="carte"><video controls preload="none" playsinline poster="/a?c=' + q + '&x=1" src="/f?c=' + q + '&x=1"></video>'
      + '<div>' + f + '</div><div>' + (o === 'Ambiance' ? 'Titre fictif #exemple #essai' : '') + '</div>'
      + '<a href="/f?c=' + q + '&x=1" download>Télécharger</a><button>Copier la légende</button></div>');
  }
  document.getElementById('plus').style.display = n >= total ? 'none' : '';
}
document.querySelectorAll('#onglets button').forEach((b) => b.onclick = () => { o = b.dataset.o; n = 40; rendre(); });
document.querySelectorAll('input[name=v]').forEach((r) => r.onchange = rendre);
document.getElementById('plus').onclick = () => { n += 40; rendre(); };
document.getElementById('tout').onclick = () => fetch('/tout');
rendre();
</script>`;
  const serveur = http.createServer((req, res) => {
    const u = new URL(req.url, 'http://x');
    if (req.method === 'POST') {
      journal.posts.push(u.pathname);
      let corps = '';
      req.on('data', (d) => { corps += d; });
      req.on('end', () => {
        const ok = u.pathname === '/connexion' && corps.includes(code);
        res.writeHead(200, { 'content-type': 'text/html; charset=utf-8', 'set-cookie': ok ? 's=1' : 's=0' });
        res.end(ok ? page : '<form method="post" action="/connexion"><input name="code"><button>Entrer</button></form>');
      });
      return;
    }
    if (u.pathname === '/tout') { journal.tout += 1; res.writeHead(204); return res.end(); }
    if (u.pathname === '/a' || u.pathname === '/f') {
      const [o, v, f] = decodeURIComponent(u.searchParams.get('c') || '').split('/');
      const i = parseInt((f || '').match(/_(\d+)\.mp4$/)?.[1] || '0', 10);
      if (u.pathname === '/a') {
        journal.apercus += 1;
        // vidéos paires : aperçu identique dans les deux versions ; impaires : l'aperçu « avec » diffère (texte)
        const corps = Buffer.from(`image ${o} ${i} ${i % 2 ? v : 'commune'}`);
        res.writeHead(200, { 'content-type': 'image/jpeg' });
        return res.end(corps);
      }
      journal.telechargements.push(`${o}/${v}/${f}`);
      res.writeHead(200, { 'content-type': 'video/mp4', 'content-disposition': `attachment; filename="${f}"` });
      return res.end(Buffer.alloc(2048, i));
    }
    res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
    res.end('<form method="post" action="/connexion"><input name="code"><button>Entrer</button></form>');
  });
  return new Promise((ok) => serveur.listen(0, '127.0.0.1', () => ok({
    adresse: `http://127.0.0.1:${serveur.address().port}/`, code, journal, nomDe,
    arreter: () => new Promise((f) => serveur.close(f)),
  })));
}
module.exports = { demarrer };
