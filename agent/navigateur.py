"""Automatisation du navigateur (Playwright) : seulement les SITES AUTORISÉS, comme un destinataire normal.

Le moteur lui-même est musique/partages.py (déjà testé en vrai : Frame.io en 4K) : ouvrir la page, attendre son
bouton, choisir « Original » dans un menu, attendre la préparation du fichier, récupérer le téléchargement,
puis la vérification ffprobe se fait dans musique/acquisition.py. Ici : la liste des sites et la politique.

Jamais : CAPTCHA, DRM, mot de passe à deviner, anti-robot contourné, site de téléchargement de vidéos d'autres
plateformes. Un site refusé ne reçoit aucune requête.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

# pages de partage dont le destinataire a le droit de télécharger le contenu
AUTORISES = {
    "swisstransfer.com": "SwissTransfer (partage de fichiers)",
    "f.io": "Frame.io (partage)", "frame.io": "Frame.io (partage)",
}
# refus motivés (vérifiés le 23/12) : on ne les automatise pas
REFUSES = {
    "loader.to": "Loader.to : aucune API ni conditions publiées ; télécharger une vidéo YouTube par ce site va "
                 "contre les conditions de YouTube (téléchargement et accès automatisé interdits sans accord écrit).",
    "savenow.to": "même service que Loader.to",
    "youtube.com": "YouTube : recherche/identification seulement (API officielle) ; pas de téléchargement",
    "youtu.be": "YouTube : recherche/identification seulement (API officielle) ; pas de téléchargement",
    "instagram.com": "Instagram : pas de méthode de téléchargement autorisée pour le contenu d'un autre compte",
}


def _domaine(url: str, liste: dict) -> str | None:
    hote = urlparse(url).netloc.lower()
    return next((d for d in liste if hote == d or hote.endswith("." + d)), None)


def politique(url: str) -> tuple[bool, str]:
    d = _domaine(url, REFUSES)
    if d:
        return False, REFUSES[d]
    d = _domaine(url, AUTORISES)
    if d:
        return True, AUTORISES[d]
    return False, "site hors liste blanche du navigateur"


def telecharger(url: str, dossier: Path, diagnostic: dict | None = None) -> list[Path]:
    ok, raison = politique(url)
    if not ok:
        raise RuntimeError(f"ACCES_REFUSE : {raison}")
    from musique import partages
    try:
        return partages.telecharger_page(url, dossier, diagnostic=diagnostic)
    except partages.PartageRefuse as e:
        raise RuntimeError(f"{e.statut} : {e}") from None
