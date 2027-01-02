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
            "data/agence.json", "data/publications_2424.json", "data/bibliotheque_2424.json",
            "data/soumissions_2424.json", "data/revenus_2424.json", "data/stats_2424.json", "data/session_2424.json")
# 31/12 : réservations d'envoi 2424 (un petit fichier par vidéo) et réglage ON/OFF de Studio
DOSSIER_TENTATIVES = "data/tentatives_2424/"
STUDIO_SEUL = ("data/mode_soumission.json",)    # écrit seulement par Studio sur main : une branche ne l'écrase JAMAIS
# Décision du propriétaire (salle de projection) : ces champs vont ensemble et suivent `maj_page` (29/12)
GROUPE_PAGE = ("statut", "raison_tags", "raison_texte", "maj_page")
SUIVI = "data/consolidation.json"    # branches déjà consolidées (commit) + journal compact
FIGES = ("publie", "manuel", "remplace")        # une vidéo publiée / postée à la main / remplacée ne change plus
CHAMPS_SITE = ("titre", "artiste_ou_streamer", "type", "remuneration", "budget_total", "budget_restant",
               "pourcentage_utilise", "date_fin", "brief", "brief_complet", "mise_en_ligne", "seuil_par_video",
               "plafond_par_video", "plateformes", "ressources", "statut_site", "gains", "gains_lus_le", "derniere_verification")
RANG = {"DECOUVERTE": 0, "A_EXAMINER": 1, "PARTICIPER": 2, "EN_ATTENTE": 2, "REJOINTE": 3, "TERMINEE": 4,
        "IGNOREE": 4}
TITRE_SUSPECT = re.compile(r"^(en attente|en cours|termin|rejoint|refus|valid)", re.I)


def git(dossier: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(dossier), *args], text=True, stderr=subprocess.DEVNULL)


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


def _retires(base: dict) -> set:
    """Aperçus déjà retirés de la salle sur main (rangés dans `supprimes_<date>`) : jamais remis par une branche."""
    return {x for v in (base or {}).values() if isinstance(v, dict)
            for k, d in v.items() if k.startswith("supprimes_") and isinstance(d, dict) for x in d.values()}


def union_dict(base: dict, autres: list[dict], conflits: list, nom: str) -> dict:
    res = json.loads(json.dumps(base or {}))        # copie : main n'est jamais modifié en mémoire
    retires = _retires(base)
    for a in autres:
        for k, v in (a or {}).items():
            if k not in res:
                res[k] = v
            elif res[k] != v and nom == "decisions" and isinstance(res[k], dict) and isinstance(v, dict):
                # champ par champ : on AJOUTE ce qui manque sur main (notifie_le, décision rapatriée…), jamais
                # une valeur différente (main conservé, signalé)
                # 28/12 : une soumission confirmée sur 2424media ne redevient jamais « à soumettre »
                if v.get("soumission_2424") == "SOUMISE" and res[k].get("soumission_2424") == "A_SOUMETTRE":
                    res[k] = {**res[k], "soumission_2424": "SOUMISE"}
                differents = [kk for kk, vv in v.items() if kk in res[k] and res[k][kk] != vv]
                res[k] = {**v, **res[k]}
                if differents:
                    conflits.append(f"decisions[{k}] {', '.join(differents)} différent(s) sur une branche : main conservé")
            elif res[k] != v and nom == "decisions":
                conflits.append(f"decisions[{k}] différente sur une branche : main conservé")
            elif res[k] != v and isinstance(res[k], dict) and isinstance(v, dict):
                for kk, vv in v.items():          # aperçus : on ajoute seulement les champs manquants
                    if isinstance(vv, str) and (vv in retires or any(x.startswith("supprimes_") for x in res[k])):
                        continue                  # vidéo archivée : ses aperçus ne reviennent pas dans la salle
                    res[k].setdefault(kk, vv)
    return res


def decisions(base: dict, autres: list[dict], rapport: dict) -> dict:
    """Décisions (29/12) : main fait foi, SAUF pour ce qui ne peut qu'avancer :
    - décision de la salle plus récente (`maj_page` plus grand) → reprise, jamais sur une vidéo publiée, postée à la
      main, remplacée ou avec opposition ; un refus ne redevient JAMAIS « approuvé » ici (signalé comme sensible) ;
    - nouvelle version faite (`a_refaire.fait`) → reprise, jamais défaite ;
    - soumission 2424 confirmée → reprise ; lien TikTok vérifié plus récemment → repris ;
    - champ absent sur main → ajouté. Toute autre différence : main conservé (valeur ancienne d'une branche)."""
    res = {k: dict(v) if isinstance(v, dict) else v for k, v in (base or {}).items()}
    conflits, sensibles, repris = rapport["conflits"], rapport["sensibles"], rapport["repris"]
    for a in autres:
        for k, v in (a or {}).items():
            if k not in res:
                res[k] = dict(v) if isinstance(v, dict) else v
                repris.append(f"{k} : nouvelle fiche")
                continue
            m = res[k]
            if not (isinstance(m, dict) and isinstance(v, dict)):
                if m != v:
                    conflits.append(f"decisions[{k}] différente sur une branche : main conservé")
                continue
            for kk, vv in v.items():
                m.setdefault(kk, vv)
            if v.get("soumission_2424") == "SOUMISE" and m.get("soumission_2424") != "SOUMISE":
                m["soumission_2424"] = "SOUMISE"
                repris.append(f"{k} : soumission 2424 confirmée")
            ra, rb = m.get("a_refaire"), v.get("a_refaire")
            if isinstance(ra, dict) and isinstance(rb, dict) and rb.get("fait") and not ra.get("fait") \
                    and rb.get("demande_le") == ra.get("demande_le"):
                m["a_refaire"] = {**ra, **{x: rb[x] for x in ("fait", "nouvelle_version", "fait_le") if x in rb}}
                repris.append(f"{k} : nouvelle version faite ({rb.get('nouvelle_version')})")
            if v.get("lien_tiktok") and (v.get("lien_verifie_le") or "") > (m.get("lien_verifie_le") or ""):
                m["lien_tiktok"], m["lien_verifie_le"] = v["lien_tiktok"], v.get("lien_verifie_le")
                repris.append(f"{k} : lien TikTok vérifié plus récemment")
            if (v.get("maj_page") or "") > (m.get("maj_page") or ""):
                nouveau = v.get("statut")
                if m.get("statut") in FIGES or m.get("opposition"):
                    conflits.append(f"decisions[{k}] décision de la salle ignorée : vidéo {m.get('statut') or 'opposée'}")
                elif m.get("statut") == "rejete" and nouveau in ("approuve", "publie"):
                    # chronologie incertaine (refus d'une autre source vs validation de la salle) : seule CETTE
                    # vidéo est mise en attente de vérification, le reste continue
                    m["verification_requise"] = f"refusée sur main, approuvée dans la salle le {v.get('maj_page')}"
                    sensibles.append(f"{k} : refus / validation contradictoires — vidéo en attente de vérification")
                elif m.get("statut") != nouveau or any(m.get(x) != v.get(x) for x in GROUPE_PAGE):
                    for x in GROUPE_PAGE:
                        if x in v:
                            m[x] = v[x]
                    repris.append(f"{k} : décision de la salle {nouveau}")
    return res


def bibliotheque(base: dict, autres: list[dict]) -> dict:
    """Bibliothèques 2424 (29/12) : par campagne, champs ajoutés s'ils manquent ; une date plus récente
    (…_le / …_a) est reprise ; tout le reste : main."""
    res = json.loads(json.dumps(base or {"campagnes": {}}))
    camp = res.setdefault("campagnes", {})
    for a in autres:
        for cid, x in ((a or {}).get("campagnes") or {}).items():
            m = camp.setdefault(cid, {})
            for kk, vv in (x or {}).items():
                if kk not in m:
                    m[kk] = vv
                elif kk.endswith(("_le", "_a")) and isinstance(vv, str) and vv > str(m[kk] or ""):
                    m[kk] = vv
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
            rel = {_cle(r): r for r in [*(m.get("budget_releves") or []), *(x.get("budget_releves") or [])]}
            if rel:
                m["budget_releves"] = sorted(rel.values(), key=lambda r: str(r.get("le")))[-60:]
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
    faites = list(res.get("commandes_appliquees") or [])       # une commande du Studio n'est jamais rejouée
    for a in autres:
        faites += [c for c in (a or {}).get("commandes_appliquees") or [] if c not in faites]
        for k, v in ((a or {}).get("demandes_notifiees") or {}).items():
            notif.setdefault(k, v)
    vus = [x["arrets"] for x in (res, *[a or {} for a in autres]) if isinstance(x.get("arrets"), dict) and x["arrets"].get("le")]
    if vus:                                                   # preuve des arrêts vus (02/01) : celle du passage le plus récent
        res["arrets"] = max(vus, key=lambda x: str(x["le"]))
    if faites:
        res["commandes_appliquees"] = sorted(set(faites))[-2000:]
    if notif:
        res["demandes_notifiees"] = notif
        res["demandes_en_attente"] = [d for d in res.get("demandes_en_attente") or []
                                      if notif.get(d.get("campagne")) != d.get("empreinte")]
    return res


def _numero(lien) -> str:
    m = re.search(r"/video/(\d+)", str(lien or ""))
    return m[1] if m else str(lien or "")


def stats(base: dict | None, autres: list[dict]) -> dict | None:
    """Relevés de vues (31/12) : union, un seul relevé par vidéo et par instant, jamais une valeur effacée."""
    if base is None and not autres:
        return None
    res = dict(base or {"version": 1, "maj": None})
    par = {}
    for d in [base, *autres]:
        for r in (d or {}).get("releves") or []:
            par.setdefault((_numero(r.get("lien")), str(r.get("le"))), r)
    res["releves"] = sorted(par.values(), key=lambda r: (str(r.get("le")), _numero(r.get("lien"))))
    res["maj"] = max([x for x in [(d or {}).get("maj") for d in [base, *autres]] if x], default=None)
    return res


def publications(base: dict, autres: list[dict]) -> dict:
    """Vidéos soumises sur 2424media : union par lien (28/12), main conservé pour un lien déjà connu, sauf une
    soumission CONFIRMÉE sur la branche alors que main attendait encore la vérification."""
    res = json.loads(json.dumps(base or {"version": 1, "maj": None}))
    pubs = res.get("publications") or {}
    cles = {_numero(lien): lien for lien in pubs}              # même vidéo avec ou sans « www » : une seule fiche
    lectures = res.get("lectures") or {}
    for a in autres:
        for lien, v in ((a or {}).get("publications") or {}).items():
            lien = cles.setdefault(_numero(lien), lien)
            m = pubs.get(lien)
            if not isinstance(m, dict) or not isinstance(v, dict):
                pubs.setdefault(lien, v)
                continue
            hist = {_cle(e): e for e in [*(m.get("historique") or []), *(v.get("historique") or [])]}
            recente = str(v.get("derniere_verification") or "") > str(m.get("derniere_verification") or "")
            if v.get("statut") == "SOUMISE" and m.get("statut") == "A_VERIFIER":
                m.update({k: x for k, x in v.items() if x is not None})
            elif recente and v.get("statut") == m.get("statut"):
                for k in ("statut_site", "soumise_le", "derniere_verification"):
                    if v.get(k):
                        m[k] = v[k]
                m.pop("absente_site_le", None)
                if v.get("absente_site_le"):
                    m["absente_site_le"] = v["absente_site_le"]
            for k, x in v.items():
                if m.get(k) is None and k != "absente_site_le":
                    m[k] = x
            if hist:
                m["historique"] = sorted(hist.values(), key=lambda e: str(e.get("le") or e.get("t") or ""))
        for cid, x in ((a or {}).get("lectures") or {}).items():
            quand = lambda y: max(str(y.get("le") or ""), str(y.get("erreur_le") or ""))  # noqa: E731
            if quand(x) > quand(lectures.get(cid) or {}):
                lectures[cid] = x
    if lectures:
        res["lectures"] = lectures
    res["publications"] = pubs
    res["maj"] = max([x for x in [res.get("maj"), *[(a or {}).get("maj") for a in autres]] if x], default=None)
    return res


def soumissions(base: dict, autres: list[dict]) -> dict:
    """File des soumissions (31/12) : main fait foi pour la demande ; on reporte les commandes déjà appliquées (jamais
    rejouées) et les résultats des envois de la MÊME demande (un succès l'emporte toujours)."""
    res = json.loads(json.dumps(base or {}))
    tent = {_cle(r): r for d in [base, *autres] for r in (d or {}).get("tentatives") or []}
    for a in autres:
        a = json.loads(json.dumps(a or {}))
        if not res:
            res = a
            continue
        vues = set(res.get("commandes_vues") or []) | set(a.get("commandes_vues") or [])
        if vues:
            res["commandes_vues"] = sorted(vues)[-500:]
        m, b = res.get("demande") or {}, a.get("demande") or {}
        if not m or m.get("id") != b.get("id"):
            continue
        par_lien = {r["lien"]: r for r in m.get("resultats") or []}
        for r in b.get("resultats") or []:
            if not (par_lien.get(r["lien"]) or {}).get("ok"):
                par_lien[r["lien"]] = r
        m["resultats"] = list(par_lien.values())
        m["decide_le"] = max([x for x in (m.get("decide_le"), b.get("decide_le")) if x], default=None)
        if m["resultats"]:
            faits = {r["lien"] for r in m["resultats"] if r.get("ok")}
            m["statut"] = "SOUMISE" if all(x["lien"] in faits for x in m.get("items") or []) else "SOUMISE_PARTIEL"
        elif m.get("statut") == "EN_ATTENTE" and b.get("statut") in ("REFUSEE", "REPORTEE"):
            m["statut"] = b["statut"]
    if tent:                                                   # historique des tentatives : union
        res["tentatives"] = sorted(tent.values(), key=lambda r: str(r.get("le")))[-1000:]
    return res


def revenus(base: dict | None, autres: list[dict]) -> dict | None:
    """Gains lus sur 2424media (31/12) : par campagne, la lecture la plus récente ; relevés = union sans doublon."""
    res = json.loads(json.dumps(base or {}))
    for a in autres:
        for cid, x in ((a or {}).get("campagnes") or {}).items():
            m = res.setdefault("campagnes", {}).get(cid) or {}
            if str(x.get("lu_le") or "") > str(m.get("lu_le") or ""):
                res["campagnes"][cid] = x
        vus = {_cle(r) for r in res.get("releves") or []}
        res["releves"] = sorted((res.get("releves") or []) + [r for r in (a or {}).get("releves") or [] if _cle(r) not in vus],
                                key=lambda r: str(r.get("le")))
        if str((a or {}).get("maj") or "") > str(res.get("maj") or ""):
            res.update(maj=a["maj"], erreurs=a.get("erreurs") or [], version=a.get("version", 1))
    return res or None


def tentatives(dossier: Path, branches: dict, conflits: list) -> dict:
    """Réservations présentes sur une branche mais pas sur main → à créer. Une réservation de main n'est jamais modifiée,
    sauf « ANNULEE » → plus récente."""
    res = {}
    for b, changes in branches.items():
        for f in changes:
            if not f.startswith(DOSSIER_TENTATIVES):
                continue
            v, m = lire(dossier, b, f), res.get(f) or lire(dossier, "origin/main", f)
            if v and (m is None or (m.get("statut") == "ANNULEE" and str(v.get("le")) > str(m.get("le")))):
                res[f] = v
            elif v and m != v:
                conflits.append(f"{f} : réservation de main conservée")
    return res


def consolider(dossier: Path, ecrire: bool = False, fetch: bool = True) -> dict:
    if fetch:
        git(dossier, "fetch", "-q", "--prune", "origin")
    toutes = [b.strip() for b in git(dossier, "branch", "-r").splitlines()
              if b.strip().startswith("origin/claude/")]
    # 29/12 : une branche déjà consolidée (même commit) n'est pas relue — le résultat est déjà dans main
    suivi = lire(dossier, "origin/main", SUIVI) or {"branches_traitees": {}, "journal": []}
    shas = {b: git(dossier, "rev-parse", b).strip() for b in toutes}
    branches = [b for b in toutes if suivi["branches_traitees"].get(b) != shas[b]]
    rapport = {"branches": {}, "autres_fichiers": [], "conflits": [], "sensibles": [], "repris": [],
               "deja_traitees": len(toutes) - len(branches)}
    for b in branches:
        mb = git(dossier, "merge-base", "origin/main", b).strip()
        changes = git(dossier, "diff", "--name-only", mb, b).split()
        rapport["branches"][b] = changes
        rapport["autres_fichiers"] += [f"{b}: {f}" for f in changes
                                       if f not in FICHIERS and f not in STUDIO_SEUL and not f.startswith(DOSSIER_TENTATIVES)]
        rapport["conflits"] += [f"{f} modifié sur une branche : réglage de Studio (main) conservé" for f in changes if f in STUDIO_SEUL]
    base = {f: lire(dossier, "origin/main", f) for f in FICHIERS}
    br = {f: [lire(dossier, b, f) for b in branches if f in rapport["branches"][b]] for f in FICHIERS}
    res = {
        "data/journal_2424.json": journal(base["data/journal_2424.json"], br["data/journal_2424.json"]),
        "data/assets_artifact.json": union_dict(base["data/assets_artifact.json"], br["data/assets_artifact.json"],
                                                rapport["conflits"], "assets"),
        "data/decisions.json": decisions(base["data/decisions.json"], br["data/decisions.json"], rapport),
        "data/campagnes.json": campagnes(base["data/campagnes.json"], br["data/campagnes.json"], rapport["conflits"]),
        "data/agence.json": agence(base["data/agence.json"], br["data/agence.json"]),
        "data/publications_2424.json": publications(base["data/publications_2424.json"], br["data/publications_2424.json"]),
        "data/bibliotheque_2424.json": bibliotheque(base["data/bibliotheque_2424.json"], br["data/bibliotheque_2424.json"]),
        "data/soumissions_2424.json": soumissions(base["data/soumissions_2424.json"], br["data/soumissions_2424.json"]),
        "data/revenus_2424.json": revenus(base["data/revenus_2424.json"], br["data/revenus_2424.json"]),
        "data/stats_2424.json": stats(base["data/stats_2424.json"], br["data/stats_2424.json"]),
        "data/session_2424.json": max((x for x in [base["data/session_2424.json"], *br["data/session_2424.json"]] if x),
                                      key=lambda x: str(x.get("le")), default=None),
    }
    reservations = tentatives(dossier, rapport["branches"], rapport["conflits"])
    rapport["repris"] = sorted(set(rapport["repris"]))
    rapport["conflits"] = sorted(set(rapport["conflits"]))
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
        presents = [f for f in FICHIERS if base.get(f) is not None]
        if presents:
            git(dossier, "checkout", "-q", "origin/main", "--", *presents)
        for f, v in res.items():
            if v is None or (base.get(f) is None and not br.get(f)):
                continue   # fichier absent de main et des branches : rien à créer
            (dossier / f).write_text(json.dumps(v, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        for f, v in reservations.items():
            (dossier / f).parent.mkdir(parents=True, exist_ok=True)
            (dossier / f).write_text(json.dumps(v, ensure_ascii=False) + "\n", encoding="utf-8")
        try:          # rapprochement TikTok / registre / gains : corrige le certain, liste le reste (aucun envoi)
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
            from musique import suivi2424
            r2 = suivi2424.passer(dossier)
            rapport["rapprochement"] = {k: len(v) for k, v in r2.items()}
        except Exception as e:  # noqa: BLE001 — le suivi n'empêche jamais la consolidation
            rapport["rapprochement"] = {"erreur": type(e).__name__}
        if branches:
            from datetime import datetime, timezone
            suivi["branches_traitees"].update({b: shas[b] for b in branches})
            suivi["journal"] = (suivi.get("journal") or [])[-49:] + [{
                "le": datetime.now(timezone.utc).isoformat(timespec="seconds"), "branches": len(branches),
                "repris": len(rapport["repris"]), "suspendues": len(rapport["sensibles"])}]
            (dossier / SUIVI).write_text(json.dumps(suivi, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return rapport


if __name__ == "__main__":
    r = consolider(Path(sys.argv[1]), "--ecrire" in sys.argv, "--sans-fetch" not in sys.argv)
    print(json.dumps(r, ensure_ascii=False, indent=1))
