// Lanceur commun : interrupteur d'arrêt, verrou de session, journal sans secret, code de sortie.
// Utilisé par les scripts de lecture ET d'action. N'importe jamais le dossier actions/.
'use strict';

const C = require('./commun');

/** Petites options en ligne de commande : --cle valeur, --drapeau, et le reste en positionnels. */
function options(argv = process.argv.slice(2)) {
  const o = { _: [] };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (!a.startsWith('--')) { o._.push(a); continue; }
    const cle = a.slice(2);
    if (argv[i + 1] !== undefined && !argv[i + 1].startsWith('--')) o[cle] = argv[++i];
    else o[cle] = true;
  }
  return o;
}

/** État de la session pour Studio (jamais la session elle-même) : dernière lecture réussie ou expiration constatée. */
function noterSession(etat) {
  const avant = C.lireJSON(C.FICHIERS.session(), {});
  const le = new Date().toISOString();
  C.ecrireJSON(C.FICHIERS.session(), { version: 1, etat, le, depuis: avant.etat === etat ? avant.depuis || le : le,
    derniere_reussie: etat === 'ok' ? le : avant.derniere_reussie || null });
}

/**
 * Lance `travail(contexte)` avec toutes les protections. Ne réessaie JAMAIS.
 * Retourne { ok, resultat | erreur } ; `sortir: true` fixe process.exitCode.
 */
async function executer(nom, travail, { argv, env = process.env, sortie, sortir = true } = {}) {
  const opts = options(argv);
  const journal = C.creerJournal(sortie);
  const cheminJournal = C.FICHIERS.journal();
  let res;
  try {
    const reglages = C.reglages2424();
    C.verifierActif(reglages);
    C.verifierLecture(nom);
    if (opts['session-renouvelee']) {
      C.leverVerrouSession(cheminJournal);
      journal('verrou_session_leve', { par: 'proprietaire' });
    }
    const verrou = C.verrouSession(cheminJournal);
    // 23/12 : passage planifié (toutes les 3 h), LECTURE seulement : un seul essai par passage, même verrouillé.
    // Si le propriétaire a renouvelé la session entre-temps, tout reprend tout seul (le verrou est levé au succès).
    // Les actions (participer, soumettre) ne passent jamais outre le verrou.
    const planifie = Boolean(opts.planifie) && nom.startsWith('lire-');
    if (verrou && planifie) journal('essai_planifie', { verrou_depuis: verrou });
    else if (verrou) {
      throw new C.ArretDemande(`session expirée le ${verrou}. Renouvelle la session (README), puis relance une fois ` +
        'avec --session-renouvelee');
    }
    const simulation = C.enSimulation(reglages, env);
    journal('debut', { script: nom, simulation });
    const resultat = await travail({ opts, journal, reglages, simulation, env });
    if (verrou && planifie) { C.leverVerrouSession(cheminJournal); journal('verrou_session_leve', { par: 'passage_planifie' }); }
    if (nom.startsWith('lire-')) noterSession('ok');
    journal('fin', { script: nom });
    res = { ok: true, resultat };
  } catch (e) {
    // le 1er constat garde sa date : un passage planifié sait ainsi que le propriétaire a déjà été prévenu
    if (e instanceof C.SessionExpiree && !C.verrouSession(cheminJournal)) C.poserVerrouSession(cheminJournal);
    if (e instanceof C.SessionExpiree) { try { noterSession('expiree'); } catch (x) { /* données absentes */ } }
    const code = e instanceof C.Erreur2424 ? e.code : 'INATTENDUE';
    journal('erreur', { script: nom, code, message: e.message });
    res = { ok: false, erreur: { code, message: C.masquer(e.message) } };
    if (sortir) process.exitCode = code === 'ARRET' ? 3 : 1;
  } finally {
    try { C.sauverJournal(journal.lignes, cheminJournal); } catch (e) { /* dépôt de données absent : journal console seul */ }
  }
  return res;
}

module.exports = { options, executer };
