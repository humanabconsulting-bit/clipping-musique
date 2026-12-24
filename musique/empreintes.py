"""Comparaison hors ligne de sources locales. Aucun accès aux plateformes."""
from __future__ import annotations

import argparse
import json
import struct
import subprocess
from pathlib import Path


def lire(fichier: Path) -> tuple[int, ...]:
    """Chromaprint via FFmpeg. Refuser les flux distants, liens et formats de liste."""
    f = Path(fichier).expanduser()
    if f.is_symlink() or not f.is_file() or f.suffix.lower() not in {
        ".wav", ".m4a", ".flac", ".mp3", ".ogg", ".opus", ".aac", ".aiff",
        ".mp4", ".mov", ".m4v", ".webm", ".mkv"
    }:
        return ()
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
           "-format_whitelist", "wav,flac,mp3,ogg,aac,aiff,mov,mp4,m4a,3gp,3g2,mj2,matroska,webm",
           "-i", str(f.resolve()), "-map", "0:a:0", "-vn", "-t", "600",
           "-ac", "1", "-ar", "11025", "-f", "chromaprint", "-fp_format", "raw", "pipe:1"]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return ()
    if r.returncode or not r.stdout or len(r.stdout) % 4:
        return ()
    return tuple(i[0] for i in struct.iter_unpack("=I", r.stdout))


def comparer(a, b):
    """Décale deux suites de sous-empreintes. Seuils exploratoires, jamais une preuve de droits."""
    court, long = sorted((a, b), key=len)
    if len(court) < 70 or len(set(court)) < 24 or len(set(long)) < 24:
        return {"etat": "INDETERMINE", "raison": "empreinte absente, trop courte ou uniforme"}
    # Comparer la totalité du court en échantillonnant au plus 256 positions.
    pas = (len(court) + 255) // 256
    points = list(enumerate(court))[::pas]
    def distance(k):
        return sum((v ^ long[i+k]).bit_count() for i, v in points)
    decal = min(range(len(long)-len(court)+1), key=distance)
    erreur = distance(decal) / (32 * len(points))
    if erreur <= 0.12:
        etat = "CORRESPONDANCE_PROBABLE"
    elif erreur >= 0.28:
        etat = "NON_RECONNU"
    else:
        etat = "INDETERMINE"
    return {"etat": etat, "distance": round(erreur, 4), "decalage_trames": decal}


def rechercher(reference, dossier, limite=50):
    """Analyser uniquement un dossier explicite, sans écriture ni envoi de fichiers."""
    racine = Path(dossier).expanduser()
    if not racine.is_dir() or racine.is_symlink() or not 1 <= limite <= 200:
        raise ValueError("Dossier ou limite invalide")
    ref = lire(reference)
    if comparer(ref, ref)["etat"] != "CORRESPONDANCE_PROBABLE":
        return {"etat": "REFERENCE_INEXPLOITABLE", "resultats": []}
    candidats = sorted(f for f in racine.iterdir() if not f.name.startswith(".") and
                       not f.is_symlink() and f.is_file() and not f.samefile(reference)
                       and f.suffix.lower() in {".wav",".m4a",".flac",".mp3",".ogg",".opus",".aac",
                                               ".aiff",".mp4",".mov",".m4v",".webm",".mkv"})
    resultats = [{"fichier": f.name, **comparer(ref, lire(f))} for f in candidats[:limite]]
    resultats.sort(key=lambda r: r.get("distance", 1))
    nb = sum(x["etat"] == "CORRESPONDANCE_PROBABLE" for x in resultats)
    return {"etat": "INCOMPLET" if len(candidats)>limite else
            "AMBIGU" if nb>1 else "CANDIDAT" if nb else "AUCUN_CANDIDAT",
            "restants": max(0,len(candidats)-limite), "resultats": resultats}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("reference", type=Path)
    p.add_argument("dossier", type=Path)
    p.add_argument("--limite", type=int, default=50)
    args = p.parse_args()
    print(json.dumps(rechercher(args.reference, args.dossier, args.limite), ensure_ascii=False))
