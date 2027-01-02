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
    // Après acceptation le code apparaît dans une carte, même sans fenêtre.
    // Ne jamais renvoyer le contenu de cette carte au processus Node.
    for (const p of document.querySelectorAll('p')) {
      if (!/biblioth[eè]que de clips.*code personnel/i.test(p.innerText || '')) continue;
      const bloc = p.parentElement;
      if (!bloc || bloc.querySelector('h1, section, main')) continue;
      bloc.style.display = 'none';
      n++;
    }
    for (const lien of document.querySelectorAll('a[href]')) {
      if (/ouvrir la biblioth[eè]que/i.test(lien.innerText || lien.getAttribute('aria-label') || '')) {
        lien.style.display = 'none';
        n++;
      }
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
  // 28/12 : les onglets sont des liens (/videos, /submit) ; sans attendre la nouvelle adresse, on lit la page en plein changement.
  const href = await cible.first().getAttribute('href').catch(() => null);
  await cible.first().click();
  if (href && href.startsWith('/')) await page.waitForURL((u) => u.pathname === href.split(/[?#]/)[0], { timeout: 20000 }).catch(() => {});
  await page.waitForLoadState('networkidle').catch(() => {});
  await masquerFenetreBibliotheque(page);
}

const RE_VOIR_PLUS = /^↓?\s*voir plus$/i;

/**
 * Développe LOCALEMENT le brief avec « Voir plus », seulement si c'est sans risque :
 *  avant : un seul « Voir plus » visible, qui n'est ni un lien, ni un champ, ni un bouton de formulaire ;
 *  après : même adresse, AUCUNE nouvelle requête (ni lecture ni écriture), et plus de texte qu'avant.
 * Sinon : { developpe: false, motif } (ou developpe: null si rien à développer) — brief partiel avec avertissement.
 */
async function developperBrief(s, journal = () => {}) {
  const page = s.page;
  const visibles = [];
  for (const el of await page.$$('button, [role="button"], a, summary')) {
    const ok = await el.evaluate((e, src) => e.getClientRects().length > 0
      && new RegExp(src, 'i').test((e.innerText || '').trim()), RE_VOIR_PLUS.source);
    if (ok) visibles.push(el);
  }
  if (!visibles.length) return { developpe: null, motif: 'aucun « Voir plus »' };
  const refus = (motif) => { journal('voir_plus_non_clique', { motif }); return { developpe: false, motif }; };
  if (visibles.length > 1) return refus('plusieurs « Voir plus » : ambigu');
  const local = await visibles[0].evaluate((e) => {
    if (e.closest('a[href]') || e.matches('input, select, textarea') || e.hasAttribute('formaction')) return false;
    const f = e.closest('form');
    return !f || (e.tagName === 'BUTTON' && (e.getAttribute('type') || '').toLowerCase() === 'button');
  });
  if (!local) return refus('« Voir plus » est un lien ou un bouton de formulaire');
  const avant = { url: page.url(), n: s.autorisees, b: s.bloquees.length, e: s.ecritures_tentees, t: (await texte(page)).length };
  await visibles[0].click();
  await page.waitForTimeout(700);
  if (page.url() !== avant.url) return refus('« Voir plus » a changé de page');
  if (s.ecritures_tentees > avant.e) return refus('« Voir plus » a tenté une écriture (bloquée)');
  if (s.autorisees > avant.n || s.bloquees.length > avant.b) return refus('« Voir plus » a déclenché une requête');
  if ((await texte(page)).length <= avant.t) return refus('« Voir plus » n\'a fait apparaître aucun texte');
  journal('voir_plus_developpe', {});
  return { developpe: true };
}

async function texte(page) {
  return page.evaluate(() => {
    const visible = (document.querySelector('main') || document.body).innerText || '';
    if (/biblioth[eè]que de clips.*code personnel|code personnel.*ne le partage/i.test(visible)) {
      throw new Error('Bloc privé non isolé : lecture interrompue');
    }
    return visible;
  });
}

/** Page « Mes gains » : texte coupé DANS le navigateur avant « Coordonnées de paiement » (jamais transmis au programme),
 *  et liens TikTok du détail par vidéo, dans l'ordre. */
async function texteGains(page) {
  await texte(page);                      // même garde que partout : bloc privé de la bibliothèque → arrêt
  return page.evaluate(() => {
    const t = ((document.querySelector('main') || document.body).innerText || '').split(/coordonn[ée]es de paiement|compte bancaire/i)[0];
    const liens = [...document.querySelectorAll('a[href*="tiktok.com/"]')].map((a) => a.href.split(/[?#]/)[0])
      .filter((h) => /\/video\/\d+$/.test(h));
    return { texte: t, liens };
  });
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
      // Texte affiché ; sinon (carte repliée ou masquée) le texte présent dans la page, puis les libellés
      // d'accessibilité du lien. Jamais rien d'inventé : chaîne vide si la page ne contient aucun texte.
      const visible = (el.innerText || '').trim();
      const brut = (el.textContent || '').replace(/[ \t]+/g, ' ').trim();
      const libelles = [a.getAttribute('aria-label'), a.getAttribute('title'),
        ...[...el.querySelectorAll('img[alt]')].map((i) => i.getAttribute('alt'))].filter(Boolean).join('\n');
      const html = (n) => [...n.childNodes].map((c) => (c.nodeType === 3 ? c.textContent
        : (c.nodeType === 1 && !['SCRIPT', 'STYLE'].includes(c.tagName) ? `${html(c)}\n` : ''))).join('');
      return { texte: visible || (brut ? html(el) : '') || libelles, href: a.getAttribute('href') };
    });
  });
}

/** La page ouverte est-elle bien celle de CETTE campagne (offre ou campagne rejointe, onglets compris) ?
 *  Un renvoi du site vers une autre page (liste, accueil, autre campagne) n'est jamais lu à sa place. */
function estPageCampagne(url, id) {
  try {
    const m = new URL(url).pathname.match(/^\/clipper\/(?:offres|campaigns)\/([a-z0-9]{12,40})(?:\/|$)/i);
    return !!m && m[1] === String(id);
  } catch (e) {
    return false;
  }
}

async function liensExternes(page) {
  return page.$$eval('main a[href^="http"], body a[href^="http"]', (as) =>
    as.filter((a) => a.getClientRects().length).map((a) => ({ texte: (a.innerText || '').trim(), href: a.href })));
}

async function boutons(page) {
  return page.$$eval('button, [role="tab"], a[role="button"]', (bs) => bs.filter((b) => b.getClientRects().length) // visibles seulement
    .map((b) => (b.innerText || '').trim()).filter(Boolean));
}

module.exports = { estPageCampagne, RE_VOIR_PLUS, developperBrief, ONGLETS_AUTORISES, masquerFenetreBibliotheque, cliquerOnglet, texte, texteGains, cartesCampagnes, liensExternes, boutons };
