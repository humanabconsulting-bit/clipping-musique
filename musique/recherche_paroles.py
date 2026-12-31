"""Recherche des paroles, du plus sûr au moins sûr (chantier 4, 31/12) :
  1) bibliothèque du morceau (morceaux.py)  2) ressources 2424 déjà reçues  3) bases publiques gratuites
  4) reconnaissance de la voix (paroles.py), si rien d'autre ne tient.
Bases consultées : LRCLIB (libre, horaires par ligne) puis lyrics.ovh (texte seul). Aucune restriction contournée, aucun
site protégé aspiré. La provenance, la version et la fiabilité sont toujours gardées. Journal public : jamais les paroles.
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path

from .calage import norm

AGENT = {"User-Agent": "clipping-musique (logiciel libre)"}
AUTRES_VERSIONS = r"\b(remix|live|sped ?up|slowed|speed ?up|acceler\w*|instrumental\w*|karaoke|acoustic|acoustique|nightcore|reprise|cover)\b"
ECART_DUREE = 3.0


def nu(t: str) -> str:
    """Titre sans invités ni parenthèses : « RATATA (feat. Gims) » → « ratata »."""
    t = re.sub(r"[(\[].*?[)\]]", " ", t or "")
    t = re.split(r"\b(?:feat|ft|featuring)\b\.?", t, flags=re.I)[0]
    return " ".join(norm(x) for x in t.split() if norm(x))


def _proche(a: str, b: str) -> float:
    a, b = a.replace(" ", ""), b.replace(" ", "")
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def variantes_titre(artiste: str, titre: str) -> list[str]:
    """Écritures à essayer : titre complet, sans invités, sans le nom de l'artiste, sans apostrophe."""
    out = [titre, re.sub(r"\s+", " ", re.sub(r"[(\[].*?[)\]]", " ", titre)).strip()]
    out.append(re.split(r"\b(?:feat|ft|featuring)\b\.?", out[1], flags=re.I)[0].strip(" -–"))
    sans = re.sub(rf"^{re.escape(artiste)}\s*[-–:]*\s*", "", out[2], flags=re.I)
    out += [sans, re.sub(r"[’'`]", " ", sans)]
    return [x for x in dict.fromkeys(" ".join(x.split()) for x in out) if x]


def noter(x: dict, artiste: str, titre: str, duree: float | None) -> float | None:
    """Note d'un résultat ; None = autre morceau, autre artiste ou autre version : jamais utilisé."""
    nom = f"{x.get('trackName') or ''} {x.get('albumName') or ''}"
    if re.search(AUTRES_VERSIONS, nom, re.I) and not re.search(AUTRES_VERSIONS, titre, re.I):
        return None
    t = _proche(nu(x.get("trackName") or ""), nu(titre))
    artistes = re.split(r"[,&;/]|\b(?:feat|ft|x|et|and)\b\.?", x.get("artistName") or "", flags=re.I)
    a = max((_proche(norm(y), norm(artiste)) for y in artistes), default=0.0)
    if t < 0.8 or a < 0.8 or not (x.get("syncedLyrics") or x.get("plainLyrics")):
        return None
    ecart = abs(float(x.get("duration") or 0) - duree) if duree and x.get("duration") else None
    return t + a + (1.0 if x.get("syncedLyrics") else 0.0) + (0.0 if ecart is None else 1.5 if ecart <= ECART_DUREE else -min(1.5, ecart / 20))


def en_ligne(artiste: str, titre: str, duree: float | None = None, http=None, log=print) -> dict | None:
    """Meilleur résultat : {source, synchronise, texte, titre, artiste, album, duree, meme_duree, consultees}."""
    if not (artiste and titre):
        return None
    if http is None:
        import requests as http
    vus, notes, consultees = set(), [], []
    try:
        for v in variantes_titre(artiste, titre):
            r = http.get("https://lrclib.net/api/search", params={"artist_name": artiste, "track_name": v},
                         headers=AGENT, timeout=20)
            for x in r.json() if r.ok else []:
                if x.get("id") in vus:
                    continue
                vus.add(x.get("id"))
                n = noter(x, artiste, titre, duree)
                if n is not None:
                    notes.append((n, x))
            if any(n >= 4.2 for n, _ in notes):        # bon titre, bon artiste, horaires et même durée : inutile d'insister
                break
        consultees.append("lrclib")
    except Exception as e:  # noqa: BLE001
        log(f"   LRCLIB indisponible ({type(e).__name__})")
    if notes:
        n, x = max(notes, key=lambda k: k[0])
        d = float(x.get("duration") or 0) or None
        meme = bool(duree and d and abs(d - duree) <= ECART_DUREE)
        log(f"   paroles trouvées sur LRCLIB ({'avec horaires' if x.get('syncedLyrics') else 'texte seul'}"
            f"{', même durée que notre fichier' if meme else ''})")
        return {"source": "lrclib", "reference": x.get("id"), "synchronise": bool(x.get("syncedLyrics")),
                "texte": x.get("syncedLyrics") or x["plainLyrics"], "titre": x.get("trackName"), "artiste": x.get("artistName"),
                "album": x.get("albumName"), "duree": d, "meme_duree": meme, "consultees": consultees}
    try:
        from urllib.parse import quote
        for v in variantes_titre(artiste, titre)[:3]:
            r = http.get(f"https://api.lyrics.ovh/v1/{quote(artiste, safe='')}/{quote(v, safe='')}", timeout=20)
            if r.ok and (r.json() or {}).get("lyrics"):
                log("   paroles trouvées sur lyrics.ovh (texte seul)")
                return {"source": "lyrics.ovh", "reference": None, "synchronise": False, "texte": r.json()["lyrics"], "titre": v,
                        "artiste": artiste, "album": None, "duree": None, "meme_duree": False,
                        "consultees": consultees + ["lyrics.ovh"]}
    except Exception:  # noqa: BLE001
        pass
    log("   paroles introuvables en ligne : reconnaissance automatique")
    return None


# ------------------------------------------------------------------------------------------------ ressources 2424
def fichiers_2424(medias: dict, artiste: str, titre: str, campagne: str = "") -> list[dict]:
    """Fichiers de paroles ou de sous-titres reçus avec une campagne pour CE morceau (documents déjà importés)."""
    out = []
    for m in ((medias or {}).get("medias") or {}).values():
        nom = m.get("nom_fichier") or ""
        texte = Path(nom).suffix.lower() in (".lrc", ".srt", ".vtt") or (
            Path(nom).suffix.lower() == ".txt" and re.search(r"parole|lyric|texte", nom, re.I))
        if not texte or norm(m.get("artiste") or "") != norm(artiste) or (campagne and campagne not in (m.get("campagnes") or [])):
            continue
        if _proche(nu(m.get("titre") or ""), nu(titre)) >= 0.8 or nu(titre).replace(" ", "") in norm(nom):
            out.append(m)
    return out


def du_brief(brief: str) -> str:
    """Paroles collées dans un brief : seulement un bloc annoncé par « Paroles » ou « Lyrics » (au moins 6 lignes)."""
    m = re.search(r"(?im)^\W*(?:paroles?|lyrics?)\W*(?:du (?:son|morceau))?\s*:?\s*$", brief or "")
    if not m:
        return ""
    lignes = []
    for x in (brief[m.end():]).strip().splitlines():
        if re.match(r"\s*(?:[-•*]|\d+[.)]|https?://|[A-ZÉÈ ]{4,}:)", x):
            break
        if x.strip():
            lignes.append(x.strip())
    return "\n".join(lignes) if len(lignes) >= 6 else ""
