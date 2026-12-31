"""Bibliothèque PRIVÉE de paroles vérifiées (28/12) : data/paroles_verifiees.json.

Une entrée par version audio d'un morceau (artiste + titre + fichier son) ; chaque mot garde son instant dans
le MORCEAU (pas dans la vidéo), son texte, sa provenance et son statut :
  - « auto »   : transcrit / aligné par le moteur (jamais réutilisé tel quel comme vérité) ;
  - « valide » : corrigé ou confirmé par le propriétaire dans Clipping Studio → réutilisé par TOUTES les vidéos
                 suivantes du même morceau (même fichier son), sans nouvelle transcription.
Une correction n'invente rien : seuls les mots saisis par le propriétaire deviennent « valide ».
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone

from .commun import DATA, lire, ecrire

FICHIER = DATA / "paroles_verifiees.json"


def _slug(t: str) -> str:
    n = unicodedata.normalize("NFKD", (t or "").lower())
    return re.sub(r"[^a-z0-9]+", "-", "".join(ch for ch in n if not unicodedata.combining(ch))).strip("-")


def cle(artiste: str, titre: str, source: str) -> str:
    return f"{_slug(artiste)}|{_slug(re.sub(r'[(].*?[)]', '', titre or ''))}|{source}"


def _maintenant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def mots_valides(k: str, debut: float, fin: float, base: dict | None = None) -> list[dict] | None:
    """Mots VALIDÉS couvrant tout le passage [debut, fin] (instants relatifs au passage), sinon None."""
    e = (base if base is not None else lire(FICHIER, {}) or {}).get(k)
    if not e:
        return None
    dedans = [m for m in e.get("mots", []) if debut <= m["t"] < fin]
    if not dedans or any(m.get("statut") != "valide" for m in dedans):
        return None
    zones = e.get("zones_valides") or []
    if not any(a <= debut and b >= fin for a, b in zones):
        return None
    out = []
    for i, m in enumerate(dedans):
        f = m.get("f") or (dedans[i + 1]["t"] if i + 1 < len(dedans) else m["t"] + 0.5)
        out.append({"debut": round(m["t"] - debut, 3), "fin": round(min(f, fin) - debut, 3), "mot": m["mot"],
                    "confiance": "elevee", "affiche": True, "phrase": bool(m.get("phrase"))})
    return out


def enregistrer_auto(k: str, debut: float, mots: list[dict], origine: str, base: dict | None = None) -> dict:
    """Garde la transcription d'une vidéo (statut « auto ») sans jamais écraser un mot validé."""
    b = base if base is not None else (lire(FICHIER, {}) or {})
    e = b.setdefault(k, {"mots": [], "zones_valides": [], "historique": []})
    zones = e.get("zones_valides") or []
    neufs = [{"t": round(debut + w["debut"], 3), "f": round(debut + w["fin"], 3), "mot": w["mot"], "statut": "auto",
              "source": origine, "confiance": w.get("confiance")} for w in mots]
    a, z = (neufs[0]["t"], neufs[-1]["f"]) if neufs else (0, 0)
    garde = [m for m in e["mots"] if m.get("statut") == "valide" or not (a - 0.05 <= m["t"] <= z + 0.05)]
    neufs = [m for m in neufs if not any(za <= m["t"] < zb for za, zb in zones)]
    e["mots"] = sorted(garde + neufs, key=lambda m: m["t"])
    e["maj"] = _maintenant()
    if base is None:
        ecrire(FICHIER, b)
    return b


def corriger(k: str, debut: float, fin: float, mots: list[list], qui: str = "proprietaire",
             base: dict | None = None) -> dict:
    """Correction du propriétaire pour le passage [debut, fin] du morceau : mots = [[instant relatif, mot], …].
    Les mots du passage sont remplacés et deviennent « valide » ; la zone est notée comme vérifiée."""
    b = base if base is not None else (lire(FICHIER, {}) or {})
    e = b.setdefault(k, {"mots": [], "zones_valides": [], "historique": []})
    avant = [m["mot"] for m in e["mots"] if debut <= m["t"] < fin]
    hors = [m for m in e["mots"] if not (debut <= m["t"] < fin)]
    nouveaux = []
    for i, (t, mot) in enumerate(mots):
        mot = re.sub(r"\s+", " ", str(mot)).strip()[:40]
        if not mot:
            continue
        nouveaux.append({"t": round(debut + float(t), 3), "mot": mot, "statut": "valide", "source": qui})
    for i, m in enumerate(nouveaux):
        m["f"] = nouveaux[i + 1]["t"] if i + 1 < len(nouveaux) else round(min(m["t"] + 0.6, fin), 3)
    e["mots"] = sorted(hors + nouveaux, key=lambda m: m["t"])
    e["zones_valides"] = _fusion((e.get("zones_valides") or []) + [[round(debut, 3), round(fin, 3)]])
    e["historique"] = (e.get("historique") or [])[-49:] + [{"le": _maintenant(), "qui": qui, "debut": debut,
                                                             "fin": fin, "avant": " ".join(avant)[:500],
                                                             "apres": " ".join(m["mot"] for m in nouveaux)[:500]}]
    e["maj"] = _maintenant()
    if base is None:
        ecrire(FICHIER, b)
    return b


def _fusion(zones: list[list[float]]) -> list[list[float]]:
    out: list[list[float]] = []
    for a, z in sorted(zones):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], z)
        else:
            out.append([a, z])
    return out


def appliquer_zones(k, debut, fin, mots, base=None):
    """Réutilise les corrections des seules zones communes à une nouvelle découpe."""
    e = (base if base is not None else (lire(FICHIER, {}) or {})).get(k) or {}
    zones = [(max(a, debut), min(b, fin)) for a, b in e.get("zones_valides", [])
             if a < fin and b > debut]
    if not zones:
        return mots

    def dedans(t):
        return any(a <= t < b for a, b in zones)

    fusion = [dict(m) for m in mots if not dedans(debut + m["debut"])]
    for w in e.get("mots", []):
        if w.get("statut") != "valide" or not dedans(w["t"]):
            continue
        fusion.append(dict(debut=round(w["t"]-debut, 3),
                           fin=round(min(w.get("f") or w["t"]+0.5, fin)-debut, 3),
                           mot=w["mot"], confiance="elevee", affiche=True, phrase=bool(w.get("phrase"))))
    fusion.sort(key=lambda m: m["debut"])
    for a, b in zip(fusion, fusion[1:]):
        a["fin"] = min(a["fin"], b["debut"])
    return fusion


def _lecture_stricte():
    """Comme `lire`, mais un fichier abîmé lève une erreur au lieu de passer pour vide (il serait sinon écrasé)."""
    import json
    if not FICHIER.exists():
        return {}
    base = json.loads(FICHIER.read_text(encoding="utf-8"))
    if not isinstance(base, dict):
        raise ValueError("Bibliothèque invalide, écriture annulée")
    return base


def motif(c):
    """Un texte corrigé après gravure ne corrige jamais le fichier vidéo déjà produit."""
    if c.get("paroles_a_verifier") or c.get("revision_paroles_requise"):
        return "paroles à vérifier, confirmer le passage et demander une nouvelle version"
    if not c.get("paroles_cle") or not c.get("paroles_mots"):
        return "texte ou version audio manquante"
    try:
        e=_lecture_stricte().get(c["paroles_cle"],{})
        d,z=c["debut"],c["fin"]
        if not z>d:
            return "passage invalide"
        zones=e.get("zones_valides") or []
        def couvre(t):
            return d<=t<z and any(a<=t<b for a,b in zones)
        attendu=[(round(w["t"]*1000),w["mot"]) for w in e.get("mots",[])
                 if w.get("statut")=="valide" and couvre(w["t"])]
        rendu=[(round((d+t)*1000),mot) for t,mot in c["paroles_mots"] if couvre(round(d+t,3))]
        if attendu!=rendu:
            return "correction postérieure ou différente du rendu, nouvelle version requise"
        if c.get("paroles_source")=="paroles_verifiees" and not mots_valides(c["paroles_cle"],d,z,{c["paroles_cle"]:e}):
            return "preuve du passage validé indisponible"
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return "vérification de la bibliothèque impossible"
    return None
