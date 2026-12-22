// Lecture des pages 2424media → données. Fonctions PURES (texte en entrée, objet en sortie) : testables sans
// navigateur ni connexion. Formats relevés sur le site le 20/12/2026.
// Si la page ne ressemble plus à ce qui est attendu : PageChangee (jamais de donnée inventée).
'use strict';

const { PageChangee } = require('./commun');

const MOIS = { janv: 1, jan: 1, 'févr': 2, fevr: 2, 'fév': 2, mars: 3, avr: 4, mai: 5, juin: 6, juil: 7, 'août': 8,
  aout: 8, sept: 9, oct: 10, nov: 11, 'déc': 12, dec: 12 };

const RE_ID = /\/clipper\/(offres|campaigns)\/([a-z0-9]{12,40})(?:[/?#]|$)/i;

function lignes(texte) {
  return String(texte || '').split('\n').map((l) => l.replace(/\u00a0|\u202f/g, ' ').trim()).filter(Boolean);
}

/** « 1 064,36 € » → 1064.36 ; « 7,6 k » → 7600 ; « 248 » → 248 ; sinon null. */
function nombreFr(t) {
  if (t === undefined || t === null) return null;
  const m = String(t).replace(/\u00a0|\u202f/g, ' ').match(/(-?\d[\d ]*(?:[.,]\d+)?)\s*(k|M)?/i);
  if (!m) return null;
  let n = parseFloat(m[1].replace(/ /g, '').replace(',', '.'));
  if (m[2]) n *= m[2].toLowerCase() === 'k' ? 1000 : 1e6;
  return Math.round(n * 100) / 100;
}

/** « 9 janv. » (année déduite : prochaine occurrence après `reference`) ou « 14 janv. 2027 » → « 2027-01-09 ». */
function dateFr(t, reference = new Date()) {
  const m = String(t || '').toLowerCase().match(/(\d{1,2})\s+([a-zéû]+)\.?\s*(\d{4})?/);
  if (!m || !MOIS[m[2]]) return null;
  const jour = +m[1];
  const mois = MOIS[m[2]];
  let annee = m[3] ? +m[3] : reference.getUTCFullYear();
  if (!m[3]) {
    const candidat = Date.UTC(annee, mois - 1, jour);
    if (candidat < Date.UTC(reference.getUTCFullYear(), reference.getUTCMonth(), reference.getUTCDate()) - 31 * 864e5) annee += 1;
  }
  return `${annee}-${String(mois).padStart(2, '0')}-${String(jour).padStart(2, '0')}`;
}

function idDepuisLien(href) {
  const m = String(href || '').match(RE_ID);
  return m && m[2].toLowerCase() !== 'page' ? { id: m[2], type_lien: m[1].toLowerCase() } : null;
}

function remuneration(texte) {
  const t = String(texte || '').replace(/\u00a0|\u202f/g, ' ');
  let m = t.match(/(\d+(?:[.,]\d+)?)\s*€(?:\s*HT)?\s*(?:\/|\n?\s*pour)\s*1\s?000\s*vues/i);
  if (m) return { type: 'vues', montant: nombreFr(m[1]), pour_vues: 1000 };
  m = t.match(/(\d+(?:[.,]\d+)?)\s*€\s*\/\s*vid[ée]o/i);
  if (m) {
    const seuil = t.match(/d[èe]s\s+(\d[\d ]*)\s*vues/i);
    return { type: 'video', montant: nombreFr(m[1]), seuil_vues: seuil ? nombreFr(seuil[1]) : null };
  }
  return null;
}

const LIBELLES_CARTE = new Set(['★ à la une', '✨ nouveau', 'offre ouverte', 'en cours', 'budget', "jusqu'au", 'jusqu’au',
  '% utilisé', "voir l'offre et participer", 'voir l’offre et participer', 'voir mes gains', 'concours en cours', 'terminée']);

/** Une carte de la page « Mes campagnes » (texte de la carte + lien) → campagne résumée. */
function analyserCarte(texte, href, reference = new Date()) {
  const ident = idDepuisLien(href);
  if (!ident) throw new PageChangee('carte sans lien de campagne reconnaissable');
  const L = lignes(texte);
  const bas = L.map((l) => l.toLowerCase());
  const titre = L.find((l, i) => /[A-Za-zÀ-ÿ]{2}/.test(l) && !LIBELLES_CARTE.has(bas[i]) && !/^(il reste|payé|gagné|lot)/i.test(l)
    && !/€|^\d/.test(l) && l.length >= 3);
  if (!titre) throw new PageChangee('titre de campagne introuvable sur une carte');
  const apres = (libelle) => { const i = bas.indexOf(libelle); return i >= 0 ? L[i + 1] : undefined; };
  const iPct = bas.indexOf('% utilisé');
  let statut_site = ident.type_lien === 'offres' ? 'offre' : 'rejointe';
  if (bas.includes('voir mes gains') || bas.includes('terminée')) statut_site = 'terminee';
  const restant = String(texte).match(/Il reste\s+([\d\s\u202f\u00a0.,]+)\s*€/i);
  return {
    id: ident.id,
    titre,
    statut_site,
    budget_total: nombreFr(apres('budget')),
    budget_restant: restant ? nombreFr(restant[1]) : null,
    pourcentage_utilise: iPct > 0 ? nombreFr(L[iPct - 1]) : null,
    remuneration: remuneration(texte),
    date_fin: dateFr(apres("jusqu'au") || apres('jusqu’au'), reference),
  };
}

/** Page « Mes campagnes » déjà découpée en cartes [{texte, href}] → liste sans doublon. */
function analyserListe(cartes, texteComplet, reference = new Date()) {
  if (!/Mes campagnes/i.test(texteComplet || '')) throw new PageChangee('titre « Mes campagnes » absent');
  const vues = new Map();
  for (const c of cartes || []) {
    if (!idDepuisLien(c.href)) continue;
    const camp = analyserCarte(c.texte, c.href, reference);
    if (!vues.has(camp.id)) vues.set(camp.id, camp);
  }
  const annonce = String(texteComplet).match(/(\d+)\s+nouvelles?\s+offres?/i);
  const offres = [...vues.values()].filter((c) => c.statut_site === 'offre').length;
  if (annonce && +annonce[1] > 0 && offres === 0) throw new PageChangee(`${annonce[1]} offres annoncées mais aucune carte lue`);
  return [...vues.values()];
}

function valeurApres(L, libelle, sauter = 0) {
  const i = L.findIndex((l) => l.toLowerCase() === libelle.toLowerCase());
  return i >= 0 ? L[i + 1 + sauter] : undefined;
}

function brief(L) {
  const i = L.findIndex((l) => /^brief de la campagne$/i.test(l));
  if (i < 0) return null;
  const fin = /^(ressources|vidéos backstage|participer|↓ voir plus|voir plus|mis à jour|lien du clip|statistiques)/i;
  const out = [];
  for (const l of L.slice(i + 1)) {
    if (fin.test(l)) break;
    if (/^à respecter pour que/i.test(l)) continue;
    out.push(l);
  }
  return out.join('\n') || null;
}

/**
 * Page d'une campagne (offre pas encore rejointe OU campagne rejointe) → détail.
 * `titreH1` : titre de la page ; `liensRessources` : [{texte, href}] des ressources (clip, backstage…).
 */
function analyserDetail(texte, { id, titreH1, liensRessources = [], boutons = [], reference = new Date() } = {}) {
  const L = lignes(texte);
  const titre = (titreH1 || '').trim();
  if (!titre) throw new PageChangee('titre de la campagne absent');
  const periode = valeurApres(L, 'Période');
  const finPeriode = periode && periode.match(/au\s+(.+)$/i);
  const budgetLigne = L.find((l) => /^Utilisé à\s/i.test(l)) || '';
  const pct = budgetLigne.match(/Utilisé à\s*([\d,.]+)\s*%/i);
  const reste = budgetLigne.match(/reste\s+([\d\s\u202f\u00a0.,]+)\s*€/i);
  const rem = remuneration(L.join('\n'));
  const budget = nombreFr(valeurApres(L, 'Budget de la campagne'));
  if (!rem && budget === null) throw new PageChangee('ni rémunération ni budget trouvés');
  const finPrevue = valeurApres(L, 'Fin de campagne prévue', 1);
  const rejointe = boutons.some((b) => /^soumettre$/i.test(b)) || L.some((l) => /^Mes vidéos$/i.test(l));
  return {
    id,
    titre,
    statut_site: rejointe ? 'rejointe' : (boutons.some((b) => /^participer$/i.test(b)) ? 'offre' : 'inconnu'),
    remuneration: rem,
    budget_total: budget,
    budget_restant: reste ? nombreFr(reste[1]) : null,
    pourcentage_utilise: pct ? nombreFr(pct[1]) : null,
    date_fin: dateFr(finPeriode ? finPeriode[1] : finPrevue, reference),
    plateformes: (valeurApres(L, 'Plateforme') || '').split(/[,/·]/).map((x) => x.trim()).filter(Boolean),
    mise_en_ligne: valeurApres(L, 'Mise en ligne') || null,
    seuil_par_video: valeurApres(L, 'Seuil par vidéo', 2) || null,
    plafond_par_video: valeurApres(L, 'Plafond par vidéo', 2) || null,
    brief: brief(L),
    ressources: liensRessources.filter((r) => r && r.href && !/2424media\.com/.test(r.href))
      .map((r) => ({ nom: String(r.texte || '').trim() || 'ressource', url: r.href })),
  };
}

/**
 * Onglet « Mes vidéos » d'une campagne rejointe → publications soumises.
 * Format relevé : une ligne « vues ⇥ likes ⇥ comm. ⇥ partages ⇥ durée ⇥ statut ⇥ soumis le », précédée de la légende.
 * `liens` : liens TikTok des lignes, dans l'ordre de la page.
 */
function analyserPublications(texte, liens = [], reference = new Date()) {
  const L = String(texte || '').split('\n').map((l) => l.replace(/\u00a0|\u202f/g, ' '));
  const annonce = String(texte).match(/(\d+)\s+vidéos?\s+soumises?/i);
  if (!annonce && !/Aucune pour l'instant|Aucune vidéo/i.test(texte)) throw new PageChangee('nombre de vidéos soumises absent');
  // 4 nombres (vues, likes, comm., partages) puis durée, statut, date — n'importe où dans la ligne.
  const RE = /(?:^|\t)\s*([\d.,]+\s?[kM]?)\t([\d.,]+\s?[kM]?)\t([\d.,]+\s?[kM]?)\t([\d.,]+\s?[kM]?)\t([^\t]*)\t([^\t]+)\t([^\t]+)/;
  const pubs = [];
  for (let i = 0; i < L.length; i++) {
    const m = L[i].match(RE);
    if (!m) continue;
    let legende = L[i].slice(0, m.index).replace(/\t/g, ' ').trim();
    if (!legende) {
      let j = i - 1;
      while (j >= 0 && (/^\s*voir\s*$/i.test(L[j]) || !L[j].trim())) j--;
      legende = j >= 0 ? L[j].trim() : '';
    }
    pubs.push({
      lien: liens[pubs.length] || null,
      legende: legende.slice(0, 300),
      vues: nombreFr(m[1]), likes: nombreFr(m[2]), commentaires: nombreFr(m[3]), partages: nombreFr(m[4]),
      duree: m[5].trim() || null, statut_site: m[6].trim(), soumise_le: dateFr(m[7], reference),
    });
  }
  const attendu = annonce ? +annonce[1] : 0;
  if (pubs.length !== attendu) throw new PageChangee(`${attendu} vidéo(s) annoncée(s), ${pubs.length} lue(s)`);
  return pubs;
}

module.exports = { lignes, nombreFr, dateFr, idDepuisLien, remuneration, analyserCarte, analyserListe, analyserDetail,
  analyserPublications };
