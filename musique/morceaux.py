"""Bibliothèque permanente des morceaux (chantier 4, 31/12) : data/morceaux.json, dépôt PRIVÉ.

Une fiche par morceau (« artiste|titre ») : versions audio (durée + empreintes), textes par source, passages déjà calés,
vidéos qui l'utilisent. Les mots validés un par un restent dans data/paroles_verifiees.json (écrit par Studio) : les deux
fichiers se complètent, aucun n'écrase l'autre. Une source humaine passe toujours devant et n'est jamais remplacée.
  python -m musique.morceaux amorcer               fiches créées depuis nos données (aucun réseau)
  python -m musique.morceaux preparer [--max 5]    paroles des morceaux à venir, avant toute production
"""
from __future__ import annotations

import base64
import hashlib
import re
import struct
import sys
import zlib
from pathlib import Path

from . import paroles_verifiees as pv
from .commun import CLIPS, DATA, ecrire, lire, maintenant

FICHIER = DATA / "morceaux.json"
RANG = {"proprietaire": 0, "2424": 1, "fichier_local": 1, "lrclib": 2, "fichier": 3, "lyrics.ovh": 4}
MEME_VERSION, AUTRE_VERSION, INCONNUE = "meme", "autre", "inconnue"


def identifiant(artiste: str, titre: str) -> str:
    return pv.cle(artiste, titre, "").rstrip("|")


def lire_base() -> dict:
    """Lecture stricte : un fichier abîmé lève une erreur au lieu de passer pour vide et d'être écrasé."""
    import json
    b = json.loads(FICHIER.read_text(encoding="utf-8")) if FICHIER.exists() else {"version": 1, "morceaux": {}}
    if not isinstance(b, dict) or not isinstance(b.get("morceaux"), dict):
        raise ValueError("Bibliothèque de morceaux invalide, écriture annulée")
    integrer_fournies(b, lire(FICHIER.with_name("paroles_fournies.json"), {}) or {})
    corrigees = lire(pv.FICHIER, {}) or {}
    for k, f in b["morceaux"].items():           # mots corrigés dans Studio depuis la suspension : le morceau repart
        s = f.get("suspension")
        if s and str((corrigees.get(f"{k}|{s.get('version')}") or {}).get("maj") or "")[:19] > str(s["le"])[:19]:
            f.pop("suspension")
    return b


def integrer_fournies(base: dict, fournies: dict) -> int:
    """Paroles complètes collées dans Studio (data/paroles_fournies.json, écrit par Studio seulement) : elles passent devant
    toutes les autres sources du morceau et remettent en route un morceau suspendu."""
    n = 0
    for x in fournies.values():
        if not isinstance(x, dict) or not x.get("lignes") or not x.get("artiste") or not x.get("titre"):
            continue
        f = fiche(base, x["artiste"], x["titre"])
        if ajouter_texte(f, "proprietaire", [{"debut": None, "texte": t} for t in x["lignes"] if isinstance(t, str)]):
            next(t for t in f["textes"] if t["source"] == "proprietaire")["recu_le"] = str(x.get("le") or maintenant()).replace("Z", "+00:00")
            n += 1
    return n


def fiche(base: dict, artiste: str, titre: str, invites=()) -> dict:
    f = base.setdefault("morceaux", {}).setdefault(identifiant(artiste, titre), {
        "artiste": artiste, "titre": titre, "invites": [], "album": None, "versions": {}, "textes": [], "passages": [],
        "videos": [], "historique": [], "cree_le": maintenant()})
    f["invites"] = sorted({*f["invites"], *(x for x in invites if x)})
    return f


# ---------------------------------------------------------------- version audio
def signature(fichier: Path) -> dict:
    """Durée, sha256 et empreinte sonore (Chromaprint) : reconnaît le même enregistrement dans un autre fichier."""
    from . import empreintes, montage
    fp = empreintes.lire(Path(fichier))
    return {"duree": round(montage.duree_video(Path(fichier)), 2), "sha256": hashlib.sha256(Path(fichier).read_bytes()).hexdigest(),
            "empreinte": base64.b64encode(zlib.compress(struct.pack(f"={len(fp)}I", *fp))).decode() if fp else None}


def _fp(v: dict) -> tuple:
    try:
        d = zlib.decompress(base64.b64decode(v["empreinte"]))
        return struct.unpack(f"={len(d) // 4}I", d)
    except Exception:  # noqa: BLE001
        return ()


def compatible(a: dict, b: dict) -> str:
    """Deux fichiers sont-ils LE MÊME enregistrement ? Un remix, un live ou une version accélérée ne partage pas ses horaires."""
    if a.get("sha256") and a.get("sha256") == b.get("sha256"):
        return MEME_VERSION
    x, y = _fp(a), _fp(b)
    if x and y:
        from . import empreintes
        r = empreintes.comparer(x, y)
        proche = abs(float(a.get("duree") or 0) - float(b.get("duree") or 0)) <= 3
        if r["etat"] == "CORRESPONDANCE_PROBABLE" and proche and r["decalage_trames"] * 0.124 < 0.4:
            return MEME_VERSION
        if r["etat"] == "NON_RECONNU" or not proche:
            return AUTRE_VERSION
    return INCONNUE


# ---------------------------------------------------------------- textes
def ajouter_texte(f: dict, source: str, lignes: list[dict], *, version: str | None = None, **infos) -> bool:
    """Ajoute ou met à jour le texte d'UNE source. Le texte du propriétaire n'est jamais remplacé par une autre source, et
    son ancienne version reste dans l'historique."""
    lot = [[None if x.get("debut") is None else round(float(x["debut"]), 2), x["texte"]] for x in lignes if x.get("texte")]
    if not lot:
        return False
    neuf = {"source": source, "synchronise": any(t is not None for t, _ in lot), "version": version, "lignes": lot,
            "recu_le": maintenant(), **{k: v for k, v in infos.items() if v is not None}}
    for k, t in enumerate(f["textes"]):
        if t["source"] == source and t.get("version") == version:
            if t["lignes"] == lot:
                return False
            f["historique"] = f["historique"][-29:] + [{"le": maintenant(), "action": "texte remplacé", "ancien": t}]
            f["textes"][k] = neuf
            return True
    f["textes"].append(neuf)
    return True


NOMS = {"proprietaire": "fichier_paroles", "2424": "paroles_2424"}


def textes_classes(f: dict | None, version: str | None) -> list[tuple[str, list[dict]]]:
    """[(origine, lignes)] du plus sûr au moins sûr : propriétaire, 2424, paroles synchronisées, autres. Tous sont essayés avant de
    changer de passage. Les horaires ne servent que s'ils viennent du même enregistrement ; sinon : texte seul."""
    out = []
    for t in sorted((f or {}).get("textes") or [], key=lambda x: (RANG.get(x["source"], 9), x.get("version") != version, not x.get("synchronise"))):
        sur = t.get("version") in (None, version) or compatible(
            f["versions"].get(t["version"]) or {}, f["versions"].get(version) or {}) == MEME_VERSION
        out.append((NOMS.get(t["source"], "bibliotheque"), [{"debut": h if sur else None, "texte": x} for h, x in t["lignes"]]))
    return out[:4]


def meilleur_texte(f: dict | None, version: str | None) -> tuple[str, list[dict]] | None:
    return next(iter(textes_classes(f, version)), None)


def noter_passage(f: dict, version: str, debut: float, fin: float, code: str, rapport: dict) -> None:
    """Garde le résultat du calage : méthode, contrôle et mots entendus (pour diagnostiquer sans tout refaire)."""
    ctl = rapport.get("controle") or {}
    entendus = [[round(w["debut"], 2), round(w["fin"], 2), w["mot"], round(float(w.get("proba", 1)), 2)] for w in rapport.get("entendus") or []]
    x = {"version": version, "debut": round(debut, 2), "fin": round(fin, 2), "code": code, "le": maintenant(),
         "methode": rapport.get("methode"), "source": rapport.get("source"), "ecart": rapport.get("ecart"),
         "accord": rapport.get("accord"), "etat": ctl.get("etat"), "anomalies": ctl.get("anomalies") or [], "entendus": entendus}
    if rapport.get("refus"):                 # contrôle avant montage : passage calé mais refusé, aucune vidéo montée
        x["refus"] = rapport["refus"]
    f["passages"] = [p for p in f["passages"] if not (p["version"] == version and abs(p["debut"] - x["debut"]) < 0.1
                                                      and abs(p["fin"] - x["fin"]) < 0.1)][-19:] + [x]
    if code and ctl.get("etat") != "defectueux" and not rapport.get("refus") and code not in f["videos"]:
        f["videos"].append(code)


def passages_defectueux(f: dict | None, version: str) -> list[tuple[float, float]]:
    return [(p["debut"], p["fin"]) for p in (f or {}).get("passages", []) if p["version"] == version and p.get("etat") == "defectueux"]


def suspendu(f: dict | None, version: str, moteur: str = "") -> bool:
    """Deux passages différents refusés et aucun réussi depuis : le morceau attend une correction. Une nouvelle parole, une
    correction du propriétaire ou un nouveau moteur le remet en route tout seul."""
    s = (f or {}).get("suspension") or {}
    if not s or s.get("version") != version or (moteur and s.get("moteur") != moteur):
        return False
    return not any(t["recu_le"] > s["le"] for t in f["textes"])


def suspendre(f: dict, version: str, motif: str, moteur: str = "", cause: str = "") -> None:
    """`cause` (contrôle avant montage) : sans_texte, synchronisation, chant_sans_paroles, mots_caches — pour le chef et Studio."""
    f["suspension"] = {"le": maintenant(), "version": version, "motif": motif, "moteur": moteur, **({"cause": cause} if cause else {})}


def fusionner(base: dict, relevé: dict) -> None:
    """Rejoue sur la base À JOUR ce qu'un montage a appris (deux montages simultanés ne s'écrasent pas)."""
    f = fiche(base, relevé["artiste"], relevé["titre"], relevé.get("invites") or ())
    nom = relevé["version"]
    if relevé.get("signature"):
        f["versions"][nom] = {**f["versions"].get(nom, {}), **relevé["signature"]}
    if relevé.get("album") and not f.get("album"):
        f["album"] = relevé["album"]
    for t in relevé.get("textes") or []:
        ajouter_texte(f, t["source"], t["lignes"], version=t.get("version"), **(t.get("infos") or {}))
    for p in relevé.get("passages") or []:
        noter_passage(f, nom, p["debut"], p["fin"], p.get("code", ""), p["rapport"])
        if (p["rapport"].get("controle") or {}).get("etat") != "defectueux" and not p["rapport"].get("refus"):
            f.pop("suspension", None)
    if relevé.get("suspendre"):
        suspendre(f, nom, relevé["suspendre"], relevé.get("moteur", ""), relevé.get("cause", ""))


# ---------------------------------------------------------------- amorçage et préparation
def amorcer(base: dict, clips: list[dict], analyses: dict[str, dict], verifiees: dict) -> int:
    """Réutilise ce que nous avons déjà : horaires LRCLIB gardés par l'analyse des sons, morceaux et vidéos connus."""
    n = 0
    for c in clips:
        if not c.get("titre_son") or not c.get("paroles_cle") or c.get("essai") or c.get("demo"):
            continue
        f = fiche(base, c["artiste"], c["titre_son"])
        f["versions"].setdefault(Path(c.get("source") or "").name, {})
        if c.get("code") and c["code"] not in f["videos"]:
            f["videos"].append(c["code"])
            n += 1
    for a in analyses.values():
        nom = a.get("fichier") or ""
        lignes = [{"debut": s["debut"], "texte": s["texte"]} for s in a.get("segments") or [] if s.get("texte")]
        if not lignes:
            continue
        f = fiche(base, nom.split("_")[0], a.get("titre") or "", re.split(r"[,&]", a.get("invites") or ""))
        f["versions"].setdefault(nom, {})["duree"] = a.get("duree")
        n += ajouter_texte(f, "lrclib", lignes, version=None)
    return n


def a_preparer(base: dict, listes: dict, evals_artistes: dict, noms: dict, maximum: int) -> list[tuple[str, str]]:
    """[(clé artiste, titre)] : d'abord les morceaux des campagnes actives, puis les albums, sans texte connu."""
    out = []
    for cid, cle in evals_artistes.items():
        for t in (listes.get(cid) or [])[:maximum]:
            f = (base.get("morceaux") or {}).get(identifiant(cle, t)) or {}
            essai = f.get("cherche_le") or ""
            if not f.get("textes") and essai[:10] != maintenant()[:10]:       # introuvable : un nouvel essai par jour
                out.append((cle, t))
    return list(dict.fromkeys(out))[:maximum]


def lire_emplacement(media: dict) -> str:
    """Contenu d'un petit fichier texte déjà rangé dans une Release privée (« release:<tag>/<nom> »)."""
    import subprocess
    import tempfile
    tag, nom = next(x for x in media["emplacements"] if x.startswith("release:"))[8:].split("/", 1)
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["gh", "release", "download", tag, "-p", nom, "-D", d], check=True, capture_output=True, timeout=60)
        return (Path(d) / nom).read_text(encoding="utf-8", errors="ignore")[:200_000]


def preparer(base: dict, lot: list[tuple[str, str]], noms: dict, chercher, medias: dict | None = None, briefs: dict | None = None,
             telecharger=None) -> int:
    from . import recherche_paroles as rp
    from .paroles import lignes_de
    n = 0
    for cle, titre in lot:
        f = fiche(base, cle, titre)
        f["cherche_le"] = maintenant()
        bloc = rp.du_brief((briefs or {}).get((cle, titre), ""))
        if bloc:
            n += ajouter_texte(f, "2424", lignes_de(bloc))
            continue
        fourni = False
        for m in rp.fichiers_2424(medias or {}, cle, titre):            # .lrc / .srt / .vtt / .txt reçu avec la campagne
            try:
                lignes = lignes_de((telecharger or lire_emplacement)(m))
            except Exception:  # noqa: BLE001 — fichier illisible : source suivante
                continue
            if lignes:
                n += ajouter_texte(f, "2424", lignes)
                fourni = True
                break
        if fourni:
            continue
        r = chercher(noms.get(cle, cle), titre)
        if r:
            f["album"] = f.get("album") or r.get("album")
            n += ajouter_texte(f, r["source"], lignes_de(r["texte"]), reference=r.get("reference"), duree=r.get("duree"))
    return n


def main(argv=None) -> int:
    import argparse
    import json
    p = argparse.ArgumentParser()
    p.add_argument("commande", choices=["amorcer", "preparer"])
    p.add_argument("--max", type=int, default=None)
    a = p.parse_args(argv)
    base = lire_base()
    analyses = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in sorted((DATA / "analyses").glob("*.json"))}
    n = amorcer(base, lire(CLIPS, []), analyses, lire(pv.FICHIER, {}))
    from . import recherche_paroles as rp
    locaux = rp.integrer_fichiers_locaux(base, DATA.parent / "paroles")      # .lrc / .txt déposés pour un morceau connu
    n += sum(1 for x in locaux if x["ajoute"])
    if locaux:                                                               # journal public : compteurs seulement
        print("Fichiers de paroles déposés : " + ", ".join(f"{k} {v}" for k, v in sorted(
            __import__("collections").Counter(x["etat"] for x in locaux).items())))
    if a.commande == "preparer":
        from . import albums, recherche_paroles, strategie
        from .commun import reglages
        cfg = reglages()
        camps = (lire(DATA / "campagnes.json", {}) or {}).get("campagnes") or {}
        etat = lire(DATA / "agence.json", {}) or {}
        actives = {k: c for k, c in camps.items() if c.get("statut_site") == "en_cours"
                   and c.get("statut") not in ("TERMINEE", "IGNOREE", "DECOUVERTE", "ANALYSEE", "ELIGIBLE")}
        listes = albums.tracklists(actives, etat.get("tracklists"))
        cles, noms = {}, {x["cle"]: x.get("nom", x["cle"]) for x in cfg.get("artistes", [])}
        for k, c in actives.items():
            nom, titre = strategie.titre_campagne(c)
            cles[k] = next((x for x in noms if pv._slug(noms[x]) in pv._slug(nom) or x in pv._slug(nom).split("-")), "")
            if not listes.get(k) and titre:
                listes[k] = [titre]
        cles = {k: v for k, v in cles.items() if v}
        maximum = a.max or int((cfg.get("agence") or {}).get("paroles_preparees", 5))
        lot = a_preparer(base, listes, cles, noms, maximum)
        # 02/01 : variantes du nom d'artiste, trace et historique des requêtes (aucune requête refaite avant le délai réglé)
        import requests
        hist = lire(DATA / "recherches_paroles.json", {}) or {}
        avant = len(hist.get("recherches") or {}), max([x.get("le", "") for x in (hist.get("recherches") or {}).values()] or [""])
        delai = recherche_paroles.reglage_recherche(cfg)["delai_heures"]
        n += preparer(base, lot, noms, lambda x, t: recherche_paroles.en_ligne_tracee(x, t, None, requests, hist, maintenant(), delai)[0],
                      medias=lire(DATA / "medias.json", {}) or {},
                      briefs={(v, t): actives[k].get("brief") or "" for k, v in cles.items() for t in listes.get(k, [])[:1]})
        apres = len(hist.get("recherches") or {}), max([x.get("le", "") for x in (hist.get("recherches") or {}).values()] or [""])
        if apres != avant:
            ecrire(DATA / "recherches_paroles.json", hist)
    if n:
        base["maj"] = maintenant()
        ecrire(FICHIER, base)
    pleins = sum(1 for f in base["morceaux"].values() if f["textes"])
    print(f"Bibliothèque : {len(base['morceaux'])} morceau(x), {pleins} avec paroles, {n} ajout(s)")     # journal public
    return 0


if __name__ == "__main__":
    sys.exit(main())
