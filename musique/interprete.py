"""Les images suivent l'interprète (règle permanente du 02/01) — partie sûre, COUPÉE par défaut.

Réglage `images_interprete: {"actif": true}` (absent ou autre valeur = rien ne change). Ne concerne que les montages
personnalisés qui puisent dans les banques ; aucun accès réseau, aucune reconnaissance de visage ni de voix ici.

Qui chante le passage ? Seulement ce qui est ÉCRIT, jamais deviné :
  1. la fiche du morceau (data/morceaux.json), champ `interpretes` : [{"debut": s, "fin": s, "artistes": ["cle"…]}],
     en secondes du son, renseigné dans Studio ou par le propriétaire → certain ;
  2. un morceau sans invité (ni dans le titre, ni dans la campagne) → l'artiste principal, certain ;
  3. sinon (featuring sans indication) → « incertain » : rien n'est modifié, l'incertitude est signalée. L'analyse de
     voix (data/analyses/…) n'est qu'une indication, jamais une preuve : elle est citée, pas appliquée.

Quand c'est certain :
  - les vidéos d'un artiste du morceau qui ne chante PAS ce passage sont retirées (jamais un autre artiste à l'image
    pendant que l'interprète chante) ; les plans lifestyle ne sont pas touchés ;
  - l'ouverture se fait sur l'interprète du début de l'extrait ;
  - les vidéos d'un invité sont lues dans SA banque, sans copie ;
  - s'il n'existe aucune image utilisable de l'interprète, le manque est écrit avec son motif (fichiers de sa banque,
    écartés et pourquoi) : on ne met personne d'autre à sa place.
"""
from __future__ import annotations

from . import artistes_sources as asrc
from . import banque as bq


def actif(cfg: dict) -> bool:
    r = (cfg or {}).get("images_interprete")
    return isinstance(r, dict) and r.get("actif") is True


def du_passage(cle: str, titre: str, debut: float, fin: float, fiche: dict | None, invites: list[str] | None,
               analyse: dict | None = None) -> dict:
    """{etat: certain|incertain, interpretes: [clés, ordre d'apparition], debut: clé|None, source, motif, segments}."""
    principal = asrc.slug(cle)
    autres = [asrc.slug(x) for x in invites or [] if asrc.slug(x) and asrc.slug(x) != principal]
    connus = {principal, *autres}
    segs = []
    for s in (fiche or {}).get("interpretes") or []:
        try:
            a, b = float(s["debut"]), float(s["fin"])
        except (KeyError, TypeError, ValueError):
            continue
        qui = [asrc.slug(x) for x in s.get("artistes") or [] if asrc.slug(x)]
        if b > a and qui and b > debut and a < fin:
            segs.append({"debut": max(a, debut), "fin": min(b, fin), "artistes": qui})
    segs.sort(key=lambda s: s["debut"])
    if segs:
        etrangers = sorted({x for s in segs for x in s["artistes"]} - connus)
        couvert = sum(s["fin"] - s["debut"] for s in segs)
        if etrangers:
            return {"etat": "incertain", "interpretes": [], "debut": None, "source": "fiche_morceau", "segments": segs,
                    "motif": "la fiche du morceau cite un interprète qui n'est ni l'artiste ni un invité connu : à vérifier"}
        if segs[0]["debut"] - debut > 1.0 or couvert < 0.6 * (fin - debut):
            return {"etat": "incertain", "interpretes": [], "debut": None, "source": "fiche_morceau", "segments": segs,
                    "motif": "la fiche du morceau ne dit pas qui chante tout ce passage (début ou plus de 40 % non renseigné)"}
        ordre = list(dict.fromkeys(x for s in segs for x in s["artistes"]))
        return {"etat": "certain", "interpretes": ordre, "debut": segs[0]["artistes"][0] if len(segs[0]["artistes"]) == 1 else None,
                "source": "fiche_morceau", "segments": segs, "motif": ""}
    if not autres:
        return {"etat": "certain", "interpretes": [principal], "debut": principal, "source": "morceau_sans_invite",
                "segments": [], "motif": ""}
    indice = ""
    voix = sorted({str(s.get("voix")) for s in (analyse or {}).get("segments") or []
                   if s.get("voix") and s.get("voix") != "—" and float(s.get("fin") or 0) > debut and float(s.get("debut") or 0) < fin})
    if voix:
        indice = " ; indication de l'analyse de voix (non prouvée) : " + ", ".join(voix)
    return {"etat": "incertain", "interpretes": [], "debut": None, "source": "", "segments": [],
            "motif": "morceau en featuring (" + ", ".join(autres) + ") : interprète du passage non renseigné dans la fiche du morceau" + indice}


def artiste_du_plan(p: dict) -> str:
    """Artiste de la banque d'où vient un plan « artiste » ("" pour les autres plans)."""
    b = str(p.get("banque") or "")
    return asrc.slug(b[len(bq.PREFIXE):]) if p.get("origine") == "artiste" and b.startswith(bq.PREFIXE) else ""


def ressources(artiste: str, cle: str, titre: str, invites: list[str] | None, index: dict | None = None,
               contexte: tuple | None = None) -> dict:
    """Fichiers de la banque d'un artiste pour CE morceau : {"fichiers": n, "utilisables": n, "ecartes": {motif: n}}."""
    index = bq.lire_index() if index is None else index
    permis, morceaux, clips, ann = contexte or asrc.contexte(cle, titre, invites)
    fichiers = next((v for k, v in index.items() if asrc.slug(k[len(bq.PREFIXE):]) == artiste and bq.type_banque(k) == "artiste"), {})
    ecartes, bons = {}, 0
    for nom, f in fichiers.items():
        if f.get("decoupee") or f.get("doublon_de"):
            continue
        motif = "trop court" if f.get("duree", 0) < 1.5 else asrc.exclu(
            asrc.profil_fichier(f.get("source") or nom, cle, clips, morceaux, ann), permis)
        if motif:
            ecartes[motif] = ecartes.get(motif, 0) + 1
        else:
            bons += 1
    return {"fichiers": bons + sum(ecartes.values()), "utilisables": bons, "ecartes": ecartes}


def appliquer(plans: list[dict], info: dict, detail=None) -> tuple[list[dict], dict]:
    """Retire les plans des artistes qui ne chantent pas le passage. `detail(artiste)` → ressources() pour le motif.
    Incertain : plans inchangés, incertitude gardée dans le compte rendu."""
    out = dict(info, retires={}, manque="")
    if info.get("etat") != "certain":
        return plans, out
    qui = set(info["interpretes"])
    gardes = []
    for p in plans:
        a = artiste_du_plan(p)
        if a and a not in qui:
            out["retires"][a] = out["retires"].get(a, 0) + 1
        else:
            gardes.append(p)
    manquants = [a for a in info["interpretes"] if not any(artiste_du_plan(p) == a for p in gardes)]
    if manquants:
        textes = []
        for a in manquants:
            r = detail(a) if detail else None
            if r:
                pourquoi = " ; ".join(f"{n} écarté(s) : {m}" for m, n in r["ecartes"].items()) or "banque vide ou absente"
                textes.append(f"aucune image utilisable de {a} pour ce passage ({r['fichiers']} fichier(s) dans sa banque ; {pourquoi})")
            else:
                textes.append(f"aucune image utilisable de {a} pour ce passage")
        out["manque"] = " | ".join(textes)
    return gardes, out


def ouverture(info: dict | None, cle: str) -> str:
    """Artiste sur lequel ouvrir : l'interprète du début s'il est certain, sinon l'artiste principal (comme avant)."""
    return (info or {}).get("debut") or asrc.slug(cle) if (info or {}).get("etat") == "certain" else asrc.slug(cle)


def signalement(info: dict | None) -> str:
    """Texte à montrer (journal, Studio) : manque d'images ou incertitude. "" = rien à signaler."""
    info = info or {}
    if not info:
        return ""
    if info.get("etat") != "certain":
        return "interprète du passage incertain : " + str(info.get("motif") or "non renseigné")
    return str(info.get("manque") or "")


def controle(c: dict) -> list[str]:
    """Avant la salle (vidéo écartée) : un plan vient de la banque d'un artiste qui ne chante pas le passage.
    Ne joue que si le montage a noté un interprète CERTAIN ; manque et incertitude sont signalés, pas bloquants."""
    info = c.get("interprete") or {}
    if info.get("etat") != "certain":
        return []
    qui = set(info.get("interpretes") or [])
    banques = {str(p.get("banque") or "") for p in c.get("plans") or [] if p.get("origine") == "artiste"}
    hors = sorted({asrc.slug(b[len(bq.PREFIXE):]) for b in banques if b.startswith(bq.PREFIXE)} - qui - {""})
    return [f"images de {a} alors qu'il ne chante pas ce passage" for a in hors]
