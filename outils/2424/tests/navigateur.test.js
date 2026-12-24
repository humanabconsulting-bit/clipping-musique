// Tests avec un vrai navigateur sur un FAUX 2424media local (127.0.0.1). Aucune connexion à Internet.
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const F = require('./faux-site');
const C = require('../commun');
const lireCampagnes = require('../lecture/lire-campagnes');
const lireCampagne = require('../lecture/lire-campagne');
const lirePublications = require('../lecture/lire-publications');
const participer = require('../actions/participer');
const soumettre = require('../actions/soumettre-video');

const sortie = [];
const capter = (l) => sortie.push(l);
const lancer = (mod, argv, extra = {}) => mod.principal({ argv, env: process.env, sortie: capter, sortir: false, ...extra });
const lire = (dir, nom) => JSON.parse(fs.readFileSync(path.join(dir, 'data', nom), 'utf8'));

test.after(() => F.nettoyer());

async function avecSite(opts, fn) {
  const site = await F.demarrer(opts);
  try { return await fn(site); } finally { await site.arreter(); }
}

test('lecture des campagnes + campagne déjà enregistrée (pas de doublon)', async () => {
  await avecSite({}, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base);
    const r1 = await lancer(lireCampagnes, []);
    assert.ok(r1.ok, JSON.stringify(r1.erreur));
    const R = r1.resultat;
    assert.equal(R.campagnes.length, 8);
    assert.deepEqual([R.offres.length, R.en_cours.length, R.terminees.length], [3, 1, 4]);
    assert.deepEqual(R.erreurs.map((e) => e.id).sort(), ['fauxoffre00000003', 'fauxterminee0001']);
    const f = lire(dir, 'campagnes.json');
    const offre = f.campagnes.fauxoffre00000001;
    assert.equal(offre.titre, 'ARTISTE FICTIF - SON TEST');
    assert.equal(offre.budget_total, 940); assert.equal(offre.budget_restant, 774); assert.equal(offre.pourcentage_utilise, 18);
    assert.deepEqual(offre.remuneration, { type: 'vues', montant: 1.1, pour_vues: 1000 });
    assert.equal(offre.statut, 'DECOUVERTE');
    assert.equal(f.campagnes.fauxoffre00000002.remuneration.type, 'video');
    assert.equal(f.campagnes.fauxrejointe00001.statut, 'REJOINTE');     // constat, pas une action
    assert.equal(f.campagnes.fauxterminee0002.statut, 'TERMINEE');
    assert.equal(f.campagnes.fauxrejointe00001.titre, 'ARTISTE REJOINT - SON SUIVI', 'badge « 🔥 PRESQUE ÉPUISÉ » ignoré');
    assert.equal(f.campagnes.fauxterminee0003.titre, 'ANCIEN FICTIF TROIS - FINI', 'carte repliée : texte de la page');
    assert.equal(f.campagnes.fauxterminee0004.titre, 'ANCIEN FICTIF QUATRE - FINI', 'libellé d\'accessibilité du lien');
    assert.equal(f.campagnes.fauxterminee0003.statut, 'TERMINEE');
    assert.ok(!f.campagnes.fauxoffre00000003 && !f.campagnes.fauxterminee0001, 'carte incomplète : aucune fiche inventée');
    const r2 = await lancer(lireCampagnes, []);
    assert.equal(r2.resultat.bilan.ajoutees.length, 0);
    assert.equal(r2.resultat.bilan.mises_a_jour.length, 6);
    assert.equal(Object.keys(lire(dir, 'campagnes.json').campagnes).length, 6);
    assert.equal(site.ecritures().length, 0, 'aucune écriture envoyée');
  });
});

test('lecture du détail d\'une campagne : le clic « Participer » serait BLOQUÉ en lecture seule', async () => {
  await avecSite({}, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base);
    const r = await lancer(lireCampagne, ['fauxoffre00000001']);
    assert.ok(r.ok, JSON.stringify(r.erreur));
    const c = r.resultat.campagne;
    assert.equal(c.statut_site, 'offre'); assert.equal(c.date_fin, '2027-01-09');
    assert.deepEqual(c.plateformes, ['TikTok']); assert.equal(c.mise_en_ligne, 'Jusqu\'à la clôture');
    assert.deepEqual(c.remuneration, { type: 'vues', montant: 1.1, pour_vues: 1000 }); assert.equal(c.budget_total, 940);
    assert.match(c.brief, /son officiel/);
    assert.equal(c.seuil_par_video, null); assert.equal(c.plafond_par_video, null); // absents → null, rien d'inventé
    assert.deepEqual(c.ressources.map((x) => x.nom), ['TEASER FICTIF', 'CONTENU FICTIF']);
    // Preuve du blocage : même un clic volontaire sur « Participer » dans un navigateur lecture seule n'envoie rien.
    const A = require('../authentification');
    const s = await A.ouvrir({ lectureSeule: true, chemins: ['/clipper/offres/fauxoffre00000001'] });
    try {
      await A.allerA(s, '/clipper/offres/fauxoffre00000001');
      await s.page.locator('#participer').click();
      await s.page.waitForTimeout(500);
      assert.equal(s.bloquees.length, 1);
      assert.equal(s.bloquees[0].methode, 'POST');
    } finally { await A.fermer(s); }
    assert.equal(site.ecritures().length, 0, 'le faux site n\'a reçu aucun POST');
  });
});

test('campagne inconnue → erreur claire, rien d\'enregistré', async () => {
  await avecSite({}, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base);
    const r = await lancer(lireCampagne, ['inconnue0000000000']);
    assert.equal(r.ok, false); assert.equal(r.erreur.code, 'INCONNUE');
    assert.ok(!fs.existsSync(path.join(dir, 'data', 'campagnes.json')));
    const r2 = await lancer(lireCampagne, ['../../etc']);
    assert.equal(r2.erreur.code, 'INCONNUE');
  });
});

test('mes vidéos : lecture malgré la fenêtre « Bibliothèque de clips », sans y répondre', async () => {
  await avecSite({}, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base);
    const r = await lancer(lirePublications, ['fauxrejointe00001']);
    assert.ok(r.ok, JSON.stringify(r.erreur));
    const p = r.resultat.publications;
    assert.equal(p.length, 2);
    assert.equal(p[0].vues, 7600); assert.equal(p[0].likes, 412); assert.equal(p[0].statut_site, 'Suivie');
    assert.equal(p[0].lien, 'https://www.tiktok.com/@compte.fictif/video/7000000000000000001');
    assert.equal(Object.keys(lire(dir, 'publications_2424.json').publications).length, 2);
    assert.equal(lire(dir, 'stats_2424.json').releves.length, 2);
    assert.equal(site.ecritures().length, 0, '« Non merci » jamais envoyé');
  });
});

test('session expirée → message clair, verrou posé, AUCUN nouvel essai', async () => {
  await avecSite({ session: false }, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base);
    const r = await lancer(lireCampagnes, []);
    assert.equal(r.erreur.code, 'SESSION_EXPIREE');
    assert.match(r.erreur.message, /reconnecte-toi/);
    const avant = site.requetes.length;
    const r2 = await lancer(lireCampagnes, []);
    assert.equal(r2.erreur.code, 'ARRET');
    assert.match(r2.erreur.message, /session-renouvelee/);
    assert.equal(site.requetes.length, avant, 'le 2e lancement n\'a même pas contacté le site');
  });
  const dir = F.preparerDonnees(); F.environnement(dir, 'http://127.0.0.1:9', { SESSION_2424: '' });
  const r3 = await lancer(lireCampagnes, [], { chromium: F.NAVIGATEUR_INTERDIT });
  assert.equal(r3.erreur.code, 'SESSION_EXPIREE', 'aucune session fournie → arrêt sans navigateur');
});

test('passage planifié (3 h) : un seul essai malgré le verrou, reprise toute seule, actions toujours bloquées', async () => {
  await avecSite({ session: false }, async (site) => {
    const dir = F.preparerDonnees({ auto: { actif: true, dry_run: false } }); F.environnement(dir, site.base);
    const r = await lancer(lireCampagnes, ['--planifie']);
    assert.equal(r.erreur.code, 'SESSION_EXPIREE');
    const j = () => lire(dir, 'journal_2424.json');
    const premier = j().session_expiree_le; assert.ok(premier);
    const r2 = await lancer(lireCampagnes, ['--planifie']);
    assert.equal(r2.erreur.code, 'SESSION_EXPIREE', '1 essai au passage suivant');
    assert.equal(j().session_expiree_le, premier, 'date du 1er constat gardée (propriétaire déjà prévenu)');
    const p = await lancer(participer, ['fauxoffre00000001', '--planifie']);
    assert.equal(p.erreur.code, 'ARRET', 'une action ne passe jamais outre le verrou');
  });
  await avecSite({}, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base);
    C.poserVerrouSession(path.join(dir, 'data', 'journal_2424.json'));
    const r = await lancer(lireCampagnes, ['--planifie']);
    assert.ok(r.ok, JSON.stringify(r.erreur));
    assert.equal(lire(dir, 'journal_2424.json').session_expiree_le, undefined, 'session renouvelée → verrou levé tout seul');
  });
});

test('structure de page changée → erreur PAGE_CHANGEE, rien d\'inventé', async () => {
  await avecSite({ liste: 'liste-changee.html' }, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base);
    const r = await lancer(lireCampagnes, []);
    assert.equal(r.erreur.code, 'PAGE_CHANGEE');
    assert.ok(!fs.existsSync(path.join(dir, 'data', 'campagnes.json')));
  });
});

test('bouton / onglet manquant → erreur PAGE_CHANGEE (lecture et action réelle locale)', async () => {
  await avecSite({ rejointe: 'campagne-sans-onglet.html', offre: 'offre-sans-bouton.html' }, async (site) => {
    const dir = F.preparerDonnees({ auto: { actif: true, dry_run: false } });
    F.environnement(dir, site.base, { DRY_RUN: 'false' });
    const r = await lancer(lirePublications, ['fauxrejointe00001']);
    assert.equal(r.erreur.code, 'PAGE_CHANGEE'); assert.match(r.erreur.message, /Mes vidéos/);
    C.ecrireJSON(path.join(dir, 'data', 'campagnes.json'), { version: 1, campagnes: { fauxoffre00000001: {
      id: 'fauxoffre00000001', statut: 'EN_ATTENTE_PARTICIPATION', autorisation_participation: { par: 'proprietaire', le: '2026-12-22' } } } });
    const p = await lancer(participer, ['fauxoffre00000001', '--confirmer', 'fauxoffre00000001']);
    assert.equal(p.erreur.code, 'PAGE_CHANGEE'); assert.match(p.erreur.message, /Participer/);
    assert.equal(site.ecritures().length, 0);
  });
});

function campagnesAutorisees(dir) {
  C.ecrireJSON(path.join(dir, 'data', 'campagnes.json'), { version: 1, campagnes: {
    fauxoffre00000001: { id: 'fauxoffre00000001', statut: 'EN_ATTENTE_PARTICIPATION', autorisation_participation: { par: 'proprietaire', le: '2026-12-22' } },
    fauxrejointe00001: { id: 'fauxrejointe00001', statut: 'REJOINTE', autorisation_soumission: { par: 'proprietaire', le: '2026-12-22' } },
  } });
}
const LIEN = 'https://www.tiktok.com/@compte.fictif/video/7000000000000000009';

test('DRY_RUN empêche la participation (même tout autorisé) : aucun navigateur, aucune requête', async () => {
  await avecSite({}, async (site) => {
    for (const [auto, extra, nom] of [
      [{ actif: true, dry_run: true }, {}, 'défaut'],
      [{ actif: true, dry_run: true }, { DRY_RUN: 'false' }, 'variable false mais réglage true'],
      [{ actif: true, dry_run: false }, {}, 'réglage false mais variable absente'],
    ]) {
      const dir = F.preparerDonnees({ auto }); F.environnement(dir, site.base, extra); campagnesAutorisees(dir);
      sortie.length = 0;
      const r = await lancer(participer, ['fauxoffre00000001', '--confirmer', 'fauxoffre00000001'], { chromium: F.NAVIGATEUR_INTERDIT });
      assert.ok(r.ok, `${nom} : ${JSON.stringify(r.erreur)}`);
      assert.equal(r.resultat.simulation, true, nom);
      assert.ok(sortie.some((l) => l.includes('simulation_participation')), nom);
      assert.equal(lire(dir, 'campagnes.json').campagnes.fauxoffre00000001.statut, 'EN_ATTENTE_PARTICIPATION');
    }
    assert.equal(site.requetes.length, 0, 'le faux site n\'a reçu AUCUNE requête');
  });
});

test('participation refusée sans autorisation ou sans confirmation exacte', async () => {
  const dir = F.preparerDonnees({ auto: { actif: true, dry_run: false } });
  F.environnement(dir, 'http://127.0.0.1:9', { DRY_RUN: 'false' });
  campagnesAutorisees(dir);
  const sansConf = await lancer(participer, ['fauxoffre00000001'], { chromium: F.NAVIGATEUR_INTERDIT });
  assert.equal(sansConf.erreur.code, 'ACTION_BLOQUEE');
  const f = lire(dir, 'campagnes.json'); delete f.campagnes.fauxoffre00000001.autorisation_participation;
  C.ecrireJSON(path.join(dir, 'data', 'campagnes.json'), f);
  const sansAuto = await lancer(participer, ['fauxoffre00000001', '--confirmer', 'fauxoffre00000001'], { chromium: F.NAVIGATEUR_INTERDIT });
  assert.equal(sansAuto.erreur.code, 'ACTION_BLOQUEE');
  const inconnue = await lancer(participer, ['inconnue0000000000', '--confirmer', 'inconnue0000000000'], { chromium: F.NAVIGATEUR_INTERDIT });
  assert.equal(inconnue.erreur.code, 'ACTION_BLOQUEE');
});

test('DRY_RUN empêche la soumission ; refus si lien invalide, déjà soumis ou non confirmé', async () => {
  await avecSite({}, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base); campagnesAutorisees(dir);
    sortie.length = 0;
    const r = await lancer(soumettre, ['fauxrejointe00001', LIEN, '--confirmer', LIEN], { chromium: F.NAVIGATEUR_INTERDIT });
    assert.ok(r.ok, JSON.stringify(r.erreur)); assert.equal(r.resultat.simulation, true);
    assert.ok(sortie.some((l) => l.includes('simulation_soumission')));
    assert.ok(!fs.existsSync(path.join(dir, 'data', 'publications_2424.json')));
    const mauvais = await lancer(soumettre, ['fauxrejointe00001', 'https://exemple.invalid/x', '--confirmer', 'https://exemple.invalid/x'],
      { chromium: F.NAVIGATEUR_INTERDIT });
    assert.equal(mauvais.erreur.code, 'ACTION_BLOQUEE');
    C.ecrireJSON(path.join(dir, 'data', 'publications_2424.json'), { version: 1, publications: { [LIEN]: { lien: LIEN } } });
    const deja = await lancer(soumettre, ['fauxrejointe00001', LIEN, '--confirmer', LIEN], { chromium: F.NAVIGATEUR_INTERDIT });
    assert.match(deja.erreur.message, /déjà soumise/);
    assert.equal(site.requetes.length, 0);
  });
});

test('interrupteur actif:false → rien ne démarre (lecture comme action)', async () => {
  const dir = F.preparerDonnees({ auto: { actif: false, dry_run: true } });
  F.environnement(dir, 'http://127.0.0.1:9');
  for (const [mod, argv] of [[lireCampagnes, []], [participer, ['fauxoffre00000001', '--confirmer', 'fauxoffre00000001']]]) {
    const r = await lancer(mod, argv, { chromium: F.NAVIGATEUR_INTERDIT });
    assert.equal(r.erreur.code, 'ARRET');
  }
});

test('aucun secret dans la sortie console ni dans le journal enregistré', async () => {
  await avecSite({}, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base);
    sortie.length = 0;
    await lancer(lireCampagnes, []);
    await lancer(lirePublications, ['fauxrejointe00001']);
    const tout = sortie.join('\n') + fs.readFileSync(path.join(dir, 'data', 'journal_2424.json'), 'utf8')
      + fs.readdirSync(path.join(dir, 'data')).map((f) => fs.readFileSync(path.join(dir, 'data', f), 'utf8')).join('');
    assert.ok(sortie.length > 3);
    assert.ok(!tout.includes(F.FAUSSE_SESSION), 'valeur de session absente');
    assert.ok(!tout.includes('FAUSSE-SESSION-DE-TEST'));
    assert.ok(!/session-token=[^\[]/.test(tout));
  });
});

// ------------------------------ Corrections après le premier test réel (22/12) ------------------------------

test('« Voir plus » purement local : développé, aucune requête, aucun formulaire, brief complet', async () => {
  await avecSite({}, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base);
    const avant = site.requetes.length;
    const r = await lancer(lireCampagne, ['fauxoffre00000001', '--sans-ecrire']);
    assert.ok(r.ok, JSON.stringify(r.erreur));
    assert.equal(r.resultat.voir_plus.developpe, true);
    const c = r.resultat.campagne;
    assert.match(c.brief, /Suite fictive du brief/); assert.equal(c.brief_complet, true); assert.equal(c.avertissement_brief, null);
    assert.equal(site.ecritures().length, 0, 'aucune écriture');
    const pages = site.requetes.slice(avant).map((q) => q.chemin);
    assert.ok(!pages.some((p) => /\/api\/(participer|brief)/.test(p)), 'aucune requête due au clic');
  });
});

test('« Voir plus » ambigu (requête) ou dans un formulaire → pas de clic utile, brief partiel + avertissement', async () => {
  for (const [page, motif] of [['offre-voir-plus-requete.html', /requête/], ['offre-voir-plus-formulaire.html', /formulaire/]]) {
    await avecSite({ offre: page }, async (site) => {
      const dir = F.preparerDonnees(); F.environnement(dir, site.base);
      const r = await lancer(lireCampagne, ['fauxoffre00000001', '--sans-ecrire']);
      assert.ok(r.ok, JSON.stringify(r.erreur));
      assert.equal(r.resultat.voir_plus.developpe, false, page); assert.match(r.resultat.voir_plus.motif, motif);
      const c = r.resultat.campagne;
      assert.equal(c.brief_complet, false); assert.match(c.avertissement_brief, /partiel/);
      assert.equal(site.ecritures().length, 0, `${page} : aucun envoi de formulaire`);
      assert.ok(!site.requetes.some((q) => q.chemin === '/api/brief-suite'), 'la requête de « Voir plus » a été bloquée');
    });
  }
});

test('préchargements et pages sensibles bloqués ; seul le POST Cloudflare passe ; scripts et styles chargés', async () => {
  await avecSite({ liste: 'liste-prechargements.html' }, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base);
    sortie.length = 0;
    const r = await lancer(lireCampagnes, ['--sans-ecrire']);
    assert.ok(r.ok, JSON.stringify(r.erreur));
    const recues = site.requetes.map((q) => `${q.methode} ${q.chemin}`);
    for (const interdit of ['/clipper/settings', '/clipper/payments', '/clipper/documents', '/clipper/accounts',
      '/clipper/parrainage', '/clipper/offres/fauxoffre00000002', '/api/auth/signout', '/api/autre', '/api/x']) {
      assert.ok(!site.requetes.some((q) => q.chemin === interdit), `${interdit} n'a pas atteint le site`);
    }
    assert.ok(recues.includes('GET /_next/static/css/fictif.css') && recues.includes('GET /_next/static/chunks/fictif.js'),
      'scripts et styles indispensables chargés');
    const ecr = site.ecritures().map((q) => `${q.methode} ${q.chemin}`);
    assert.deepEqual(ecr, ['POST /cdn-cgi/challenge-platform/h/b/jsd/oneshot/fictif/0.1/abc'], 'seul le POST Cloudflare');
    const motifs = new Set(r.resultat.bloquees.map((b) => b.motif));
    for (const m of ['prechargement', 'page_non_autorisee', 'ecriture_bloquee', 'methode_interdite']) assert.ok(motifs.has(m), m);
    assert.deepEqual(r.resultat.bloquees.filter((b) => b.methode !== 'GET').map((b) => b.methode).sort(),
      ['DELETE', 'PATCH', 'POST', 'PUT']);
    // Journal Cloudflare : méthode, domaine, chemin raccourci, statut — rien d'autre.
    assert.deepEqual(r.resultat.cloudflare, [{ methode: 'POST', hote: new URL(site.base).host,
      chemin: '/cdn-cgi/challenge-platform/…', statut: 200 }]);
    assert.ok(!sortie.join('\n').includes('oneshot/fictif'), 'chemin Cloudflare complet jamais journalisé');
  });
});

test('POST « Cloudflare » hors de la liste exacte → bloqué et lancement arrêté', async () => {
  await avecSite({ liste: 'liste-cloudflare-hors-liste.html' }, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base);
    const r = await lancer(lireCampagnes, []);
    assert.equal(r.ok, false); assert.equal(r.erreur.code, 'REQUETE_INTERDITE');
    assert.match(r.erreur.message, /cdn-cgi\/rum/);
    assert.equal(site.ecritures().length, 0, 'le POST n\'a pas atteint le site');
    assert.ok(!fs.existsSync(path.join(dir, 'data', 'campagnes.json')), 'rien enregistré');
  });
});

test('liste + détail d\'UNE offre dans le même navigateur, fusion par identifiant, aucune autre offre ouverte', async () => {
  await avecSite({}, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base);
    const r = await lancer(lireCampagnes, ['--detail', 'fauxoffre00000001', '--sans-ecrire']);
    assert.ok(r.ok, JSON.stringify(r.erreur));
    const d = r.resultat.detail;
    assert.equal(d.id, 'fauxoffre00000001');
    assert.equal(d.budget_restant, 774); assert.equal(d.pourcentage_utilise, 18); assert.equal(d.statut_site, 'offre'); // liste
    assert.match(d.brief, /Suite fictive/); assert.deepEqual(d.plateformes, ['TikTok']);                       // détail
    assert.equal(d.ressources.length, 2); assert.deepEqual(d.ecarts, []);
    const pagesOffres = site.requetes.filter((q) => q.chemin.startsWith('/clipper/offres/')).map((q) => q.chemin);
    assert.deepEqual([...new Set(pagesOffres)], ['/clipper/offres/fauxoffre00000001']);
    const r2 = await lancer(lireCampagnes, ['--detail', 'absente00000000000', '--sans-ecrire']);
    assert.equal(r2.erreur.code, 'INCONNUE');
  });
});

test('page hors liste blanche demandée par le code → refus avant toute requête', async () => {
  await avecSite({}, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base);
    const A = require('../authentification');
    const s = await A.ouvrir({ lectureSeule: true });
    try {
      for (const p of ['/clipper/settings', '/clipper/payments', '/clipper/offres/fauxoffre00000002']) {
        await assert.rejects(A.allerA(s, p), (e) => e.code === 'HORS_LISTE');
      }
    } finally { await A.fermer(s); }
    assert.equal(site.requetes.length, 0);
  });
});

test('dossiers temporaires des tests effacés automatiquement', () => {
  const d = F.preparerDonnees();
  assert.ok(fs.existsSync(d) && d.startsWith(F.PREFIXE_TEMP));
  F.nettoyer();
  assert.ok(!fs.existsSync(d));
  assert.equal(F.dossiersCrees().length, 0);
});

test('invitation détectée sans réponse, conservée après relecture de la liste', async () => {
  await avecSite({}, async (site) => {
    const dir = F.preparerDonnees(); F.environnement(dir, site.base);
    const id = 'fauxrejointe00001';
    const r = await lancer(lireCampagne, [id]);
    assert.ok(r.ok, JSON.stringify(r.erreur));
    const f = lire(dir, "campagnes.json");
    assert.equal(f.campagnes[id].bibliotheque_proposee, true);
    assert.ok((await lancer(lireCampagnes, [])).ok);
    assert.equal(lire(dir, "campagnes.json").campagnes[id].bibliotheque_proposee, true);
    assert.equal(site.ecritures().length, 0);
  });
});
