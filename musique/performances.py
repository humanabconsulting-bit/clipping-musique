"""Suivi des performances après publication (23/12) et ajustement de la production.

Sources (gratuites, lecture seule) :
  data/stats_2424.json         relevés « Mes vidéos » de 2424media : vues, likes, commentaires, partages par lien TikTok
  data/publications_2424.json  lien TikTok → code de notre vidéo (quand il est connu)
  data/decisions.json          lien_tiktok de chaque vidéo (récupéré par musique/suivi.py) ; `stats` saisies à la
                               main si besoin (ex. rétention vue dans l'appli TikTok : {"retention": 0.42})
  data/clips.json              ce que contient la vidéo : morceau, passage (début / fin), style (tags), visuels
  data/campagnes.json          rémunération (€ pour 1 000 vues) → revenus estimés
Le DERNIER relevé de chaque lien compte (les vues ne s'additionnent pas d'un relevé à l'autre).

Sortie data/performances.json :
  videos      par code : vues, likes, commentaires, partages, rétention, engagement, revenu estimé
  par_morceau / par_passage / par_style / par_visuels : nombre, vues moyennes, engagement moyen, revenus
  stats_titres {artiste: {titre normalisé: vues moyennes}} → lu par le chef d'agence (strategie.repartition :
               +1 variante pour un morceau fort, −1 pour un faible)
  conseils     par morceau : « augmenter », « autre passage », « autre montage », « garder »
  python -m musique.performances [--ecrire]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

DONNEES = Path(os.environ.get("DONNEES", "."))
MIN_VIDEOS = 2          # pas de conclusion sur un seul chiffre


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    t = re.split(r"[(\[]| feat\b| ft\b", t)[0]
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def derniers_releves(stats: dict) -> dict[str, dict]:
    res = {}
    for r in sorted(stats.get("releves", []), key=lambda r: r.get("le") or ""):
        if r.get("lien"):
            res[r["lien"]] = r
    return res


def code_par_lien(publications: dict, decisions: dict) -> dict[str, str]:
    res = {lien: p["code"] for lien, p in (publications.get("publications") or {}).items() if p.get("code")}
    for code, d in decisions.items():
        if d.get("lien_tiktok"):
            res.setdefault(d["lien_tiktok"], code)
    return res


def passage(c: dict) -> str:
    """Passage arrondi à 5 s : « 80-125 » (même passage = mêmes paroles, même si la coupe bouge d'1 s)."""
    if c.get("debut") is None or c.get("fin") is None:
        return "?"
    return f"{int(c['debut'] // 5 * 5)}-{int(-(-c['fin'] // 5) * 5)}"


def style(c: dict) -> str:
    return (c.get("tags") or c.get("options") or "standard").strip() or "standard"


def remuneration(c: dict | None) -> float:
    r = (c or {}).get("remuneration") or {}
    return (r.get("montant") or 0) / (r.get("pour_vues") or 1000) * 1000 if r.get("type") == "vues" else 0.0


def calculer(clips: list[dict], decisions: dict, stats: dict, publications: dict, campagnes: dict,
             maintenant: str | None = None) -> dict:
    releves = derniers_releves(stats)
    codes = code_par_lien(publications, decisions)
    par_code = {c.get("id") or c.get("code"): c for c in clips}
    camp_par_code = {}
    for lien, p in (publications.get("publications") or {}).items():
        if p.get("campagne") and codes.get(lien):
            camp_par_code[codes[lien]] = p["campagne"]
    videos = {}
    for lien, r in releves.items():
        code = codes.get(lien)
        if not code or code not in par_code:
            continue
        videos[code] = {"lien": lien, "vues": r.get("vues") or 0, "likes": r.get("likes") or 0,
                        "commentaires": r.get("commentaires") or 0, "partages": r.get("partages") or 0,
                        "releve_le": r.get("le")}
    for code, d in decisions.items():                       # chiffres saisis à la main (rétention…)
        if isinstance(d.get("stats"), dict) and code in par_code:
            videos.setdefault(code, {"vues": 0, "likes": 0, "commentaires": 0, "partages": 0})
            videos[code].update({k: v for k, v in d["stats"].items() if v is not None})
    groupes = {"par_morceau": {}, "par_passage": {}, "par_style": {}, "par_visuels": {}}
    for code, v in videos.items():
        c = par_code[code]
        v["engagement"] = round((v["likes"] + 2 * v["commentaires"] + 3 * v["partages"]) / v["vues"], 4) if v["vues"] else 0.0
        cid = camp_par_code.get(code) or (decisions.get(code) or {}).get("campagne")
        v["revenu_estime"] = round(v["vues"] / 1000 * remuneration(campagnes.get(cid)), 2)
        m = f"{c.get('artiste')}/{norm(c.get('titre_son', ''))}"
        for g, k in (("par_morceau", m), ("par_passage", f"{m} @ {passage(c)}"), ("par_style", style(c)),
                     ("par_visuels", c.get("visuels") or "?")):
            groupes[g].setdefault(k, []).append(v)
    res = {"version": 1, "calcule_le": maintenant or datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "videos": videos}
    for g, d in groupes.items():
        res[g] = {k: {"videos": len(vs), "vues_moyennes": round(sum(x["vues"] for x in vs) / len(vs)),
                      "engagement_moyen": round(sum(x["engagement"] for x in vs) / len(vs), 4),
                      "revenus": round(sum(x["revenu_estime"] for x in vs), 2),
                      **({"retention_moyenne": round(sum(x["retention"] for x in vs if x.get("retention") is not None)
                                                     / n, 3)} if (n := sum(1 for x in vs if x.get("retention") is not None)) else {})}
                  for k, vs in d.items()}
    res["stats_titres"] = {}
    for k, s in res["par_morceau"].items():
        a, t = k.split("/", 1)
        if s["videos"] >= MIN_VIDEOS:
            res["stats_titres"].setdefault(a, {})[t] = s["vues_moyennes"]
    res["conseils"] = conseils(res)
    return res


def conseils(res: dict) -> dict[str, str]:
    """Par morceau, comparé à la moyenne de l'artiste."""
    out = {}
    par_artiste = {}
    for k, s in res["par_morceau"].items():
        par_artiste.setdefault(k.split("/", 1)[0], []).append((k, s))
    for a, lst in par_artiste.items():
        fiables = [s for _, s in lst if s["videos"] >= MIN_VIDEOS]
        if not fiables:
            continue
        moy = sum(s["vues_moyennes"] for s in fiables) / len(fiables)
        for k, s in lst:
            if s["videos"] < MIN_VIDEOS:
                out[k] = "attendre (pas assez de vidéos publiées)"
            elif len(fiables) > 1 and s["vues_moyennes"] >= 1.5 * moy:
                out[k] = "augmenter : morceau fort, +1 variante par passage"
            elif len(fiables) > 1 and s["vues_moyennes"] <= 0.5 * moy:
                passages = {p: x for p, x in res["par_passage"].items() if p.startswith(k + " @")}
                out[k] = ("autre montage (le passage a déjà été varié)" if len(passages) > 1
                          else "autre passage : même morceau, autre moment fort")
            else:
                out[k] = "garder"
    return out


def resume(res: dict) -> str:
    l = [f"{len(res['videos'])} vidéo(s) avec des chiffres"]
    for g, titre in (("par_morceau", "Morceaux"), ("par_style", "Styles"), ("par_visuels", "Visuels")):
        top = sorted(res[g].items(), key=lambda x: -x[1]["vues_moyennes"])[:5]
        if top:
            l.append(titre + " : " + ", ".join(f"{k} {s['vues_moyennes']} vues ({s['videos']})" for k, s in top))
    l += [f"→ {k} : {v}" for k, v in res["conseils"].items()]
    return "\n".join(l)


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--ecrire", action="store_true")
    a = p.parse_args(argv)
    lire = lambda n, d: json.loads((DONNEES / "data" / n).read_text()) if (DONNEES / "data" / n).exists() else d  # noqa: E731
    res = calculer(lire("clips.json", []), lire("decisions.json", {}), lire("stats_2424.json", {}),
                   lire("publications_2424.json", {}), lire("campagnes.json", {}).get("campagnes", {}))
    print(resume(res))
    if a.ecrire:
        (DONNEES / "data" / "performances.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
