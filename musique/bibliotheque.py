"""Bibliothèque des ressources (chantier 3.1) — LECTURE SEULE : ce module ne sait PAS supprimer.

Il complète le registre existant (data/medias.json) sans le doubler : chaque fiche du registre reçoit, au calcul, sa
classe (permanente / éphémère), sa date d'expiration, ses dépendances, son utilisation et ses protections.
Les CHOIX du propriétaire (écrits par Studio) sont dans data/bibliotheque.json :
{"revision": 1, "permanents": {"MD00029": {"le": …, "artistes": ["artiste-a", "artiste-b"]}}, "proteges": {"MD00030": {…}},
 "prolongations": {"MD00031": "2027-02-01"}, "passages": {"MD00040": [{"debut": 12.0, "fin": 31.5, "note": "…"}]},
 "quotas": {"artiste-a": 5}}
Dans le doute (campagne suspendue, date ou copie inconnue), une ressource est GARDÉE.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone

from .commun import DATA, lire, reglages, simplifier
from .conservation import PERMANENTS, _d, references

JOURS_EPHEMERE, PREAVIS_H, QUOTA = 5, 24, (3, 5)
EPHEMERES = ("clip_officiel", "rushs", "backstage", "audio", "master_audio", "teaser", "exclusif", "bibliotheque_2424",
             "interview", "tiktok")
DOSSIERS_PERMANENTS = ("permanent", "lifestyle", "football", "series", "références", "references")
FINIES = ("TERMINEE",)


def _fichier(emplacement: str) -> tuple[str, str]:
    """('banque-x', 'x.mov') pour 'release:banque-x/x.mov'."""
    tag, _, nom = str(emplacement).removeprefix("release:").partition("/")
    return tag, nom


def _simple(nom) -> str:
    """« Nom-X », « nom-x » et « nomx » désignent le même artiste : une seule clé (celle des réglages)."""
    return simplifier(nom)


def protege(m: dict, choix: dict) -> bool:
    """Protection posée par le propriétaire, par IDENTIFIANT (« MD00030 », « banque-x/x.mov ») ou par NOM de fichier
    (avec ou sans extension, sans tenir compte des majuscules) ; une entrée peut aussi porter {"nom": …}.
    Vaut pour toute ressource, même ABSENTE de nos Releases (fiche du registre sans fichier, copie restée sur Drive)."""
    lot = (choix or {}).get("proteges") or {}
    if m.get("id") in lot:
        return True
    return any(protege_nom(n, choix) for n in (m.get("nom_fichier"), *(_fichier(e)[1] for e in m.get("emplacements") or [])) if n)


def protege_nom(nom: str, choix: dict) -> bool:
    """Un fichier (Release, Drive, Mac) porte-t-il un nom protégé ? À appeler avant TOUTE liste de nettoyage."""
    lot = (choix or {}).get("proteges") or {}
    sans = lambda t: str(t or "").casefold().rsplit("/", 1)[-1]                       # noqa: E731
    tige = lambda t: sans(t).rsplit(".", 1)[0] if "." in sans(t) else sans(t)          # noqa: E731
    voulus = {tige(k) for k in lot} | {tige(v.get("nom")) for v in lot.values() if isinstance(v, dict) and v.get("nom")}
    return bool(nom) and tige(nom) in voulus - {""}


def _tige(nom) -> str:
    n = str(nom or "").casefold().rsplit("/", 1)[-1]
    return n.rsplit(".", 1)[0] if "." in n else n


def fin_campagne(c: dict):
    """Fin OFFICIELLE : le jour où le site l'a déclarée terminée, sinon sa date de fin passée. Inconnue = None."""
    if not isinstance(c, dict) or c.get("statut") not in FINIES:
        return None                      # en cours, suspendue, inaccessible, inconnue : jamais « terminée » par déduction
    vus = [_d(h.get("le")) for h in c.get("historique") or [] if isinstance(h, dict) and h.get("vers") in FINIES]
    vus = [t for t in vus if t]
    return max(vus) if vus else _d(c.get("date_fin"))


def classe(m: dict, choix: dict) -> tuple[str, str]:
    mid = m.get("id")
    if mid in (choix.get("permanents") or {}):
        return "permanente", "choisie par le propriétaire"
    lieux = [_fichier(e)[0] for e in m.get("emplacements") or []]
    if any(t.startswith(PERMANENTS) for t in lieux) and not m.get("campagnes"):
        return "permanente", "bibliothèque permanente (banque d'artiste, lifestyle, football, séries, références, musiques)"
    if any(str(o).casefold().split("/")[0].removeprefix("drive:") in DOSSIERS_PERMANENTS for o in m.get("origines") or []):
        return "permanente", "déposée dans un dossier permanent de Google Drive"
    if m.get("type") in EPHEMERES and m.get("campagnes"):
        return "ephemere", "ressource de campagne"
    return "a_classer", "ni choisie, ni liée à une campagne : gardée en attendant ta décision"


def utilisation(m: dict, clips: list[dict]) -> dict:
    noms = {_fichier(e)[1].casefold() for e in m.get("emplacements") or []} | {str(m.get("nom_fichier") or "").casefold()}
    videos, passages, dernier = [], [], ""
    for c in clips:
        plans = [p for p in c.get("plans") or [] if str(p.get("nom") or "").casefold() in noms]
        if plans:
            videos.append(c["code"])
            passages += [(round(float(p.get("debut_source", p.get("depart")) or 0), 2),
                          round(float(p.get("debut_source", p.get("depart")) or 0) + float(p.get("duree") or 0), 2)) for p in plans]
            dernier = max(dernier, str(c.get("traite_le") or ""))
    fusion = []
    for a, b in sorted(passages):
        if fusion and a <= fusion[-1][1] + 0.05:
            fusion[-1][1] = max(fusion[-1][1], b)
        else:
            fusion.append([a, b])
    return {"videos": sorted(set(videos)), "nombre": len(set(videos)), "passages": fusion, "derniere": dernier or None}


def dependances(m: dict, usage: dict, x: dict) -> list[str]:
    """Tout ce qui interdit de toucher au fichier. Liste vide = plus rien n'en dépend."""
    out, choix = [], x["choix"]
    if protege(m, choix):
        out.append("protégée à la main")
    for cid in m.get("campagnes") or []:
        c = x["campagnes"].get(cid)
        if fin_campagne(c) is None:
            out.append(f"campagne {(c or {}).get('titre') or cid} : pas officiellement terminée")
    codes = {c["code"]: c for c in x["clips"]}
    for code in usage["videos"]:
        c = codes[code]
        d = x["decisions"].get(c.get("id")) or {}
        if code in x["refs"]:
            out.append(f"{code} : référence protégée ou remontage en attente")
        elif any((t := _d(i.get("prevu"))) and t > x["now"] for i in (d.get("buffer") or {}).values() if isinstance(i, dict)):
            out.append(f"{code} : publication programmée")
        elif d.get("statut") in ("approuve", "valide", "validee") and not d.get("lien_tiktok"):
            out.append(f"{code} : validée, pas encore publiée")
        elif d.get("lien_tiktok") and not d.get("soumise_le") and d.get("soumission_2424") not in ("SOUMISE", "DEJA_SOUMISE"):
            out.append(f"{code} : publiée, soumission pas encore confirmée")
        elif (d.get("statut") == "publie" or d.get("buffer") or d.get("publie_le")) and not d.get("lien_tiktok"):
            # « publie » est posé dès l'ENVOI à Buffer : sans lien TikTok, la publication n'est pas prouvée
            out.append(f"{code} : envoyée à Buffer, publication pas encore confirmée sur TikTok")
    if any(v.get("campagne") in (m.get("campagnes") or []) for v in (x.get("en_cours") or {}).values() if isinstance(v, dict)):
        out.append("montage en cours pour cette campagne")
    return out


def fiche(m: dict, x: dict) -> dict:
    """La fiche complète demandée (identifiant, artistes, type, origine, taille, empreinte, lieux, campagnes, vidéos
    dépendantes, utilisation, passages, dernière utilisation, expiration, protection)."""
    choix, now = x["choix"], x["now"]
    usage = utilisation(m, x["clips"])
    sorte, pourquoi = classe(m, choix)
    lieux = []
    for e in m.get("emplacements") or []:
        tag, nom = _fichier(e)
        a = next((y for y in x["ou"].get(nom, []) if y["tag"] == tag), None)
        lieux.append({"lieu": e, "present": bool(a), "octets": (a or {}).get("taille"), "reference": e in (m.get("references") or []),
                      "empreinte_ok": bool(a) and str(a.get("digest") or "").removeprefix("sha256:") == m.get("sha256") if a and a.get("digest") else None})
    fins = [fin_campagne(x["campagnes"].get(c)) for c in m.get("campagnes") or []]
    expire = None
    if sorte == "ephemere" and fins and all(fins):
        expire = max(fins) + timedelta(days=JOURS_EPHEMERE)
        plus = _d((choix.get("prolongations") or {}).get(m.get("id")))
        expire = max(expire, plus) if plus else expire
    bloque = dependances(m, usage, x) if sorte == "ephemere" else (["protégée à la main"] if protege(m, choix) else [])
    gardes = (choix.get("passages") or {}).get(m.get("id")) or []
    if gardes and not all(p.get("fichier") for p in gardes):
        bloque.append("passages à conserver pas encore extraits")
    if sorte == "ephemere" and (not lieux or not all(l["present"] and l["empreinte_ok"] for l in lieux)):
        etat = "a_verifier"                      # fichier absent ou empreinte non prouvée : on ne propose rien
    elif sorte != "ephemere" or all(l["reference"] for l in lieux):
        etat = "gardee"                          # permanente, ou sans copie propre (rattachée à un fichier conservé ailleurs)
    elif bloque or expire is None:
        etat = "retenue"
    else:
        etat = "supprimable" if expire <= now else "a_venir"
    artistes = sorted({x["cles"].get(_simple(m.get("artiste")), m.get("artiste")),
                       *((choix.get("permanents") or {}).get(m.get("id")) or {}).get("artistes", [])} - {None, ""})
    return {"id": m.get("id"), "artistes": artistes, "type": m.get("type"), "titre": m.get("titre"), "nom": m.get("nom_fichier"),
            "origines": m.get("origines") or [], "autorisation": m.get("autorisation"), "resolution": m.get("resolution"),
            "duree": m.get("duree"), "octets": max((l["octets"] or 0 for l in lieux), default=0), "sha256": m.get("sha256"),
            "emplacements": lieux, "campagnes": m.get("campagnes") or [], "videos": usage["videos"], "utilisations": usage["nombre"],
            "passages_utilises": usage["passages"], "derniere_utilisation": usage["derniere"], "passages_gardes": gardes,
            "classe": sorte, "pourquoi": pourquoi, "expire_le": expire.isoformat() if expire else None,
            "prevenir_le": (expire - timedelta(hours=PREAVIS_H)).isoformat() if expire else None,
            "protection_manuelle": protege(m, choix), "retenue_par": bloque, "etat": etat}


def contexte(now, medias, clips, decisions, campagnes, cfg, assets, choix=None, en_cours=None) -> dict:
    ou = {}
    for a in assets:
        ou.setdefault(a["nom"], []).append(a)
    return {"now": now, "clips": [c for c in clips if c.get("code")], "decisions": decisions, "campagnes": campagnes,
            "refs": references(clips, decisions, cfg), "ou": ou, "choix": choix or {}, "en_cours": en_cours or {},
            "cles": {_simple(k): a["cle"] for a in (cfg.get("artistes") or []) if isinstance(a, dict) and a.get("cle")
                     for k in (a["cle"], a.get("nom"))}}


def hors_registre(medias: dict, x: dict, banque: dict | None = None) -> list[dict]:
    """Fichiers des bibliothèques permanentes (banques d'artistes, lifestyle, football, séries, musiques) que le registre
    des campagnes ne connaît pas : ils entrent dans la même vue, sans second registre (identifiant = leur emplacement)."""
    connus = {_fichier(e) for m in (medias.get("medias") or {}).values() if isinstance(m, dict) for e in m.get("emplacements") or []}
    out = []
    for nom, lot in x["ou"].items():
        for a in lot:
            if not a["tag"].startswith(PERMANENTS) or (a["tag"], nom) in connus:
                continue
            info = ((banque or {}).get(a["tag"]) or {}).get(nom) or {}
            cle = info.get("artiste") or (a["tag"].split("-", 1)[1] if a["tag"].startswith("banque-") and a["tag"] != "banque-generale" else "")
            sorte = info.get("type") or a["tag"].split("-", 1)[-1]
            out.append({"id": f"{a['tag']}/{nom}", "artiste": cle, "type": sorte, "titre": "", "nom_fichier": nom,
                        "origines": ["banque"], "autorisation": "banque du propriétaire", "sha256": str(a.get("digest") or "").removeprefix("sha256:"),
                        "resolution": f"{min(info['largeur'], info['hauteur'])}p" if info.get("largeur") and info.get("hauteur") else None,
                        "duree": info.get("duree"), "emplacements": [f"release:{a['tag']}/{nom}"], "campagnes": []})
    return out


def inventaire(medias: dict, x: dict, banque: dict | None = None) -> dict:
    fiches = [fiche(m, x) for m in [*(medias.get("medias") or {}).values(), *hors_registre(medias, x, banque)] if isinstance(m, dict)]
    par = {}
    for f in fiches:
        for a in f["artistes"] or ["?"]:
            q = (x["choix"].get("quotas") or {}).get(a)
            k = par.setdefault(a, {"permanentes": 0, "ephemeres": 0, "a_classer": 0, "octets": 0,
                                   "objectif": [q, q] if type(q) is int else list(QUOTA)})
            k[{"permanente": "permanentes", "ephemere": "ephemeres"}.get(f["classe"], "a_classer")] += 1
            k["octets"] += f["octets"]
    t = lambda e: sum(f["octets"] for f in fiches if f["etat"] == e)
    # doublons : même contenu rangé à plusieurs endroits (empreinte identique)
    vus, doubles = {}, []
    for noms in x["ou"].values():
        for a in noms:
            if a.get("digest"):
                vus.setdefault(a["digest"], []).append(a)
    doubles = [{"fichiers": [f"{a['tag']}/{a['nom']}" for a in v], "octets": v[0]["taille"] * (len(v) - 1)} for v in vus.values() if len(v) > 1]
    connus = {str(f["id"]).casefold() for f in fiches} | {n for f in fiches for n in (_tige(f["nom"]), *(_tige(_fichier(l["lieu"])[1]) for l in f["emplacements"]))}
    orphelines = sorted(k for k in (x["choix"].get("proteges") or {}) if str(k).casefold() not in connus and _tige(k) not in connus)
    return {"maj": x["now"].isoformat(), "simulation": True, "ressources": fiches, "artistes": par, "doublons": doubles,
            "protections_sans_fichier": orphelines,      # nom protégé introuvable dans le registre et les Releases : à vérifier
            "octets": {"supprimable": t("supprimable"), "a_venir": t("a_venir"), "retenue": t("retenue"), "gardee": t("gardee"),
                       "a_verifier": t("a_verifier"), "doublons": sum(d["octets"] for d in doubles)},
            "prochaines": sorted(({"id": f["id"], "nom": f["nom"], "expire_le": f["expire_le"], "prevenir_le": f["prevenir_le"],
                                   "octets": f["octets"]} for f in fiches if f["etat"] in ("a_venir", "supprimable")),
                                 key=lambda f: f["expire_le"])}


def suggestions(fiches: list[dict], artiste: str, n: int = 5) -> list[dict]:
    """Ressources à te PROPOSER comme permanentes (tu choisis) : les plus utilisées, en bonne qualité, encore présentes."""
    lot = [f for f in fiches if artiste in f["artistes"] and f["classe"] == "ephemere" and f["etat"] != "a_verifier"
           and str(f.get("resolution") or "").rstrip("p").isdigit() and int(str(f["resolution"]).rstrip("p")) >= 1080]
    return sorted(lot, key=lambda f: (-f["utilisations"], f["octets"]))[:n]


def main(argv=None) -> int:
    from .conservation import lister_assets
    p = argparse.ArgumentParser(description="Simulation de la bibliothèque (aucune suppression, rien d'écrit)")
    p.add_argument("--campagne", default="")
    p.add_argument("--ecrire", action="store_true", help="écrit la vue privée data/bibliotheque_vue.json (lue par Studio)")
    a = p.parse_args(argv)
    now = datetime.now(timezone.utc)
    x = contexte(now, lire(DATA / "medias.json", {}), lire(DATA / "clips.json", []), lire(DATA / "decisions.json", {}),
                 (lire(DATA / "campagnes.json", {}) or {}).get("campagnes") or {}, reglages(), lister_assets(),
                 lire(DATA / "bibliotheque.json", {}), (lire(DATA / "agence.json", {}) or {}).get("en_cours"))
    r = inventaire(lire(DATA / "medias.json", {}), x, lire(DATA / "banque.json", {}))
    if a.ecrire:
        from .commun import ecrire
        ecrire(DATA / "bibliotheque_vue.json", r)
    if a.campagne:
        r["ressources"] = [f for f in r["ressources"] if a.campagne in f["campagnes"]]
    print("BIBLIOTHEQUE", json.dumps({k: len([f for f in r["ressources"] if f["etat"] == k]) for k in
                                      ("gardee", "retenue", "a_venir", "supprimable", "a_verifier")}))   # compteurs seulement
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
