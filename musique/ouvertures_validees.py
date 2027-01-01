"""BIBLIOTHÈQUE DES OUVERTURES VALIDÉES (01/01/2027, décision du propriétaire) : par artiste, les passages de ses vidéos
sources que le propriétaire a LUI-MÊME vus en première image et validés — et ceux qu'il a corrigés (« ce n'est pas
l'artiste », « l'artiste n'est pas au début »), qui ne sont plus jamais repris.

Fichier privé et durable : data/ouvertures_validees.json (dépôt de données, jamais le dépôt public).
  {"version": 1, "artistes": {<clé>: {"passages": [{"source", "debut", "fin", "etat": "valide" | "exclu", "code", "le",
                                                    "motif", "empreinte", "historique": [...]}]}}}
Règles :
  - seule une décision PERSONNELLE du propriétaire y entre (jamais une validation automatique ni « par exception ») ;
  - une entrée n'est JAMAIS retirée : elle reste quand la vidéo d'origine est supprimée, remplacée ou publiée ;
  - une correction passe avant une validation du même passage ; chaque changement est gardé dans `historique` ;
  - le MOMENT est confirmé, pas tout le fichier. Confirmer l'identité ne dispense pas de la règle « première image
    différente de toutes les autres vidéos » : c'est `ouverture.choisir` (empreintes) qui la fait respecter.
Le visage n'est jamais « reconnu » : c'est le propriétaire qui dit de qui il s'agit.
"""
from __future__ import annotations

import re
import unicodedata

from .commun import DATA, ecrire, lire

FICHIER = DATA / "ouvertures_validees.json"
VERSION = 1
MARGE = 2.0               # s : autour d'un passage validé, c'est encore le même plan (même tolérance qu'au montage)
MEME_IMAGE = (2.0, 5.0)   # s avant / après une ouverture déjà utilisée : même scène = même miniature (comme au montage)
DUREE_PLAN = 0.8          # s : premier plan le plus court observé (calé sur le rythme) — le décompte reste un maximum
AUTOMATIQUES = ("exception", "auto")
# corrections du propriétaire, dans ses mots (texte libre de la salle / de Studio), sans accents ni majuscules
CORRECTIONS = (r"(pas|plus|aucun\w*) (\w+ ){0,3}l ?artiste", r"n ?est pas (\w+ ){0,2}(lui|l ?artiste|le bon|la bonne personne)",
               r"(mauvais\w*|autre|pas la bonne) personne", r"(doit|dois|devrait|faut) (\w+ ){0,6}commenc\w* (\w+ ){0,8}artiste",
               r"artiste (\w+ ){0,4}(pas|absent\w*) (\w+ ){0,3}(au )?debut", r"(premiere image|ouverture|debut) (\w+ ){0,6}(sans|pas) (\w+ ){0,3}artiste",
               r"on ne voit pas (\w+ ){0,2}artiste", r"ce n ?est pas (\w+ ){0,2}(lui|l ?artiste)")


def _plat(t) -> str:
    n = unicodedata.normalize("NFKD", str(t or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", "".join(ch for ch in n if not unicodedata.combining(ch))).strip()


def vide() -> dict:
    return {"version": VERSION, "artistes": {}}


def lire_biblio(chemin=None) -> dict:
    """Fichier absent ou abîmé = bibliothèque vide (jamais une erreur : le montage continue, sans passage confirmé)."""
    x = lire(chemin or FICHIER, {})
    if not isinstance(x, dict) or not isinstance(x.get("artistes"), dict):
        return vide()
    x.setdefault("version", VERSION)
    return x


def personnelle(d: dict) -> bool:
    """Le propriétaire a-t-il LUI-MÊME validé la vidéo (donc sa première image) ? Jamais « auto » ni « exception »."""
    d = d or {}
    return bool(d.get("ouverture_ok")) or d.get("statut") in ("approuve", "valide", "publie") and d.get("approuve_par") not in AUTOMATIQUES


def correction(d: dict) -> str:
    """Motif d'une correction du propriétaire sur la PREMIÈRE IMAGE ("" = aucune). Champ explicite `ouverture_refusee`
    (Studio), sinon ses raisons et son explication quand il a refusé ou demandé de refaire la vidéo."""
    d = d or {}
    if d.get("ouverture_refusee"):
        return str(d["ouverture_refusee"] if isinstance(d["ouverture_refusee"], str) else "première image refusée")[:160]
    refaire = d.get("a_refaire") if isinstance(d.get("a_refaire"), dict) else {}
    refusee = d.get("statut") in ("rejete", "refuse", "opposition") or bool(d.get("opposition"))
    textes = []
    if refusee:
        for k in ("raison_tags", "raisons", "raison_texte", "raison", "commentaire", "explication"):
            textes += d[k] if isinstance(d.get(k), list) else [d.get(k)]
    if refusee or refaire and refaire.get("par") not in AUTOMATIQUES:      # jamais une correction demandée par le moteur
        textes.append(refaire.get("consignes"))
    for t in textes:
        if t and any(re.search(m, _plat(t)) for m in CORRECTIONS):
            return str(t)[:160]
    return ""


def passage(c: dict) -> tuple[str, float, float] | None:
    """(fichier source, début, fin) de la première image d'une vidéo ; None si la fiche ne le dit pas sûrement
    (pas d'ouverture choisie, ou miniature remplacée après coup : les mesures ne décrivent plus la 1re image)."""
    o = c.get("ouverture") or {}
    p = (c.get("plans") or [{}])[0] or {}
    source = str(o.get("source") or "").split("#")[0]
    if not source or c.get("ouverture_corrigee") or p.get("nom") and str(p["nom"]).split("#")[0] != source:
        return None
    t = float(p.get("debut_source") if p.get("debut_source") is not None else p.get("depart") or 0)
    return source, round(t, 2), round(t + float(p.get("duree") or 1.5), 2)


def mettre_a_jour(biblio: dict, clips: list[dict], decisions: dict, maintenant: str) -> list[str]:
    """Reporte dans `biblio` les validations personnelles et les corrections trouvées dans les décisions. Modifie `biblio`,
    rend le journal des changements ([] = rien de neuf). Rien n'est jamais retiré."""
    journal = []
    for c in clips or []:
        d = (decisions or {}).get(c.get("id")) or {}
        motif = correction(d)
        etat = "exclu" if motif else "valide" if personnelle(d) else ""
        x = passage(c)
        if not etat or not x or not c.get("artiste"):
            continue
        source, a, b = x
        lot = biblio.setdefault("artistes", {}).setdefault(c["artiste"], {}).setdefault("passages", [])
        e = next((e for e in lot if e.get("code") == c.get("code") and e.get("source") == source), None)
        le = d.get("maj") or d.get("approuve_le") or maintenant
        if e is None:
            lot.append({"source": source, "debut": a, "fin": b, "etat": etat, "code": c.get("code"), "le": le, "note_le": maintenant,
                        "motif": motif, "empreinte": (c.get("empreinte") or {}).get("debut"),
                        "visage": (c.get("ouverture") or {}).get("visage"), "seul": (c.get("ouverture") or {}).get("seul")})
            journal.append(f"{c.get('code')} : passage {etat}")
        elif e.get("etat") != etat and (etat == "exclu" or d.get("ouverture_ok")):
            # une correction passe avant ; un passage corrigé ne redevient valide que par une confirmation EXPLICITE de l'ouverture
            e.setdefault("historique", []).append({"etat": e.get("etat"), "le": e.get("le"), "motif": e.get("motif", "")})
            e.update(etat=etat, le=le, note_le=maintenant, motif=motif)
            journal.append(f"{c.get('code')} : passage {etat} (corrigé)")
    return journal


def synchroniser(maintenant: str | None = None, chemin=None) -> list[str]:
    """Met le fichier à jour depuis data/clips.json et data/decisions.json. N'écrit que s'il y a du neuf."""
    from datetime import datetime, timezone
    biblio = lire_biblio(chemin)
    journal = mettre_a_jour(biblio, lire(DATA / "clips.json", []) or [], lire(DATA / "decisions.json", {}) or {},
                            maintenant or datetime.now(timezone.utc).isoformat(timespec="seconds"))
    if journal:
        ecrire(chemin or FICHIER, biblio)
    return journal


def _passages(biblio: dict, cle: str, etat: str) -> dict[str, list[tuple[float, float]]]:
    out: dict[str, list] = {}
    for e in (((biblio or {}).get("artistes") or {}).get(cle) or {}).get("passages") or []:
        if e.get("etat") == etat and e.get("source"):
            out.setdefault(e["source"], []).append((float(e.get("debut") or 0), float(e.get("fin") or 0)))
    return out


def exclus(biblio: dict, cle: str) -> dict[str, list[tuple[float, float]]]:
    """{fichier: [(début, fin)]} refusés par le propriétaire, élargis à la scène (même image quelques secondes autour)."""
    return {s: [(a - MARGE, b + MARGE) for a, b in v] for s, v in _passages(biblio, cle, "exclu").items()}


def confirmes(biblio: dict, cle: str) -> dict[str, list[tuple[float, float]]]:
    """{fichier: [(début, fin)]} validés par le propriétaire et jamais corrigés depuis (une correction passe avant)."""
    non = exclus(biblio, cle)
    return {s: w for s, v in _passages(biblio, cle, "valide").items()
            if (w := [(a, b) for a, b in v if not any(a < y and x < b for x, y in non.get(s, []))])}


def etat_passage(biblio: dict, cle: str, source: str, t: float) -> str:
    """« exclu », « valide » ou "" pour l'instant `t` du fichier `source`."""
    source = str(source or "").split("#")[0]
    if any(a <= t <= b for a, b in exclus(biblio, cle).get(source, [])):
        return "exclu"
    return "valide" if any(a - MARGE <= t <= b + MARGE for a, b in confirmes(biblio, cle).get(source, [])) else ""


def de_l_artiste(nom: str, cle: str) -> bool:
    """Le fichier appartient-il à l'artiste ? (« <clé>_… » ; tirets et majuscules ignorés : « ar-t_x » = « art_x »)"""
    from .artistes_sources import slug
    return bool(slug(cle)) and slug(str(nom).split("_")[0]) == slug(cle)


def propres(cle: str, analyses: dict, clips: list[dict], biblio: dict | None = None, duree: float = DUREE_PLAN,
            visage_min: float | None = None, qmin: int = 0, profil=None) -> dict:
    """Ouvertures PROPRES et INÉDITES encore disponibles pour un artiste, comptées dans les analyses d'images déjà gardées
    (data/ouvertures_analyse.json) : aucune vidéo n'est lue. Propre = une seule personne, de face, visage ≥ `visage_min`,
    sur un fichier du SEUL artiste (`profil(nom)` → {artistes, passages} ; sans profil, le fichier est supposé à lui seul),
    hors passages corrigés par le propriétaire, loin (même scène) de toute première image déjà utilisée par une vidéo en vie.
    C'est un MAXIMUM : la comparaison des images (empreintes) se fait au montage et peut encore en écarter.
    {propres, confirmees, sources: {fichier: n}, analysees, ecartees: {fichier: raison}}"""
    from . import ouverture
    from .artistes_sources import slug
    visage_min = ouverture.TRES_GROS if visage_min is None else visage_min
    biblio = biblio or vide()
    non, oui = exclus(biblio, cle), confirmes(biblio, cle)
    prises: dict[str, list] = {}
    for x in clips or []:
        if x.get("artiste") != cle or x.get("essai") or x.get("demo") or x.get("ecartee") or x.get("remplacee_par"):
            continue
        p = (x.get("plans") or [{}])[0] or {}
        if p.get("nom"):
            t = float(p.get("debut_source") if p.get("debut_source") is not None else p.get("depart") or 0)
            prises.setdefault(str(p["nom"]).split("#")[0], []).append((t - MEME_IMAGE[0], t + MEME_IMAGE[1]))
    out = {"propres": 0, "confirmees": 0, "sources": {}, "analysees": 0, "ecartees": {}}
    for nom, a in sorted((analyses or {}).items()):
        if not de_l_artiste(nom, cle) or not isinstance(a, dict):
            continue
        if a.get("version") != ouverture.VERSION:
            out["ecartees"][nom] = "analyse ancienne"
            continue
        out["analysees"] += 1
        if qmin and min(a.get("largeur") or 0, a.get("hauteur") or 0) < qmin:
            out["ecartees"][nom] = "qualité insuffisante"
            continue
        prof = profil(nom) if profil else {"artistes": set()}
        annote = prof.get("origine") == "annotation" and {slug(x) for x in prof.get("artistes") or []} == {slug(cle)}
        if {slug(x) for x in prof.get("artistes") or []} - {slug(cle)} or prof.get("passages"):
            out["ecartees"][nom] = "autre artiste connu sur ce fichier"
            continue
        gardes: list[float] = []
        for f in ouverture.fenetres(a, duree):
            t = f["depart"]
            if not (f["net"] and f["seul"] and f["taille"] >= visage_min):
                continue
            if any(x - 0.2 < t + duree and t < y + 0.2 for x, y in non.get(nom, []) + prises.get(nom, [])):
                continue
            if any(abs(t - g) < sum(MEME_IMAGE) for g in gardes):          # même scène = même miniature : comptée une fois
                continue
            gardes.append(t)
            out["confirmees"] += int(annote or any(x - MARGE <= t <= y + MARGE for x, y in oui.get(nom, [])))
        if gardes:
            out["sources"][nom] = len(gardes)
            out["propres"] += len(gardes)
    return out


def restantes(cle: str, titre: str = "", cfg: dict | None = None) -> int | None:
    """Pour le chef d'agence : nombre MAXIMUM de vidéos de cet artiste qui peuvent encore s'ouvrir sur une image propre et
    inédite, d'après les données gardées. None = inconnu (aucune analyse gardée pour lui) : ne rien plafonner."""
    from . import artistes_sources as src
    from . import validation
    analyses = lire(DATA / "ouvertures_analyse.json", {}) or {}
    if not any(de_l_artiste(n, cle) for n in analyses):
        return None
    _, morceaux, clips, ann = src.contexte(cle, titre)
    r = validation.reglage(cfg or {}, None, {})
    return propres(cle, analyses, clips, lire_biblio(), visage_min=r["ouverture_visage_min"], qmin=int((cfg or {}).get("qualite_min_px") or 0),
                   profil=lambda nom: src.profil_fichier(nom, cle, clips, morceaux, ann))["propres"]


def main() -> None:
    """`python -m musique.ouvertures_validees` : met la bibliothèque à jour (aucun nom affiché : journaux publics)."""
    journal = synchroniser()
    print(f"Bibliothèque des ouvertures : {len(journal)} changement(s)")


if __name__ == "__main__":
    main()
