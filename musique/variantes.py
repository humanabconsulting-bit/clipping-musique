"""Vidéos VRAIMENT différentes pour un même son (étape 2 du plan, 23/12 ; règle 10 du 20/12).

- Ouverture : la 1re image sert de miniature TikTok → le 1er plan ne reprend JAMAIS une vidéo source déjà utilisée
  en ouverture pour le même son (même artiste + même titre). En mode base, si l'ouverture de la base a déjà servi,
  la vidéo commence par un extrait.
- Dans une vidéo : jamais deux fois le même moment d'une même vidéo source (fenêtres qui se chevauchent).
- Après le montage : empreinte visuelle (dHash 64 bits, gratuit, calculé ici) de la 1re image et de 8 images
  réparties, enregistrée dans clips.json, puis comparaison avec les vidéos du même son :
  `meme_debut` (1re image presque identique) et `quasi_doublon` (vidéo presque identique), avec le code concerné.
  Ce sont des SIGNALEMENTS (journal + clips.json) : la décision reste au propriétaire dans la salle de projection.
"""
from __future__ import annotations

import subprocess
import unicodedata
from pathlib import Path

NB_IMAGES = 8
SEUIL_IMAGE = 10          # bits différents (sur 64) en dessous desquels deux images sont « presque identiques »
SEUIL_DEBUT = 8           # 1re image : plus strict (miniature)
PART_DOUBLON = 0.6        # ≥ 60 % d'images presque identiques (ou de plans identiques) → quasi-doublon


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return " ".join(t.split())


def meme_son(clips: list[dict], artiste: str, titre: str, sauf: str = "") -> list[dict]:
    """Vidéos déjà faites pour le même son (même artiste, même titre ; titre vide = pas de comparaison)."""
    if not _norm(titre):
        return []
    return [c for c in clips if c.get("artiste") == artiste and _norm(c.get("titre_son", "")) == _norm(titre)
            and c.get("code") != sauf and not c.get("essai")]      # un essai jamais publié ne bloque pas la vraie vidéo


def ouvertures(clips_son: list[dict]) -> dict[str, list[float]]:
    """Vidéos sources déjà utilisées en ouverture pour ce son : nom → départs."""
    r: dict[str, list[float]] = {}
    for c in clips_son:
        p = (c.get("plans") or [None])[0]
        if p and p.get("nom"):
            r.setdefault(p["nom"], []).append(float(p.get("depart") or 0))
    return r


def ouverture_libre(nom: str, depart: float, deja: dict[str, list[float]]) -> bool:
    """Une vidéo source déjà utilisée en ouverture est interdite en ouverture, quel que soit le moment
    (deux moments proches d'une même vidéo donnent souvent la même image)."""
    return nom not in deja


def chevauche(fenetres: list[tuple[float, float]], depart: float, duree: float, marge: float = 0.2) -> bool:
    return any(depart < b + marge and a < depart + duree + marge for a, b in fenetres)


def depart_libre(duree_source: float, duree: float, fenetres: list[tuple[float, float]], prefere: float) -> float | None:
    """Un départ dans la vidéo source qui ne reprend aucun moment déjà utilisé dans CETTE vidéo (None si impossible)."""
    from math import ceil, floor, isfinite
    if not all(map(isfinite, (duree_source, duree, prefere))) or duree <= 0 or duree_source < duree:
        return None
    # Départs au centième : tester les bornes des espaces libres plutôt que 21 points arbitraires.
    maximum = floor((duree_source - duree) * 100 + 1e-8)
    cible = min(max(round(prefere * 100), 0), maximum)
    essais = {0, maximum, cible}
    for a, b in fenetres:
        essais.add(ceil((b + 0.2) * 100 - 1e-8))
        essais.add(floor((a - duree - 0.2) * 100 + 1e-8))
    for cent in sorted(essais, key=lambda x: (abs(x - cible), x)):
        if 0 <= cent <= maximum and not chevauche(fenetres, cent / 100, duree, marge=0.2 - 1e-9):
            return cent / 100
    return None


# ---------------------------------------------------------------- empreintes visuelles
# Les paroles s'affichent au MILIEU de l'image (même passage = mêmes mots aux mêmes moments) : on ne compare que
# le haut (36 %) et le bas (34 %) de l'image, pour juger les IMAGES et pas le texte.
FILTRE_SANS_TEXTE = ("[0:v]split[a][b];[a]crop=iw:ih*0.36:0:0[h];[b]crop=iw:ih*0.34:0:ih*0.66[l];"
                     "[h][l]vstack,scale=9:8:flags=area,format=gray")


def _dhash(img) -> int:
    """dHash 64 bits d'une image en niveaux de gris 9×8 (tableau numpy)."""
    diff = img[:, 1:] > img[:, :-1]
    return int("".join("1" if b else "0" for b in diff.flatten()), 2)


def _images(video: Path, temps: list[float]) -> list[int]:
    import numpy as np          # ici seulement : la publication tourne sur une installation légère, sans numpy
    hs = []
    for t in temps:
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
                            "-filter_complex", FILTRE_SANS_TEXTE, "-f", "rawvideo", "-"],
                           capture_output=True, check=True)
        if len(r.stdout) >= 72:
            hs.append(_dhash(np.frombuffer(r.stdout[:72], dtype=np.uint8).reshape(8, 9).astype(int)))
    return hs


def empreinte(video: Path, duree: float) -> dict:
    """Empreinte d'une vidéo finie : 1re image + NB_IMAGES images réparties (hexadécimal)."""
    temps = [duree * (k + 0.5) / NB_IMAGES for k in range(NB_IMAGES)]
    debut = _images(video, [0.0])
    return {"debut": f"{debut[0]:016x}" if debut else None, "images": [f"{h:016x}" for h in _images(video, temps)]}


def empreinte_source(video: Path, t: float, centre: float | None = None) -> str:
    """Empreinte d'une image de SOURCE telle qu'elle apparaîtra dans la vidéo (recadrée 9:16) : comparable à `debut`."""
    import numpy as np
    x = f"min(max(iw*{centre:.3f}-540,0),iw-1080)" if centre is not None else "(iw-1080)/2"
    f = FILTRE_SANS_TEXTE.replace("[0:v]split", "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
                                  f"crop=1080:1920:'{x}':'(ih-1920)/2',split", 1)
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
                        "-filter_complex", f, "-f", "rawvideo", "-"], capture_output=True)
    return f"{_dhash(np.frombuffer(r.stdout[:72], dtype=np.uint8).reshape(8, 9).astype(int)):016x}" if len(r.stdout) >= 72 else ""


def distance(a: str | None, b: str | None) -> int:
    if not a or not b:
        return 64
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def _plans_communs(a: list[dict], b: list[dict]) -> float:
    """Part des plans identiques (même source, même moment à 0,5 s près) entre deux vidéos."""
    if not a or not b:
        return 0.0
    # 28/12 : un passage football est identifié par son id (tous les passages d'un joueur viennent du même fichier)
    cles_b = [(p.get("nom"), p.get("passage"), float(p.get("depart") or 0)) for p in b]
    communs = sum(1 for p in a if any(p.get("nom") == n and p.get("passage") == q
                                      and abs(float(p.get("depart") or 0) - d) < 0.5 for n, q, d in cles_b))
    return communs / max(len(a), len(b))


def comparer(c: dict, emp: dict, clips_son: list[dict]) -> dict:
    """Signalements pour la vidéo c (empreinte emp) face aux vidéos déjà faites pour le même son."""
    r: dict = {"empreinte": emp}
    for autre in clips_son:
        e2 = autre.get("empreinte") or {}
        if "meme_debut" not in r and distance(emp.get("debut"), e2.get("debut")) <= SEUIL_DEBUT:
            r["meme_debut"] = autre.get("code")
        imgs, imgs2 = emp.get("images") or [], e2.get("images") or []
        part_img = (sum(1 for x, y in zip(imgs, imgs2) if distance(x, y) <= SEUIL_IMAGE) / len(imgs)
                    if imgs and len(imgs) == len(imgs2) else 0.0)
        part = max(part_img, _plans_communs(c.get("plans") or [], autre.get("plans") or []))
        if part >= PART_DOUBLON and part > r.get("_part", 0):
            r["quasi_doublon"], r["_part"] = autre.get("code"), part
    if "_part" in r:
        r["ressemblance"] = round(r.pop("_part"), 2)
    return r


def controler(video: Path, duree: float, c: dict, clips: list[dict], log=print) -> dict:
    """Empreinte + signalements, avec un message dans le journal. Ne bloque jamais le montage."""
    try:
        autres = [x for x in meme_son(clips, c.get("artiste", ""), c.get("titre_son", ""), c.get("code", ""))
                  if not x.get("ecartee") and not x.get("remplacee_par")]   # 28/12 : une vidéo écartée ne compte plus
        r = comparer(c, empreinte(video, duree), autres)
    except Exception as e:  # un contrôle qui échoue ne doit pas faire perdre la vidéo
        log(f"   empreinte impossible ({e})", "alerte")
        return {}
    if r.get("meme_debut"):
        log(f"   ⚠ 1re image presque identique à {r['meme_debut']} (miniature) : à vérifier", "alerte")
    if r.get("quasi_doublon"):
        log(f"   ⚠ vidéo très proche de {r['quasi_doublon']} ({int(r['ressemblance'] * 100)} % de ressemblance)", "alerte")
    return r


def lignee(c: dict, clips: list[dict]) -> set[str]:
    """Codes de toutes les versions successives que `c` remplace (M0225 → M0221 → M0210)."""
    parents, out, code = {x.get("code"): x.get("corrige_de") for x in clips}, set(), c.get("corrige_de")
    while code and code not in out:
        out.add(code)
        code = parents.get(code)
    return out
