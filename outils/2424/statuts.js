// Statuts d'une campagne (et de ses vidéos) et passages autorisés.
// Règle : on ne saute jamais l'étape « EN_ATTENTE_PARTICIPATION » (= accord du propriétaire) avant REJOINTE,
// sauf pour CONSTATER sur le site une participation déjà faite (campagne rejointe à la main avant ces outils).
'use strict';

const STATUTS = [
  'DECOUVERTE', 'ANALYSEE', 'ELIGIBLE', 'EN_ATTENTE_PARTICIPATION', 'REJOINTE', 'CONTENUS_DISPONIBLES',
  'MONTAGE_EN_COURS', 'EN_ATTENTE_VALIDATION', 'APPROUVEE', 'PROGRAMMEE', 'PUBLIEE', 'SOUMISE', 'SUIVIE',
  'TERMINEE', 'IGNOREE', 'ERREUR',
];

const PASSAGES = {
  DECOUVERTE: ['ANALYSEE', 'IGNOREE', 'ERREUR'],
  ANALYSEE: ['ELIGIBLE', 'IGNOREE', 'ERREUR'],
  ELIGIBLE: ['EN_ATTENTE_PARTICIPATION', 'IGNOREE', 'ERREUR'],
  EN_ATTENTE_PARTICIPATION: ['REJOINTE', 'IGNOREE', 'ERREUR'],
  REJOINTE: ['CONTENUS_DISPONIBLES', 'TERMINEE', 'ERREUR'],
  CONTENUS_DISPONIBLES: ['MONTAGE_EN_COURS', 'TERMINEE', 'ERREUR'],
  MONTAGE_EN_COURS: ['EN_ATTENTE_VALIDATION', 'ERREUR'],
  EN_ATTENTE_VALIDATION: ['APPROUVEE', 'MONTAGE_EN_COURS', 'IGNOREE'],
  APPROUVEE: ['PROGRAMMEE', 'ERREUR'],
  PROGRAMMEE: ['PUBLIEE', 'ERREUR'],
  PUBLIEE: ['SOUMISE', 'ERREUR'],
  SOUMISE: ['SUIVIE', 'ERREUR'],
  SUIVIE: ['TERMINEE', 'ERREUR'],
  TERMINEE: [],
  IGNOREE: ['ANALYSEE'],
  ERREUR: ['DECOUVERTE', 'ANALYSEE'],
};

const AVANT_REJOINTE = new Set(['DECOUVERTE', 'ANALYSEE', 'ELIGIBLE', 'EN_ATTENTE_PARTICIPATION', 'IGNOREE', 'ERREUR']);

/**
 * Change le statut d'une fiche (campagne ou vidéo) et garde l'historique.
 * constatSite=true : seulement pour noter un fait vu sur 2424media (campagne déjà rejointe / terminée).
 */
function changerStatut(fiche, nouveau, motif = '', { constatSite = false, maintenant = new Date().toISOString() } = {}) {
  if (!STATUTS.includes(nouveau)) throw new Error(`Statut inconnu : ${nouveau}`);
  const actuel = fiche.statut || 'DECOUVERTE';
  const permis = (PASSAGES[actuel] || []).includes(nouveau)
    || (constatSite && nouveau === 'REJOINTE' && AVANT_REJOINTE.has(actuel))
    || (constatSite && nouveau === 'TERMINEE');
  if (!permis) throw new Error(`Passage interdit : ${actuel} → ${nouveau}`);
  fiche.historique = (fiche.historique || []).concat([{ de: actuel, vers: nouveau, motif, le: maintenant,
    ...(constatSite ? { origine: 'constat_site' } : {}) }]);
  fiche.statut = nouveau;
  return fiche;
}

module.exports = { STATUTS, PASSAGES, changerStatut };
