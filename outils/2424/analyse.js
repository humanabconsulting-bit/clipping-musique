// Lecture des pages 2424media → données. Fonctions PURES (texte en entrée, objet en sortie) : testables sans
// navigateur ni connexion. Formats relevés sur le site le 20/12/2026.
// Si la page ne ressemble plus à ce qui est attendu : PageChangee (jamais de donnée inventée).
'use strict';

const { PageChangee } = require('./commun');

const MOIS = { janv: 1, jan: 1, 'févr': 2, fevr: 2, 'fév': 2, mars: 3, avr: 4, mai: 5, juin: 6, juil: 7, 'août': 8,
  aout: 8, sept: 9, oct: 10, nov: 11, 'déc': 12, dec: 12,
  // noms complets (« jusqu'au 9 janvier ») — 23/12
  janvier: 1, 'février': 2, fevrier: 2, avril: 4, juillet: 7, septembre: 9, octobre: 10, novembre: 11,
  'décembre': 12, decembre: 12 };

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
  m = t.match(/(\d+(?:[.,]\d+)?)\s*€(?:\s*HT)?\s*\/\s*vid[ée]o/i); // « 1,00 € / vidéo » (liste) ou « 1,00 € HT / vidéo » (fiche)
  if (m) {
    const seuil = t.match(/d[èe]s\s+(?:qu['’]elle atteint\s+)?(\d[\d ]*)\s*vues/i);
    return { type: 'video', montant: nombreFr(m[1]), seuil_vues: seuil ? nombreFr(seuil[1]) : null };
  }
  return null;
}

// Libellés des cartes (format relevé le 22/12/2026) : jamais pris pour un titre.
const LIBELLES_CARTE = [/^(✨\s*)?nouveau$/i, /^(★\s*)?à la une$/i, /^offre ouverte$/i, /^en cours$/i, /^termin[ée]e?s?$/i,
  /^budget$/i, /^il reste\b/i, /utilis[ée]$/i, /^jusqu/i, /^voir\b/i, /^gagn[ée]/i, /^pay[ée]/i, /^\d+\s+vid[ée]os?$/i,
  /^lot\b/i, /^concours\b/i, /€/, /^\d/,
  // Badges (22/12 : « 🔥 PRESQUE ÉPUISÉ ») : toute ligne qui commence par un emoji ou un symbole décoratif.
  /^[\p{Extended_Pictographic}★☆✦✧•·]/u, /^presque [ée]puis[ée]e?$/i, /^[ée]puis[ée]e?$/i,
  // Libellés génériques de liens (« gains », « ouvrir »…) : jamais un titre.
  /^(mes |voir )?(gains?|d[ée]tails?|ouvrir|statistiques|campagne)$/i];

/** Statut d'une carte : d'après le lien puis les libellés. offre | en_cours | terminee | inconnu. */
function statutCarte(ident, href, bas) {
  if (ident.type_lien === 'offres') return 'offre';
  if (/\/earnings(?:[/?#]|$)/i.test(href) || bas.some((l) => /^termin[ée]e?s?$/.test(l)) || bas.includes('voir mes gains')) {
    return 'terminee';
  }
  if (bas.includes('en cours')) return 'en_cours';
  return 'inconnu';
}

/**
 * Une carte de la page « Mes campagnes » → campagne résumée. Les valeurs peuvent être sur une seule ligne
 * (« 30 % utilisé », « Jusqu'au 9 janv. ») ou sur deux (« Budget » puis « 1 500 € »). Valeur absente → null.
 * Carte sans titre (ex. campagne terminée repliée) → { incomplete: true, titre: null, motif } : on ne devine rien.
 */
function analyserCarte(texte, href, reference = new Date()) {
  const ident = idDepuisLien(href);
  if (!ident) throw new PageChangee('carte sans lien de campagne reconnaissable');
  const L = lignes(texte);
  const bas = L.map((l) => l.toLowerCase());
  const tout = L.join('\n');
  const titre = L.find((l) => /[A-Za-zÀ-ÿ]{2}/.test(l) && l.length >= 3 && !LIBELLES_CARTE.some((re) => re.test(l))) || null;
  const iBudget = bas.findIndex((l) => /^budget\b/.test(l));
  const budgetLigne = iBudget < 0 ? null : (/\d/.test(L[iBudget]) ? L[iBudget] : L[iBudget + 1]);
  const restant = tout.match(/Il reste\s+([\d\s.,]+)\s*€/i);
  const pct = tout.match(/(\d+(?:[.,]\d+)?)\s*%\s*\n?\s*utilis/i);
  const iFin = bas.findIndex((l) => /^jusqu['’]au\b/.test(l));
  const finLigne = iFin < 0 ? null : (L[iFin].replace(/^jusqu['’]au\s*/i, '') || L[iFin + 1] || '');
  const iGagne = bas.findIndex((l) => /^gagn[ée]/.test(l));
  const gagneLigne = iGagne < 0 ? null : (/\d/.test(L[iGagne]) ? L[iGagne] : L[iGagne + 1]);
  const videos = tout.match(/^(\d+)\s+vid[ée]os?$/im);
  const camp = {
    id: ident.id,
    titre,
    statut_site: statutCarte(ident, href, bas),
    nouveau: bas.some((l) => /^(✨\s*)?nouveau$/.test(l)),
    a_la_une: bas.some((l) => /^(★\s*)?à la une$/.test(l)),
    budget_total: budgetLigne && /€/.test(budgetLigne) ? nombreFr(budgetLigne) : null,
    budget_restant: restant ? nombreFr(restant[1]) : null,
    pourcentage_utilise: pct ? nombreFr(pct[1]) : null,
    remuneration: remuneration(tout),
    date_fin: finLigne ? dateFr(finLigne, reference) : null,
    videos_soumises: videos ? +videos[1] : null,
    gains: gagneLigne && /€/.test(gagneLigne) ? nombreFr(gagneLigne) : null,
  };
  if (!titre) return { ...camp, incomplete: true, motif: L.length ? 'titre introuvable sur la carte' : 'carte sans texte' };
  return camp;
}

/**
 * Page « Mes campagnes » déjà découpée en cartes [{texte, href}] →
 *   { campagnes, offres, en_cours, terminees, erreurs, annonces, avertissements }.
 * Une carte incomplète ou illisible est notée dans `erreurs` et n'arrête PAS l'analyse des autres.
 * Seule une page qui ne ressemble plus du tout à « Mes campagnes » lève PageChangee.
 */
function analyserListe(cartes, texteComplet, reference = new Date()) {
  if (!/Mes campagnes/i.test(texteComplet || '')) throw new PageChangee('titre « Mes campagnes » absent');
  const vues = new Map();
  const erreurs = [];
  for (const c of cartes || []) {
    const ident = idDepuisLien(c && c.href);
    if (!ident) continue;
    let camp;
    try {
      camp = analyserCarte(c.texte, c.href, reference);
    } catch (e) {
      erreurs.push({ id: ident.id, motif: e.message });
      continue;
    }
    const deja = vues.get(camp.id);
    // Même campagne vue deux fois (carte + lien « gains ») : on garde la carte complète, et le statut « terminée ».
    if (!deja || (deja.incomplete && !camp.incomplete)) {
      vues.set(camp.id, deja && deja.statut_site === 'terminee' ? { ...camp, statut_site: 'terminee' } : camp);
    } else if (camp.statut_site === 'terminee') deja.statut_site = 'terminee';
  }
  for (const c of vues.values()) if (c.incomplete) erreurs.push({ id: c.id, statut_site: c.statut_site, motif: c.motif });
  const toutes = [...vues.values()];
  const annonceOffres = String(texteComplet).match(/(\d+)\s+nouvelles?\s+offres?/i);
  const annonceEnCours = String(texteComplet).match(/(\d+)\s+campagnes?\s+en\s+cours/i);
  const annonces = { offres: annonceOffres ? +annonceOffres[1] : null, en_cours: annonceEnCours ? +annonceEnCours[1] : null };
  const offres = toutes.filter((c) => c.statut_site === 'offre');
  const enCours = toutes.filter((c) => c.statut_site === 'en_cours');
  const terminees = toutes.filter((c) => c.statut_site === 'terminee');
  if (!toutes.length && (annonces.offres || annonces.en_cours)) throw new PageChangee('campagnes annoncées mais aucune carte lue');
  const avertissements = [];
  if (annonces.offres !== null && annonces.offres !== offres.length) {
    avertissements.push(`${annonces.offres} offre(s) annoncée(s), ${offres.length} lue(s)`);
  }
  if (annonces.en_cours !== null && annonces.en_cours !== enCours.length) {
    avertissements.push(`${annonces.en_cours} campagne(s) en cours annoncée(s), ${enCours.length} lue(s)`);
  }
  return { campagnes: toutes, offres, en_cours: enCours, terminees, erreurs, annonces, avertissements };
}

function valeurApres(L, libelle, sauter = 0) {
  const i = L.findIndex((l) => l.toLowerCase() === libelle.toLowerCase());
  return i >= 0 ? L[i + 1 + sauter] : undefined;
}

function brief(L) {
  const i = L.findIndex((l) => /^brief de la campagne$/i.test(l));
  if (i < 0) return null;
  const fin = /^(ressources|vidéos backstage|participer|[↓↑]?\s*voir (plus|moins)|mis à jour|lien du clip|statistiques)/i;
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
function analyserDetail(texte, { id, titreH1, liensRessources = [], boutons = [], briefDeveloppe = null,
  reference = new Date() } = {}) {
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
  // 24/12 : une campagne terminée n'affiche plus ni rémunération ni budget (« Aucune rémunération aux vues
  // ouverte pour l'instant ») mais garde son badge « Terminée » : c'est un constat, pas une page changée.
  const terminee = L.some((l) => /^termin[ée]e$/i.test(l)) || L.some((l) => /aucune rémunération aux vues ouverte/i.test(l));
  if (!rem && budget === null && !terminee) throw new PageChangee('ni rémunération ni budget trouvés');
  const finPrevue = valeurApres(L, 'Fin de campagne prévue', 1);
  const rejointe = boutons.some((b) => /^soumettre$/i.test(b)) || L.some((l) => /^Mes vidéos$/i.test(l));
  const resteVoirPlus = boutons.some((b) => /^[↓]?\s*voir plus$/i.test(b));
  const leBrief = brief(L);
  // Brief complet seulement si « Voir plus » a été développé localement, ou s'il n'y a pas de « Voir plus ».
  const briefComplet = !leBrief ? null : (briefDeveloppe === true || (!resteVoirPlus && briefDeveloppe !== false));
  return {
    id,
    titre,
    statut_site: terminee ? 'terminee' : rejointe ? 'en_cours' : (boutons.some((b) => /^participer$/i.test(b)) ? 'offre' : 'inconnu'),
    remuneration: rem,
    budget_total: budget,
    budget_restant: reste ? nombreFr(reste[1]) : null,
    pourcentage_utilise: pct ? nombreFr(pct[1]) : null,
    date_fin: dateFr(finPeriode ? finPeriode[1] : finPrevue, reference),
    plateformes: (valeurApres(L, 'Plateforme') || '').split(/[,/·]/).map((x) => x.trim()).filter(Boolean),
    mise_en_ligne: valeurApres(L, 'Mise en ligne') || null,
    seuil_par_video: valeurApres(L, 'Seuil par vidéo', 2) || null,
    plafond_par_video: valeurApres(L, 'Plafond par vidéo', 2) || null,
    brief: leBrief,
    brief_complet: briefComplet,
    avertissement_brief: briefComplet === false ? 'brief partiel : « Voir plus » non développé' : null,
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

/**
 * Date de fin incohérente (23/12) : une campagne encore OUVERTE (offre ou en cours) ne peut pas être finie
 * depuis des semaines. Si sa date est passée (ex. « 9 janv. 2026 » lu le 22/12/2026, faute de frappe ou année
 * mal déduite), on prend la même date l'année suivante, sans dépasser 13 mois. La valeur lue est gardée
 * (`date_fin_lue`) et la correction est signalée (`date_fin_corrigee`), jamais cachée.
 */
function corrigerDateFin(c, reference = new Date()) {
  if (!c || !c.date_fin || !['offre', 'en_cours'].includes(c.statut_site)) return c;
  const [a, m, j] = c.date_fin.split('-').map(Number);
  const jour = Date.UTC(reference.getUTCFullYear(), reference.getUTCMonth(), reference.getUTCDate());
  if (Date.UTC(a, m - 1, j) >= jour - 864e5) return c;
  for (let plus = 1; plus <= 2; plus++) {
    const t = Date.UTC(a + plus, m - 1, j);
    if (t >= jour - 864e5 && t <= jour + 400 * 864e5) {
      return { ...c, date_fin_lue: c.date_fin, date_fin: `${a + plus}-${String(m).padStart(2, '0')}-${String(j).padStart(2, '0')}`,
        date_fin_corrigee: 'campagne encore ouverte avec une date passée : année suivante retenue' };
    }
  }
  return { ...c, date_fin_corrigee: 'date passée pour une campagne encore ouverte : à vérifier' };
}

const DE_LA_LISTE = ['budget_restant', 'pourcentage_utilise', 'statut_site', 'videos_soumises', 'gains', 'nouveau', 'a_la_une'];
const DU_DETAIL = ['brief', 'brief_complet', 'avertissement_brief', 'plateformes', 'ressources', 'mise_en_ligne',
  'seuil_par_video', 'plafond_par_video'];
const COMMUNS = ['titre', 'remuneration', 'budget_total', 'date_fin'];

/**
 * Fusion d'une carte de la liste et du détail de la MÊME campagne (même identifiant, sinon refus).
 * Liste : reste, % utilisé, statut… ; détail : brief, plateforme, ressources, règles, seuil / plafond.
 * Champ présent des deux côtés : valeur du détail ; s'ils diffèrent, l'écart est noté (jamais caché).
 */
function fusionnerListeDetail(carte, detail, reference = new Date()) {
  if (!carte || !detail || !carte.id || carte.id !== detail.id) {
    throw new PageChangee('fusion refusée : identifiants absents ou différents');
  }
  const out = { id: carte.id };
  const ecarts = [];
  for (const k of DE_LA_LISTE) out[k] = carte[k] ?? (k === 'statut_site' ? detail[k] ?? null : null);
  for (const k of DU_DETAIL) out[k] = detail[k] ?? (k === 'plateformes' || k === 'ressources' ? [] : null);
  for (const k of COMMUNS) {
    const l = carte[k] ?? null;
    const d = detail[k] ?? null;
    out[k] = d ?? l;
    if (l !== null && d !== null && JSON.stringify(l) !== JSON.stringify(d)) ecarts.push({ champ: k, liste: l, detail: d });
  }
  out.ecarts = ecarts;
  return corrigerDateFin(out, reference);
}

module.exports = { fusionnerListeDetail, corrigerDateFin, statutCarte, lignes, nombreFr, dateFr, idDepuisLien, remuneration, analyserCarte, analyserListe, analyserDetail,
  analyserPublications };
