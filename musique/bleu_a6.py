"""BLEU_A6 — écriture du compte orange (variante A6) en BLEU. Identité de compte `neon_bleu` (teinte retenue le 02/01 :
BLEU_A6_ELECTRIQUE). Ne s'applique qu'à un compte dont l'identité ACTIVE des réglages le demande.

Choix du propriétaire après la première démonstration : le même TYPE d'écriture que le compte orange, pas la
calligraphie. Ce style est donc l'écriture orange A6 (musique/neon.py) rendue par le MÊME code, avec les mêmes
réglages : police, tailles, place au centre, ombre, deux halos, liseré, impulsion et apparition. Seules les quatre
couleurs du néon changent. Les petits mots restent blancs, comme en orange.

Rien n'est modifié dans musique/neon.py ni musique/texte.py : le moteur accepte déjà des couleurs dans les réglages
d'identité, on lui passe ici celles du bleu. L'orange A6 et le rose restent identiques (tests/test_bleu_a6.py).
Seul musique/run.py l'appelle, pour un compte dont l'identité est `neon_bleu`. La calligraphie bleue de la première démonstration reste une
démonstration archivée : ce n'est plus le style proposé.
"""
from __future__ import annotations

from pathlib import Path

VARIANTE = "A6"
PROFIL = "neon_bleu"                    # nom de l'identité de compte (réglages `identites`)
TEINTE_RETENUE = "BLEU_A6_ELECTRIQUE"    # choix du propriétaire (02/01)
CLES_COULEUR = ("coeur", "orange", "neon", "halo2")      # les seules différences avec l'orange A6
# Même construction que l'orange (#FF4D00 / #FF4D00 / #FF4000 / #FF3300) : lettre et liseré de la même couleur,
# néon proche un peu plus profond, halo extérieur plus profond encore.
TEINTES = {
    "BLEU_A6_ELECTRIQUE": {"nom": "Bleu électrique", "coeur": "#1F9BFF", "orange": "#1F9BFF", "neon": "#0F86FF", "halo2": "#0070FF"},
    "BLEU_A6_TIFFANY": {"nom": "Bleu Tiffany (couleur de la marque)", "coeur": "#81D8D0", "orange": "#81D8D0", "neon": "#5FCFC5", "halo2": "#3FC4B8"},
    "BLEU_A6_ROI": {"nom": "Bleu roi (plus profond)", "coeur": "#2450FF", "orange": "#2450FF", "neon": "#143CF5", "halo2": "#0A28E0"},
}


def identite(teinte: str) -> dict:
    """Réglages d'identité à donner au moteur orange : la variante A6 + les quatre couleurs de la teinte."""
    t = TEINTES[teinte]
    return {"variante": VARIANTE, **{k: t[k] for k in CLES_COULEUR}}


def fichier_ass(chemin: Path, duree: float, mots: list[dict], teinte: str | None = None) -> Path:
    """ASS des paroles. `teinte` None = l'orange A6 de référence, tel que le compte orange le produit.
    Les réglages de musique/texte.py sont remis tels quels à la sortie."""
    from . import texte
    avant = (texte.IDENTITE, texte.ENERGIE)
    texte.IDENTITE, texte.ENERGIE = (identite(teinte) if teinte else {"variante": VARIANTE}), None
    try:
        return texte.fichier_ass(chemin, duree, "", "", mots, style_paroles="neon_rouge")
    finally:
        texte.IDENTITE, texte.ENERGIE = avant
