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


def cle_video(lien) -> str:
    """Le même lien existe avec et sans « www » : on compare le numéro de la vidéo."""
    m = re.search(r"/video/(\d+)", str(lien or ""))
    return m[1] if m else str(lien or "")


def derniers_releves(stats: dict) -> dict[str, dict]:
    res = {}
    for r in sorted(stats.get("releves", []), key=lambda r: r.get("le") or ""):
        if r.get("lien"):
            res[cle_video(r["lien"])] = r
    return res


def code_par_lien(publications: dict, decisions: dict) -> dict[str, str]:
    res = {cle_video(lien): p["code"] for lien, p in (publications.get("publications") or {}).items() if p.get("code")}
    for code, d in decisions.items():
        if d.get("lien_tiktok"):
            res.setdefault(cle_video(d["lien_tiktok"]), code)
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


PALIERS = {"24h": 24, "48h": 48, "7j": 168}


def a_l_age(releves: list[dict], publie: str | None) -> dict:
    """Chiffres à 24 h, 48 h et 7 jours après la publication : le relevé le plus proche de chaque âge
    (tolérance ±25 %). Absent quand aucun relevé n'a été fait à ce moment-là."""
    if not publie:
        return {}
    try:
        t0 = datetime.fromisoformat(publie)
    except ValueError:
        return {}
    out = {}
    for nom, h in PALIERS.items():
        meilleurs = []
        for r in releves:
            try:
                age = (datetime.fromisoformat(r["le"]) - t0).total_seconds() / 3600
            except (KeyError, ValueError, TypeError):
                continue
            if 0.75 * h <= age <= 1.25 * h:
                meilleurs.append((abs(age - h), r))
        if meilleurs:
            r = min(meilleurs, key=lambda x: x[0])[1]
            out[nom] = {k: r.get(k) or 0 for k in ("vues", "likes", "commentaires", "partages")}
    return out


def tranche_duree(d) -> str:
    if not d:
        return "?"
    lo = int(float(d) // 5 * 5)
    return f"{lo}-{lo + 5}"


def heure_paris(iso: str | None) -> str:
    if not iso:
        return "?"
    from zoneinfo import ZoneInfo
    try:
        return datetime.fromisoformat(iso).astimezone(ZoneInfo("Europe/Paris")).strftime("%H:%M")
    except ValueError:
        return "?"


def preferences(res: dict, minimum: int | None = None, seuil: float = 1.2) -> dict:
    """Ce qui marche le mieux, seulement quand c'est prouvé (assez de vidéos par groupe et nettement au-dessus de
    la moyenne) : horaires par compte, ambiances lifestyle, tranche de durée. Vide tant que les données manquent :
    la production garde alors ses réglages habituels (amélioration progressive)."""
    m = MIN_VIDEOS if minimum is None else minimum
    vids = res.get("videos") or {}
    moy = (sum(v["vues"] for v in vids.values()) / len(vids)) if vids else 0
    out = {}

    def bons(groupe):
        g = [(k, s) for k, s in (res.get(groupe) or {}).items() if k != "?" and s["videos"] >= m]
        return [k for k, s in sorted(g, key=lambda x: -x[1]["vues_moyennes"]) if moy and s["vues_moyennes"] >= seuil * moy]
    heures = {}
    for k in bons("par_compte_heure"):
        compte, h = k.split(" @ ", 1)
        heures.setdefault(compte, []).append(h)
    if heures:
        out["horaires_observes"] = heures      # information seulement : les horaires de publication restent ceux du propriétaire
    if (a := bons("par_ambiance")):
        out["ambiances"] = a
    if (d := bons("par_duree")):
        out["duree"] = d[0]
    return out


def calculer(clips: list[dict], decisions: dict, stats: dict, publications: dict, campagnes: dict,
             maintenant: str | None = None) -> dict:
    releves = derniers_releves(stats)
    codes = code_par_lien(publications, decisions)
    par_code = {c.get("id") or c.get("code"): c for c in clips}
    camp_par_code = {}
    for lien, p in (publications.get("publications") or {}).items():
        if p.get("campagne") and codes.get(cle_video(lien)):
            camp_par_code[codes[cle_video(lien)]] = p["campagne"]
    videos = {}
    tous = {}
    for r in stats.get("releves", []):
        if r.get("lien"):
            tous.setdefault(cle_video(r["lien"]), []).append(r)
    for lien, r in releves.items():
        code = codes.get(lien)
        if not code or code not in par_code:
            continue
        d = decisions.get(code) or {}
        videos[code] = {"lien": r["lien"], "vues": r.get("vues") or 0, "likes": r.get("likes") or 0,
                        "commentaires": r.get("commentaires") or 0, "partages": r.get("partages") or 0,
                        "releve_le": r.get("le"),
                        "ages": a_l_age(tous.get(lien, []), d.get("publie_le") or d.get("prevu_le"))}
    for code, d in decisions.items():                       # chiffres saisis à la main (rétention…)
        if isinstance(d.get("stats"), dict) and code in par_code:
            videos.setdefault(code, {"vues": 0, "likes": 0, "commentaires": 0, "partages": 0})
            videos[code].update({k: v for k, v in d["stats"].items() if v is not None})
    groupes = {"par_morceau": {}, "par_passage": {}, "par_style": {}, "par_visuels": {}, "par_compte": {},
               "par_heure": {}, "par_compte_heure": {}, "par_duree": {}, "par_mode": {}, "par_ambiance": {},
               "par_debut": {}, "par_campagne": {}}
    for code, v in videos.items():
        c = par_code[code]
        v["engagement"] = round((v["likes"] + 2 * v["commentaires"] + 3 * v["partages"]) / v["vues"], 4) if v["vues"] else 0.0
        cid = camp_par_code.get(code) or (decisions.get(code) or {}).get("campagne")
        v["revenu_estime"] = round(v["vues"] / 1000 * remuneration(campagnes.get(cid)), 2)
        m = f"{c.get('artiste')}/{norm(c.get('titre_son', ''))}"
        d = decisions.get(code) or {}
        h = heure_paris(d.get("publie_le") or d.get("prevu_le"))
        compte = d.get("chaine") or "?"
        for g, k in (("par_morceau", m), ("par_passage", f"{m} @ {passage(c)}"), ("par_style", style(c)),
                     ("par_visuels", c.get("visuels") or "?"), ("par_compte", compte), ("par_heure", h),
                     ("par_compte_heure", f"{compte} @ {h}"), ("par_duree", tranche_duree(c.get("duree"))),
                     ("par_mode", c.get("mode") or "?"), ("par_ambiance", c.get("tags") or "?"),
                     ("par_debut", f"{c.get('type') or '?'} / {c.get('visuels') or '?'}"),
                     ("par_campagne", (campagnes.get(cid) or {}).get("titre") or cid or "hors campagne")):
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
    res["preferences"] = preferences(res)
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
    for g, titre in (("par_morceau", "Morceaux"), ("par_compte", "Comptes"), ("par_heure", "Horaires"),
                     ("par_duree", "Durées"), ("par_mode", "Montages"), ("par_ambiance", "Ambiances"),
                     ("par_debut", "Débuts"), ("par_campagne", "Campagnes")):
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
