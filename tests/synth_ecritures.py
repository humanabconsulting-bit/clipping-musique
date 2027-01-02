"""Vidéos SYNTHÉTIQUES pour les essais de `musique.ecritures` (aucune vidéo réelle, rien de téléchargé).

Un décor dessiné (nuages de couleur, immeubles à fenêtres, lignes, disques) est filmé par une caméra qui se déplace ;
les textes « du décor » sont peints DANS le décor (ils bougent avec la caméra), les textes « incrustés » sont posés sur
l'image finale. Les images sont encodées par ffmpeg (libx264). Tout est déterministe (graine).
"""
from __future__ import annotations

import math
import subprocess
from pathlib import Path

import numpy as np

POLICES = Path(__file__).resolve().parent.parent / "polices"
GRASSE = POLICES / "Montserrat-Black.ttf"
NORMALE = POLICES / "Kanit-SemiBold.ttf"


def _decor(rng: np.random.Generator, l: int, h: int, textes: list[dict]) -> np.ndarray:
    import cv2
    petit = rng.integers(20, 200, (h // 40 + 2, l // 40 + 2, 3), dtype=np.uint8)
    img = cv2.GaussianBlur(cv2.resize(petit, (l, h), interpolation=cv2.INTER_CUBIC), (0, 0), 9)
    for _ in range(14):                                     # immeubles, certains avec une grille de fenêtres
        x, y = int(rng.integers(0, l - 60)), int(rng.integers(0, h - 60))
        w, hh = int(rng.integers(60, l // 3)), int(rng.integers(60, h // 3))
        c = [int(v) for v in rng.integers(10, 230, 3)]
        cv2.rectangle(img, (x, y), (x + w, y + hh), c, -1)
        if rng.random() < 0.6:
            pas = int(rng.integers(14, 30))
            for yy in range(y + 6, y + hh - pas, pas):
                for xx in range(x + 6, x + w - pas, pas):
                    if rng.random() < 0.8:
                        v = int(rng.integers(40, 255))
                        cv2.rectangle(img, (xx, yy), (xx + pas // 2, yy + pas // 2), (v, v, max(v - 30, 0)), -1)
    for _ in range(10):
        p = [(int(rng.integers(0, l)), int(rng.integers(0, h))) for _ in range(2)]
        cv2.line(img, p[0], p[1], [int(v) for v in rng.integers(0, 255, 3)], int(rng.integers(1, 5)))
    for _ in range(8):
        cv2.circle(img, (int(rng.integers(0, l)), int(rng.integers(0, h))), int(rng.integers(8, 70)),
                   [int(v) for v in rng.integers(0, 255, 3)], -1)
    for t in textes:                                        # enseignes, panneaux : dans le décor
        img = _ecrire(img, t["texte"], t["x"] * l, t["y"] * h, t["taille"] * h / 2, t.get("couleur", (240, 240, 240)),
                      t.get("police", NORMALE), fond=t.get("fond"))
    return cv2.GaussianBlur(img, (0, 0), 0.7)


def _ecrire(img: np.ndarray, texte: str, cx: float, cy: float, taille: float, couleur=(255, 255, 255), police: Path = GRASSE,
            contour: bool = False, fond=None) -> np.ndarray:
    """Texte centré en (cx, cy) px, hauteur de police `taille` px (couleurs BGR)."""
    from PIL import Image, ImageDraw, ImageFont
    im = Image.fromarray(img[:, :, ::-1].copy())
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(str(police), max(6, int(round(taille))))
    x0, y0, x1, y1 = d.textbbox((0, 0), texte, font=f)
    x, y = cx - (x1 - x0) / 2 - x0, cy - (y1 - y0) / 2 - y0
    if fond is not None:
        d.rectangle([x + x0 - 8, y + y0 - 6, x + x1 + 8, y + y1 + 6], fill=tuple(fond[::-1]))
    d.text((x, y), texte, font=f, fill=tuple(couleur[::-1]), stroke_width=2 if contour else 0, stroke_fill=(0, 0, 0))
    return np.asarray(im)[:, :, ::-1].copy()


def fabriquer(chemin: Path, *, largeur: int = 360, hauteur: int = 640, duree: float = 8.0, ips: int = 12, graine: int = 1,
              camera: str = "mobile", incrustes: list[dict] | None = None, decor: list[dict] | None = None) -> Path:
    """`incrustes` : [{texte, t0, t1, x, y, taille, couleur, contour, police, anim, mots, pas}] — x, y, taille en parts de l'image
    finale ; `anim` = "glisse" (traverse l'écran) ou "zoom" ; `mots` + `pas` : le texte change toutes les `pas` secondes.
    `decor` : [{texte, x, y, taille, couleur, fond}] en parts du DÉCOR (deux fois plus grand que l'image).
    `camera` : "mobile" (panoramique), "fixe" (trépied, seul le grain bouge), "coupes" (mobile + changement de plan toutes les 2 s)."""
    rng = np.random.default_rng(graine)
    L, H = largeur * 2, hauteur * 2
    scene = _decor(rng, L, H, decor or [])
    proc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{largeur}x{hauteur}",
                             "-r", str(ips), "-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p",
                             str(chemin)], stdin=subprocess.PIPE)
    for k in range(int(round(duree * ips))):
        t = k / ips
        if camera == "fixe":
            ox, oy = largeur // 2, hauteur // 2
        else:
            saut = (int(t // 2) * 0.37) % 1 if camera == "coupes" else 0.0
            ox = int((0.5 + 0.45 * math.sin(0.9 * t + 6.28 * saut)) * (L - largeur))
            oy = int((0.5 + 0.40 * math.sin(0.55 * t + 1.0 + 6.28 * saut)) * (H - hauteur))
        img = scene[oy:oy + hauteur, ox:ox + largeur].astype(np.int16)
        img = np.clip(img + rng.normal(0, 2.0, img.shape), 0, 255).astype(np.uint8)
        for o in incrustes or []:
            if not o.get("t0", 0) <= t < o.get("t1", duree):
                continue
            texte, x, y, taille = o["texte"], o.get("x", 0.5), o.get("y", 0.5), o.get("taille", 0.06)
            if o.get("mots"):
                texte = o["mots"][int((t - o.get("t0", 0)) / o.get("pas", 0.5)) % len(o["mots"])]
            a = (t - o.get("t0", 0)) / max(o.get("t1", duree) - o.get("t0", 0), 1e-6)
            if o.get("anim") == "glisse":
                x = -0.2 + 1.4 * ((a * 2) % 1)
            elif o.get("anim") == "zoom":
                taille = taille * (0.6 + 0.9 * ((a * 2) % 1))
            img = _ecrire(img, texte, x * largeur, y * hauteur, taille * hauteur, o.get("couleur", (255, 255, 255)),
                          o.get("police", GRASSE), o.get("contour", False))
        proc.stdin.write(img.tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg : encodage de la vidéo d'essai impossible")
    return chemin


# Jeu d'essai commun aux tests et à la mesure du coût. attendu = intervalles (s) où une écriture gênante est incrustée ;
# `doit` : "exclure" (au moins 70 % de l'intervalle exclu), "rien" (aucune exclusion), "garder" (discret / décor / hors cadre).
MOTS = ["Dans", "la", "ville", "ce", "soir", "on", "avance", "sans", "bruit", "vers", "demain", "encore"]
PHRASES = ["je te l'avais dit hier", "on repart demain matin", "rien ne change ici", "tout le monde le sait"]


def jeu(graines=(1, 2, 3)) -> list[dict]:
    cas = []
    for g in graines:
        cas += [
            dict(nom=f"sans_texte_mobile_{g}", doit="rien", graine=g),
            dict(nom=f"sans_texte_fixe_{g}", doit="rien", graine=g, camera="fixe"),
            dict(nom=f"sans_texte_coupes_{g}", doit="rien", graine=g, camera="coupes"),
            dict(nom=f"titre_centre_{g}", doit="exclure", attendu=[(0.0, 3.5)], raison="titre", graine=g,
                 incrustes=[dict(texte="TITRE DU MORCEAU", t0=0, t1=3.5, y=0.5, taille=0.05)]),
            dict(nom=f"titre_centre_fixe_{g}", doit="exclure", attendu=[(2.0, 6.0)], raison="titre", graine=g, camera="fixe",
                 incrustes=[dict(texte="Nom Du Titre", t0=2, t1=6, y=0.48, taille=0.06, contour=True)]),
            dict(nom=f"sous_titres_{g}", doit="exclure", attendu=[(2.0, 7.0)], raison="sous-titres", graine=g,
                 incrustes=[dict(texte="", mots=PHRASES, pas=1.25, t0=2, t1=7, y=0.82, taille=0.032, police=NORMALE, contour=True)]),
            dict(nom=f"paroles_incrustees_{g}", doit="exclure", attendu=[(3.0, 8.0)], raison="paroles", graine=g,
                 incrustes=[dict(texte="", mots=MOTS, pas=0.5, t0=3, t1=8, y=0.5, taille=0.07, couleur=(213, 182, 255))]),
            dict(nom=f"promo_haut_{g}", doit="exclure", attendu=[(4.0, 8.0)], raison="surimpression", graine=g,
                 incrustes=[dict(texte="NOUVEL ALBUM", t0=4, t1=8, y=0.2, taille=0.06, couleur=(40, 230, 255))]),
            dict(nom=f"texte_anime_{g}", doit="exclure", attendu=[(1.0, 7.0)], raison="anim", graine=g,
                 incrustes=[dict(texte="DISPONIBLE", t0=1, t1=7, y=0.45, taille=0.06, anim="glisse")]),
            dict(nom=f"filigrane_coin_{g}", doit="garder", graine=g,
                 incrustes=[dict(texte="@chaine", t0=0, t1=8, x=0.84, y=0.965, taille=0.018, police=NORMALE)]),
            dict(nom=f"decor_mobile_{g}", doit="garder", graine=g,
                 decor=[dict(texte="BOULANGERIE", x=0.5, y=0.5, taille=0.05, fond=(30, 40, 150)),
                        dict(texte="RUE DU PONT", x=0.3, y=0.3, taille=0.03, fond=(140, 60, 20)),
                        dict(texte="CAFE", x=0.7, y=0.65, taille=0.06, couleur=(20, 20, 20), fond=(220, 220, 220))]),
            dict(nom=f"horizontal_texte_au_bord_{g}", doit="garder", graine=g, largeur=640, hauteur=360,
                 incrustes=[dict(texte="EPISODE 4", t0=0, t1=8, x=0.12, y=0.5, taille=0.09)]),
            dict(nom=f"horizontal_titre_centre_{g}", doit="exclure", attendu=[(0.0, 4.0)], raison="titre", graine=g, largeur=640,
                 hauteur=360, incrustes=[dict(texte="TITRE", t0=0, t1=4, x=0.5, y=0.5, taille=0.12)]),
        ]
    return cas


CALLI = POLICES / "MonsieurLaDoulaise-Regular.ttf"


def jeu_difficile(graines=(1,)) -> list[dict]:
    """Cas plus durs, gardés à part : ils servent à MESURER les limites, pas à régler la méthode."""
    cas = []
    for g in graines:
        cas += [
            dict(nom=f"d_titre_peu_contraste_{g}", doit="exclure", attendu=[(1.0, 6.0)], raison="titre", graine=g,
                 incrustes=[dict(texte="Titre Discret", t0=1, t1=6, y=0.5, taille=0.05, couleur=(150, 150, 150))]),
            dict(nom=f"d_paroles_calligraphie_{g}", doit="exclure", attendu=[(2.0, 7.0)], raison="paroles", graine=g,
                 incrustes=[dict(texte="", mots=["Amour", "Toujours", "Demain", "Lumiere"], pas=0.75, t0=2, t1=7, y=0.5,
                                 taille=0.11, couleur=(213, 182, 255), police=CALLI)]),
            dict(nom=f"d_texte_zoom_{g}", doit="exclure", attendu=[(1.0, 7.0)], raison="anim", graine=g,
                 incrustes=[dict(texte="EXCLU", t0=1, t1=7, y=0.5, taille=0.07, anim="zoom")]),
            dict(nom=f"d_sous_titres_fixe_{g}", doit="exclure", attendu=[(2.0, 7.0)], raison="sous-titres", graine=g, camera="fixe",
                 incrustes=[dict(texte="", mots=PHRASES, pas=1.25, t0=2, t1=7, y=0.82, taille=0.032, police=NORMALE, contour=True)]),
            dict(nom=f"d_titre_tout_le_plan_fixe_{g}", doit="exclure", attendu=[(0.0, 8.0)], raison="titre", graine=g, camera="fixe",
                 incrustes=[dict(texte="TITRE PERMANENT", t0=0, t1=8, y=0.5, taille=0.05)]),
            dict(nom=f"d_titre_coupes_{g}", doit="exclure", attendu=[(0.0, 8.0)], raison="titre", graine=g, camera="coupes",
                 incrustes=[dict(texte="NOM ARTISTE", t0=0, t1=8, y=0.45, taille=0.055)]),
            dict(nom=f"d_horizontal_sous_titres_{g}", doit="exclure", attendu=[(1.0, 7.0)], raison="sous-titres", graine=g,
                 largeur=640, hauteur=360,
                 incrustes=[dict(texte="", mots=["oui je sais", "on y va", "pas ce soir"], pas=1.5, t0=1, t1=7, x=0.5, y=0.88,
                                 taille=0.06, police=NORMALE, contour=True)]),
            dict(nom=f"d_decor_fixe_{g}", doit="garder", graine=g, camera="fixe",
                 decor=[dict(texte="PHARMACIE", x=0.5, y=0.5, taille=0.05, fond=(40, 120, 30))]),
            dict(nom=f"d_decor_petit_mobile_{g}", doit="garder", graine=g,
                 decor=[dict(texte="sortie de secours", x=0.45, y=0.5, taille=0.025, fond=(20, 20, 20)),
                        dict(texte="STOP", x=0.6, y=0.4, taille=0.04, fond=(20, 20, 200))]),
            dict(nom=f"d_filigrane_haut_{g}", doit="garder", graine=g, camera="coupes",
                 incrustes=[dict(texte="chaine.tv", t0=0, t1=8, x=0.15, y=0.04, taille=0.02, police=NORMALE)]),
        ]
    return cas


def fabriquer_cas(cas: dict, dossier: Path, **plus) -> Path:
    champs = {k: v for k, v in cas.items() if k in ("graine", "camera", "incrustes", "decor", "largeur", "hauteur")}
    return fabriquer(Path(dossier) / f"{cas['nom']}.mp4", **{**champs, **plus})
