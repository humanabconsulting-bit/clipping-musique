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


# ------------------------------------------------------------------------------------------------ recherche approfondie (02/01/2027)
# Ordre demandé par le propriétaire : 1) ses corrections  2) fichiers et textes de la campagne (y compris les .lrc / .txt
# déposés pour le morceau)  3) ressources autorisées du morceau  4) sources en ligne autorisées  5) écoute du fichier audio
# 6) rapprochement des sources. Chaque étape laisse une trace ; chaque requête en ligne est gardée dans un historique pour
# ne pas être répétée avant `paroles_recherche.delai_heures`. Détail des sites : docs/SOURCES_PAROLES.md.
SITES = {
    "lrclib": {"utilise": True, "motif": "base libre avec API publique gratuite, sans clé ; horaires par ligne"},
    "lyrics.ovh": {"utilise": True, "motif": "API publique gratuite, sans clé ; texte seul"},
    "genius": {"utilise": False, "motif": "l'API officielle ne rend pas le texte des paroles (titres et liens seulement) et demande une clé ; "
                                           "lire le texte imposerait d'aspirer les pages, ce que ses conditions interdisent"},
    "musixmatch": {"utilise": False, "motif": "API officielle avec clé et offre commerciale ; l'accès gratuit ne rend qu'un extrait des paroles "
                                               "et impose ses propres conditions d'affichage : rien d'utilisable sans accord payant"},
    "paroles.net": {"utilise": False, "motif": "aucune API officielle ; l'extraction automatique des pages n'est pas autorisée : site non interrogé"},
    "paroles2chansons": {"utilise": False, "motif": "aucune API officielle ; l'extraction automatique des pages n'est pas autorisée : site non interrogé"},
}
STATUTS = ("proprietaire", "reference_concordante", "reference_seule", "ecoute_seule", "absentes")
VERIFIES = ("proprietaire",)                  # seul un texte donné ou confirmé par le propriétaire est « vérifié »
DELAI_H, DELAI_ERREUR_H = 24, 1
ACCORD_ECOUTE = 0.35                          # règle existante : ≥ 35 % des mots entendus retrouvés dans le texte
HISTORIQUE_MAX = 2000


def reglage_recherche(cfg: dict) -> dict:
    x = cfg.get("paroles_recherche") if isinstance(cfg.get("paroles_recherche"), dict) else {}
    n = x.get("delai_heures")
    return {"delai_heures": n if type(n) in (int, float) and 1 <= n <= 24 * 30 else DELAI_H}


def variantes_artiste(artiste: str, alias=()) -> list[str]:
    """Écritures du nom à essayer : telle quelle, sans accents, tirets ↔ espaces, sans invités, 1er nom d'un duo, alias connus."""
    import unicodedata
    base = " ".join((artiste or "").split())
    seul = re.split(r"\s*(?:,|&|\bfeat\b\.?|\bft\b\.?|\bfeaturing\b|\s+x\s+)\s*", base, flags=re.I)[0].strip()
    plat = lambda t: "".join(ch for ch in unicodedata.normalize("NFKD", t) if not unicodedata.combining(ch))  # noqa: E731
    out = [base, seul, plat(seul), re.sub(r"[-‐–_]+", " ", seul), re.sub(r"[-‐–_\s]+", "", seul) if re.search(r"[-‐–_]", seul) else seul,
           *[" ".join(str(a).split()) for a in alias or ()]]
    vus, gardes = set(), []
    for x in out:
        if x and x.lower() not in vus:
            vus.add(x.lower())
            gardes.append(x)
    return gardes[:5]


def requete_normalisee(artiste: str, titre: str) -> str:
    return f"{nu(artiste).replace(' ', '')}|{nu(titre).replace(' ', '')}"


# ---------------------------------------------------------------- historique des recherches (data/recherches_paroles.json)
def _heures(depuis: str, maintenant: str) -> float | None:
    from datetime import datetime
    try:
        return (datetime.fromisoformat(maintenant.replace("Z", "+00:00")) - datetime.fromisoformat(depuis.replace("Z", "+00:00"))).total_seconds() / 3600
    except (ValueError, TypeError, AttributeError):
        return None


def deja_cherche(hist: dict, source: str, requete: str, maintenant: str, delai_h: float = DELAI_H) -> dict | None:
    """Dernière recherche identique si elle est encore dans le délai (une erreur se retente au bout d'une heure)."""
    x = ((hist or {}).get("recherches") or {}).get(f"{source}|{requete}")
    if not isinstance(x, dict):
        return None
    h = _heures(x.get("le") or "", maintenant)
    limite = DELAI_ERREUR_H if x.get("reponse") == "erreur" else delai_h
    return x if h is not None and 0 <= h < limite else None


def noter_recherche(hist: dict, source: str, requete: str, reponse: str, maintenant: str, **infos) -> None:
    """`reponse` : « trouve », « rien » ou « erreur ». Jamais le texte des paroles (il va dans la bibliothèque du morceau)."""
    r = hist.setdefault("recherches", {})
    r[f"{source}|{requete}"] = {"source": source, "requete": requete, "reponse": reponse, "le": maintenant,
                                **{k: v for k, v in infos.items() if v is not None}}
    for k in sorted(r, key=lambda k: r[k]["le"])[:-HISTORIQUE_MAX]:
        del r[k]


def en_ligne_tracee(artiste: str, titre: str, duree: float | None, http, hist: dict, maintenant: str, delai_h: float = DELAI_H,
                    alias=(), requetes_max: int = 8) -> tuple[dict | None, list[dict]]:
    """Comme `en_ligne`, avec les variantes du nom d'artiste, une trace par requête et l'historique : une requête déjà
    faite dans le délai n'est pas refaite. (résultat ou None, trace)."""
    trace, notes, faites, ecrites = [], [], 0, set()
    ancien = {"recherches": dict((hist or {}).get("recherches") or {})}      # ce qui était connu AVANT cet appel

    def noter_ici(source, req, rep):
        """Plusieurs écritures donnent la même requête normalisée : la meilleure réponse de l'appel est gardée."""
        x = (hist.get("recherches") or {}).get(f"{source}|{req}") or {}
        rang = {"trouve": 2, "rien": 1, "erreur": 0}
        if x.get("le") != maintenant or rang[rep] > rang.get(x.get("reponse"), -1):
            noter_recherche(hist, source, req, rep, maintenant)
    for source in ("lrclib", "lyrics.ovh"):
        for a in variantes_artiste(artiste, alias):
            for v in variantes_titre(a, titre)[:3]:
                req = requete_normalisee(a, v)
                if (source, a.lower(), v.lower()) in ecrites:
                    continue
                ecrites.add((source, a.lower(), v.lower()))
                vu = deja_cherche(ancien, source, req, maintenant, delai_h)
                if vu:
                    if not any(t["source"] == source and t["requete"] == req for t in trace):
                        trace.append({"etape": 4, "source": source, "requete": req, "reponse": vu["reponse"], "deja_cherche_le": vu["le"]})
                    continue
                if faites >= requetes_max:
                    continue
                faites += 1
                try:
                    if source == "lrclib":
                        r = http.get("https://lrclib.net/api/search", params={"artist_name": a, "track_name": v}, headers=AGENT, timeout=20)
                        lot = [(noter(x, artiste, titre, duree) if noter(x, artiste, titre, duree) is not None else noter(x, a, titre, duree), x)
                               for x in (r.json() if r.ok else [])]
                        lot = [(n, x) for n, x in lot if n is not None]
                        notes += lot
                        rep = "trouve" if lot else "rien" if r.ok else "erreur"
                    else:
                        from urllib.parse import quote
                        r = http.get(f"https://api.lyrics.ovh/v1/{quote(a, safe='')}/{quote(v, safe='')}", headers=AGENT, timeout=20)
                        texte = (r.json() or {}).get("lyrics") if r.ok else None
                        rep = "trouve" if texte else "rien"
                        if texte:
                            notes.append((0.5, {"_ovh": True, "plainLyrics": texte, "trackName": v, "artistName": a}))
                except Exception as e:  # noqa: BLE001 — source indisponible : notée, la suivante est essayée
                    rep = "erreur"
                    trace.append({"etape": 4, "source": source, "requete": req, "reponse": rep, "erreur": type(e).__name__})
                    noter_ici(source, req, rep)
                    continue
                trace.append({"etape": 4, "source": source, "requete": req, "reponse": rep})
                noter_ici(source, req, rep)
            if notes:                       # trouvé sous cette écriture du nom : inutile d'essayer les autres
                break
        if notes:
            break
    if not notes:
        return None, trace
    n, x = max(notes, key=lambda k: k[0])
    d = float(x.get("duration") or 0) or None
    return {"source": "lyrics.ovh" if x.get("_ovh") else "lrclib", "reference": x.get("id"), "synchronise": bool(x.get("syncedLyrics")),
            "texte": x.get("syncedLyrics") or x["plainLyrics"], "titre": x.get("trackName"), "artiste": x.get("artistName"),
            "album": x.get("albumName"), "duree": d, "meme_duree": bool(duree and d and abs(d - duree) <= ECART_DUREE)}, trace


# ---------------------------------------------------------------- fichiers .lrc / .txt déposés pour le morceau (dossier paroles/)
def _slug(t: str) -> str:
    from .paroles_verifiees import _slug as s
    return s(t)


def regrouper_mots(lignes: list[dict], pause: float = 0.8, maximum: int = 10) -> list[dict]:
    """Un .lrc fait à la main mot par mot (une ligne = un mot) → lignes de paroles : le 1er horaire de chaque groupe est gardé."""
    if not lignes or sum(len(x["texte"].split()) for x in lignes) / len(lignes) > 1.5 or any(x["debut"] is None for x in lignes):
        return lignes
    out: list[dict] = []
    for k, x in enumerate(lignes):
        if out and x["debut"] - lignes[k - 1]["debut"] < pause and len(out[-1]["texte"].split()) < maximum:
            out[-1]["texte"] += " " + x["texte"]
        else:
            out.append({"debut": x["debut"], "texte": x["texte"]})
    return out


def verifier_fichier_local(nom: str, lignes: list[dict], cle_artiste: str, titre: str, versions: dict | None = None,
                           passages: list[dict] | None = None) -> dict:
    """Un fichier `<clé artiste>_<titre>.lrc|.txt` correspond-il à CE morceau et à CETTE version audio ?
    {etat, version, motif, accord}. États : « autre_morceau » (jamais utilisé) ; « version_verifiee » (les mots du fichier se
    retrouvent dans l'écoute gardée d'un passage de cette version, aux mêmes instants : horaires utilisables) ;
    « version_non_verifiee » (bon morceau d'après le nom, aucune écoute pour comparer, ou horaires qui ne collent pas :
    le TEXTE seul est gardé, sans horaires, et reste vérifié contre l'écoute au montage)."""
    stem = Path(nom).stem.lower()
    attendu = f"{_slug(cle_artiste)}_{_slug(titre)}"
    if Path(nom).suffix.lower() not in (".lrc", ".txt") or not _slug(titre) or _slug(stem.replace("_", "-")) != _slug(attendu.replace("_", "-")):
        return {"etat": "autre_morceau", "version": None, "motif": "le nom du fichier ne désigne pas ce morceau", "accord": None}
    horaires = [x["debut"] for x in lignes if x.get("debut") is not None]
    if not horaires:
        return {"etat": "version_non_verifiee", "version": None, "motif": "texte sans horaires", "accord": None}
    meilleur = None
    for p in passages or []:
        entendus = [(float(e[0]) + float(p["debut"]), norm(e[2])) for e in p.get("entendus") or [] if norm(e[2])]
        if len(entendus) < 8:
            continue
        ecrits = [(x["debut"], norm(m)) for x in lignes if x.get("debut") is not None for m in x["texte"].split() if norm(m)]
        vus = sum(1 for t, m in entendus if any(m == m2 and abs(t - t2) <= 2.5 for t2, m2 in ecrits))
        acc = vus / len(entendus)
        if meilleur is None or acc > meilleur[0]:
            meilleur = (acc, p.get("version"))
    if meilleur and meilleur[0] >= ACCORD_ECOUTE:
        return {"etat": "version_verifiee", "version": meilleur[1], "accord": round(meilleur[0], 2),
                "motif": f"{int(meilleur[0] * 100)} % des mots entendus retrouvés aux mêmes instants"}
    trop_long = [v for v, x in (versions or {}).items() if x.get("duree") and max(horaires) > float(x["duree"]) + 2]
    return {"etat": "version_non_verifiee", "version": None, "accord": round(meilleur[0], 2) if meilleur else None,
            "motif": ("horaires qui ne collent pas à l'écoute gardée" if meilleur else
                      "horaires plus longs que notre fichier audio" if trop_long and len(trop_long) == len(versions or {}) else
                      "aucune écoute gardée pour comparer les horaires")}


def integrer_fichiers_locaux(base: dict, dossier: Path, noms: dict | None = None) -> list[dict]:
    """Branche les .lrc / .txt du dossier `paroles/` des données sur la bibliothèque des morceaux (source « fichier_local »).
    Seulement pour un morceau déjà connu de la bibliothèque (le nom du fichier doit le désigner exactement). Horaires gardés
    si la version est vérifiée, sinon texte seul. Rend la trace [{fichier, etat, motif, ajoute}] (journal : sans paroles)."""
    from . import morceaux
    from .paroles import lignes_de
    trace = []
    if not Path(dossier).is_dir():
        return trace
    for f in sorted(Path(dossier).iterdir()):
        if f.suffix.lower() not in (".lrc", ".txt") or not f.is_file():
            continue
        fiche = next((m for k, m in (base.get("morceaux") or {}).items()
                      if _slug(f.stem.replace("_", "-")) == _slug(k.replace("|", "-"))), None)
        if not fiche:
            trace.append({"fichier": f.name, "etat": "autre_morceau", "motif": "aucun morceau de la bibliothèque ne porte ce nom", "ajoute": False})
            continue
        lignes = lignes_de(f.read_text(encoding="utf-8", errors="ignore")[:200_000])
        cle = next(k for k, m in base["morceaux"].items() if m is fiche)
        v = verifier_fichier_local(f.name, lignes, cle.split("|")[0], cle.split("|")[1], fiche.get("versions"), fiche.get("passages"))
        ajoute = False
        if v["etat"] != "autre_morceau" and lignes:
            lot = regrouper_mots(lignes)
            if v["etat"] != "version_verifiee":
                lot = [{"debut": None, "texte": x["texte"]} for x in lot]
            ajoute = morceaux.ajouter_texte(fiche, "fichier_local", lot, version=v["version"] if v["etat"] == "version_verifiee" else "non_verifiee",
                                            fichier=f.name, verification=v["etat"])
        trace.append({"fichier": f.name, "etat": v["etat"], "motif": v["motif"], "accord": v.get("accord"), "ajoute": bool(ajoute)})
    return trace


# ---------------------------------------------------------------- rapprochement et statut
def _mots_texte(lignes: list[dict]) -> list[str]:
    return [norm(m) for x in lignes or [] for m in str(x.get("texte") or "").split() if norm(m)]


def concordance(a: list[dict], b: list[dict]) -> float:
    """Part des mots du texte le plus court retrouvés dans l'autre, dans l'ordre (0–1)."""
    x, y = _mots_texte(a), _mots_texte(b)
    if not x or not y:
        return 0.0
    sm = difflib.SequenceMatcher(None, x, y, autojunk=False)
    return round(sum(k.size for k in sm.get_matching_blocks()) / min(len(x), len(y)), 3)


def rapprocher(textes: list[dict], ecoute: list[dict] | None = None, traduction: list[dict] | None = None) -> dict:
    """Étape 6. `textes` : [{source, lignes, proprietaire?}] (références écrites, de la plus sûre à la moins sûre) ;
    `ecoute` : lignes entendues dans le fichier audio ; `traduction` : sous-titres d'une AUTRE langue.
    {statut, verifie, source, lignes, accords, indices}. Une écoute seule porte le statut `ecoute_seule` et n'est jamais
    « vérifiée » ; une traduction ne donne jamais de texte : seulement un indice de cohérence (nombre de lignes)."""
    accords, indices = [], []
    refs = [t for t in textes or [] if t.get("lignes")]
    for i, t in enumerate(refs):
        for u in refs[i + 1:]:
            accords.append({"entre": [t["source"], u["source"]], "accord": concordance(t["lignes"], u["lignes"])})
        if ecoute:
            accords.append({"entre": [t["source"], "ecoute"], "accord": concordance(ecoute, t["lignes"])})
    if traduction:
        base = (refs[0]["lignes"] if refs else ecoute) or []
        n, m = len(base), len(traduction)
        indices.append({"genre": "traduction", "lignes": [n, m], "coherent": bool(n and m and 0.6 <= m / n <= 1.6),
                        "note": "sous-titres d'une autre langue : indice de cohérence seulement, jamais un texte"})
    if refs:
        t = refs[0]
        if t.get("proprietaire"):
            statut = "proprietaire"
        elif any(x["accord"] >= (ACCORD_ECOUTE if "ecoute" in x["entre"] else 0.6) and t["source"] in x["entre"] for x in accords):
            statut = "reference_concordante"
        else:
            statut = "reference_seule"
        return {"statut": statut, "verifie": statut in VERIFIES, "source": t["source"], "lignes": t["lignes"], "accords": accords, "indices": indices}
    if ecoute:
        return {"statut": "ecoute_seule", "verifie": False, "source": "ecoute", "lignes": ecoute, "accords": accords, "indices": indices}
    return {"statut": "absentes", "verifie": False, "source": None, "lignes": [], "accords": accords, "indices": indices}


def rechercher(artiste: str, titre: str, *, fiche: dict | None = None, fichiers: list[dict] | None = None, http=None,
               hist: dict | None = None, maintenant: str = "", delai_h: float = DELAI_H, duree: float | None = None, alias=(),
               ecoute: list[dict] | None = None, traduction: list[dict] | None = None, en_ligne_permis: bool = True) -> dict:
    """Recherche approfondie et TRACÉE, dans l'ordre demandé. `fiche` : fiche du morceau (morceaux.json) ; `fichiers` :
    [{nom, lignes, etat}] déjà vérifiés par `verifier_fichier_local` ; `http` : client (absent = aucune requête) ; `hist` :
    historique modifié sur place. Rend {statut, verifie, source, lignes, trace, accords, indices, nouveau} — `nouveau` : texte
    trouvé en ligne pendant CET appel, à ranger dans la bibliothèque par l'appelant. Rien n'est écrit ici."""
    from .paroles import lignes_de
    trace, textes = [], []
    par_source = {t["source"]: t for t in (fiche or {}).get("textes") or []}

    def lignes(t):
        return [{"debut": h, "texte": x} for h, x in t["lignes"]]
    t = par_source.get("proprietaire")                                                   # 1. corrections / texte du propriétaire
    trace.append({"etape": 1, "source": "proprietaire", "reponse": "trouve" if t else "rien"})
    if t:
        textes.append({"source": "proprietaire", "lignes": lignes(t), "proprietaire": True})
    trouves = [s for s in ("2424", "fichier_local") if s in par_source]                   # 2. campagne et fichiers déposés
    for s in trouves:
        textes.append({"source": s, "lignes": lignes(par_source[s])})
    for f in fichiers or []:
        if f.get("etat") != "autre_morceau" and f.get("lignes") and "fichier_local" not in par_source:
            textes.append({"source": "fichier_local", "lignes": f["lignes"]})
            trouves.append(f.get("nom") or "fichier")
    trace.append({"etape": 2, "source": "campagne", "reponse": "trouve" if trouves else "rien", "detail": trouves})
    autres = [s for s in par_source if s not in ("proprietaire", "2424", "fichier_local")]  # 3. ressources déjà autorisées du morceau
    for s in autres:
        textes.append({"source": s, "lignes": lignes(par_source[s])})
    trace.append({"etape": 3, "source": "bibliotheque", "reponse": "trouve" if autres else "rien", "detail": autres})
    nouveau = None
    if not textes and en_ligne_permis and http is not None:                               # 4. sources en ligne autorisées
        nouveau, t4 = en_ligne_tracee(artiste, titre, duree, http, hist if hist is not None else {}, maintenant, delai_h, alias)
        trace += t4
        if nouveau:
            textes.append({"source": nouveau["source"], "lignes": lignes_de(nouveau["texte"])})
    elif not textes:
        trace.append({"etape": 4, "source": "en_ligne", "reponse": "non_interroge"})
    trace.append({"etape": 4, "source": "sites_non_interroges", "detail": sorted(k for k, v in SITES.items() if not v["utilise"])})
    trace.append({"etape": 5, "source": "ecoute", "reponse": "trouve" if ecoute else "rien"})  # 5. écoute (faite par l'appelant)
    r = rapprocher(textes, ecoute, traduction)                                            # 6. rapprochement
    trace.append({"etape": 6, "source": "rapprochement", "reponse": r["statut"], "accords": r["accords"]})
    return {**r, "trace": trace, "nouveau": nouveau}
