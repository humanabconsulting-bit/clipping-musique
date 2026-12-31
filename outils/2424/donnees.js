// Modèle des fichiers privés (dépôt clipping-musique-donnees) et fusion sans doublon.
//
//   data/campagnes.json         { version, maj, campagnes: { <id 2424>: fiche } }
//   data/publications_2424.json { version, maj, publications: { <lien TikTok>: fiche } }
//   data/stats_2424.json        { version, maj, releves: [ { le, campagne, lien, vues, likes, commentaires, partages } ] }
//   data/journal_2424.json      { version, entrees: [ { t, evenement, details } ] }   (jamais de secret)
'use strict';

const { changerStatut } = require('./statuts');

const VERSION = 1;
const vide = {
  campagnes: () => ({ version: VERSION, maj: null, campagnes: {} }),
  publications: () => ({ version: VERSION, maj: null, publications: {} }),
  stats: () => ({ version: VERSION, maj: null, releves: [] }),
  journal: () => ({ version: VERSION, entrees: [] }),
};

/** « ARTISTE A FT ARTISTE B - TITRE » → « ARTISTE A FT ARTISTE B » (avant le tiret), sinon le titre entier. */
function artisteDuTitre(titre) {
  const m = String(titre || '').split(/\s[-–—]\s/);
  return (m.length > 1 ? m[0] : titre || '').trim();
}

function nouvelleCampagne(lue, maintenant) {
  return {
    id: lue.id,
    titre: lue.titre,
    artiste_ou_streamer: artisteDuTitre(lue.titre),
    type: 'inconnu',                 // musique | streamer | inconnu (classé plus tard, jamais deviné en silence)
    remuneration: lue.remuneration || null,
    budget_total: lue.budget_total ?? null,
    budget_restant: lue.budget_restant ?? null,
    pourcentage_utilise: lue.pourcentage_utilise ?? null,
    date_fin: lue.date_fin || null,
    date_fin_lue: lue.date_fin_lue || null,
    date_fin_corrigee: lue.date_fin_corrigee || null,
    brief: lue.brief || null,
    brief_complet: lue.brief_complet ?? null,
    mise_en_ligne: lue.mise_en_ligne || null,
    seuil_par_video: lue.seuil_par_video || null,
    plafond_par_video: lue.plafond_par_video || null,
    plateformes: lue.plateformes || [],
    ressources: lue.ressources || [],
    comptes_compatibles: [],
    statut: 'DECOUVERTE',
    statut_site: lue.statut_site || 'inconnu',
    score: null,
    motifs_score: [],
    autorisation_participation: null, // { par: 'proprietaire', le } — écrit seulement après ton accord
    decouverte_le: maintenant,
    derniere_verification: maintenant,
    historique: [],
  };
}

const CHAMPS_SITE = ['titre', 'remuneration', 'budget_total', 'budget_restant', 'pourcentage_utilise', 'date_fin',
  'date_fin_lue', 'date_fin_corrigee',
  'brief', 'brief_complet', 'plateformes', 'ressources', 'mise_en_ligne', 'seuil_par_video', 'plafond_par_video',
  'statut_site'];

/**
 * Fusionne des campagnes lues sur le site dans le fichier : nouvelle → DECOUVERTE ; déjà connue → mise à jour
 * des champs du site seulement (statut, score, autorisation et décisions gardés). Jamais de doublon.
 */
function fusionnerCampagnes(fichier, lues, maintenant = new Date().toISOString()) {
  const f = fichier && fichier.campagnes ? fichier : vide.campagnes();
  const bilan = { ajoutees: [], mises_a_jour: [], constats: [] };
  for (const lue of lues) {
    if (!lue || !lue.id) continue;
    const exist = f.campagnes[lue.id];
    // Carte incomplète (sans titre) : jamais de nouvelle fiche ; seulement le constat « terminée » d'une fiche connue.
    if (lue.incomplete && !exist) { (bilan.ignorees = bilan.ignorees || []).push(lue.id); continue; }
    if (!exist) {
      f.campagnes[lue.id] = nouvelleCampagne(lue, maintenant);
      bilan.ajoutees.push(lue.id);
    } else {
      for (const k of CHAMPS_SITE) {
        if (lue[k] !== undefined && lue[k] !== null && !(Array.isArray(lue[k]) && !lue[k].length && exist[k] && exist[k].length)) {
          exist[k] = lue[k];
        }
      }
      exist.derniere_verification = maintenant;
      bilan.mises_a_jour.push(lue.id);
    }
    const c = f.campagnes[lue.id];
    // Budget restant observé dans le temps (seulement quand il change) : sert à voir venir l'épuisement.
    const relB = c.budget_releves || [];
    if (typeof lue.budget_restant === 'number' && relB.at(-1)?.restant !== lue.budget_restant) {
      c.budget_releves = [...relB, { le: maintenant, restant: lue.budget_restant }].slice(-60);
    }
    if (Number.isFinite(lue.gains) && lue.gains>=0) {
      c.gains=lue.gains; c.gains_lus_le=maintenant;
    }
    // Une invitation déjà observée ne disparaît pas lors de la relecture de la liste.
    if (lue.bibliotheque_proposee === true) c.bibliotheque_proposee = true;
    // Constat d'un fait du site (pas une action) : campagne déjà rejointe ou terminée.
    try {
      if (['rejointe', 'en_cours'].includes(lue.statut_site) && ['DECOUVERTE', 'ANALYSEE', 'ELIGIBLE', 'EN_ATTENTE_PARTICIPATION'].includes(c.statut)) {
        changerStatut(c, 'REJOINTE', 'déjà rejointe sur 2424media', { constatSite: true, maintenant });
        bilan.constats.push(`${lue.id}:REJOINTE`);
      } else if (lue.statut_site === 'terminee' && c.statut !== 'TERMINEE') {
        changerStatut(c, 'TERMINEE', 'terminée sur 2424media', { constatSite: true, maintenant });
        bilan.constats.push(`${lue.id}:TERMINEE`);
      }
    } catch (e) { /* passage impossible : statut gardé tel quel */ }
  }
  f.maj = maintenant;
  return bilan;
}

const numeroVideo = (lien) => (String(lien || '').match(/\/video\/(\d+)/) || [])[1] || null;

/**
 * Enregistre « Mes vidéos » d'une campagne (lecture COMPLÈTE) + un relevé horodaté par vidéo.
 * Identité = numéro de la vidéo (le lien existe avec et sans « www »). Une tentative « à vérifier » retrouvée devient
 * « soumise » ; une vidéo connue qui n'y est plus est signalée, jamais effacée.
 */
function fusionnerPublications(fPubs, fStats, campagneId, pubs, maintenant = new Date().toISOString()) {
  const P = fPubs && fPubs.publications ? fPubs : vide.publications();
  const S = fStats && fStats.releves ? fStats : vide.stats();
  const bilan = { ajoutees: [], mises_a_jour: [], confirmees: [], absentes: [], sans_lien: 0 };
  const cles = new Map(Object.keys(P.publications).map((l) => [numeroVideo(l) || l, l]));
  const derniers = new Map();
  for (const r of S.releves) derniers.set(numeroVideo(r.lien) || r.lien, r);
  const vues = new Set();
  for (const p of pubs) {
    const num = numeroVideo(p.lien) || p.lien;
    if (!num) { bilan.sans_lien++; continue; }
    if (vues.has(num)) continue;
    vues.add(num);
    const cle = cles.get(num) || p.lien;
    const x = P.publications[cle];
    if (!x) {
      P.publications[cle] = { lien: p.lien, campagne: campagneId, code: null, compte: (p.lien.match(/\/(@[^/]+)\//) || [])[1] || null,
        statut: 'SOUMISE', statut_site: p.statut_site, soumise_le: p.soumise_le, confirmee_le: maintenant,
        derniere_verification: maintenant, historique: [] };
      bilan.ajoutees.push(cle);
    } else {
      if (x.statut === 'A_VERIFIER') {
        x.historique = [...(x.historique || []), { le: maintenant, de: x.statut, vers: 'SOUMISE', motif: 'retrouvée dans « Mes vidéos »' }];
        Object.assign(x, { statut: 'SOUMISE', confirmee_le: maintenant });
        bilan.confirmees.push(cle);
      }
      if (/refus|rejet/i.test(p.statut_site || '') && p.statut_site !== x.statut_site) {
        x.historique = [...(x.historique || []), { le: maintenant, de: x.statut_site || null, vers: p.statut_site, motif: 'refusée par 2424media' }];
      }
      Object.assign(x, { statut_site: p.statut_site, derniere_verification: maintenant }, p.soumise_le ? { soumise_le: p.soumise_le } : {});
      delete x.absente_site_le;
      bilan.mises_a_jour.push(cle);
    }
    // Relevé à chaque lecture pendant 8 jours (vues à 24 h, 48 h, 7 j) ; ensuite un par jour suffit si rien ne bouge.
    const r = { le: maintenant, campagne: campagneId, lien: p.lien, vues: p.vues, likes: p.likes,
      commentaires: p.commentaires, partages: p.partages };
    const d = derniers.get(num);
    const pareil = d && ['vues', 'likes', 'commentaires', 'partages'].every((k) => (d[k] ?? null) === (r[k] ?? null));
    const ancienne = Date.parse(maintenant) - Date.parse(p.soumise_le) > 8 * 864e5;
    if (d && (d.le === maintenant || (pareil && ancienne && Date.parse(maintenant) - Date.parse(d.le) < 864e5))) continue;
    S.releves.push(r);
  }
  for (const [num, cle] of cles) {
    const x = P.publications[cle];
    if (x.campagne !== campagneId || x.statut !== 'SOUMISE' || vues.has(num)) continue;
    x.absente_site_le = x.absente_site_le || maintenant;
    bilan.absentes.push(cle);
  }
  P.lectures = { ...(P.lectures || {}), [campagneId]: { le: maintenant, nombre: vues.size } };   // collecte vivante, même sans vue nouvelle
  P.maj = maintenant;
  S.maj = maintenant;
  return bilan;
}

module.exports = { VERSION, vide, artisteDuTitre, nouvelleCampagne, fusionnerCampagnes, fusionnerPublications, numeroVideo };
