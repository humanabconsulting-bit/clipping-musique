"""Typographie BLEUE — DÉMONSTRATION (chantier 6, complément « comptes »). Rien n'est généralisé.

Style nouveau, nommé à part, pour le mode secondaire « montage personnalisé bleu » d'un futur compte. Il reprend la
MÉTHODE de la référence rose validée (masque net des lettres dessiné en 8K puis réduit, assombrissement local,
trois couches de lueur, cœur des lettres opaque et net) avec ses PROPRES paramètres de couleur.

Ce module ne modifie ni n'importe musique/rose_codex.py, et ne change aucun réglage de musique/texte.py : le rose
(ROSE_BPLUS_CODEX_MASTER_V1) et l'orange A6 restent exactement ce qu'ils sont (tests/test_typo_bleue.py le prouve).
Il n'est branché sur aucun rendu de production : seul outils/demo_typo_bleue.py s'en sert. Aucun profil d'ici ne
devient l'écriture d'un compte sans la validation du propriétaire.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

# Géométrie de la lueur : mêmes proportions que la référence validée (copie indépendante, propre à ce module).
COMPO_PX = (2160, 3840)
MASQUE_PX = (4320, 7680)
EXPORT_PX = (1080, 1920)
ASSOMBR_FORCE, ASSOMBR_RAYON = 0.56, 13
COUCHES = ((36, 0.72), (12, 0.74), (4, 0.58))      # (rayon, intensité) : halo extérieur / intermédiaire / intérieur

# Variantes proposées. `coeur` : couleur des lettres ; `direction` : couleur de la lueur (mode « screen »), plus
# saturée que le cœur pour que le halo reste bleu sur un décor sombre.
PROFILS = {
    "BLEU_TIFFANY_DEMO_V1": {"nom": "Bleu Tiffany (couleur de la marque)", "coeur": (129, 216, 208), "hexa": "#81D8D0",
                             "direction": (0.05, 0.80, 0.74)},
    "BLEU_ELECTRIQUE_DEMO_V1": {"nom": "Bleu électrique (plus soutenu)", "coeur": (51, 181, 255), "hexa": "#33B5FF",
                                "direction": (0.04, 0.36, 1.00)},
    "BLEU_GLACIER_DEMO_V1": {"nom": "Bleu glacier (cœur clair, halo bleu profond)", "coeur": (196, 234, 255), "hexa": "#C4EAFF",
                             "direction": (0.00, 0.30, 1.00)},
}


def flous(alpha: np.ndarray):
    """Flous du masque net : voile d'assombrissement + trois mattes de lueur. Ne dépendent que du masque."""
    voile = np.minimum(1.0, cv2.GaussianBlur(alpha, (0, 0), float(ASSOMBR_RAYON)))
    mattes = [np.minimum(1.0, cv2.GaussianBlur(alpha, (0, 0), float(r)) * i) for r, i in COUCHES]
    return voile, mattes


def composer(decor_rgb: np.ndarray, alpha: np.ndarray, profil: dict, pre=None) -> np.ndarray:
    """Une image : `decor_rgb` float32 RGB, `alpha` masque net des lettres dans [0, 1]."""
    voile, mattes = pre if pre is not None else flous(alpha)
    lueur = np.array(profil["direction"], dtype=np.float32)
    coeur = np.array(profil["coeur"], dtype=np.float32)
    b = decor_rgb * (1.0 - ASSOMBR_FORCE * voile)[:, :, None]
    for m in mattes:
        b = b + (255.0 - b) * lueur[None, None, :] * m[:, :, None]
    a3 = alpha[:, :, None]
    return b * (1 - a3) + a3 * coeur[None, None, :]


def masque_ass(chemin: Path, duree: float, mots: list[dict]) -> Path:
    """Masque net des lettres (blanc, sans halo) avec la calligraphie existante : même police, mêmes tailles et même
    apparition que la référence. Les réglages de musique/texte.py sont remis tels quels à la sortie."""
    from . import texte
    avant = (texte.INTENSITE, texte.CALLI_MASQUE_SEUL, texte.IDENTITE, texte.ENERGIE)
    texte.INTENSITE, texte.CALLI_MASQUE_SEUL = "calligraphie", True
    try:
        return texte.fichier_ass(chemin, duree, "", "", mots, style_paroles="neon")
    finally:
        texte.INTENSITE, texte.CALLI_MASQUE_SEUL, texte.IDENTITE, texte.ENERGIE = avant


def rendre(decor, masque_mp4: str, profil: dict, ecrire) -> int:
    """`decor(i)` rend l'image i du décor (uint8 RGB 2160×3840). Chaque image composée est passée à `ecrire`.
    La lueur n'est calculée que dans la bande des lettres ; les flous sont gardés tant que le mot ne change pas."""
    md = cv2.VideoCapture(masque_mp4)
    hauteur = COMPO_PX[1]
    marge = int(max(r for r, _ in COUCHES) * 5 + ASSOMBR_RAYON * 5 + 8)
    n, dernier, pre = 0, None, None
    while True:
        ok, mf = md.read()
        if not ok:
            break
        a8 = mf[:, :, 0]
        b = decor(n).astype(np.float32)
        lignes = np.where(a8.max(axis=1) > 8)[0]
        if len(lignes):
            y0, y1 = max(0, int(lignes[0] - marge)), min(hauteur, int(lignes[-1] + marge))
            cle = a8[y0:y1].tobytes()
            if cle != dernier or pre is None:
                pre, dernier = flous(a8[y0:y1].astype(np.float32) / 255.0), cle
            b[y0:y1] = composer(b[y0:y1], a8[y0:y1].astype(np.float32) / 255.0, profil, pre)
        ecrire(np.clip(b, 0, 255).astype(np.uint8))
        n += 1
    md.release()
    return n
