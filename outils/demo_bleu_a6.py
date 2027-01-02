"""Démonstration du style BLEU_A6 (écriture du compte orange, en bleu) à côté de l'orange A6 de référence.
Mots neutres, décor sombre synthétique, aucun son réel, aucune donnée. Ne publie rien, ne change aucun réglage.

  python3 outils/demo_bleu_a6.py <dossier de sortie> [--duree 7]
Sorties : ORANGE_A6_REFERENCE.mp4 + une vidéo par teinte (1080×1920, encodage maître), une image par variante,
et planche_orange_bleus.png (orange puis les trois bleus, côte à côte, même instant).
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from musique import bleu_a6, montage  # noqa: E402

MOTS = [("Lumière", 0.30, 1.00), ("du", 1.10, 1.25), ("matin", 1.25, 1.95), ("Horizon", 2.15, 2.95),
        ("sur", 3.05, 3.20), ("la", 3.20, 3.32), ("mer", 3.32, 3.95), ("Silence", 4.15, 4.95), ("Étoile", 5.15, 5.85),
        ("Voyage", 6.05, 6.75)]
INSTANT = 4.60          # image fixe : un mot fort (en couleur) bien installé


def decor(chemin: Path, duree: float) -> None:
    """Décor sombre neutre 1080×1920 (dégradé nuit + deux lueurs lentes), sans texte."""
    import cv2
    L, H = montage.LARGEUR, montage.HAUTEUR
    y, x = np.mgrid[0:H:8, 0:L:8].astype(np.float32)
    base = np.stack([14 + 10 * y / H, 16 + 12 * y / H, 22 + 16 * y / H], axis=-1)
    proc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{L}x{H}",
                             "-r", str(montage.IPS), "-i", "pipe:0", "-an", *montage.OPTIONS_INTERMEDIAIRES, str(chemin)],
                            stdin=subprocess.PIPE)
    for i in range(int(round(duree * montage.IPS))):
        t, img = i / montage.IPS, base.copy()
        for cx, cy, r, coul, v in ((0.30, 0.35, 0.28, (46, 40, 34), 0.015), (0.72, 0.62, 0.34, (30, 34, 44), -0.011)):
            d = ((x / L - cx - v * t) ** 2 + (y / H - cy + v * t) ** 2) / r ** 2
            img += np.exp(-d)[:, :, None] * np.array(coul, dtype=np.float32)
        proc.stdin.write(cv2.resize(np.clip(img, 0, 255).astype(np.uint8), (L, H), interpolation=cv2.INTER_CUBIC).tobytes())
    proc.stdin.close()
    proc.wait()


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("dossier")
    p.add_argument("--duree", type=float, default=7.0)
    a = p.parse_args(argv)
    d = Path(a.dossier)
    d.mkdir(parents=True, exist_ok=True)
    mots = [{"mot": m, "debut": t0, "fin": t1} for m, t0, t1 in MOTS if t0 < a.duree]
    fond = d / "decor.mp4"
    decor(fond, a.duree)
    images = []
    for nom, teinte in [("ORANGE_A6_REFERENCE", None)] + [(n, n) for n in bleu_a6.TEINTES]:
        ass = bleu_a6.fichier_ass(d / f"{nom}.ass", a.duree, mots, teinte)
        sortie = d / f"{nom}.mp4"
        # même incrustation que la production : libass, texte dessiné en double résolution (montage.sous_titres)
        montage.executer(["ffmpeg", "-y", "-loglevel", "error", "-i", str(fond), "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                          "-vf", montage.sous_titres(ass), "-map", "0:v", "-map", "1:a", "-t", f"{a.duree:.3f}",
                          *montage.options_encodage(a.duree), str(sortie)])
        img = d / f"{nom}.png"
        montage.executer(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{INSTANT:.2f}", "-i", str(sortie), "-frames:v", "1", str(img)])
        images.append(img)
        ass.unlink()
        print(f"{nom} → {sortie.name}")
    montage.executer(["ffmpeg", "-y", "-loglevel", "error", *[x for i in images for x in ("-i", str(i))],
                      "-filter_complex", f"hstack=inputs={len(images)}", str(d / "planche_orange_bleus.png")])
    fond.unlink()
    return 0


if __name__ == "__main__":
    sys.exit(main())
