#!/usr/bin/env node
// ACTION VERROUILLÉE — soumettre seul les liens TikTok de la file « à soumettre » (remplie par musique/suivi.py).
// Usage : node outils/2424/actions/soumettre-auto.js [--max N]
//
// ACTIVÉ le 28/12 par le propriétaire (« Règle générale soumission automatique »). Réglage agence.soumission_auto manquant = coupé.
// Coupé → rien n'est soumis, la file est seulement listée dans le journal.
// Pour chaque vidéo de data/decisions.json avec soumission_2424 = "A_SOUMETTRE" :
//   1. le lien a la forme d'un lien de vidéo TikTok, la vidéo n'est pas marquée doublon ;
//   2. ANTI-DOUBLON : lien absent de publications_2424.json, et pas deux fois dans la file ;
//   3. PUBLICATION EFFECTIVE : la vidéo est publique (oEmbed officiel de TikTok, lecture seule) et le compte
//      du lien est bien le nôtre (un compte actif de config/reglages.json → chaines) ;
//   4. la campagne est rejointe sur le site (à la main par le propriétaire, ou seule avec son autorisation) ;
//   5. puis soumettre() exactement comme à la main : mêmes verrous (auto_2424.dry_run = false ET DRY_RUN=false,
//      sinon simple simulation), --confirmer = le lien lui-même.
// Une vidéo en échec n'arrête pas les autres ; session expirée → tout s'arrête. Aucun nouvel essai.
'use strict';

const C = require('../commun');
const { vide } = require('../donnees');
const { executer } = require('../lancer');
const { RE_TIKTOK, soumettre } = require('./soumettre-video');
const STATUTS_REJOINTS = new Set(['REJOINTE', 'CONTENUS_DISPONIBLES', 'MONTAGE_EN_COURS', 'EN_ATTENTE_VALIDATION',
  'APPROUVEE', 'PROGRAMMEE', 'PUBLIEE', 'SOUMISE', 'SUIVIE']);

const path = require('path');
const fichierDecisions = () => path.join(path.dirname(C.FICHIERS.campagnes()), 'decisions.json');

function reglages(complets) {
  const a = (complets && complets.agence) || {};
  const comptes = ((complets && complets.chaines) || []).filter((c) => c.actif).map((c) => String(c.nom || '').replace(/^@/, '').toLowerCase());
  return { actif: a.soumission_auto === true, max: Number(a.soumission_max_par_passage || 10), comptes };
}

const compteDuLien = (lien) => (String(lien).match(/tiktok\.com\/@([^/]+)\//) || [])[1]?.toLowerCase() || '';

/** File à soumettre, triée et dédoublonnée. Retourne [{cid, code, campagne, lien, motifs}] */
function file(decisions, campagnes, pubs, regl) {
  const vus = new Set();
  const out = [];
  for (const [cid, d] of Object.entries(decisions)) {
    if (d.soumission_2424 !== 'A_SOUMETTRE') continue;
    const lien = String(d.lien_tiktok || '').split(/[?#]/)[0].replace(/^https:\/\/tiktok\.com\//, 'https://www.tiktok.com/');  // sans paramètres de suivi
    const motifs = [];
    if (!RE_TIKTOK.test(lien)) motifs.push('lien TikTok invalide');
    if (d.doublon) motifs.push(`doublon (${d.doublon})`);
    if (pubs.publications[lien]) motifs.push('déjà soumis');
    if (vus.has(lien)) motifs.push('même lien deux fois dans la file');
    if (!regl.comptes.includes(compteDuLien(lien))) motifs.push('compte du lien inconnu');
    const camp = campagnes[d.campagne || ''];
    if (!camp) motifs.push('campagne inconnue');
    else if (!STATUTS_REJOINTS.has(camp.statut)) motifs.push(`campagne pas rejointe (${camp.statut})`);
    vus.add(lien);
    out.push({ cid, code: d.code || cid, campagne: d.campagne, lien, motifs });
  }
  return out;
}

/** Vidéo publique ? oEmbed officiel de TikTok (sans session, lecture seule). */
async function publique(lien, fetcher = fetch) {
  try {
    const r = await fetcher(`https://www.tiktok.com/oembed?url=${encodeURIComponent(lien)}`, { signal: AbortSignal.timeout(20000) });
    if (!r.ok) return { ok: false, raison: `oEmbed ${r.status}` };
    const j = await r.json();
    const auteur = String(j.author_unique_id || (String(j.author_url || '').match(/@([^/?]+)/) || [])[1] || '').toLowerCase();
    if (auteur && auteur !== compteDuLien(lien)) return { ok: false, raison: 'auteur différent du lien' };
    return { ok: true };
  } catch (e) {
    return { ok: false, raison: `oEmbed injoignable (${e.name})` };
  }
}

async function soumettreAuto({ opts, journal, simulation, env, chromium, fetcher }) {
  const regl = reglages(C.lireJSON(C.FICHIERS.reglages(), {}));
  const camps = C.lireJSON(C.FICHIERS.campagnes(), vide.campagnes());
  const pubs = C.lireJSON(C.FICHIERS.publications(), vide.publications());
  const decisions = C.lireJSON(fichierDecisions(), {});
  const liste = file(decisions, camps.campagnes, pubs, regl);
  if (!regl.actif) {
    journal('soumission_auto_coupee', { en_file: liste.length, pretes: liste.filter((x) => !x.motifs.length).map((x) => x.code) });
    return { coupee: true, file: liste };
  }
  const faits = [];
  const suspendues = new Set();   // campagne suspendue par 2424media : une seule visite par passage
  let essais = 0;
  for (const x of liste.filter((y) => !y.motifs.length)) {
    if (essais >= Number(opts.max || regl.max)) break;
    if (suspendues.has(x.campagne)) { journal('soumission_reportee', { code: x.code, motif: 'campagne suspendue par 2424media' }); continue; }
    const v = await publique(x.lien, fetcher);
    if (!v.ok) { journal('soumission_reportee', { code: x.code, motif: `pas encore visible : ${v.raison}` }); continue; }
    essais++;
    const c = C.lireJSON(C.FICHIERS.campagnes(), vide.campagnes());
    const fiche = c.campagnes[x.campagne];
    if (!fiche.autorisation_soumission && !simulation) {
      // l'interrupteur soumission_auto vaut accord écrit pour les campagnes que le propriétaire a fait rejoindre
      fiche.autorisation_soumission = { par: 'proprietaire', le: new Date().toISOString().slice(0, 10),
        mode: 'autorisation_predefinie', source: 'agence.soumission_auto' };
      C.ecrireJSON(C.FICHIERS.campagnes(), c);
    }
    try {
      const r = simulation ? (journal('simulation_soumission', { campagne: x.campagne, code: x.code }), { simulation: true, ...x })
        : await soumettre(x.campagne, x.lien, { opts: { ...opts, confirmer: x.lien }, journal, simulation, env, chromium });
      if (!r.simulation) {
        const d = C.lireJSON(fichierDecisions(), {});
        d[x.cid].soumission_2424 = 'SOUMISE';
        d[x.cid].soumise_le = new Date().toISOString();
        C.ecrireJSON(fichierDecisions(), d);
      }
      faits.push(r);
    } catch (e) {
      journal('soumission_echec', { code: x.code, erreur: e.code || e.name, message: String(e.message).slice(0, 200) });
      if (e instanceof C.SessionExpiree) throw e;
      if (/soumissions suspendues/i.test(e.message)) { suspendues.add(x.campagne); essais--; }
    }
  }
  for (const x of liste.filter((y) => y.motifs.length)) journal('soumission_ignoree', { code: x.code, motif: x.motifs.join(', ') });
  journal('soumissions', { en_file: liste.length, faites: faits.filter((f) => !f.simulation).length,
    simulees: faits.filter((f) => f.simulation).length });
  return { coupee: false, faits };
}

async function principal({ argv, env, sortie, chromium, sortir, fetcher } = {}) {
  return executer('soumettre-auto', (ctx) => soumettreAuto({ ...ctx, chromium, fetcher }), { argv, env, sortie, sortir });
}

if (require.main === module) principal();
module.exports = { reglages, file, publique, soumettreAuto, principal };
