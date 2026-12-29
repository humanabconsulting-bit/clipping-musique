"""Stratégie par campagne (23/12) : type de campagne, morceaux à travailler, volume de production, matière.

Le chef d'agence ne suppose plus « une campagne = un morceau » :
  type      single | featuring | album | ep | mixtape | freestyle | interview | streamer | promo
  morceaux  le(s) titre(s) à travailler, par priorité : demandés dans le brief, puis ceux dont on a déjà le
            son (« sons »), puis la tracklist officielle (MusicBrainz, si on la donne), classés par potentiel
  volume    nombre de vidéos selon le budget restant, les jours restants, le nombre de morceaux et les
            performances déjà mesurées (un morceau qui marche gagne des variantes, un morceau faible en perd)
  matière   SON et IMAGES sont deux recherches indépendantes : un morceau sans clip officiel n'est pas bloqué
            si on a son audio et assez d'images de l'artiste ou lifestyle.
Ne télécharge rien, ne lève jamais.
"""
from __future__ import annotations

from .commun import est_de_artiste

import re
import unicodedata
from datetime import date
from pathlib import Path

EXT_AUDIO = {".mp3", ".wav", ".m4a", ".flac", ".aac"}
TYPES = ("single", "featuring", "album", "ep", "mixtape", "freestyle", "interview", "streamer", "promo")


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def titre_campagne(c: dict) -> tuple[str, str]:
    """« ARTISTE FT INVITÉ - TITRE » → (artistes, titre)."""
    t = c.get("titre") or ""
    return tuple(x.strip() for x in t.split(" - ", 1)) if " - " in t else ("", t.strip())  # type: ignore[return-value]


# ------------------------------------------------------------------------------------------ type
MOTS_TYPE = (   # (type, motifs) testés dans l'ordre sur titre + brief
    ("streamer", r"\bstreamer|\bstream\b|\btwitch\b|\bkick\b"),
    ("interview", r"\binterview|\bpodcast|\bemission\b|planete rap|\bradio\b"),
    ("mixtape", r"\bmixtape\b|\bmix tape\b"),
    ("ep", r"\bep\b"),
    ("album", r"\balbum|\breedition\b|\bprojet\b|\btracklist|\bdeluxe\b"),
    ("freestyle", r"\bfreestyle"),
)


def type_campagne(c: dict) -> dict:
    """Type + indices lus. Le titre compte plus que le brief (un brief peut parler d'un album à venir)."""
    artistes, titre = titre_campagne(c)
    t, b = norm(c.get("titre") or ""), norm(c.get("brief") or "")
    if not artistes:                         # « JKSN » : nom d'artiste seul, pas de morceau dans le titre
        return {"type": "promo", "indice": "pas de titre de morceau", "featuring": False}
    for typ, motif in MOTS_TYPE:
        if re.search(motif, t):
            return {"type": typ, "indice": "titre", "featuring": bool(re.search(r"\b(ft|feat)\b", t))}
    if not titre or norm(titre) in (norm(artistes), ""):
        return {"type": "promo", "indice": "pas de titre de morceau", "featuring": False}
    for typ, motif in MOTS_TYPE:
        if typ in ("album", "ep", "mixtape") and re.search(motif, b) and re.search(r"exclu|extraits|morceaux|titres", b):
            return {"type": typ, "indice": "brief", "featuring": bool(re.search(r"\b(ft|feat)\b", t))}
    feat = bool(re.search(r"\b(ft|feat|x)\b", norm(artistes)))
    return {"type": "featuring" if feat else "single", "indice": "titre", "featuring": feat}


# ------------------------------------------------------------------------------------------ morceaux
def titres_du_brief(brief: str) -> list[str]:
    """Titres cités entre guillemets ou après « le morceau / le titre / le son »."""
    out = re.findall(r"[«\"“]\s*([^»\"”]{2,40}?)\s*[»\"”]", brief or "")
    out += re.findall(r"\b(?:le morceau|le titre|le son|le single)\s+([A-ZÀ-Ü0-9][\wÀ-ü' ]{1,40}?)(?=[\n.,;:!]|$)",
                      brief or "")
    vus, res = set(), []
    for x in (s.strip() for s in out):
        if x and norm(x) not in vus and len(norm(x).split()) <= 5 and not re.search(r"\b(ft|feat)\b\.?$", x, re.I):
            vus.add(norm(x))
            res.append(x)
    return res


def sons_artiste(sons: list[str], cle: str) -> list[str]:
    """Titres dont on a DÉJÀ le son (« sons » : <cle>_<titre>.mp3)."""
    return [Path(s).stem.split("_", 1)[1].replace("-", " ") for s in sons
            if est_de_artiste(Path(s).stem, cle) and Path(s).suffix.lower() in EXT_AUDIO]


def morceaux(c: dict, cle: str, sons: list[str], *, tracklist=None, stats: dict | None = None,
             resoudre=None) -> list[dict]:
    """Morceaux à travailler, par priorité. `tracklist(artiste, projet)` → [titres] (MusicBrainz), optionnelle.
    `stats` : {titre normalisé: vues moyennes} des vidéos déjà publiées."""
    typ = type_campagne(c)["type"]
    artistes, titre = titre_campagne(c)
    stats = stats or {}
    if typ in ("single", "featuring", "freestyle"):
        return [{"titre": titre, "origine": "titre de la campagne", "priorite": 100}]
    liste = []
    for t in titres_du_brief(c.get("brief", "")):
        officiel = None
        if resoudre:
            try:
                officiel = resoudre(artistes, t)
            except Exception:  # noqa: BLE001
                officiel = None
        liste.append({"titre": officiel or t, "origine": "demandé dans le brief" + (f" (« {t} »)" if officiel else ""),
                      "priorite": 90})
    if typ in ("album", "ep", "mixtape"):
        liste += [{"titre": t, "origine": "son déjà dans nos banques", "priorite": 60} for t in sons_artiste(sons, cle)]
        if tracklist:
            try:
                liste += [{"titre": t, "origine": "tracklist officielle", "priorite": 40} for t in tracklist(artistes, titre)]
            except Exception:  # noqa: BLE001 — tracklist indisponible : on continue avec ce qu'on a
                pass
    vus, res = set(), []
    for m in liste:
        k = norm(m["titre"])
        if k and k not in vus and k != norm(artistes):
            vus.add(k)
            v = stats.get(k)
            if v is not None:
                m["vues_moyennes"] = v
            res.append(m)
    # potentiel : le brief d'abord, puis les performances mesurées, puis l'origine
    res.sort(key=lambda m: (-m["priorite"] // 30, -(m.get("vues_moyennes") or 0), -m["priorite"]))
    return res or [{"titre": titre, "origine": "titre de la campagne", "priorite": 50}]


# ------------------------------------------------------------------------------------------ volume
def volume(c: dict, nb_morceaux: int, aujourd_hui: date, typ: str) -> int:
    """Vidéos à avoir en stock pour la campagne (toutes variantes confondues)."""
    budget = c.get("budget_restant") or 0
    try:
        jours = max(0, (date.fromisoformat((c.get("date_fin") or "")[:10]) - aujourd_hui).days)
    except ValueError:
        jours = 14
    base = 4 if typ in ("single", "featuring", "freestyle") else min(12, 2 * nb_morceaux + 2)
    if budget < 250 or jours < 5:
        base = max(2, base // 2)
    elif budget > 800 and jours >= 10:
        base += 2
    return base


def repartition(liste: list[dict], total: int, deja: dict[str, int]) -> list[dict]:
    """Combien de NOUVELLES variantes par morceau. Brief > potentiel ; 4 max par morceau et par passage ;
    un morceau performant (vues ≥ 1,5× la moyenne) reçoit 1 de plus, un morceau faible (≤ 0,5×) 1 de moins."""
    if not liste:
        return []
    vues = [m["vues_moyennes"] for m in liste if m.get("vues_moyennes") is not None]
    moy = sum(vues) / len(vues) if vues else None
    parts = []
    for i, m in enumerate(liste):
        cible = 4 if len(liste) == 1 else (3 if i == 0 or m["priorite"] >= 90 else 2)
        if moy and m.get("vues_moyennes") is not None:
            cible += 1 if m["vues_moyennes"] >= 1.5 * moy else (-1 if m["vues_moyennes"] <= 0.5 * moy else 0)
        parts.append(max(1, cible))
    res, reste = [], max(0, total - sum(deja.values()))
    for m, cible in zip(liste, parts):
        n = min(4, max(0, cible - deja.get(norm(m["titre"]), 0)), reste)
        if n:
            res.append({**m, "nb": n})
            reste -= n
    return res


# ------------------------------------------------------------------------------------------ matière
def matiere(cle: str, titre: str, sons: list[str], banque: dict, trouver_son) -> dict:
    """SON et IMAGES séparés. `banque` = index data/banque.json. Production possible si on a le son ET
    (≥ 1 vidéo de l'artiste ou ≥ 6 vidéos lifestyle)."""
    son = trouver_son(sons, cle, titre)
    artiste = len((banque or {}).get(f"banque-{cle}", {}))
    lifestyle = len((banque or {}).get("banque-generale", {}))
    images_ok = artiste >= 1 or lifestyle >= 6
    return {"son": son, "images_artiste": artiste, "images_lifestyle": lifestyle,
            "pret": bool(son) and images_ok,
            "manque": [x for x, ok in (("son", bool(son)), ("images", images_ok)) if not ok]}


def plan(c: dict, cle: str, sons: list[str], banque: dict, clips_par_titre: dict[str, int], aujourd_hui: date,
         trouver_son, *, tracklist=None, stats=None, resoudre=None) -> dict:
    """Plan complet pour une campagne : type, morceaux classés, volume, nouvelles variantes, matière."""
    t = type_campagne(c)
    liste = pistes_projet(c, cle, sons, tracklist=tracklist, stats=stats, resoudre=resoudre)
    total = volume(c, len(liste), aujourd_hui, t["type"])
    compte = {norm(m["titre"]): clips_par_titre.get(norm(m["titre"]), 0) for m in liste}
    prets, attentes = [], []
    for m in liste:
        info = matiere(cle, m["titre"], sons, banque, trouver_son)
        (prets if info["pret"] else attentes).append({**m, "matiere": info})
    a_faire = repartition(prets, total, compte)
    return {**t, "morceaux": liste, "volume": total, "a_faire": a_faire, "attentes": attentes}


def pistes_projet(c, cle, sons, *, tracklist=None, stats=None, resoudre=None):
    """Un ancien son de l'artiste ne prouve pas qu'il figure sur cet album."""
    if type_campagne(c)["type"] not in ("album", "ep", "mixtape"):
        return morceaux(c, cle, sons, tracklist=tracklist, stats=stats, resoudre=resoudre)
    pistes = morceaux(c, cle, [], tracklist=tracklist, stats=stats, resoudre=resoudre)
    return [m for m in pistes if m["origine"] != "titre de la campagne"]
