"""Dépôt d'une vidéo native préparée : fichier maître + écritures de données, dans le passage « Déposer des fichiers ».

Voie (02/01) : la session qui a préparé la vidéo pousse, dans le dépôt PRIVÉ, le dossier `a-deposer/clips-AAAA-MM/`
avec le fichier d'origine nommé `<code>_<artiste>_<son>.mp4` et un fichier `natives.json` :
    {"videos": [{"fichier": "M0123_artiste_son.mp4", "clip": {…}, "decision": {…}, "reservation": {…}}]}
(`clip`, `decision` et `reservation` sont ceux de `native_entree.preparer`). Le workflow existant « Déposer des
fichiers » (dossier = `clips-AAAA-MM`) dépose le fichier tel quel dans la Release, puis ce module écrit la fiche dans
`data/clips.json`, la décision et le registre natif — seulement si TOUT concorde :
  - le fichier déposé a exactement l'empreinte annoncée (sha256 de la fiche = version maître, jamais réencodée) ;
  - le fichier est bien dans la Release (déposé à ce passage, ou déjà présent avec la même taille) ;
  - le numéro est libre (ou déjà pris par CETTE vidéo : un second passage ne change rien) ;
  - cette vidéo (même empreinte) n'a pas déjà un autre numéro ; la décision n'existe pas déjà ;
  - la fiche est bien une vidéo native (`mode: native`) avec son compte et sa campagne.
Sinon rien n'est écrit pour cette vidéo et le motif est affiché (sans donnée privée : numéro et motif seulement).
Aucune validation n'est décidée ici : la décision arrive telle que préparée (sans statut = en attente dans la salle).
Ce module n'a besoin d'aucun outil lourd (le passage de dépôt n'installe que `requests`).
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

NOM_MAITRE = re.compile(r"M\d{4}_[a-z0-9_-]+\.mp4")
FICHIER = "natives.json"


def est_maitre(nom: str, release: str) -> bool:
    """Nom d'un fichier maître (`M0123_artiste_son.mp4`) déposé dans une Release de vidéos : gardé tel quel."""
    return str(release).startswith("clips-") and bool(NOM_MAITRE.fullmatch(nom or ""))


def empreinte(f: Path) -> str:
    h = hashlib.sha256()
    with open(f, "rb") as x:
        for bloc in iter(lambda: x.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def verifier(v: dict, fichier: Path | None, release: str, deposes: list[str], presents: dict, clips: list[dict],
             decisions: dict, registre: dict) -> tuple[str, str]:
    """→ ("ecrire" | "deja" | "refus", motif). Ne modifie rien."""
    c, d, nom = v.get("clip") or {}, v.get("decision") or {}, str(v.get("fichier") or "")
    code, nat = str(c.get("code") or ""), c.get("native") or {}
    if not re.fullmatch(r"M\d{4}", code) or c.get("id") != code:
        return "refus", "numéro absent ou mal formé"
    if not est_maitre(nom, release) or not nom.startswith(code + "_"):
        return "refus", "nom de fichier différent de <numéro>_<artiste>_<son>.mp4"
    if c.get("mode") != "native" or not c.get("compte_cible") or not d.get("campagne") or d.get("chaine_prevue") != c.get("compte_cible"):
        return "refus", "fiche incomplète (vidéo native, compte, campagne)"
    if d.get("approuve_par") in ("auto", "exception"):
        return "refus", "une validation automatique ne s'écrit pas à la main"
    sha = str(nat.get("sha256") or "")
    if len(sha) != 64 or (c.get("version_maitre") or {}).get("sha256") != sha or (c.get("version_maitre") or {}).get("reencodee"):
        return "refus", "empreinte de la version maître absente ou incohérente"
    existant = next((x for x in clips if x.get("code") == code), None)
    if existant is not None:
        if (existant.get("native") or {}).get("sha256") == sha:
            return "deja", "déjà enregistrée"
        return "refus", "numéro déjà pris par une autre vidéo"
    if any((x.get("native") or {}).get("sha256") == sha for x in clips):
        return "refus", "cette vidéo a déjà un autre numéro"
    if code in decisions:
        return "refus", "une décision existe déjà pour ce numéro"
    autre = (registre.get("videos") or {}).get(nat.get("cle") or sha)
    if autre and (autre.get("code") not in (None, code) or autre.get("compte") != c.get("compte_cible")):
        return "refus", "vidéo déjà réservée autrement dans le registre natif"
    if fichier is None or not fichier.is_file():
        return "refus", "fichier absent du dépôt"
    if empreinte(fichier) != sha:
        return "refus", "le fichier n'a pas l'empreinte annoncée"
    if nom not in deposes and presents.get(nom) != fichier.stat().st_size:
        return "refus", "fichier non déposé dans la Release"
    return "ecrire", ""


def entrer(liste: dict, dossier_fichiers: Path, release: str, deposes: list[str], presents: dict, clips: list[dict],
           decisions: dict, registre: dict) -> dict:
    """Applique `natives.json` aux listes données (en mémoire). → {code: "écrite" | "déjà enregistrée" | "refus : motif"}."""
    bilan = {}
    for v in (liste.get("videos") if isinstance(liste, dict) else None) or []:
        c = v.get("clip") or {}
        nom = str(v.get("fichier") or "")
        f = dossier_fichiers / nom if nom and "/" not in nom and "\\" not in nom else None
        quoi, motif = verifier(v, f, release, deposes, presents, clips, decisions, registre)
        code = str(c.get("code") or "?")[:5]
        if quoi == "ecrire":
            clips.append({**c, "video": {"type": "release", "tag": release, "nom": nom}})
            decisions[c["code"]] = dict(v["decision"])
            reserve = dict(v.get("reservation") or {"compte": c["compte_cible"], "campagne": v["decision"]["campagne"], "etat": "prevue"})
            registre.setdefault("videos", {})[c["native"].get("cle") or c["native"]["sha256"]] = {**reserve, "code": c["code"]}
            bilan[code] = "écrite"
        else:
            bilan[code] = motif if quoi == "deja" else "refus : " + motif
    return bilan


def passage(git: Path, travail: Path, release: str, deposes: list[str], data: Path, presents=None) -> dict:
    """Appelé par musique/deposer après le dépôt. Sans `natives.json` dans le dossier : rien (comportement d'avant)."""
    from .commun import ecrire, lire
    source = git / FICHIER
    if not str(release).startswith("clips-") or not source.is_file():
        return {}
    try:
        liste = json.loads(source.read_text(encoding="utf-8"))
    except ValueError:
        return {"?": "refus : natives.json illisible"}
    clips, decisions = lire(data / "clips.json", []) or [], lire(data / "decisions.json", {}) or {}
    registre = lire(data / "bibliotheque_native.json", {}) or {}
    bilan = entrer(liste, travail, release, deposes, presents() if callable(presents) else (presents or {}), clips, decisions, registre)
    if any(x == "écrite" for x in bilan.values()):
        ecrire(data / "clips.json", clips)
        ecrire(data / "decisions.json", decisions)
        ecrire(data / "bibliotheque_native.json", registre)
    return bilan
