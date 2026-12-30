"""Non-régression ROSE_BPLUS_CODEX_MASTER_V1 : fige les paramètres validés et vérifie que
l'optimisation (bande) ne change pas l'apparence. Rapide (numpy pur, sans vidéo)."""
import hashlib
from pathlib import Path
import numpy as np
from musique import rose_codex as rc


def test_parametres_figes():
    assert rc.REFERENCE == "ROSE_BPLUS_CODEX_MASTER_V1"
    assert rc.POLICE == "Monsieur La Doulaise"
    assert rc.COEUR == (255, 128, 191)                 # #FF80BF
    assert rc.MASQUE_PX == (4320, 7680) and rc.COMPO_PX == (2160, 3840)
    assert rc.ASSOMBR_FORCE == 0.56 and rc.ASSOMBR_RAYON == 13
    assert rc.COUCHES == ((36, 0.72), (12, 0.74), (4, 0.58))
    assert rc.DIRECTION == (1.0, 0.07, 0.42)
    assert rc.EXPORT_PX == (1080, 1920) and rc.COLORIMETRIE == "bt709"


def test_empreinte_police():
    f = Path(__file__).resolve().parent.parent.parent / "polices" / "MonsieurLaDoulaise-Regular.ttf"
    if f.exists():
        assert hashlib.sha256(f.read_bytes()).hexdigest() == rc.POLICE_SHA256


def test_coeur_peint_exact():
    # là où le masque est plein (alpha=1), le cœur vaut EXACTEMENT #FF80BF, opaque
    decor = np.zeros((40, 40, 3), np.float32) + 20
    alpha = np.ones((40, 40), np.float32)
    out = rc.composer(decor, alpha)
    assert np.allclose(out[20, 20], [255, 128, 191], atol=0.5)


def test_pas_de_blanc_dans_le_rose():
    # une zone de pure lueur (sans cœur) reste ROSE : rouge dominant, vert bas (jamais blanchi)
    decor = np.zeros((60, 60, 3), np.float32)
    alpha = np.zeros((60, 60), np.float32); alpha[28:32, 28:32] = 1.0   # petit noyau -> halo autour
    out = rc.composer(decor, alpha)
    r, g, b = out[20, 30]                                               # pixel dans le halo, hors cœur
    assert r > g and b > g                                              # teinte rose, pas de blanc


def test_optimisation_bande_identique():
    # la bande (lettres au milieu) donne le même résultat que le traitement complet
    rng = np.random.default_rng(0)
    H, W = 900, 300
    decor = rng.uniform(0, 255, (H, W, 3)).astype(np.float32)
    alpha = np.zeros((H, W), np.float32); alpha[430:470, 120:180] = 1.0
    plein = rc.composer(decor.copy(), alpha)
    marge = int(max(r for r, _ in rc.COUCHES) * 5 + rc.ASSOMBR_RAYON * 5 + 8)
    y0, y1 = max(0, 430 - marge), min(H, 470 + marge)
    bande = decor.copy(); bande[y0:y1] = rc.composer(decor[y0:y1].copy(), alpha[y0:y1])
    assert int(np.abs(plein - bande).max()) <= 1                       # aucune dégradation visible
