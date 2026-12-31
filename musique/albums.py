"""Rapprochement vidéo / son ↔ campagne d'album (chantier 1C, 31/12).

Une campagne d'album contient plusieurs morceaux : son titre général (« LDDB RÉÉDITION ») ne permet pas de reconnaître
ses vidéos, et comparer des morceaux de titre créait un faux stock. On compare, dans l'ordre : identifiant de campagne,
artiste, tracklist VÉRIFIÉE (égalité exacte du titre, jamais une inclusion), version, invités, album, brief.
  certain    toutes les preuves concordent → utilisable
  incertain  il manque une preuve ou deux indices se contredisent → jamais rattaché seul, une personne tranche
  exclu      autre artiste, autre campagne, ou autre version
"""
from __future__ import annotations

import re
from pathlib import Path

from . import strategie

INVITE = re.compile(r"\b(?:feat|ft|featuring)\b\.?\s*", re.I)
PROJETS = ("album", "ep", "mixtape")


def decouper(titre: str) -> tuple[str, set[str]]:
    """« RATATA (feat. Gims) » → ("ratata", {"gims"}). La version (remix, live…) reste dans le titre."""
    t = titre or ""
    base, *suite = INVITE.split(t, maxsplit=1)
    invites = set()
    if suite:
        brut = re.split(r"[)\]]", suite[0])
        invites = {strategie.norm(x) for x in re.split(r"\s*(?:,|&| x | et )\s*", brut[0], flags=re.I) if strategie.norm(x)}
        base += " ".join(brut[1:])
    return strategie.norm(base), invites


def cle_titre(titre: str, cle_artiste: str = "") -> str:
    """Titre comparable, sans invités ni nom d'artiste en tête (« artiste-titre » → « titre »)."""
    t = decouper(titre)[0]
    tete = strategie.norm(cle_artiste)
    return t[len(tete) + 1:] if tete and t.startswith(tete + " ") else t


def titre_fichier(nom: str, cle_artiste: str) -> str:
    """« cle_cle-titre-feat-invite.mp3 » → « cle titre feat invite » (nom de fichier de la banque)."""
    s = Path(nom).stem
    return (s.split("_", 1)[1] if s.lower().startswith(cle_artiste.lower() + "_") else s).replace("-", " ")


def tracklists(campagnes: dict, memoire: dict | None) -> dict:
    """{campagne: [titres officiels]} pour les campagnes d'album dont la tracklist a déjà été vérifiée."""
    return {cid: list(m["titres"]) for cid, m in (memoire or {}).items()
            if isinstance(m, dict) and m.get("titres") and cid in campagnes
            and strategie.type_campagne(campagnes[cid])["type"] in PROJETS}


def rapprocher_titre(titre: str, cle_artiste: str, liste: list[str], brief: str = "", nom_fichier: str = "",
                     album: str = "", projet: str = "") -> dict:
    """Le morceau appartient-il à l'album ? → {niveau, motif, morceau}."""
    from .recuperation import alertes_version
    base, invites = cle_titre(titre, cle_artiste), decouper(titre)[1]
    if not base:
        return {"niveau": "incertain", "motif": "titre du morceau absent"}
    egaux = [t for t in liste if cle_titre(t, cle_artiste) == base]
    if not egaux:
        cite = invites and all(i in strategie.norm(brief) for i in invites)
        return {"niveau": "incertain", "motif": "absent de la tracklist vérifiée"
                + (", mais l'invité est cité dans le brief : à confirmer" if cite else "")}
    if len(egaux) > 1:
        return {"niveau": "incertain", "motif": "plusieurs versions dans la tracklist"}
    officiel = egaux[0]
    versions = alertes_version(titre, officiel) + alertes_version(Path(nom_fichier).stem.replace("-", " "), officiel)
    if versions:
        return {"niveau": "exclu", "motif": f"autre version ({', '.join(sorted(set(versions)))})", "morceau": officiel}
    attendus = decouper(officiel)[1]
    if attendus and invites and attendus != invites:
        return {"niveau": "incertain", "motif": "invités différents de la tracklist", "morceau": officiel}
    if album and projet and strategie.norm(album) not in strategie.norm(projet) \
            and strategie.norm(projet) not in strategie.norm(album):
        return {"niveau": "incertain", "motif": f"fichier issu d'un autre album ({album})", "morceau": officiel}
    return {"niveau": "certain", "motif": "titre exact de la tracklist vérifiée", "morceau": officiel}


def rapprocher(clip: dict, decision: dict, campagne: dict, cid: str, liste: list[str], medias: dict | None = None) -> dict:
    """Rapprochement d'une vidéo avec une campagne d'album."""
    deja = decision.get("campagne") or clip.get("campagne")
    if deja and deja != cid:
        return {"niveau": "exclu", "motif": "déjà rattachée à une autre campagne"}
    artiste = strategie.norm(clip.get("artiste") or "").replace(" ", "")
    if artiste not in strategie.norm(strategie.titre_campagne(campagne)[0] or campagne.get("artiste_ou_streamer") or "").replace(" ", ""):
        return {"niveau": "exclu", "motif": "autre artiste"}
    fiche = next((m for m in ((medias or {}).get("medias") or {}).values()
                  if f"release:sons/{Path(clip.get('source') or '').name}" in (m.get("emplacements") or [])), {})
    if fiche.get("campagnes") and cid not in fiche["campagnes"]:
        return {"niveau": "incertain", "motif": "son enregistré pour une autre campagne"}
    return rapprocher_titre(clip.get("titre_son") or "", clip.get("artiste") or "", liste, campagne.get("brief") or "",
                            clip.get("source") or "", (fiche.get("identite") or {}).get("album") or "",
                            strategie.titre_campagne(campagne)[1])


def son_du_morceau(sons: list[str], cle_artiste: str, titre: str) -> str:
    """Fichier audio d'un morceau de la tracklist, même nommé « <artiste>_<artiste>-<titre>-feat-x » ; "" si ambigu."""
    from .recuperation import alertes_version
    cible = cle_titre(titre, cle_artiste)
    bons = [s for s in sons if Path(s).suffix.lower() in strategie.EXT_AUDIO and s.lower().startswith(cle_artiste.lower() + "_")
            and cle_titre(titre_fichier(s, cle_artiste), cle_artiste) == cible
            and not alertes_version(titre_fichier(s, cle_artiste), titre)]
    return bons[0] if cible and len(bons) == 1 else ""


def bilan(campagne: dict, cle_artiste: str, liste: list[str], sons: list[str]) -> dict:
    """État d'un album : morceaux avec son, morceaux sans son, sons de la banque qui n'ont rien à y faire."""
    avec = {t: s for t in liste if (s := son_du_morceau(sons, cle_artiste, t))}
    autres = {}
    for s in sons:
        if s.lower().startswith(cle_artiste.lower() + "_") and Path(s).suffix.lower() in strategie.EXT_AUDIO \
                and s not in avec.values():
            autres[s] = rapprocher_titre(titre_fichier(s, cle_artiste), cle_artiste, liste, campagne.get("brief") or "", s)["motif"]
    return {"avec_son": avec, "sans_son": [t for t in liste if t not in avec], "hors_album": autres}
