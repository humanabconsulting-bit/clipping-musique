"""Démonstration de la typographie bleue (chantier 6). Mots neutres sur un décor sombre synthétique : aucune
parole réelle, aucun son, aucune donnée. Ne touche à aucun réglage et ne publie rien.

  python3 outils/demo_typo_bleue.py <dossier de sortie> [--duree 7]
Par variante : <nom>.mp4 (1080×1920, encodage maître) + <nom>_<n>.png (images pleine résolution tirées du fichier).
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from musique import bleu_codex, montage  # noqa: E402

MOTS = [("Lumière", 0.30, 1.00), ("du", 1.10, 1.25), ("matin", 1.25, 1.95), ("Horizon", 2.15, 2.95),
        ("Océan", 3.15, 3.95), ("Silence", 4.15, 4.95), ("Étoile", 5.15, 5.85), ("Voyage", 6.05, 6.75)]
IMAGES = (0.75, 2.60, 4.60)          # instants des images fixes (un mot bien installé à l'écran)


def decor(largeur: int, hauteur: int):
    """Décor sombre neutre : dégradé gris-bleu nuit + deux lueurs douces qui dérivent lentement."""
    y, x = np.mgrid[0:hauteur:8, 0:largeur:8].astype(np.float32)          # calculé en petit puis agrandi (décor flou)
    base = np.stack([14 + 10 * y / hauteur, 16 + 12 * y / hauteur, 22 + 16 * y / hauteur], axis=-1)

    def image(i: int) -> np.ndarray:
        import cv2
        t = i / montage.IPS
        img = base.copy()
        for cx, cy, r, coul, v in ((0.30, 0.35, 0.28, (46, 40, 34), 0.015), (0.72, 0.62, 0.34, (30, 34, 44), -0.011)):
            d = ((x / largeur - cx - v * t) ** 2 + (y / hauteur - cy + v * t) ** 2) / r ** 2
            img += np.exp(-d)[:, :, None] * np.array(coul, dtype=np.float32)
        return cv2.resize(np.clip(img, 0, 255).astype(np.uint8), (largeur, hauteur), interpolation=cv2.INTER_CUBIC)
    return image


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("dossier")
    p.add_argument("--duree", type=float, default=7.0)
    a = p.parse_args(argv)
    d = Path(a.dossier)
    d.mkdir(parents=True, exist_ok=True)
    largeur, hauteur = bleu_codex.COMPO_PX
    ml, mh = bleu_codex.MASQUE_PX
    mots = [{"mot": m, "debut": t0, "fin": t1} for m, t0, t1 in MOTS if t0 < a.duree]
    ass = bleu_codex.masque_ass(d / "masque.ass", a.duree, mots)
    masque = d / "masque.mp4"
    montage.executer(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                      "-i", f"color=black:s={ml}x{mh}:r={montage.IPS}:d={a.duree:.3f}",
                      "-vf", (f"subtitles='{montage.chemin_ass(ass)}':fontsdir='{montage.chemin_ass(montage.POLICES)}',"
                              f"scale={largeur}:{hauteur}:flags=lanczos"),
                      "-an", *montage.OPTIONS_INTERMEDIAIRES, str(masque)])
    fond = decor(largeur, hauteur)
    for nom, profil in bleu_codex.PROFILS.items():
        sortie = d / f"{nom}.mp4"
        proc = subprocess.Popen(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{largeur}x{hauteur}", "-r", str(montage.IPS), "-i", "pipe:0",
             "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
             "-vf", f"scale={bleu_codex.EXPORT_PX[0]}:{bleu_codex.EXPORT_PX[1]}:flags=lanczos,format=yuv420p,setsar=1",
             "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
             "-map", "0:v", "-map", "1:a", "-t", f"{a.duree:.3f}", *montage.options_encodage(a.duree), str(sortie)],
            stdin=subprocess.PIPE)
        try:
            n = bleu_codex.rendre(fond, str(masque), profil, lambda f: proc.stdin.write(f.tobytes()))
        finally:
            proc.stdin.close()
            proc.wait()
        for k, t in enumerate(IMAGES, start=1):
            if t < a.duree:
                montage.executer(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(sortie),
                                  "-frames:v", "1", str(d / f"{nom}_{k}.png")])
        print(f"{nom} : {n} images → {sortie.name} ({profil['hexa']})")
    masque.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
