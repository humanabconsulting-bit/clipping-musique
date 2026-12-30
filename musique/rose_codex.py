"""ROSE_BPLUS_CODEX_MASTER_V1 — typographie rose néon officielle de @clipgamebybon4 (validée le 30/12).

Méthode de composition NumPy reproduite fidèlement d'après la référence de Codex (voir docs/ROSE_BPLUS_CODEX_MASTER_V1.md).
Le CHANTIER ESTHÉTIQUE EST TERMINÉ : ne plus modifier les paramètres ci-dessous. L'optimisation ne touche QUE la
performance (bande des paroles + cache des flous), jamais l'apparence : `rendre()` et `rendre_rapide()` donnent une
image identique (voir musique/tests/test_rose_codex.py, non-régression).

Entrées : un décor déjà étalonné « sombre » (2160×3840, SANS texte) et un MASQUE NET des lettres blanches sur noir
(texte.CALLI_MASQUE_SEUL=True, rendu 4320×7680 → Lanczos 2160×3840). Sortie : Lanczos 1080×1920 + BT.709 cohérent.
"""
from __future__ import annotations
import numpy as np, cv2

# ---- PARAMÈTRES VALIDÉS — NE PAS MODIFIER (ROSE_BPLUS_CODEX_MASTER_V1) ----
REFERENCE = "ROSE_BPLUS_CODEX_MASTER_V1"
POLICE = "Monsieur La Doulaise"
POLICE_SHA256 = "dd3e04fbe661a7a70ff87b56b446e57a2605de5659c84d35ef58f4606ee68fad"
COEUR = (255, 128, 191)                 # #FF80BF — cœur des lettres, opaque et net
MASQUE_PX = (4320, 7680)                 # masque typographique généré en 8K puis réduit
COMPO_PX = (2160, 3840)                  # composition du glow en 4K vertical
ASSOMBR_FORCE, ASSOMBR_RAYON = 0.56, 13  # assombrissement local derrière les lettres
COUCHES = ((36, 0.72), (12, 0.74), (4, 0.58))  # (rayon, intensité) : halo extérieur / intermédiaire / intérieur
DIRECTION = (1.0, 0.07, 0.42)            # direction lumineuse rose (screen) en RGB
EXPORT_PX = (1080, 1920)                 # export final
COLORIMETRIE = "bt709"

_GLOW = np.array(DIRECTION, dtype=np.float32)
_COEUR = np.array(COEUR, dtype=np.float32)


def _blurs(alpha: np.ndarray):
    """Flous gaussiens du masque net (coûteux). Ne dépendent QUE du masque → mis en cache par image identique."""
    voile = np.minimum(1.0, cv2.GaussianBlur(alpha, (0, 0), float(ASSOMBR_RAYON)))
    mattes = [np.minimum(1.0, cv2.GaussianBlur(alpha, (0, 0), float(r)) * inten) for r, inten in COUCHES]
    return voile, mattes


def composer(decor_rgb: np.ndarray, alpha: np.ndarray, pre=None) -> np.ndarray:
    """Applique la méthode Codex à UNE image. `decor_rgb` float32 RGB, `alpha` masque net [0,1].
    `pre` = (voile, mattes) déjà calculés pour ce masque (cache) ; sinon calculés ici. Résultat identique."""
    voile, mattes = pre if pre is not None else _blurs(alpha)
    b = decor_rgb * (1.0 - ASSOMBR_FORCE * voile)[:, :, None]          # assombrissement local
    for m in mattes:                                                   # 3 couches lumineuses (screen rose)
        b = b + (255.0 - b) * _GLOW[None, None, :] * m[:, :, None]
    a3 = alpha[:, :, None]
    b = b * (1 - a3) + a3 * _COEUR[None, None, :]                      # cœur net #FF80BF peint
    return b


def _hash(alpha_u8: np.ndarray) -> bytes:
    return alpha_u8.tobytes().__hash__().to_bytes(8, "big", signed=True)


def rendre(decor_mp4: str, masque_mp4: str, ecrire, *, bande=True, cache=True):
    """Lit décor + masque image par image, applique la méthode et passe chaque image (uint8 RGB 2160×3840) à `ecrire`.
    Optimisations (apparence identique) : `bande` ne calcule le glow que dans la bande verticale des lettres (+ marge
    de halo) et recopie le reste du décor ; `cache` réutilise les flous quand le masque ne change pas (mot statique).
    Renvoie le nombre d'images et le nombre de recalculs de flous (pour mesurer le gain)."""
    md, dc = cv2.VideoCapture(masque_mp4), cv2.VideoCapture(decor_mp4)
    H, W = COMPO_PX[1], COMPO_PX[0]
    marge = int(max(r for r, _ in COUCHES) * 5 + ASSOMBR_RAYON * 5 + 8)  # 5σ : queue de halo < 1/255 (aucune dégradation)
    n = recalculs = 0
    dernier_h, pre = None, None
    while True:
        rm, mf = md.read(); rd, df = dc.read()
        if not (rm and rd):
            break
        alpha_u8 = mf[:, :, 0]
        b = cv2.cvtColor(df, cv2.COLOR_BGR2RGB).astype(np.float32)
        if bande:
            lignes = np.where(alpha_u8.max(axis=1) > 8)[0]
            if len(lignes):
                y0 = max(0, int(lignes[0] - marge)); y1 = min(H, int(lignes[-1] + marge))
                alpha = alpha_u8[y0:y1].astype(np.float32) / 255.0
                h = _hash(alpha_u8[y0:y1]) if cache else None
                if cache and h == dernier_h and pre is not None and pre[0].shape == alpha.shape:
                    pass  # mot identique : on réutilise les flous
                else:
                    pre = _blurs(alpha); dernier_h = h; recalculs += 1
                b[y0:y1] = composer(b[y0:y1], alpha, pre)
            # sinon : aucune lettre sur cette image → décor inchangé
        else:
            alpha = alpha_u8.astype(np.float32) / 255.0
            b = composer(b, alpha); recalculs += 1
        ecrire(np.clip(b, 0, 255).astype(np.uint8))
        n += 1
    md.release(); dc.release()
    return n, recalculs
