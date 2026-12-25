"""Banque lifestyle intelligente (P1, 25/12) : une vidéo LONGUE devient une liste de PLANS de 3 à 8 s.

- changements de scène (PySceneDetect, gratuit), puis meilleures fenêtres de 3–8 s dans chaque scène
  (netteté, mouvement, lumière ; images noires, floues ou figées écartées) ;
- chaque plan = des TIMECODES dans la vidéo d'origine (`source`, `debut`, `fin`) : aucun fichier copié,
  l'original est conservé tel quel ;
- mesures et sujet par plan (mêmes champs que la banque : luminosité, mouvement, couleurs, netteté, ce que
  montre l'image) + classement : ambiance, énergie, émotion, tempos compatibles ;
- doublons : empreinte d'image (dHash) comparée à tous les plans déjà connus (même scène refilmée, copie) ;
- vidéos 576p acceptées si l'image est nette (palier « réduit »), HD prioritaires au montage (palier).
Les personnes connues ne sont jamais reconnues par leur visage : un artiste n'est noté que s'il est dans le
nom du fichier ou dans le dossier de l'artiste (pas de reconnaissance faciale).
"""
from __future__ import annotations

from pathlib import Path

DUREE_MIN, DUREE_MAX, CIBLE = 3.0, 8.0, 5.5
SEUIL_LONGUE = 20.0          # au-delà, une vidéo est découpée en plans
PLANS_PAR_MINUTE = 8         # au plus (les meilleurs), pour ne pas noyer la banque de plans voisins
ECART_DOUBLON = 6            # bits différents au plus entre deux empreintes = même image


# ------------------------------------------------------------------ découpe
def scenes(video: Path, duree: float) -> list[tuple[float, float]]:
    """Changements de scène ; sans détecteur, la vidéo entière est une scène."""
    try:
        from scenedetect import ContentDetector, detect
        s = [(a.get_seconds(), b.get_seconds()) for a, b in detect(str(video), ContentDetector(threshold=27.0))]
        return s or [(0.0, duree)]
    except Exception:  # noqa: BLE001
        return [(0.0, duree)]


def fenetres(a: float, b: float) -> list[tuple[float, float]]:
    """Fenêtres candidates de 3–8 s dans une scène (on laisse 0,2 s aux bords : pas de coupe à cheval)."""
    a, b = a + 0.2, b - 0.2
    longueur = b - a
    if longueur < DUREE_MIN:
        return []
    if longueur <= DUREE_MAX:
        return [(round(a, 2), round(b, 2))]
    n = max(1, round(longueur / CIBLE))
    pas = longueur / n
    return [(round(a + i * pas, 2), round(a + (i + 1) * pas, 2)) for i in range(n)]


def dhash(gris) -> str:
    """Empreinte 64 bits d'une image (insensible à la taille et à la compression)."""
    import cv2
    p = cv2.resize(gris, (9, 8), interpolation=cv2.INTER_AREA)
    bits = (p[:, 1:] > p[:, :-1]).flatten()
    return "%016x" % int("".join("1" if x else "0" for x in bits), 2)


def distance(h1: str, h2: str) -> int:
    return bin(int(h1, 16) ^ int(h2, 16)).count("1")


def mesurer(cap, fps: float, a: float, b: float) -> dict | None:
    """Mesures rapides d'une fenêtre (5 images) ; None si inutilisable (noire, floue, figée)."""
    import cv2
    import numpy as np
    lum, nets, mouv, hachages, prec = [], [], [], [], None
    for k in range(5):
        cap.set(cv2.CAP_PROP_POS_MSEC, (a + (b - a) * (k + 0.5) / 5) * 1000)
        ok, img = cap.read()
        if not ok:
            continue
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        r = 480 / max(min(g.shape), 1)
        g4 = cv2.resize(g, (max(int(g.shape[1] * r), 1), max(int(g.shape[0] * r), 1)), interpolation=cv2.INTER_AREA)
        nets.append(float(cv2.Laplacian(g4, cv2.CV_64F).var()))
        petit = cv2.resize(g, (160, 90)).astype(np.float32)
        lum.append(float(petit.mean()) / 255)
        if prec is not None:
            mouv.append(float(np.abs(petit - prec).mean()) / 255)
        prec = petit
        if k == 2:
            hachages.append(dhash(g))
    if len(lum) < 3:
        return None
    m = {"luminosite": round(float(np.mean(lum)), 3), "nettete": round(float(np.median(nets)), 1),
         "mouvement": round(min(1.0, float(np.mean(mouv)) * 25) if mouv else 0.0, 3),
         "empreinte": hachages[0] if hachages else None}
    if m["luminosite"] < 0.04 or m["luminosite"] > 0.96:
        return None                                   # image noire ou blanche (fondu, flash)
    return m


def score(m: dict) -> float:
    """Qualité d'un plan pour le montage : net, ni trop sombre ni brûlé, avec un peu de vie."""
    net = min(m["nettete"] / 120.0, 1.0)
    lumiere = 1 - abs(m["luminosite"] - 0.42) * 1.6
    vie = 1 - abs(m["mouvement"] - 0.35)
    return round(0.5 * net + 0.25 * lumiere + 0.25 * vie, 3)


def classer(m: dict) -> dict:
    """Ambiance, énergie, émotion et tempos compatibles (règles simples, explicables)."""
    lum, mv = m.get("luminosite", 0.4), m.get("mouvement", 0.3)
    chaud = 0.0
    for c in m.get("couleurs") or []:
        h = c["hex"].lstrip("#")
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        chaud += c["part"] * ((r - b) / 255)
    ambiance = "nuit" if lum < 0.25 else "jour" if lum > 0.5 else "intérieur"
    energie = "calme" if mv < 0.2 else "énergique" if mv > 0.5 else "moyen"
    if lum < 0.3:
        emotion = "tension" if mv > 0.45 else "mélancolie"
    else:
        emotion = "fête" if mv > 0.45 else "joie" if chaud > 0.05 else "sérénité"
    tempo = {"calme": [60, 95], "moyen": [85, 125], "énergique": [115, 175]}[energie]
    return {"ambiance": ambiance, "energie": energie, "emotion": emotion, "tempo_compatible": tempo,
            "teinte": "chaude" if chaud > 0.05 else "froide" if chaud < -0.05 else "neutre"}


def meilleurs(candidats: list[dict], duree_totale: float) -> list[dict]:
    """Garde les meilleurs plans (PLANS_PAR_MINUTE), sans deux plans qui se chevauchent."""
    plafond = max(1, int(duree_totale / 60 * PLANS_PAR_MINUTE + 0.999))
    garde: list[dict] = []
    for c in sorted(candidats, key=lambda x: -x["score"]):
        if len(garde) >= plafond:
            break
        if all(c["fin"] <= g["debut"] or c["debut"] >= g["fin"] for g in garde):
            garde.append(c)
    return sorted(garde, key=lambda x: x["debut"])


def marquer_doublons(nouveaux: list[dict], connus: dict) -> int:
    """`doublon_de` sur un plan dont l'image du milieu existe déjà (dans la banque ou dans ce lot)."""
    vus = [(nom, f["empreinte"]) for nom, f in connus.items() if f.get("empreinte")]
    n = 0
    for p in nouveaux:
        h = p.get("empreinte")
        if not h:
            continue
        pareil = next((nom for nom, e in vus if distance(h, e) <= ECART_DOUBLON), None)
        if pareil:
            p["doublon_de"] = pareil
            n += 1
        vus.append((p["nom"], h))
    return n


def decouper(video: Path, nom: str, avec_semantique: bool = True) -> list[dict]:
    """Plans d'une vidéo longue : [{nom, source, debut, fin, duree, mesures…, classement…}]."""
    import cv2
    from . import montage
    info = montage.infos_video(video)
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    candidats = []
    for a, b in scenes(video, info["duree"]):
        for x, y in fenetres(a, b):
            m = mesurer(cap, fps, x, y)
            if m:
                candidats.append({"debut": x, "fin": y, **m, "score": score(m)})
    cap.release()
    plans = []
    for c in meilleurs(candidats, info["duree"]):
        p = {"nom": f"{nom}#{c['debut']:.2f}-{c['fin']:.2f}", "source": nom, "debut": c["debut"], "fin": c["fin"],
             "duree": round(c["fin"] - c["debut"], 2), "largeur": info["largeur"], "hauteur": info["hauteur"],
             "orientation": "vertical" if info["hauteur"] > info["largeur"] * 1.1 else
             "horizontal" if info["largeur"] > info["hauteur"] * 1.1 else "carre",
             "son": info["son"], **{k: c[k] for k in ("luminosite", "nettete", "mouvement", "empreinte", "score")}}
        if avec_semantique:
            p.update(_semantique(video, c["debut"], c["fin"]))
        p.update(classer(p))
        plans.append(p)
    return plans


def _semantique(video: Path, a: float, b: float) -> dict:
    """Couleurs et sujet (OpenCLIP s'il est installé) sur l'extrait, sans le garder."""
    import subprocess
    import tempfile
    from . import banque
    with tempfile.TemporaryDirectory() as d:
        ext = Path(d) / "plan.mp4"
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{a:.2f}", "-t", f"{b - a:.2f}", "-i", str(video),
                            "-an", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", str(ext)])
        if r.returncode != 0:
            return {}
        out = {"couleurs": banque.analyser(ext).get("couleurs", [])}
        try:
            from . import semantique
            out.update(semantique.analyser(ext))
        except Exception:  # noqa: BLE001 — sujet non reconnu : la banque fonctionne sans
            pass
        return out


# ------------------------------------------------------------------ stockage
def estimer_stockage(nb_plans: int, *, duree_plan: float = CIBLE, debit_mbps: float = 8.0,
                     part_utile: float = 0.45, debit_travail_mbps: float = 4.0) -> dict:
    """Go nécessaires : (1) plans copiés en fichiers séparés, (2) timecodes dans les originaux,
    (3) timecodes dans une copie de travail allégée (1080p, CRF 23) — l'original restant sur Drive."""
    secondes_plans = nb_plans * duree_plan
    sources = secondes_plans / part_utile
    go = lambda s, mbps: round(s * mbps / 8 / 1024, 1)
    return {"plans": nb_plans, "copies_separees_go": go(secondes_plans, debit_mbps),
            "originaux_go": go(sources, debit_mbps), "copie_travail_go": go(sources, debit_travail_mbps)}
