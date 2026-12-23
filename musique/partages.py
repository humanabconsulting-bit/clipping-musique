"""Connecteur « page de partage » (SwissTransfer, Frame.io…) par navigateur — 23/12, EN TEST.

Ces services n'ont pas d'API publique pour les destinataires : on fait exactement ce que ferait le
destinataire du lien, c'est-à-dire ouvrir la page et cliquer sur le bouton « Télécharger » qu'elle propose.

Règles (jamais de contournement) :
- CAPTCHA, mot de passe, connexion demandée, page « expiré » → arrêt immédiat avec un statut clair ;
- un seul essai par lien, pas de boucle ;
- aucune adresse n'est écrite dans les journaux (dépôt public) : seulement l'hôte et le résultat.
"""
from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path

BOUTONS = re.compile(r"^\s*(tout\s+)?t[ée]l[ée]charger(\s+tout)?\s*$|^\s*download(\s+all)?\s*$", re.I)
SIGNES = {
    "LIEN_EXPIRE": re.compile(r"expir|n'existe plus|plus disponible|no longer available|has been deleted|introuvable|not found", re.I),
    "ACCES_REFUSE": re.compile(r"captcha|mot de passe|password|sign in|se connecter|connexion requise|access denied|accès refusé", re.I),
}


class PartageRefuse(RuntimeError):
    def __init__(self, statut: str, message: str):
        super().__init__(message)
        self.statut = statut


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


def telecharger_page(lien: str, dossier: Path, delai_ms: int = 45_000, telechargement_ms: int = 25 * 60_000) -> list[Path]:
    """Ouvre la page de partage et clique sur son bouton de téléchargement. Retourne les fichiers obtenus."""
    from playwright.sync_api import TimeoutError as Delai, sync_playwright

    dossier.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        import os
        nav = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_CHEMIN") or None)
        try:
            ctx = nav.new_context(accept_downloads=True, locale="fr-FR")
            page = ctx.new_page()
            page.goto(lien, wait_until="domcontentloaded", timeout=delai_ms)
            try:
                page.wait_for_load_state("networkidle", timeout=15_000)
            except Delai:
                pass
            texte = page.inner_text("body")[:20_000]
            if page.locator("iframe[src*='captcha'], iframe[src*='turnstile'], input[type=password]").count():
                raise PartageRefuse("ACCES_REFUSE", "la page demande un CAPTCHA ou un mot de passe : arrêt (pas de contournement)")
            for statut, motif in SIGNES.items():
                if motif.search(texte) and not page.get_by_role("button", name=BOUTONS).count():
                    raise PartageRefuse(statut, f"page de partage : {statut.lower().replace('_', ' ')}")
            boutons = page.get_by_role("button", name=BOUTONS)
            if not boutons.count():
                boutons = page.get_by_role("link", name=BOUTONS)
            if not boutons.count():
                raise PartageRefuse("VALIDATION_NECESSAIRE", "aucun bouton « Télécharger » sur la page (téléchargement désactivé ?)")
            with page.expect_download(timeout=telechargement_ms) as attente:
                boutons.first.click()
            dl = attente.value
            dest = dossier / (dl.suggested_filename or "fichier")
            dl.save_as(dest)
            return _decompresser(dest, dossier)
        finally:
            nav.close()
