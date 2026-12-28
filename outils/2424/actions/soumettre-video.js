#!/usr/bin/env node
// ACTION VERROUILLÉE — soumettre le lien TikTok d'une vidéo publiée à une campagne rejointe.
// Usage : node outils/2424/actions/soumettre-video.js <identifiant campagne> <lien TikTok> --confirmer <lien TikTok>
//
// Agit pour de vrai SEULEMENT si TOUT est vrai :
//   1. config/reglages.json → auto_2424.actif = true et auto_2424.dry_run = false
//   2. variable DRY_RUN=false
//   3. la campagne est rejointe et campagnes.json → autorisation_soumission = { par: "proprietaire", le: "<date>" }
//   4. le lien est un lien de vidéo TikTok, pas encore soumis (publications_2424.json)
//   5. --confirmer répète exactement le même lien
'use strict';

const C = require('../commun');
const A = require('../authentification');
const N = require('../navigation');
const { vide } = require('../donnees');
const { executer } = require('../lancer');

const RE_TIKTOK = /^https:\/\/www\.tiktok\.com\/@[A-Za-z0-9._]{2,24}\/video\/\d{15,22}$/;
const STATUTS_REJOINTS = new Set(['REJOINTE', 'CONTENUS_DISPONIBLES', 'MONTAGE_EN_COURS', 'EN_ATTENTE_VALIDATION',
  'APPROUVEE', 'PROGRAMMEE', 'PUBLIEE', 'SOUMISE', 'SUIVIE']);

function verifierAutorisation(fiche, pubs, id, lien, confirmer) {
  if (!fiche) throw new C.ActionBloquee(`campagne ${id} absente de campagnes.json`);
  if (!STATUTS_REJOINTS.has(fiche.statut)) throw new C.ActionBloquee(`campagne au statut ${fiche.statut} (pas rejointe)`);
  const a = fiche.autorisation_soumission;
  if (!a || a.par !== 'proprietaire' || !a.le) throw new C.ActionBloquee('aucune autorisation écrite de soumission');
  if (!RE_TIKTOK.test(String(lien || ''))) throw new C.ActionBloquee('lien TikTok invalide');
  if (pubs.publications[lien]) throw new C.ActionBloquee('vidéo déjà soumise');
  if (confirmer !== lien) throw new C.ActionBloquee('--confirmer doit répéter exactement le lien');
}

async function soumettre(id, lien, { opts, journal, simulation, env, chromium }) {
  const fichier = C.lireJSON(C.FICHIERS.campagnes(), vide.campagnes());
  const pubs = C.lireJSON(C.FICHIERS.publications(), vide.publications());
  verifierAutorisation(fichier.campagnes[id], pubs, id, lien, opts.confirmer);
  if (simulation) {
    journal('simulation_soumission', { campagne: id, lien, aurait_fait: 'onglet « Soumettre », coller le lien, « Soumettre la vidéo »' });
    return { simulation: true, campagne: id, lien };
  }
  const s = await A.ouvrir({ lectureSeule: false, journal, env, chromium, chemins: [`/clipper/campaigns/${id}/*`] });
  try {
    await A.verifierSession(s);
    await A.allerA(s, `/clipper/campaigns/${id}`);
    await N.cliquerOnglet(s.page, 'Soumettre');
    const champ = s.page.getByPlaceholder(/tiktok\.com/i);
    await champ.first().waitFor({ state: 'visible', timeout: 10000 }).catch(() => {});
    if (/Soumissions suspendues/i.test(await N.texte(s.page))) throw new C.ActionBloquee('soumissions suspendues par 2424media (budget épuisé)');
    if (!(await champ.count())) throw new C.PageChangee('champ du lien TikTok introuvable');
    const bouton = s.page.getByRole('button', { name: /Soumettre la vid[ée]o/i });
    if (!(await bouton.count())) throw new C.PageChangee('bouton « Soumettre la vidéo » introuvable');
    await champ.first().fill(lien);
    await bouton.first().click();
    await s.page.waitForTimeout(4000);
    await s.page.waitForLoadState('networkidle').catch(() => {});
    const page = await N.texte(s.page);
    const deja = /D[ée]j[àa] soumise/i.test(page);
    // 28/12 : jamais « soumise » sans preuve : la vidéo doit apparaître dans « Mes vidéos ». Aucun 2e envoi.
    await A.allerA(s, `/clipper/campaigns/${id}`);
    await N.cliquerOnglet(s.page, 'Mes vidéos');
    const numero = lien.split('/').pop();
    const visible = await s.page.locator(`a[href*="${numero}"]`).first().waitFor({ state: 'attached', timeout: 10000 }).then(() => true, () => false);
    if (!visible && !deja) {
      const message = page.split('\n').map((l) => l.trim()).filter((l) => /erreur|impossible|refus|invalide|introuvable|connect|envoy|soumise/i.test(l)).slice(0, 4).join(' / ');
      throw new C.PageChangee(`soumission non confirmée dans « Mes vidéos » : à vérifier avant tout nouvel envoi (${message.slice(0, 160)})`);
    }
    pubs.publications[lien] = { lien, campagne: id, code: null, compte: null, statut: 'SOUMISE', statut_site: deja ? 'deja_soumise' : 'soumise',
      soumise_le: new Date().toISOString().slice(0, 10), derniere_verification: new Date().toISOString(), historique: [] };
    pubs.maj = new Date().toISOString();
    C.ecrireJSON(C.FICHIERS.publications(), pubs);
    journal('soumission_faite', { campagne: id, lien, deja_soumise: deja });
    return { simulation: false, campagne: id, lien, deja_soumise: deja };
  } finally {
    await A.fermer(s);
  }
}

async function principal({ argv, env, sortie, chromium, sortir } = {}) {
  return executer('soumettre-video', (ctx) => soumettre(ctx.opts._[0], ctx.opts._[1], { ...ctx, chromium }), { argv, env, sortie, sortir });
}

if (require.main === module) principal();
module.exports = { RE_TIKTOK, verifierAutorisation, soumettre, principal };
