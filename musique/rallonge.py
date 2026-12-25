"""Rallonge intelligente d'une vidéo trop courte (demande du propriétaire, 25/12).

Les vidéos des bibliothèques 2424 font souvent 29 s, juste sous notre règle de 30–45 s. Au lieu de les refuser :
  - la vidéo est gardée EN ENTIER jusqu'au dernier temps fort (coupe sur le beat) ;
  - un plan LIFESTYLE de la banque générale est collé à la suite, le plus proche visuellement de la fin
    (luminosité), en bonne qualité, pas utilisé dans les dernières vidéos ;
  - le son continue en reprenant la ou les dernières mesures du morceau, calées sur le tempo (fondu enchaîné
    très court au raccord, fondu de sortie à la fin) : pas de silence, pas de ralenti ;
  - la rallonge reste courte (MAX_RALLONGE) : au-delà il faut le morceau complet.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

MAX_RALLONGE = 12.0      # secondes ajoutées au plus
MARGE = 2.0              # on vise dmin + MARGE (ex. 32 s pour un minimum de 30 s)
SR = 44100


def a_rallonger(duree: float, dmin: float) -> bool:
    return duree < dmin + 1 and dmin + MARGE - duree <= MAX_RALLONGE


def a_rallonger_ou_assez(duree: float, dmin: float) -> bool:
    """Utilisable comme base : déjà assez longue, ou assez proche pour être rallongée."""
    return duree >= dmin + 1 or a_rallonger(duree, dmin)


def mesures_a_reprendre(beats: list[float], fin: float, manque: float, temps_par_mesure: int = 4):
    """(debut, coupe) : la coupe tombe sur le dernier temps avant `fin` ; on reprend autant de mesures ENTIÈRES
    (en remontant depuis la coupe) qu'il faut pour couvrir `manque` secondes. None si le tempo est introuvable."""
    b = [t for t in beats if t <= fin - 0.05]
    if len(b) < temps_par_mesure + 1:
        return None
    coupe = b[-1]
    mesure = (b[-1] - b[-1 - temps_par_mesure])
    if mesure <= 0.5:
        return None
    n = 1
    while n * mesure < manque and len(b) > n * temps_par_mesure + temps_par_mesure:
        n += 1
    debut = b[-1 - n * temps_par_mesure]
    return debut, coupe


def choisir_plan(plans: list[dict], luminosite_fin: float | None, recents: dict, besoin: float) -> dict | None:
    """Plan lifestyle le plus adapté : assez long, vertical, meilleure qualité, proche en luminosité, peu utilisé."""
    rang = {"hd": 0, "normal": 1, "reduit": 2}
    ok = [p for p in plans if p.get("duree", 0) >= besoin + 0.3 and p.get("palier", "normal") in rang]
    if not ok:
        return None

    def score(p):
        lum = abs((p.get("luminosite") if p.get("luminosite") is not None else 0.4) - (luminosite_fin or 0.3))
        return (recents.get(p["nom"], 0), rang.get(p.get("palier", "normal"), 2),
                0 if p.get("orientation") == "vertical" else 1, round(lum, 2), p["nom"])
    return min(ok, key=score)


def luminosite_fin(video: Path, t: float) -> float | None:
    """Luminosité moyenne (0–1) de l'image à `t` secondes."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", "scale=32:32,format=gray", "-f", "rawvideo", "-"], capture_output=True)
    return (sum(r.stdout) / len(r.stdout) / 255) if r.returncode == 0 and r.stdout else None


def son_rallonge(source: Path, sortie: Path, debut: float, coupe: float, cible: float) -> float:
    """Écrit le son : morceau jusqu'à `coupe`, puis les mesures [debut, coupe] reprises jusqu'à `cible` s."""
    import librosa
    import numpy as np
    import soundfile as sf
    brut = sortie.with_name("rallonge_source.wav")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(source), "-vn", "-ac", "2", "-ar", str(SR), str(brut)],
                   check=True)
    y, sr = librosa.load(str(brut), sr=SR, mono=False)
    if y.ndim == 1:
        y = y[None, :]
    a, c = int(debut * sr), int(coupe * sr)
    corps, boucle = y[:, :c], y[:, a:c]
    xf = int(0.03 * sr)                      # 30 ms de fondu enchaîné au raccord
    morceaux = [corps]
    total = corps.shape[1]
    while total < cible * sr:
        b = boucle.copy()
        fondu = np.linspace(0, 1, xf)
        morceaux[-1][:, -xf:] = morceaux[-1][:, -xf:] * fondu[::-1] + b[:, :xf] * fondu
        morceaux.append(b[:, xf:])
        total += b.shape[1] - xf
    son = np.concatenate(morceaux, axis=1)[:, : int(cible * sr)]
    sortie_fondu = int(1.5 * sr)
    son[:, -sortie_fondu:] *= np.linspace(1, 0, sortie_fondu)
    sf.write(str(sortie), son.T, sr)
    return son.shape[1] / sr


def rallonger(source: Path, info: dict, dmin: float, plan: Path, beats: list[float], dossier: Path,
              debut_plan: float = 0.0) -> tuple[Path, dict]:
    """Construit <source>_rallonge.mp4 (image : source jusqu'à la coupe + plan lifestyle ; son : voir son_rallonge)."""
    cible = dmin + MARGE
    m = mesures_a_reprendre(beats, info["duree"], cible - info["duree"])
    if not m:
        raise ValueError("tempo introuvable : rallonge impossible")
    debut, coupe = m
    wav = dossier / "rallonge.wav"
    total = son_rallonge(source, wav, debut, coupe, cible)
    queue = total - coupe
    larg, haut, fps = info["largeur"], info["hauteur"], round(info.get("ips") or 30)
    sortie = dossier / f"{source.stem}_rallonge.mp4"
    filtre = (f"[0:v]trim=0:{coupe:.3f},setpts=PTS-STARTPTS,fps={fps},scale={larg}:{haut},setsar=1[a];"
              f"[1:v]trim=0:{queue:.3f},setpts=PTS-STARTPTS,fps={fps},"
              f"scale={larg}:{haut}:force_original_aspect_ratio=increase,crop={larg}:{haut},setsar=1[b];"
              f"[a][b]concat=n=2:v=1:a=0[v]")
    from . import montage
    montage.executer(["ffmpeg", "-y", "-loglevel", "error", "-i", str(source), "-ss", f"{debut_plan:.3f}", "-i", str(plan), "-i", str(wav),
                      "-filter_complex", filtre, "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-crf", "16",
                      "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", "-shortest",
                      str(sortie)])
    return sortie, {"coupe": round(coupe, 2), "mesures_reprises": [round(debut, 2), round(coupe, 2)],
                    "duree": round(total, 2), "plan": plan.name}
