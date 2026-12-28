"""Transfert des vidéos de bibliothèque 2424 : branches `claude/*` du dépôt privé → Release + registre de `main` (28/12).

La session planifiée ne peut pousser que sur une branche `claude/*`. Elle y laisse les fichiers
(`a-deposer/<release>/…`) et leur fiche (`data/medias.json`, champ `a_deposer`). Ce module, lancé par
GitHub Actions (deposer.yml, sans Claude), termine le travail :
  1. liste les fichiers en attente sur les branches (et dans d'anciens commits donnés avec --commits) ;
  2. contrôle l'empreinte SHA-256 du fichier contre sa fiche, écarte les doublons (empreinte ou adresse d'origine) ;
  3. envoie dans la Release privée puis RELIT la Release : taille et empreinte doivent être identiques ;
  4. seulement alors : fiche dans le registre de main (nouvel identifiant) + fichier noté « déjà téléchargé ».
Reprise possible à tout moment : un fichier déjà dans la Release n'est pas renvoyé. La sauvegarde repart toujours
du dernier `main` (rien d'écrasé). Une erreur est mémorisée dans data/blocages.json, signalée UNE fois
(échec du workflow → e-mail GitHub), réessayée en silence, et close seule quand le fichier est rangé.

Seules les fiches de type `bibliotheque_2424` sont prises ; les branches ne sont jamais modifiées.
Les journaux sont publics : seulement des compteurs et des codes d'erreur.

  python -m musique.transfert lister   [--commits a,b]     → EN_ATTENTE n
  python -m musique.transfert ranger   [--commits a,b]     → envoi, vérification, commit sur main
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import medias
from .commun import DONNEES, ecrire, lire, maintenant

TYPE = "bibliotheque_2424"
RE_RELEASE = re.compile(r"^(entrees|banque-[a-z0-9-]+)$")
RE_NOM = re.compile(r"^[a-z0-9][a-z0-9_-]*\.(mp4|mov|m4v|webm|mkv)$")
RE_COMMIT = re.compile(r"^[0-9a-f]{7,40}$")


def _git(dep: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(dep), *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {args[0]} : code {r.returncode}")
    return r.stdout


def _json(dep: Path, ref: str, f: str) -> dict:
    try:
        return json.loads(_git(dep, "show", f"{ref}:{f}"))
    except (RuntimeError, ValueError):
        return {}


def branches(dep: Path) -> list[str]:
    return [b for b in _git(dep, "for-each-ref", "--format=%(refname)", "refs/remotes/origin/claude/").split() if b]


def fichiers_ref(dep: Path, ref: str) -> list[dict]:
    """Fichiers de bibliothèque laissés sur une branche (ou un commit) : [{ref, chemin, fiche}]."""
    presents = set(_git(dep, "ls-tree", "-r", "--name-only", "-z", ref, "--", "a-deposer/").split("\0")) - {""}
    if not any(RE_NOM.match(Path(p).name) for p in presents):
        return []
    out = []
    for m in (_json(dep, ref, "data/medias.json").get("medias") or {}).values():
        c = m.get("a_deposer") or {}
        rel, nom = str(c.get("release") or ""), str(c.get("nom") or "")
        chemin = f"a-deposer/{rel}/{nom}"
        if m.get("type") == TYPE and m.get("sha256") and RE_RELEASE.match(rel) and RE_NOM.match(nom) and chemin in presents:
            out.append({"ref": ref, "chemin": chemin, "fiche": m})
    return out


def connue(reg: dict, fiche: dict) -> dict | None:
    """Fiche de main déjà RANGÉE pour ce fichier : même empreinte, ou même vidéo de la bibliothèque."""
    urls = {medias.normaliser_url(u) for u in fiche.get("urls") or []}
    for m in (reg.get("medias") or {}).values():
        if m.get("emplacements") and (m.get("sha256") == fiche["sha256"] or urls & set(m.get("urls") or [])):
            return m
    return None


def _cle_biblio(url: str) -> tuple[str, str] | None:
    m = re.match(r"^bibliotheque-2424://([^/]+)/(.+)$", url or "")
    return (m.group(1), m.group(2)) if m else None


def _notes_manquantes(reg: dict, etat: dict, fiche: dict) -> bool:
    """La campagne et le « déjà téléchargé » sont-ils à noter pour un fichier déjà rangé ?"""
    m = connue(reg, fiche)
    if not m or not set(fiche.get("campagnes") or []) <= set(m.get("campagnes") or []):
        return True
    for u in fiche.get("urls") or []:
        k = _cle_biblio(u)
        if k and k[1] not in (((etat.get("campagnes") or {}).get(k[0]) or {}).get("telecharges") or []):
            return True
    return False


def en_attente(dep: Path, reg: dict, etat: dict | None = None, commits: list[str] | None = None) -> list[dict]:
    """Fichiers pas encore rangés (chaque vidéo une seule fois). `etat` donné : aussi ceux dont une note manque."""
    vus, out = set(), []
    for ref in branches(dep) + list(commits or []):
        for x in fichiers_ref(dep, ref):
            f = x["fiche"]
            cles = {f["sha256"], *(f.get("urls") or [])}
            if cles & vus:
                continue
            if connue(reg, f) and (etat is None or not _notes_manquantes(reg, etat, f)):
                continue
            vus |= cles
            out.append(x)
    return out


# ------------------------------------------------------------------------------------------ registre (pur)
def inscrire(reg: dict, etat: dict, fiche: dict, emplacement: str) -> str:
    """Note un fichier RANGÉ ET VÉRIFIÉ. Idempotent. Retourne « nouveau » ou « doublon »."""
    m = connue(reg, fiche)
    resultat = "doublon" if m else "nouveau"
    if not m:
        m = next((x for x in reg["medias"].values() if x.get("sha256") == fiche["sha256"]), None)
        if m is None:
            m = copy.deepcopy(fiche)
            m["id"] = medias.nouvel_id(reg)          # l'identifiant de la branche peut déjà servir sur main
            m["emplacements"] = []
            reg["medias"][m["id"]] = m
        m.pop("a_deposer", None)
        medias._ajouter_unique(m.setdefault("emplacements", []), emplacement)
        m["range_le"] = maintenant()
    for champ in ("campagnes", "urls", "origines"):
        for v in fiche.get(champ) or []:
            medias._ajouter_unique(m.setdefault(champ, []), v)
    for u in fiche.get("urls") or []:
        k = _cle_biblio(u)
        if k:
            c = etat.setdefault("campagnes", {}).setdefault(k[0], {})
            medias._ajouter_unique(c.setdefault("telecharges", []), k[1])
    return resultat


def noter_blocages(bloc: dict, erreurs: dict[str, str], resolus: set[str], quand: str) -> list[str]:
    """Mémoire des blocages. Retourne ceux à signaler (nouveaux, ou de cause différente) : une seule fois chacun."""
    a_signaler = []
    b = bloc.setdefault("blocages", {})
    for cle, code in erreurs.items():
        x = b.get(cle)
        if not x or x.get("resolu_le") or x.get("code") != code:
            b[cle] = x = {"code": code, "premier_le": quand, "essais": 0, "signale_le": quand}
            a_signaler.append(cle)
        x["dernier_le"], x["essais"] = quand, x["essais"] + 1
    for cle in resolus:
        if cle in b and not b[cle].get("resolu_le"):
            b[cle]["resolu_le"] = quand
    return a_signaler


# ------------------------------------------------------------------------------------------ Release
class Bloque(RuntimeError):
    """Erreur avec un code court, sans donnée privée."""


def assets(release: str) -> dict[str, dict]:
    depot = os.environ["GH_REPO"]
    r = subprocess.run(["gh", "api", f"repos/{depot}/releases/tags/{release}", "-q", ".id"], capture_output=True, text=True)
    if r.returncode != 0:
        raise Bloque("RELEASE_ILLISIBLE")
    out, page = {}, 1
    while True:
        p = subprocess.run(["gh", "api", f"repos/{depot}/releases/{r.stdout.strip()}/assets?per_page=100&page={page}"],
                           capture_output=True, text=True)
        if p.returncode != 0:
            raise Bloque("RELEASE_ILLISIBLE")
        lot = json.loads(p.stdout)
        out.update({a["name"]: a for a in lot})
        if len(lot) < 100:
            return out
        page += 1


def identique(asset: dict | None, sha256: str, taille: int) -> bool:
    return bool(asset) and asset.get("state") == "uploaded" and asset.get("size") == taille \
        and asset.get("digest") == f"sha256:{sha256}"


def envoyer(fichier: Path, release: str) -> None:
    # sans --clobber : un fichier existant n'est jamais écrasé
    r = subprocess.run(["gh", "release", "upload", release, str(fichier), "-R", os.environ["GH_REPO"]],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise Bloque("ENVOI_REFUSE")


def ranger_un(dep: Path, x: dict, lister=assets, envoi=envoyer) -> str:
    """Extrait, contrôle, envoie et vérifie UN fichier. Retourne son emplacement, ou lève Bloque."""
    f, rel, nom = x["fiche"], x["fiche"]["a_deposer"]["release"], x["fiche"]["a_deposer"]["nom"]
    with tempfile.TemporaryDirectory(prefix="transfert-") as tmp:
        local = Path(tmp) / nom
        with open(local, "wb") as s:
            r = subprocess.run(["git", "-C", str(dep), "cat-file", "blob", f"{x['ref']}:{x['chemin']}"], stdout=s,
                               stderr=subprocess.DEVNULL)
        if r.returncode != 0:
            raise Bloque("FICHIER_ILLISIBLE")
        if medias.empreinte(local) != f["sha256"]:
            raise Bloque("EMPREINTE_DIFFERENTE")
        taille, la = local.stat().st_size, lister(rel)
        if nom in la and not identique(la[nom], f["sha256"], taille):
            local = local.rename(local.with_name(f"{local.stem}-{f['sha256'][:8]}{local.suffix}"))   # autre fichier, même nom
        if not identique(la.get(local.name), f["sha256"], taille):
            envoi(local, rel)
            if not identique(lister(rel).get(local.name), f["sha256"], taille):
                raise Bloque("VERIFICATION_ECHOUEE")
        return f"release:{rel}/{local.name}"


# ------------------------------------------------------------------------------------------ passage complet
def _charger(dep: Path) -> tuple[dict, dict, dict]:
    d = dep / "data"
    return (medias.charger(d / "medias.json"), lire(d / "bibliotheque_2424.json", None) or {"version": 1, "campagnes": {}},
            lire(d / "blocages.json", None) or {"version": 1, "blocages": {}})


def ranger(dep: Path, commits: list[str] | None = None, lister=assets, envoi=envoyer, essais: int = 5) -> dict:
    """`dep` : copie réservée à ce passage (elle est recalée sur origin/main)."""
    for c in commits or []:
        if not RE_COMMIT.match(c):
            raise ValueError("commit invalide")
        _git(dep, "cat-file", "-e", f"{c}^{{commit}}")
    _git(dep, "fetch", "-q", "origin")
    _git(dep, "checkout", "-q", "-B", "main", "origin/main")
    reg, etat, _ = _charger(dep)
    faits, erreurs = [], {}
    for x in en_attente(dep, reg, etat, commits):
        f = x["fiche"]
        try:
            m = connue(reg, f)
            faits.append((f, m["emplacements"][0] if m else ranger_un(dep, x, lister, envoi)))
        except Bloque as e:
            erreurs[f"transfert:{f['sha256'][:16]}"] = str(e)
    for i in range(essais):                                   # sauvegarde : toujours rejouée sur le dernier main
        reg, etat, bloc = _charger(dep)
        stats = {"nouveau": 0, "doublon": 0}
        for f, ou in faits:
            stats[inscrire(reg, etat, f, ou)] += 1
        signaler = noter_blocages(bloc, erreurs, {f"transfert:{f['sha256'][:16]}" for f, _ in faits}, maintenant())
        if faits:
            medias.sauver(reg, dep / "data" / "medias.json")
            ecrire(dep / "data" / "bibliotheque_2424.json", etat)
        if signaler or faits:                                 # un blocage déjà connu ne crée pas de commit
            if bloc["blocages"]:
                ecrire(dep / "data" / "blocages.json", bloc)
            _git(dep, "add", "data/")
            if _git(dep, "status", "--porcelain", "--untracked-files=no").strip():
                _git(dep, "commit", "-q", "-m", f"Bibliothèque 2424 : {stats['nouveau']} fichier(s) rangé(s) et vérifié(s)")
                try:
                    _git(dep, "push", "-q", "origin", "HEAD:main")
                except RuntimeError:
                    if i == essais - 1:
                        raise
                    time.sleep(3 * (i + 1))
                    _git(dep, "fetch", "-q", "origin")
                    _git(dep, "reset", "-q", "--hard", "origin/main")
                    continue
        return {**stats, "bloques": len(erreurs), "a_signaler": len(signaler), "codes": sorted(set(erreurs.values()))}
    raise RuntimeError("sauvegarde impossible")


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("commande", choices=["lister", "ranger"])
    p.add_argument("--commits", default="")
    a = p.parse_args(argv)
    commits = [c for c in re.split(r"[,\s]+", a.commits) if c]
    if a.commande == "lister":
        reg, etat, _ = _charger(DONNEES)
        print("EN_ATTENTE", len(en_attente(DONNEES, reg, etat, commits)))
        return 0
    r = ranger(DONNEES, commits)
    print(f"RANGES {r['nouveau']} | doublons {r['doublon']} | bloqués {r['bloques']} {' '.join(r['codes'])}")
    return 1 if r["a_signaler"] else 0


if __name__ == "__main__":
    sys.exit(main())
