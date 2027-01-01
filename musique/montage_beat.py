"""Montage « en rythme » pour les modes `son` et `lifestyle` : des plans coupés sur les mesures,
recadrés en 9:16 plein écran, avec de légers zooms (option), et le son du passage par-dessus.

Cadence des coupes selon l'énergie de la mesure : forte → toutes les mesures, moyenne → toutes les
2 mesures, faible → toutes les 4 mesures.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from . import montage
from .analyse_audio import mesures
from .montage import HAUTEUR, IPS, LARGEUR, executer


DROP_COUPE = 0.35        # force minimale d'un drop pour imposer une coupe dessus
ENERGIE_RAFALE = 0.6     # énergie minimale juste après le drop pour couper en demi-mesures
RAFALE_MESURES = 2       # durée de la rafale (en mesures)
RAFALE_MIN = 0.75        # jamais un plan de moins de 0,75 s (illisible)


def coupes(analyse: dict, debut: float, fin: float, pas_max: int = 2) -> list[tuple[float, float, float]]:
    """Segments (debut, fin, energie) RELATIFS au passage, calés sur les mesures."""
    bornes = [t for t in mesures(analyse) if debut - 0.05 <= t <= fin + 0.05]
    if not bornes or bornes[0] > debut + 0.05:
        bornes = [debut] + bornes
    if bornes[-1] < fin - 0.3:
        bornes.append(fin)
    else:
        bornes[-1] = fin
    beats, ener = analyse["beats"], analyse["energie"]

    def energie(a, b):
        v = [ener[i] for i, t in enumerate(beats) if a <= t < b]
        return float(np.mean(v)) if v else 0.5

    # ÉTAPE 7 (23/12) : rythme avancé
    # - une coupe tombe TOUJOURS pile sur un drop (jamais un plan qui « enjambe » le drop) ;
    # - juste après un drop fort, si ça tape : plans d'une demi-mesure pendant 2 mesures (l'explosion), puis normal.
    d = analyse.get("drop") or []
    drops = sorted(beats[k] for k, x in enumerate(d) if x >= DROP_COUPE and debut - 0.1 < beats[k] < fin - 1.0)

    def sur_drop(t):
        return any(abs(t - x) < 0.08 for x in drops)

    segs = []
    i = 0
    while i < len(bornes) - 1:
        e = energie(bornes[i], bornes[min(i + 1, len(bornes) - 1)])
        if sur_drop(bornes[i]) and e >= ENERGIE_RAFALE:
            # demi-mesures (2 temps) pendant RAFALE_MESURES mesures, si chaque plan dure au moins RAFALE_MIN s
            fin_rafale = bornes[min(i + RAFALE_MESURES, len(bornes) - 1)]
            tps = [t for t in beats if bornes[i] - 0.05 <= t < fin_rafale - 0.05][::2] + [fin_rafale]
            if len(tps) > 2 and min(y - x for x, y in zip(tps, tps[1:])) >= RAFALE_MIN:
                for x, y in zip(tps, tps[1:]):
                    segs.append((round(x - debut, 3), round(y - debut, 3), round(energie(x, y), 2)))
                i = min(i + RAFALE_MESURES, len(bornes) - 1)
                continue
        # plans de 1 à 2 mesures (≈ 2 à 5 s, comme l'exemple) : jamais un plan trop long qui ennuie
        pas = min(pas_max, 1 if e >= 0.66 else 2 if e >= 0.33 else 4)
        j = min(i + pas, len(bornes) - 1)
        if bornes[j] - bornes[i] < 1.2 and j < len(bornes) - 1:  # tempo très rapide : au moins 1,2 s par plan
            j += 1
        # un drop entre les deux bornes : on coupe pile dessus
        dedans = [k for k in range(i + 1, j) if sur_drop(bornes[k])]
        if dedans and bornes[dedans[0]] - bornes[i] >= 0.8:
            j = dedans[0]
        segs.append((round(bornes[i] - debut, 3), round(bornes[j] - debut, 3), round(energie(bornes[i], bornes[j]), 2)))
        i = j
    # dernier plan trop court (fin du passage entre deux mesures) : collé au précédent
    if len(segs) >= 2 and segs[-1][1] - segs[-1][0] < 1.0:
        (a0, _, e0), (_, b1, _) = segs[-2], segs[-1]
        segs[-2:] = [(a0, b1, e0)]
    return segs


def rendre_segment(source: Path, depart: float, nb_images: int, sortie: Path, zoom: bool, sens: int,
                   centre: float | None = None, largeur: int = LARGEUR, hauteur: int = HAUTEUR,
                   filtre: str = "", masques: list | None = None, cadre: dict | None = None, suivi: dict | None = None) -> Path:
    """Un plan recadré plein écran 1080×1920, sans son, exactement `nb_images` images.
    `masques` : zones [x, y, l, h] de la SOURCE à effacer avant recadrage (logo d'un créateur qui l'a demandé).
    `centre` : position habituelle du visage (0–1) → le recadrage 9:16 se centre dessus (reacts, anciens clips).
    `cadre` : {x, y, l, h} en parts de la SOURCE, cadrage 9:16 resserré qui écarte un texte incrusté (musique/ecritures.py).
    `suivi` : réglage `cadrage_intelligent` ACTIF préparé par run.py → la fenêtre suit le sujet (musique/cadrage_intelligent.py).
    Absent (défaut), source déjà verticale, `cadre` imposé ou suivi impossible : recadrage habituel, inchangé."""
    if cadre:
        centre = None                   # le cadre choisi est déjà au bon format : plus de recentrage
    x = f"min(max(iw*{centre:.3f}-{largeur // 2},0),iw-{largeur})" if centre is not None else f"(iw-{largeur})/2"
    # Sources de petite taille (WhatsApp, 640×360…) : léger débruitage AVANT agrandissement, puis netteté
    from .montage import infos_video
    petite = min(infos_video(source)["largeur"], infos_video(source)["hauteur"]) < 900
    avant = "hqdn3d=1.5:1.5:4:4," if petite else ""
    apres = ",unsharp=5:5:0.7:5:5:0.0" if petite else ""
    avant = "".join(f"delogo=x={int(x)}:y={int(y)}:w={int(l)}:h={int(h)}," for x, y, l, h in (masques or [])) + avant
    if cadre:
        avant += (f"crop=trunc(iw*{float(cadre['l']):.4f}/2)*2:trunc(ih*{float(cadre['h']):.4f}/2)*2:"
                  f"iw*{float(cadre['x']):.4f}:ih*{float(cadre['y']):.4f},")
    fill = (f"{avant}scale={largeur}:{hauteur}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={largeur}:{hauteur}:'{x}':'(ih-{hauteur})/2'{apres},setsar=1,fps={IPS}"
            + (f",{filtre}" if filtre else ""))   # 28/12 : réglage propre au plan (ex. artiste éclairci)
    if suivi and not cadre:
        try:
            from . import cadrage_intelligent
            info = infos_video(source)
            plan = cadrage_intelligent.pour_segment(source, depart, nb_images / IPS, suivi, centre, largeur / hauteur,
                                                    info["largeur"], info["hauteur"])
            if plan:
                return cadrage_intelligent.rendre(source, depart, nb_images, sortie, plan, largeur, hauteur, avant, apres, filtre)
        except Exception as e:  # noqa: BLE001 - le suivi ne doit jamais faire échouer un montage : recadrage habituel
            if isinstance(suivi.get("journal"), list):
                suivi["journal"].append({"source": Path(source).name, "depart": round(depart, 3), "erreur": f"{type(e).__name__}: {str(e)[:120]}"})
    if zoom and not petite:                     # pas de zoom sur une source en définition réduite
        z = f"1+0.06*on/{max(nb_images, 1)}" if sens > 0 else f"1.06-0.06*on/{max(nb_images, 1)}"
        fill += (f",zoompan=z='{z}':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={largeur}x{hauteur}:fps={IPS}")
    # -stream_loop : si le plan est trop court, il reboucle au lieu de figer
    executer(["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-ss", f"{depart:.3f}", "-i", str(source),
              "-vf", fill, "-frames:v", str(nb_images), "-an", *montage.OPTIONS_INTERMEDIAIRES, str(sortie)])
    return sortie


def images_sur_le_beat(choix: list[dict], chemins: list[Path], segs: list[tuple[float, float, float]],
                       dossier: Path, zoom: bool = True, largeur: int = LARGEUR, hauteur: int = HAUTEUR,
                       fondu: float = 0.0) -> Path:
    """Vidéo muette des plans coupés sur les mesures (taille largeur × hauteur).
    `fondu` (s) : fondu enchaîné court au début de chaque nouveau plan (0 = coupe sèche). Le nouveau plan
    commence à apparaître pile sur la mesure ; la durée totale reste exacte (calée sur le son).
    Des segments qui se suivent dans la MÊME vidéo au même moment (mode base) sont rendus d'un seul tenant."""
    dossier.mkdir(parents=True, exist_ok=True)
    groupes = []  # [debut_image, fin_image, choix, chemin, k]
    for k, ((a, b, _), c, src) in enumerate(zip(segs, choix, chemins)):
        i0, i1 = int(round(a * IPS)), int(round(b * IPS))  # cumul exact : pas de décalage avec le beat
        if i1 <= i0:
            continue
        if groupes:
            g = groupes[-1]
            pc = g[2]
            if (pc["nom"] == c["nom"] and pc.get("origine") == "base" and c.get("origine") == "base"
                    and abs(pc["depart"] + (g[1] - g[0]) / IPS - c["depart"]) < 0.08):
                g[1] = i1
                continue
        groupes.append([i0, i1, c, src, k])
    t = int(round(fondu * IPS)) if fondu > 0 else 0
    morceaux, longueurs = [], []
    for n, (i0, i1, c, src, k) in enumerate(groupes):
        nb = i1 - i0
        extra = t if (t and n < len(groupes) - 1) else 0
        morceaux.append(rendre_segment(src, c["depart"] + (c["plan"].get("debut") or 0.0), nb + extra, dossier / f"seg{k:03d}.mp4", zoom,
                                       1 if k % 2 == 0 else -1, c["plan"].get("centre_visage"), largeur, hauteur,
                                       c.get("filtre", ""), c.get("masques"), c.get("cadre"), c.get("suivi")))
        longueurs.append(nb)
    images = dossier / "images.mp4"
    if not t or len(morceaux) == 1:
        liste = dossier / "liste.txt"
        liste.write_text("".join(f"file '{m.resolve()}'\n" for m in morceaux), encoding="utf-8")
        executer(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(liste),
                  "-c", "copy", str(images)])
        return images
    entrees, f = [], []
    for n, m in enumerate(morceaux):
        entrees += ["-i", str(m)]
        f.append(f"[{n}:v]settb=AVTB,fps={IPS},setpts=PTS-STARTPTS[s{n}]")
    prec, cumul = "s0", 0
    for n in range(1, len(morceaux)):
        cumul += longueurs[n - 1]
        sortie = f"x{n}"
        f.append(f"[{prec}][s{n}]xfade=transition=fade:duration={t / IPS:.4f}:offset={cumul / IPS:.4f}[{sortie}]")
        prec = sortie
    executer(["ffmpeg", "-y", "-loglevel", "error", *entrees, "-filter_complex", ";".join(f), "-map", f"[{prec}]",
              *montage.OPTIONS_INTERMEDIAIRES, str(images)])
    return images


def monter(choix: list[dict], chemins: list[Path], segs: list[tuple[float, float, float]], audio: Path,
           ass: Path, sortie: Path, dossier: Path, zoom: bool = True, etalonnage: str = "",
           fondu: float = 0.0, glow: str = "", masque_ass: Path | None = None) -> Path:
    images = images_sur_le_beat(choix, chemins, segs, dossier, zoom, fondu=fondu)
    duree = segs[-1][1]
    # Interrupteur rose (par défaut OFF). `glow == "codex"` + masque fourni → composition NumPy
    # ROSE_BPLUS_CODEX_MASTER_V1 (décor sans texte + masque + glow) au lieu de la gravure libass.
    if glow == "codex" and masque_ass is not None:
        montage.rendu_rose(images, masque_ass, etalonnage, audio, sortie, duree, dossier)
        return sortie
    executer(["ffmpeg", "-y", "-loglevel", "error", "-i", str(images), "-i", str(audio),
              "-filter_complex", f"[0:v]{montage.sous_titres(ass, etalonnage)}[v]", "-map", "[v]", "-map", "1:a",
              "-t", f"{duree:.3f}", "-af", "afade=t=out:st=" + f"{max(duree - 0.4, 0):.2f}" + ":d=0.4",
              *montage.options_encodage(duree), str(sortie)])
    return sortie
