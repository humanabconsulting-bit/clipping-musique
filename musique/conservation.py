"""Conservation et nettoyage (chantier 3, étape G) — LECTURE SEULE : ce module ne sait PAS supprimer.

`inventaire` mesure, `proposer` prépare la liste hebdomadaire affichée dans Studio, `recontroler` rejoue toutes les
protections au moment d'une confirmation. La suppression réelle n'existe pas : elle demandera une décision à part.
Dans le doute (date, vues, lien ou copie inconnus), un fichier est GARDÉ.

Seuils modifiables dans Studio : data/conservation.json
{"revision": 3, "seuil_vues": 50000, "proteges": {"M0105": {…}}, "gardes": {"M0012": {…}}, "capacites": {"drive": …}}
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone

from .commun import DATA, ecrire, lire, reglages
from .stockage import doublons_candidats, taille_lisible

# Ressources de campagne : la règle (fin CONFIRMÉE de la dernière campagne + 5 jours, préavis 24 h) est dans
# bibliotheque.py et nulle part ailleurs ; l'ancien délai de 30 jours a disparu (tests/test_fiabilite_stockage.py).
JOURS_PUBLIEE, JOURS_REFUSEE, JOURS_STATS = 14, 7, 3
SEUIL_VUES = 50_000
SOUMIS = {"SOUMISE", "DEJA_SOUMISE"}
SEUILS = ((95, "critique", "Suspendre les productions secondaires"), (85, "nettoyage", "Nettoyage recommandé"),
          (70, "anticipation", "Prévoir un nettoyage"), (0, "normal", ""))
# Toujours gardés : bases réutilisables, musiques, références. Jamais proposés, quelle que soit leur taille.
PERMANENTS = ("banque", "sons", "polices", "references", "football", "series")
CAPACITES = {"drive": 15 * 1024 ** 3}            # donnée par le propriétaire ; GitHub n'annonce pas de total


def _d(s):
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _jours(s, now):
    t = _d(s)
    return (now - t).total_seconds() / 86400 if t else None


def _numero(lien) -> str:
    return str(lien or "").split("?")[0].rstrip("/").split("/")[-1]


def vues_connues(d: dict, stats: dict) -> tuple[int | None, str | None]:
    """(vues, date du relevé), tous liens de la vidéo confondus : le compte le plus vu décide."""
    liens = {_numero(x) for x in (d.get("lien_tiktok"), *(p.get("lien") for p in (d.get("publications") or {}).values()
                                  if isinstance(p, dict))) if x}
    r = [x for x in stats.get("releves") or [] if _numero(x.get("lien")) in liens and isinstance(x.get("vues"), (int, float))]
    if not r:
        return None, None
    return int(max(x["vues"] for x in r)), max(str(x.get("le") or "") for x in r)


def publication_effective(d: dict) -> str | None:
    """Début des 14 jours de conservation du master. `publie_le` est posé dès l'ENVOI à Buffer (heure du créneau) : il
    ne prouve pas la mise en ligne. On compte donc depuis la dernière preuve : le plus tardif entre ce créneau, la
    première vérification du lien TikTok et chaque publication supplémentaire (autre compte). Sans lien vérifié : None
    (rien ne commence à courir ; la vidéo est de toute façon gardée « publication pas confirmée »)."""
    if not d.get("lien_tiktok") or not d.get("lien_verifie_le"):
        return None
    dates = [_d(d.get("publie_le")), _d(d.get("lien_verifie_le"))]
    for p in (d.get("publications") or {}).values():
        if isinstance(p, dict):
            dates += [_d(p.get("publie_le")), _d(p.get("verifie_le"))]
    dates = [t for t in dates if t]
    return max(dates).isoformat() if _d(d.get("publie_le")) and dates else None


def references(clips, decisions, cfg) -> set[str]:
    """Vidéos encore utiles à une autre : modèles artistiques, version en cours de correction, dernier master validé."""
    out = set()
    v = cfg.get("references_protegees") or []
    out |= {str(x) for x in (v if isinstance(v, list) else v.keys())}
    codes = {c.get("id"): c.get("code") for c in clips}
    for c in clips:
        if c.get("reference") or c.get("protegee"):
            out.add(c["code"])
    for k, d in decisions.items():
        a = d.get("a_refaire")
        if isinstance(a, dict) and not a.get("fait") and not a.get("abandonne_le"):
            out.add(codes.get(k))                       # un remontage a besoin de cette version
    return out - {None}


def juger(c: dict, d: dict, *, now, etat: dict, campagnes: dict, pubs: dict, stats: dict, refs: set, copies: int | None,
          utilisees: set) -> tuple[str | None, list[str]]:
    """(catégorie proposable ou None, raisons de la garder). Toutes les protections, dans un seul endroit."""
    code, garde = c["code"], []
    if code in (etat.get("proteges") or {}):
        garde.append("protégée définitivement")
    if code in (etat.get("gardes") or {}):
        garde.append("conservée à ta demande")
    if code in refs:
        garde.append("référence ou version encore nécessaire")
    if code in utilisees:
        garde.append("programmée ou en cours d'utilisation")
    if copies is None:
        garde.append("fichier non localisé")
    vues, le = vues_connues(d, stats)
    if vues is not None and vues >= int(etat.get("seuil_vues") or SEUIL_VUES):
        garde.append(f"{vues} vues")
    publiee = bool(d.get("publie_le") or d.get("lien_tiktok") or d.get("statut") == "publie" or d.get("buffer"))
    if publiee:
        cat = "publiee"
        lien = d.get("lien_tiktok")
        if not lien or not (d.get("lien_verifie_le") or d.get("lien_controle_le")):
            garde.append("publication pas confirmée par un lien TikTok")
        if (_jours(publication_effective(d), now) or 0) < JOURS_PUBLIEE:
            garde.append(f"publiée depuis moins de {JOURS_PUBLIEE} jours")
        ctrl = _jours(d.get("lien_controle_le") or d.get("lien_verifie_le"), now)
        if ctrl is None or ctrl > JOURS_STATS or d.get("lien_absent"):
            garde.append("lien TikTok pas revérifié récemment")
        if vues is None or (_jours(le, now) or 99) > JOURS_STATS:
            garde.append("statistiques absentes ou anciennes")
        camp = campagnes.get(d.get("campagne") or "") or {}
        p = next((x for k, x in pubs.items() if _numero(k) == _numero(lien)), {}) if lien else {}
        if d.get("campagne"):
            if d.get("soumission_2424") not in SOUMIS and not d.get("dossier_clos"):
                garde.append("soumission 2424 pas confirmée")
            if str(p.get("statut_site") or "").lower() in ("suivie", "en_attente", "litige", "a_verifier") \
                    and camp.get("statut") != "TERMINEE" or p.get("statut") == "A_VERIFIER":
                garde.append("rémunération ou vérification en cours")
        if d.get("litige") or d.get("envoi_a_verifier"):
            garde.append("litige ou envoi à vérifier")
    elif d.get("statut") in ("rejete", "refuse"):
        cat = "refusee"
        if (_jours(d.get("maj"), now) or 0) < JOURS_REFUSEE:
            garde.append(f"refusée depuis moins de {JOURS_REFUSEE} jours, ou date inconnue")
    elif c.get("remplacee_par") or d.get("remplacee_par") or c.get("essai"):
        cat = "essai_remplace"
        if (_jours(c.get("remplacee_le") or d.get("maj") or c.get("traite_le"), now) or 0) < JOURS_REFUSEE:
            garde.append(f"remplacée depuis moins de {JOURS_REFUSEE} jours, ou date inconnue")
    else:
        return None, garde or ["à examiner, validée ou en attente"]
    return cat, garde


def contexte(now, clips, decisions, campagnes, pubs, stats, etat, cfg, assets, choix=None, en_cours=None) -> dict:
    """`choix` = data/bibliotheque.json (permanents, protégés, prolongations), `en_cours` = montages lancés."""
    ou = {}
    for a in assets:
        ou.setdefault(a["nom"], []).append(a)
    return {"now": now, "etat": etat or {}, "campagnes": campagnes, "pubs": pubs, "stats": stats, "ou": ou,
            "cfg": cfg or {}, "choix": choix or {}, "en_cours": en_cours or {},
            "refs": references(clips, decisions, cfg), "clips": {c["code"]: c for c in clips if c.get("code")}, "decisions": decisions,
            "utilisees": {c["code"] for c in clips if c.get("code") and any(
                (t := _d(i.get("prevu"))) and t > now for i in ((decisions.get(c.get("id")) or {}).get("buffer") or {}).values()
                if isinstance(i, dict))}}


def juger_code(code: str, x: dict) -> tuple[str | None, list[str], list[dict]]:
    c = x["clips"].get(code)
    if not c:
        return None, ["vidéo inconnue"], []
    v = c.get("video") or {}
    f = [a for a in x["ou"].get(v.get("nom"), []) if a["tag"] == v.get("tag")]
    h = f[0].get("digest") if f else None
    copies = len([a for l in x["ou"].values() for a in l if h and a.get("digest") == h]) or len(f) if f else None
    cat, garde = juger(c, x["decisions"].get(c.get("id")) or {}, now=x["now"], etat=x["etat"], campagnes=x["campagnes"],
                       pubs=x["pubs"], stats=x["stats"], refs=x["refs"], copies=copies, utilisees=x["utilisees"])
    return cat, garde, [{**a, "derniere_copie": copies == 1} for a in f]


def ressources_finies(medias: dict, campagnes: dict, x: dict, etats=("supprimable",)) -> list[dict]:
    """Ressources ÉPHÉMÈRES proposables : dernière campagne OFFICIELLEMENT terminée depuis 5 jours, plus rien n'en dépend,
    fichier présent et empreinte prouvée. Une seule règle, celle de bibliotheque.py (classe, fin de campagne, protections,
    prolongations) : une campagne en cours, suspendue, inaccessible ou inconnue n'est jamais « terminée ».
    Jamais proposés : une ressource permanente, protégée, à vérifier, ou un fichier seulement RATTACHÉ (référence vers le
    fichier d'une autre fiche ou d'une banque). `etats=("a_venir",)` donne la liste du préavis."""
    from . import bibliotheque_ressources as b                     # import tardif : bibliotheque importe ce module
    bx = b.contexte(x["now"], medias, list(x["clips"].values()), x["decisions"], campagnes, x.get("cfg") or {},
                    [a for lot in x["ou"].values() for a in lot], x.get("choix") or {}, x.get("en_cours") or {})
    out = []
    for m in (medias.get("medias") or {}).values():
        f = b.fiche(m, bx) if isinstance(m, dict) else None
        if not f or f["etat"] not in etats:
            continue
        for l in f["emplacements"]:
            tag, nom = b._fichier(l["lieu"])
            if not l["reference"] and not b.protege_nom(nom, bx["choix"]):
                out.append({"id": f["id"], "nom": nom, "tag": tag, "octets": l["octets"] or 0, "campagne": (f["campagnes"] or [None])[-1],
                            "expire_le": f["expire_le"], "prevenir_le": f["prevenir_le"]})
    return out


def occupation(octets: int, capacite: int | None, par_jour: float | None = None, now=None) -> dict:
    """Pourcentage SEULEMENT si la capacité est connue ; sinon la croissance suffit."""
    if not capacite:
        return {"octets": octets, "capacite": None, "niveau": "inconnu", "conseil": "Capacité totale non communiquée"}
    pc = octets / capacite * 100
    niveau, conseil = next((n, t) for s, n, t in SEUILS if pc >= s)
    r = {"octets": octets, "capacite": capacite, "pourcent": round(pc, 1), "niveau": niveau, "conseil": conseil}
    if par_jour and par_jour > 0 and now:
        r["saturation_le"] = (now + timedelta(days=min(3650, max(0, (capacite - octets) / par_jour)))).date().isoformat()
    return r


def croissance(assets: list[dict], now: datetime, jours: int = 14) -> float:
    """Octets ajoutés par jour, d'après les dates réelles des fichiers."""
    d = now - timedelta(days=jours)
    return sum(a["taille"] for a in assets if (t := _d(a.get("cree"))) and t >= d) / jours


def proposer(x: dict, assets: list[dict], medias: dict) -> dict:
    """Liste hebdomadaire : catégories, fichiers, octets récupérables, dernières copies. Rien n'est supprimé."""
    cats, proteges = {k: [] for k in ("publiee", "essai_remplace", "refusee", "ressource_campagne")}, {}
    for code in sorted(x["clips"]):
        cat, garde, f = juger_code(code, x)
        if cat and not garde:
            cats[cat] += [{"code": code, "nom": a["nom"], "tag": a["tag"], "octets": a["taille"], "derniere_copie": a["derniere_copie"]} for a in f]
        elif cat:
            for g in garde:
                proteges[g if not g.endswith(" vues") else "vues au-dessus du seuil"] = proteges.get(g if not g.endswith(" vues") else "vues au-dessus du seuil", 0) + 1
    cats["ressource_campagne"] = [{**r, "code": None, "derniere_copie": True} for r in ressources_finies(medias, x["campagnes"], x)]
    a_venir = ressources_finies(medias, x["campagnes"], x, etats=("a_venir",))       # préavis : jamais dans la liste à valider
    par_jour = croissance(assets, x["now"])
    total, cap = sum(a["taille"] for a in assets), {**CAPACITES, **(x["etat"].get("capacites") or {})}
    drive = x["etat"].get("drive_octets")                 # quota du compte personnel : illisible par le robot Google
    return {"version": 1, "maj": x["now"].isoformat(timespec="seconds"), "simulation": True,
            "seuil_vues": int(x["etat"].get("seuil_vues") or SEUIL_VUES),
            "categories": {k: {"n": len(v), "octets": sum(a["octets"] for a in v), "fichiers": v[:300]} for k, v in cats.items()},
            "gardees_parce_que": dict(sorted(proteges.items(), key=lambda y: -y[1])),
            "ressources_a_venir": {"n": len(a_venir), "octets": sum(r["octets"] for r in a_venir), "fichiers": a_venir[:300]},
            "github": {**occupation(total, cap.get("github")), "fichiers": len(assets), "par_jour": round(par_jour),
                       "par_tag": {t: {"n": sum(1 for a in assets if a["tag"] == t), "octets": sum(a["taille"] for a in assets if a["tag"] == t)}
                                   for t in sorted({a["tag"] for a in assets})}},
            "drive": occupation(drive, cap["drive"], None, x["now"]) if isinstance(drive, (int, float))
            else {"octets": None, "capacite": cap["drive"], "niveau": "inconnu", "conseil": "Espace utilisé à relever dans Google"},
            "doublons": [{"n": y["n"], "octets": y["recuperable"], "fichiers": [f"{f['tag']}/{f['nom']}" for f in y["fichiers"]]}
                         for y in doublons_candidats(assets) if y["certitude"] == "confirmé"][:60]}


def recontroler(commande: dict, x: dict, deja: set[str]) -> dict:
    """Au moment d'une confirmation : ancien ordre, ordre rejoué ou protection apparue depuis → refusé.
    `commande` = {id, le, liste_du, codes, par, derniere_copie_ok}. Renvoie ce qui SERAIT permis ; n'efface rien."""
    j = _jours(commande.get("le"), x["now"])
    if commande.get("id") in deja:
        return {"refus": "ordre déjà traité", "permis": [], "bloques": {}}
    if commande.get("par") != "proprietaire" or j is None or j < 0 or j > 1:
        return {"refus": "confirmation absente ou de plus de 24 h", "permis": [], "bloques": {}}
    if (_jours(commande.get("liste_du"), x["now"]) or 99) > 7:
        return {"refus": "liste de plus de 7 jours : à refaire", "permis": [], "bloques": {}}
    permis, bloques = [], {}
    for code in dict.fromkeys(commande.get("codes") or []):
        cat, garde, f = juger_code(code, x)
        if not cat or garde or not f:
            bloques[code] = garde or ["aucun fichier à cet endroit"]
        elif f[0]["derniere_copie"] and commande.get("derniere_copie_ok") is not True:
            bloques[code] = ["dernière copie : confirmation spéciale nécessaire"]
        else:
            permis.append(code)
    return {"refus": None, "permis": permis, "bloques": bloques, "supprimees": []}


def fiche_permanente(c: dict, d: dict, stats: dict) -> dict:
    """Ce qui reste TOUJOURS, même sans master (G7) : identité, liens, chiffres, recette du montage, empreintes."""
    vues, le = vues_connues(d, stats)
    return {"code": c["code"], "artiste": c.get("artiste"), "son": c.get("titre_son"), "passage": [c.get("debut"), c.get("fin")],
            "compte": d.get("chaine") or c.get("compte_cible"), "lien_tiktok": d.get("lien_tiktok"), "publie_le": d.get("publie_le"),
            "campagne": d.get("campagne"), "soumission": d.get("soumission_2424"), "soumise_le": d.get("soumise_le"),
            "vues": vues, "vues_le": le, "identite": c.get("identite"), "plans": c.get("plans"), "paroles_cle": c.get("paroles_cle"),
            "source": c.get("source"), "sha256": (c.get("sauvegarde") or {}).get("sha256"), "master": "supprimé"}


def lister_assets() -> list[dict]:
    import os
    import subprocess
    r = subprocess.run(["gh", "api", "--paginate", f"repos/{os.environ['GH_REPO']}/releases?per_page=100", "--jq",
                        ".[]|.tag_name as $t|.assets[]|{tag:$t,nom:.name,taille:.size,digest:.digest,cree:.created_at}"],
                       capture_output=True, text=True, check=True, timeout=180)
    return [json.loads(x) for x in r.stdout.splitlines() if x]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Lecture seule : aucun fichier n'est supprimé")
    p.add_argument("--assets", default="", help="liste déjà relevée (json)")
    p.add_argument("--sauver", default="", help="fichier privé ; sinon des nombres seulement")
    a = p.parse_args(argv)
    now = datetime.now(timezone.utc)
    assets = json.loads(open(a.assets, encoding="utf-8").read()) if a.assets else lister_assets()
    f = lambda n, v: lire(DATA / f"{n}.json", v) or v                               # noqa: E731
    camp, medias = f("campagnes", {}).get("campagnes") or {}, f("medias", {})
    x = contexte(now, f("clips", []), f("decisions", {}), camp, f("publications_2424", {}).get("publications") or {},
                 f("stats_2424", {}), f("conservation", {}), reglages(), assets, f("bibliotheque", {}),
                 f("agence", {}).get("en_cours"))
    r = proposer(x, assets, medias)
    if a.sauver == "releves":
        from . import releves
        releves.modifier("stockage.json", lambda _: r, "Relevé : stockage")
        court = {"maj": r["maj"], "github": {k: r["github"].get(k) for k in ("octets", "niveau", "pourcent", "fichiers", "par_jour")},
                 "drive": r["drive"], "proposes": {k: {"n": v["n"], "octets": v["octets"]} for k, v in r["categories"].items()}}
        releves.modifier("etat.json", lambda d: {**d, "stockage": court}, "Relevé : stockage")
    elif a.sauver:
        from pathlib import Path
        ecrire(Path(a.sauver), r)
    print(f"Stockage : {len(assets)} fichiers, {taille_lisible(r['github']['octets'])} ; proposés : "
          + ", ".join(f"{k} {v['n']}" for k, v in r["categories"].items()) + " ; aucune suppression")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
