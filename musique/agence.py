"""Chef d'agence (23/12) : la production autonome, supervisée par le propriétaire.

À chaque passage (toutes les 3 h, après la lecture 2424media et la récupération des ressources) :
  1. CAMPAGNES   : chaque campagne connue est évaluée (les anciennes campagnes actives sont gardées, jamais
                   abandonnées pour une nouvelle) → PARTICIPER (critères couverts par les autorisations
                   prédéfinies) · A_EXAMINER (ambiguë : mise de côté, signalée) · IGNORER · PRODUIRE (rejointe)
                   · ARRETER (clôturée, épuisée, date passée) ;
  2. PRODUCTION  : pour chaque campagne à produire, 3 à 4 variantes au départ, puis un stock entretenu
                   (vidéos créées, programmées et publiées comptées) → file de montages (workflow « Clips musique ») ;
  3. COMPTES     : chaque vidéo prête reçoit un compte TikTok (3–4 par compte et par jour, artistes et morceaux
                   diversifiés, thématique et performances du compte) ;
  4. VALIDATION PAR EXCEPTION : une vidéo prête est présentée dans une notification ; si la notification a été
                   DÉLIVRÉE, que le délai d'opposition (2 h) est passé, qu'aucune opposition n'a été faite et que
                   tous les contrôles sont bons → approuvée automatiquement (seulement si ce mode est activé).
                   Toute situation ambiguë ou non conforme reste bloquée.

Interrupteurs (config/reglages.json → "agence") : actif, pause, campagnes_en_pause, comptes_en_pause,
participation_auto, production_auto, validation_par_exception.actif. Réglage manquant = arrêté.
Fichier d'état (dépôt privé) : data/agence.json (évaluations, file de production, notifications, journal).

Usage : python -m musique.agence              (simulation : calcule et affiche, n'écrit rien, ne lance rien)
        python -m musique.agence --ecrire     (écrit les décisions dans les données ; lance les montages et les
                                               participations seulement si les interrupteurs le permettent)
        python -m musique.agence notification (texte de la notification à envoyer au propriétaire)
        python -m musique.agence notifiee M0090,M0091   (note que la notification a bien été délivrée)
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import rallonge, production, controles, recuperation, sources, strategie
from .commun import simplifier

HEURES_DEFAUT = ["15:30", "18:30", "21:00"]      # créneaux d'un compte sans `heures` (planning et publication : même défaut)
DEFAUT = {
    "actif": False,                    # le chef d'agence écrit ses décisions
    "pause": False,                    # pause générale : plus rien de nouveau (montages, participations, approbations)
    "campagnes_en_pause": [],          # identifiants de campagnes en pause
    "comptes_en_pause": [],            # noms de comptes TikTok en pause
    "remontage_auto": False,           # remontages standards de Studio sans Claude (musique/remontage.py)
    "participation_auto": False,       # rejoindre seul les campagnes qui remplissent TOUS les critères
    "participation_plafond_jour": 5,   # plafond absolu ; la limite réelle est calculée (limite_participations)
    "production_auto": False,          # lancer seul les montages de la file
    "validation_par_exception": {"actif": False, "delai_opposition_heures": 2},
    "variantes_initiales": 4,          # 3 à 4 au départ (3 si peu de matière ou petit budget)
    "stock_min": 2,                    # vidéos prêtes non publiées à garder par campagne active
    "montages_max_par_passage": 4,
    "par_compte_par_jour": 4,
    "criteres": {
        "plateformes": ["TikTok"],
        "remuneration_min_par_1000": 0.3,      # € pour 1 000 vues
        "budget_restant_min": 100,             # €
        "pourcentage_utilise_max": 90,
        "jours_restants_min": 3,
        "lecture_max_heures": 12,              # offre pas relue depuis plus longtemps : jamais rejointe seule
        "artiste_avec_accord": True,           # l'artiste doit être dans nos réglages avec accord: true
        "mots_bloquants": ["achat de vues", "bots", "faux engagement", "frais d'inscription", "paiement préalable",
                           "exclusivité", "visage obligatoire", "face cam", "voix off", "tournage"],
        "mots_ambigus": ["challenge", "danse", "duo", "acting", "lien en bio", "story", "mention", "son original"],
    },
}

FIN_SITE = {"terminee", "termine", "cloturee", "clôturée", "terminée", "epuisee", "épuisée", "fermee"}
TERMINEE_SITE = {"terminee", "termine", "cloturee", "clôturée", "terminée", "fermee"}   # fin officielle
EPUISEE_SITE = {"epuisee", "épuisée"}
LECTURE_MAX_H = 8   # une lecture plus ancienne n'est plus une preuve (lecture en panne ?)


def norm(t: str) -> str:
    return sources.norm(t)


def regl(cfg: dict, commandes: list | None = None) -> dict:
    """Réglages de l'agence fusionnés avec les valeurs par défaut (prudentes : tout arrêté), puis les PAUSES
    demandées depuis le centre de contrôle (data/commandes.json, écrit par le Mac seulement)."""
    a = json.loads(json.dumps(DEFAUT))
    perso = cfg.get("agence") or {}
    for k, v in perso.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict):
            a[k].update(v)
        else:
            a[k] = v
    p = pauses(commandes or [])
    a["pause"] = vrai(a["pause"]) or p["generale"]
    a["campagnes_en_pause"] = sorted(set(a["campagnes_en_pause"]) | p["campagnes"])
    a["comptes_en_pause"] = sorted(set(a["comptes_en_pause"]) | p["comptes"])
    a["suspendus"] = sorted(p["composants"])
    if "participation" in p["composants"]:
        a["participation_auto"] = False
    if "production" in p["composants"]:
        a["production_auto"] = False
    return a


def avec_arrets(cfg: dict, a: dict) -> dict:
    """02/01 : réglages où les pauses demandées dans l'application (commandes) comptent comme celles des réglages. Le chef d'agence,
    le planning et l'inventaire lisent `cfg["agence"]` : sans ceci, un compte ou une campagne mis en pause depuis l'application
    n'était plus envoyé à Buffer, mais restait produit et planifié. Copie en mémoire : jamais écrite dans config/reglages.json."""
    return {**cfg, "agence": {**(cfg.get("agence") or {}), **{k: a[k] for k in ("pause", "campagnes_en_pause", "comptes_en_pause")}}}


def arrets_vus(a: dict, le: str, par: str) -> dict:
    """Preuve relue par l'application : arrêts réellement pris en compte par CE passage, et quand."""
    from . import suspensions
    from .commun import DATA
    return {"le": le, "par": par, "pause": vrai(a["pause"]), "comptes": list(a["comptes_en_pause"]),
            "campagnes": list(a["campagnes_en_pause"]), "composants": list(a["suspendus"]),
            "facultatifs": sorted(suspensions.facultatifs(DATA))}


# ------------------------------------------------------------------------------------------ commandes
ACTIONS = {"pause", "reprise", "pause_campagne", "reprise_campagne", "pause_compte", "reprise_compte",
           "refuser", "approuver", "annuler_publication"}


PAROLES_RELUES = "[paroles relues]"      # écrit par Clipping Studio (public/app.js)


def pauses(commandes: list) -> dict:
    """État des pauses d'après les commandes, dans l'ordre (la dernière commande gagne)."""
    g, camp, comptes, composants = False, set(), set(), set()
    for c in commandes:
        a, cible = c.get("action"), c.get("cible", "")
        if a == "pause":
            g = True
        elif a == "reprise":
            g = False
        elif a == "pause_campagne":
            camp.add(cible)
        elif a == "reprise_campagne":
            camp.discard(cible)
        elif a == "pause_compte":
            comptes.add(cible)
        elif a == "reprise_compte":
            comptes.discard(cible)
        elif a == "suspendre_composant":       # arrêts d'urgence de Studio (musique/suspensions.py)
            composants.add(cible)
    return {"generale": g, "campagnes": camp, "comptes": comptes, "composants": composants}


FIGES = ("publie", "manuel", "remplace")   # jamais réactivés ni republiés


def conflit_report(c: dict, horaire: str, clips: list[dict], decisions: dict) -> str:
    """Code de la vidéo de l'AUTRE compte qui a les mêmes extraits ce jour-là ("" = aucun)."""
    from . import registre
    from .commun import DATA, lire
    reg = registre.construire(clips, decisions, registre.empreintes_sources(lire(DATA / "medias.json", {}),
                                                                           lire(DATA / "empreintes_sources.json", {})))
    r = registre.du_jour(reg[c["code"]], registre.jour(horaire) or "", reg) if c.get("code") in reg else []
    return r[0]["avec"] if r else ""


def appliquer_commandes(commandes: list, clips: list[dict], decisions: dict, deja: set) -> list[str]:
    """Refus, approbation et annulation demandés depuis le centre de contrôle → décisions. Chaque commande n'est
    appliquée qu'une fois (`deja` = identifiants déjà appliqués). Retourne les codes des vidéos dont un post
    Buffer encore à venir doit être annulé."""
    par_code = {c["code"]: c for c in clips}
    a_annuler = []
    for cmd in commandes:
        if cmd.get("id") in deja or cmd.get("action") not in ("refuser", "approuver", "annuler_publication", "refaire", "reporter",
                                                              "remplacer", "garder_extraits"):
            continue
        deja.add(cmd.get("id"))
        c = par_code.get(cmd.get("cible", ""))
        if not c:
            continue
        d = decisions.setdefault(c["id"], {})
        if cmd["action"] in ("refuser", "refaire") and d.get("statut") in FIGES:
            continue
        if cmd["action"] == "refuser":
            d.update(statut="rejete", opposition=True, raison_texte=cmd.get("raison", "refusée depuis le centre de contrôle"),
                     maj=cmd.get("le"))
            if d.get("buffer"):
                a_annuler.append(c["code"])
        elif cmd["action"] == "refaire":
            # 26/12 : refus AVEC demande de nouvelle version (Clipping Studio) → l'originale est gardée, une nouvelle
            # version (nouveau numéro M) est montée en suivant les consignes du propriétaire.
            d.update(statut="rejete", opposition=True, raison_texte=cmd.get("raison", ""), maj=cmd.get("le"),
                     a_refaire={"consignes": cmd.get("raison", ""), "demande_le": cmd.get("le"), "fait": False})
            if d.get("buffer"):
                a_annuler.append(c["code"])
        elif cmd["action"] == "approuver":
            # 29/12 : la décision explicite la plus RÉCENTE fait foi. Une validation postérieure au refus le remplace ;
            # une validation plus ancienne qu'un refus ne le remplace jamais. Statuts figés : jamais touchés.
            if d.get("statut") in FIGES:
                continue
            if d.get("statut") == "rejete" and (cmd.get("le") or "") <= (d.get("maj") or d.get("maj_page") or "9"):
                continue
            d.update(statut="approuve", approuve_par="proprietaire", approuve_le=cmd.get("le"), maj=cmd.get("le"))
            if (cmd.get("raison") or "").startswith(PAROLES_RELUES):
                d["paroles_ok"] = cmd.get("le")          # case cochée dans Studio : paroles relues à l'écran
            d.pop("opposition", None)
            d.pop("bloque", None)                     # ancien motif : tous les contrôles sont refaits au planning
            d.pop("verification_requise", None)       # ta décision récente lève le doute
            if isinstance(d.get("a_refaire"), dict) and not d["a_refaire"].get("fait"):
                d["a_refaire"]["abandonne_le"] = cmd.get("le")   # tu as validé cette version : plus de nouvelle version
        elif cmd["action"] == "remplacer":
            # Studio : la vidéo planifiée est remplacée par une autre vidéo validée, même compte, même créneau.
            r = par_code.get(cmd.get("remplacant", ""))
            dr = decisions.get(r["id"], {}) if r else {}
            if not r or d.get("statut") in FIGES or dr.get("statut") != "approuve" or dr.get("prevu_le"):
                continue
            dr.update(horaire_propose=d.get("prevu_le") or d.get("horaire_propose"), chaine_prevue=d.get("chaine"),
                      remplace=c["code"])
            d.update(statut="remplace", remplacee_par=r["code"], opposition=True, maj=cmd.get("le"))
            if d.get("buffer"):
                a_annuler.append(c["code"])
        elif cmd["action"] == "reporter":
            if d.get("buffer"):
                continue        # déjà programmée : jamais déplacée ici (annuler puis reprogrammer reste manuel)
            if cmd.get("horaire") and (avec := conflit_report(c, cmd["horaire"], clips, decisions)):
                d["collision"] = {"avec": avec, "correction": "autre_jour", "horaire_refuse": cmd["horaire"], "le": cmd.get("le")}
            elif cmd.get("horaire"):
                d.pop("collision", None)
                d.update(horaire_propose=cmd["horaire"], reporte_le=cmd.get("le"))
        elif cmd["action"] == "garder_extraits":
            # le propriétaire garde deux vidéos aux extraits communs : jamais le même jour (registre.du_jour), mais plus bloquées
            d["extraits_acceptes"] = sorted({*(d.get("extraits_acceptes") or []), *[x for x in cmd.get("avec") or [] if x in par_code]})
        elif cmd["action"] == "annuler_publication":
            d["opposition"] = True
            a_annuler.append(c["code"])
    return a_annuler


def appliquer_sans_buffer(commandes: list, clips: list[dict], decisions: dict, deja: set) -> int:
    """Applique tout de suite (synchronisation) les décisions qui ne touchent pas Buffer : approuver, refuser, refaire
    une vidéo pas encore programmée. Celles qui demandent d'annuler un post Buffer restent pour la publication."""
    par_code = {c["code"]: c for c in clips}
    sures = [x for x in commandes if x.get("action") in ("approuver", "refuser", "refaire", "reporter", "garder_extraits")
             and not (decisions.get((par_code.get(x.get("cible", "")) or {}).get("id", "")) or {}).get("buffer")]
    avant = len(deja)
    appliquer_commandes(sures, clips, decisions, deja)
    return len(deja) - avant


def visuels_regles() -> dict:
    from .qualite import QUALITE_DEFAUT
    return QUALITE_DEFAUT


def a_refaire(clips: list[dict], decisions: dict) -> list[dict]:
    # 29/12 : une vidéo dont une nouvelle version existe déjà (refait_depuis) n'est jamais refaite une 2e fois,
    # même si la note « fait » n'est pas encore arrivée sur main
    deja = {x.get("refait_depuis") for x in [*clips, *decisions.values()] if isinstance(x, dict) and x.get("refait_depuis")}
    return [{"code": c["code"], "consignes": d["a_refaire"].get("consignes", "")} for c in clips
            if (d := decisions.get(c["id"]) or {}).get("a_refaire") and not d["a_refaire"].get("fait")
            and not d["a_refaire"].get("abandonne_le") and c["code"] not in deja]


def charger_commandes() -> list:
    from .commun import DATA, lire
    from . import suspensions
    # + décisions envoyées par Clipping Studio (fichier écrit par l'appli seulement) + arrêts d'urgence
    return suspensions.commandes(DATA) + [x for f in ("commandes.json", "commandes_studio.json")
            for x in (lire(DATA / f, {"commandes": []}) or {}).get("commandes", [])]


def vrai(x) -> bool:
    return x is True   # un interrupteur n'est allumé que s'il vaut exactement true


# ------------------------------------------------------------------------------------------ 1. campagnes
def contraintes_brief(brief: str) -> tuple[list[str], list[str], list[str]]:
    """(interdits, bloquants, ambigus). « fake react interdit » est une CONTRAINTE (on n'en fait pas), pas un motif
    de refus ; « exclusivité » exigée est bloquante ; « challenge » demandé est ambigu (à examiner)."""
    b = norm(brief)
    interdits = [norm(m.group(1)) for m in re.finditer(r"((?:\w+ ){0,2}\w+) (?:interdit|interdite|interdits|proscrit)", b)]
    interdits += [norm(m.group(1)) for m in re.finditer(r"(?:pas de|aucun|aucune|sans) ((?:\w+ ){0,1}\w+)", b)]
    sans_interdits = b
    for i in interdits:
        sans_interdits = sans_interdits.replace(i, " ")
    return interdits, [], [sans_interdits]


def budget_confirme(c: dict, cid: str, memoire: dict, maintenant_utc: datetime) -> dict:
    """25/12 : un budget lu à 0 € (ou 100 % utilisé) juste après une lecture à plus de 50 % restants, sur une campagne
    toujours « en cours », est probablement une erreur de lecture (vu sur JKSN juste après la participation). Il
    n'arrête la production qu'après CONFIRMATION par une lecture suivante du site. Retourne la campagne à évaluer."""
    lu = c.get("derniere_verification") or ""
    restant, pct, total = c.get("budget_restant"), c.get("pourcentage_utilise"), c.get("budget_total") or 0
    hist = memoire.setdefault(cid, [])
    if lu and (not hist or hist[-1]["lu"] != lu):
        hist.append({"lu": lu, "restant": restant, "pct": pct})
        del hist[:-6]
    vide = (isinstance(restant, (int, float)) and restant <= 0) or (isinstance(pct, (int, float)) and pct >= 100)
    if not vide or norm(c.get("statut_site") or "") in FIN_SITE:
        return c
    avant = [h for h in hist[:-1] if isinstance(h.get("restant"), (int, float)) and total and h["restant"] > total / 2]
    zeros = [h for h in hist if h is not hist[-1] and (h.get("restant") or 0) <= 0 and h.get("restant") is not None]
    if avant and not zeros:
        try:
            recent = maintenant_utc - datetime.fromisoformat(avant[-1]["lu"].replace("Z", "+00:00")) < timedelta(hours=24)
        except ValueError:
            recent = False
        if recent:
            return {**c, "budget_restant": None, "pourcentage_utilise": None,
                    "budget_a_confirmer": f"budget lu à 0 € juste après {avant[-1]['restant']:.0f} € : à confirmer à la prochaine lecture"}
    return c


def _chemin_drive(cid: str) -> str | None:
    try:
        from .drive import chemin_depot
        return chemin_depot(cid, "").rstrip("/") + "/" if chemin_depot(cid, "") else None
    except Exception:  # noqa: BLE001
        return None


def _perf() -> dict:
    from .commun import DATA, lire
    return lire(DATA / "performances.json", {}) or {}


def comptes_utilisables(cfg: dict) -> dict:
    """25/12 : un compte dont la clé Buffer est refusée (401, contrôle fait à chaque publication) ne compte ni dans
    la capacité de publication ni dans le choix des comptes, tant que le contrôle suivant ne le voit pas réparé."""
    from .commun import DATA, lire
    etat = lire(DATA / "comptes_buffer.json", {}) or {}
    chaines = []
    for ch in cfg.get("chaines", []):
        e = etat.get(ch.get("nom")) or {}
        if ch.get("actif") and e.get("ok") is False:
            ch = {**ch, "actif": False, "buffer_erreur": e.get("erreur") or "connexion Buffer refusée"}
        chaines.append(ch)
    return {**cfg, "chaines": chaines}


def lecture_ancienne(c: dict, crit: dict, maintenant_utc: datetime) -> str:
    """02/01 : une OFFRE dont la dernière lecture réussie du site (`derniere_verification`) est trop ancienne ou
    illisible n'est jamais rejointe seule : lecture en panne, ou offre disparue de la liste, ses chiffres (budget,
    date) ne prouvent plus rien. "" si la lecture est récente. Une fiche sans ce champ (jamais écrite par la lecture
    du site) n'est pas concernée."""
    brut = c.get("derniere_verification")
    if brut is None:
        return ""
    le = _date(brut)
    limite = crit.get("lecture_max_heures", DEFAUT["criteres"]["lecture_max_heures"])
    if le is None:
        return "date de la dernière lecture du site illisible"
    age = (maintenant_utc - le).total_seconds() / 3600
    if age > float(limite):
        return f"lecture du site trop ancienne ({age:.0f} h) : offre à relire avant de la rejoindre"
    return ""


def evaluer(c: dict, crit: dict, artistes: dict, maintenant_utc: datetime, etudier: bool = False) -> dict:
    """Décision pour UNE campagne + motifs lisibles. Ne lève jamais."""
    contraintes = []
    statut, site = c.get("statut", ""), norm(c.get("statut_site") or "")
    fin = c.get("date_fin")
    jours = None
    if fin:
        try:
            jours = (date.fromisoformat(fin[:10]) - maintenant_utc.date()).days
        except ValueError:
            jours = None
    restant, pct = c.get("budget_restant"), c.get("pourcentage_utilise")
    # --- arrêt : campagne finie ou épuisée (on arrête la production, on garde le suivi)
    if statut in ("TERMINEE", "IGNOREE") or site in FIN_SITE or (jours is not None and jours < 0) \
            or (isinstance(restant, (int, float)) and restant <= 0) or (isinstance(pct, (int, float)) and pct >= 100):
        return {"decision": "ARRETER", "motifs": ["campagne clôturée, épuisée ou date passée"], "contraintes": [],
                "jours_restants": jours}
    artiste = trouver_artiste(c, artistes)
    brief = c.get("brief") or ""
    interdits, _, (libre,) = contraintes_brief(brief)
    contraintes = [f"{i} interdit" for i in interdits]
    bloquants = [m for m in crit["mots_bloquants"] if norm(m) in libre]
    ambigus = [m for m in crit["mots_ambigus"] if norm(m) in libre]
    if statut in ("REJOINTE", "CONTENUS_DISPONIBLES", "MONTAGE_EN_COURS", "EN_ATTENTE_VALIDATION", "APPROUVEE",
                  "PROGRAMMEE", "PUBLIEE", "SOUMISE", "SUIVIE"):
        if not artiste:
            return {"decision": "A_EXAMINER", "motifs": ["rejointe mais artiste inconnu de nos réglages"],
                    "contraintes": contraintes, "jours_restants": jours}
        if crit.get("artiste_avec_accord") and artiste.get("accord") is not True:
            return {"decision": "A_EXAMINER", "motifs": [f"rejointe mais pas d'accord pour {artiste.get('nom')}"],
                    "contraintes": contraintes, "jours_restants": jours, "artiste": artiste["cle"]}
        return {"decision": "PRODUIRE", "motifs": ["campagne rejointe et active"], "contraintes": contraintes,
                "jours_restants": jours, "artiste": artiste["cle"], "priorite": priorite(c, jours)}
    # --- nouvelle offre : critères
    if bloquants:
        return {"decision": "IGNORER", "motifs": [f"exigence refusée : {', '.join(bloquants)}"],
                "contraintes": contraintes, "jours_restants": jours}
    plats = [p.lower() for p in c.get("plateformes") or []]
    if plats and not any(p.lower() in plats for p in crit["plateformes"]):
        return {"decision": "IGNORER", "motifs": [f"plateformes {', '.join(c['plateformes'])} (TikTok absent)"],
                "contraintes": contraintes, "jours_restants": jours}
    rem = c.get("remuneration") or {}
    par1000 = None
    if rem.get("type") == "vues" and rem.get("montant") is not None and rem.get("pour_vues"):
        par1000 = rem["montant"] * 1000 / rem["pour_vues"]
    manque = []
    if par1000 is None:
        manque.append("rémunération illisible")
    if not isinstance(restant, (int, float)):
        manque.append("budget restant inconnu")
    if jours is None:
        manque.append("date de fin inconnue")
    if c.get("brief_complet") is not True:
        manque.append("brief pas encore lu en entier")
    if not plats:
        manque.append("plateformes inconnues")
    ancienne = lecture_ancienne(c, crit, maintenant_utc)
    if ancienne:
        manque.append(ancienne)
    if not artiste:
        manque.append("artiste absent de nos réglages")
    elif crit.get("artiste_avec_accord") and artiste.get("accord") is not True:
        manque.append(f"pas d'accord pour {artiste.get('nom')}")
    if manque or ambigus:
        return {"decision": "A_EXAMINER", "motifs": manque + [f"demande à vérifier : {m}" for m in ambigus],
                "contraintes": contraintes, "jours_restants": jours, "artiste": (artiste or {}).get("cle")}
    trop_bas = []
    if par1000 < crit["remuneration_min_par_1000"]:
        trop_bas.append(f"{par1000:.2f} €/1000 vues < {crit['remuneration_min_par_1000']}")
    if restant < crit["budget_restant_min"]:
        trop_bas.append(f"budget restant {restant:.0f} € < {crit['budget_restant_min']}")
    if isinstance(pct, (int, float)) and pct > crit["pourcentage_utilise_max"]:
        trop_bas.append(f"budget utilisé à {pct} %")
    if jours < crit["jours_restants_min"]:
        trop_bas.append(f"{jours} jour(s) restant(s)")
    if trop_bas and etudier and restant > 0:       # 31/12 : un petit budget est étudié et signalé, jamais rejoint tout seul
        return {"decision": "A_EXAMINER", "motifs": trop_bas, "contraintes": contraintes, "jours_restants": jours,
                "artiste": artiste["cle"]}
    if trop_bas:
        return {"decision": "IGNORER", "motifs": trop_bas, "contraintes": contraintes, "jours_restants": jours,
                "artiste": artiste["cle"]}
    return {"decision": "PARTICIPER", "motifs": [f"{par1000:.2f} €/1000 vues, {restant:.0f} € restants, {jours} j"],
            "contraintes": contraintes, "jours_restants": jours, "artiste": artiste["cle"], "priorite": priorite(c, jours)}


def priorite(c: dict, jours) -> float:
    """Plus c'est payé, plus il reste de budget et moins il reste de temps : plus c'est prioritaire."""
    rem = c.get("remuneration") or {}
    par1000 = (rem.get("montant") or 0) * 1000 / (rem.get("pour_vues") or 1000)
    return round(par1000 * min(c.get("budget_restant") or 0, 2000) / 100 + (5 / max(jours or 30, 1)), 3)


def trouver_artiste(c: dict, artistes: dict) -> dict | None:
    brut = norm(c.get("artiste_ou_streamer") or c.get("titre", "").split(" - ")[0])
    principal = re.split(r" (?:ft|feat|featuring|x|et) | & ", brut)[0].strip()
    for a in artistes.values():
        noms = {norm(a.get("nom", "")), norm(a.get("cle", "")), norm(a.get("nom", "")).replace(" ", "")}
        if principal in noms or principal.replace(" ", "") in noms or norm(a.get("nom", "")) == principal:
            return a
    from . import fiches_artistes              # 3.2 : autre écriture du même artiste (tiret, accent, « feat. ») ou alias de sa fiche
    vus = {simplifier(principal), simplifier(fiches_artistes.analyser(c)["principal"])} - {""}
    for a in artistes.values():
        if vus & {simplifier(x) for x in (a.get("nom"), a.get("cle"), *(a.get("alias") or []))}:
            return a
    return None


def artiste_auto(c: dict, accord: dict) -> dict | None:
    """Artiste d'une campagne absent des réglages, créé grâce à l'accord GÉNÉRAL du propriétaire
    (config → accords_artistes.tous = true, 23/12 : « j'ai l'autorisation de tous les artistes »)."""
    if not (accord or {}).get("tous") is True:
        return None
    brut = (c.get("artiste_ou_streamer") or c.get("titre", "").split(" - ")[0]).strip()
    nom = re.split(r" (?:ft|feat|featuring|x|et) | & ", brut, flags=re.I)[0].strip()
    from . import fiches_artistes              # 3.2 : même lecture du titre que les fiches (« A feat. B », « A, B »)
    nom = fiches_artistes.analyser(c)["principal"] or nom
    cle = re.sub(r"[^a-z0-9]", "", norm(nom))
    if not cle or len(cle) > 30:
        return None
    return {"cle": cle, "nom": nom.title() if nom.isupper() else nom, "tiktok": "", "accord": True,
            "accord_note": f"accord général du propriétaire (accords_artistes.tous) — ajouté seul le "
                           f"{date.today():%d/%m/%Y} pour la campagne « {c.get('titre', '')} »",
            "contenu_de_marque": False, "hashtags": "", "ajoute_par": "agence"}


def liens_campagne(c: dict) -> list[str]:
    return [r.get("url") or r.get("lien") for r in c.get("ressources") or [] if isinstance(r, dict)
            and (r.get("url") or r.get("lien"))]


def titre_morceau(c: dict) -> str:
    t = c.get("titre") or ""
    return t.split(" - ", 1)[1].strip() if " - " in t else t


# ------------------------------------------------------------------------------------------ 2. production
def meme_titre(a: str, b: str) -> bool:
    """« COLOMBE » = « Colombe (feat. Invite) » : on compare le titre sans les invités ni les parenthèses."""
    nettoie = lambda t: norm(re.split(r"[(\[]| feat| ft", t or "", flags=re.I)[0])  # noqa: E731
    x, y = nettoie(a), nettoie(b)
    return bool(x and y) and (x == y or x in y or y in x)


def clips_campagne(clips: list[dict], cle: str, titre: str) -> list[dict]:
    return [x for x in clips if x.get("artiste") == cle and meme_titre(x.get("titre_son", ""), titre)]


def etat_clip(c: dict, decisions: dict) -> str:
    d = decisions.get(c["id"], {})
    if c.get("essai") or c.get("demo"):
        return "essai"                          # démonstration (identité visuelle) : hors stock, jamais planifiée
    if d.get("statut") == "rejete" or d.get("opposition") or c.get("ecartee"):
        return "refusee"                        # écartée par le contrôle qualité : ne compte pas, on en refait une
    if d.get("buffer") or d.get("statut") == "publie":
        return "publiee"
    if d.get("statut") == "manuel":            # postée à la main par le propriétaire
        return "publiee"
    if (d.get("statut") in {"remplace", "remplacee", "bloque", "refuse", "archive"}
            or d.get("note_archivage") or c.get("remplacee_par") or c.get("nudite")
            or c.get("visuels_autorises") is False or c.get("quasi_doublon")
            or (isinstance(d.get("a_refaire"), dict) and d["a_refaire"].get("fait"))):
        return "refusee"
    v = c.get("video") or {}
    if c.get("fichier") and (not v or v.get("type") == "supprime") and not d.get("prevu_le"):
        return "sans_fichier"                  # fichier perdu (montage d'une ancienne session) : ne compte pas en stock
    if d.get("prevu_le"):
        return "programmee"
    return "prete"


TYPES_BASE = {"tiktok", "teaser", "autre", "clip_officiel", "exclusif", "bibliotheque_2424"}


def audio_campagne(medias, cid, cle, titre, sons):
    """Master déjà fourni et indexé, même si son nom ne contient pas le titre."""
    choix = set()
    if not norm(titre):
        return ""
    for f in (medias.get("medias") or {}).values():
        qc = f.get("qualite") or {}
        if (cid not in (f.get("campagnes") or []) or simplifier(f.get("artiste")) != simplifier(cle)
                or f.get("type") not in ("master_audio", "audio")
                or norm(f.get("titre") or "") != norm(titre)
                or f.get("statut") != "QUALITE_VERIFIEE" or qc.get("ok") is not True
                or not qc.get("audio") or qc.get("video") or f.get("son") is False
                or f.get("autorisation") in (None, "", "inconnue")):
            continue
        for e in f.get("emplacements") or []:
            nom = e.removeprefix("release:sons/")
            if (nom != e and nom in sons and nom.startswith(cle + "_")
                    and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._ -]*[.](?:wav|mp3|m4a|flac)", nom, re.I)
                    and not recuperation.alertes_version(nom, titre)):
                choix.add((f["type"] != "master_audio", nom))
    meilleurs = [n for rang, n in choix if rang == min(choix)[0]]
    return meilleurs[0] if len(meilleurs) == 1 else ""


def video_de_campagne(medias: dict, cid: str, cle: str, titre: str = "", assets=None, deja=None, exclues=None,
                      types=None) -> str:
    """Vérifier le lien campagne, la piste audio, la banque et la version avant le mode base.
    `exclues` : sources dont une vidéo a déjà été bloquée (nudité) — jamais reprises comme base."""
    candidats = []
    for f in (medias.get("medias") or {}).values():
        if cid not in (f.get("campagnes") or []) or simplifier(f.get("artiste")) != simplifier(cle) or f.get("type") not in (types or TYPES_BASE):
            continue
        qc = f.get("qualite") or {}
        if f.get("son") is False or not qc.get("audio") or not qc.get("video") or qc.get("ok") is not True:
            continue
        if f.get("type") == "bibliotheque_2424" and f.get("classe_bibliotheque") != "a_habiller":
            continue        # son modifié (speed up / slowed) ou inutilisable : jamais comme base
        if f.get("type") == "bibliotheque_2424" and not rallonge.a_rallonger_ou_assez(f.get("duree") or 0, 30):
            continue        # plus de 12 s manquantes : la rallonge lifestyle ne suffit pas, il faut le son complet
        if f.get("statut") != "QUALITE_VERIFIEE" or f.get("autorisation", "inconnue") in (None, "", "inconnue"):
            continue
        if titre and (not norm(titre) or norm(f.get("titre")) != norm(titre)):
            continue
        for e in f.get("emplacements") or []:
            tag, _, nom = e.removeprefix("release:").partition("/")
            if not e.startswith("release:") or tag not in ("entrees", "banque-" + cle):
                continue
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._ -]*[.](?:mp4|mov|m4v|webm)", nom, re.I):
                continue
            if tag != "entrees" and not nom.lower().startswith(cle.lower() + "_"):
                continue
            if nom in (exclues or ()):
                continue
            if assets is not None and nom not in assets.get(tag, []):
                continue
            if assets is not None and any(nom in assets.get(t, []) for t in ("sons", "entrees") if t != tag):
                continue
            if not recuperation.alertes_version(nom, titre):
                candidats.append(((deja or {}).get(nom, 0), -(f.get("duree") or 0), nom))
    return min(candidats)[2] if candidats else ""


def _bloquees(clips, cle):
    """Sources dont une vidéo a été bloquée pour nudité : jamais reprises."""
    return {x["source"] for x in clips if x.get("artiste") == cle and x.get("source") and x.get("nudite")}


def _assets_ou_sons(assets, sons):
    return assets if assets is not None else {"sons": list(sons)}


def videos_campagne(medias: dict, cid: str, cle: str, exclues=()) -> list[str]:
    """Toutes les vidéos vérifiées rattachées à la campagne (TikTok, teaser, clip), quelle que soit leur durée."""
    out = []
    for f in (medias.get("medias") or {}).values():
        qc = f.get("qualite") or {}
        if (cid not in (f.get("campagnes") or []) or simplifier(f.get("artiste")) != simplifier(cle) or f.get("type") not in TYPES_BASE
                or qc.get("ok") is not True or not qc.get("video") or f.get("statut") != "QUALITE_VERIFIEE"):
            continue
        for e in f.get("emplacements") or []:
            nom = e.rsplit("/", 1)[-1]
            if e.startswith("release:") and nom not in exclues and not recuperation.alertes_version(nom, ""):
                out.append(nom)
    return sorted(set(out))


FINS_RATEES = {"cancelled", "failure", "timed_out", "startup_failure"}


def interrompus(actifs: dict, statut_run, clips: list[dict] | None = None, echecs: list | None = None) -> list[str]:
    """Montages lancés dont le passage GitHub s'est arrêté (annulé, en échec) ou terminé avec moins de vidéos
    conformes que demandé : retirés des « en cours » pour que les variantes MANQUANTES soient relancées tout de suite
    (les vidéos déjà faites sont comptées : pas de doublon). `statut_run(run_id)` → (status, conclusion)."""
    out = []
    for cid, v in list(actifs.items()):
        pistes = v.get("pistes")
        for piste, x in list((pistes or {"": v}).items()):
            rid = x.get("run_id")
            if not rid:
                continue
            try:                                        # piste relancée : tous ses passages doivent être terminés
                etats = [statut_run(r) for r in (x.get("run_ids") or [rid])]
            except Exception:  # noqa: BLE001 — GitHub injoignable : on garde l'ancien délai (3 h)
                continue
            if any(status != "completed" for status, _ in etats):
                continue
            conclusion = next((c for _, c in etats if c in FINS_RATEES), etats[-1][1])
            seul = {cid: {**v, "pistes": {piste: x}} if pistes else v}
            court = conclusion == "success" and production.bilan_lancements(seul, clips or []).get(cid, {}).get("restant", 0) > 0
            if conclusion in FINS_RATEES or court:
                if pistes:
                    pistes.pop(piste)
                    v["nb"] = sum(int(y.get("nb") or 0) for y in pistes.values())
                    if not pistes:
                        actifs.pop(cid)
                else:
                    actifs.pop(cid)
                if echecs is not None and conclusion in FINS_RATEES - {"cancelled"}:
                    echecs.append({"id": str(rid), "artiste": x.get("artiste", ""), "titre": x.get("titre", ""),
                                   "source": x.get("source", ""), "cause": f"passage GitHub arrêté ({conclusion})"})
                out.append(f"{cid}{'/' + piste if piste else ''}:{conclusion}{' (incomplet)' if court else ''}")
    return out


def noter_lancement(actifs, job, instant, run_id=None):
    cid = job["campagne"]
    entree = {"lance_le": instant.isoformat(timespec="seconds"), "nb": job["nb"],
              "artiste": job.get("artiste", ""), "titre": job.get("titre", "")}
    for k in ("compte", "source", "demande"):
        if job.get(k):
            entree[k] = job[k]
    if run_id:
        entree["run_id"] = run_id
    if job.get("projet"):
        pistes = actifs.get(cid, {}).get("pistes", {}).copy()
        cle = strategie.norm(job["titre"]) + (f" {job['compte']}" if job.get("par_compte") else "")
        piste, ancien = entree.copy(), pistes.get(cle)
        if ancien:
            # 01/01 : même morceau relancé sur le même compte → on ADDITIONNE. Remplacer l'entrée faisait disparaître du
            # calcul les vidéos encore en fabrication, qui étaient alors commandées une seconde fois.
            piste = {**ancien, **entree, "nb": int(ancien.get("nb") or 0) + int(job["nb"]),
                     "lance_le": min(ancien.get("lance_le") or entree["lance_le"], entree["lance_le"]),   # compte depuis le 1er lancement
                     "relance_le": entree["lance_le"]}
            for k, liste in (("run_id", "run_ids"), ("demande", "demandes")):
                vus = list(ancien.get(liste) or ([ancien[k]] if ancien.get(k) else [])) + ([entree[k]] if entree.get(k) else [])
                if vus:
                    piste[liste] = list(dict.fromkeys(vus))
        pistes[cle] = piste
        entree.update(pistes=pistes, nb=sum(x["nb"] for x in pistes.values()))
    actifs[cid] = entree


def montages_actifs(etat, instant):
    def recent(x):
        return instant - datetime.fromisoformat(x.get("relance_le") or x["lance_le"]) < timedelta(hours=3)   # dernier lancement
    actifs = {}
    for cid, v in etat.items():
        if not v.get("pistes"):
            if recent(v):
                actifs[cid] = v
            continue
        pistes = {k: x for k, x in v["pistes"].items() if recent(x)}
        if pistes:
            actifs[cid] = {**v, "pistes": pistes, "nb": sum(x["nb"] for x in pistes.values())}
    return actifs


class TracklistFiable:
    """Tracklist officielle d'un album avec RÉESSAIS (25/12) : plusieurs essais espacés à chaque passage, la dernière
    liste trouvée est gardée et resservie si le site est momentanément injoignable, et tant qu'elle n'a jamais été
    obtenue on ne demande AUCUN fichier au propriétaire avant `passages_avant_demande` passages en échec."""

    def __init__(self, source, memoire: dict, instant: datetime, essais: int = 3, pause=None,
                 passages_avant_demande: int = 3):
        import time
        self.source, self.memoire, self.instant = source, memoire, instant.isoformat(timespec="seconds")
        self.essais, self.pause = essais, pause if pause is not None else time.sleep
        self.seuil, self.cid = passages_avant_demande, None

    def __call__(self, artistes: str, projet: str) -> list[str]:
        m = self.memoire.setdefault(self.cid or f"{artistes}|{projet}", {"echecs": 0})
        erreur = None
        for k in range(self.essais):
            try:
                titres = self.source(artistes, projet)
                if titres:
                    m.update(titres=titres, le=self.instant, echecs=0, erreur=None)
                    return titres
                erreur = "liste vide"
            except Exception as e:  # noqa: BLE001
                erreur = str(e)[:200]
            if k + 1 < self.essais:
                self.pause(10 * (k + 1))
        if m.get("passage") != self.instant:          # un échec compté par passage, pas par appel
            m["echecs"] = m.get("echecs", 0) + 1
            m["passage"] = self.instant
        m["erreur"] = erreur
        if m.get("titres"):
            return m["titres"]                        # dernière liste connue
        raise LookupError(erreur or "tracklist indisponible")

    def attendre(self, cid: str) -> bool:
        """True tant qu'il faut réessayer plus tard au lieu de demander des fichiers."""
        m = self.memoire.get(cid) or {}
        return not m.get("titres") and 0 < m.get("echecs", 0) < self.seuil


def etat_stock(c, decisions):
    """Sépare l'état historique du nombre de variantes utilisables. Ne change aucune décision."""
    etat = etat_clip(c, decisions)
    if etat != "prete":
        return etat
    d = decisions.get(c["id"], {})
    reprise = d.get("a_refaire")
    if (d.get("verification_requise") or d.get("bloque") or
            (isinstance(reprise, dict) and not reprise.get("abandonne_le"))):
        return "suspendue"
    if c.get("nudite_doute") and not d.get("nudite_ok"):
        return "suspendue"
    if (c.get("video") or {}).get("type") != "release":
        return "sans_fichier"
    if c.get("fichier") and not c.get("duree_libre"):
        try:
            if not 30 <= float(c.get("duree")) <= 45:
                return "hors_duree"
        except (ValueError, TypeError):
            return "hors_duree"
    return etat


def stock_campagne(clips, decisions, cid, cle, titres):
    """Ne pas emprunter le stock d'un autre album du même artiste."""
    return [x for x in clips if x.get("artiste") == cle
            and decisions.get(x["id"], {}).get("campagne") in (None, "", cid)
            and any(meme_titre(x.get("titre_son", ""), t) for t in titres)]


def filtrer_attentes(jobs, evals, clips, decisions, base):
    """Les jobs sont recalculés à chaque cycle. Aucune relance directe depuis Studio."""
    from . import paroles_verifiees as pv
    libres = []
    for j in jobs:
        cid = j["campagne"]
        cle = pv.cle(j["artiste"], j["titre"], Path(j["source"]).name)
        attendre = set()
        for c in clips:
            if c.get("paroles_cle") != cle or not c.get("paroles_a_verifier"):
                continue
            d = decisions.get(c["id"], {})
            if d.get("campagne") != cid or etat_stock(c, decisions) != "prete":
                continue
            if d.get("statut", c.get("statut", "en_attente")) not in ("attente", "en_attente"):
                continue
            if not c.get("paroles_mots") or not c.get("fin") or c.get("debut") is None:
                continue
            if not pv.mots_valides(cle, c["debut"], c["fin"], base=base):
                attendre.add((c["debut"], c["fin"]))
        if attendre:
            ev = evals[cid]
            ev["statut_production"] = "EN_ATTENTE_VALIDATION_PAROLES"
            ev.setdefault("motifs", []).append(f"{len(attendre)} passage(s) à relire dans Studio")
        else:
            libres.append(j)
    return libres


def besoins(evals: dict, campagnes: dict, clips: list[dict], decisions: dict, en_cours: dict, a: dict,
            sons: list[str], banque: dict | None = None, stats_titres: dict | None = None,
            medias: dict | None = None, tracklist=None, resoudre=None, assets=None) -> list[dict]:
    """Montages à lancer, par ordre de priorité. Une campagne sans son disponible est signalée et les autres
    continuent. `en_cours` : montages lancés et pas encore arrivés (clé = campagne)."""
    jobs = []
    for cid, ev in sorted(evals.items(), key=lambda x: -(x[1].get("priorite") or 0)):
        if ev["decision"] != "PRODUIRE" or cid in a["campagnes_en_pause"]:
            continue
        c = campagnes[cid]
        cle, titre = ev["artiste"], titre_morceau(c)
        typ = strategie.type_campagne(c)
        ev["type"] = typ["type"]
        projet = typ["type"] in ("album", "ep", "mixtape")
        if cid in en_cours and not (projet and (en_cours[cid] or {}).get("pistes")):
            ev["statut_production"] = production.EN_PRODUCTION
            continue
        if projet:
            reserves = set(en_cours.get(cid, {}).get("pistes", {}))
            # projet complet : plusieurs morceaux, volume adapté au budget / aux jours / aux performances
            faits = {}
            for x in clips:
                if (x.get("artiste") == cle and decisions.get(x["id"], {}).get("campagne") in (None, "", cid)
                        and etat_stock(x, decisions) in ("prete", "programmee", "publiee")):   # refusées / essais : non comptés
                    k = strategie.norm(re.split(r"[(\[]| feat| ft", x.get("titre_son") or "", flags=re.I)[0])
                    faits[k] = faits.get(k, 0) + 1
            def source_album(banque_sons, artiste, morceau):
                return (audio_campagne(medias or {}, cid, artiste, morceau, banque_sons)
                        or trouver_son(banque_sons, artiste, morceau)
                        or video_de_campagne(medias or {}, cid, artiste, morceau, assets))
            if isinstance(tracklist, TracklistFiable):
                tracklist.cid = cid
            pl = strategie.plan(c, cle, sons, banque or {}, faits, date.today(), source_album,
                                stats=(stats_titres or {}).get(cle), tracklist=tracklist, resoudre=resoudre)
            ev["morceaux"] = [m["titre"] for m in pl["morceaux"]]
            if not pl["morceaux"]:
                ev["bloque"] = "liste des morceaux indisponible et aucun titre explicite"
            a_faire = list(pl["a_faire"])
            if not a_faire:
                # volume initial atteint : on ENTRETIENT un stock de vidéos prêtes (comme pour un single), sur le
                # morceau prêt le moins travaillé (le brief d'abord) — production continue tant que la campagne vit
                pretes = sum(etat_stock(x, decisions) == "prete" for x in stock_campagne(
                    clips, decisions, cid, cle, ev["morceaux"]))
                manque_stock = a["stock_min"] - pretes
                prets = [m for m in pl["morceaux"]
                         if strategie.matiere(cle, m["titre"], sons, banque or {}, source_album)["pret"]]
                if manque_stock > 0 and prets:
                    m = min(prets, key=lambda m: ((m.get("priorite") or 0) < 90,
                                                  faits.get(strategie.norm(m["titre"]), 0)))
                    a_faire = [{**m, "nb": min(4, manque_stock),
                                "matiere": strategie.matiere(cle, m["titre"], sons, banque or {}, source_album)}]
                elif manque_stock <= 0:
                    ev.setdefault("motifs", []).append(f"{pretes} vidéo(s) prête(s) en attente de validation")
            for m in pl["attentes"] + a_faire:
                if not m["matiere"]["pret"]:
                    ev.setdefault("motifs", []).append(f"« {m['titre']} » : {' et '.join(m['matiere']['manque'])} manquant(s)")
                    # album : les titres prêts partent tout de suite, les manquants sont REGROUPÉS dans une demande
                    ev.setdefault("inventaires", []).append({
                        "titre": m["titre"], "demande": m.get("nb", 1), "audio": None, "audio_trop_courts": [],
                        "manque": [{"son": "audio"}.get(x, x) for x in m["matiere"]["manque"]],
                        "images": {"artiste": m["matiere"]["images_artiste"], "campagne": 0,
                                   "lifestyle": m["matiere"]["images_lifestyle"]}})
                    continue
                ev.setdefault("inventaires", []).append({"titre": m["titre"], "demande": m.get("nb", 1), "manque": [],
                                                         "audio": {"fichier": m["matiere"]["son"]},
                                                         "audio_trop_courts": [], "images": {}})
                piste = strategie.norm(m["titre"])
                if piste in reserves:
                    continue
                reserves.add(piste)
                d = len(clips_campagne(clips, cle, m["titre"]))
                jobs.append({"projet": True, "campagne": cid, "artiste": cle, "titre": m["titre"], "source": m["matiere"]["son"],
                             "mode": "son" if m["matiere"]["son"] in sons else "base",
                             "nb": m["nb"], "contraintes": ev.get("contraintes", []), "deja": d,
                             "options": options_variantes(d, ev.get("contraintes", []))})
            continue
        deja = clips_campagne(clips, cle, titre)
        etats = [etat_stock(x, decisions) for x in stock_campagne(deja, decisions, cid, cle, [titre])]
        ev["stock"] = {k: etats.count(k) for k in sorted(set(etats))}
        utiles = [e for e in etats if e in ("prete", "programmee", "publiee")]
        if len(utiles) < a["variantes_initiales"]:
            n = a["variantes_initiales"] - len(utiles)
        elif etats.count("prete") < a["stock_min"]:
            n = a["stock_min"] - etats.count("prete")
        else:
            n = 0
        if typ["type"] in ("interview", "promo", "streamer"):
            # la matière est la VIDÉO elle-même (émission, interview, live) : son et images viennent du même fichier
            base = video_de_campagne(medias or {}, cid, cle, assets=assets, exclues=_bloquees(clips, cle))
            if not base:
                ev.setdefault("motifs", []).append("vidéo de l'émission / de l'artiste absente de nos banques")
                ev["bloque"] = "vidéo manquante (brief à lire)" if not c.get("brief") else "vidéo manquante"
                ev["statut_production"] = production.EN_ATTENTE_VIDEO_ARTISTE
                # 25/12 : la demande de fichiers doit partir aussi pour ce type de campagne (vidéo avec son)
                ev["inventaire"] = {"titre": titre, "demande": n, "manque": ["audio", "images"], "video_avec_son": True,
                                    "audio": None, "audio_trop_courts": [], "images": {}}
                continue
            inv = {"audio": {"fichier": base, "nature": "video_avec_son"}, "reference": "", "possibles": n,
                   "statut": production.PRET_PRODUCTION, "manque": [], "demande": n, "titre": titre,
                   "images": {}, "audio_trop_courts": []}
        else:
            # INVENTAIRE (25/12) : son continu ≥ 30 s et images comptés séparément ; une vidéo courte de la campagne
            # (TikTok d'annonce) ne sert que d'images et de référence, jamais de son raccourci
            inv = production.inventaire(
                cle, titre, assets=_assets_ou_sons(assets, sons), medias=medias, banque=banque,
                audio_master=audio_campagne(medias or {}, cid, cle, titre, sons),
                campagne_videos=videos_campagne(medias or {}, cid, cle, _bloquees(clips, cle)), demande=max(n, 1))
        if inv["statut"] in (production.EN_ATTENTE_AUDIO_COMPLET, production.EN_ATTENTE_AUDIO_ET_VIDEO):
            # 25/12 : vidéo officielle de la bibliothèque 2424 (sans sous-titres, avec le son du titre) → mode base,
            # en attendant le son complet ; jamais une version au son modifié (speed up / slowed)
            # une vidéo différente à chaque montage (la moins utilisée d'abord) : deux variantes d'une même base
            # de 30 s se ressemblent trop et sont écartées par le contrôle qualité (M0115 / M0116, 25/12)
            usage: dict = {}
            for x in clips or []:
                if x.get("artiste") == cle and x.get("source"):
                    usage[x["source"]] = usage.get(x["source"], 0) + 1
            base = video_de_campagne(medias or {}, cid, cle, assets=assets, exclues=_bloquees(clips, cle),
                                     types={"bibliotheque_2424"}, deja=usage)
            if base:
                inv = {"audio": {"fichier": base, "nature": "video_avec_son"}, "reference": "", "possibles": n,
                       "statut": production.PRET_PRODUCTION, "manque": [], "demande": n, "titre": titre,
                       "images": {}, "audio_trop_courts": [], "source": "bibliotheque_2424", "une_par_base": True}
        ev["inventaire"] = inv
        if inv["statut"] in (production.EN_ATTENTE_AUDIO_COMPLET, production.EN_ATTENTE_AUDIO_ET_VIDEO,
                             production.EN_ATTENTE_VIDEO_ARTISTE):
            ev["statut_production"] = inv["statut"]
            ev.setdefault("motifs", []).append(
                {"audio": "son complet (≥ 30 s continu) introuvable : récupération en attente",
                 "images": "images de l'artiste insuffisantes"}.get(inv["manque"][0], inv["statut"]))
            ev["bloque"] = "son manquant" if "audio" in inv["manque"] else "images manquantes"
            continue
        if cid in en_cours:
            ev["statut_production"] = production.EN_PRODUCTION
            continue
        if not n:
            ev["statut_production"] = production.EN_ATTENTE_VALIDATION
            continue
        nb = 1 if inv.get("une_par_base") else min(n, 4, inv["possibles"] or n)
        ev["statut_production"] = production.PRODUCTION_PARTIELLE if nb < n else production.PRET_PRODUCTION
        if nb < n:
            ev.setdefault("motifs", []).append(f"matière pour {nb} variante(s) sur {n} : images supplémentaires recherchées")
        jobs.append({"campagne": cid, "artiste": cle, "titre": titre, "source": inv["audio"]["fichier"], "nb": nb,
                     "mode": production.mode_montage(inv), "duree": duree_cible(),
                     "contraintes": ev.get("contraintes", []), "deja": len(deja),
                     "options": production.options_job(inv, ambiance(len(deja)))})
    return jobs[: a["montages_max_par_passage"]]


AMBIANCES = ["nuit,ville", "luxe,voiture", "rue,quartier", "studio,scene", "soleil,plage", "pluie,neon"]
PREFS: dict = {}          # préférences apprises des statistiques (performances.preferences), posées par main()


def ambiance(deja: int) -> str:
    """Rotation des ambiances ; quand les chiffres en désignent de meilleures, une variante sur deux les reprend
    (les autres continuent d'explorer, pour ne pas tout miser sur un seul style)."""
    bonnes = [x for x in PREFS.get("ambiances") or [] if x in AMBIANCES]
    if bonnes and deja % 2 == 0:
        return bonnes[(deja // 2) % len(bonnes)]
    return AMBIANCES[deja % len(AMBIANCES)]


def duree_cible() -> str:
    """30–45 s ; resserrée autour de la tranche qui marche le mieux quand elle est prouvée (reste dans 30–45)."""
    t = PREFS.get("duree")
    if t and re.fullmatch(r"\d+-\d+", t):
        lo, hi = (int(x) for x in t.split("-"))
        lo, hi = max(production.DUREE_MIN, lo - 1), min(production.DUREE_MAX, hi + 2)
        if hi - lo >= 5:
            return f"{lo}-{hi}"
    return f"{production.DUREE_MIN}-{production.DUREE_MAX}"


def rattacher_v2(evals, campagnes, clips, decisions, listes, reg, lancees, inventaire) -> list[tuple]:
    """Chef V2 : chaque nouvelle vidéo rejoint la campagne qui l'a demandée, avec le compte de son montage.
    Album : seulement les vidéos demandées POUR cette campagne et de titre certain (jamais les anciennes)."""
    from . import albums, variantes
    out = []
    for cid, ev in evals.items():
        if ev["decision"] != "PRODUIRE":
            continue
        parente = {c.get("code"): decisions.get(c["id"], {}).get("campagne") for c in clips}
        camp = lambda c: decisions.get(c["id"], {}).get("campagne")  # noqa: E731
        # une correction garde la campagne de la vidéo qu'elle corrige, même à travers un essai intermédiaire
        heritee = lambda c: next((parente[x] for x in sorted(variantes.lignee(c, clips), reverse=True) if parente.get(x)), None)  # noqa: E731
        siennes = [c for c in clips if not (c.get("essai") and not camp(c))
                   and (camp(c) or lancees.get(c.get("demande")) or heritee(c)) == cid
                   and (cid not in listes or albums.rapprocher(c, decisions.get(c["id"], {}), campagnes[cid], cid,
                                                              listes[cid], reg)["niveau"] == "certain")]
        if cid not in listes:          # campagne d'UN morceau : une vidéo montée pour un compte précis, au titre exact
            siennes += [c for c in clips_campagne(clips, ev["artiste"], titre_morceau(campagnes[cid]))
                        if c.get("compte_cible") and c.get("demande") and not camp(c) and c not in siennes]
        for c in siennes:
            d = decisions.setdefault(c["id"], {})
            d.setdefault("campagne", cid)
            if inventaire["videos"][c["code"]]["etat"] in ("reference", "essai", "archive", "opposition", "ecartee",
                                                           "conflit_compte", "doublon"):
                continue
            if c.get("compte_cible") and not d.get("chaine_prevue"):
                d["chaine_prevue"] = c["compte_cible"]
                out.append((c["code"], c["compte_cible"]))
    return out


def deja_livree(j: dict, clips: list[dict], videos: dict) -> bool:
    """Garde-fou : une demande identique dont toutes les vidéos existent (et n'ont pas été refusées) n'est jamais relancée."""
    ident = identifiant_demande(j)
    vivantes = [c for c in clips if c.get("demande") == ident
                and videos.get(c["code"], {}).get("etat") not in ("opposition", "ecartee", "archive", "sans_fichier")]
    return len(vivantes) >= int(j.get("nb") or 1)


def identifiant_demande(j: dict) -> str:
    """28/12 : identifiant UNIQUE d'une demande de montage (campagne, morceau, compte, numéro de variante, concept,
    version). Deux demandes strictement identiques sont bloquées par le contrôle des doublons ; des variantes
    différentes d'un même morceau ne le sont jamais."""
    import hashlib
    deja, nb = int(j.get("deja") or 0), int(j.get("nb") or 1)
    variantes = f"v{deja + 1}" + (f"-{deja + nb}" if nb > 1 else "")
    champs = [j.get("campagne", ""), norm(j.get("titre", "")), j.get("compte", ""), variantes,
              j.get("concept", "") or (j.get("options") or "").strip(), str(j.get("version", 1))]
    return f"{variantes}-" + hashlib.sha1("|".join(map(str, champs)).encode()).hexdigest()[:10]


def options_variantes(deja: int, contraintes: list[str]) -> str:
    """Montage différent à chaque lancement : on fait tourner les ambiances lifestyle (le passage est choisi par
    le programme : imposé > campagne > TikTok > meilleur > refrain ; la 1re image est toujours différente)."""
    tags = AMBIANCES[deja % len(AMBIANCES)]
    return f"--tags {tags}"


def trouver_son(sons: list[str], cle: str, titre: str) -> str:
    """Fichier du morceau dans « sons » (de préférence) ou « entrees » (clip dont on prend le son) :
    <cle>_<titre>.<ext>. Les sons passent avant les vidéos."""
    ok = [s for s in sons if Path(s).stem.lower().startswith(cle + "_")
          and norm(titre) and norm(Path(s).stem.split("_", 1)[1]) == norm(titre)]
    ok.sort(key=lambda s: Path(s).suffix.lower() not in (".mp3", ".wav", ".m4a", ".flac", ".aac"))
    return ok[0] if ok else ""


# ------------------------------------------------------------------------------------------ 3. comptes
def proposer_horaire(c: dict, chaine: dict, decisions: dict, apres: datetime, tz, jours: int = 21) -> str | None:
    """Prochain créneau libre du compte (heures « HH:MM » du compte, heure de France) : jamais deux vidéos sur le
    même créneau, jamais le même son deux fois le même jour. Ce n'est qu'une PROPOSITION affichée dans la salle et
    la notification : la programmation réelle reste faite par la publication, après validation."""
    pris, sons = set(), {}
    for d in decisions.values():
        if d.get("statut") in ("rejete",):
            continue
        q = d.get("prevu_le") if d.get("chaine") == chaine["nom"] else \
            d.get("horaire_propose") if d.get("chaine_prevue") == chaine["nom"] else None
        if q:
            t = datetime.fromisoformat(q).astimezone(tz)
            pris.add(t.replace(second=0, microsecond=0))
            sons.setdefault(t.date(), set()).add(d.get("son") or "")
    son = f"{c['artiste']}/{c.get('titre_son', '')}"
    heures = [str(h) if ":" in str(h) else f"{int(h):02d}:00" for h in chaine.get("heures") or HEURES_DEFAUT]
    debut = apres.astimezone(tz) + timedelta(hours=2)
    for k in range(jours):
        jour = debut.date() + timedelta(days=k)
        if son in sons.get(jour, set()):
            continue
        rang = {h: i for i, h in enumerate((PREFS.get("heures") or {}).get(chaine["nom"], []))}
        for h in sorted(heures, key=lambda h: (rang.get(h, 99), h)):
            hh, mm = (int(x) for x in h.split(":"))
            t = datetime(jour.year, jour.month, jour.day, hh, mm, tzinfo=tz)
            if t > debut and t not in pris:
                return t.astimezone(timezone.utc).isoformat(timespec="seconds")
    return None


def choisir_compte(c: dict, chaines: list[dict], decisions: dict, campagne: str, jour: date, tz,
                   a: dict, stats: dict | None = None) -> str | None:
    """Compte TikTok pour une vidéo : charge du jour, diversité (pas le même morceau deux fois le même jour sur un
    compte, artistes variés), thème du compte, performances passées de l'artiste sur le compte."""
    meilleurs = []
    for ch in chaines:
        if not ch.get("actif") or ch["nom"] in a["comptes_en_pause"]:
            continue
        cible = str(c.get("compte_cible") or controles.compte_du_style(c)).lower().lstrip("@")
        if cible and cible != ch["nom"].lower().lstrip("@"):
            continue                              # montée pour un compte précis : jamais proposée à l'autre
        du_jour = [d for d in decisions.values() if d.get("chaine") == ch["nom"] and d.get("prevu_le")
                   and datetime.fromisoformat(d["prevu_le"]).astimezone(tz).date() == jour]
        cap = min(ch.get("par_jour", a["par_compte_par_jour"]), a["par_compte_par_jour"])
        if len(du_jour) >= cap:
            continue
        son = f"{c['artiste']}/{c.get('titre_son', '')}"
        if any(d.get("son") == son for d in du_jour):
            continue
        # vidéos déjà attribuées à ce compte mais pas encore planifiées : elles comptent dans la charge
        reservees = [d for d in decisions.values() if d.get("chaine_prevue") == ch["nom"] and not d.get("prevu_le")
                     and d.get("statut") not in ("rejete", "publie")]
        score = len(du_jour) * 1.0 + len(reservees) / max(cap, 1)
        score += 0.7 * sum(1 for d in du_jour if str(d.get("son", "")).startswith(c["artiste"] + "/"))
        score += 0.5 * sum(1 for d in du_jour if d.get("campagne") == campagne)
        themes = [norm(t) for t in ch.get("themes", [])]
        if themes and not any(t in norm(" ".join(c.get("tags_ambiance", []) + [c.get("artiste", "")])) for t in themes):
            score += 0.3
        perf = ((stats or {}).get(ch["nom"], {}) or {}).get(c["artiste"])
        if perf:
            score -= min(perf / 10000, 1.0)   # l'artiste marche bien sur ce compte
        meilleurs.append((score, ch["nom"]))
    return min(meilleurs)[1] if meilleurs else None


def attribuer_comptes(jobs, evals, cfg, clips, decisions, campagnes, a, en_cours, etats=None) -> list[dict]:
    """31/12 : le compte est choisi AVANT le montage (il décide de l'écriture : rose Bon4, orange Bon1). Priorité au
    compte qui a le moins ce morceau, puis le moins de titres et de vidéos en réserve. Un montage sans compte possible
    n'est pas lancé. Les variantes d'un morceau sont partagées entre les comptes, un compte par passage."""
    if not cfg.get("chaines"):
        return jobs                        # aucun compte configuré : rien à attribuer
    ouverts = [ch["nom"] for ch in cfg.get("chaines", []) if ch.get("actif") and ch["nom"] not in a["comptes_en_pause"]]
    reserve = {n: [] for n in ouverts}
    for c in clips:
        d = decisions.get(c["id"], {})
        style = controles.compte_du_style(c, cfg)
        nom = d.get("chaine") or d.get("chaine_prevue") or c.get("compte_cible") or (f"@{style}" if style else "")
        # seules les vidéos encore exploitables comptent (campagne ouverte, fichier présent…) : diagnostic du stock
        utile = etats[c["code"]]["etat"] in ("pret", "planifie", "buffer", "examiner", "paroles", "sans_compte") \
            if etats and c.get("code") in etats else etat_stock(c, decisions) in ("prete", "programmee")
        if nom in reserve and utile:
            reserve[nom].append(f"{c.get('artiste')}|{norm(c.get('titre_son') or '')}")
    for v in en_cours.values():
        for x in (v.get("pistes") or {"": v}).values():
            if x.get("compte") in reserve:
                reserve[x["compte"]] += [f"{x.get('artiste')}|{norm(x.get('titre') or '')}"] * int(x.get("nb") or 1)
    out = []
    for j in jobs:
        permis = (campagnes.get(j["campagne"]) or {}).get("comptes_compatibles") or ouverts
        possibles = [n for n in ouverts if n in permis]
        if not possibles:
            evals[j["campagne"]].setdefault("motifs", []).append(f"« {j['titre']} » : aucun compte TikTok disponible, montage non lancé")
            continue
        son = f"{j['artiste']}|{norm(j['titre'])}"
        nom = min(possibles, key=lambda n: (reserve[n].count(son), len(set(reserve[n])), len(reserve[n]), ouverts.index(n)))
        nb = max(1, -(-j["nb"] // len(possibles)))
        reserve[nom] += [son] * nb
        out.append({**j, "nb": nb, "compte": nom, "options": f"{j.get('options') or ''} --compte {nom}".strip()})
    return out


def retirer_echecs(jobs, evals, clips, passages, interruptions, moteur, images, instant=None) -> list[dict]:
    """31/12 : deux échecs identiques de suite → morceau arrêté, motif visible, plus aucune relance automatique
    tant que le moteur ou les images n'ont pas changé (controle_montage.echecs_repetes)."""
    from . import controle_montage
    out = []
    for j in jobs:
        cause = controle_montage.echecs_repetes(passages, interruptions, clips, j["artiste"], j["titre"], moteur, images(j["artiste"]),
                                                 source=j.get("source") or "", instant=instant)
        if not cause:
            out.append(j)
            continue
        ev = evals[j["campagne"]]
        ev.setdefault("motifs", []).append(f"« {j['titre']} » : montage arrêté après 2 échecs identiques ({cause})")
        ev.update(bloque=f"montage arrêté : {cause}", statut_production="ARRETE_ECHECS_REPETES")
    return out


def retirer_suspendus(jobs, evals, base, moteur) -> list[dict]:
    """Paroles impossibles à caler sur plusieurs passages : CE morceau attend une correction, les autres continuent. Il
    repart tout seul dès qu'une parole, une correction ou un moteur corrigé arrive (morceaux.suspendu)."""
    from . import morceaux
    out = []
    for j in jobs:
        f = (base.get("morceaux") or {}).get(morceaux.identifiant(j["artiste"], j["titre"]))
        if not morceaux.suspendu(f, Path(j.get("source") or "").name, moteur):
            out.append(j)
            continue
        ev = evals[j["campagne"]]
        ev.setdefault("motifs", []).append(f"« {j['titre']} » : paroles à fournir ou à corriger dans Studio ({f['suspension']['motif']})")
        ev["statut_production"] = "EN_ATTENTE_PAROLES"
    return out


def faits_prealables(j: dict, *, campagnes: dict, base: dict, moteur: str, banque: dict | None, sons: list[str] | None,
                     registre_extraits: dict | None, lectures: dict | None, maintenant_utc: datetime, ouvertures=None,
                     verifiees: dict | None = None) -> dict:
    """Faits du contrôle préalable (`avant_montage.controle_prealable`) pour UN montage à commander, relevés dans ce que
    nous avons déjà : aucun réseau, aucune écriture, aucun montage. Ce qui ne peut pas être su ici (le passage n'est choisi
    qu'au montage) reste absent : le contrôle le note « non mesuré »."""
    from . import morceaux, recherche_paroles, registre
    cle, titre, version = j["artiste"], j["titre"], Path(j.get("source") or "").name
    f = (base.get("morceaux") or {}).get(morceaux.identifiant(cle, titre)) or {}
    faits: dict = {"audio": {"present": bool(j.get("source")) and (sons is None or j.get("mode") == "base" or j["source"] in sons or version in sons),
                             "duree": (f.get("versions") or {}).get(version, {}).get("duree")}}
    if banque is not None:
        faits["visuels"] = {"extraits": sum(len(banque.get(k) or {}) for k in (f"banque-{cle}", "banque-generale")), "minimum": avant_montage_extraits()}
    if ouvertures is not None:
        try:
            faits["ouverture"] = {"exigee": True, "restantes": ouvertures(cle, titre)}
        except Exception:  # noqa: BLE001 — bibliothèque illisible : non mesuré, jamais un refus
            faits["ouverture"] = {"exigee": True, "restantes": None}
    camp = campagnes.get(j.get("campagne")) or {}
    brief = norm(camp.get("brief") or "")
    faits["brief"] = {"exige": "refrain" if re.search(r"\brefrain\b", brief) and not re.search(r"(pas|sans|hors) (le |du |de )?refrain", brief) else "",
                      "couvre": None}
    textes = [{"source": t["source"], "lignes": [{"debut": h, "texte": x} for h, x in t["lignes"]], "proprietaire": t["source"] == "proprietaire"}
              for t in sorted(f.get("textes") or [], key=lambda t: morceaux.RANG.get(t["source"], 9))]
    valide = any(k.startswith(morceaux.identifiant(cle, titre) + "|") and e.get("zones_valides") for k, e in (verifiees or {}).items())
    cales = [p.get("accord") for p in f.get("passages") or [] if p.get("version") == version and p.get("accord") is not None
             and p.get("source") not in (None, "whisper") and p.get("etat") != "defectueux"]
    statut = "proprietaire" if valide else recherche_paroles.rapprocher(textes)["statut"]
    if statut == "reference_seule" and any(a >= recherche_paroles.ACCORD_ECOUTE for a in cales):
        statut = "reference_concordante"                       # le texte a déjà tenu contre l'écoute sur un passage de cette version
    faits["paroles"] = {"statut": statut, "cherchees": bool(f.get("cherche_le") or f.get("textes")),
                        "suspendu": bool(f) and morceaux.suspendu(f, version, moteur), "motif": (f.get("suspension") or {}).get("motif")}
    faits["synchro"] = {}                  # mesurée au calage du passage choisi (`avant_montage.prevoir`), jamais déduite d'un autre passage
    if j.get("compte") and registre_extraits is not None:
        jour = maintenant_utc.astimezone(ZoneInfo("Europe/Paris")).date().isoformat()
        autres = registre.concurrentes(registre_extraits, j["compte"], cle, titre, version, jour)
        faits["repetitions"] = {"meme_jour_autre_compte": any(registre.jour(x.get("publie")) == jour for x in autres)}
    if not camp:
        faits["campagne"] = {"hors_campagne": True}
    else:
        etat_fin, motif = fin_campagne(camp, (lectures or {}).get(j.get("campagne")), maintenant_utc)
        fin = _date(camp.get("date_fin"))
        faits["campagne"] = {"terminee": etat_fin == "certain", "doute": etat_fin == "doute" or bool(camp.get("budget_a_confirmer")),
                             "motif": motif or camp.get("budget_a_confirmer") or "", "budget_restant": camp.get("budget_restant"),
                             "fin_dans_heures": None if fin is None else (fin - maintenant_utc).total_seconds() / 3600 + 24}
    return faits


def _ouvertures_restantes(cfg: dict):
    """Lecture seule de la bibliothèque des ouvertures (jamais modifiée ici)."""
    def f(cle, titre):
        from . import ouvertures_validees
        return ouvertures_validees.restantes(cle, titre, cfg)
    return f


def avant_montage_extraits() -> int:
    from . import avant_montage
    return avant_montage.EXTRAITS_MIN


def retirer_prealable(jobs: list[dict], evals: dict, cfg: dict, etat: dict, maintenant_utc: datetime, *, compter: bool = False,
                      bilans: list | None = None, **contexte) -> list[dict]:
    """Contrôle préalable en trois niveaux (`controle_avant_montage.actif`, COUPÉ par défaut → rien ne change). Rouge : le
    montage n'est pas commandé pour CETTE piste (morceau + compte) ; les autres morceaux et l'autre compte continuent ; les
    résolutions sont notées dans l'ordre. Orange : commandé, incertitudes notées. `compter` : montage évité compté une fois
    par jour et par cause dans l'état de l'agence."""
    from . import avant_montage, validation
    if not avant_montage.reglage(cfg)["prealable"]:
        return jobs
    out = []
    for j in jobs:
        try:
            faits = faits_prealables(j, maintenant_utc=maintenant_utc, **contexte)
            piste = {k: j.get(k) for k in ("campagne", "compte", "artiste", "titre")}
            c = avant_montage.controle_prealable(dict(piste, texte=j.get("texte", "tout")), faits,
                                                 validation.reglage(cfg, j.get("compte") or None, {}))
        except Exception as e:  # noqa: BLE001 — un contrôle défectueux ne bloque jamais la production : comportement d'avant
            c = {"niveau": "vert", "motifs": [], "incertitudes": [f"contrôle préalable indisponible ({type(e).__name__})"], "resolutions": [],
                 "cause": "", "piste": {k: j.get(k) for k in ("campagne", "compte", "artiste", "titre")}}
        if bilans is not None:
            bilans.append({k: c[k] for k in ("niveau", "motifs", "incertitudes", "resolutions", "cause", "piste")})
        if c["niveau"] != "rouge":
            out.append(j)
            continue
        ev = evals[j["campagne"]] if j.get("campagne") in evals else {}
        ev.setdefault("motifs", []).append(f"« {j['titre']} »" + (f" ({j['compte']})" if j.get("compte") else "")
                                           + " : montage suspendu avant de commencer — " + " ; ".join(c["motifs"])[:240])
        ev["statut_production"] = "SUSPENDU_AVANT_MONTAGE"
        if compter:
            avant_montage.noter_evite(etat, c["piste"], c["cause"], maintenant_utc.isoformat(timespec="seconds"))
    return out


def suspendus_studio(base: dict, moteur: str) -> list[dict]:
    """Morceaux en attente des paroles du propriétaire, pour « Mes interventions » de Studio."""
    from . import morceaux
    return [{"id": k, "artiste": f.get("artiste", ""), "titre": f.get("titre", ""), "motif": f["suspension"]["motif"], "le": f["suspension"]["le"],
             **({"cause": f["suspension"]["cause"]} if f["suspension"].get("cause") else {})}
            for k, f in sorted((base.get("morceaux") or {}).items())
            if f.get("suspension") and morceaux.suspendu(f, f["suspension"].get("version", ""), moteur)][:30]


# ------------------------------------------------------------------------------------------ 4. validation
def a_presenter(clips: list[dict], decisions: dict, cfg: dict) -> list[dict]:
    """Vidéos prêtes, pas encore approuvées, refusées ni notifiées."""
    out = []
    for c in clips:
        d = decisions.get(c["id"], {})
        if d.get("statut") in ("approuve", "rejete", "publie") or d.get("notifie_le") or d.get("opposition"):
            continue
        if (c.get("video") or {}).get("type") != "release" or c.get("ecartee"):
            continue
        out.append(c)
    return out


def avertissements(c: dict, cfg: dict, d: dict) -> list[str]:
    from .commun import artiste
    pb = controles.publiable(c, artiste(cfg, c["artiste"]), d)
    if c.get("passage_doute"):
        pb.append("passage incertain")
    if (c.get("paroles_source") or "").startswith("whisper") and not c.get("paroles_verifiees"):
        pb.append("paroles transcrites automatiquement (non relues)")
    if not d.get("son_tiktok_ok") and cfg.get("son_tiktok_obligatoire"):
        pb.append("son TikTok à choisir dans l'appli")
    if artiste(cfg, c["artiste"]).get("contenu_de_marque"):
        pb.append("mention « contenu de marque » à cocher à la main : publication auto impossible")
    return pb


def notification(clips: list[dict], decisions: dict, cfg: dict, campagnes: dict, liens_apercu: dict) -> str:
    a = regl(cfg)
    lignes = []
    for c in a_presenter(clips, decisions, cfg):
        d = decisions.get(c["id"], {})
        camp = campagnes.get(d.get("campagne", ""), {}).get("titre", "—")
        av = avertissements(c, cfg, d)
        hp = ""
        if d.get("horaire_propose"):
            from zoneinfo import ZoneInfo
            q = datetime.fromisoformat(d["horaire_propose"]).astimezone(ZoneInfo("Europe/Paris"))
            hp = f" · horaire proposé : {q:%d/%m à %H h %M}"
        lignes.append(f"• {c['code']} — {c.get('artiste_nom', c['artiste'])} « {c.get('titre_son', '')} » "
                      f"({c.get('duree', 0):.0f} s) · campagne : {camp} · compte : {d.get('chaine_prevue', 'à choisir')}{hp}"
                      f" · aperçu : {liens_apercu.get(c['code'], 'salle de projection')}"
                      + (f"\n    ⚠ {' ; '.join(av)} → restera bloquée" if av else ""))
    if not lignes:
        return ""
    delai = a["validation_par_exception"]["delai_opposition_heures"]
    if not vrai(a["validation_par_exception"].get("actif")):
        return (f"🎬 {len(lignes)} vidéo(s) prête(s), contrôlées, dans la salle : à valider ou refuser "
                f"(rien ne part sans ta validation).\n" + "\n".join(lignes))
    return (f"🎬 {len(lignes)} vidéo(s) prête(s). Sans refus de ta part dans {delai} h, celles sans avertissement "
            f"seront programmées (créneaux 15 h 30 / 18 h 30 / 21 h).\n" + "\n".join(lignes))


FIN_CAMPAGNE = ("TERMINEE", "IGNOREE")


def noter_lectures(etat: dict, campagnes: dict) -> None:
    """Garde les 3 dernières lectures RÉUSSIES de chaque campagne (date, budget, statut du site), une par passage
    de lecture (`derniere_verification`) : sert à confirmer un budget épuisé par deux lectures successives."""
    tout = etat.setdefault("lectures_budget", {})
    for cid, c in campagnes.items():
        le = c.get("derniere_verification")
        if not le:
            continue
        l = tout.setdefault(cid, [])
        if l and l[-1].get("le") == le:
            continue
        b = c.get("budget_restant")
        l.append({"le": le, "budget": b if isinstance(b, (int, float)) and not isinstance(b, bool) else None,
                  "site": norm(c.get("statut_site") or "")})
        del l[:-3]


def _date(t):
    try:
        d = datetime.fromisoformat(str(t).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def fin_campagne(camp: dict, lectures: list | None, maintenant_utc: datetime) -> tuple[str, str]:
    """("certain" | "doute" | "", motif). Certain seulement si la campagne est OFFICIELLEMENT terminée ou si son
    budget épuisé est vu par DEUX lectures successives réussies. Une lecture absente, trop ancienne ou illisible
    n'est jamais une preuve : au mieux un doute (signalé, rien annulé)."""
    site = norm(camp.get("statut_site") or "")
    budget = camp.get("budget_restant")
    zero = (isinstance(budget, (int, float)) and not isinstance(budget, bool) and budget <= 0) or site in EPUISEE_SITE
    officielle = site in TERMINEE_SITE or camp.get("statut") == "TERMINEE"
    if not (officielle or zero or camp.get("statut") in ("IGNOREE", "ARRETER")):
        return "", ""
    le = _date(camp.get("derniere_verification"))
    fraiche = le is not None and timedelta(0) <= maintenant_utc - le <= timedelta(hours=LECTURE_MAX_H) \
        or le is not None and le > maintenant_utc and le - maintenant_utc < timedelta(minutes=10)
    if not fraiche:
        return "doute", "lecture du site trop ancienne ou en erreur"
    if officielle:
        return "certain", "campagne terminée sur 2424media"
    if zero:
        l = [x for x in (lectures or []) if x.get("le")][-2:]
        vu = lambda x: (x.get("budget") is not None and x["budget"] <= 0) or x.get("site") in EPUISEE_SITE  # noqa: E731
        if len(l) == 2 and l[-1]["le"] == camp.get("derniere_verification") and all(vu(x) for x in l):
            return "certain", "budget épuisé (confirmé par 2 lectures)"
        return "doute", "budget à 0, pas encore confirmé par une 2e lecture"
    return "doute", "campagne arrêtée ou ignorée"


def remplacant(clips: list[dict], decisions: dict, campagnes: dict, chaine: str | None, exclus: set) -> str:
    """Code d'une vidéo VALIDÉE, pas encore programmée, d'une campagne non finie (même compte en priorité) :
    le planning la place dans le créneau libéré au prochain passage. "" s'il n'y en a pas."""
    bons = []
    for c in clips:
        d = decisions.get(c["id"]) or {}
        if c["code"] in exclus or d.get("statut") != "approuve" or d.get("prevu_le") or d.get("buffer") \
                or d.get("publie_le") or d.get("opposition"):
            continue
        camp = campagnes.get(d.get("campagne") or "")
        if camp is not None and fin_campagne(camp, None, datetime.now(timezone.utc))[0]:
            continue
        bons.append((0 if chaine and d.get("compte") in (None, chaine) else 1, c["code"]))
    return min(bons)[1] if bons else ""


def buffer_fin_campagne(clips: list[dict], decisions: dict, campagnes: dict, maintenant_utc: datetime,
                        lectures: dict | None = None) -> list[dict]:
    """25/12 : vidéos déjà PROGRAMMÉES dans Buffer (pas encore parties) dont la campagne est finie.
    `certain` : fin lue formellement sur le site (terminée / épuisée / clôturée) ou campagne TERMINEE → annulation
    automatique autorisée par le propriétaire. Sinon (ignorée, budget à 0 non confirmé…) → simple signalement."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Paris")
    out = []
    for c in clips:
        d = decisions.get(c["id"]) or {}
        if d.get("statut") == "publie" or d.get("publie_le") or d.get("opposition"):
            continue
        a_venir = [(bid, i) for bid, i in (d.get("buffer") or {}).items()
                   if isinstance(i, dict) and i.get("post") not in (None, "manuel")
                   and (i.get("prevu") or "") > maintenant_utc.isoformat()]
        if not a_venir:
            continue
        camp = campagnes.get(d.get("campagne") or "") or {}
        niveau, motif = fin_campagne(camp, (lectures or {}).get(d.get("campagne") or ""), maintenant_utc)
        if not niveau:
            continue
        q = datetime.fromisoformat(a_venir[0][1]["prevu"]).astimezone(tz)
        out.append({"id": c["id"], "code": c["code"], "certain": niveau == "certain", "motif": motif,
                    "posts": a_venir, "titre": camp.get("titre", "?"), "creneau": f"{q:%d/%m à %H h %M}",
                    "texte": f"• {c['code']} — {camp.get('titre', '?')} : prévue le {q:%d/%m à %H h %M} ({motif})"})
    return out


def buffer_a_annuler(clips: list[dict], decisions: dict, campagnes: dict, maintenant_utc: datetime,
                     lectures: dict | None = None) -> list[str]:
    """Lignes à signaler (cas douteux seulement, une fois) : rien n'est annulé sans accord dans ce cas."""
    return [x["texte"] + " → campagne peut-être finie, à annuler ?"
            for x in buffer_fin_campagne(clips, decisions, campagnes, maintenant_utc, lectures)
            if not x["certain"] and not (decisions.get(x["id"]) or {}).get("annulation_signalee")]


def alertes(clips: list[dict], decisions: dict, campagnes: dict, etat: dict, maintenant_utc: datetime) -> str:
    """Lignes d'alerte en tête de notification, chacune UNE fois : compte Buffer en panne / réparé, publications
    annulées automatiquement (campagne terminée), cas douteux à décider."""
    from .commun import DATA, lire
    l = []
    try:      # incidents du chef (coupé par défaut) : apparition, relance si l'urgence monte, résolution, jamais répétés
        from . import incidents
        from .commun import reglages
        l += incidents.lignes(reglages(), etat, maintenant_utc)
    except Exception:  # noqa: BLE001 — une ligne d'incident ne bloque jamais la notification
        pass
    vus = etat.setdefault("alertes_buffer", {})
    for nom, e in (lire(DATA / "comptes_buffer.json", {}) or {}).items():
        cle_etat = "ko" if e.get("ok") is False else "ok"
        if vus.get(nom, "ok") != cle_etat:
            l.append(f"🔴 Buffer refuse le compte {nom} : renouvelle sa clé (il est retiré du planning en attendant)"
                     if cle_etat == "ko" else f"✅ Compte {nom} de nouveau connecté à Buffer")
            vus[nom] = cle_etat
    from . import remplacements       # 02/01 : créneau vide ou incertain, et confirmations attendues, chacun une fois
    l += remplacements.lignes(lire(DATA / remplacements.FICHIER, {}), etat.setdefault("remplacements_signales", []))
    dits = etat.setdefault("confirmations_signalees", [])
    for c in clips:
        d = decisions.get(c["id"]) or {}
        for k, x in (("envoi", d.get("envoi_a_verifier")), ("sortie", d.get("sortie_a_confirmer"))):
            marque = f"{c['code']}|{k}|{(x or {}).get('le')}|{(x or {}).get('reponse_contredite') is True}"
            if isinstance(x, dict) and x.get("le") and marque not in dits:
                dits.append(marque)
                l.append(f"❓ {c['code']} ({x.get('chaine')}) : " + (
                    "tu as répondu « pas sortie », mais " + " et ".join(t["texte"] for t in x.get("traces") or []) + " → vérifie sur TikTok"
                    if x.get("reponse_contredite") else "est-elle sortie sur TikTok ? Elle ne sera pas renvoyée sans ta réponse"))
    lectures = etat.get("lectures_budget") or {}
    faits = [c for c in clips if (decisions.get(c["id"]) or {}).get("annule_auto")
             and not decisions[c["id"]].get("annule_signale")]
    proposes: set = set()
    for c in faits:
        d = decisions[c["id"]]
        r = remplacant(clips, decisions, campagnes, d.get("annule_chaine"), proposes)
        proposes.add(r)
        suite = (f"→ {r} proposée à la place (déjà validée, programmée au prochain passage)" if r
                 else "→ aucune autre vidéo validée pour l'instant")
        l.append(f"🗑 {c['code']} annulée dans Buffer, jamais publiée — motif : {d.get('annule_motif') or 'campagne terminée'}"
                 + (f" ; créneau du {d['annule_creneau']} libéré " if d.get("annule_creneau") else " ") + suite)
        d["annule_signale"] = maintenant_utc.isoformat(timespec="seconds")
    doutes = buffer_a_annuler(clips, decisions, campagnes, maintenant_utc, lectures)
    if doutes:
        l.append("⚠ À décider (fin de campagne pas certaine, rien n'est annulé) :\n" + "\n".join(doutes))
        for x in buffer_fin_campagne(clips, decisions, campagnes, maintenant_utc, lectures):
            if not x["certain"]:
                decisions[x["id"]]["annulation_signalee"] = maintenant_utc.isoformat(timespec="seconds")
    return "\n".join(l)


def resume_demandes(demandes: list[dict]) -> str:
    """Toutes les demandes de fichiers en UN message court : seulement ce qui bloque une campagne."""
    bloq = [d for d in demandes if d.get("bloquant", True)]
    if not bloq:
        return ""
    l = ["📥 Fichiers à déposer (tout le reste avance sans toi) :"]
    for d in bloq:
        quoi = []
        if d.get("audio"):
            t = d["audio"]
            quoi.append("son « " + "», « ".join(t[:5]) + " »" + (f" (+{len(t) - 5})" if len(t) > 5 else ""))
        if d.get("images"):
            quoi.append("vidéos de l'artiste")
        if not quoi:
            quoi.append("une vidéo avec le son (une seule suffit)")
        lien = (d.get("liens") or [None])[0]
        l.append(f"• {d.get('titre') or d['campagne']} : {' + '.join(quoi)}"
                 + (f" — [{lien[0]}]({lien[1]})" if lien else "") + f"\n  ↳ `{d.get('dossier')}`")
    return "\n".join(l)


def noter_notifiees(codes: list[str], clips: list[dict], decisions: dict, quand: str) -> int:
    n = 0
    for c in clips:
        if c["code"] in codes:
            d = decisions.setdefault(c["id"], {})
            if d.get("notifie_le"):
                d["annulation_signalee"] = quand      # déjà notifiée : c'est la ligne « à annuler »
            d["notifie_le"] = d.get("notifie_le") or quand
            n += 1
    return n


def approuver_par_exception(clips: list[dict], decisions: dict, cfg: dict, maintenant_utc: datetime,
                            commandes: list | None = None) -> list[str]:
    """Approuve les vidéos dont le délai d'opposition est passé. Conditions TOUTES nécessaires : mode activé, pas de
    pause, notification délivrée, délai écoulé, aucune opposition, aucun avertissement (contrôles réussis)."""
    a = regl(cfg, commandes)
    v = a["validation_par_exception"]
    if not vrai(v.get("actif")) or vrai(a.get("pause")):
        return []
    delai = timedelta(hours=float(v.get("delai_opposition_heures", 2)))
    faites = []
    for c in clips:
        d = decisions.get(c["id"], {})
        if d.get("statut") in ("approuve", "rejete", "publie") or d.get("opposition") or not d.get("notifie_le"):
            continue
        if d.get("campagne") in a["campagnes_en_pause"]:
            continue
        if maintenant_utc - datetime.fromisoformat(d["notifie_le"]) < delai:
            continue
        if c.get("revision_paroles_requise"):
            continue                    # paroles à relire : jamais approuvée sans la décision du propriétaire
        av = avertissements(c, cfg, d)
        if av:
            d["bloque"] = av
            continue
        d.update(statut="approuve", approuve_par="exception", approuve_le=maintenant_utc.isoformat(timespec="seconds"))
        faites.append(c["code"])
    return faites


# ------------------------------------------------------------------------------------------ passage complet
def limite_participations(a: dict, cfg: dict, campagnes: dict, evals: dict, clips: list[dict], sons: list[str],
                          candidates: list[str]) -> dict:
    """Combien de NOUVELLES campagnes rejoindre aujourd'hui, selon :
    - la capacité de publication : somme des publications par jour des comptes actifs (hors pause) ;
    - la charge : chaque campagne rejointe qui produit (son disponible ou vidéos déjà faites) prend 1 créneau par jour ;
      une campagne bloquée (son manquant) ne prend rien ;
    - le potentiel : une candidate bien plus rentable que les campagnes en cours (priorité ≥ 1,5 × la meilleure)
      obtient une place même si les comptes sont pleins (elle passera devant) ;
    - un plafond absolu (participation_plafond_jour)."""
    comptes = [c for c in cfg.get("chaines", []) if c.get("actif") and c.get("nom") not in a["comptes_en_pause"]]
    capacite = sum(int(c.get("par_jour") or a["par_compte_par_jour"]) for c in comptes)
    productives = []
    for cid, ev in evals.items():
        if ev.get("decision") != "PRODUIRE":
            continue
        c, cle = campagnes[cid], ev.get("artiste") or ""
        if trouver_son(sons, cle, titre_morceau(c)) or clips_campagne(clips, cle, titre_morceau(c)):
            productives.append(ev.get("priorite") or 0)
    places = capacite - len(productives)
    meilleure_en_cours = max(productives, default=0)
    fortes = [k for k in candidates if (evals[k].get("priorite") or 0) >= 1.5 * meilleure_en_cours > 0]
    limite = max(places, 1 if fortes else 0)
    limite = max(0, min(limite, int(a.get("participation_plafond_jour", 5)), len(candidates)))
    raison = (f"{capacite} publication(s)/jour sur {len(comptes)} compte(s), {len(productives)} campagne(s) déjà en "
              f"production → {max(places, 0)} place(s)" + (" (+1 pour une campagne à fort potentiel)" if fortes and places <= 0 else ""))
    return {"limite": limite, "capacite": capacite, "en_production": len(productives), "raison": raison}


def cycle(cfg: dict, campagnes: dict, clips: list[dict], decisions: dict, etat: dict, sons: list[str],
          maintenant_utc: datetime, *, ecrire: bool = False, lancer_montage=None, stats=None, reg=None,
          chercher=None, assets=None, banque=None, dossiers=None, ident=None, stats_titres=None,
          tracklist=None, resoudre=None, statut_run=None, commandes: list | None = None,
          passages: list | None = None) -> dict:
    """Un passage. Avec ecrire=False : calcule seulement (simulation). Retourne un résumé ; met à jour `etat`,
    `campagnes` (participations autorisées) et `decisions` seulement si ecrire=True et l'agence est active."""
    cfg = comptes_utilisables(cfg)
    a = regl(cfg, commandes)               # 31/12 : pauses demandées dans Studio / centre de contrôle comprises
    cfg = avec_arrets(cfg, a)
    actif = vrai(a["actif"]) and ecrire
    if actif:
        etat["arrets"] = arrets_vus(a, maintenant_utc.isoformat(timespec="seconds"), "production")
    artistes = {x["cle"]: x for x in cfg.get("artistes", [])} if isinstance(cfg.get("artistes"), list) \
        else (cfg.get("artistes") or {})
    from . import albums, chef, fiches_artistes, registre
    try:                                   # 3.2 : alias connus des fiches artistes (lecture seule ; absent = rien ne change)
        fiches = fiches_artistes.lire_registre()
        artistes = fiches_artistes.pour_agence(artistes, fiches)
    except Exception:  # noqa: BLE001 — fiches illisibles : on continue comme avant
        fiches = None
    res = {"participer": [], "a_examiner": [], "produire": [], "arreter": [], "montages": [], "approuvees": [],
           "comptes": [], "erreurs": []}
    evals = {}
    res["artistes_ajoutes"] = []
    for cid, c in campagnes.items():                 # artistes inconnus : accord général du propriétaire
        try:
            if c.get("statut") not in ("TERMINEE", "IGNOREE") and not trouver_artiste(c, artistes):
                nouv = artiste_auto(c, cfg.get("accords_artistes"))
                if nouv and nouv["cle"] not in artistes and (fiches is None or fiches_artistes.creation_permise(c, artistes, fiches)):
                    artistes[nouv["cle"]] = nouv          # écriture proche d'une fiche ou principal pas clair : question, pas de doublon
                    res["artistes_ajoutes"].append(nouv)
        except Exception:  # noqa: BLE001 — fiche illisible : traitée (à examiner) juste après
            pass
    budgets = etat.setdefault("budgets", {}) if actif else json.loads(json.dumps(etat.get("budgets") or {}))
    for cid, c in campagnes.items():
        try:
            c_eval = budget_confirme(c, cid, budgets, maintenant_utc)
            ev = evaluer(c_eval, a["criteres"], artistes, maintenant_utc, chef.actif(cfg))
            if c_eval.get("budget_a_confirmer"):
                ev.setdefault("motifs", []).append(c_eval["budget_a_confirmer"])
                if ev.get("decision") == "PRODUIRE":
                    # 25/12 (demande du propriétaire) : on ne produit PAS sur un budget non confirmé
                    ev.update(decision="A_EXAMINER", statut_production="EN_ATTENTE_BUDGET",
                              bloque="budget à confirmer sur 2424media")
        except Exception as e:  # noqa: BLE001 — une campagne illisible n'arrête pas les autres
            ev = {"decision": "A_EXAMINER", "motifs": [f"erreur d'analyse ({type(e).__name__})"]}
            res["erreurs"].append(cid)
        evals[cid] = ev
        cle = {"PARTICIPER": "participer", "A_EXAMINER": "a_examiner", "PRODUIRE": "produire",
               "ARRETER": "arreter"}.get(ev["decision"])
        if cle:
            res[cle].append(cid)
    # participation automatique (autorisation prédéfinie du propriétaire = la règle, notée dans la fiche)
    if actif and vrai(a["participation_auto"]) and not vrai(a["pause"]):
        jour = maintenant_utc.date().isoformat()
        deja = sum(1 for c in campagnes.values() if (c.get("autorisation_participation") or {}).get("mode")
                   == "autorisation_predefinie" and str(c["autorisation_participation"].get("le", ""))[:10] == jour)
        lim = limite_participations(a, cfg, campagnes, evals, clips, sons, res["participer"])
        res["limite_participations"] = lim
        for cid in sorted(res["participer"], key=lambda k: -(evals[k].get("priorite") or 0)):
            c = campagnes[cid]
            if deja >= lim["limite"]:
                evals[cid].setdefault("motifs", []).append(f"pas rejointe aujourd'hui : {lim['raison']}")
                continue
            if c.get("statut") in ("DECOUVERTE", "ANALYSEE", "ELIGIBLE") and cid not in a["campagnes_en_pause"]:
                deja += 1
                c["autorisation_participation"] = {"par": "proprietaire", "le": maintenant_utc.isoformat(timespec="seconds"),
                                                   "mode": "autorisation_predefinie", "motifs": evals[cid]["motifs"]}
                c.setdefault("historique", []).append({"de": c["statut"], "vers": "EN_ATTENTE_PARTICIPATION",
                                                       "motif": "critères remplis (autorisation prédéfinie)",
                                                       "le": maintenant_utc.isoformat(timespec="seconds")})
                c["statut"] = "EN_ATTENTE_PARTICIPATION"
    # production
    en_cours = copy.deepcopy(etat.get("en_cours") or {})
    if statut_run is not None:                 # montage annulé / en échec / incomplet : repris tout de suite
        rates: list = []                       # AVANT l'oubli à 3 h : un échec est toujours compté, même vu tard
        res["interrompus"] = interrompus(en_cours, statut_run, clips, rates)
    en_cours = montages_actifs(en_cours, maintenant_utc)
    if tracklist is not None and not isinstance(tracklist, TracklistFiable):
        tracklist = TracklistFiable(tracklist, etat.setdefault("tracklists", {}), maintenant_utc,
                                    pause=None if ecrire else (lambda s: None),
                                    passages_avant_demande=int(a.get("passages_avant_demande_tracklist", 3)))
    from . import controle_montage, exploitation
    from .commun import DATA, lire
    moteur = controle_montage.empreinte_moteur()
    images = lambda cle: controle_montage.matiere(DATA, cle)  # noqa: E731
    interruptions = list(etat.get("interruptions") or [])
    if statut_run is not None:
        interruptions += [{**x, "fin": maintenant_utc.isoformat(timespec="seconds"), "moteur": moteur,
                           "matiere": images(x["artiste"])} for x in rates]
        if actif:
            etat["interruptions"] = interruptions[-50:]
    v2 = chef.actif(cfg)                   # chef d'agence V2 (31/12) : besoins réels, stock unique, registre commun
    strict = a.get("stock_strict") is True or v2
    archives = lire(DATA / "archives_salle.json", {})
    connexions = lire(DATA / "comptes_buffer.json", {})
    inventaire = {}
    listes = albums.tracklists(campagnes, etat.get("tracklists"))
    contexte_stock = (cfg, clips, decisions, campagnes, archives, assets, connexions, maintenant_utc,
                      lire(DATA / "buffer_file.json", {}), listes, exploitation.sources_connues())
    decisions_stock = decisions
    if strict:
        inventaire = exploitation.tableau(*contexte_stock)
        decisions_stock = dict(decisions)
        for clip in clips:
            statut_stock = inventaire["videos"][clip["code"]]["etat"]
            if statut_stock in ("archive", "reference", "doublon", "ecartee", "sans_fichier", "duree", "qualite"):
                decisions_stock[clip["id"]] = dict(decisions.get(clip["id"], {}), opposition=True)
    # un morceau arrêté ne prend jamais la place d'un morceau prêt : on écarte d'abord, on coupe ensuite
    jobs = besoins(evals, campagnes, clips, decisions_stock, en_cours, dict(a, montages_max_par_passage=10**6), sons, banque,
                   stats_titres, medias=reg, assets=assets, tracklist=tracklist, resoudre=resoudre)
    if v2:
        listes = albums.tracklists(campagnes, etat.get("tracklists"))     # albums vérifiés pendant ce passage compris
        # 31/12 : les nouvelles vidéos sont rattachées AVANT le calcul des besoins (sinon elles semblent ne pas exister
        # et le chef refait les mêmes). En simulation : sur une copie, rien n'est modifié.
        dec_v2 = decisions if actif else copy.deepcopy(decisions)
        res["comptes"] += rattacher_v2(evals, campagnes, clips, dec_v2, listes, reg, etat.get("demandes_lancees") or {}, inventaire)
        contexte_stock = (*contexte_stock[:2], dec_v2, *contexte_stock[3:-2], listes, contexte_stock[-1])
        inventaire = exploitation.tableau(*contexte_stock)
        empreintes = {**registre.empreintes_sources(reg, lire(DATA / "empreintes_sources.json", {})), **EMPREINTES}
        paroles_v = lire(DATA / "paroles_verifiees.json", {}) or {}

        from . import morceaux as biblio
        try:
            base_morceaux = biblio.lire_base()
        except ValueError:
            base_morceaux = {}

        registre_extraits = registre.construire(clips, dec_v2, empreintes, inventaire["videos"], lire(DATA / "reservations_extraits.json", []),
                                                maintenant_utc)
        prealable = dict(campagnes=campagnes, base=base_morceaux, moteur=moteur, banque=banque, sons=sons, registre_extraits=registre_extraits,
                         lectures=etat.get("lectures_budget"), ouvertures=_ouvertures_restantes(cfg), verifiees=paroles_v)

        def utilisables(js):
            js = retirer_echecs(js, evals, clips, passages or [], interruptions, moteur, images, maintenant_utc)
            js = retirer_suspendus(js, evals, base_morceaux, moteur)
            js = retirer_prealable(js, evals, cfg, etat, maintenant_utc, compter=actif, bilans=res.setdefault("prealable", []), **prealable)
            etat["morceaux_suspendus"] = suspendus_studio(base_morceaux, moteur)
            return filtrer_attentes(js, evals, clips, decisions, paroles_v) if a.get("attendre_paroles_studio") is True else js
        res["chef"] = chef.passage(
            cfg, campagnes, evals, clips, dec_v2, etat, inventaire,
            registre_extraits,
            sons, banque or {}, listes, maintenant_utc, medias=reg, perf=_perf(), en_cours=en_cours,
            bilan=production.bilan_lancements(en_cours, clips), filtrer=utilisables,
            trouver=lambda cid, cle, t: audio_campagne(reg or {}, cid, cle, t, sons), autres=jobs)
        jobs = chef.preparer(res["chef"]["jobs"], evals, ambiance, duree_cible()) if assets else []
        prepares = chef.preparer(res["chef"]["jobs"], evals, ambiance, duree_cible())
        jobs = [j for j in jobs if not deja_livree(j, clips, inventaire["videos"])]
        # 2e passage, compte connu : même extrait le même jour sur l'autre compte (seule la piste morceau + compte est retenue)
        jobs = retirer_prealable(jobs, evals, cfg, etat, maintenant_utc, compter=actif, bilans=res.setdefault("prealable", []), **prealable)
        if chef.regles(cfg)["stock"].get("lancements_reels") is True:      # affichage seulement : montages réellement gardés
            chef.lancements_reels(res["chef"], prepares, jobs, "" if assets else "liste des fichiers indisponible à ce passage")
    jobs = [] if v2 and not assets else jobs if v2 else retirer_echecs(jobs, evals, clips, passages or [], interruptions, moteur, images, maintenant_utc)
    if not v2:
        jobs = jobs[: a["montages_max_par_passage"]]
    if jobs and not v2 and a.get("attendre_paroles_studio") is True:
        from .commun import DATA, lire
        jobs = filtrer_attentes(jobs, evals, clips, decisions, lire(DATA / "paroles_verifiees.json", {}) or {})
    if strict and not v2:
        restant = sum(max(0,b["restant"]) for b in production.bilan_lancements(en_cours,clips).values())
        jobs = exploitation.limiter(jobs, inventaire, restant, campagnes, maintenant_utc)
    etats = None
    if assets:
        try:
            etats = (inventaire or exploitation.tableau(*contexte_stock))["videos"]
        except (ValueError, KeyError, TypeError, AttributeError):
            pass                           # inventaire incomplet : comptage simple
    if not v2:                             # V2 : le compte est déjà choisi, selon le besoin de chacun
        jobs = attribuer_comptes(jobs, evals, cfg, clips, decisions, campagnes, a, en_cours, etats)
    res["montages"] = jobs
    for cid, ev in evals.items():          # son manquant : le moteur de récupération cherche partout (rien téléchargé ici)
        if ev.get("bloque") == "son manquant" and assets is not None:
            try:
                nom = artistes.get(ev["artiste"], {}).get("nom", ev["artiste"])
                r = recuperation.rechercher(nom, titre_morceau(campagnes[cid]), ev["artiste"],
                                            liens=liens_campagne(campagnes[cid]), assets=assets,
                                            dossiers=dossiers, ident=ident or (lambda a, t: {}),
                                            campagne_rejointe=ev.get("decision") == "PRODUIRE")
                m = strategie.matiere(ev["artiste"], titre_morceau(campagnes[cid]), [], banque or {}, lambda *x: "")
                vids = len(assets.get(f"banque-{ev['artiste']}", [])) + sum(
                    1 for n in assets.get("entrees", []) if n.lower().startswith(ev["artiste"] + "_")
                    and Path(n).suffix.lower() in {".mp4", ".mov", ".m4v", ".webm"})
                images = f"images prêtes ({vids} vidéo(s) de l'artiste, {m['images_lifestyle']} lifestyle) : seul le SON manque"
                ev["recuperation"] = {"statut": r["statut"], "source": r.get("source"), "journal": r["journal"],
                                      "identite": r.get("identite"), "solutions": r.get("solutions", []),
                                      "blocage": (r.get("blocage") + " " + images) if r.get("blocage") else None}
            except Exception as e:  # noqa: BLE001 — la recherche d'une campagne ne bloque jamais les autres
                ev["recuperation"] = {"statut": "ERREUR", "blocage": type(e).__name__}
        if ev.get("bloque") == "son manquant" and chercher is not None:   # recherche seulement si on la donne
            try:
                ev["source_plan"] = sources.plan(reg or {"medias": {}}, artistes[ev["artiste"]]["nom"],
                                                 titre_morceau(campagnes[cid]), liens_campagne(campagnes[cid]),
                                                 chercher=chercher)
            except Exception as e:  # noqa: BLE001
                ev["source_plan"] = {"action": "erreur", "detail": type(e).__name__}
    if actif and vrai(a["production_auto"]) and not vrai(a["pause"]) and lancer_montage:
        for j in jobs:
            try:
                j["demande"] = identifiant_demande(j)
                j["options"] = (j.get("options") or "") + f" --demande {j['demande']}"
                rid = lancer_montage(j)
                noter_lancement(en_cours, j, maintenant_utc, rid if isinstance(rid, int) else None)
                etat.setdefault("demandes_lancees", {})[j["demande"]] = j["campagne"]
                etat["demandes_lancees"] = dict(list(etat["demandes_lancees"].items())[-400:])
            except Exception as e:  # noqa: BLE001 — un montage raté n'empêche pas les autres
                res["erreurs"].append(f"montage {j['campagne']} : {type(e).__name__}")
    # rattacher les vidéos à leur campagne et leur choisir un compte
    tz = ZoneInfo(cfg.get("fuseau", "Europe/Paris"))
    for cid, ev in evals.items():
        if ev["decision"] != "PRODUIRE" or v2:       # V2 : déjà fait plus haut (rattacher_v2), horaire = planning unique
            continue
        siennes = clips_campagne(clips, ev["artiste"], titre_morceau(campagnes[cid]))
        for c in siennes:
            d = decisions.get(c["id"], {})
            if actif:
                d = decisions.setdefault(c["id"], {})
                d.setdefault("campagne", cid)
            if strict and (d.get("campagne") not in (None,cid) or inventaire["videos"][c["code"]]["etat"] in
                           ("reference","essai","archive","opposition","ecartee","conflit_compte","doublon")):
                continue
            if not d.get("chaine_prevue") and etat_stock(c, decisions) == "prete" and not c.get("nudite"):
                ch = None
                for k in range(14):          # compte plein aujourd'hui : on regarde les jours suivants
                    ch = choisir_compte(c, cfg.get("chaines", []), decisions, cid,
                                        maintenant_utc.astimezone(tz).date() + timedelta(days=k), tz, a, stats)
                    if ch:
                        break
                if ch:
                    res["comptes"].append((c["code"], ch))
                    if actif:
                        d["chaine_prevue"] = ch
            if d.get("chaine_prevue") and not d.get("horaire_propose") and not d.get("prevu_le") \
                    and etat_stock(c, decisions) == "prete" and actif:
                fiche_ch = next((x for x in cfg.get("chaines", []) if x["nom"] == d["chaine_prevue"]), None)
                if fiche_ch:
                    d["son"] = d.get("son") or f"{c['artiste']}/{c.get('titre_son', '')}"
                    hp = proposer_horaire(c, fiche_ch, decisions, maintenant_utc, tz)
                    if hp:
                        d["horaire_propose"] = hp
    # bilan des lancements (demandé / produit / restant) et demandes de ressources par EXCEPTION
    res["bilan_lancements"] = production.bilan_lancements(etat.get("en_cours") or {}, clips)
    for cid, b in res["bilan_lancements"].items():
        if b["produit"] >= b["demande"] and cid in en_cours:
            en_cours.pop(cid)                 # tout est arrivé : la campagne peut repartir sans attendre 3 h
    demandes = []
    for cid, ev in evals.items():
        invs = ev.get("inventaires") or ([ev["inventaire"]] if ev.get("inventaire") else [])
        if not invs or ev.get("decision") != "PRODUIRE":
            continue
        rec = ev.get("recuperation") or {}
        if rec.get("statut") == "TROUVE":
            continue                          # la recherche automatique a trouvé : rien à demander
        if isinstance(tracklist, TracklistFiable) and tracklist.attendre(cid):
            ev["tracklist_en_attente"] = (etat.get("tracklists") or {}).get(cid, {}).get("echecs")
            continue                          # tracklist momentanément indisponible : on réessaiera, rien à demander
        d = production.demande_ressources({**campagnes[cid], "id": cid}, ev["artiste"], invs,
                                          liens=liens_campagne(campagnes[cid]), identite=rec.get("identite"),
                                          ressources=production.etat_ressources(campagnes[cid], cid, reg),
                                          dossier_mac=a.get("dossier_mac"),
                                          dossier_drive=_chemin_drive(cid),
                                          stats_titres=(_perf().get("stats_titres") or {}).get(ev["artiste"]))
        if d:
            demandes.append(d)
    deja_dem = etat.get("demandes_notifiees") or {}
    res["demandes"] = production.nouvelles_demandes(demandes, deja_dem)
    res["statuts"] = {cid: ev.get("statut_production") for cid, ev in evals.items() if ev.get("statut_production")}
    if actif:
        etat["demandes_en_attente"] = res["demandes"]
        res["approuvees"] = approuver_par_exception(clips, decisions, cfg, maintenant_utc, commandes)
        try:      # 01/01 : validation automatique des vidéos conformes (coupée par défaut : `validation_auto.actif`)
            from . import validation
            etat["validation_auto"] = validation.etat(cfg, maintenant_utc.isoformat(timespec="seconds"))
            etat.setdefault("interventions", [])
            if validation.observe(cfg) and not vrai(a.get("pause")):
                va = validation.passer(cfg, clips, decisions, campagnes, exploitation.tableau(*contexte_stock),
                                       maintenant_utc.isoformat(timespec="seconds"))
                res["validation_auto"] = {k: (len(v) if k != "interventions" else v[:20]) for k, v in va.items()}
                etat["interventions"] = validation.interventions(clips, decisions, exploitation.tableau(*contexte_stock))
        except Exception as e:  # noqa: BLE001 — jamais un blocage pour le reste du passage
            print("validation automatique non faite :", type(e).__name__)
        etat.update(en_cours=en_cours, evaluations=evals, maj=maintenant_utc.isoformat(timespec="seconds"))
        etat.setdefault("journal", []).append({"le": maintenant_utc.isoformat(timespec="seconds"),
                                               **{k: (len(v) if isinstance(v, list) else v) for k, v in res.items()
                                                  if k != "chef"}})      # plan du chef : gardé dans etat["chef"], dates en texte
        etat["journal"] = etat["journal"][-500:]
    if actif:
        try:
            bilan = exploitation.tableau(*contexte_stock)
            try:                             # proposition d'affichage : ne doit jamais arrêter le passage
                exploitation.proposer_remplacements(bilan, clips, decisions, lire(DATA / "banque.json", {}), contexte_stock[-1],
                                                    cfg.get("qualite_lifestyle") or visuels_regles())
            except Exception as e:  # noqa: BLE001
                print(f"⚠ remplacements d'extraits non calculés ({type(e).__name__})")
            bilan["en_cours"] = sum(max(0,b["restant"]) for b in res["bilan_lancements"].values())
            bilan["liens"] = exploitation.suivi_liens(clips, decisions, campagnes,
                lire(DATA / "publications_2424.json", {}), charger_commandes(), maintenant_utc)
            etat["exploitation"] = bilan
            if v2:
                etat["chef"] = chef.pour_studio(res["chef"])
                from . import incidents      # coupé par défaut : rien n'est écrit sans `agence.chef.incidents.actif`
                incidents.appliquer(cfg, etat, res["chef"], campagnes, clips, decisions, maintenant_utc)
                for x in res["chef"]["planning_avec_examen"]["lignes"]:     # horaire PROPOSÉ (rien n'est programmé ici)
                    d = decisions.setdefault(next(c["id"] for c in clips if c.get("code") == x["code"]), {})
                    if x.get("nouveau") and not (d.get("reporte_le") and (d.get("horaire_propose") or "") > maintenant_utc.isoformat()):
                        d["horaire_propose"] = x["quand"].astimezone(timezone.utc).isoformat(timespec="seconds")
        except (ValueError, KeyError, TypeError, AttributeError):
            etat["exploitation"] = {"erreur": "inventaire incomplet"}
    res["evaluations"] = evals
    return res


def _gh_env():
    return os.environ | ({"GH_TOKEN": os.environ["GH_TOKEN_ACTIONS"]} if os.environ.get("GH_TOKEN_ACTIONS") else {})


def statut_run_cloud(run_id: int) -> tuple[str, str]:
    r = subprocess.run(["gh", "api", f"repos/humanabconsulting-bit/clipping-musique/actions/runs/{run_id}",
                        "--jq", '[.status, (.conclusion // "")] | @tsv'], capture_output=True, text=True,
                       timeout=60, check=True, env=_gh_env())
    status, _, conclusion = r.stdout.strip().partition("\t")
    return status, conclusion


def lancer_montage_cloud(job: dict) -> int | None:
    """Workflow « Clips musique » (dépôt public : minutes gratuites). Le journal public ne montre que le nom du son.
    Rend le numéro du passage GitHub lancé, pour repérer ensuite une annulation ou un échec."""
    import time
    avant = datetime.now(timezone.utc) - timedelta(seconds=5)
    subprocess.run(["gh", "workflow", "run", "musique.yml", "-R", "humanabconsulting-bit/clipping-musique",
                    "--ref", "main", "-f", f"mode={job.get('mode', 'son')}", "-f", f"source={job['source']}", "-f", f"artiste={job['artiste']}",
                    "-f", f"titre={job['titre']}", "-f", f"nb_clips={job['nb']}", "-f", "visuels=banque",
                    "-f", f"duree={job.get('duree') or '30-45'}",
                    "-f", f"options={job['options']}"], check=True, capture_output=True, timeout=120,
                   env=_gh_env())
    for _ in range(6):                        # le passage apparaît quelques secondes après le lancement
        time.sleep(5)
        r = subprocess.run(["gh", "api", "repos/humanabconsulting-bit/clipping-musique/actions/workflows/musique.yml/runs"
                            "?event=workflow_dispatch&per_page=5", "--jq", ".workflow_runs[] | [.id, .created_at] | @tsv"],
                           capture_output=True, text=True, timeout=60, env=_gh_env())
        pris = {}
        for ligne in r.stdout.split("\n"):
            rid, _, cree = ligne.partition("\t")
            if rid and cree and datetime.fromisoformat(cree.replace("Z", "+00:00")) >= avant:
                pris[int(rid)] = cree
        if pris:
            return max(pris)          # lancements faits un par un : le plus récent est le nôtre
    return None


EMPREINTES: dict[str, str] = {}      # {fichier: sha256} donné par GitHub, rempli par releases_assets()


def releases_assets() -> dict[str, list[str]]:
    """{release: [noms]} de toutes les Releases privées (lecture seule, une requête par release)."""
    r = subprocess.run(["gh", "api", "repos/humanabconsulting-bit/clipping-musique-donnees/releases", "--paginate",
                        "--jq", ".[] | [.tag_name, ([.assets[] | .name + \"|\" + (.digest // \"\")] | join(\"\\t\"))] | join(\"\\n\")"],
                       capture_output=True, text=True, timeout=120)
    res = {}
    if r.returncode == 0:
        lignes = r.stdout.split("\n")
        for i in range(0, len(lignes) - 1, 2):
            res[lignes[i]] = []
            for x in lignes[i + 1].split("\t"):
                nom, _, empreinte = x.rpartition("|")
                if nom:
                    res[lignes[i]].append(nom)
                    if empreinte.startswith("sha256:"):
                        EMPREINTES[nom] = empreinte[7:]
    return res


def sons_disponibles() -> list[str]:
    """Noms des fichiers audio / vidéo des Releases « sons » puis « entrees » (lecture seule)."""
    noms = []
    for tag in ("sons", "entrees"):
        r = subprocess.run(["gh", "api", f"repos/humanabconsulting-bit/clipping-musique-donnees/releases/tags/{tag}",
                            "--jq", ".assets[].name"], capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            noms += [n for n in r.stdout.split() if Path(n).suffix.lower() in
                     {".mp3", ".wav", ".m4a", ".flac", ".aac", ".mp4", ".mov", ".m4v", ".webm"}]
    return noms


def resume(res: dict, campagnes: dict) -> str:
    t = lambda ids: ", ".join(campagnes[i].get("titre", i)[:28] for i in ids) or "—"  # noqa: E731
    lignes = [f"Participer (critères remplis) : {t(res['participer'])}",
              f"À examiner (ambiguës, mises de côté) : {t(res['a_examiner'])}",
              f"En production : {t(res['produire'])}",
              f"Arrêtées (clôturées/épuisées) : {len(res['arreter'])}",
              "Artistes ajoutés (accord général) : " + (", ".join(x["nom"] for x in res.get("artistes_ajoutes", [])) or "—"),
              "Montages à lancer : " + (", ".join(f"{j['artiste']} « {j['titre']} » ×{j['nb']}" for j in res["montages"]) or "—")]
    for c, st in (res.get("statuts") or {}).items():
        b = (res.get("bilan_lancements") or {}).get(c)
        lignes.append(f"  {campagnes[c].get('titre', c)[:28]} : {st}"
                      + (f" (lancées {b['demande']}, produites {b['produit']}, restantes {b['restant']})" if b else ""))
    if res.get("demandes"):
        lignes.append(f"Demandes de ressources à envoyer : {len(res['demandes'])}")
    bloquees = [f"{campagnes[c].get('titre', c)[:28]} ({e['bloque']})" for c, e in res["evaluations"].items() if e.get("bloque")]
    if bloquees:
        lignes.append("En attente de matière : " + ", ".join(bloquees))
    for c, e in res["evaluations"].items():
        if e.get("type") and e.get("decision") == "PRODUIRE":
            lignes.append(f"  {campagnes[c].get('titre', c)[:28]} : type {e['type']}"
                          + (f", morceaux {', '.join(e['morceaux'][:6])}" if e.get("morceaux") else ""))
        r = e.get("recuperation")
        if r:
            src = r.get("source") or {}
            lignes.append(f"  Récupération {campagnes[c].get('titre', c)[:28]} : {r['statut']}"
                          + (f" ({src.get('methode')} {src.get('release', '')})" if src else "")
                          + (f" — {r['blocage']}" if r.get("blocage") else ""))
            for x in r.get("solutions") or []:
                lignes.append(f"    → {x}")
    if res["approuvees"]:
        lignes.append("Approuvées sans opposition : " + ", ".join(res["approuvees"]))
    if res["comptes"]:
        lignes.append("Comptes proposés : " + ", ".join(f"{c}→{n}" for c, n in res["comptes"]))
    return "\n".join(lignes)


def main(argv=None) -> int:
    from .commun import CLIPS, DATA, DECISIONS, ecrire, lire, maintenant, reglages
    p = argparse.ArgumentParser(prog="python -m musique.agence")
    p.add_argument("commande", nargs="?", default="cycle",
                   choices=["cycle", "notification", "notifiee", "demandes", "demandes-notifiees", "commandes", "refaite"])
    p.add_argument("codes", nargs="?", default="")
    p.add_argument("--ecrire", action="store_true")
    p.add_argument("--discret", action="store_true", help="journal public : compteurs seulement, aucun nom")
    a = p.parse_args(argv)
    cfg = reglages()
    try:      # 01/01 : objectifs de réserve choisis dans Studio (sans effet tant que la politique n'est pas activée)
        from . import validation as _validation
        _validation.appliquer_reserve(cfg)
    except Exception as e:  # noqa: BLE001
        print("objectifs de réserve non lus :", type(e).__name__)
    fc = DATA / "campagnes.json"
    camp_fichier = lire(fc, {"campagnes": {}})
    clips, decisions = lire(CLIPS, []), lire(DECISIONS, {})
    etat = lire(DATA / "agence.json", {"version": 1})
    now = datetime.now(timezone.utc)
    if a.commande == "notification":
        texte = notification(clips, decisions, cfg, camp_fichier["campagnes"], {})
        extra = alertes(clips, decisions, camp_fichier["campagnes"], etat, now)
        texte = "\n\n".join(x for x in (extra, texte) if x)
        ecrire(DATA / "agence.json", etat)
        ecrire(DECISIONS, decisions)
        print(texte)
        return 0
    if a.commande == "demandes":
        # 25/12 : UN message court pour toutes les campagnes, seulement ce qui bloque, jamais répété
        print(resume_demandes(etat.get("demandes_en_attente") or []))
        return 0
    if a.commande == "demandes-detail":
        print("\n\n".join(d["texte"] for d in etat.get("demandes_en_attente") or []))
        return 0
    if a.commande == "demandes-notifiees":
        envoyees = etat.setdefault("demandes_notifiees", {})
        for d in etat.get("demandes_en_attente") or []:
            envoyees[d["campagne"]] = d["empreinte"]
        etat["demandes_en_attente"] = []
        ecrire(DATA / "agence.json", etat)
        print(f"{len(envoyees)} demande(s) notée(s) comme envoyées")
        return 0
    if a.commande == "commandes":
        # décisions envoyées depuis Clipping Studio (data/commandes.json) : appliquées une seule fois
        deja = set(etat.get("commandes_appliquees", []))
        n = appliquer_sans_buffer(charger_commandes(), clips, decisions, deja)
        etat["commandes_appliquees"] = sorted(deja)[-2000:]
        ecrire(DATA / "agence.json", etat)
        ecrire(DECISIONS, decisions)
        print(f"{n} décision(s) du Studio appliquée(s)")
        from . import remontage
        par_code, biblio = {c.get("code"): c for c in clips}, lire(DATA / "paroles_verifiees.json", {}) or {}
        for x in a_refaire(clips, decisions):
            c = par_code[x["code"]]
            o = remontage.options_exactes(c, decisions.get(c["id"]) or {}, biblio)
            print(f"A_REFAIRE {x['code']} | {x['consignes']}" + (f" | options exactes du montage (--visuels banque) : {o}" if o else ""))
        return 0
    if a.commande == "refaite":
        # python -m musique.agence refaite M0108=M0118 : la nouvelle version est faite
        ancien, _, nouveau = a.codes.partition("=")
        for c in clips:
            d = decisions.get(c["id"]) or {}
            if c["code"] == ancien and d.get("a_refaire"):
                d["a_refaire"].update(fait=True, nouvelle_version=nouveau, fait_le=maintenant())
                for c2 in clips:
                    if c2["code"] == nouveau:
                        decisions.setdefault(c2["id"], {})["refait_depuis"] = ancien
                ecrire(DECISIONS, decisions)
                print(f"{ancien} : nouvelle version {nouveau} notée")
                return 0
        print(f"{ancien} : aucune demande de nouvelle version")
        return 1
    if a.commande == "notifiee":
        n = noter_notifiees([x for x in a.codes.split(",") if x], clips, decisions, maintenant())
        ecrire(DECISIONS, decisions)
        print(f"{n} vidéo(s) notée(s) comme notifiées")
        return 0
    reg = lire(DATA / "medias.json", {"medias": {}})
    from . import performances
    perf = performances.calculer(clips, decisions, lire(DATA / "stats_2424.json", {}),
                                 lire(DATA / "publications_2424.json", {}), camp_fichier["campagnes"])
    PREFS.clear()
    PREFS.update(perf.get("preferences") or {})
    if a.ecrire:
        ecrire(DATA / "performances.json", perf)
    assets = releases_assets()
    sons = [n for t in ("sons", "entrees") for n in assets.get(t, [])
            if Path(n).suffix.lower() in {".mp3", ".wav", ".m4a", ".flac", ".aac", ".mp4", ".mov", ".m4v", ".webm"}] \
        if assets else sons_disponibles()
    res = cycle(cfg, camp_fichier["campagnes"], clips, decisions, etat, sons, now, ecrire=a.ecrire,
                lancer_montage=lancer_montage_cloud, reg=reg, chercher=sources.chercher, assets=assets,
                banque=lire(DATA / "banque.json", {}), ident=recuperation.identite,
                stats_titres=perf.get("stats_titres"), tracklist=recuperation.tracklist_deezer,
                resoudre=recuperation.resoudre_titre, statut_run=statut_run_cloud, commandes=charger_commandes(),
                passages=lire(DATA / "passages.json", []))
    print(("ÉCRITURE" if a.ecrire and vrai(regl(cfg)["actif"]) else "SIMULATION (rien écrit, rien lancé)"))
    if a.discret:
        print({k: len(v) for k, v in res.items() if isinstance(v, (list, dict)) and k != "evaluations"})
    else:
        print(resume(res, camp_fichier["campagnes"]))
    if a.ecrire and vrai(regl(cfg)["actif"]):
        try:                                   # catalogue par artiste à jour (rapide, sans téléchargement)
            from . import catalogue
            catalogue.main(["construire"])
        except Exception as e:  # noqa: BLE001
            print("catalogue non reconstruit :", type(e).__name__)
        if res.get("artistes_ajoutes") and isinstance(cfg.get("artistes"), list):
            from .commun import CONFIG
            cfg["artistes"] += res["artistes_ajoutes"]
            ecrire(CONFIG, cfg)
        try:                                   # 3.2 : fiches artistes (provisoire → active), seul data/artistes.json est écrit
            from . import fiches_artistes
            fiches_artistes.synchroniser(cfg, camp_fichier["campagnes"])
        except Exception as e:  # noqa: BLE001
            print("fiches artistes non mises à jour :", type(e).__name__)
        ecrire(DATA / "performances.json", perf)
        if EMPREINTES:
            ecrire(DATA / "empreintes_sources.json", {**(lire(DATA / "empreintes_sources.json", {}) or {}), **EMPREINTES})
        from . import registre
        ecrire(DATA / "registre_extraits.json", {"maj": maintenant(), "videos": registre.construire(
            clips, decisions, registre.empreintes_sources(reg, lire(DATA / "empreintes_sources.json", {})),
            (etat.get("exploitation") or {}).get("videos"), lire(DATA / "reservations_extraits.json", []), now)})
        ecrire(fc, camp_fichier)
        ecrire(DECISIONS, decisions)
        try:      # 02/01 : fiches stratégiques des campagnes, pour l'application (lecture seule, jamais bloquant)
            from . import bilan_campagnes
            bilan_campagnes.ecrire_bilan(cfg, camp_fichier["campagnes"], clips, decisions, lire(DATA / "banque.json", {}) or {}, reg or {}, perf or {},
                                         (etat.get("chef") or {}).get("classement"), now)
        except Exception as e:  # noqa: BLE001
            print("fiches stratégiques non mises à jour :", type(e).__name__)
        ecrire(DATA / "agence.json", etat)
        try:      # chantier 3 : remontages standards demandés dans Studio (coupé par défaut : liste seulement)
            from . import releves, remontage
            ag = regl(cfg, charger_commandes())
            allume = vrai(ag.get("remontage_auto")) and vrai(ag["production_auto"]) and not vrai(ag["pause"])
            memoire, sauver = releves.intentions(now) if allume else ({}, None)
            etat["remontages"] = remontage.traiter(clips, decisions, lire(DATA / "paroles_verifiees.json", {}) or {}, actif=allume,
                                                   maintenant=maintenant(), lancer=lancer_montage_cloud, intentions=memoire, sauver=sauver)
            ecrire(DECISIONS, decisions)
            ecrire(DATA / "agence.json", etat)
        except Exception as e:  # noqa: BLE001 — jamais un blocage pour le reste du passage
            print("remontages standards non traités :", type(e).__name__)
        # Préparation locale uniquement, dans le même passage. Aucun appel réseau.
        if not vrai(regl(cfg, charger_commandes())["pause"]):
            from . import soumissions
            chemin = DATA / "soumissions_2424.json"
            soumissions.actualiser_file(chemin, clips, decisions, camp_fichier["campagnes"],
                                       lire(DATA / "publications_2424.json", {}), now)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
