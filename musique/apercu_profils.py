"""Simulation des choix de compte pour un plan 2424. Sans écriture ni envoi."""
import re
from copy import deepcopy
from zoneinfo import ZoneInfo
from .agence import proposer_horaire


def apercu(plan, profils, decisions, instant):
    if plan.get("simulation") is not True or profils.get("simulation") is not True or instant.tzinfo is None:
        raise ValueError("Simulation horodatée requise")
    zone = ZoneInfo("Europe/Paris")
    comptes = {}
    for c in profils["comptes"]:
        nom = c["nom"]
        if nom in comptes:
            raise ValueError("Compte en double")
        if c.get("actif") is not True:
            continue
        heures = c.get("heures", [])
        if (not heures or len(set(heures)) != len(heures) or len(heures) != c.get("quota")
                or not all(re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", h) for h in heures)):
            continue
        comptes[nom] = c
    copie = deepcopy(decisions)
    rep = []
    for r in plan["fiches"]:
        if r["etat"] != "orientation":
            continue
        cid, cible = r["campagne"], r.get("compte_suggere")
        categorie = "reaction" if r["format"] == "reaction" else r["activite"]
        candidats = []
        for nom, c in comptes.items():
            if (cible and nom != cible) or categorie not in c["activites"]:
                continue
            heure = proposer_horaire({"artiste": cid}, c, copie, instant, zone)
            if heure:
                candidats.append((heure, nom))
        ligne = {"campagne":cid,"etat":"sans_compte_ou_creneau"}
        if candidats:
            heure, nom = min(candidats)
            ligne.update(etat="proposition", compte=nom, heure=heure)
            copie[("simulation",cid)] = {"chaine_prevue":nom,"horaire_propose":heure,"son":cid+"/"}
        rep.append(ligne)
    return rep
