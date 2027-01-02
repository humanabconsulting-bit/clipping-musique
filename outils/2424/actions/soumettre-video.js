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
const F = require('../finale');
const A = require('../authentification');
const N = require('../navigation');
const { vide } = require('../donnees');
const { executer } = require('../lancer');

const RE_TIKTOK = /^https:\/\/www\.tiktok\.com\/@[A-Za-z0-9._]{2,24}\/video\/\d{15,22}$/;
const STATUTS_REJOINTS = new Set(['REJOINTE', 'CONTENUS_DISPONIBLES', 'MONTAGE_EN_COURS', 'EN_ATTENTE_VALIDATION',
  'APPROUVEE', 'PROGRAMMEE', 'PUBLIEE', 'SOUMISE', 'SUIVIE']);

function verifierAutorisation(fiche, pubs, id, lien, confirmer, rev="") {
  if (!fiche) throw new C.ActionBloquee(`campagne ${id} absente de campagnes.json`);
  if (!STATUTS_REJOINTS.has(fiche.statut)) throw new C.ActionBloquee(`campagne au statut ${fiche.statut} (pas rejointe)`);
  const a = fiche.autorisation_soumission;
  if (!rev && (!a || a.par !== 'proprietaire' || !a.le)) throw new C.ActionBloquee('aucune autorisation écrite de soumission');
  if (!RE_TIKTOK.test(String(lien || ''))) throw new C.ActionBloquee('lien TikTok invalide');
  if (Object.entries(pubs.publications).some(([url,p])=>[url,p?.lien].some(x=>
    String(x||'').split(/[?#]/)[0].replace(/\/$/,'').split('/').pop()===lien.split('/').pop()))) throw new C.ActionBloquee('vidéo déjà soumise');
  if (confirmer !== lien) throw new C.ActionBloquee('--confirmer doit répéter exactement le lien');
}

// Seconde barrière pour les appels directs hors du moteur Python.
function controleStudio(id, lien, maintenant=new Date(), rev="", frais=false) {
  const jour = new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Paris'}).format(maintenant);
  const local = nom => C.lireJSON(require('path').join(require('path').dirname(C.FICHIERS.campagnes()),nom),null);
  const lot = local('soumissions_2424.json')?.demande;
  const commandes = (frais?F.distant('commandes_studio'):local('commandes_studio.json'))?.commandes;
  const refuser = () => { throw new C.ActionBloquee('validation Studio absente ou à renouveler'); };
  if (!lot || lot.id!==jour || !['EN_ATTENTE','SOUMISE_PARTIEL'].includes(lot.statut)
      || !Array.isArray(commandes) || !Array.isArray(lot.items)) refuser();
  const numero = u => String(u||'').match(/^https:\/\/(?:www\.)?tiktok\.com\/(@[\w.-]+)\/video\/(\d+)\/?(?:[?#].*)?$/i)?.[2];
  const items = lot.items.filter(x=>x.campagne===id && numero(x.lien)===numero(lien));
  if(items.length!==1)refuser();
  const it = items[0];
  // Autorisation valable jusqu'au traitement, dans la limite de 48 h (quelle que soit la demande du jour).
  // La DERNIÈRE décision du propriétaire pour CE code l'emporte : un refus/report ultérieur annule l'autorisation.
  const VALIDITE_MS = 48*3600*1000;
  // Un refus/report incomplet (sans codes, sans date, autre source) annule quand même : dans le doute, on bloque.
  const cmd = commandes.filter(x=>['refuser_soumission_2424','reporter_soumission_2424'].includes(x?.action)
    ? !Array.isArray(x.codes) || x.codes.includes(it.code)
    : x?.action==='soumettre_2424' && x.source==='studio' && x.par==='proprietaire' &&
      Array.isArray(x.codes) && x.codes.includes(it.code)).at(-1);
  if(!rev && (!cmd || !Number.isFinite(Date.parse(cmd.le)) || Date.parse(cmd.le)>maintenant.getTime() || cmd.action!=='soumettre_2424' || (maintenant.getTime()-Date.parse(cmd.le))>VALIDITE_MS))refuser();
  if(rev && F.veto(commandes,it.code,maintenant))refuser();
  const sel = rev ? [id,it.lien] : cmd.selection?.[it.code];
  if(sel?.[0]!==id||sel?.[1]!==it.lien||
     !it.date_fin||it.date_fin<jour||it.lien.replace('https://tiktok.com/','https://www.tiktok.com/')!==lien||
     (lot.resultats||[]).some(x=>x.ok&&numero(x.lien)===numero(lien)))refuser();
  const decisions = frais?F.distant('decisions'):local('decisions.json'), clips = local('clips.json');
  const correspondances = clips?.filter(x=>x.code===it.code);
  const d = decisions?.[correspondances?.[0]?.id];
  if(correspondances?.length!==1 || d?.statut!=='publie'||d.campagne!==id||d.opposition||d.doublon||
     d.soumise_le||d.soumission_2424!=='A_SOUMETTRE'||numero(d.lien_tiktok)!==numero(lien)||
     d.chaine!==lien.split('/')[3]||d.lien_tiktok.split('/')[3]!==d.chaine)refuser();
  if(frais) C.verifierSuspension('soumissions', F.suspensions());     // arrêt arrivé pendant le passage : relu sur main
  if(rev) F.modeValide(frais?F.distant('mode_soumission'):local('mode_soumission.json'),rev,d,maintenant,
    F.comptesMusique(frais?F.distant('reglages','config'):C.lireJSON(C.FICHIERS.reglages(),null)));
  return {...it, controle_le:[d.lien_controle_le,d.lien_verifie_le].filter(Boolean).sort((a,b)=>Date.parse(a)-Date.parse(b)).at(-1)};
}

function noterSoumise(pubs, id, lien, deja, trace) {
  const le = new Date().toISOString();
  const avant = pubs.publications[lien] || {};
  pubs.publications[lien] = { ...avant, lien, campagne: id, ...trace, compte: lien.split("/")[3], statut: 'SOUMISE', statut_site: deja ? 'deja_soumise' : 'soumise',
    soumise_le: le.slice(0, 10), confirmee_le: le, derniere_verification: le,
    historique: [...(avant.historique || []), { le, de: avant.statut || null, vers: 'SOUMISE', motif: 'vue dans « Mes vidéos »' }] };
  pubs.maj = le;
  C.ecrireJSON(C.FICHIERS.publications(), pubs);
}

/** La vidéo est-elle déjà dans « Mes vidéos » ? Le nombre de liens doit égaler le nombre annoncé, sinon arrêt. */
async function dejaSurSite(s, id, lien) {
  await A.allerA(s, `/clipper/campaigns/${id}`);
  await N.cliquerOnglet(s.page, 'Mes vidéos');
  let texte = '', liens = [], attendu = null;
  for (let i = 0; i < 10; i++) {
    texte = await N.texte(s.page);
    const m = texte.match(/(\d+)\s+vidéos?\s+soumises?/i);
    attendu = m ? Number(m[1]) : (/Aucune pour l'instant|Aucune vidéo/i.test(texte) ? 0 : null);
    const urls=await s.page.locator('a[href*="tiktok.com/"]').evaluateAll(as=>as.map(x=>x.href));
    const exact=urls.some(x=>x.split(/[?#]/)[0].replace(/\/$/,'').replace('https://tiktok.com/','https://www.tiktok.com/')===lien);
    if(!exact && urls.some(x=>x.includes('/video/'+lien.split('/').pop())))throw new C.ActionBloquee('Compte à vérifier');
    liens = [...new Set(urls
      .map((x) => (x.match(/\/video\/(\d+)/) || [])[1]).filter(Boolean))];
    if (attendu !== null && liens.length === attendu) return exact;
    await s.page.waitForTimeout(500);
  }
  throw new C.PageChangee(`« Mes vidéos » illisible avant envoi (${attendu ?? '?'} annoncée(s), ${liens.length} lue(s)) : rien envoyé`);
}

async function soumettre(id, lien, { opts, journal, simulation, env, chromium, fetcher }) {
  if (lien===opts.confirmer && typeof lien==='string' && lien.startsWith('https://tiktok.com/')) {
    lien = lien.replace('https://tiktok.com/','https://www.tiktok.com/');
    opts = {...opts, confirmer:lien};
  }
  const fichier = C.lireJSON(C.FICHIERS.campagnes(), vide.campagnes());
  const pubs = C.lireJSON(C.FICHIERS.publications(), simulation ? vide.publications() : null);
  if (!pubs?.publications) throw new C.ActionBloquee('registre des soumissions indisponible');
  const rev=env?.STUDIO_AUTO_REV||'';
  const original=fichier.campagnes[id];
  // La décision explicite et le réglage permanent sont deux sources d'autorisation distinctes.
  verifierAutorisation(original, pubs, id, lien, opts.confirmer, rev);
  let trace;
  if (!simulation) {
    C.verifierSuspension('soumissions');
    const fiche = fichier.campagnes[id];
    if (fiche.statut_site!=='en_cours'||!(Number(fiche.budget_restant)>0))
      throw new C.ActionBloquee('campagne à vérifier');
    trace={code:controleStudio(id,lien,new Date(),rev).code,mode:rev?'auto':'manuel'};
  }
  if (simulation) {
    journal('simulation_soumission', { campagne: id, lien, aurait_fait: 'onglet « Soumettre », coller le lien, « Soumettre la vidéo »' });
    return { simulation: true, campagne: id, lien };
  }
  const s = await A.ouvrir({ lectureSeule: false, journal, env, chromium, chemins: [`/clipper/campaigns/${id}/*`] });
  try {
    await A.verifierSession(s);
    // 31/12 : contrôle direct AVANT l'envoi. Déjà dans « Mes vidéos » → on le note, aucun envoi ; liste illisible → arrêt.
    if (await dejaSurSite(s, id, lien)) {
      noterSoumise(pubs, id, lien, true, trace);
      journal('soumission_deja_presente', { campagne: id, lien });
      return { simulation: false, campagne: id, lien, deja_soumise: true };
    }
    await A.allerA(s, `/clipper/campaigns/${id}`);
    await N.masquerFenetreBibliotheque(s.page);
    const titre = async () => (await s.page.locator('h1').first().innerText({ timeout: 3000 }).catch(() => '')).trim();
    // Budget et date de fin ne sont affichés que sur l'aperçu : contrôlés ici, juste avant d'ouvrir « Soumettre ».
    const titreApercu = await titre();
    F.verifierApercu(await N.texte(s.page), id, titreApercu, s.page.url(),
      new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Paris' }).format(new Date()));
    await N.cliquerOnglet(s.page, 'Soumettre');
    const champ = s.page.getByPlaceholder(/tiktok\.com/i);
    await champ.first().waitFor({ state: 'visible', timeout: 10000 }).catch(() => {});
    const pageEnvoi = async () => F.verifierEnvoi(await N.texte(s.page), id, await titre(), titreApercu, s.page.url());
    await pageEnvoi();
    if (!(await champ.count())) throw new C.PageChangee('champ du lien TikTok introuvable');
    const bouton = s.page.getByRole('button', { name: /Soumettre la vid[ée]o/i });
    if (!(await bouton.count())) throw new C.PageChangee('bouton « Soumettre la vidéo » introuvable');
    await champ.first().fill(lien);
    const frais = controleStudio(id, lien, new Date(), rev, true);   // réglage, refus et décisions relus sur main
    await F.verifierPublique(lien, frais.controle_le, !!rev, fetcher);
    const reservation = F.reserver(id, lien, rev);            // une seule session peut continuer pour cette vidéo
    try {
      controleStudio(id, lien, new Date(), rev, true);        // OFF ou refus arrivé pendant la réservation
      await pageEnvoi();
      if ((await champ.first().inputValue()) !== lien) throw new C.ActionBloquee('lien modifié dans le champ');
      if (!(await bouton.first().isEnabled())) throw new C.ActionBloquee('bouton d\'envoi désactivé');
    } catch (e) {
      reservation.annuler(e.message);                         // rien n'a été cliqué : reprise possible
      throw e;
    }
    // Garder une trace avant le clic. Une réponse incertaine exige une vérification humaine.
    pubs.publications[lien]={...trace,lien,campagne:id,statut:'A_VERIFIER',tentative_le:new Date().toISOString(),
      historique:[{le:new Date().toISOString(),de:null,vers:'A_VERIFIER',motif:'clic sur « Soumettre la vidéo »'}]};
    C.ecrireJSON(C.FICHIERS.publications(),pubs);
    await bouton.first().click();
    await s.page.waitForTimeout(4000);
    await s.page.waitForLoadState('networkidle').catch(() => {});
    const page = await N.texte(s.page).catch(() => '');       // page perdue après le clic : « Mes vidéos » fera foi
    const deja = /D[ée]j[àa] soumise/i.test(page);
    // 28/12 : jamais « soumise » sans preuve : la vidéo doit apparaître dans « Mes vidéos ». Aucun 2e envoi.
    for (let k = 0; ; k++) {                                  // coupure de réseau : 3 lectures au plus, jamais un 2e clic
      try { await A.allerA(s, `/clipper/campaigns/${id}`); await N.cliquerOnglet(s.page, 'Mes vidéos'); break; } catch (e) {
        if (k >= 2 || e.code === 'SESSION_EXPIREE') throw e;
        await s.page.waitForTimeout(2000 * (k + 1));
      }
    }
    const numero = lien.split('/').pop();
    const visible = await s.page.locator(`a[href*="${numero}"]`).first().waitFor({ state: 'attached', timeout: 10000 }).then(() => true, () => false);
    const exact = visible && await s.page.locator('a[href*="tiktok.com/"]').evaluateAll(
      (liens, cible) => liens.some(a=>a.href.split(/[?#]/)[0].replace(/\/$/,'')
        .replace('https://tiktok.com/','https://www.tiktok.com/')===cible),lien);
    if (!exact) {
      const message = page.split('\n').map((l) => l.trim()).filter((l) => /erreur|impossible|refus|invalide|introuvable|connect|envoy|soumise/i.test(l)).slice(0, 4).join(' / ');
      throw new C.PageChangee(`soumission non confirmée dans « Mes vidéos » : à vérifier avant tout nouvel envoi (${message.slice(0, 160)})`);
    }
    noterSoumise(pubs, id, lien, deja, trace);
    journal('soumission_faite', { campagne: id, lien, deja_soumise: deja });
    return { simulation: false, campagne: id, lien, deja_soumise: deja };
  } finally {
    await A.fermer(s);
  }
}

async function principal({ argv, env, sortie, chromium, sortir, fetcher } = {}) {
  return executer('soumettre-video', (ctx) => soumettre(ctx.opts._[0], ctx.opts._[1], { ...ctx, chromium, fetcher }), { argv, env, sortie, sortir });
}

if (require.main === module) principal();
module.exports = { controleStudio, RE_TIKTOK, verifierAutorisation, soumettre, principal };
