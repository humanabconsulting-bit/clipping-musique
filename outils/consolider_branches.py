"""Consolidation des branches `claude/*` du dépôt de DONNÉES (écrites par les tâches planifiées) dans `main`.

Fusion champ par champ, jamais aveugle, rien n'est écrasé :
- data/journal_2424.json : union des entrées (dédoublonnées), triées par heure ;
- data/assets_artifact.json : union des aperçus ; un code déjà sur main garde ses valeurs ;
- data/decisions.json : main fait foi (les décisions du propriétaire y sont rapatriées) ; on n'ajoute que
  les clés absentes, jamais une valeur différente (signalée en conflit) ;
- data/campagnes.json : par campagne, les champs LUS SUR LE SITE (budget, statut du site, brief, ressources…)
  viennent de la lecture la plus récente (`derniere_verification`) ; les champs du CHEF D'AGENCE
  (autorisation, score…) restent ceux de main ; l'historique est l'union ; un titre qui ressemble à un
  libellé de statut (« En attente de décision ») n'est jamais repris ; un statut ne recule jamais
  (REJOINTE/TERMINEE lus sur le site priment).
- data/bibliotheque_2424.json : dernière visite de chaque bibliothèque ; `telecharges` reste celui de main
  (complété par musique/transfert.py, seulement quand le fichier est réellement rangé) ;
- a-deposer/ et les fiches de bibliothèque de data/medias.json : laissés à musique/transfert.py (deposer.yml).
Tout autre fichier modifié sur une branche est signalé, pas fusionné.

Usage (lecture seule par défaut) :
  python3 outils/consolider_branches.py <dossier-donnees>            → rapport, rien n'est écrit
  python3 outils/consolider_branches.py <dossier-donnees> --ecrire   → écrit les fichiers consolidés
                                                                       dans la copie locale (ni commit ni push)
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

FICHIERS = ("data/journal_2424.json", "data/assets_artifact.json", "data/decisions.json", "data/campagnes.json",
            "data/agence.json", "data/bibliotheque_2424.json")
# fichiers de bibliothèque : rangés dans la Release puis inscrits sur main par musique/transfert.py
RE_BIBLIOTHEQUE = re.compile(r"^a-deposer/(entrees|banque-[a-z0-9-]+)/[a-z0-9][a-z0-9_-]*\.(mp4|mov|m4v|webm|mkv)$")
CHAMPS_SITE = ("titre", "artiste_ou_streamer", "type", "remuneration", "budget_total", "budget_restant",
               "pourcentage_utilise", "date_fin", "brief", "brief_complet", "mise_en_ligne", "seuil_par_video",
               "plafond_par_video", "plateformes", "ressources", "statut_site", "derniere_verification")
RANG = {"DECOUVERTE": 0, "A_EXAMINER": 1, "PARTICIPER": 2, "EN_ATTENTE": 2, "REJOINTE": 3, "TERMINEE": 4,
        "IGNOREE": 4}
TITRE_SUSPECT = re.compile(r"^(en attente|en cours|termin|rejoint|refus|valid)", re.I)


def git(dossier: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(dossier), *args], text=True)


def lire(dossier: Path, ref: str, f: str):
    try:
        return json.loads(git(dossier, "show", f"{ref}:{f}"))
    except subprocess.CalledProcessError:
        return None


def _cle(e: dict) -> str:
    return json.dumps(e, sort_keys=True, ensure_ascii=False)


def journal(base: dict, autres: list[dict]) -> dict:
    vus, tout = set(), []
    for j in [base, *autres]:
        for e in (j or {}).get("entrees", []):
            k = _cle(e)
            if k not in vus:
                vus.add(k)
                tout.append(e)
    tout.sort(key=lambda e: e.get("t", ""))
    return dict(base or {"version": 1}, entrees=tout)


def union_dict(base: dict, autres: list[dict], conflits: list, nom: str) -> dict:
    res = dict(base or {})
    for a in autres:
        for k, v in (a or {}).items():
            if k not in res:
                res[k] = v
            elif res[k] != v and nom == "decisions" and isinstance(res[k], dict) and isinstance(v, dict):
                # champ par champ : on AJOUTE ce qui manque sur main (notifie_le, décision rapatriée…), jamais
                # une valeur différente (main conservé, signalé)
                differents = [kk for kk, vv in v.items() if kk in res[k] and res[k][kk] != vv]
                res[k] = {**v, **res[k]}
                if differents:
                    conflits.append(f"decisions[{k}] {', '.join(differents)} différent(s) sur une branche : main conservé")
            elif res[k] != v and nom == "decisions":
                conflits.append(f"decisions[{k}] différente sur une branche : main conservé")
            elif res[k] != v and isinstance(res[k], dict) and isinstance(v, dict):
                for kk, vv in v.items():          # aperçus : on ajoute seulement les champs manquants
                    res[k].setdefault(kk, vv)
    return res


def _liste(c):
    return c["campagnes"] if isinstance(c.get("campagnes"), list) else list(c.get("campagnes", {}).values())


def campagnes(base: dict, autres: list[dict], conflits: list) -> dict:
    par_id = {x["id"]: dict(x) for x in _liste(base)}
    for a in autres:
        for x in _liste(a or {}):
            m = par_id.get(x["id"])
            if m is None:
                par_id[x["id"]] = dict(x)                     # campagne découverte seulement sur la branche
                continue
            plus_recent = (x.get("derniere_verification") or "") > (m.get("derniere_verification") or "")
            if plus_recent:
                for ch in CHAMPS_SITE:
                    if ch not in x:
                        continue
                    if ch == "statut_site" and x[ch] in (None, "", "inconnu"):
                        continue                              # lecture ratée : on garde l'état connu
                    if ch == "titre" and TITRE_SUSPECT.match(str(x[ch] or "")):
                        conflits.append(f"{m.get('titre')} : titre « {x[ch]} » ignoré (libellé de statut)")
                        continue
                    m[ch] = x[ch]
            if RANG.get(x.get("statut"), 0) > RANG.get(m.get("statut"), 0) and x.get("statut") in ("REJOINTE", "TERMINEE"):
                m["statut"] = x["statut"]
            h = m.get("historique") or []
            vus = {_cle(e) for e in h}
            h += [e for e in (x.get("historique") or []) if _cle(e) not in vus]
            m["historique"] = sorted(h, key=lambda e: str(e.get("t") or e.get("le") or e.get("date") or ""))
    ordre = [x["id"] for x in _liste(base)] + [i for i in par_id if i not in {x["id"] for x in _liste(base)}]
    if isinstance(base.get("campagnes"), dict):                # garder le format d'origine (dict par identifiant)
        return dict(base, campagnes={i: par_id[i] for i in ordre})
    return dict(base, campagnes=[par_id[i] for i in ordre])


def agence(base: dict, autres: list[dict]) -> dict:
    """État du chef d'agence : main fait foi ; on reporte seulement les demandes déjà NOTIFIÉES par les tâches
    planifiées (pour ne jamais renvoyer la même demande)."""
    res = dict(base or {"version": 1})
    notif = dict(res.get("demandes_notifiees") or {})
    for a in autres:
        for k, v in ((a or {}).get("demandes_notifiees") or {}).items():
            notif.setdefault(k, v)
    if notif:
        res["demandes_notifiees"] = notif
        res["demandes_en_attente"] = [d for d in res.get("demandes_en_attente") or []
                                      if notif.get(d.get("campagne")) != d.get("empreinte")]
    return res


def bibliotheque(base: dict | None, autres: list[dict]) -> dict:
    """Dernière visite de chaque bibliothèque. Jamais `telecharges` : un fichier resté sur une branche n'est pas rangé."""
    res = json.loads(json.dumps(base or {"version": 1, "campagnes": {}}))
    camps = res.setdefault("campagnes", {})
    for a in autres:
        for cid, x in ((a or {}).get("campagnes") or {}).items():
            m = camps.setdefault(cid, {})
            if (x.get("absente_le") or "") > (m.get("absente_le") or ""):
                m["absente_le"] = x["absente_le"]
            if (x.get("lu_le") or "") > (m.get("lu_le") or ""):
                m.update({k: v for k, v in x.items() if k not in ("telecharges", "absente_le")})
    return res


def medias_hors_bibliotheque(main: dict | None, branche: dict | None, depart: dict | None) -> bool:
    """La branche change-t-elle le registre autrement qu'en ajoutant des fiches de bibliothèque ?"""
    avant, b = (depart or {}).get("medias") or {}, (branche or {}).get("medias") or {}
    m = (main or {}).get("medias") or {}
    return any(b.get(k) != v and b.get(k) != m.get(k) for k, v in avant.items()) or \
        any(v.get("type") != "bibliotheque_2424" and v != m.get(k) for k, v in b.items() if k not in avant)


def consolider(dossier: Path, ecrire: bool = False, fetch: bool = True) -> dict:
    if fetch:
        git(dossier, "fetch", "-q", "--prune", "origin")
    branches = [b.strip() for b in git(dossier, "branch", "-r").splitlines()
                if b.strip().startswith("origin/claude/")]
    rapport = {"branches": {}, "autres_fichiers": [], "conflits": []}
    for b in branches:
        mb = git(dossier, "merge-base", "origin/main", b).strip()
        changes = git(dossier, "diff", "--name-only", mb, b).split()
        rapport["branches"][b] = changes
        for f in changes:
            if f in FICHIERS or RE_BIBLIOTHEQUE.match(f):
                continue
            if f == "data/medias.json" and not medias_hors_bibliotheque(*(lire(dossier, r, f) for r in ("origin/main", b, mb))):
                continue
            rapport["autres_fichiers"].append(f"{b}: {f}")
    base = {f: lire(dossier, "origin/main", f) for f in FICHIERS}
    br = {f: [lire(dossier, b, f) for b in branches if f in rapport["branches"][b]] for f in FICHIERS}
    res = {
        "data/journal_2424.json": journal(base["data/journal_2424.json"], br["data/journal_2424.json"]),
        "data/assets_artifact.json": union_dict(base["data/assets_artifact.json"], br["data/assets_artifact.json"],
                                                rapport["conflits"], "assets"),
        "data/decisions.json": union_dict(base["data/decisions.json"], br["data/decisions.json"],
                                          rapport["conflits"], "decisions"),
        "data/campagnes.json": campagnes(base["data/campagnes.json"], br["data/campagnes.json"], rapport["conflits"]),
        "data/agence.json": agence(base["data/agence.json"], br["data/agence.json"]),
        "data/bibliotheque_2424.json": bibliotheque(base["data/bibliotheque_2424.json"], br["data/bibliotheque_2424.json"]),
    }
    rapport["avant_apres"] = {
        "journal_entrees": [len(base["data/journal_2424.json"]["entrees"]), len(res["data/journal_2424.json"]["entrees"])],
        "apercus": [len(base["data/assets_artifact.json"]), len(res["data/assets_artifact.json"])],
        "decisions": [len(base["data/decisions.json"]), len(res["data/decisions.json"])],
        "campagnes": [len(_liste(base["data/campagnes.json"])), len(_liste(res["data/campagnes.json"]))],
    }
    rapport["campagnes_changees"] = []
    avant = {x["id"]: x for x in _liste(base["data/campagnes.json"])}
    for x in _liste(res["data/campagnes.json"]):
        a = avant.get(x["id"], {})
        ch = {k: [a.get(k), x.get(k)] for k in ("titre", "statut", "statut_site", "budget_restant", "brief_complet")
              if a.get(k) != x.get(k)}
        if ch:
            rapport["campagnes_changees"].append({"titre": x.get("titre"), **ch})
    if ecrire:
        git(dossier, "checkout", "-q", "origin/main", "--", *FICHIERS)
        for f, v in res.items():
            (dossier / f).write_text(json.dumps(v, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return rapport


if __name__ == "__main__":
    r = consolider(Path(sys.argv[1]), "--ecrire" in sys.argv, "--sans-fetch" not in sys.argv)
    print(json.dumps(r, ensure_ascii=False, indent=1))
