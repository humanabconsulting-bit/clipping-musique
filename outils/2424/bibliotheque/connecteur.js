#!/usr/bin/env node
// Connecteur de la BIBLIOTHÈQUE DE CLIPS 2424 (option B, autorisée par le propriétaire le 25/12).
//
// Parcours : page de la campagne REJOINTE → l'action du site qui charge la carte « Bibliothèque de clips »
// (seule exception à la lecture seule : identifiant d'action connu + corps exactement [id de campagne]) →
// adresse du portail + code personnel, gardés EN MÉMOIRE seulement → connexion au portail → inventaire des
// onglets (version « sans » sous-titres d'abord) → téléchargement de quelques fichiers par passage.
//
// Sécurité : le code n'est jamais écrit (fichier, journal, sortie) ; aucun lien de téléchargement n'est
// enregistré (seulement onglet + nom de fichier) ; sur le portail, seules les requêtes GET et la connexion
// POST /connexion sont permises ; si l'action du site change (nouvel identifiant), on s'arrête et on signale.
//
// Usage :
//   node outils/2424/bibliotheque/connecteur.js <id-campagne> [--inventaire] [--telecharger N --dossier D]
//   Sortie (stdout) : un JSON résumé, sans code ni lien. Inventaire → data/bibliotheque_2424.json.
//
// Version « avec » sous-titres (02/01) — seulement si on le demande, rien ne change sans ces options :
//   --inventaire-avec [N]   inventaire vidéo par vidéo de la version « avec » (nom, onglet, légende, empreinte de
//                           l'image d'aperçu), N nouvelles vidéos au plus par onglet et par passage (40 par défaut),
//                           écrit dans `inventaire_avec` ; les mêmes vidéos en version « sans » sont lues aussi pour
//                           repérer les doublons. Seules les images d'aperçu sont lues : aucune vidéo téléchargée.
//   --apercus D             enregistre aussi ces images d'aperçu dans le dossier D (analyse avant téléchargement)
//   --telecharger-avec "Onglet/nom.mp4" --dossier D    télécharge UNE vidéo « avec », celle-là et aucune autre.
//   Le bouton « Tout télécharger » n'est jamais utilisé.
'use strict';

const fs = require('fs');
const path = require('path');
const C = require('../commun');
const A = require('../authentification');

const RE_ID = /^[a-z0-9]{12,40}$/i;
const RE_CODE = /[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}/g;
const ACTIONS = (process.env.ACTIONS_BIBLIOTHEQUE || '40a5cfb0').split(',').map((x) => x.trim()).filter(Boolean);
const masquer = (t) => String(t || '').replace(RE_CODE, '<code>');
const FICHIER = () => path.join(C.dossierDonnees ? C.dossierDonnees() : (process.env.DONNEES || '.'), 'data', 'bibliotheque_2424.json');

/** Lit l'état de la bibliothèque d'une campagne rejointe (adresse + code en mémoire). */
async function lireAcces(id, { env = process.env, chromium } = {}) {
  if (!RE_ID.test(String(id || ''))) throw new C.Erreur2424('INCONNUE', 'Identifiant de campagne invalide.');
  const s = await A.ouvrir({ lectureSeule: true, journal: () => {}, env, chromium, chemins: [`/clipper/campaigns/${id}`] });
  let info = null;
  let refusee = null;
  await s.page.route(`**/clipper/campaigns/${id}`, (route) => {
    const r = route.request();
    if (r.method() !== 'POST') return route.fallback();
    const action = r.headers()['next-action'] || '';
    if (r.postData() === JSON.stringify([id]) && ACTIONS.some((a) => action.startsWith(a))) return route.continue();
    refusee = action.slice(0, 8) || 'inconnue';
    return route.fallback();     // le filtre lecture seule la bloque
  });
  s.page.on('response', async (rep) => {
    if (rep.request().method() !== 'POST' || !rep.url().includes(id)) return;
    const t = await rep.text().catch(() => '');
    const l = t.split('\n').find((x) => x.startsWith('1:'));
    if (l) { try { info = JSON.parse(l.slice(2)); } catch (e) { /* ignoré */ } }
  });
  try {
    await A.verifierSession(s);
    await A.allerA(s, `/clipper/campaigns/${id}`);
    for (let i = 0; i < 40 && !info; i++) await s.page.waitForTimeout(500);
  } finally {
    await A.fermer(s);
  }
  if (!info && refusee) {
    throw new C.Erreur2424('ACTION_CHANGEE', `L'action de la bibliothèque a changé (${refusee}) : vérification nécessaire avant de l'autoriser.`);
  }
  return info;   // null : pas de bibliothèque pour cette campagne
}

/** Connexion au portail (code tapé dans le formulaire officiel, jamais affiché). */
async function ouvrirPortail(info, { chromium } = {}) {
  chromium = chromium || require('playwright').chromium;
  const hote = new URL(info.adresse).host;
  const navigateur = await chromium.launch();
  const contexte = await navigateur.newContext({ acceptDownloads: true });
  await contexte.route('**/*', (r) => {
    const q = r.request();
    const u = new URL(q.url());
    if (u.host !== hote) return r.abort();
    if (q.method() === 'GET' || (q.method() === 'POST' && u.pathname === '/connexion')) return r.continue();
    return r.abort();
  });
  const p = await contexte.newPage();
  await p.goto(info.adresse, { waitUntil: 'networkidle' });
  await p.fill('input[name=code]', info.code);
  await Promise.all([p.waitForLoadState('networkidle'), p.locator('form button').first().click()]);
  if (await p.locator('input[name=code]').count()) {
    await navigateur.close();
    throw new C.Erreur2424('BIBLIOTHEQUE_REFUSEE', 'Connexion à la bibliothèque refusée (code non accepté).');
  }
  return { navigateur, p };
}

async function onglets(p) {
  const noms = await p.$$eval('button', (bs) => bs.map((b) => b.innerText.trim()));
  return noms.map((t) => t.match(/^(.+?)\s*\((\d+)\)$/)).filter(Boolean).map((m) => ({ nom: m[1], total: +m[2] }));
}

async function afficherOnglet(p, nom, version = 'sans', voulus = 40) {
  await p.getByRole('button', { name: new RegExp('^' + nom.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*\\(') }).click();
  await p.waitForTimeout(1200);
  await p.locator(`input[name=v][value=${version}]`).check();
  await p.waitForTimeout(1200);
  for (let i = 0; i < 60; i++) {
    const n = await p.locator('a[href^="/f"]').count();
    if (n >= voulus || !(await p.getByText('Afficher plus').count())) break;
    await p.getByText('Afficher plus').first().click();
    await p.waitForTimeout(600);
  }
  return p.$$eval('a[href^="/f"]', (as) => as.map((a) => {
    const h = decodeURIComponent(a.getAttribute('href'));
    const nom = h.split('/').pop().split('&')[0];
    let carte = a.parentElement;
    while (carte && !(carte.innerText || '').includes(nom)) carte = carte.parentElement;
    const lignes = (carte ? carte.innerText : '').split('\n').map((x) => x.trim()).filter(Boolean);
    const i = lignes.indexOf(nom);
    return { nom, legende: i >= 0 && lignes[i + 1] && !/^T.l.charger$/.test(lignes[i + 1]) ? lignes[i + 1] : '' };
  }));
}

async function telecharger(p, nom, dossier) {
  const lien = p.locator(`a[href*="${encodeURIComponent(nom)}"]`).first();
  const [dl] = await Promise.all([p.waitForEvent('download', { timeout: 180000 }), lien.click()]);
  const err = await dl.failure();
  if (err) throw new Error('téléchargement : ' + err);
  fs.mkdirSync(dossier, { recursive: true });
  const dest = path.join(dossier, nom);
  await dl.saveAs(dest);
  return dest;
}

/** Cartes affichées : nom, légende et adresse de l'image d'aperçu (gardée en mémoire seulement, jamais écrite). */
async function lireApercus(p, noms) {
  return p.evaluate(async ({ noms }) => {
    const res = [];
    for (const a of document.querySelectorAll('a[href^="/f"]')) {
      const nom = decodeURIComponent(a.getAttribute('href')).split('/').pop().split('&')[0];
      if (!noms.includes(nom)) continue;
      let c = a.parentElement;
      while (c && !c.querySelector('video')) c = c.parentElement;
      const v = c && c.querySelector('video');
      const r = { nom, image: null };
      const affiche = v && v.getAttribute('poster');
      if (affiche) {
        try {
          const rep = await fetch(affiche);
          if (rep.ok) {
            const b = new Uint8Array(await rep.arrayBuffer());
            if (b.length <= 2000000) {                       // une image d'aperçu, jamais une vidéo
              let t = '';
              for (let i = 0; i < b.length; i += 8192) t += String.fromCharCode.apply(null, b.subarray(i, i + 8192));
              r.image = btoa(t);
            }
          }
        } catch (e) { /* aperçu illisible : la vidéo reste inventoriée sans empreinte */ }
      }
      res.push(r);
    }
    return res;
  }, { noms });
}

const cleVideo = (onglet, nom) => `${onglet}/${nom}`.toLowerCase();
const sonModifie = (onglet) => /speed|slow|nightcore/i.test(onglet || '');

/**
 * Inventaire vidéo par vidéo d'un onglet dans une version : [{onglet, nom, version, legende, position,
 * apercu_sha256, apercu_octets}]. `connus` : noms déjà inventoriés (on n'en relit pas l'aperçu) ; `nouveaux` :
 * nombre de vidéos nouvelles au plus. `dossierApercus` : où poser les images (facultatif).
 */
async function inventorierOnglet(p, onglet, version, { connus = new Set(), nouveaux = 40, total = 40, seulement = null, dossierApercus = null } = {}) {
  const crypto = require('crypto');
  const cartes = await afficherOnglet(p, onglet, version, Math.min(total, connus.size + nouveaux));
  const aLire = cartes.map((c, i) => ({ ...c, position: i }))
    .filter((c) => (seulement ? seulement.has(c.nom) : !connus.has(c.nom))).slice(0, nouveaux);
  const images = new Map((await lireApercus(p, aLire.map((c) => c.nom))).map((x) => [x.nom, x.image]));
  return aLire.map((c) => {
    const e = { onglet, nom: c.nom, version, legende: masquer(c.legende), position: c.position };
    const b64 = images.get(c.nom);
    if (b64) {
      const octets = Buffer.from(b64, 'base64');
      e.apercu_sha256 = crypto.createHash('sha256').update(octets).digest('hex');
      e.apercu_octets = octets.length;
      if (dossierApercus) {
        fs.mkdirSync(dossierApercus, { recursive: true });
        e.apercu_fichier = `${onglet.replace(/[^\w-]+/g, '_')}__${version}__${c.nom.replace(/[^\w.-]+/g, '_')}.jpg`;
        fs.writeFileSync(path.join(dossierApercus, e.apercu_fichier), octets);
      }
    }
    return e;
  });
}

/**
 * Fusion de l'inventaire « avec » : une entrée par vidéo (onglet + nom), jamais retirée (une lecture partielle
 * n'est pas une disparition) ; ce que le moteur a appris depuis (taille, durée, son, texte, empreinte du fichier,
 * téléchargement) est gardé. Fonction pure.
 */
function fusionnerInventaireAvec(ancien, lus) {
  const par = new Map((ancien || []).map((v) => [cleVideo(v.onglet, v.nom), { ...v }]));
  for (const v of lus || []) {
    if (v.version !== 'avec') continue;
    const k = cleVideo(v.onglet, v.nom);
    const { apercu_fichier: _f, ...propre } = v;
    par.set(k, { ...(par.get(k) || {}), ...propre, version: 'avec', sous_titres: true });
  }
  return [...par.values()];
}

/** Télécharge UNE vidéo désignée (onglet + nom) dans la version voulue. Jamais « Tout télécharger ». */
async function telechargerUne(p, onglet, nom, version, dossier, total = 2000) {
  for (let voulus = 40; ; voulus += 200) {
    const cartes = await afficherOnglet(p, onglet, version, Math.min(voulus, total));
    if (cartes.some((c) => c.nom === nom)) break;
    if (cartes.length >= total || voulus >= total) throw new C.Erreur2424('INCONNUE', 'Vidéo absente de cet onglet de la bibliothèque.');
  }
  const dest = await telecharger(p, nom, path.join(dossier, onglet.replace(/[^\w-]+/g, '_'), version));
  return { onglet, nom, version, fichier: dest, octets: fs.statSync(dest).size };
}

/** Choix des fichiers à récupérer : tour à tour dans chaque onglet, jamais deux fois le même. */
function choisir(listes, deja, n) {
  const out = [];
  // Son modifié (speed up, slowed…) : jamais une base de montage, donc pas téléchargé
  const iters = listes.filter((l) => !/speed|slow|nightcore/i.test(l.onglet)).map((l) => ({ onglet: l.onglet, reste: l.fichiers.filter((f) => !deja.has(`${l.onglet}/${f.nom}`)) }));
  while (out.length < n && iters.some((x) => x.reste.length)) {
    for (const x of iters) {
      if (out.length >= n) break;
      const f = x.reste.shift();
      if (f) out.push({ onglet: x.onglet, ...f });
    }
  }
  return out;
}

async function principal(argv = process.argv.slice(2), { acces = lireAcces, portail = ouvrirPortail } = {}) {
  const id = argv[0];
  const opt = (k) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : null; };
  const n = parseInt(opt('--telecharger') || '0', 10);
  const dossier = opt('--dossier');
  const info = await acces(id);
  const res = { campagne: id, bibliotheque: !!(info && info.disponible && info.code), fichiers_annonces: info ? info.fichiers : 0 };
  if (!res.bibliotheque) { console.log(JSON.stringify(res)); return res; }
  const { navigateur, p } = await portail(info);
  try {
    const tout = C.lireJSON(FICHIER(), { version: 1, campagnes: {} });
    const fiche = tout.campagnes[id] || { telecharges: [] };
    fiche.onglets = await onglets(p);
    const deja = new Set(fiche.telecharges || []);
    const listes = [];
    for (const o of fiche.onglets) {
      listes.push({ onglet: o.nom, fichiers: await afficherOnglet(p, o.nom, 'sans', Math.min(o.total, deja.size + 40)) });
    }
    fiche.inventaire = listes.map((l) => ({ onglet: l.onglet, vus: l.fichiers.length,
      exemples: l.fichiers.slice(0, 3).map((f) => f.nom) }));
    fiche.lu_le = new Date().toISOString();
    fiche.versions = ['sans', 'avec'];
    res.onglets = fiche.onglets;
    res.telecharges = [];
    // Version « avec » : seulement sur demande (options absentes = rien de ce bloc ne s'exécute)
    if (argv.includes('--inventaire-avec')) {
      const nouveaux = Math.max(1, Math.min(200, parseInt(opt('--inventaire-avec') || '40', 10) || 40));
      const connusPar = (o) => new Set((fiche.inventaire_avec || []).filter((v) => v.onglet === o).map((v) => v.nom));
      res.inventaire = [];
      for (const o of fiche.onglets) {
        if (sonModifie(o.nom)) continue;
        try {
          const avec = await inventorierOnglet(p, o.nom, 'avec', { connus: connusPar(o.nom), nouveaux, total: o.total, dossierApercus: opt('--apercus') });
          const noms = new Set(avec.map((v) => v.nom));
          const sans = noms.size ? await inventorierOnglet(p, o.nom, 'sans', { seulement: noms, nouveaux, total: o.total,
            connus: connusPar(o.nom), dossierApercus: opt('--apercus') }) : [];
          res.inventaire.push(...avec, ...sans);
        } catch (e) {
          res.erreur = masquer(e.message).slice(0, 160);
        }
      }
      fiche.inventaire_avec = fusionnerInventaireAvec(fiche.inventaire_avec, res.inventaire);
      fiche.inventaire_avec_lu_le = new Date().toISOString();
      res.inventaire_avec = fiche.inventaire_avec.length;
    }
    const une = opt('--telecharger-avec');
    if (une && dossier) {
      const i = une.indexOf('/');
      const [onglet, nom] = [une.slice(0, i), une.slice(i + 1)];
      const o = fiche.onglets.find((x) => x.nom === onglet);
      if (i < 1 || !nom || nom.includes('/') || !o) {
        res.erreur = 'vidéo « avec » mal désignée (attendu : Onglet/nom.mp4)';
      } else if (sonModifie(onglet)) {
        res.erreur = 'onglet à son modifié : jamais téléchargé';
      } else {
        try {
          const t = await telechargerUne(p, onglet, nom, 'avec', dossier, o.total);
          fiche.telecharges_avec = [...new Set([...(fiche.telecharges_avec || []), `${onglet}/${nom}`])];
          fiche.inventaire_avec = fusionnerInventaireAvec(fiche.inventaire_avec, [{ onglet, nom, version: 'avec' }])
            .map((v) => (v.onglet === onglet && v.nom === nom ? { ...v, telecharge: true, octets: t.octets } : v));
          res.telecharge_avec = t;
        } catch (e) {
          res.erreur = masquer(e.message).slice(0, 160);
        }
      }
    }
    if (n > 0 && dossier) {
      for (const f of choisir(listes, deja, n)) {
        try {
          await afficherOnglet(p, f.onglet, 'sans', 40);
          const dest = await telecharger(p, f.nom, path.join(dossier, f.onglet.replace(/[^\w-]+/g, '_')));
          fiche.telecharges.push(`${f.onglet}/${f.nom}`);
          res.telecharges.push({ onglet: f.onglet, nom: f.nom, legende: masquer(f.legende), fichier: dest });
        } catch (e) {
          res.erreur = masquer(e.message).slice(0, 160);
        }
      }
    }
    tout.campagnes[id] = fiche;
    C.ecrireJSON(FICHIER(), tout);
  } finally {
    await navigateur.close();
  }
  console.log(JSON.stringify(res));
  return res;
}

if (require.main === module) {
  principal().catch((e) => { console.error(`ERREUR ${e.code || e.name} : ${masquer(e.message).slice(0, 200)}`); process.exit(1); });
}
module.exports = { lireAcces, ouvrirPortail, onglets, afficherOnglet, choisir, masquer, principal,
  inventorierOnglet, fusionnerInventaireAvec, telechargerUne, lireApercus, sonModifie };
