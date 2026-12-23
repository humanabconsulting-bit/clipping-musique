"""Connecteur « page de partage » (SwissTransfer, Frame.io…) par navigateur — 23/12, EN TEST (version 2).

Ces services n'ont pas d'API publique pour les destinataires : on fait exactement ce que ferait le
destinataire du lien, c'est-à-dire ouvrir la page et cliquer sur le bouton « Télécharger » qu'elle propose
(et, si un menu s'ouvre, choisir la version « Original »).

Règles (jamais de contournement) :
- CAPTCHA, mot de passe, connexion demandée → arrêt immédiat (ACCES_REFUSE) ;
- « expiré » seulement sur un vrai message d'expiration ET sans bouton de téléchargement ;
- un seul essai par lien, attente limitée (2 min par défaut après le clic), pas de boucle ;
- le diagnostic ne contient QUE des mots de nos propres listes (jamais le texte de la page ni l'adresse) :
  les journaux du dépôt public sont visibles par tous.
"""
from __future__ import annotations

import os
import re
import shutil
import time
import zipfile
from pathlib import Path

BOUTONS = re.compile(r"^\s*(tout\s+)?t[ée]l[ée]charger(\s+(tout|l'original|les fichiers))?\s*$"
                     r"|^\s*download(\s+(all|files|original))?\s*$", re.I)
# options d'un menu de téléchargement : la meilleure qualité d'abord (nom court = ce qui va au journal)
OPTIONS_MENU = [("original", re.compile(r"^\s*original|original\s*$", re.I)),
                ("fichier source", re.compile(r"fichier\s+source|source\s+file", re.I)),
                ("tout télécharger", re.compile(r"^\s*(tout\s+)?t[ée]l[ée]charger\s*(tout)?\s*$|^\s*download(\s+all)?\s*$", re.I))]
# messages d'expiration précis (et pas « les fichiers expirent dans 30 jours »)
EXPIRE = [("a expiré", re.compile(r"\ba expir[ée]", re.I)), ("has expired", re.compile(r"has expired", re.I)),
          ("n'existe plus", re.compile(r"n'existe plus", re.I)),
          ("plus disponible", re.compile(r"(n'est|ne sont) plus disponibles?", re.I)),
          ("no longer available", re.compile(r"no longer available", re.I)),
          ("has been deleted", re.compile(r"(has|have) been deleted", re.I)),
          ("a été supprimé", re.compile(r"(a|ont) été supprimée?s?", re.I)),
          ("lien invalide", re.compile(r"(lien|link) (invalide|invalid)", re.I))]
REFUS = [("mot de passe", re.compile(r"mot de passe|password", re.I)),
         ("connexion", re.compile(r"\bsign in\b|\blog in\b|se connecter", re.I)),
         ("accès refusé", re.compile(r"access denied|accès refusé", re.I))]
COOKIES = re.compile(r"^\s*(tout\s+)?refuser(\s+tout)?\s*$|^\s*reject all\s*$|continuer sans accepter", re.I)


class PartageRefuse(RuntimeError):
    def __init__(self, statut: str, message: str, diagnostic: dict | None = None):
        super().__init__(message)
        self.statut = statut
        self.diagnostic = diagnostic or {}


def _decompresser(f: Path, dossier: Path) -> list[Path]:
    if not zipfile.is_zipfile(f):
        return [f]
    sortie = []
    with zipfile.ZipFile(f) as z:
        for info in z.infolist():
            nom = Path(info.filename).name
            if info.is_dir() or nom.startswith(".") or "__MACOSX" in info.filename:
                continue
            cible = dossier / nom
            with z.open(info) as src, open(cible, "wb") as dst:
                shutil.copyfileobj(src, dst)
            sortie.append(cible)
    f.unlink()
    return sortie


def _chercher(page, motif, roles=("button", "link", "menuitem")):
    for role in roles:
        loc = page.get_by_role(role, name=motif)
        if loc.count():
            return loc.first
    return None


def _trouves(motifs, texte):
    return [nom for nom, m in motifs if m.search(texte)]


def telecharger_page(lien: str, dossier: Path, delai_ms: int = 45_000, attente_bouton_ms: int = 30_000,
                     telechargement_ms: int = 120_000, diagnostic: dict | None = None) -> list[Path]:
    """Ouvre la page de partage et clique sur son bouton de téléchargement. Retourne les fichiers obtenus.
    `diagnostic` (dict) est rempli au fil des étapes, sans aucun texte venant de la page."""
    from playwright.sync_api import TimeoutError as Delai, sync_playwright

    diag = diagnostic if diagnostic is not None else {}
    dossier.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        nav = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_CHEMIN") or None)
        try:
            ctx = nav.new_context(accept_downloads=True, locale="fr-FR")
            page = ctx.new_page()
            telechargements = []
            page.on("download", telechargements.append)
            reponse = page.goto(lien, wait_until="domcontentloaded", timeout=delai_ms)
            diag["http"] = reponse.status if reponse else None
            try:
                page.wait_for_load_state("networkidle", timeout=15_000)
            except Delai:
                pass
            # bandeau cookies : on REFUSE (rien d'autre n'est accepté)
            ck = _chercher(page, COOKIES, ("button",))
            if ck:
                try:
                    ck.click(timeout=3_000)
                    diag["cookies"] = "refusés"
                except Exception:  # noqa: BLE001
                    pass
            # la page peut afficher son bouton tard (pages en JavaScript) : on l'attend avant de juger
            bouton, debut = None, time.time()
            while time.time() - debut < attente_bouton_ms / 1000:
                bouton = _chercher(page, BOUTONS)
                if bouton:
                    break
                page.wait_for_timeout(1_000)
            diag["bouton"] = bool(bouton)
            diag["attente_bouton_s"] = round(time.time() - debut, 1)
            texte = page.inner_text("body")[:50_000]
            diag["mots_expiration"] = _trouves(EXPIRE, texte)
            diag["mots_refus"] = _trouves(REFUS, texte)
            diag["captcha"] = bool(page.locator(
                "iframe[src*='captcha'], iframe[src*='turnstile'], iframe[src*='challenge']").count())
            diag["champ_mot_de_passe"] = bool(page.locator("input[type=password]").count())
            if diag["captcha"] or diag["champ_mot_de_passe"]:
                raise PartageRefuse("ACCES_REFUSE", "CAPTCHA ou mot de passe demandé : arrêt (pas de contournement)", diag)
            if not bouton:
                if diag["mots_expiration"]:
                    raise PartageRefuse("LIEN_EXPIRE", "message d'expiration sur la page, aucun bouton", diag)
                if diag["mots_refus"]:
                    raise PartageRefuse("ACCES_REFUSE", "la page demande une connexion ou refuse l'accès", diag)
                raise PartageRefuse("VALIDATION_NECESSAIRE", "aucun bouton « Télécharger » (téléchargement désactivé ?)", diag)
            # clic ; s'il ouvre un menu, on choisit l'original (puis la confirmation éventuelle)
            fin = time.time() + telechargement_ms / 1000
            bouton.click()
            diag["etapes"] = ["clic bouton"]
            page.wait_for_timeout(5_000)
            if not telechargements:
                for nom, motif in OPTIONS_MENU:
                    opt = _chercher(page, motif, ("menuitem", "option", "radio", "button", "link"))
                    if not opt:
                        continue
                    try:
                        opt.click(timeout=5_000)
                        diag["etapes"].append(f"menu : {nom}")
                    except Exception:  # noqa: BLE001
                        continue
                    page.wait_for_timeout(3_000)
                    if not telechargements:
                        conf = _chercher(page, BOUTONS)
                        if conf:
                            try:
                                conf.click(timeout=5_000)
                                diag["etapes"].append("confirmation")
                            except Exception:  # noqa: BLE001
                                pass
                    break
            while not telechargements and time.time() < fin:
                page.wait_for_timeout(1_000)
            if not telechargements:
                raise PartageRefuse("VALIDATION_NECESSAIRE",
                                    f"aucun téléchargement démarré {telechargement_ms // 1000} s après le clic", diag)
            dl = telechargements[0]
            dest = dossier / (dl.suggested_filename or "fichier")
            dl.save_as(dest)
            diag["etapes"].append("téléchargé")
            return _decompresser(dest, dossier)
        finally:
            nav.close()
