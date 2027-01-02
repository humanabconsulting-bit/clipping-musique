"""Écritures déjà présentes dans une vidéo source (règle du propriétaire, 01/01/2027) : nos paroles ne se posent jamais sur
un texte incrusté. L'analyse se fait PAR SÉQUENCE : une vidéo n'est pas rejetée parce que certains passages portent du texte.

Méthode (gratuite, processeur seul, OpenCV de base — aucun modèle à télécharger, tesseract jamais obligatoire) :
1. passage LÉGER : 4 images/s ramenées à 360 px de petit côté (ffmpeg) ; contours sur les 3 couleurs (gradient
   morphologique), lignes de texte candidates (fermeture horizontale + forme : hauteur, densité, alternances de traits) ;
2. STABILITÉ : un texte incrusté garde exactement la même place d'une image à l'autre pendant que le décor bouge
   (« fixe ») ; un texte du décor se déplace AVEC l'image (déplacement global mesuré par corrélation de phase) ; un texte
   qui se déplace autrement que le décor est un texte animé ;
3. CLASSEMENT par place dans le cadre 9:16 réellement rendu (même recadrage que le montage) : bande de NOTRE typographie
   (36–66 % de la hauteur, la même que variantes.FILTRE_SANS_TEXTE), bandeau bas (sous-titres), coin / bord (filigrane,
   crédit : conservé), hors cadre (le recadrage 9:16 l'écarte déjà) ;
4. passage PRÉCIS seulement autour des passages candidats (10 images/s, 720 px) : confirme et resserre les bornes ;
5. par ressource : intervalles `exploitables` et `a_exclure` (avec la raison), recadrage propre possible ou non,
   confiance, version de la règle, empreinte du fichier — gardés dans la fiche (`ecritures`) de la ressource : celle du
   registre (data/medias.json) si elle y est, sinon celle de l'index des banques (data/banque.json).

Ce que la méthode ne fait PAS : elle ne LIT pas le texte (titre, nom d'artiste et promotion sont distingués par la place, la
taille et la durée, pas par les mots) ; une absence de détection ne prouve jamais l'absence de texte.

Usage (aucun workflow n'appelle encore ce module) :
  python -m musique.ecritures liste                       # file d'attente dans l'ordre de priorité + coût estimé
  python -m musique.ecritures analyser --fichiers 10 --minutes 30
  python -m musique.ecritures fichier chemin.mp4          # analyse d'un fichier local, affichée (rien d'écrit)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

VERSION = 1                       # version de la RÈGLE : la changer relance l'analyse de toutes les ressources
GRILLE = 24
DUREE_ANIME = 0.75                # s pendant lesquelles un texte doit glisser pour être dit « animé »
BANDE = (0.36, 0.66)              # notre typographie, en part de la hauteur de l'image finale
DEFAUT = {
    "actif": False,               # coupé : le montage ne change pas
    "recadrage": False,           # cadrage resserré appliqué au rendu (le recadrage 9:16 habituel l'est toujours)
    "doute": "exclure",           # texte probable mais non confirmé dans la bande des paroles : "exclure" ou "garder"
    "ips_leger": 4, "cote_leger": 360, "ips_precis": 10, "cote_precis": 720,
    "bande": list(BANDE),
    "zoom_max": 1.25,             # cadrage resserré : au plus 25 % d'agrandissement
    "recadrage_px_min": 720,      # petit côté de la source encore visible après resserrage (qualité du nouveau cadrage)
    "marge": 0.2,                 # s retirées de part et d'autre d'un passage à exclure
    "confiance_min": 0.5,         # en dessous, la ressource est « à revoir » (résultat insuffisant)
    "quota": {"fichiers": 10, "minutes": 30.0},
}
PERTINENTS = ("doute", "ips_leger", "cote_leger", "ips_precis", "cote_precis", "bande", "zoom_max", "recadrage_px_min", "marge")
RAISONS = {
    "titre": "titre au milieu", "paroles": "paroles incrustées", "zone": "texte dans la zone des paroles",
    "sous_titres": "sous-titres", "surimpression": "texte en surimpression (titre, nom d'artiste ou promotion)",
    "anime": "texte animé", "graphique": "élément graphique gênant",
}


def reglage(cfg: dict | None) -> dict:
    r = dict(DEFAUT)
    perso = (cfg or {}).get("ecritures")
    if isinstance(perso, dict):
        r.update({k: v for k, v in perso.items() if k in DEFAUT})
        r["quota"] = {**DEFAUT["quota"], **(perso.get("quota") or {})} if isinstance(perso.get("quota"), dict) else dict(DEFAUT["quota"])
    r["actif"] = r.get("actif") is True          # réglage manquant ou invalide = coupé
    return r


def signature(regl: dict) -> str:
    """Empreinte des réglages qui CHANGENT le résultat : une modification pertinente relance l'analyse."""
    return hashlib.sha256(json.dumps([VERSION, [regl.get(k) for k in PERTINENTS]], sort_keys=True).encode()).hexdigest()[:12]


# ------------------------------------------------------------------ lecture des images
def _taille(largeur: int, hauteur: int, cote: int) -> tuple[int, int]:
    e = min(1.0, cote / max(min(largeur, hauteur), 1))            # jamais d'agrandissement
    return max(2, int(round(largeur * e / 2)) * 2), max(2, int(round(hauteur * e / 2)) * 2)


def images(video: Path, ips: float, cote: int, info: dict, debut: float = 0.0, duree: float | None = None):
    """(instant, image BGR) à `ips` images/s, petit côté `cote` px, décodées par ffmpeg (rotation appliquée)."""
    w, h = _taille(info["largeur"], info["hauteur"], cote)
    cmd = ["ffmpeg", "-nostdin", "-loglevel", "error"]
    if debut > 0:
        cmd += ["-ss", f"{debut:.3f}"]
    if duree is not None:
        cmd += ["-t", f"{duree:.3f}"]
    cmd += ["-i", str(video), "-an", "-vf", f"fps={ips},scale={w}:{h}:flags=area", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    k = 0
    try:
        while True:
            brut = p.stdout.read(w * h * 3)
            if len(brut) < w * h * 3:
                break
            yield debut + k / ips, np.frombuffer(brut, np.uint8).reshape(h, w, 3)
            k += 1
    finally:
        p.stdout.close()
        p.kill() if p.poll() is None else None
        p.wait()


# ------------------------------------------------------------------ zones de texte dans une image
def _lignes(masque: np.ndarray, gris: np.ndarray) -> list[dict]:
    """Lignes qui RESSEMBLENT à du texte dans un masque de contours : [{x, y, l, h, note}] en pixels de l'image analysée."""
    import cv2
    H, W = masque.shape
    c = min(W, H)
    ferme = cv2.morphologyEx(masque, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (max(5, int(c * 0.036)) | 1, 3)))
    contours = cv2.findContours(ferme, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[-2]
    bruts = []
    for ct in contours:
        x, y, l, h = cv2.boundingRect(ct)
        if h < max(4, 0.011 * H) or h > 0.3 * H or l < max(0.9 * h, 0.03 * W):
            continue
        m = masque[y:y + h, x:x + l] > 0
        densite = float(m.mean())
        if not 0.14 <= densite <= 0.9:
            continue
        rangs = m[int(h * 0.2):max(int(h * 0.8), int(h * 0.2) + 1)]
        alternances = float(np.median(np.count_nonzero(rangs[:, 1:] & ~rangs[:, :-1], axis=1)))
        if alternances < max(2.0, 0.55 * l / h):                 # un trait seul, un bord d'immeuble : pas du texte
            continue
        if float(m.any(axis=1).mean()) < 0.8:                   # le texte remplit sa hauteur de ligne
            continue
        bruts.append([x, y, l, h])
    # mots d'une même ligne → une seule zone
    bruts.sort(key=lambda b: (b[1], b[0]))
    fusion = True
    while fusion:
        fusion = False
        for i in range(len(bruts)):
            for j in range(i + 1, len(bruts)):
                a, b = bruts[i], bruts[j]
                haut, bas = max(a[1], b[1]), min(a[1] + a[3], b[1] + b[3])
                ecart = max(a[0], b[0]) - min(a[0] + a[2], b[0] + b[2])
                if bas - haut >= 0.5 * min(a[3], b[3]) and ecart <= 1.3 * max(a[3], b[3]) and max(a[3], b[3]) <= 2.2 * min(a[3], b[3]):
                    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
                    bruts[i] = [x0, y0, max(a[0] + a[2], b[0] + b[2]) - x0, max(a[1] + a[3], b[1] + b[3]) - y0]
                    del bruts[j]
                    fusion = True
                    break
            if fusion:
                break
    out = []
    for x, y, l, h in bruts:
        out.append({"x": x, "y": y, "l": l, "h": h, "note": _glyphes(gris[y:y + h, x:x + l])})
    return out


def _glyphes(zone: np.ndarray) -> float:
    """0–1 : la zone a-t-elle l'allure d'un texte incrusté (deux teintes nettes, lettres d'une seule couleur) ?"""
    import cv2
    if zone.size < 24:
        return 0.0
    seuil, binaire = cv2.threshold(zone, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    clair = binaire > 0
    part = float(clair.mean())
    if not 0.05 < part < 0.95:
        return 0.0
    lettres = clair if part < 0.5 else ~clair                    # les lettres sont la teinte minoritaire
    colonnes = lettres[int(zone.shape[0] * 0.25):max(int(zone.shape[0] * 0.75), 1)].any(axis=0).astype(np.int8)
    bords = np.flatnonzero(np.diff(np.concatenate(([0], colonnes, [0]))))
    pleins, vides = bords[1::2] - bords[::2], bords[2::2] - bords[1:-1:2]
    if len(pleins) < 2:
        return 0.0                                               # une seule tache : pas un mot
    if len(pleins) >= 5 and pleins.std() <= 0.08 * pleins.mean() and vides.std() <= 0.08 * vides.mean():
        return 0.0                                               # motif régulier (fenêtres, grille, carrelage) : pas des lettres
    a, b = zone[lettres].astype(np.float32), zone[~lettres].astype(np.float32)
    contraste = abs(float(a.mean()) - float(b.mean()))
    uni = float(a.std())
    return round(float(min(1.0, contraste / 90.0) * max(0.0, 1.0 - uni / 45.0)), 3)


_FENETRES: dict = {}


def _decalage(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """Déplacement global (dx, dy) du décor entre deux images : corrélation de phase sur 6 pavés, puis médiane — un texte
    incrusté (immobile) qui occupe une partie de l'image ne fausse pas la mesure."""
    import cv2
    H, W = a.shape
    e = min(1.0, 320 / max(W, H))
    w, h = max(16, int(W * e)), max(16, int(H * e))
    pa = cv2.resize(a, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32)
    pb = cv2.resize(b, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32)
    nx, ny = (2, 3) if h >= w else (3, 2)
    tw, th = w // nx, h // ny
    if (tw, th) not in _FENETRES:
        _FENETRES[(tw, th)] = cv2.createHanningWindow((tw, th), cv2.CV_32F)
    mesures = []
    for j in range(ny):
        for i in range(nx):
            (dx, dy), force = cv2.phaseCorrelate(pa[j * th:(j + 1) * th, i * tw:(i + 1) * tw],
                                                 pb[j * th:(j + 1) * th, i * tw:(i + 1) * tw], _FENETRES[(tw, th)])
            if force > 0.05:
                mesures.append((dx, dy))
    if len(mesures) < 3:
        return float("nan"), float("nan")
    m = np.median(np.array(mesures), axis=0)
    return float(m[0] / e), float(m[1] / e)


def _plus_de_traits(lignes: list[dict], ici: np.ndarray, ailleurs: np.ndarray) -> list[dict]:
    """Garde les lignes où `ici` porte nettement plus de contours qu'`ailleurs` : le texte est bien dans CETTE image (une zone
    de changement a la forme des lettres dans les deux images ; seule celle qui porte le texte a les traits en plus)."""
    out = []
    for z in lignes:
        a = int(ici[z["y"]:z["y"] + z["h"], z["x"]:z["x"] + z["l"]].sum())
        b = int(ailleurs[z["y"]:z["y"] + z["h"], z["x"]:z["x"] + z["l"]].sum())
        if a >= 1.3 * b + 8:
            out.append(z)
    return out


def relever(suite, seuil_contour: int = 40) -> dict:
    """Passe sur une suite d'images : pour chaque image, les lignes de texte FIXES (même place que l'image d'avant, au pixel
    près) et les lignes MOBILES (texte visible mais pas fixe). Retourne {L, H, temps, fixes, mobiles, immobile, decalages}."""
    import cv2
    noyau = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    temps, fixes, mobiles, immobile, decalages, changes, surgis, disparus = [], [], [], [], [], [], [], []
    prec = prec_c = ref = ref_c = None
    derive = np.zeros(2)
    L = H = 0
    prec_i = None
    for t, img in suite:
        # contours sur les TROIS couleurs (un texte coloré peut avoir la même luminosité que le décor)
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        img = img if img.ndim == 3 else g[:, :, None]
        H, L = g.shape
        contours = (cv2.morphologyEx(img, cv2.MORPH_GRADIENT, noyau).reshape(H, L, -1).max(axis=2) > seuil_contour).astype(np.uint8)
        if prec is None:
            fixes.append([]); mobiles.append([]); immobile.append(1.0); decalages.append((0.0, 0.0))
            changes.append(np.zeros((GRILLE, GRILLE), np.uint8)); surgis.append([]); disparus.append([])
            ref, ref_c = g, contours
        else:
            stable = (cv2.absdiff(img, prec_i).reshape(H, L, -1).max(axis=2) < 18).astype(np.uint8)
            # part de l'image qui a changé, case par case (sert à voir un texte APPARAÎTRE dans un plan fixe)
            changes.append(cv2.resize((1 - stable) * 255, (GRILLE, GRILLE), interpolation=cv2.INTER_AREA))
            fixe = contours & prec_c & stable
            n = int(contours.sum())
            immobile.append(float(fixe.sum()) / n if n else 1.0)     # part des contours restés en place (1 = plan fixe)
            fixes.append(_lignes(fixe, g))
            decalages.append(_decalage(prec, g))
            dx, dy = decalages[-1]
            # ce qui ne suit PAS le décor : l'image d'avant est recalée sur le déplacement du décor, le décor s'annule
            if dx == dx:
                recale = cv2.warpAffine(prec, np.float32([[1, 0, dx], [0, 1, dy]]), (L, H), borderMode=cv2.BORDER_REPLICATE)
                autre = cv2.dilate((cv2.absdiff(g, recale) > 28).astype(np.uint8), noyau)
                mobiles.append(_lignes(contours & autre & (1 - cv2.dilate(fixe, noyau)), g))
            else:
                mobiles.append([])
            # PLAN FIXE : ce qui est apparu (ou a disparu) depuis le début du plan, alors que rien d'autre ne bouge
            derive = derive + (dx, dy) if dx == dx else np.full(2, 9.0)
            if immobile[-1] < 0.6 or float(np.hypot(*derive)) > 1.5:
                ref, ref_c, derive = g, contours, np.zeros(2)
                surgis.append([]); disparus.append([])
            else:
                change = cv2.dilate((cv2.absdiff(g, ref) > 28).astype(np.uint8), noyau)
                surgis.append(_plus_de_traits(_lignes(contours & change, g), contours, ref_c) if change.any() else [])
                disparus.append(_plus_de_traits(_lignes(ref_c & change, ref), ref_c, contours) if change.any() else [])
        temps.append(t)
        prec, prec_c, prec_i = g, contours, img
    return {"L": L, "H": H, "temps": temps, "fixes": fixes, "mobiles": mobiles, "immobile": immobile, "decalages": decalages,
            "changes": changes, "surgis": surgis, "disparus": disparus}


# ------------------------------------------------------------------ suivi dans le temps
def _meme_ligne(a: dict, b: dict) -> bool:
    haut, bas = max(a["y"], b["y"]), min(a["y"] + a["h"], b["y"] + b["h"])
    if bas - haut < 0.5 * min(a["h"], b["h"]):
        return False
    return min(a["x"] + a["l"], b["x"] + b["l"]) - max(a["x"], b["x"]) > -1.5 * max(a["h"], b["h"])


def _pas_a_pas(p: dict, i: int, z: dict, r: dict) -> None:
    """Indice laissé par une vue de plus : la ligne est-elle restée en place, a-t-elle suivi le décor, ou ni l'un ni l'autre ?
    Entre deux vues séparées de quelques images (mot qui change), le déplacement du décor est cumulé."""
    a, e = p["der"], p["indices"]
    pas = r["decalages"][p["i1"] + 1:i + 1]
    if any(d[0] != d[0] for d in pas):                     # déplacement du décor inconnu (coupe, image unie)
        return
    dx, dy = sum(d[0] for d in pas), sum(d[1] for d in pas)
    nd = float(np.hypot(dx, dy))
    if p["genre"] == "fixe" and float(np.hypot(*r["decalages"][i])) >= 3.0:
        e["tenu"] += 1                                     # contours restés au pixel près pendant que le décor bougeait
    my = (z["y"] + z["h"] / 2) - (a["y"] + a["h"] / 2)
    mc = (z["x"] + z["l"] / 2) - (a["x"] + a["l"] / 2)
    if p["genre"] == "mobile":
        # ligne vue dans ce qui ne suit pas le décor : elle glisse si l'un de ses bords avance (l'autre peut être hors image)
        mx = max((z["x"] - a["x"], (z["x"] + z["l"]) - (a["x"] + a["l"])), key=abs)
        if nd >= 3.0 and float(np.hypot(mx - dx, my - dy)) <= max(2.5, 0.35 * nd):
            e["decor"] += 1                                # elle avance exactement comme le décor : enseigne, panneau, vêtement
        elif float(np.hypot(mx, my)) >= 2.0 and 0.7 <= z["h"] / a["h"] <= 1.4:
            e["autre"] += 1
            p["relatifs"].append((mx - dx, my - dy))
        else:
            e["neutre"] += 1
        return
    bords = (mc, z["x"] - a["x"], (z["x"] + z["l"]) - (a["x"] + a["l"]))     # un mot qui change garde un bord ou son centre
    reste = min(float(np.hypot(m, my)) for m in bords)
    meme_taille = 0.7 <= z["h"] / a["h"] <= 1.4          # un texte qui entre ou sort de l'image change de largeur, pas de hauteur
    if nd >= 3.0:
        if reste <= max(1.5, 0.2 * nd):
            e["fixe"] += 1
        elif float(np.hypot(mc - dx, my - dy)) <= max(2.5, 0.35 * nd):
            e["decor"] += 1
        elif meme_taille:
            e["autre"] += 1
            p["relatifs"].append((mc - dx, my - dy))
    elif reste >= 3.0 and meme_taille:
        e["autre"] += 1
        p["relatifs"].append((mc - dx, my - dy))
    else:
        e["neutre"] += 1


def suivre(r: dict, pas: float) -> list[dict]:
    """Regroupe les lignes en PISTES et note, image après image, si chacune reste en place pendant que le décor bouge
    (incrustée), suit le décor (enseigne, panneau, vêtement : jamais retenue) ou bouge autrement (texte animé)."""
    pistes = []
    trou = max(2, int(round(0.6 / pas)))                 # un mot peut manquer une image (changement de mot)
    for genre, lots in (("fixe", r["fixes"]), ("mobile", r["mobiles"]), ("surgi", r["surgis"]), ("disparu", r["disparus"])):
        ouvertes = []
        for i, lot in enumerate(lots):
            for z in lot:
                if genre != "mobile":
                    p = next((p for p in ouvertes if _meme_ligne(p["der"], z)), None)
                else:
                    cx, cy = z["x"] + z["l"] / 2, z["y"] + z["h"] / 2
                    p = min((p for p in ouvertes if i > p["i1"] and 0.6 <= z["h"] / p["der"]["h"] <= 1.6
                             and abs(cy - p["c"][1]) <= 0.12 * r["H"] + p["der"]["h"] and abs(cx - p["c"][0]) <= 0.3 * r["L"]),
                            key=lambda p: abs(cx - p["c"][0]) + abs(cy - p["c"][1]), default=None)
                if p is None:
                    p = {"genre": genre, "i0": i, "i1": i, "vues": [], "der": z,
                         "indices": {"fixe": 0, "tenu": 0, "decor": 0, "autre": 0, "neutre": 0}, "relatifs": []}
                    ouvertes.append(p); pistes.append(p)
                elif genre in ("fixe", "mobile"):
                    _pas_a_pas(p, i, z, r)
                p["vues"].append((i, z)); p["i1"] = i; p["der"] = z
                p["c"] = (z["x"] + z["l"] / 2, z["y"] + z["h"] / 2)
            ouvertes = [p for p in ouvertes if i - p["i1"] <= trou]
    return pistes


def _surgit(r: dict, i: int, z: dict) -> bool:
    """À l'image i, la zone a-t-elle changé d'un coup alors que le reste de l'image ne bougeait pas (texte qui apparaît ou
    disparaît sans changement de plan) ?"""
    if not 1 <= i < len(r["changes"]):
        return False
    c = r["changes"][i].astype(np.float32) / 255
    x0, x1 = int(z["x"] / r["L"] * GRILLE), int(np.ceil((z["x"] + z["l"]) / r["L"] * GRILLE))
    y0, y1 = int(z["y"] / r["H"] * GRILLE), int(np.ceil((z["y"] + z["h"]) / r["H"] * GRILLE))
    dedans = c[y0:max(y1, y0 + 1), x0:max(x1, x0 + 1)]
    return bool(dedans.size and float(dedans.mean()) >= 0.12 and float(c.mean()) <= 0.08)


def _boite(vues, mediane: bool = False) -> dict:
    """Boîte qui contient la ligne sur (presque) toutes ses vues : une vue collée par erreur au décor ne l'agrandit pas.
    `mediane` : la vue typique (plan fixe sans autre indice : des lignes voisines du décor ne font pas une grande zone)."""
    if mediane:
        return {k: float(np.median([z[k] for _, z in vues])) for k in ("x", "y", "l", "h")}
    x0 = float(np.percentile([z["x"] for _, z in vues], 10)); y0 = float(np.percentile([z["y"] for _, z in vues], 10))
    x1 = float(np.percentile([z["x"] + z["l"] for _, z in vues], 90)); y1 = float(np.percentile([z["y"] + z["h"] for _, z in vues], 90))
    return {"x": x0, "y": y0, "l": x1 - x0, "h": y1 - y0}


def cadre_standard(largeur: int, hauteur: int, centre: float | None) -> tuple[float, float, float, float]:
    """(x, y, l, h) en parts de la source : ce que le montage montre après son recadrage 9:16 (montage_beat.rendre_segment)."""
    if largeur / max(hauteur, 1) >= 9 / 16:
        l = hauteur * 9 / 16 / largeur
        x = min(max((centre if centre is not None else 0.5) - l / 2, 0.0), 1.0 - l)
        return x, 0.0, l, 1.0
    h = largeur * 16 / 9 / hauteur
    return 0.0, (1 - h) / 2, 1.0, h


def _dans(z: dict, cadre) -> dict | None:
    """La zone (parts de la source) exprimée dans le cadre (parts du cadre) ; None si elle est entièrement hors cadre."""
    x, y, l, h = cadre
    x0, y0 = (z["x"] - x) / l, (z["y"] - y) / h
    x1, y1 = (z["x"] + z["l"] - x) / l, (z["y"] + z["h"] - y) / h
    if x1 <= 0.01 or x0 >= 0.99 or y1 <= 0.01 or y0 >= 0.99:
        return None
    return {"x": x0, "y": y0, "l": x1 - x0, "h": y1 - y0}


def qualifier(pistes: list[dict], r: dict, pas: float, cadre, regl: dict) -> list[dict]:
    """Une fiche par écriture retenue : {debut, fin, type, gene, zone (parts de la source), stabilite, confiance}."""
    L, H = r["L"], r["H"]
    bande = regl["bande"]
    out = []
    # pistes sans preuve propre (plan fixe sans indice, ligne mobile) : jugées après les écritures confirmées
    sans_indice = lambda p: p["genre"] == "mobile" or p["genre"] == "fixe" and not p["indices"]["fixe"] + p["indices"]["tenu"]      # noqa: E731
    confirmees: list[tuple[int, int, dict]] = []
    for p in sorted(pistes, key=sans_indice):              # les pistes confirmées d'abord
        vues, e = p["vues"], p["indices"]
        if sans_indice(p):
            # une vue qui recouvre une écriture déjà confirmée au même moment est expliquée par elle
            restantes = [(i, z) for i, z in vues if not any(i0 <= i <= i1 and _meme_ligne(c, z) for i0, i1, c in confirmees)]
            if len(restantes) < 2 or p["genre"] == "mobile" and len(restantes) < 0.7 * len(vues):
                continue
            vues = restantes
        duree = (p["i1"] - p["i0"] + 1) * pas
        note = float(np.median([z["note"] for _, z in vues]))
        informatifs = e["fixe"] + e["decor"] + e["autre"]
        if p["genre"] == "mobile":
            # texte animé : il bouge, et pas comme le décor, sur au moins 3 images de suite
            if e["autre"] * pas < DUREE_ANIME or e["autre"] < 0.6 * (informatifs + e["neutre"]) or note < 0.45:
                continue
            rel = np.array(p["relatifs"], dtype=float)           # un texte animé glisse : même sens d'une image à l'autre
            trajet = float(np.hypot(*rel.sum(axis=0)))
            if trajet < 0.7 * float(np.hypot(rel[:, 0], rel[:, 1]).sum()) or trajet < max(0.05 * max(L, H), 1.5 * vues[0][1]["h"]):
                continue                                   # sauts en tous sens : motif répété du décor mal suivi
            confiance = 0.3 + 0.35 * note + 0.25 * min(1.0, e["autre"] / 8)
        elif p["genre"] in ("surgi", "disparu"):
            if len(vues) < 3:
                continue
            confiance = 0.6 + 0.3 * note                 # apparu / disparu dans un plan fixe, sans changement de plan
        else:
            if len(vues) < 2 and duree < 2 * pas:
                continue
            if e["decor"] >= 2 and e["decor"] > e["fixe"] or e["autre"] > max(2, e["fixe"] + e["neutre"]):
                continue                                   # la ligne glisse avec l'image : décor
            # « tenu » seul ne suffit pas sur 2 ou 3 images : un texte du décor qui glisse dans son propre sens se recouvre
            tenu = e["fixe"] + (e["tenu"] if e["decor"] == 0 and (e["fixe"] or e["tenu"] >= 3) else 0)
            if tenu >= 2:
                confiance = 0.6 + 0.15 * note + 0.25 * min(1.0, tenu / 6)           # en place pendant que le décor bouge
            else:
                # plan fixe : rien ne distingue une incrustation d'une inscription du décor, sauf son allure et le fait
                # qu'elle APPARAÎT ou DISPARAÎT sans changement de plan
                apparait = _surgit(r, p["i0"] - 1, vues[0][1])
                disparait = _surgit(r, p["i1"] + 1, vues[-1][1])
                confiance = 0.2 + 0.3 * note + 0.3 * apparait + 0.2 * disparait
                if note < 0.6:
                    continue
        b = _boite(vues, mediane=p["genre"] == "fixe" and not e["fixe"] + e["tenu"])
        zone = {"x": b["x"] / L, "y": b["y"] / H, "l": b["l"] / L, "h": b["h"] / H}
        debut, fin = r["temps"][p["i0"]] - (pas if p["genre"] == "fixe" else 0.0), r["temps"][p["i1"]] + pas
        if p["genre"] == "disparu":                        # le texte était là depuis le début du plan fixe, jusqu'à cette image
            k = p["i0"]
            while k > 0 and r["immobile"][k] >= 0.6:
                k -= 1
            debut, fin = r["temps"][k], r["temps"][p["i0"]]
        h_ligne = float(np.median([z["h"] for _, z in vues])) / H
        largeurs = [z["l"] for _, z in vues]
        change = sum(1 for a, c in zip(largeurs, largeurs[1:]) if abs(a - c) > 0.12 * max(a, c)) / max(duree, pas)
        if not sans_indice(p):
            confirmees.append((p["i0"] - (len(r["temps"]) if p["genre"] == "disparu" else 0), p["i1"], {k: b[k] for k in "xylh"}))
        out.append({"debut": max(0.0, debut), "fin": fin,
                    "zone": {k: round(v, 4) for k, v in zone.items()}, "hauteur": round(h_ligne, 4),
                    "stabilite": "anime" if p["genre"] == "mobile" else "fixe", "change_par_s": round(change, 2),
                    "confiance": round(min(1.0, confiance), 2), "indices": dict(e)})
    for e in out:
        e.update(classer(e, cadre, bande))
    return out


def classer(e: dict, cadre, bande) -> dict:
    """Type et gêne d'une écriture d'après sa place dans l'image FINALE, sa taille, sa durée et sa stabilité."""
    z = _dans(e["zone"], cadre)
    if z is None:
        return {"type": "hors_cadre", "gene": False, "finale": None}
    fz = {k: round(v, 4) for k, v in z.items()}
    x0, x1, y0, y1 = z["x"], z["x"] + z["l"], z["y"], z["y"] + z["h"]
    h_ligne = e["hauteur"] / cadre[3]
    duree = e["fin"] - e["debut"]
    dans_bande = min(y1, bande[1]) - max(y0, bande[0]) > 0.25 * z["h"]
    if e["stabilite"] == "anime":
        return {"type": "anime", "gene": True, "finale": fz}
    coin = (y1 <= 0.14 or y0 >= 0.86 or x1 <= 0.3 or x0 >= 0.7) and not dans_bande
    if h_ligne <= 0.03 and z["l"] <= 0.45 and coin:
        return {"type": "filigrane", "gene": False, "finale": fz}       # crédit, filigrane, mention : conservé
    if h_ligne < 0.03 and z["l"] < 0.15 and e["change_par_s"] < 1.0:
        return {"type": "discret", "gene": False, "finale": fz}         # tout petit : ne perturbe pas la lecture
    if dans_bande:
        if e["change_par_s"] >= 0.6 and duree >= 1.0:
            return {"type": "paroles", "gene": True, "finale": fz}
        return {"type": "titre" if h_ligne >= 0.035 else "zone", "gene": True, "finale": fz}
    if (y0 + y1) / 2 >= bande[1] and z["l"] >= 0.25 and h_ligne <= 0.06:
        return {"type": "sous_titres", "gene": True, "finale": fz}
    if h_ligne <= 0.022 and z["l"] <= 0.4 and e["change_par_s"] < 1.0:
        return {"type": "discret", "gene": False, "finale": fz}         # petite mention hors de la zone des paroles
    return {"type": "surimpression", "gene": True, "finale": fz}


# ------------------------------------------------------------------ recadrage propre
def recadrage(genantes: list[dict], conservees: list[dict], cadre, largeur: int, hauteur: int, centre: float | None,
              regl: dict) -> dict | None:
    """Cadrage 9:16 un peu resserré qui écarte TOUTES les écritures gênantes sans couper le sujet ni un crédit conservé.
    {x, y, l, h, zoom} en parts de la source, ou None. Qualité : le petit côté encore visible reste ≥ `recadrage_px_min`."""
    x, y, l, h = cadre
    sujet = (min(max((centre if centre is not None else x + l / 2), x), x + l), y + h * 0.45)   # visage connu, sinon le centre
    for zoom in (1.05, 1.1, 1.15, 1.2, 1.25, 1.3, 1.4, 1.5):
        if zoom > float(regl["zoom_max"]) + 1e-9:
            break
        fl, fh = l / zoom, h / zoom
        if min(fl * largeur, fh * hauteur) < float(regl["recadrage_px_min"]):
            return None                                    # le nouveau cadrage serait trop pauvre en pixels
        meilleur = None
        for i in range(9):
            for j in range(9):
                fx, fy = x + (l - fl) * i / 8, y + (h - fh) * j / 8
                f = (fx, fy, fl, fh)
                if any(g["zone"]["x"] - 0.015 < fx + fl and fx < g["zone"]["x"] + g["zone"]["l"] + 0.015
                       and g["zone"]["y"] - 0.015 < fy + fh and fy < g["zone"]["y"] + g["zone"]["h"] + 0.015 for g in genantes):
                    continue                               # le texte (avec une marge) doit sortir entièrement du cadre
                # le sujet reste dans le cadre, loin des bords
                if not (fx + 0.18 * fl <= sujet[0] <= fx + 0.82 * fl and fy + 0.12 * fh <= sujet[1] <= fy + 0.8 * fh):
                    continue
                # un crédit / filigrane visible dans le cadre habituel doit le rester, en entier
                coupe = False
                for c in conservees:
                    d = _dans(c["zone"], f)
                    if _dans(c["zone"], cadre) and (d is None or d["x"] < 0 or d["y"] < 0 or d["x"] + d["l"] > 1 or d["y"] + d["h"] > 1):
                        coupe = True
                if coupe:
                    continue
                ecart = abs(fx + fl / 2 - sujet[0]) + abs(fy + fh * 0.45 - sujet[1])
                if meilleur is None or ecart < meilleur[0]:
                    meilleur = (ecart, f)
        if meilleur:
            fx, fy, fl, fh = meilleur[1]
            return {"x": round(fx, 4), "y": round(fy, 4), "l": round(fl, 4), "h": round(fh, 4), "zoom": zoom}
    return None


# ------------------------------------------------------------------ intervalles
def _fusionner(lots: list[tuple[float, float]], colle: float = 0.0) -> list[list[float]]:
    out: list[list[float]] = []
    for a, b in sorted(lots):
        if out and a <= out[-1][1] + colle:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def intervalles(ecrits: list[dict], duree: float, cadre, largeur: int, hauteur: int, centre: float | None, regl: dict) -> dict:
    """Écritures → `a_exclure` / `exploitables` / `recadrables` (+ ce qui est conservé)."""
    marge = float(regl["marge"])
    # un doute (plan fixe, allure de texte, rien de plus) n'exclut un passage que dans la bande de nos paroles
    genantes = [e for e in ecrits if e["gene"] and (e["confiance"] >= 0.5 or regl["doute"] == "exclure"
                                                    and e["stabilite"] == "fixe" and e["type"] in ("titre", "paroles", "zone"))]
    conservees = [e for e in ecrits if not e["gene"] and e["type"] in ("filigrane", "discret")]
    groupes = _fusionner([(max(0.0, e["debut"] - marge), min(duree, e["fin"] + marge)) for e in genantes], colle=0.5)
    a_exclure, recadrables = [], []
    for a, b in groupes:
        lot = [e for e in genantes if e["debut"] < b and a < e["fin"]]
        principal = max(lot, key=lambda e: (e["fin"] - e["debut"]) * (2 if e["type"] in ("titre", "paroles", "zone") else 1))
        fiche = {"debut": round(a, 2), "fin": round(b, 2), "raison": RAISONS[principal["type"]], "type": principal["type"],
                 "confiance": round(float(np.mean([e["confiance"] for e in lot])), 2),
                 "zones": [e["zone"] for e in lot][:4],
                 # 02/01 : horaire propre de CHAQUE zone (marge comprise). Des sous-titres qui se suivent ne forment qu'un long
                 # intervalle : sans cela, un texte vu une fois au milieu comptait pour tout l'intervalle
                 "zones_datees": [dict(e["zone"], debut=round(max(a, e["debut"] - marge), 2), fin=round(min(b, e["fin"] + marge), 2)) for e in lot]}
        cadre_propre = recadrage(lot, [c for c in conservees if c["debut"] < b and a < c["fin"]], cadre, largeur, hauteur, centre, regl)
        if cadre_propre:
            fiche["recadrage"] = cadre_propre
            recadrables.append(fiche)
        a_exclure.append(fiche)
    libres, t = [], 0.0
    for f in a_exclure:
        if f["debut"] - t >= 0.5:
            libres.append([round(t, 2), f["debut"]])
        t = f["fin"]
    if duree - t >= 0.5:
        libres.append([round(t, 2), round(duree, 2)])
    return {"a_exclure": a_exclure, "exploitables": libres,
            "conserves": [{"type": e["type"], "zone": e["zone"], "debut": round(e["debut"], 2), "fin": round(e["fin"], 2)}
                          for e in ecrits if not e["gene"]][:12]}


# ------------------------------------------------------------------ analyse d'une ressource
def empreinte_fichier(video: Path, info: dict | None = None, sha256: str | None = None) -> dict:
    """Ce qui identifie le fichier : sha256 quand le registre le connaît (jamais recalculé ici), sinon taille + durée + format."""
    e = {"taille": video.stat().st_size}
    if info:
        e.update(duree=round(float(info.get("duree") or 0), 2), largeur=info.get("largeur"), hauteur=info.get("hauteur"))
    if sha256:
        e["sha256"] = sha256
    return e


def meme_fichier(ancienne: dict | None, actuelle: dict | None) -> bool:
    """Les deux empreintes décrivent-elles le même fichier ? Comparées sur ce qu'elles ont en commun (sha256 d'abord)."""
    if not ancienne or not actuelle:
        return False
    if ancienne.get("sha256") and actuelle.get("sha256"):
        return ancienne["sha256"] == actuelle["sha256"]
    communs = [k for k in ("taille", "largeur", "hauteur") if ancienne.get(k) is not None and actuelle.get(k) is not None]
    if "duree" in ancienne and "duree" in actuelle and abs(float(ancienne["duree"]) - float(actuelle["duree"])) > 0.1:
        return False
    return bool(communs or ("duree" in ancienne and "duree" in actuelle)) and all(ancienne[k] == actuelle[k] for k in communs)


def a_refaire(analyse: dict | None, empreinte: dict | None, regl: dict) -> str:
    """Raison de (re)faire l'analyse, ou "" si celle qui est gardée reste valable : fichier changé, règle modifiée ou
    résultat insuffisant. Rien d'autre ne relance une analyse."""
    if not analyse:
        return "jamais analysée"
    if analyse.get("version") != VERSION or analyse.get("regles") != signature(regl):
        return "règle modifiée"
    if empreinte and not meme_fichier(analyse.get("empreinte"), empreinte):
        return "fichier changé"
    if analyse.get("insuffisant") and not analyse.get("revue"):
        return "résultat insuffisant"
    return ""


def analyser(video: Path, centre: float | None = None, regl: dict | None = None, sha256: str | None = None,
             info: dict | None = None, mesures: dict | None = None) -> dict:
    """Analyse complète d'un fichier (léger, puis précis sur les passages candidats). Ne modifie jamais le fichier."""
    from . import montage
    regl = regl or reglage(None)
    info = info or montage.infos_video(video)
    duree, largeur, hauteur = float(info["duree"]), int(info["largeur"]), int(info["hauteur"])
    if not largeur or not hauteur or duree <= 0:
        raise ValueError("vidéo illisible")
    cadre = cadre_standard(largeur, hauteur, centre)
    t0 = time.perf_counter()
    pas = 1.0 / float(regl["ips_leger"])
    r = relever(images(video, regl["ips_leger"], regl["cote_leger"], info))
    ecrits = qualifier(suivre(r, pas), r, pas, cadre, regl)
    t1 = time.perf_counter()
    # passage précis : seulement autour des écritures gênantes vues au passage léger
    candidats = _fusionner([(max(0.0, e["debut"] - 1.0), min(duree, e["fin"] + 1.0)) for e in ecrits if e["gene"]], colle=1.0)
    confirmes, secondes_precis = [e for e in ecrits if not e["gene"]], 0.0
    pas_p = 1.0 / float(regl["ips_precis"])
    for a, b in candidats:
        secondes_precis += b - a
        rp = relever(images(video, regl["ips_precis"], regl["cote_precis"], info, a, b - a))
        fins = [e for e in qualifier(suivre(rp, pas_p), rp, pas_p, cadre, regl) if e["gene"]]
        for e in fins:
            e["debut"], e["fin"] = max(a, e["debut"]), min(b, e["fin"])
        if fins:
            confirmes += fins
        else:
            # vu en léger, pas retrouvé en précis : gardé seulement comme doute (voir `intervalles`)
            confirmes += [dict(e, confiance=round(min(e["confiance"], 0.4), 2), doute=True) for e in ecrits
                          if e["gene"] and e["debut"] < b and a < e["fin"]]
    t2 = time.perf_counter()
    res = intervalles(confirmes, duree, cadre, largeur, hauteur, centre, regl)
    confs = [f["confiance"] for f in res["a_exclure"]]
    confiance = round(min(confs), 2) if confs else round(0.9 if len(r["temps"]) >= 4 else 0.3, 2)
    if mesures is not None:
        mesures.update(leger_s=round(t1 - t0, 3), precis_s=round(t2 - t1, 3), precis_video_s=round(secondes_precis, 2), duree=duree)
    return {"version": VERSION, "regles": signature(regl), "empreinte": empreinte_fichier(video, info, sha256),
            "methode": "contours+stabilite" + ("+tesseract" if shutil.which("tesseract") else ""),
            "duree": round(duree, 2), "cadre": [round(v, 4) for v in cadre], "centre": centre,
            "a_exclure": res["a_exclure"], "exploitables": res["exploitables"], "conserves": res["conserves"],
            # texte que le recadrage 9:16 habituel laisse hors de l'image (gardé pour les cadrages différents : ouverture)
            "hors_cadre": [[round(x, 2), round(y, 2)] for x, y in _fusionner([(e["debut"], e["fin"]) for e in confirmes
                                                                                if e["type"] == "hors_cadre"], colle=0.5)],
            "confiance": confiance, "insuffisant": confiance < float(regl["confiance_min"]),
            "precis_s": round(secondes_precis, 1)}


# ------------------------------------------------------------------ fiche de la ressource
# Une analyse par FICHIER réel, gardée dans sa fiche :
#  - ressource du registre (data/medias.json, fiches MD… : campagnes, bibliothèques) → fiche["ecritures"] du registre ;
#  - vidéo d'une banque absente du registre → fiche["ecritures"] de l'index (data/banque.json).
# Un plan découpé (`source`) ou une entrée rattachée (`reference`) lit l'analyse du fichier d'origine.
def lieu(banque: str, nom: str) -> str:
    return f"release:{banque}/{nom}"


def fichier_reel(banque: str, nom: str, index: dict) -> tuple[str, str]:
    """(release, fichier) du fichier réellement stocké : un plan rend sa source, une entrée rattachée son original."""
    fiche = (index.get(banque) or {}).get(nom) or {}
    if fiche.get("source"):
        nom = fiche["source"]
        fiche = (index.get(banque) or {}).get(nom) or {}
    tag, _, reel = str(fiche.get("reference") or "").removeprefix("release:").partition("/")
    return (tag, reel) if tag and reel else (banque, nom)


def _fiches_registre(medias: dict | None) -> dict[str, dict]:
    return {e: m for m in ((medias or {}).get("medias") or {}).values() for e in m.get("emplacements") or []}


def fiche_porteuse(banque: str, nom: str, index: dict, medias: dict | None, registre: dict | None = None) -> dict | None:
    """La fiche qui porte (ou portera) l'analyse de ce fichier : celle du registre si la ressource y est, sinon celle de l'index."""
    b, n = fichier_reel(banque, nom, index)
    registre = registre if registre is not None else _fiches_registre(medias)
    return registre.get(lieu(b, n)) or (index.get(b) or {}).get(n)


def analyse_gardee(banque: str, nom: str, index: dict, medias: dict | None, registre: dict | None = None) -> dict | None:
    f = fiche_porteuse(banque, nom, index, medias, registre)
    a = (f or {}).get("ecritures")
    return a if isinstance(a, dict) and a.get("version") == VERSION else None


def empreinte_connue(fiche: dict) -> dict:
    """Empreinte ACTUELLE d'une ressource sans la télécharger : sha256 du registre, sinon durée et format de l'index."""
    if fiche.get("sha256"):
        e = {"sha256": fiche["sha256"]}
        if (fiche.get("qualite") or {}).get("taille_octets"):
            e["taille"] = fiche["qualite"]["taille_octets"]
        return e
    return {k: fiche[k] for k in ("duree", "largeur", "hauteur") if fiche.get(k) is not None}


# ------------------------------------------------------------------ utilisation au montage
def appliquer(plans: list[dict], index: dict, medias: dict | None, regl: dict, log=None) -> list[dict]:
    """Plans de banque → mêmes plans, SANS les passages à exclure : chaque plan reçoit `ecritures_exclues` (fenêtres interdites,
    en temps du plan) ; un plan entièrement couvert est retiré. Réglage coupé, ou ressource sans analyse valable : inchangé."""
    if not regl.get("actif"):
        return plans
    registre = _fiches_registre(medias)
    out, retires, touches = [], 0, 0
    for p in plans:
        a = analyse_gardee(p["banque"], p.get("source") or p["nom"], index, medias, registre) if p.get("banque") else None
        if not a or abs(float(a.get("duree") or 0) - float(_duree_fichier(p, index) or a.get("duree") or 0)) > 0.5:
            out.append(p)                                  # pas d'analyse (ou fichier changé depuis) : comme avant
            continue
        base, d = float(p.get("debut") or 0), float(p.get("duree") or 0)
        exclues, cadres = [], []
        for f in a.get("a_exclure") or []:
            x, y = max(float(f["debut"]) - base, 0.0), min(float(f["fin"]) - base, d)
            if y <= x:
                continue
            if regl.get("recadrage") and f.get("recadrage") and (not cadres or cadres[0][2] == f["recadrage"]):
                cadres.append((round(x, 2), round(y, 2), f["recadrage"]))      # un seul cadrage resserré par plan
            else:
                exclues.append((round(x, 2), round(y, 2)))
        # ouverture : cadrée sur le visage, donc même un texte hors du cadre habituel peut y entrer
        pour_ouverture = [(x, y) for x, y in [(float(f["debut"]), float(f["fin"])) for f in a.get("a_exclure") or []]
                          + [(float(x), float(y)) for x, y in a.get("hors_cadre") or []] if x < base + d and base < y]
        libres = _fusionner(exclues)
        plus_long = max([y - x for x, y in zip([0.0] + [b for _, b in libres], [a_ for a_, _ in libres] + [d])], default=d)
        if exclues and plus_long < 1.5:
            retires += 1
            continue
        q = dict(p)
        if exclues:
            q["ecritures_exclues"] = exclues
        if cadres:
            q["ecritures_cadres"] = cadres
        if pour_ouverture:
            q["ecritures_source"] = pour_ouverture
        touches += bool(exclues or cadres)
        out.append(q)
    if log and (retires or touches):
        log(f"   écritures : {retires} plan(s) écarté(s) en entier, {touches} plan(s) amputé(s) de leurs passages avec texte")
    return out


def _duree_fichier(p: dict, index: dict) -> float | None:
    f = (index.get(p.get("banque")) or {}).get(p.get("source") or p["nom"]) or {}
    return f.get("duree")


def fenetres_interdites(plans: list[dict]) -> dict[str, list[tuple[float, float]]]:
    """{nom du plan: [(début, fin)]} pour visuels._placer (même forme que les moments réservés)."""
    return {p["nom"]: list(p["ecritures_exclues"]) for p in plans if p.get("ecritures_exclues")}


def cadre_du_moment(plan: dict, depart: float, duree: float) -> dict | None:
    """Cadrage resserré à appliquer si l'extrait choisi touche un passage « recadrable » du plan."""
    for a, b, cadre in plan.get("ecritures_cadres") or []:
        if depart < b and a < depart + duree:
            return cadre
    return None


def exclus_ouverture(plans: list[dict], deja: dict | None = None) -> dict:
    """{fichier: [(début, fin)]} en temps de la SOURCE, ajoutés aux passages déjà exclus de l'ouverture."""
    out = {k: list(v) for k, v in (deja or {}).items()}
    for p in plans:
        if p.get("ecritures_source"):
            lot = out.setdefault(p["nom"].split("#")[0], [])
            lot.extend(x for x in p["ecritures_source"] if x not in lot)
    return out


def passage_propre(analyse: dict | None, debut: float, fin: float) -> bool | None:
    """Un passage [debut, fin] de la ressource est-il sans écriture gênante ? None : pas d'analyse (on ne sait pas)."""
    if not analyse:
        return None
    return not any(float(f["debut"]) < fin and debut < float(f["fin"]) for f in analyse.get("a_exclure") or [])


# ------------------------------------------------------------------ ordre de priorité et quota
ACTIVES = ("offre", "en_cours")
A_VENIR = ("en_attente", "attente", "approuve", "valide")      # vidéos faites qui attendent leur publication


def file_analyse(index: dict, medias: dict | None, campagnes: dict | None, clips: list | None, decisions: dict | None,
                 regl: dict, cle_artiste=None) -> list[dict]:
    """Ressources à analyser, dans l'ordre demandé par le propriétaire, SANS rien télécharger :
    1. ressources des campagnes actives (rejointes d'abord, celle qui finit le plus tôt en premier, puis la banque de leur artiste) ;
    2. sources des prochaines publications (vidéos faites, pas encore publiées ni refusées) ;
    3. bibliothèques permanentes (banque générale, reacts) ;
    4. tout le reste (autres banques, autres fiches du registre), les plus courtes d'abord.
    Une ressource dont l'analyse gardée est encore valable n'est pas dans la file."""
    campagnes = (campagnes or {}).get("campagnes", campagnes) or {}
    registre = _fiches_registre(medias)
    actives = {k: c for k, c in campagnes.items() if c.get("statut_site") in ACTIVES or c.get("statut") == "REJOINTE"}
    rejointes = {k for k, c in actives.items() if c.get("statut") == "REJOINTE"}
    if cle_artiste is None:
        from .ressources import artiste_cle as cle_artiste
    artistes = {}
    for k, c in actives.items():
        try:
            artistes.setdefault(cle_artiste(c), []).append(k)
        except Exception:  # noqa: BLE001 — une campagne illisible ne bloque pas la file
            pass
    a_venir = set()
    for c in clips or []:
        if ((decisions or {}).get(c.get("id")) or {}).get("statut") in A_VENIR:
            a_venir |= {str(p.get("nom") or "").split("#")[0] for p in c.get("plans") or []}
    candidats: dict[str, dict] = {}

    def ajouter(release: str, nom: str, fiche: dict, rang: tuple, motif: str) -> None:
        if not nom.lower().endswith((".mp4", ".mov", ".m4v", ".webm", ".mkv")):
            return
        cle = lieu(release, nom)
        e = candidats.get(cle)
        if e is None or rang < e["rang"]:
            candidats[cle] = {"release": release, "nom": nom, "rang": rang, "motif": motif, "fiche": fiche,
                              "duree": float(fiche.get("duree") or 0), "cote": _petit_cote(fiche),
                              "octets": int((fiche.get("qualite") or {}).get("taille_octets") or fiche.get("taille") or 0)}

    for m in ((medias or {}).get("medias") or {}).values():
        if m.get("genre") not in (None, "video"):
            continue
        liees = [k for k in m.get("campagnes") or [] if k in actives]
        for e in m.get("emplacements") or []:
            release, _, nom = str(e).removeprefix("release:").partition("/")
            if not release or not nom:
                continue
            if liees:
                k = min(liees, key=lambda k: (k not in rejointes, str(actives[k].get("date_fin") or "9999")))
                ajouter(release, nom, m, (1, k not in rejointes, str(actives[k].get("date_fin") or "9999")), "campagne active")
            else:
                ajouter(release, nom, m, (4, False, ""), "registre")
    for banque, fichiers in index.items():
        for nom, f in fichiers.items():
            if f.get("source"):
                continue                                   # un plan : c'est sa source qui est analysée
            b, n = fichier_reel(banque, nom, index)
            porteuse = registre.get(lieu(b, n)) or (index.get(b) or {}).get(n) or f
            cle = banque[len("banque-"):] if banque.startswith("banque-") else ""
            if cle in artistes:
                k = min(artistes[cle], key=lambda k: (k not in rejointes, str(actives[k].get("date_fin") or "9999")))
                ajouter(b, n, porteuse, (1, k not in rejointes, str(actives[k].get("date_fin") or "9999") + "~"), "banque d'un artiste en campagne")
            elif banque in ("banque-generale", "banque", "banque-reacts"):
                ajouter(b, n, porteuse, (3, False, ""), "bibliothèque permanente")
            else:
                ajouter(b, n, porteuse, (4, False, ""), "autre banque")
            if n in a_venir or nom in a_venir:
                ajouter(b, n, porteuse, (2, False, ""), "prochaine publication")
    file = []
    for e in candidats.values():
        raison = a_refaire(e["fiche"].get("ecritures"), empreinte_connue(e["fiche"]), regl)
        if raison:
            file.append({**{k: e[k] for k in ("release", "nom", "motif", "duree", "cote", "octets")}, "rang": e["rang"][0], "ordre": e["rang"],
                         "raison": raison, "sha256": e["fiche"].get("sha256"), "centre": e["fiche"].get("centre_visage")})
    file.sort(key=lambda e: (e["ordre"], e["duree"], e["release"], e["nom"]))
    return file


def _petit_cote(fiche: dict) -> int:
    """Petit côté de l'image d'après la fiche (index : largeur / hauteur ; registre : resolution « 1080p » ou « 1080x1920 »)."""
    try:
        if fiche.get("largeur"):
            return min(int(fiche["largeur"]), int(fiche["hauteur"]))
        return min(int(x) for x in str(fiche.get("resolution") or "").lower().rstrip("p").split("x"))
    except (KeyError, ValueError, TypeError):
        return 0


def limiter(file: list[dict], fichiers: int, minutes: float) -> list[dict]:
    """Le début de la file qui tient dans le quota d'un passage (nombre de fichiers ET minutes de vidéo). L'ordre de priorité
    est respecté : on s'arrête au premier fichier qui ne tient plus (un fichier seul plus long que le quota passe s'il est le premier)."""
    out, total = [], 0.0
    for e in file:
        if len(out) >= int(fichiers) or out and total + e["duree"] / 60 > float(minutes):
            break
        out.append(e)
        total += e["duree"] / 60
    return out


# Coût MESURÉ le 01/01/2027 (4 cœurs, sans GPU, vidéos synthétiques de 60 s en 1080×1920 et de 30 s en 2160×3840, 30 i/s),
# en secondes de calcul par minute de vidéo LUE par chaque passage. Le passage précis ne relit que les passages candidats ;
# sur ces essais (un incrusté toutes les 8 s) il en a relu 76 à 98 % : l'estimation compte donc tout, c'est un plafond.
COUT = {"leger": {1080: 11.0, 2160: 15.0}, "precis": {1080: 19.0, 2160: 30.0}}


def cout_estime(file: list[dict], part_precis: float = 1.0) -> dict:
    """Ordre de grandeur du calcul (hors téléchargement) : passage léger sur tout, précis sur `part_precis` de la durée."""
    secondes = 0.0
    for e in file:
        cote = 2160 if (e.get("cote") or 1080) > 1440 else 1080
        secondes += e["duree"] / 60 * (COUT["leger"][cote] + part_precis * COUT["precis"][cote])
    return {"fichiers": len(file), "minutes_video": round(sum(e["duree"] for e in file) / 60, 1),
            "calcul_min": round(secondes / 60, 1), "octets": sum(e.get("octets") or 0 for e in file)}


def passer(regl: dict, fichiers: int | None = None, minutes: float | None = None, recuperer=None, log=print,
           donnees: dict | None = None) -> list[dict]:
    """Un passage d'analyse : les premières ressources de la file, dans la limite du quota. Chaque analyse est écrite dans la
    fiche de sa ressource dès qu'elle est finie (rien de perdu si le passage s'arrête). `recuperer(release, nom)` rend le
    chemin local du fichier (par défaut : téléchargement depuis la Release, fichier supprimé après l'analyse)."""
    from . import banque as bq, medias as md
    from .commun import BANQUE, CLIPS, DATA, DECISIONS, ecrire, lire
    d = donnees or {}
    index = d.get("index") if "index" in d else bq.lire_index()
    registre = d.get("medias") if "medias" in d else md.charger()
    file = file_analyse(index, registre, d.get("campagnes") if "campagnes" in d else lire(DATA / "campagnes.json", {}),
                        d.get("clips") if "clips" in d else lire(CLIPS, []),
                        d.get("decisions") if "decisions" in d else lire(DECISIONS, {}), regl, d.get("cle_artiste"))
    lot = limiter(file, fichiers if fichiers is not None else regl["quota"]["fichiers"],
                  minutes if minutes is not None else regl["quota"]["minutes"])
    log(f"Écritures : {len(file)} ressource(s) à analyser, {len(lot)} dans ce passage "
        f"(≈ {cout_estime(lot)['calcul_min']} min de calcul estimées, hors téléchargement)")
    faits = []
    for e in lot:
        temporaire = recuperer is None
        try:
            if recuperer is not None:
                chemin = Path(recuperer(e["release"], e["nom"]))
            elif e["release"].startswith("banque"):
                chemin = bq.chemin_local(e["release"], e["nom"])
            else:
                from . import entrees
                chemin = entrees.recuperer(e["nom"])
            mesures: dict = {}
            a = analyser(chemin, e.get("centre"), regl, e.get("sha256"), mesures=mesures)
        except Exception as x:  # noqa: BLE001 — une ressource illisible ne bloque pas les suivantes
            log(f"✘ {e['release']}/{e['nom']} : analyse impossible ({type(x).__name__}: {str(x)[:120]})")
            continue
        from .commun import maintenant
        a["analyse_le"] = maintenant()
        porteuse = fiche_porteuse(e["release"], e["nom"], index, registre)
        if porteuse is None:
            log(f"✘ {e['release']}/{e['nom']} : fiche introuvable, analyse non gardée")
            continue
        porteuse["ecritures"] = a
        if not d:                                          # fiches réelles : écrites tout de suite
            if any(m is porteuse for m in registre.get("medias", {}).values()):
                md.sauver(registre)
            else:
                ecrire(BANQUE, index)
        if temporaire and chemin.exists():
            chemin.unlink()                                # place libérée : le fichier sera retéléchargé au montage si choisi
        faits.append({**e, "analyse": a, **mesures})
        log(f"✔ {e['release']}/{e['nom']} ({e['motif']}) : {len(a['a_exclure'])} passage(s) à exclure, "
            f"{sum(y - x for x, y in a['exploitables']):.0f} s exploitables sur {a['duree']:.0f} s, confiance {a['confiance']}"
            + (" — À REVOIR" if a["insuffisant"] else ""))
    return faits


def resume(a: dict) -> str:
    """Lecture humaine d'une analyse : 00:00–00:05 exclure (titre au milieu) ; 00:05–00:18 conserver ; …"""
    def hms(t):
        return f"{int(t // 60):02d}:{int(t % 60):02d}"
    lignes = [(f["debut"], f["fin"], f"exclure ({f['raison']}"
               + (", recadrage propre possible" if f.get("recadrage") else "") + ")") for f in a.get("a_exclure") or []]
    lignes += [(x, y, "conserver") for x, y in a.get("exploitables") or []]
    return " ; ".join(f"{hms(x)}–{hms(y)} {quoi}" for x, y, quoi in sorted(lignes))


def main(argv: list[str] | None = None) -> int:
    from .commun import reglages
    p = argparse.ArgumentParser(description="Écritures déjà présentes dans les vidéos sources (analyse par séquence)")
    p.add_argument("action", choices=["liste", "analyser", "fichier"])
    p.add_argument("chemin", nargs="?", type=Path)
    p.add_argument("--fichiers", type=int)
    p.add_argument("--minutes", type=float)
    a = p.parse_args(argv)
    regl = reglage(reglages())
    if a.action == "fichier":
        if not a.chemin:
            raise SystemExit("chemin du fichier obligatoire")
        mesures: dict = {}
        r = analyser(a.chemin, regl=regl, mesures=mesures)
        print(resume(r))
        print(json.dumps({"mesures": mesures, "confiance": r["confiance"], "conserves": r["conserves"]}, ensure_ascii=False))
        return 0
    if a.action == "liste":
        from . import banque as bq, medias as md
        from .commun import CLIPS, DATA, DECISIONS, lire
        file = file_analyse(bq.lire_index(), md.charger(), lire(DATA / "campagnes.json", {}), lire(CLIPS, []),
                            lire(DECISIONS, {}), regl)
        for rang in (1, 2, 3, 4):
            lot = [e for e in file if e["rang"] == rang]
            print(f"priorité {rang} : {json.dumps(cout_estime(lot), ensure_ascii=False)}")
        return 0
    passer(regl, a.fichiers, a.minutes)                    # l'analyse ne dépend pas de `actif` : ce réglage ne touche que le montage
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
