"""Banque et montages FOOTBALL (28/12, demande du propriétaire).

Banque indépendante des banques Artistes et Lifestyle, organisée par JOUEUR :
- Drive : `Clipping Musique/Football/<Joueur>/` → Release privée `banque-football`, fichiers `<clé>_<nom>.mp4`
  (la clé du joueur en préfixe : `yamal_…`, `benzema_…`) ;
- index : `data/football.json` (joueurs + surnoms, vidéos analysées, PASSAGES exploitables).
Une vidéo de la banque est découpée en passages de 2 à 10 s (changements de scène), mesurés (netteté, lumière,
mouvement, empreinte d'image) puis, avec OpenCLIP (gratuit), classés par action : dribble, accélération, frappe/but,
célébration, regard, entrée sur le terrain, trophée, émotion, entraînement. Plans larges, flous et écrans de texte
sont écartés. Le son des vidéos de football n'est JAMAIS utilisé (seul le morceau est entendu).
Aucune reconnaissance faciale : le joueur est celui du DOSSIER où le propriétaire a déposé la vidéo.

Formats de montage (référence : vidéos TIMAR « SALE IMMIGRÉ », 16–19/12) :
- A1 (M0065) : ~3 s du clip de l'artiste (calé sur sa voix), puis uniquement le même joueur, gros plans,
  plans de 2 à 10 s (≈ 4 s), coupes sur les phrases, images assombries, fin sur un moment fort du joueur ;
- A2 (M0066) : alternance clip de l'artiste (synchro, légèrement éclairci) / même joueur (assombri) sur les phrases ;
- B : football intégral, un seul joueur, aucune image de l'artiste ni de lifestyle.
UN SEUL footballeur par vidéo : jamais compléter avec un autre joueur ; matière insuffisante → `MatiereInsuffisante`.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from .commun import DATA, lire, ecrire

BANQUE = "banque-football"
INDEX = DATA / "football.json"
PLAN_MIN, PLAN_MAX, PLAN_CIBLE = 2.0, 10.0, 4.0
OUVERTURE_ARTISTE = 3.0          # A1 : ~3 s du clip de l'artiste
ECART_OUVERTURE = 10             # bits d'empreinte : en dessous, deux 1res images sont « la même »

# Joueurs de départ (le propriétaire en ajoute depuis Clipping Studio ou en créant un dossier Drive).
JOUEURS = {
    "yamal": {"nom": "Lamine Yamal", "alias": ["lamine", "yamal", "lamine yamal", "lamine jamal", "yamal 19"]},
    "benzema": {"nom": "Karim Benzema", "alias": ["benzema", "benz", "karim", "kb9", "big benz", "benzemà"]},
    "neymar": {"nom": "Neymar", "alias": ["neymar", "ney", "njr", "neymar jr", "neymar junior"]},
    "messi": {"nom": "Lionel Messi", "alias": ["messi", "leo messi", "la pulga", "lionel", "leo"]},
    "ronaldo": {"nom": "Cristiano Ronaldo", "alias": ["ronaldo", "cr7", "cristiano", "cris ronaldo", "siuu"]},
    "mbappe": {"nom": "Kylian Mbappé", "alias": ["mbappe", "kylian", "kmb", "donatello", "mbappé"]},
    "dembele": {"nom": "Ousmane Dembélé", "alias": ["dembele", "dembouz", "ousmane", "dembélé"]},
    "hakimi": {"nom": "Achraf Hakimi", "alias": ["hakimi", "achraf"]},
}

# Ce que montre un passage (OpenCLIP). « plan_large », « texte » et « foule » servent à ÉCARTER.
ACTIONS = {
    "dribble": ["a close-up of a football player dribbling the ball", "a footballer doing a skill move with the ball"],
    "acceleration": ["a football player sprinting fast with the ball", "a footballer running at full speed"],
    "frappe": ["a football player shooting the ball", "a football player scoring a goal", "the ball in the back of the net"],
    "but": ["a football goal being scored, the ball crossing the line into the net",
            "the goalkeeper beaten and the ball in the back of the net"],
    "celebration": ["a football player celebrating a goal", "a footballer celebrating with arms wide open",
                    "a footballer kissing the badge"],
    "regard": ["a close-up of a football player's face", "a focused footballer looking ahead"],
    "entree": ["football players walking onto the pitch from the tunnel", "a footballer walking out of the tunnel"],
    "trophee": ["a footballer holding a trophy", "a footballer with the ballon d'or award", "players lifting a cup"],
    "emotion": ["a footballer crying with emotion", "a footballer hugging his teammates"],
    "entrainement": ["a football training session", "a footballer training on a practice pitch"],
    "plan_large": ["a wide aerial view of a full football stadium", "a wide shot of the whole football pitch from far away"],
    "texte": ["a screen with large text and graphics", "a tv graphic with names and numbers"],
    "foule": ["football fans in the stands", "a crowd of supporters"],
}
UTILES = ("dribble", "acceleration", "frappe", "but", "celebration", "regard", "entree", "trophee", "emotion", "entrainement")
# progression visuelle autour du joueur (début → fin du montage)
PHASES = [(0.0, ("regard", "entree", "entrainement")), (0.2, ("dribble", "acceleration")),
          (0.65, ("but", "frappe", "dribble")), (0.85, ("celebration", "but", "trophee", "emotion"))]
FORMATS = ("A1", "A2", "B")


class MatiereInsuffisante(RuntimeError):
    """Pas assez de passages du joueur choisi : on n'invente rien, on ne mélange pas les joueurs."""


# ------------------------------------------------------------------------------------------ joueurs
def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def cle_libre(nom: str) -> str:
    """Clé d'un nouveau joueur : nom de famille simplifié, sans espace ni « _ » (préfixe des fichiers)."""
    mots = norm(nom).split()
    return (mots[-1] if mots else "joueur")[:20]


def distance(a: str, b: str) -> int:
    if a == b:
        return 0
    prec = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cour = [i]
        for j, cb in enumerate(b, 1):
            cour.append(min(prec[j] + 1, cour[j - 1] + 1, prec[j - 1] + (ca != cb)))
        prec = cour
    return prec[-1]


def joueurs(index: dict | None = None) -> dict:
    """Joueurs connus (départ + ajoutés) : {clé: {nom, alias}}."""
    out = {k: dict(v) for k, v in JOUEURS.items()}
    for k, v in ((index if index is not None else lire(INDEX, {})) or {}).get("joueurs", {}).items():
        base = out.setdefault(k, {"nom": v.get("nom") or k, "alias": []})
        base["alias"] = sorted(set(base.get("alias", [])) | set(v.get("alias") or []) | {norm(v.get("nom", ""))})
        base["nom"] = v.get("nom") or base["nom"]
    return out


def reconnaitre(texte: str, connus: dict | None = None, tolerance: bool = True) -> str | None:
    """Clé du joueur pour un nom, un surnom ou une orthographe proche (« Lamine Jamal », « dembouz », « cr7 »)."""
    connus = connus or joueurs()
    n = norm(texte)
    if not n:
        return None
    for k, v in connus.items():
        noms = {norm(v["nom"]), k} | {norm(a) for a in v.get("alias", [])}
        if n in noms or n.replace(" ", "") in {x.replace(" ", "") for x in noms}:
            return k
    if not tolerance:
        return None
    meilleur, d0 = None, 99
    for k, v in connus.items():
        for x in {norm(v["nom"]), k} | {norm(a) for a in v.get("alias", [])}:
            if len(x) < 4:
                continue
            d = distance(n, x)
            if d < d0 and d <= max(1, len(x) // 5):
                meilleur, d0 = k, d
    return meilleur


def joueurs_cites(paroles: str, connus: dict | None = None) -> list[str]:
    """Joueurs cités dans les paroles (priorité 2 : le rappeur cite un footballeur)."""
    connus = connus or joueurs()
    n = f" {norm(paroles)} "
    out = []
    for k, v in connus.items():
        for x in {norm(v["nom"])} | {norm(a) for a in v.get("alias", []) if len(norm(a)) >= 4}:
            if x and f" {x} " in n and k not in out:
                out.append(k)
    return out


def joueur_du_fichier(nom: str, connus: dict | None = None) -> str | None:
    pref = nom.split("_", 1)[0] if "_" in nom else ""
    connus = connus or joueurs()
    return pref if pref in connus else reconnaitre(Path(nom).stem.replace("-", " "), connus, tolerance=False)


# ------------------------------------------------------------------------------------------ analyse
def fenetres(a: float, b: float) -> list[tuple[float, float]]:
    """Passages de 2 à 10 s dans une scène (longue scène → morceaux d'environ 5 s)."""
    a, b = a + 0.15, b - 0.15
    L = b - a
    if L < PLAN_MIN:
        return []
    if L <= PLAN_MAX:
        return [(round(a, 2), round(b, 2))]
    n = max(2, round(L / 5.0))
    pas = L / n
    return [(round(a + i * pas, 2), round(a + (i + 1) * pas, 2)) for i in range(n)]


DECOUPE = 2            # 28/12 : version du découpage (2 = actions complètes = suites de plans de la compilation)
SEQ_MIN, SEQ_MAX = 2.5, 8.0


def sequences(scenes: list[dict], nom: str, joueur: str, fin_utile: float | None = None) -> list[dict]:
    """Actions complètes : une suite de plans CONSÉCUTIFS de la compilation, qui commence au début d'un plan et finit
    à la fin d'un plan (2,5 à 8 s). Le monteur de la compilation a déjà coupé autour de l'action (dribble entier,
    but jusqu'au filet) : on garde ses coupes au lieu de trancher au milieu d'un plan.
    scenes : [{a, b, nettete, verdure, luminosite, mouvement}] dans l'ordre."""
    out = []
    for i, s0 in enumerate(scenes):
        if s0["b"] - s0["a"] < 0.4:                    # un plan-flash ne commence jamais une action
            continue
        for j in range(i, len(scenes)):
            a, b = s0["a"], scenes[j]["b"]
            L = b - a
            if L > SEQ_MAX + 1e-6 or (fin_utile and b > fin_utile):
                break
            if L < SEQ_MIN:
                continue
            groupe = scenes[i:j + 1]
            if min(x.get("nettete", 99) for x in groupe) < 25:
                break                                   # un plan flou (transition) coupe l'action
            ver = [x.get("verdure", 0) for x in groupe]
            vmoy = sum(v * (x["b"] - x["a"]) for v, x in zip(ver, groupe)) / L
            out.append({"id": hashlib.sha1(f"{nom}:seq:{a:.2f}:{b:.2f}".encode()).hexdigest()[:10], "source": nom,
                        "joueur": joueur, "debut": round(a, 2), "fin": round(b, 2), "duree": round(L, 2),
                        "max": round(L, 2), "plans": j - i + 1, "verdure": round(vmoy, 3),
                        "verdure_max": round(max(ver), 3), "luminosite": round(sum(x.get("luminosite", 0.5) for x in groupe) / len(groupe), 3),
                        "mouvement": round(sum(x.get("mouvement", 0.5) for x in groupe) / len(groupe), 3),
                        "nettete": round(min(x.get("nettete", 99) for x in groupe), 1), "decoupe": DECOUPE})
            p = out[-1]
            p["score"] = round(min(1.0, p["nettete"] / 200) * 0.4 + p["mouvement"] * 0.3 + (1 - abs(p["luminosite"] - 0.5)) * 0.3, 3)
            p["gros_plan"] = round(min(1.0, max(0.0, 1 - (vmoy - 0.15) / 0.6)), 3)
            if vmoy >= 0.78 or max(ver) >= 0.92:
                p["ecarte"], p["ecarte_motif"] = True, "plan trop large : le joueur et le ballon sont trop petits"
    return out


def mesurer_scenes(video: Path) -> list[dict]:
    import cv2
    from . import plans as pl
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    duree = (cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) / fps
    out = []
    for a, b in pl.scenes(video, duree):
        m = pl.mesurer(cap, fps, a, b) or {}
        cap.set(cv2.CAP_PROP_POS_MSEC, (a + b) / 2 * 1000)
        ok, img = cap.read()
        out.append({"a": round(a, 3), "b": round(b, 3), "nettete": m.get("nettete", 0), "luminosite": m.get("luminosite", 0.5),
                    "mouvement": m.get("mouvement", 0.5), "verdure": round(verdure(img), 3) if ok else 0.0})
    cap.release()
    return out


def decouper(video: Path, nom: str, joueur: str) -> list[dict]:
    """Passages exploitables d'une vidéo (sans les étiquettes d'action : voir `etiqueter`)."""
    import cv2
    from . import plans as pl
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    duree = (cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) / fps
    out = []
    for a, b in pl.scenes(video, duree):
        for x, y in fenetres(a, b):
            m = pl.mesurer(cap, fps, x, y)
            if not m or m["nettete"] < 25:          # flou : écarté
                continue
            out.append({"id": hashlib.sha1(f"{nom}:{x}".encode()).hexdigest()[:10], "source": nom, "joueur": joueur,
                        "debut": x, "fin": y, "duree": round(y - x, 2), "max": round(b - 0.15 - x, 2), **m,
                        "score": pl.score(m)})
    cap.release()
    return out


def _textes_clip():
    from . import semantique
    c = semantique._modele()
    if "foot" not in c:
        import open_clip
        import torch
        tok = open_clip.get_tokenizer(semantique.MODELE[0])
        noms, textes = [], []
        for k, phrases in ACTIONS.items():
            for ph in phrases:
                noms.append(k)
                textes.append("a photo of " + ph)
        with torch.no_grad():
            t = c["m"].encode_text(tok(textes))
            t = t / t.norm(dim=-1, keepdim=True)
        c["foot"] = (noms, t)
    return c


VERT_LARGE = 0.65      # 28/12 : part de pelouse au-delà de laquelle un passage est un plan large de match (écarté)


def verdure(img_bgr) -> float:
    """Part de pelouse verte dans l'image (0–1). Un plan large de match est surtout vert ; un gros plan, peu.
    Mesure locale et gratuite : OpenCLIP classait presque tous les plans de match en « gros plan »."""
    import cv2
    h = cv2.cvtColor(cv2.resize(img_bgr, (160, 284)), cv2.COLOR_BGR2HSV)
    return float(((h[..., 0] >= 33) & (h[..., 0] <= 90) & (h[..., 1] > 60) & (h[..., 2] > 50)).mean())


def appliquer_verdure(p: dict, v: float) -> None:
    p["verdure"] = round(v, 3)
    p["gros_plan"] = round(min(1.0, max(0.0, 1 - (v - 0.15) / 0.5)) * (1 - 0.5 * p.get("foule", 0)), 3)
    if v >= VERT_LARGE:
        p["ecarte"] = True
        p["ecarte_motif"] = "plan large de match"


def etiqueter(video: Path, passages: list[dict]) -> int:
    """Actions vues dans chaque passage (3 images par passage). Sans OpenCLIP : rien (le montage marche quand même)."""
    from . import semantique
    if not semantique.disponible() or not passages:
        return 0
    import cv2
    import numpy as np
    import torch
    from PIL import Image
    c = _textes_clip()
    noms, t = c["foot"]
    uniques = list(ACTIONS)
    cap = cv2.VideoCapture(str(video))
    n = 0
    for p in passages:
        imgs, verts = [], []
        for f in (0.2, 0.5, 0.8):
            cap.set(cv2.CAP_PROP_POS_MSEC, (p["debut"] + (p["fin"] - p["debut"]) * f) * 1000)
            ok, img = cap.read()
            if ok:
                verts.append(verdure(img))
                imgs.append(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
        if not imgs:
            continue
        with torch.no_grad():
            v = c["m"].encode_image(torch.stack([c["prep"](im) for im in imgs]))
            v = v / v.norm(dim=-1, keepdim=True)
            sim = (100.0 * v @ t.T).numpy()
        par = np.stack([sim[:, [j for j, x in enumerate(noms) if x == u]].max(axis=1) for u in uniques], axis=1)
        e = np.exp(par - par.max(axis=1, keepdims=True))
        prob = (e / e.sum(axis=1, keepdims=True)).mean(axis=0)
        sc = {u: round(float(prob[k]), 3) for k, u in enumerate(uniques)}
        p["actions"] = {u: sc[u] for u in UTILES}
        p["plan_large"], p["texte"], p["foule"] = sc["plan_large"], sc["texte"], sc["foule"]
        p["gros_plan"] = round(1 - sc["plan_large"] - 0.5 * sc["foule"], 3)
        p["action"] = max(UTILES, key=lambda u: sc[u])
        p["ecarte"] = bool(p.get("ecarte") or sc["texte"] >= 0.4 or sc["foule"] >= 0.5
                           or (p.get("decoupe") != DECOUPE and sc["plan_large"] >= 0.45))
        if p.get("decoupe") != DECOUPE:
            appliquer_verdure(p, sum(verts) / len(verts))
        n += 1
    cap.release()
    return n


MODELE_PERSONNES_URL = ("https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/"
                        "float16/1/efficientdet_lite0.tflite")
TAILLE_MIN = 0.15     # hauteur du plus grand joueur / hauteur de l'image (cadre vertical) sous laquelle un plan est « large »


def _detecteur_personnes():
    """Détecteur de personnes MediaPipe (EfficientDet-Lite0, gratuit, Apache 2.0) ; None s'il ne démarre pas."""
    try:
        import urllib.request
        from mediapipe.tasks import python as mpt
        from mediapipe.tasks.python import vision
        m = Path.home() / ".cache" / "clipping-musique" / "efficientdet_lite0.tflite"
        if not m.exists():
            m.parent.mkdir(parents=True, exist_ok=True)
            urllib.request.urlretrieve(MODELE_PERSONNES_URL, m)
        return vision.ObjectDetector.create_from_options(vision.ObjectDetectorOptions(
            base_options=mpt.BaseOptions(model_asset_path=str(m)), score_threshold=0.3,
            category_allowlist=["person"], max_results=15))
    except Exception as e:  # noqa: BLE001
        print(f"   taille des joueurs : mesure indisponible ({type(e).__name__})")
        return None


def mesurer_tailles(chemin: Path, passages: list[dict], det=None, n: int = 3) -> int:
    """28/12 : `taille_joueur` = taille du plus grand joueur visible dans le cadre VERTICAL (centre 9:16), médiane
    sur n images du passage. Distingue un vrai plan large (joueur minuscule, ~0,05) d'un plan rapproché (≥ 0,25),
    ce que ni la part de pelouse ni OpenCLIP ne faisaient de façon fiable. Pas de reconnaissance faciale."""
    import cv2
    import mediapipe as mp
    import numpy as np
    propre = det is None          # 29/12 : détecteur créé ici → fermé ici (sinon erreur MediaPipe à l'arrêt)
    det = det or _detecteur_personnes()
    if det is None:
        return 0
    try:
        return _mesurer(cv2, mp, np, det, chemin, passages, n)
    finally:
        if propre:
            try:
                det.close()
            except Exception:  # noqa: BLE001
                pass


def _mesurer(cv2, mp, np, det, chemin, passages, n) -> int:
    cap = cv2.VideoCapture(str(chemin))
    k = 0
    try:
        for p in passages:
            if p.get("taille_joueur") is not None:
                continue
            vals = []
            for i in range(n):
                t = p["debut"] + (p["fin"] - p["debut"]) * (i + 0.5) / n
                cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
                ok, img = cap.read()
                if not ok:
                    continue
                h, w = img.shape[:2]
                lv = min(w, int(h * 9 / 16))
                x0 = (w - lv) // 2
                crop = cv2.cvtColor(img[:, x0:x0 + lv], cv2.COLOR_BGR2RGB)
                r = det.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=crop.copy()))
                vals.append(max([d.bounding_box.height / h for d in r.detections] or [0.0]))
            if vals:
                p["taille_joueur"] = round(float(np.median(vals)), 3)
                k += 1
    finally:
        cap.release()
    return k


def indexer(dossier: Path | None = None, etiquettes: bool = False) -> dict:
    """Nouvelles vidéos de `banque-football` → passages dans data/football.json. Rien n'est supprimé des fichiers ;
    une vidéo retirée de la Release sort seulement de l'index."""
    from . import banque as bq
    idx = lire(INDEX, {}) or {}
    idx.setdefault("joueurs", {})
    vids, passages = idx.setdefault("videos", {}), idx.setdefault("passages", [])
    connus = joueurs(idx)
    if dossier:
        noms = [(f.name, f) for f in sorted(dossier.iterdir()) if f.suffix.lower() in bq.EXTENSIONS]
    else:
        try:
            noms = [(n, None) for n in bq.fichiers_release(BANQUE)]
        except RuntimeError as e:
            print(f"✘ {e}")
            return idx
    for nom, f in noms:
        if nom in vids and vids[nom].get("decoupe") == DECOUPE and (vids[nom].get("etiquete") or not etiquettes) \
                and vids[nom].get("tailles"):
            continue
        j = joueur_du_fichier(nom, connus)
        if not j:
            print("✘ une vidéo sans joueur reconnu (préfixe <clé>_ attendu) : ignorée")
            continue
        try:
            chemin = f or bq.chemin_local(BANQUE, nom)
            if nom not in vids or vids[nom].get("decoupe") != DECOUPE:
                ancien = vids.get(nom, {})
                for p in passages:     # anciens passages gardés (vidéos déjà faites), plus jamais choisis
                    if p["source"] == nom and p.get("decoupe") != DECOUPE:
                        p["ancienne_decoupe"] = True
                nouveaux = sequences(mesurer_scenes(chemin), nom, j, ancien.get("fin_utile"))
                passages += nouveaux
                vids[nom] = {**ancien, "joueur": j, "ajoute_le": ancien.get("ajoute_le") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "passages": len(nouveaux), "son": "coupé", "decoupe": DECOUPE, "etiquete": False}
            if etiquettes:
                k = etiqueter(chemin, [p for p in passages if p["source"] == nom and not p.get("ancienne_decoupe")])
                vids[nom]["etiquete"] = k > 0
            if not vids[nom].get("tailles"):
                a_mesurer = [p for p in passages if p["source"] == nom and not p.get("ancienne_decoupe")]
                mesurer_tailles(chemin, a_mesurer)
                vids[nom]["tailles"] = all(p.get("taille_joueur") is not None for p in a_mesurer)
            if not f and chemin.exists():
                chemin.unlink()
        except Exception as e:  # noqa: BLE001
            print(f"✘ analyse impossible ({type(e).__name__})")
            continue
        print(f"✔ {connus[j]['nom']} : {vids[nom]['passages']} passage(s)"
              + (" étiquetés" if vids[nom].get("etiquete") else ""))
    if not dossier:
        try:
            presents = set(bq.fichiers_release(BANQUE))
            for nom in [n for n in vids if n not in presents]:
                vids.pop(nom)
                idx["passages"] = passages = [p for p in passages if p["source"] != nom]
        except RuntimeError:
            pass
    ecrire(INDEX, idx)
    print("Football : " + ", ".join(f"{connus[j]['nom']} {sum(1 for p in passages if p['joueur'] == j)}"
                                    for j in sorted({p['joueur'] for p in passages})) or "Football : vide")
    return idx


# ------------------------------------------------------------------------------------------ montage
def debuts_phrases(mots: list[dict]) -> list[float]:
    out, prec = [], None
    for w in mots:
        if prec is None or w.get("phrase") or w["debut"] - prec >= 0.32:
            out.append(round(w["debut"], 2))
        prec = w["fin"]
    return out


def segments(segs_beat: list[tuple], mots: list[dict], duree: float, premier: tuple[float, float] | None = None,
             cible: float = PLAN_CIBLE) -> list[tuple[float, float, float]]:
    """Plans de 2 à 10 s (≈ 4 s) dont les coupes tombent sur une mesure, de préférence au début d'une phrase.
    `premier` : bornes voulues du 1er plan (A1 : ~3 s de l'artiste)."""
    bornes = sorted({0.0, round(duree, 3)} | {round(a, 3) for a, _, _ in segs_beat if 0 < a < duree})
    ener = {round(a, 3): e for a, _, e in segs_beat}
    phrases = debuts_phrases(mots)

    def pres_phrase(t):
        return min((abs(t - p) for p in phrases), default=9.0)

    out, t, k = [], 0.0, 0
    while duree - t > 1e-3:
        lo, hi = (premier if (k == 0 and premier) else (PLAN_MIN, PLAN_MAX))
        reste = duree - t
        if reste <= hi and reste >= lo:
            out.append((round(t, 3), round(duree, 3), ener.get(round(t, 3), 0.5)))
            break
        cand = [b for b in bornes if t + lo - 1e-3 <= b <= t + hi + 1e-3 and duree - b >= PLAN_MIN - 1e-3]
        if not cand:   # aucune mesure dans la fenêtre : coupe au plus près de la cible, sur une phrase si possible
            b = min(duree - PLAN_MIN, t + cible)
            b = min((p for p in phrases if t + lo <= p <= t + hi and duree - p >= PLAN_MIN), key=lambda p: abs(p - b),
                    default=b)
        else:
            vise = t + ((lo + hi) / 2 if (k == 0 and premier) else cible)
            b = min(cand, key=lambda x: abs(x - vise) * 0.35 + (0 if pres_phrase(x) < 0.4 else 1.2))
        out.append((round(t, 3), round(b, 3), ener.get(round(t, 3), 0.5)))
        t, k = b, k + 1
    return out


def _phase(f: float) -> tuple:
    voulu = PHASES[0][1]
    for seuil, acts in PHASES:
        if f >= seuil:
            voulu = acts
    return voulu


def note(p: dict, voulu: tuple, d: float) -> float:
    acts = p.get("actions") or {}
    s = 1.2 * max((acts.get(a, 0) for a in voulu), default=0) + 0.7 * p.get("gros_plan", 0.5) + 0.6 * p.get("score", 0.5)
    if p.get("max", p["duree"]) + 0.05 < d:          # passage (jusqu'à la fin de sa scène) trop court pour la durée voulue : fortement déconseillé
        s -= 1.5
    return s


def _distance_hash(a: str | None, b: str | None) -> int:
    if not a or not b:
        return 64
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def passages_du_joueur(idx: dict, joueur: str) -> list[dict]:
    """Passages utilisables : ni écartés, ni après la fin utile de la vidéo (générique, texte de fin incrusté…)."""
    vids = idx.get("videos") or {}
    fin = {k: v.get("fin_utile") for k, v in vids.items()}
    def large(p):   # 28/12 : joueur minuscule → écarté, sauf un BUT (il faut voir la frappe et le filet)
        t = p.get("taille_joueur")
        return t is not None and t < TAILLE_MIN and p.get("action") != "but"
    return [dict(p, masques=vids.get(p["source"], {}).get("masques") or [])
            for p in idx.get("passages", []) if p["joueur"] == joueur and not p.get("ecarte")
            and not p.get("ancienne_decoupe") and not (fin.get(p["source"]) and p["fin"] > fin[p["source"]])
            and not large(p)]


def choisir_joueur(idx: dict, mots_paroles: str = "", impose: str = "", deja_pour_le_son: list[str] | None = None,
                   besoin: float = 45.0) -> str:
    """Priorité : joueur imposé (brief) → joueur cité dans les paroles → joueur pas encore pris pour ce son et
    avec assez de matière. Jamais deux joueurs dans la même vidéo."""
    def matiere(j):
        return sum(p["duree"] for p in passages_du_joueur(idx, j))
    if impose:
        j = reconnaitre(impose, joueurs(idx))
        if not j or matiere(j) < besoin * 0.8:
            raise MatiereInsuffisante(f"joueur imposé « {impose} » : pas assez de passages dans la banque Football")
        return j
    candidats = sorted({p["joueur"] for p in idx.get("passages", [])}, key=lambda j: -matiere(j))
    candidats = [j for j in candidats if matiere(j) >= besoin * 0.8]
    if not candidats:
        raise MatiereInsuffisante("banque Football : aucun joueur avec assez de passages")
    cites = [j for j in joueurs_cites(mots_paroles, joueurs(idx)) if j in candidats]
    if cites:
        return cites[0]
    neufs = [j for j in candidats if j not in (deja_pour_le_son or [])]
    return (neufs or candidats)[0]


def composer(fmt: str, segs: list[tuple], passages: list[dict], debut_son: float, graine: str,
             clip: dict | None = None, ouvertures_interdites: list[str] | None = None,
             deja_utilises: set | None = None) -> list[dict]:
    """Liste `choix` (même forme que le reste du moteur) : un élément par segment.
    clip = {"nom", "chemin", "decalage"} (temps du clip = temps du son + décalage) — A1 / A2 seulement."""
    if fmt not in FORMATS:
        raise ValueError(f"format football inconnu : {fmt}")
    if fmt in ("A1", "A2") and not clip:
        raise MatiereInsuffisante("format Football × Artiste sans clip de l'artiste")
    interdits = list(ouvertures_interdites or [])
    duree = segs[-1][1]
    pris: set = set()
    choix = []
    h = int(hashlib.sha1(graine.encode()).hexdigest(), 16)

    def artiste(a, b, k):
        return {"nom": clip["nom"], "plan": {"chemin": clip["chemin"], "debut": 0.0, "nom": clip["nom"]},
                "depart": round(max(0.0, debut_son + a + clip.get("decalage", 0.0)), 3), "duree": round(b - a, 3),
                "origine": "artiste", "filtre": "eq=brightness=0.05:contrast=1.04"}

    def joueur_plan(a, b, k, ouverture=False):
        d = b - a
        voulu = ("regard", "celebration", "dribble") if ouverture else _phase((a + b) / 2 / duree)
        if b >= duree - 0.05:      # 28/12 : la vidéo finit sur une célébration / émotion (méthode TIMAR : le bisou)
            voulu = ("celebration", "emotion", "trophee")
        libres = [p for p in passages if p["id"] not in pris
                  and not any(p["source"] == q["source"] and p["debut"] < q["fin"] and q["debut"] < p["fin"]
                              for q in passages if q["id"] in pris)]
        if ouverture:
            libres = [p for p in libres if all(_distance_hash(p.get("empreinte"), x) > ECART_OUVERTURE
                                               for x in interdits)] or libres
        if not libres:
            raise MatiereInsuffisante("pas assez de passages différents de ce joueur pour toute la vidéo")
        deja = deja_utilises or set()
        # 28/12 : variantes d'un même son différentes (passages déjà vus pénalisés, petit tirage propre à la variante)
        libres.sort(key=lambda p: -(note(p, voulu, d) - (0.9 if p["id"] in deja else 0)
                                    + ((int(p["id"], 16) ^ h) % 97) / 97 * 0.35))
        p = libres[0]
        pris.add(p["id"])
        depart = round((p["duree"] - d) / 2, 3) if p["duree"] > d else 0.0   # centré ; sinon déborde dans la scène
        return {"nom": p["source"], "plan": {"banque": BANQUE, "source": p["source"], "nom": p["source"],
                                             "debut": p["debut"], "empreinte": p.get("empreinte")},
                "depart": depart, "duree": round(d, 3), "origine": "football", "joueur": p["joueur"],
                "action": p.get("action"), "passage": p["id"], "masques": p.get("masques") or []}

    # 28/12 : un plan football ne déborde jamais de sa scène : segment trop long pour la matière → coupé en deux
    plus_long = max((p.get("max", p["duree"]) for p in passages), default=PLAN_MAX)
    coupes = []
    for k, (a, b, e) in enumerate(segs):
        football_ici = not ((fmt == "A1" and k == 0) or (fmt == "A2" and k % 2 == 0))
        while football_ici and b - a > min(plus_long, 6.0) * 1.15 and (b - a) / 2 >= PLAN_MIN:
            m = round(a + (b - a) / 2, 3)
            coupes.append((a, m, football_ici))
            a = m
        coupes.append((a, b, football_ici))
    for k, (a, b, foot) in enumerate(coupes):
        if not foot:
            choix.append(artiste(a, b, k))
        else:
            choix.append(joueur_plan(a, b, k, ouverture=(fmt == "B" and k == 0)))
    js = {x["joueur"] for x in choix if x["origine"] == "football"}
    if len(js) > 1:   # garde-fou : jamais deux footballeurs dans la même vidéo
        raise RuntimeError("règle « un seul footballeur » violée")
    return choix


def composer_actions(fmt: str, temps: list[float], duree: float, passages: list[dict], debut_son: float,
                     graine: str, clip: dict | None = None, ouvertures_interdites: list[str] | None = None,
                     deja_utilises: set | None = None) -> tuple[list[dict], list[tuple]]:
    """28/12 (retour du propriétaire : « on voit bien Lamine, le ballon, les dribbles, les buts complets ») :
    chaque plan football est une ACTION COMPLÈTE jouée depuis son début, et la coupe tombe sur un temps de la
    musique situé juste avant (ou pile à) la fin de l'action — jamais après, pour ne pas montrer le plan suivant
    de la compilation. Les longueurs des plans s'adaptent donc aux actions, pas l'inverse.
    temps : temps de la musique (s, relatifs au début du passage). Renvoie (choix, segments)."""
    if fmt not in FORMATS:
        raise ValueError(f"format football inconnu : {fmt}")
    if fmt in ("A1", "A2") and not clip:
        raise MatiereInsuffisante("format Football × Artiste sans clip de l'artiste")
    temps = sorted({round(x, 3) for x in temps if 0 < x < duree} | {round(duree, 3)})
    h = int(hashlib.sha1(graine.encode()).hexdigest(), 16)
    deja = deja_utilises or set()
    interdits = list(ouvertures_interdites or [])
    pris: list[dict] = []
    choix, segs = [], []

    def chevauche(p):
        return any(p["source"] == q["source"] and p["debut"] < q["fin"] and q["debut"] < p["fin"] for q in pris)

    def artiste(a, b):
        return {"nom": clip["nom"], "plan": {"chemin": clip["chemin"], "debut": 0.0, "nom": clip["nom"]},
                "depart": round(max(0.0, debut_son + a + clip.get("decalage", 0.0)), 3), "duree": round(b - a, 3),
                "origine": "artiste", "filtre": "eq=brightness=0.05:contrast=1.04"}

    def coupe_artiste(t, lo, hi, vise):
        c = [x for x in temps if t + lo <= x <= t + hi and duree - x >= PLAN_MIN]
        return min(c, key=lambda x: abs(x - (t + vise))) if c else min(duree, t + vise)

    t, k = 0.0, 0
    while duree - t > 0.3:
        tour_artiste = (fmt == "A1" and k == 0) or (fmt == "A2" and k % 2 == 0)
        if tour_artiste:
            b = coupe_artiste(t, 2.4, 3.6, 3.0) if fmt == "A1" else coupe_artiste(t, 2.0, 4.5, 3.0)
            choix.append(artiste(t, b)); segs.append((round(t, 3), round(b, 3), 0.5))
            t, k = b, k + 1
            continue
        reste = duree - t
        dernier_possible = reste <= SEQ_MAX + 0.05
        voulu = _phase((t + 2) / duree)
        if t == 0:
            voulu = ("regard", "celebration", "dribble")
        meilleurs = []
        for p in passages:
            if p["id"] in {q["id"] for q in pris} or chevauche(p):
                continue
            if t == 0 and interdits and not all(_distance_hash(p.get("empreinte"), x) > ECART_OUVERTURE for x in interdits):
                continue
            L = p["duree"]
            if dernier_possible and L >= reste - 0.05:
                b, perte = duree, L - reste                  # dernier plan : l'action remplit la fin du morceau
                v = ("celebration", "but", "emotion", "trophee")
            else:
                c = [x for x in temps if t + max(PLAN_MIN, L * 0.8) <= x <= t + L + 0.04 and duree - x >= PLAN_MIN]
                if not c:
                    continue
                b = max(c)                                   # le plus près possible de la fin de l'action
                perte, v = (t + L) - b, voulu
            sc = note(p, v, b - t) - 2.0 * max(0.0, perte) - (0.9 if p["id"] in deja else 0) \
                + ((int(p["id"], 16) ^ h) % 97) / 97 * 0.35
            meilleurs.append((sc, p, b))
        if not meilleurs:
            raise MatiereInsuffisante("pas assez d'actions différentes de ce joueur pour toute la vidéo")
        sc, p, b = max(meilleurs, key=lambda x: x[0])
        pris.append(p)
        choix.append({"nom": p["source"], "plan": {"banque": BANQUE, "source": p["source"], "nom": p["source"],
                                                   "debut": p["debut"], "empreinte": p.get("empreinte")},
                      "depart": 0.0, "duree": round(b - t, 3), "origine": "football", "joueur": p["joueur"],
                      "action": p.get("action"), "passage": p["id"], "masques": p.get("masques") or [],
                      "action_complete": round(min(1.0, (b - t) / p["duree"]), 2)})
        segs.append((round(t, 3), round(b, 3), 0.5))
        t, k = b, k + 1
    if len({x["joueur"] for x in choix if x["origine"] == "football"}) > 1:
        raise RuntimeError("règle « un seul footballeur » violée")
    return choix, segs


def verifier(choix: list[dict], fmt: str) -> list[str]:
    """Contrôle final : un seul joueur, pas de lifestyle, pas d'artiste en format B, durées 2–10 s."""
    pb = []
    js = {x.get("joueur") for x in choix if x["origine"] == "football"}
    if len(js) != 1:
        pb.append(f"{len(js)} footballeurs dans la vidéo (1 attendu)")
    if any(x["origine"] not in ("football", "artiste") for x in choix):
        pb.append("images hors football / artiste")
    if fmt == "B" and any(x["origine"] == "artiste" for x in choix):
        pb.append("image de l'artiste en football intégral")
    if any(x["duree"] > PLAN_MAX + 0.05 for x in choix[1:]):
        pb.append("plan de plus de 10 s")
    return pb


def decalage_clip(clip: Path, son: Path, debut: float, duree: float) -> float:
    """Où se trouve le passage du SON dans le clip de l'artiste (temps clip = temps son + décalage), par
    corrélation des attaques. 0 si le clip ne contient pas le morceau (le clip n'est alors pas « synchro »)."""
    import librosa
    import numpy as np
    sr, hop = 11025, 256
    def charger(f, debut=0.0, duree=None):     # ffmpeg lit tous les formats (m4a, mp4…)
        cmd = ["ffmpeg", "-v", "error", "-ss", f"{debut:.3f}", "-i", str(f)] + (["-t", f"{duree:.3f}"] if duree else [])
        r = subprocess.run(cmd + ["-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True)
        return np.frombuffer(r.stdout, dtype=np.float32)
    a = charger(son, max(0.0, debut), min(duree, 30))
    b = charger(clip)
    if len(a) < sr * 3 or len(b) < len(a):
        return 0.0
    ea = librosa.onset.onset_strength(y=a, sr=sr, hop_length=hop)
    eb = librosa.onset.onset_strength(y=b, sr=sr, hop_length=hop)
    ea = (ea - ea.mean()) / (ea.std() + 1e-6)
    eb = (eb - eb.mean()) / (eb.std() + 1e-6)
    corr = np.correlate(eb, ea, mode="valid") / len(ea)
    k = int(np.argmax(corr))
    if corr[k] < 0.25:
        return 0.0
    return round(k * hop / sr - debut, 3)


# ------------------------------------------------------------------------------------------ décision et quotas
MOTS_AMBIANCE = ("drill", "trap", "hardcore", "egotrip", "ego trip", "motivation", "ambition", "reussite", "agressif")


def declenchement(brief: str = "", paroles: str = "", ambiance: str = "", energie: float = 0.0,
                  part_ce_mois: float = 0.0, plafond: float = 0.15) -> dict:
    """Faut-il proposer une variante Football ? 1) le brief le demande ; 2) un joueur est cité dans les paroles ;
    3) ambiance énergique (drill, trap, ego trip…) ET quota mensuel du compte pas atteint (15 % par défaut)."""
    b = norm(brief)
    if re.search(r"\b(foot|football|soccer|footballeur|joueur de foot)\b", b) or joueurs_cites(brief):
        return {"football": True, "raison": "brief", "joueur": (joueurs_cites(brief) or [""])[0], "obligatoire": True}
    cites = joueurs_cites(paroles)
    if cites:
        return {"football": True, "raison": "paroles", "joueur": cites[0], "obligatoire": False}
    amb = norm(ambiance)
    if (any(m in amb for m in MOTS_AMBIANCE) or energie >= 0.66) and part_ce_mois < plafond:
        return {"football": True, "raison": "ambiance", "joueur": "", "obligatoire": False}
    return {"football": False, "raison": "", "joueur": "", "obligatoire": False}


def part_football(clips: list[dict], compte: str, mois: str) -> float:
    """Part des vidéos football spontanées (hors campagnes qui l'exigent) d'un compte sur un mois (AAAA-MM)."""
    du = [c for c in clips if c.get("compte_cible") == compte and str(c.get("cree_le") or c.get("date") or "")[:7] == mois]
    if not du:
        return 0.0
    foot = [c for c in du if str(c.get("format_montage", "")).startswith("football") and not c.get("football_impose")]
    return len(foot) / len(du)


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["indexer", "etiqueter", "joueurs"])
    a = p.parse_args(argv)
    if a.action == "joueurs":
        print(json.dumps({k: v["nom"] for k, v in joueurs().items()}, ensure_ascii=False))
        return 0
    indexer(etiquettes=(a.action == "etiqueter"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
