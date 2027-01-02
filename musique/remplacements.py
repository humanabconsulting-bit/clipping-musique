"""Résultat de chaque remplacement dans Buffer (02/01, demande du propriétaire) : data/remplacements.json, lu par l'application.

États (`etat`) :
- remplacee    : la nouvelle est au créneau, RELUE dans Buffer ;
- restauree    : la nouvelle a été refusée, l'ancienne est de retour au même créneau, RELUE dans Buffer ;
- refusee      : rien n'a été touché (contrôle, fichier ou retrait impossible), l'ancienne est toujours programmée ;
- creneau_vide : l'ancienne est retirée et n'a pas pu revenir → alerte ;
- incertaine   : résultat inconnu pour `video_incertaine` → alerte, et rien n'est renvoyé (risque de deux posts).
Codes de vidéos, comptes et heures seulement : ni titre, ni artiste, ni identifiant Buffer."""
from __future__ import annotations

import os
from datetime import datetime

FICHIER = "remplacements.json"
ALERTES = ("creneau_vide", "incertaine")
GARDES = 300


class NonAbouti(SystemExit):
    """Créneau vide ou incertain : le passage finit en échec, après l'enregistrement du résultat."""

    def __init__(self, ligne: dict):
        super().__init__(phrase(ligne))
        self.ligne = ligne


def ajouter(doc: dict, ligne: dict) -> dict:
    """Ajoute le résultat (le plus récent à la fin) et le dernier état de chaque paire, sans rien effacer d'autre."""
    doc = doc if isinstance(doc, dict) else {}
    ligne.setdefault("id", f"{ligne['nouvelle']}>{ligne['ancienne']}|{ligne['le']}")
    ligne.update(passage=os.environ.get("GITHUB_RUN_ID", ""), alerte=ligne["etat"] in ALERTES)
    return {"version": 1, "maj": ligne["le"], "historique": ([*(doc.get("historique") or []), ligne])[-GARDES:]}


def phrase(x: dict) -> str:
    quand = ""
    try:
        from .chef import PARIS
        quand = f" du {datetime.fromisoformat(x['creneau']).astimezone(PARIS):%d/%m à %Hh%M}"
    except (KeyError, TypeError, ValueError):
        pass
    if x["etat"] == "creneau_vide":
        return f"créneau{quand} VIDE : {x['ancienne']} retirée de Buffer, ni {x['nouvelle']} ni elle n'y est entrée ({x.get('motif')})"
    if x["etat"] == "incertaine":
        return f"créneau{quand} à vérifier dans Buffer : résultat inconnu pour {x.get('video_incertaine')} ({x.get('motif')}) ; rien n'est renvoyé"
    return f"remplacement {x['etat']} : {x['nouvelle']} à la place de {x['ancienne']}" + (f" ({x['motif']})" if x.get("motif") else "")


def du_passage(doc: dict, passage: str) -> list[dict]:
    """Alertes écrites par CE passage : l'étape « Alerte » du workflow échoue, GitHub prévient aussitôt par e-mail."""
    return [x for x in (doc or {}).get("historique") or [] if passage and x.get("passage") == passage and x.get("alerte")]


def lignes(doc: dict, signales: list) -> list[str]:
    """Lignes de la notification du chef, chacune UNE fois (`signales` est complété)."""
    out = []
    for x in (doc or {}).get("historique") or []:
        if x.get("alerte") and x.get("id") not in signales:
            out.append("🔴 Remplacement non abouti — " + phrase(x))
            signales.append(x["id"])
    return out
