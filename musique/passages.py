"""Choix des meilleurs passages d'un morceau, calés sur les mesures, sans chevauchement.

ORDRE DE PRIORITÉ (23/12, demande du propriétaire) — appliqué dans run.py :
  1. passage imposé (--debut/--fin, ou passage de la campagne noté dans la fiche de l'artiste) ;
  2. passage qui marche déjà sur TikTok / Reels / Shorts : noté à la main, ou RETROUVÉ dans le morceau en comparant
     l'audio d'une vidéo de référence (trouver_reference, gratuit, librosa) ;
  3. meilleur passage détecté : drop, montée d'énergie, forte énergie, punchlines (score ci-dessous) ;
  4. refrain, seulement si aucun passage fort n'est trouvé ;
  5. en cas de doute (deux passages presque à égalité) : passage marqué « à valider » + autres propositions.

Score principal d'un passage :
  0,30 × énergie + 0,30 × DROP dans la 1ʳᵉ mesure + 0,20 × MONTÉE (l'énergie monte en entrant dans le passage)
  + 0,20 × densité de voix + jusqu'à 0,20 de punchlines + 0,10 × refrain (petit poids)
  + jusqu'à 0,25 si le passage est un pic de la courbe « moments les plus revus » YouTube (si disponible).
Si AUCUN passage n'est « fort » (drop, montée, énergie ou punchlines), on reprend l'ancien score où le refrain domine.
Le début et la fin tombent sur un début de mesure ; on évite de couper un mot (rime) à la fin.
"""
from __future__ import annotations

import unicodedata
from pathlib import Path

import numpy as np

from .analyse_audio import mesures

# Mots qui signalent une punchline / un passage fort (français, anglais, darija en lettres latines)
PUNCHLINES = [
    "jamais", "toujours", "personne", "tout le monde", "billet", "oseille", "money", "cash", "bénéf", "benef",
    "quartier", "tieks", "hood", "frère", "frerot", "khoya", "kho", "wallah", "wesh", "bled", "maman", "mama",
    "rrah", "skrt", "bang", "gang", "chef", "boss", "king", "roi", "zone", "hagra", "sahbi", "drari", "flouss",
    "lmima", "rebeu", "la rue", "street", "loyal", "traître", "traitre", "haters", "jaloux", "succès", "succes",
]


def _norm_txt(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return "".join(ch for ch in t if not unicodedata.combining(ch))


def _moyenne(serie: list[float], beats: list[float], a: float, b: float) -> float:
    idx = [i for i, t in enumerate(beats) if a <= t < b]
    return float(np.mean([serie[i] for i in idx])) if idx else 0.0


def _mot_coupe(mots: list[dict], t: float) -> bool:
    return any(w["debut"] < t - 0.05 and w["fin"] > t + 0.05 for w in mots)


def densite_voix(mots: list[dict], a: float, b: float) -> float:
    """Mots par seconde ramenés à 0–1 (un rap rapide ≈ 3 mots/s)."""
    n = sum(1 for w in mots if a <= w["debut"] < b)
    return min(1.0, n / max(b - a, 1) / 3.0)


def punch(mots: list[dict], a: float, b: float) -> tuple[float, list[str]]:
    texte = _norm_txt(" ".join(w["mot"] for w in mots if a <= w["debut"] < b))
    trouves = [p for p in PUNCHLINES if _norm_txt(p) in texte]
    return min(0.2, 0.05 * len(trouves)), trouves


BONUS_LONGUEUR = 0.12  # jusqu'à +0,12 pour un passage à la durée maximale
SEUIL_FORT = 0.5      # « force » minimale d'un passage pour ne pas retomber sur le refrain
ECART_DOUTE = 0.05    # deux passages à moins de 5 % de score l'un de l'autre → doute, à valider


def montee(analyse: dict, a: float, b: float) -> float:
    """0–1 : l'énergie monte en entrant dans le passage (2 mesures avant → 2 premières mesures du passage)."""
    beats = analyse["beats"]
    m = [t for t in mesures(analyse)]
    avant = [t for t in m if t < a][-2:]
    pendant = [t for t in m if a <= t < b][:3]
    if len(avant) < 2 or len(pendant) < 2:
        return 0.0
    e_av = _moyenne(analyse["energie"], beats, avant[0], a)
    e_pe = _moyenne(analyse["energie"], beats, a, pendant[-1])
    return float(min(1.0, max(0.0, (e_pe - e_av) * 2.5)))


def force(det: dict) -> float:
    """Ce qui rend un passage « fort » sans le refrain : drop, montée, énergie élevée, punchlines."""
    return max(det.get("drop", 0), det.get("montee", 0), 1.0 if det.get("energie", 0) >= 0.66 else 0.0,
               1.0 if det.get("punchlines") else 0.0)


def type_passage(det: dict) -> str:
    return ("drop" if det.get("drop", 0) >= 0.6 else "montee" if det.get("montee", 0) >= 0.5
            else "punchline" if det.get("punchlines") else "energie" if det.get("energie", 0) >= 0.66
            else "refrain" if det.get("refrain", 0) >= 0.6 else "couplet")


def choisir(analyse: dict, mots: list[dict], nombre: int, duree_min: float, duree_max: float,
            courbe: list[dict] | None = None, deja: list[tuple[float, float]] | None = None) -> list[dict]:
    """Retourne au plus `nombre` passages {debut, fin, score, details}, du plus fort au plus faible."""
    beats = analyse["beats"]
    bornes = mesures(analyse) + [analyse["duree"]]
    deja = list(deja or [])
    candidats = []
    # Intro et fin de vidéo exclues : écrans de fin (« abonne-toi », « watch and listen now »), fondus, silences
    total = analyse["duree"]
    debut_utile = 3.0 if total > 40 else 0.0
    fin_utile = total - (min(15.0, total * 0.08) if total > 60 else 0.0)
    for i, a in enumerate(bornes[:-1]):
        if a < debut_utile:
            continue
        for j in range(i + 1, len(bornes)):
            b = bornes[j]
            d = b - a
            if d < duree_min:
                continue
            if d > duree_max + 0.01 or b > fin_utile + 0.05:
                break
            # pas de coupe au milieu d'un mot à la fin : on essaie la mesure suivante (ou on garde)
            if mots and _mot_coupe(mots, b) and j + 1 < len(bornes) and bornes[j + 1] - a <= duree_max:
                continue
            rep = _moyenne(analyse["repetition"], beats, a, b)
            ene = _moyenne(analyse["energie"], beats, a, b)
            voix = densite_voix(mots, a, b) if mots else _moyenne(analyse["voix_bande"], beats, a, b)
            premiere = bornes[min(i + 1, len(bornes) - 1)] if i + 1 < len(bornes) else b
            drp = max([analyse["drop"][k] for k, t in enumerate(beats) if a - 0.3 <= t < premiere] or [0])
            bonus_p, mots_p = punch(mots, a, b)
            bonus_c = 0.0
            if courbe:
                bonus_c = 0.25 * max([c.get("value", 0) for c in courbe
                                      if c["start_time"] < b and c["end_time"] > a] or [0])
            mon = montee(analyse, a, b)
            # 23/12 (demande du propriétaire) : le score est une MOYENNE, qui avantageait les passages courts (on
            # garde juste le pic). On ne pénalise plus la longueur : léger bonus pour les passages longs, pour aller
            # jusqu'au bout de la section forte au lieu de couper tôt.
            milieu = -BONUS_LONGUEUR * (d - duree_min) / max(duree_max - duree_min, 1)
            score = 0.30 * ene + 0.30 * drp + 0.20 * mon + 0.20 * voix + bonus_p + 0.10 * rep + bonus_c - milieu
            score_refrain = 0.40 * rep + 0.30 * ene + 0.20 * voix + 0.25 * drp + bonus_p + bonus_c - milieu
            candidats.append({
                "debut": round(a, 2), "fin": round(b, 2), "score": round(score, 3),
                "score_refrain": round(score_refrain, 3),
                "details": {"refrain": round(rep, 2), "energie": round(ene, 2), "voix": round(voix, 2),
                            "drop": round(drp, 2), "montee": round(mon, 2), "punchlines": mots_p,
                            "courbe": round(bonus_c, 2)},
            })
    # 4. refrain en dernier recours : si aucun passage n'est fort, l'ancien score (refrain dominant) reprend la main
    secours = bool(candidats) and not any(force(c["details"]) >= SEUIL_FORT for c in candidats)
    if secours:
        for c in candidats:
            c["score"] = c["score_refrain"]
    choisis: list[dict] = []
    for c in sorted(candidats, key=lambda x: x["score"], reverse=True):
        if len(choisis) >= nombre:
            break
        if any(c["debut"] < f - 0.1 and d + 0.1 < c["fin"] for d, f in deja + [(x["debut"], x["fin"]) for x in choisis]):
            continue
        choisis.append(c)
    for c in choisis:
        c.pop("score_refrain", None)
        c["type"] = type_passage(c["details"])
        c["source_passage"] = "refrain_secours" if secours else "auto"
    # 5. doute : le 2e meilleur passage (sans chevauchement) est presque aussi bon → à valider, avec propositions
    if choisis:
        autres = []
        for c in sorted(candidats, key=lambda x: x["score"], reverse=True):
            if len(autres) >= 3:
                break
            if any(c["debut"] < x["fin"] - 0.1 and x["debut"] + 0.1 < c["fin"] for x in choisis[:1] + autres):
                continue
            # jamais un passage déjà utilisé pour ce son (sinon faux « doute » : il est exclu du choix)
            if any(c["debut"] < f - 0.1 and d + 0.1 < c["fin"] for d, f in deja):
                continue
            autres.append(c)
        top = choisis[0]
        top["alternatives"] = [{"debut": x["debut"], "fin": x["fin"], "score": x["score"],
                                "type": type_passage(x["details"])} for x in autres]
        if autres and autres[0]["score"] >= top["score"] * (1 - ECART_DOUTE):
            top["doute"] = True
    return choisis


# ---------------------------------------------------------------- 2. passage qui marche déjà sur TikTok
def trouver_reference(morceau: Path, reference: Path, sr: int = 22050) -> dict | None:
    """Retrouve dans le morceau le passage entendu dans une vidéo de référence (son TikTok, vidéo populaire…).
    Comparaison des chromas (notes jouées, insensibles au volume et à la compression), glissée sur tout le morceau.
    Retourne {debut, fin, similarite, ecart} ou None si la référence n'est pas retrouvée avec assez de certitude.
    Gratuit (librosa) ; aucune donnée envoyée nulle part."""
    import subprocess
    import tempfile

    import librosa
    hop = 2048

    def charger(f: Path) -> np.ndarray:  # tout format (mp4, m4a, mp3…) : ffmpeg → wav mono, puis librosa
        with tempfile.TemporaryDirectory() as d:
            w = Path(d) / "a.wav"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(f), "-vn", "-ac", "1", "-ar", str(sr),
                            str(w)], check=True)
            return librosa.load(str(w), sr=sr, mono=True)[0]

    y, r = charger(morceau), charger(reference)
    if len(r) < sr * 3 or len(y) < len(r):
        return None
    cm = librosa.feature.chroma_cens(y=y, sr=sr, hop_length=hop)
    cr = librosa.feature.chroma_cens(y=r, sr=sr, hop_length=hop)
    n = cr.shape[1]
    cm = cm / np.maximum(np.linalg.norm(cm, axis=0, keepdims=True), 1e-9)
    cr = cr / np.maximum(np.linalg.norm(cr, axis=0, keepdims=True), 1e-9)
    sims = np.array([float(np.mean(np.sum(cm[:, k:k + n] * cr, axis=0))) for k in range(cm.shape[1] - n + 1)])
    k = int(np.argmax(sims))
    loin = np.concatenate([sims[:max(k - n // 2, 0)], sims[k + n // 2 + 1:]])  # hors du pic
    ecart = float((sims[k] - np.median(loin)) / (np.std(loin) + 1e-9)) if len(loin) > 10 else 0.0
    if sims[k] < SIMILARITE_MIN or ecart < ECART_MIN:
        return None
    debut = k * hop / sr
    return {"debut": round(debut, 2), "fin": round(debut + len(r) / sr, 2), "similarite": round(float(sims[k]), 3),
            "ecart": round(ecart, 1)}


# Seuils réglés le 23/12 sur de vrais morceaux : extraits du bon morceau (recompressés, moins forts, bruités, avec
# silence au début) → similarité 0,984–0,998 ; extraits d'AUTRES morceaux → 0,844–0,932. Seuil au milieu : 0,96.
# La « netteté » du pic (ecart) ne sépare pas les deux cas : elle est seulement notée, pas exigée.
# Limite : un son TikTok accéléré ou transposé (« speed up ») n'est pas retrouvé → choix automatique.
SIMILARITE_MIN = 0.96
ECART_MIN = -1e9


def passage_reference(trouve: dict, analyse: dict, duree_min: float, duree_max: float) -> dict:
    """Passage final à partir de l'endroit retrouvé : calé sur les mesures, ramené entre duree_min et duree_max."""
    bornes = mesures(analyse) + [analyse["duree"]]
    # début : la mesure JUSTE AVANT l'endroit retrouvé (on ne coupe pas les premières notes du passage TikTok)
    a = max([t for t in bornes if t <= trouve["debut"] + 0.25] or [bornes[0]])
    voulu = min(max(trouve["fin"] - a, duree_min), duree_max)
    # fin : la 1re mesure qui donne au moins la durée voulue, sans dépasser la durée maximale
    apres = [t for t in bornes if a + voulu - 0.05 <= t <= a + duree_max + 0.05]
    b = apres[0] if apres else max([t for t in bornes if t <= a + duree_max + 0.05] or [a + voulu])
    p = {"debut": round(a, 2), "fin": round(b, 2), "score": 1.0}
    p.update(type="tiktok", source_passage="tiktok",
             details={"reference": True, "similarite": trouve["similarite"], "ecart": trouve["ecart"]})
    return p


def passage_force(debut: float, fin: float, analyse: dict, sur_temps: bool = False) -> dict:
    """Passage imposé (debut/fin donnés) : recalé sur la mesure la plus proche (`sur_temps` : sur le temps le plus
    proche, pour placer bout à bout des extraits qui ne se recouvrent jamais)."""
    bornes = (list(analyse["beats"]) if sur_temps else mesures(analyse)) + [analyse["duree"]]
    a = min(bornes, key=lambda t: abs(t - debut))
    b = min([t for t in bornes if t > a] or [fin], key=lambda t: abs(t - fin))
    return {"debut": round(a, 2), "fin": round(b, 2), "score": 1.0, "type": "impose", "details": {"impose": True}}


def lire_temps(t: str | float | None) -> float | None:
    """« 1:12 » → 72.0 ; « 72 » → 72.0 ; vide → None."""
    if t in (None, ""):
        return None
    if isinstance(t, (int, float)):
        return float(t)
    s = 0.0
    for part in str(t).strip().split(":"):
        s = s * 60 + float(part.replace(",", "."))
    return s
