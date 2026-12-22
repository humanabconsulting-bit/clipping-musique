// Navigation commune (lecture ET actions) : extraction de texte, onglets autorisés, fenêtre « Bibliothèque de clips ».
// Aucun clic ici ne peut rejoindre une campagne ni soumettre une vidéo.
'use strict';

const { PageChangee } = require('./commun');

// Seuls onglets que la LECTURE peut cliquer (navigation pure). « Participer », « Non merci »,
// « Oui, je veux y accéder », « Soumettre la vidéo » n'y sont PAS et ne doivent jamais y être.
const ONGLETS_AUTORISES = Object.freeze(['Aperçu', 'Soumettre', 'Mes vidéos', 'Mes gains']);

/**
 * Cache LOCALEMENT (dans notre navigateur seulement) la fenêtre « Bibliothèque de clips ».
 * On ne clique ni « Non merci » ni « Oui » : aucune réponse n'est envoyée à 2424media.
 */
async function masquerFenetreBibliotheque(page) {
  return page.evaluate(() => {
    let n = 0;
    for (const el of document.querySelectorAll('[role="dialog"], [aria-modal="true"], [data-state="open"]')) {
      if (/Biblioth[eè]que de clips/i.test(el.innerText || '')) { el.style.display = 'none'; n++; }
    }
    for (const el of document.querySelectorAll('body *')) {
      const s = getComputedStyle(el);
      if (s.position === 'fixed' && /Biblioth[eè]que de clips/i.test(el.innerText || '')) { el.style.display = 'none'; n++; }
    }
    document.body.style.pointerEvents = '';
    return n;
  });
}

async function cliquerOnglet(page, nom) {
  if (!ONGLETS_AUTORISES.includes(nom)) throw new Error(`Onglet non autorisé : ${nom}`);
  await masquerFenetreBibliotheque(page);
  const cible = page.getByRole('tab', { name: nom, exact: true })
    .or(page.getByRole('button', { name: nom, exact: true }))
    .or(page.getByRole('link', { name: nom, exact: true }));
  if (!(await cible.count())) throw new PageChangee(`onglet « ${nom} » introuvable`);
  await cible.first().click();
  await page.waitForLoadState('networkidle').catch(() => {});
  await masquerFenetreBibliotheque(page);
}

async function texte(page) {
  return page.evaluate(() => (document.querySelector('main') || document.body).innerText || '');
}

/** Cartes de campagnes : pour chaque lien de campagne, le plus grand bloc qui ne contient que CETTE campagne. */
async function cartesCampagnes(page) {
  return page.$$eval('a[href*="/clipper/offres/"], a[href*="/clipper/campaigns/"]', (liens) => {
    const RE = /\/clipper\/(offres|campaigns)\/[a-z0-9]{12,40}/i;
    const ids = (el) => new Set([...el.querySelectorAll('a')].map((a) => (a.getAttribute('href') || '').match(RE))
      .filter(Boolean).map((m) => m[0].split('/').pop()));
    return liens.filter((a) => RE.test(a.getAttribute('href') || '')).map((a) => {
      let el = a;
      for (let i = 0; i < 10 && el.parentElement && ids(el.parentElement).size <= 1; i++) el = el.parentElement;
      return { texte: el.innerText || '', href: a.getAttribute('href') };
    });
  });
}

async function liensExternes(page) {
  return page.$$eval('main a[href^="http"], body a[href^="http"]', (as) =>
    as.map((a) => ({ texte: (a.innerText || '').trim(), href: a.href })));
}

async function boutons(page) {
  return page.$$eval('button, [role="tab"], a[role="button"]', (bs) => bs.filter((b) => b.getClientRects().length) // visibles seulement
    .map((b) => (b.innerText || '').trim()).filter(Boolean));
}

module.exports = { ONGLETS_AUTORISES, masquerFenetreBibliotheque, cliquerOnglet, texte, cartesCampagnes, liensExternes, boutons };
