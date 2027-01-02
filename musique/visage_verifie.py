"""Vérification FINE d'un « visage » candidat à l'ouverture (01/01/2027) : moins de faux positifs.

Le détecteur rapide (cadrage._Detecteur) se trompe parfois : un objet pris pour un visage « de face, net, seul », ou un visage
caché par des mains accepté. Avant de proposer une ouverture, le candidat est relu sur plusieurs images CONSÉCUTIVES :
  1. STABILITÉ : un visage sur au moins 3 images de suite (une détection isolée ne compte pas) ; s'il saute de place ou
     de taille (changement de plan), le candidat est « incertain » ;
  2. CONFIRMATION EN GROS PLAN : la zone est agrandie et redonnée au détecteur précis ; un vrai visage y est retrouvé, un
     objet presque jamais ;
  3. GÉOMÉTRIE des repères du détecteur précis (yeux, nez, bouche) : nez sous les yeux, bouche sous le nez, dans le cadre ;
  4. MAINS (MediaPipe Hand Landmarker, gratuit) : une main qui couvre le visage ;
  5. REPÈRES COMPLETS (MediaPipe Face Landmarker, gratuit) : introuvables quand le bas du visage est couvert (cagoule, masque)
     ou la tête très tournée → le candidat reste « incertain », jamais « valide ».
Verdict : « valide », « incertain » ou « rejete », toujours avec un motif lisible. Une mesure impossible (modèle absent)
ne donne jamais « valide ». Aucun seuil existant n'est modifié : ces contrôles s'AJOUTENT à ceux d'ouverture.fenetres.

Un visage « valide » n'est PAS une identité : il dit qu'une personne se voit bien, pas de qui il s'agit.
"""
from __future__ import annotations

import math
import urllib.request
from pathlib import Path

CACHE = Path.home() / ".cache" / "clipping-musique"
BASE_URL = "https://storage.googleapis.com/mediapipe-models/"
MODELES = {"mains": ("hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task", "hand_landmarker.task"),
           "reperes": ("face_landmarker/face_landmarker/float16/latest/face_landmarker.task", "face_landmarker.task")}
VERSION = 1
DUREE, IMAGES = 1.0, 5            # fenêtre relue au début du candidat, nombre d'images
IMAGES_MIN = 3                    # visage présent sur au moins 3 images de suite
DEPLACEMENT_MAX = 1.5             # centre déplacé de plus de 1,5 × la taille du visage entre deux images : ce n'est plus le même plan
TAILLE_VARIATION = (0.5, 2.0)     # rapport de taille toléré entre deux images
DEMI_COTE = 1.3                   # gros plan : carré de 2,6 × la taille du visage
COTE_ZOOM = 384
PART_CONFIRMEE = 0.6              # part des images où le gros plan doit retrouver le visage
MAIN_COUVRE = 0.25                # part de la boîte du visage sous une main
PART_MAIN = 0.4                   # part des images avec une main devant : au-delà, rejet
PART_REPERES = 0.6                # part des images où les repères complets doivent être trouvés
BOUCHE_AMPLITUDE = 0.12           # variation d'ouverture de la bouche (0–1) qui montre qu'elle bouge


def _modele(cle: str) -> Path | None:
    """Fichier du modèle (téléchargé une fois, comme celui du détecteur de visages). None : indisponible."""
    url, nom = MODELES[cle]
    f = CACHE / nom
    try:
        if not f.exists():
            CACHE.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".part")
            urllib.request.urlretrieve(BASE_URL + url, tmp)
            tmp.replace(f)
        return f
    except Exception:  # noqa: BLE001 - réseau coupé : la mesure est « non faite », jamais supposée bonne
        return None


def geometrie(reperes: list, boite: tuple[float, float, float, float]) -> bool | None:
    """Repères du détecteur précis (œil, œil, nez, bouche, …) plausibles pour un visage ? None : pas de repères."""
    if not reperes or len(reperes) < 4:
        return None
    (ax, ay), (bx, by), (nx, ny), (mx, my) = [tuple(map(float, p)) for p in reperes[:4]]
    cx, cy, w, h = boite
    ecart = math.hypot(bx - ax, by - ay)
    if w <= 0 or h <= 0 or ecart < 0.12 * w or ecart > 0.8 * w:
        return False
    if abs(math.degrees(math.atan2(by - ay, bx - ax) if bx >= ax else math.atan2(ay - by, ax - bx))) > 45:
        return False
    # axe « vers le bas du visage » : perpendiculaire à la ligne des yeux, du côté de la bouche
    ux, uy = (bx - ax) / ecart, (by - ay) / ecart
    px, py = -uy, ux
    if py < 0:
        px, py = -px, -py
    ox, oy = (ax + bx) / 2, (ay + by) / 2
    nez, bouche = (nx - ox) * px + (ny - oy) * py, (mx - ox) * px + (my - oy) * py
    if not (0.02 * h <= nez <= 0.6 * h and nez + 0.03 * h <= bouche <= 0.95 * h):
        return False
    return all(cx - 0.6 * w <= x <= cx + 0.6 * w and cy - 0.6 * h <= y <= cy + 0.6 * h for x, y in ((ax, ay), (bx, by), (nx, ny), (mx, my)))


class Verificateur:
    """Mesures d'UNE image. `mains(img)` → [(x0, y0, x1, y1)] en parts de l'image ; `reperes(img)` → None (pas de visage
    complet) ou l'ouverture de la bouche (0–1). « auto » charge les modèles MediaPipe ; None = mesure non faite."""

    def __init__(self, detecteur=None, mains="auto", reperes="auto"):
        from . import cadrage
        self.det = detecteur or cadrage._Detecteur()
        self.mains = self._charger_mains() if mains == "auto" else mains
        self.reperes = self._charger_reperes() if reperes == "auto" else reperes

    @staticmethod
    def _image(img_bgr):
        import cv2
        import mediapipe as mp
        import numpy as np
        return mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)))

    def _charger_mains(self):
        try:
            from mediapipe.tasks import python as mpt
            from mediapipe.tasks.python import vision
            f = _modele("mains")
            if not f:
                return None
            m = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
                base_options=mpt.BaseOptions(model_asset_path=str(f)), num_hands=4, min_hand_detection_confidence=0.3))

            def mains(img):
                r = m.detect(self._image(img))
                return [(min(p.x for p in h), min(p.y for p in h), max(p.x for p in h), max(p.y for p in h)) for h in r.hand_landmarks]
            self._mains = m              # gardé en vie
            return mains
        except Exception:  # noqa: BLE001
            return None

    def _charger_reperes(self):
        try:
            from mediapipe.tasks import python as mpt
            from mediapipe.tasks.python import vision
            f = _modele("reperes")
            if not f:
                return None
            m = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
                base_options=mpt.BaseOptions(model_asset_path=str(f)), output_face_blendshapes=True, num_faces=1))

            def reperes(img):
                r = m.detect(self._image(img))
                if not r.face_landmarks:
                    return None
                b = {x.category_name: x.score for x in (r.face_blendshapes[0] if r.face_blendshapes else [])}
                return float(b.get("jawOpen", 0.0))
            self._reperes = m
            return reperes
        except Exception:  # noqa: BLE001
            return None

    def examiner(self, img_bgr, visage: tuple[float, float, float, float]) -> dict:
        """{zoom, geometrie, main, reperes, bouche} pour le visage (cx, cy, l, h en px de `img_bgr`). None = non mesuré."""
        import cv2
        H, W = img_bgr.shape[:2]
        cx, cy, w, h = visage
        c = DEMI_COTE * max(w, h)
        x0, y0, x1, y1 = int(max(0, cx - c)), int(max(0, cy - c)), int(min(W, cx + c)), int(min(H, cy + c))
        if x1 - x0 < 8 or y1 - y0 < 8:
            return {"zoom": 0.0, "geometrie": None, "main": None, "reperes": None, "bouche": None}
        e = COTE_ZOOM / (x1 - x0)
        z = cv2.resize(img_bgr[y0:y1, x0:x1], (COTE_ZOOM, max(8, int(round((y1 - y0) * e)))))
        zh = z.shape[0]
        ax, ay, aw, ah = (cx - x0) * e, (cy - y0) * e, w * e, h * e          # le visage attendu, dans le gros plan
        out = {"zoom": None, "geometrie": None, "main": None, "reperes": None, "bouche": None}
        if getattr(self.det, "mp", True):        # détecteur de secours : pas de confirmation possible
            proches = [v for v in self.det.visages(z) if abs(v[0] - ax) <= 0.45 * aw and abs(v[1] - ay) <= 0.45 * ah
                       and 0.45 <= v[3] / max(ah, 1) <= 2.2]
            if proches:
                v = max(proches, key=lambda v: (getattr(self.det, "scores", {}).get(v) or 0, v[2] * v[3]))
                s = getattr(self.det, "scores", {}).get(v)
                out["zoom"] = float(s) if s is not None else 1.0
                out["geometrie"] = geometrie(getattr(self.det, "reperes", {}).get(v) or [], v)
            else:
                out["zoom"] = 0.0
        if self.mains:
            try:
                fx0, fy0, fx1, fy1 = (ax - aw / 2) / COTE_ZOOM, (ay - ah / 2) / zh, (ax + aw / 2) / COTE_ZOOM, (ay + ah / 2) / zh
                aire = max((fx1 - fx0) * (fy1 - fy0), 1e-6)
                out["main"] = round(max((max(0.0, min(fx1, b[2]) - max(fx0, b[0])) * max(0.0, min(fy1, b[3]) - max(fy0, b[1])) / aire
                                         for b in self.mains(z)), default=0.0), 3)
            except Exception:  # noqa: BLE001
                out["main"] = None
        if self.reperes:
            try:
                b = self.reperes(z)
                out["reperes"], out["bouche"] = b is not None, (round(float(b), 3) if b is not None else None)
            except Exception:  # noqa: BLE001
                out["reperes"] = None
        return out


def stable(boites: list) -> bool:
    """Le même visage d'une image à la suivante : ni saut de place, ni saut de taille."""
    for a, b in zip(boites, boites[1:]):
        t = max(a[3], b[3], 1e-6)
        if math.hypot(b[0] - a[0], b[1] - a[1]) > DEPLACEMENT_MAX * t or not TAILLE_VARIATION[0] <= b[3] / max(a[3], 1e-6) <= TAILLE_VARIATION[1]:
            return False
    return True


def verdict(mesures: list[dict], boites: list, regardees: int | None = None) -> dict:
    """Verdict d'un candidat d'après les mesures de ses images consécutives (fonction pure).
    {verdict: valide | incertain | rejete, motifs: [...], couvert: bool | None, images, mesures: {…}}"""
    n, regardees = len(mesures), regardees if regardees is not None else len(mesures)
    rejets, doutes = [], []
    if n < IMAGES_MIN or n < PART_CONFIRMEE * regardees:
        rejets.append(f"visage présent sur {n} image(s) sur {regardees} : pas assez stable pour une ouverture")
    elif not stable(boites):
        doutes.append("le visage change de place ou de taille d'une image à l'autre (changement de plan pendant l'ouverture ?)")
    zooms = [m["zoom"] for m in mesures if m.get("zoom") is not None]
    mains = [m["main"] for m in mesures if m.get("main") is not None]
    reperes = [m["reperes"] for m in mesures if m.get("reperes") is not None]
    geo = [m["geometrie"] for m in mesures if m.get("geometrie") is not None]
    devant = sum(1 for x in mains if x >= MAIN_COUVRE)
    if mains and devant >= PART_MAIN * len(mains) and devant:
        rejets.append(f"visage caché par une main ({devant} image(s) sur {len(mains)})")
    elif devant:
        doutes.append(f"main devant le visage sur {devant} image(s) sur {len(mains)}")
    confirmees = sum(1 for z in zooms if z > 0)
    if zooms and confirmees < PART_CONFIRMEE * len(zooms):
        rejets.append(f"non confirmé en gros plan ({confirmees} image(s) sur {len(zooms)}) : objet pris pour un visage, ou visage caché")
    elif geo and sum(1 for g in geo if not g) > len(geo) / 2:
        rejets.append("repères yeux / nez / bouche incohérents pour un visage")
    couvert = None
    if reperes:
        couvert = sum(1 for r in reperes if r) < PART_REPERES * len(reperes)
        if couvert:
            doutes.append("visage partiellement couvert ou tourné (cagoule, masque, lunettes, capuche…) : repères complets introuvables")
    manque = [nom for nom, lot in (("confirmation en gros plan", zooms), ("détection des mains", mains), ("repères complets", reperes)) if not lot]
    if manque and mesures:
        doutes.append("vérification incomplète (" + ", ".join(manque) + " non mesuré) : à regarder")
    bouches = [m["bouche"] for m in mesures if m.get("bouche") is not None]
    return {"verdict": "rejete" if rejets else "incertain" if doutes else "valide", "motifs": rejets + doutes, "couvert": couvert,
            "images": n, "regardees": regardees, "version": VERSION,
            "mesures": {"gros_plan": f"{confirmees}/{len(zooms)}" if zooms else None, "mains": f"{devant}/{len(mains)}" if mains else None,
                        "reperes": f"{sum(1 for r in reperes if r)}/{len(reperes)}" if reperes else None,
                        "bouche": [min(bouches), max(bouches)] if bouches else None}}


def bouche_bouge(v: dict) -> bool | None:
    """La bouche s'ouvre et se ferme pendant la fenêtre relue ? None : non mesurable (bouche couverte, repères absents)."""
    b = ((v or {}).get("mesures") or {}).get("bouche")
    if not b or (v.get("couvert") is not False):
        return None
    return (b[1] - b[0]) >= BOUCHE_AMPLITUDE


_PARTAGE: dict = {}


def verificateur_commun() -> Verificateur:
    """Un seul chargement des modèles par exécution."""
    if "v" not in _PARTAGE:
        _PARTAGE["v"] = Verificateur()
    return _PARTAGE["v"]


def verifier(video: Path, t: float, attendu: float | None = None, verificateur: Verificateur | None = None,
             duree: float = DUREE, images: int = IMAGES) -> dict:
    """Relit `images` images de `video` à partir de `t` (s) et rend le verdict du visage principal (le plus proche de
    `attendu`, position horizontale en px de la source, sinon le plus grand). Ne modifie rien."""
    import cv2
    ver = verificateur or verificateur_commun()
    cap = cv2.VideoCapture(str(video))
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    mesures, boites, regardees, precedent = [], [], 0, None
    for k in range(images):
        cap.set(cv2.CAP_PROP_POS_MSEC, 1000 * (t + duree * k / max(images - 1, 1)))
        ok, img = cap.read()
        if not ok:
            break
        regardees += 1
        e = min(1.0, 640 / max(W, H, 1))
        p = cv2.resize(img, (max(2, int(W * e)), max(2, int(H * e)))) if e < 1 else img
        vs = [tuple(c / e for c in v) for v in ver.det.visages(p)]
        if not vs:
            continue
        ref = precedent[0] if precedent else attendu
        v = min(vs, key=lambda v: abs(v[0] - ref)) if ref is not None else max(vs, key=lambda v: v[2] * v[3])
        if precedent is None and attendu is not None and abs(v[0] - attendu) > 1.5 * v[2]:
            continue                                    # ce n'est pas le visage du candidat
        precedent = v
        boites.append(v)
        mesures.append(ver.examiner(img, v))
    cap.release()
    return verdict(mesures, boites, regardees)
