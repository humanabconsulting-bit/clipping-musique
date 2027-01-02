// Outils communs de l'intégration 2424media : réglages, interrupteur d'arrêt, DRY_RUN, journal sans secret.
//
// Règle de base : en cas de doute, on reste ARRÊTÉ et en DRY_RUN (simulation).
'use strict';

const fs = require('fs');
const path = require('path');

const BASE_PAR_DEFAUT = 'https://2424media.com';

// ---------------------------------------------------------------------------------------------------------
// Erreurs (chacune a un message clair en français, sans secret)
// ---------------------------------------------------------------------------------------------------------
class Erreur2424 extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}
class ArretDemande extends Erreur2424 {
  constructor(raison) { super('ARRET', `Automatisation 2424media arrêtée : ${raison}`); }
}
class SessionExpiree extends Erreur2424 {
  constructor() {
    super('SESSION_EXPIREE', 'Session 2424media expirée ou absente : reconnecte-toi sur 2424media puis mets à jour ' +
      'le secret de session (voir outils/2424/README.md). Aucun nouvel essai ne sera fait.');
  }
}
class PageChangee extends Erreur2424 {
  constructor(detail) {
    super('PAGE_CHANGEE', `La page 2424media ne ressemble plus à ce qui est attendu (${detail}). ` +
      'Rien n\'a été enregistré : le programme doit être adapté.');
  }
}
class ActionBloquee extends Erreur2424 {
  constructor(raison) { super('ACTION_BLOQUEE', `Action refusée : ${raison}`); }
}

// ---------------------------------------------------------------------------------------------------------
// Chemins (dépôt de données privé dans la variable DONNEES, comme le reste du programme)
// ---------------------------------------------------------------------------------------------------------
function dossierDonnees() {
  return path.resolve(process.env.DONNEES || path.join(__dirname, '..', '..'));
}
const fichier = (nom) => path.join(dossierDonnees(), 'data', nom);
const FICHIERS = {
  reglages: () => path.join(dossierDonnees(), 'config', 'reglages.json'),
  campagnes: () => fichier('campagnes.json'),
  publications: () => fichier('publications_2424.json'),
  stats: () => fichier('stats_2424.json'),
  session: () => fichier('session_2424.json'),
  journal: () => fichier('journal_2424.json'),
};

function lireJSON(chemin, defaut) {
  try {
    return JSON.parse(fs.readFileSync(chemin, 'utf8'));
  } catch (e) {
    return defaut;
  }
}

function ecrireJSON(chemin, donnees) {
  fs.mkdirSync(path.dirname(chemin), { recursive: true });
  const tmp = chemin + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(donnees, null, 2));
  fs.renameSync(tmp, chemin);
}

// ---------------------------------------------------------------------------------------------------------
// Interrupteur d'arrêt + DRY_RUN — le plus sûr par défaut
// ---------------------------------------------------------------------------------------------------------
/** Réglage `auto_2424` du dépôt privé. Manquant, illisible ou mal écrit → arrêté + simulation. */
function reglages2424(cheminReglages = FICHIERS.reglages()) {
  const cfg = lireJSON(cheminReglages, null);
  const a = cfg && typeof cfg === 'object' ? cfg.auto_2424 : null;
  const valide = a && typeof a === 'object' && !Array.isArray(a);
  return {
    actif: !!valide && a.actif === true,          // seul `true` exact allume
    dry_run: !(valide && a.dry_run === false),   // seul `false` exact coupe la simulation
    reglage_valide: !!valide,
  };
}

/** Simulation effective : active si la variable DRY_RUN n'est pas exactement "false" OU si le réglage le demande. */
function enSimulation(reglages = reglages2424(), env = process.env) {
  return env.DRY_RUN !== 'false' || reglages.dry_run !== false;
}

/** À appeler au début de CHAQUE lancement (lecture comme action). */
function verifierActif(reglages = reglages2424()) {
  if (!reglages.reglage_valide) throw new ArretDemande('réglage « auto_2424 » absent ou invalide dans config/reglages.json');
  if (!reglages.actif) throw new ArretDemande('« auto_2424.actif » vaut false');
}

/** Arrêt d'urgence de Clipping Studio (data/suspensions.json). Jamais initialisé : actif. Disparu ou illisible : suspendu, par prudence. */
function suspensionsInitialisees() {
  if (!fs.existsSync(FICHIERS.reglages())) return false;
  const c = lireJSON(FICHIERS.reglages(), null);
  return !c || (c.suspensions_initialisees !== undefined && c.suspensions_initialisees !== false);
}
function verifierSuspension(composant, doc) {
  let d = doc;
  if (d === undefined) {
    if (!fs.existsSync(fichier('suspensions.json')) && !suspensionsInitialisees()) return;
    d = lireJSON(fichier('suspensions.json'), null);
  }
  const c = d && d.composants;
  if (!c || typeof c !== 'object' || [composant, 'ensemble'].some((k) => c[k] && c[k].suspendu !== false)) {
    throw new ActionBloquee(`« ${composant} » suspendu dans Clipping Studio`);
  }
}

/** Lectures coupées une par une depuis l'application (02/01) : seulement sur demande explicite, jamais par « ensemble » ni par prudence. */
const LECTURES = { 'lire-campagnes': 'campagnes', 'lire-campagne': 'campagnes', 'lire-gains': 'statistiques', 'lire-publications': 'statistiques' };
function verifierLecture(nom) {
  const k = LECTURES[nom];
  const d = k ? lireJSON(fichier('suspensions.json'), null) : null;
  if (d && d.composants && d.composants[k] && d.composants[k].suspendu === true) {
    throw new ArretDemande(`lecture « ${k} » suspendue dans l'application`);
  }
}

function base2424(env = process.env) {
  return (env.BASE_2424 || BASE_PAR_DEFAUT).replace(/\/+$/, '');
}

// ---------------------------------------------------------------------------------------------------------
// Journal : aucune clé, aucun cookie, aucune adresse e-mail, jamais
// ---------------------------------------------------------------------------------------------------------
const MOTIFS_SECRETS = [
  /eyJ[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]*){1,4}/g,                 // JWT / JWE (clé de session NextAuth)
  /(session-token|csrf-token|callback-url|cf_clearance)=[^;\s"']+/gi, // cookie avec sa valeur
  /(authorization|cookie)\s*[:=]\s*[^\n"']+/gi,                       // en-têtes
  /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g,                  // adresses e-mail
  /\b[A-Za-z0-9_-]{40,}\b/g,                                          // longues suites (jetons)
];

function masquer(texte, env = process.env) {
  let t = typeof texte === 'string' ? texte : JSON.stringify(texte);
  if (t === undefined) return '';
  const secret = env.SESSION_2424;
  if (secret && secret.length >= 8) t = t.split(secret).join('[secret masqué]');
  for (const m of MOTIFS_SECRETS) t = t.replace(m, (x, nom) => (nom ? `${nom}=[masqué]` : '[masqué]'));
  return t;
}

/**
 * Écrit une ligne de journal (console + liste en mémoire). Les détails passent TOUJOURS par masquer().
 * `sortie` peut être remplacée par les tests pour capturer tout ce qui est affiché.
 */
function creerJournal(sortie = (l) => console.log(l)) {
  const lignes = [];
  function journal(evenement, details = {}) {
    const entree = { t: new Date().toISOString(), evenement: masquer(evenement), details: JSON.parse(masquer(details)) };
    lignes.push(entree);
    sortie(masquer(`[2424] ${entree.evenement} ${JSON.stringify(entree.details)}`));
    return entree;
  }
  journal.lignes = lignes;
  return journal;
}

/** Ajoute les lignes au journal privé (data/journal_2424.json), en gardant les 2 000 dernières. */
function sauverJournal(lignes, chemin = FICHIERS.journal()) {
  const j = lireJSON(chemin, { version: 1, entrees: [] });
  j.entrees = (j.entrees || []).concat(lignes).slice(-2000);
  ecrireJSON(chemin, j);
}

// ---------------------------------------------------------------------------------------------------------
// Verrou « session expirée » : après une session expirée, plus aucun lancement tant que le propriétaire n'a
// pas renouvelé la session (option --session-renouvelee). Évite toute tentative répétée en boucle.
// ---------------------------------------------------------------------------------------------------------
function verrouSession(chemin = FICHIERS.journal()) {
  return lireJSON(chemin, {}).session_expiree_le || null;
}
function poserVerrouSession(chemin = FICHIERS.journal(), le = new Date().toISOString()) {
  const j = lireJSON(chemin, { version: 1, entrees: [] });
  j.session_expiree_le = le;
  ecrireJSON(chemin, j);
}
function leverVerrouSession(chemin = FICHIERS.journal()) {
  const j = lireJSON(chemin, null);
  if (j && j.session_expiree_le) { delete j.session_expiree_le; ecrireJSON(chemin, j); }
}

module.exports = {
  BASE_PAR_DEFAUT, FICHIERS, Erreur2424, ArretDemande, SessionExpiree, PageChangee, ActionBloquee,
  lireJSON, ecrireJSON, reglages2424, enSimulation, verifierActif, verifierSuspension, verifierLecture, suspensionsInitialisees, base2424, masquer, creerJournal, sauverJournal,
  verrouSession, poserVerrouSession, leverVerrouSession,
};
