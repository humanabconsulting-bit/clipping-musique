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

/** Enregistre les vidéos lues dans « Mes vidéos » + un relevé de stats. Clé = lien TikTok (pas de doublon). */
function fusionnerPublications(fPubs, fStats, campagneId, pubs, maintenant = new Date().toISOString()) {
  const P = fPubs && fPubs.publications ? fPubs : vide.publications();
  const S = fStats && fStats.releves ? fStats : vide.stats();
  const bilan = { ajoutees: [], mises_a_jour: [], sans_lien: 0 };
  for (const p of pubs) {
    if (!p.lien) { bilan.sans_lien++; continue; }
    const exist = P.publications[p.lien];
    if (!exist) {
      P.publications[p.lien] = { lien: p.lien, campagne: campagneId, code: null, compte: null, statut: 'SOUMISE',
        statut_site: p.statut_site, soumise_le: p.soumise_le, derniere_verification: maintenant, historique: [] };
      bilan.ajoutees.push(p.lien);
    } else {
      exist.statut_site = p.statut_site;
      exist.derniere_verification = maintenant;
      bilan.mises_a_jour.push(p.lien);
    }
    S.releves.push({ le: maintenant, campagne: campagneId, lien: p.lien, vues: p.vues, likes: p.likes,
      commentaires: p.commentaires, partages: p.partages });
  }
  P.maj = maintenant;
  S.maj = maintenant;
  return bilan;
}

module.exports = { VERSION, vide, artisteDuTitre, nouvelleCampagne, fusionnerCampagnes, fusionnerPublications };
