"""CHEF D'AGENCE V2 (chantier 1D, 31/12) : la production part des BESOINS RÉELS de chaque compte.

À chaque passage : comptes opérationnels → créneaux des 72 h → publications confirmées dans Buffer → stock réellement
exploitable → montages en cours → besoin par compte → classement des campagnes → morceaux et variantes → seulement le
nécessaire. Stock suffisant : rien n'est produit. Manque sans solution : alerte.
Aucune dépendance réseau : tout est calculé sur les données données en entrée (utilisable en simulation).
Interrupteur : `agence.chef_v2` (coupé par défaut).
"""
from __future__ import annotations

import math
from collections import Counter
from datetime import datetime, timedelta

from . import albums, exploitation, hybride, registre, strategie, validation, strategie_prod

PARIS = exploitation.PARIS
DEFAUT = {
    # 3/jour → 6 validées + 3 à examiner = 9 par compte. 01/01 (réserve de 7 jours) : couverture_heures 168, puis
    # `disponibles` (validées en plus des créneaux) et `preparation` (en production ou à examiner) ; absents = ancien calcul.
    "objectifs": {"reserve_heures": 48, "couverture_heures": 72, "disponibles": None, "preparation": None},
    "poids": {"potentiel": 25, "remuneration": 20, "urgence": 20, "ressources": 15, "historique": 10, "budget": 10},
    "variantes_max_par_morceau": 6,        # par passage du chef d'agence, tous comptes confondus
    "videos_max_par_cycle": 12, "montages_max_par_cycle": 4, "videos_max_par_montage": 4,
    "decouverte": True,                    # garder une place aux morceaux jamais essayés quand le besoin le permet
    "vues_jour_reference": 200000,         # vues/jour achetées par une campagne « très forte » (potentiel = 1)
    "production_min_heures": 24,           # campagne finie avant : inutile de lancer un montage
    # 01/01 (21 vidéos produites, 20 rouges, puis 12 de plus commandées) : une vidéo rouge n'est pas une réserve, et elle ne
    # doit pas non plus faire commander sans fin. Un morceau qui échoue plusieurs fois pour la même raison sur un compte est
    # mis en attente (les autres morceaux continuent) ; il reprend seul quand ses vidéos bloquées sont réglées.
    "stock": {"rouges_meme_cause": 2,      # vidéos rouges d'un même morceau et d'un même compte, pour la même raison → suspendu
              "rouges_max_par_piste": 3,   # … ou toutes raisons confondues
              "morceaux_meme_cause_artiste": 2,   # morceaux d'un artiste suspendus pour la même raison sur un compte → l'artiste
                                                  # y est mis en attente pour cette raison (ex. plus d'ouverture propre)
              "attente_max_par_compte": 0,   # 0 = pas de plafond (décision du 01/01 au soir : des vidéos qui attendent le
                                             # propriétaire n'arrêtent jamais un compte entier) ; > 0 = plafond voulu
              "reprises": [],              # « artiste/morceau » ou « artiste/morceau@compte » : un nouvel essai autorisé
              # 02/01 (audit de la réserve) : false = comme avant, une vidéo bloquée (paroles à relire, extraits communs)
              # réduit le besoin de production de TOUT son compte. true = elle ne compte plus comme couverture : seul son
              # morceau est freiné (mise en attente après des échecs répétés), les autres morceaux, artistes et campagnes
              # peuvent être commandés. Aucun seuil de qualité n'est touché. Coupé par défaut.
              "bloquees_hors_besoin": False,
              # 02/01 (suite de l'audit), chacun coupé par défaut = comportement d'avant :
              # une vidéo arrêtée au contrôle qualité (états « qualite », « duree ») compte dans le numéro de variante et dans
              # le frein par morceau. Sans cela la même demande est recalculée à chaque passage puis retirée (« déjà livrée »).
              "controle_dans_variantes": False,
              # un défaut de PAROLES tient au morceau, pas au compte : le morceau attend sur tous les comptes.
              "paroles_tous_comptes": False,
              # une vidéo bloquée par décision du propriétaire ne consomme plus la matière de l'artiste (plafond par morceau).
              "decision_hors_matiere": False,
              # l'écran « lancements » ne montre que les montages réellement gardés, et l'alerte dit la vraie raison.
              "lancements_reels": False},
}
NEUTRE = 0.5
DELAI_MIN = timedelta(minutes=40)


# 02/01 : incidents écrits pour Studio et notifiés une fois (musique/incidents.py). Coupé par défaut.
DEFAUT["incidents"] = {"actif": False, "deficit_persistant_heures": 6,     # un déficit de réserve devient un incident après 6 h
                       "urgent_apres_heures": 24,                          # un incident « à faire » devient urgent après 24 h
                       "fin_proche_jours": 3}                              # campagne qui finit dans 3 jours : urgent tout de suite


def regles(cfg: dict) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAUT.items()}
    for k, v in ((cfg.get("agence") or {}).get("chef") or {}).items():
        out[k] = {**out[k], **v} if isinstance(out.get(k), dict) and isinstance(v, dict) else v
    return out


def actif(cfg: dict) -> bool:
    return (cfg.get("agence") or {}).get("chef_v2") is True


# ---------------------------------------------------------------- planning
def _date(t):
    return exploitation.instant(t)


def planning(cfg: dict, tableau: dict, clips: list[dict], decisions: dict, camps: dict, reg: dict, now: datetime,
             horizon: int = 72, avec_examiner: bool = False, scores: dict | None = None, prevision: bool = False) -> dict:
    """Remplit les créneaux libres, heure par heure et tous comptes ensemble. Une vidéo = un créneau. Jamais deux
    vidéos d'un même morceau aux extraits communs sur deux comptes le même jour ; sinon la diversité est une préférence."""
    par_code = {c["code"]: c for c in clips if c.get("code")}
    dates, prises, lignes, manquants, ecartees = {}, {}, [], [], {}
    for code, f in reg.items():                       # déjà publiées ou programmées : elles comptent dans la journée
        d = decisions.get((par_code.get(code) or {}).get("id"), {})
        e = (tableau["videos"].get(code) or {}).get("etat")
        t = _date(d.get("prevu_le")) if e in ("buffer", "planifie") else _date(d.get("publie_le")) \
            if e in ("publie", "soumise", "a_confirmer") else None
        if t:
            dates[code] = registre.jour(t)
            if e in ("buffer", "planifie"):
                prises[(f["compte"], t.astimezone(PARIS))] = (code, e)
    # 02/01 : envoi au résultat inconnu → la vidéo est peut-être dans Buffer. Son créneau n'est donné à personne.
    douteux = set()
    for d in decisions.values():
        x = d.get("envoi_a_verifier") if isinstance(d, dict) else None
        if isinstance(x, dict) and (t := _date(x.get("prevu") or d.get("prevu_le"))):
            douteux.add((x.get("chaine") or d.get("chaine"), t.astimezone(PARIS)))
    # `prevision` (calcul des besoins, rien n'est écrit) : un contrôle Buffer seulement trop vieux ne vide pas le stock,
    # sinon le chef refabriquerait des vidéos qui existent déjà. Le vrai planning exige toujours un contrôle récent.
    comptes = {n: k for n, k in tableau["comptes"].items() if (k["ok"] is True or prevision and k.get("ancien")) and not k["pause"]}
    etats = ("pret", "examiner") if avec_examiner else ("pret",)
    libres = [k for k, v in tableau["videos"].items() if v["etat"] in etats and not v.get("double") and v["compte"] in comptes and k in reg]
    jour_son = Counter((dates[k], reg[k]["compte"], reg[k]["morceau"]) for k in dates)
    priorites, regle_prod = strategie_prod.active("priorites", cfg), strategie_prod.regles(cfg)
    campagne_de = lambda code: (decisions.get((par_code.get(code) or {}).get("id")) or {}).get("campagne")  # noqa: E731
    jour_camp = Counter((dates[k], reg[k]["compte"], campagne_de(k)) for k in dates)
    slots = sorted((t, n) for n, k in comptes.items() for t in exploitation.creneaux(k, now, horizon))
    for t, nom in slots:
        if (nom, t) in prises:
            code, e = prises[(nom, t)]
            lignes.append({"compte": nom, "quand": t, "code": code, "etat": e})
            continue
        if (nom, t) in douteux:
            continue
        jour = t.date().isoformat()
        choix = []
        for code in libres:
            c, f = par_code[code], reg[code]
            d = decisions.get(c["id"], {})
            if f["compte"] != nom or t < now + DELAI_MIN:
                continue
            fin = (camps.get(d.get("campagne")) or {}).get("date_fin") or ""
            if fin and jour > fin[:10]:
                continue
            voulu = _date(d.get("horaire_propose")) if d.get("reporte_le") or d.get("remplace") else None
            if voulu and voulu > now and t < voulu.astimezone(PARIS):
                continue                              # report demandé par le propriétaire : jamais avant cette heure
            conflits = registre.du_jour(f, jour, reg, dates)
            if conflits:
                ecartees.setdefault(code, []).append({"jour": jour, **conflits[0]})
                continue
            etat = tableau["videos"][code]["etat"]
            note = (scores or {}).get(d.get("campagne"), 50) + (1000 if voulu and voulu.astimezone(PARIS) == t else 0)
            note += 500 if etat == "pret" else 0      # une vidéo déjà validée passe avant une vidéo à examiner
            note -= 15 * jour_son[(jour, nom, f["morceau"])]                              # diversité : préférence
            if priorites and d.get("campagne") and jour_camp[(jour, nom, d["campagne"])] >= regle_prod["par_compte_et_jour"]:
                note -= 2000                          # 02/01 : une campagne occupe deux des trois créneaux ; le 3e seulement à défaut
            note += 10 * max(0, 5 - (datetime.fromisoformat(fin[:10]).date() - t.date()).days) if fin else 0
            choix.append((note, code))
        if not choix:
            manquants.append({"compte": nom, "quand": t})
            continue
        code = max(choix, key=lambda x: (x[0], x[1]))[1]
        libres.remove(code)
        dates[code] = jour
        jour_son[(jour, nom, reg[code]["morceau"])] += 1
        jour_camp[(jour, nom, campagne_de(code))] += 1
        lignes.append({"compte": nom, "quand": t, "code": code, "etat": tableau["videos"][code]["etat"], "nouveau": True})
    places = {x["code"] for x in lignes}
    return {"lignes": lignes, "manquants": manquants, "collisions": {k: v for k, v in ecartees.items() if k not in places},
            "deplacees": sorted(k for k in ecartees if k in places)}


# ---------------------------------------------------------------- besoins
CAUSES = (("controle_indisponible", ("contrôle du fichier exporté indisponible", "contrôle qualité absent", "non mesuré")),
          ("ouverture", ("ouverture", "début avec l'artiste", "artiste non confirmé")),
          ("synchronisation", ("synchronisation incertaine", "son décalé", "décalage entre le son")),
          ("paroles_absentes", ("passage chanté sans paroles", "paroles visibles sur", "paroles absentes", "paroles non vérifiées")),
          ("paroles_incertaines", ("transcrites à l'écoute", "trop incertain", "passage du morceau incertain", "paroles")),
          ("nudite", ("nudité",)), ("extraits", ("extraits trop proches", "autre version de cette vidéo")),
          ("decision", ("refusée par", "bloquée", "vérification demandée", "modification demandée", "validation personnelle")))
CORRIGEABLES = {"ouverture", "synchronisation", "paroles_absentes"}      # une correction automatique existe (si elle est allumée)
PAROLES = ("paroles_absentes", "paroles_incertaines")       # défauts qui tiennent au morceau, quel que soit le compte
ARRETEES = ("qualite", "duree")                             # vidéo arrêtée au contrôle qualité avant la salle
EN_VIE = {"pret": "publiables", "planifie": "publiables", "buffer": "programmees", "a_verifier": "programmees",
          "a_confirmer": "publiees", "publie": "publiees", "soumise": "publiees"}


def causes(motifs) -> list[str]:
    """Familles de blocage d'une vidéo rouge, dans l'ordre de la table (« autre » si rien n'est reconnu)."""
    out = []
    for m in motifs or []:
        fam = next((nom for nom, mots in CAUSES if any(x in str(m).lower() for x in mots)), "autre")
        if fam not in out:
            out.append(fam)
    return out


def sante(cfg: dict, tableau: dict, clips: list[dict], decisions: dict, reg: dict, en_production: dict | None = None) -> dict:
    """Où en est chaque vidéo, par compte, et quels morceaux échouent de façon répétée. Aucune écriture.
    Classes : publiables, programmees, publiees, en_fabrication, corrigeables (correction automatique allumée),
    attente_humaine, inutilisables."""
    st = regles(cfg)["stock"]
    par_code = {c["code"]: c for c in clips if c.get("code")}
    comptes = {nom: Counter(en_fabrication=int((en_production or {}).get(nom, 0))) for nom in tableau["comptes"]}
    pistes = {}
    for code, v in tableau["videos"].items():
        nom, c = v.get("compte") or "", par_code.get(code) or {}
        k = comptes.setdefault(nom, Counter())
        d = decisions.get(c.get("id")) or {}
        rouge = v["etat"] in ("examiner", "paroles") and (v.get("niveau") == "rouge" or v["etat"] == "paroles")
        if v["etat"] in EN_VIE:
            k[EN_VIE[v["etat"]]] += 1
        elif v["etat"] == "examiner" and not rouge:
            k["publiables" if validation.autorise(cfg, nom, "validation") else "attente_humaine"] += 1
        elif rouge:
            fam = causes((d.get("controle_auto") or {}).get("motifs")) or ["paroles_incertaines" if v["etat"] == "paroles" else "autre"]
            auto = set(fam) <= CORRIGEABLES and validation.autorise(cfg, nom, "correction")
            k["corrigeables" if auto else "attente_humaine"] += 1
            if code in reg and c.get("artiste"):
                p = pistes.setdefault(((c["artiste"], reg[code]["morceau"]), nom), {"codes": [], "causes": Counter()})
                p["codes"].append(code)
                p["causes"].update(fam)
        else:
            k["inutilisables"] += 1
            if st.get("controle_dans_variantes") is True and v["etat"] in ARRETEES and code in reg and c.get("artiste"):
                # arrêtée au contrôle : un échec du morceau sur ce compte, compté par le frein comme une vidéo rouge
                fam = ["duree"] if v["etat"] == "duree" else causes((c.get("controle_qualite") or {}).get("motifs")) or (
                    ["ouverture"] if (c.get("ouverture") or {}).get("a_verifier") else ["controle_qualite"])
                p = pistes.setdefault(((c["artiste"], reg[code]["morceau"]), nom), {"codes": [], "causes": Counter()})
                p["codes"].append(code)
                p["causes"].update(fam)
    libres = {str(x).lower() for x in st.get("reprises") or []}
    for ((artiste, morceau), nom), p in pistes.items():
        cause, n = max(p["causes"].items(), key=lambda x: x[1])
        repris = {f"{artiste}/{morceau}".lower(), f"{artiste}/{morceau}@{nom}".lower()} & libres
        p["suspendue"] = not repris and (n >= st["rouges_meme_cause"] or len(p["codes"]) >= st["rouges_max_par_piste"])
        p["cause"] = cause if n >= st["rouges_meme_cause"] else "plusieurs raisons"
    artistes = {}
    par_artiste = Counter((artiste, nom, p["cause"]) for ((artiste, _), nom), p in pistes.items()
                          if p["suspendue"] and p["cause"] != "plusieurs raisons")
    for (artiste, nom, cause), n in par_artiste.items():
        if n >= st["morceaux_meme_cause_artiste"] and f"{artiste}@{nom}".lower() not in libres and artiste.lower() not in libres:
            artistes[(artiste, nom)] = {"cause": cause, "morceaux": n}
    partout = {}
    if st.get("paroles_tous_comptes") is True:      # paroles en défaut sur un compte : le même morceau attend partout
        for ((artiste, morceau), nom), p in pistes.items():
            if p["suspendue"] and p["cause"] in PAROLES and f"{artiste}/{morceau}".lower() not in libres:
                partout.setdefault((artiste, morceau), {"cause": p["cause"], "comptes": []})["comptes"].append(nom)
    return {"comptes": {n: dict(k) for n, k in comptes.items()}, "pistes": pistes, "artistes": artistes, "partout": partout}


def besoins_comptes(cfg: dict, tableau: dict, plan: dict, en_production: dict, now: datetime, etat_stock: dict | None = None) -> dict:
    """Besoin de PRODUCTION par compte. Objectif : réserve validée de 48 h (6) + réserve à examiner (3) = 72 h (9)."""
    r = regles(cfg)["objectifs"]
    out = {}
    for nom, k in tableau["comptes"].items():
        parjour = k["capacite"]
        obj48, obj72 = parjour * r["reserve_heures"] // 24, parjour * r["couverture_heures"] // 24
        # 02/01 : réserve propre au compte (`reserve_jours` de sa chaîne, ex. 7 jours × 3 par jour = 21 créneaux).
        # Absente ou invalide : objectif commun, comme avant.
        propre = next((ch.get("reserve_jours") for ch in cfg.get("chaines") or [] if ch.get("nom") == nom), None)
        if isinstance(propre, (int, float)) and not isinstance(propre, bool) and propre > 0:
            obj72 = int(parjour * propre)
        lignes = [x for x in plan["lignes"] if x["compte"] == nom]
        n = Counter(x["etat"] for x in lignes)
        ouvert = (k["ok"] is True or bool(k.get("ancien"))) and not k["pause"]
        validees = n["buffer"] + n["planifie"] + n["pret"]
        prod = en_production.get(nom, 0)
        # 31/12 : déjà montées, en attente de la relecture des paroles par le propriétaire. Elles ne sont PAS utilisables
        # (ni planning, ni réserve), mais en refaire d'autres ne servirait à rien : elles réduisent le besoin de production.
        # 01/01 (validation automatique) : une vidéo « à examiner » classée rouge n'est pas une réserve utilisable ; on en
        # retire au plus la part « à examiner » de l'objectif, pour ne jamais commander sans fin. Les vidéos bloquées par
        # leurs paroles comptent comme avant (refaire le même passage redonnerait les mêmes paroles).
        auto = validation.autorise(cfg, nom, "validation")
        relire = sum(1 for v in tableau["videos"].values() if (v["etat"] == "paroles" and not v.get("double") or v.get("correction_prevue")
                                                                  or v.get("conflit_extraits"))
                     and v["compte"] == nom)
        rouges = sum(1 for x in lignes if x["etat"] == "examiner" and auto
                     and (tableau["videos"].get(x["code"]) or {}).get("niveau") == "rouge")
        # 01/01 au soir : une vidéo rouge ne compte JAMAIS dans la réserve (avant : au-delà de 15, elles la gonflaient).
        # Ce qui empêche de commander sans fin, c'est la mise en attente des morceaux qui échouent et le plafond du compte.
        # 02/01 (audit) : avec `stock.bloquees_hors_besoin`, seules les corrections DÉJÀ décidées gardent leur place ; les
        # vidéos bloquées ne couvrent plus rien (58 vidéos bloquées couvraient 55 créneaux sur 60 : plus aucune commande).
        hors_besoin = regles(cfg)["stock"].get("bloquees_hors_besoin") is True
        garde = sum(1 for v in tableau["videos"].values() if v.get("correction_prevue") and v["compte"] == nom) if hors_besoin else relire
        couvert = validees + n["examiner"] - rouges + prod + garde
        plus = sum(x for x in (r.get(k) for k in ("disponibles", "preparation")) if type(x) is int and x >= 0)
        total = obj72 + plus
        if plus:      # réserve au-delà des créneaux : le stock validé ou à examiner qui n'a pas trouvé de créneau compte aussi
            places = {x["code"] for x in lignes}
            couvert += sum(1 for k, v in tableau["videos"].items() if v["compte"] == nom and v["etat"] in ("pret", "examiner")
                           and not v.get("double") and not v.get("conflit_extraits") and k not in places
                           and not (auto and v.get("niveau") == "rouge"))
        attente = ((etat_stock or {}).get("comptes") or {}).get(nom, {}).get("attente_humaine", 0)
        plafond = int(regles(cfg)["stock"]["attente_max_par_compte"] or 0)
        plein = etat_stock is not None and plafond > 0 and attente >= plafond
        if plein:
            ouvert_prod = False
        else:
            ouvert_prod = ouvert
        # 02/01 : un compte sans identité visuelle ACTIVE ne reçoit aucune commande (son montage serait refusé : plus
        # jamais de rose par défaut). Ne joue que si les réglages ont des identités ; celles des comptes en place existent.
        sans_identite = bool(cfg.get("identites")) and not run_identite(cfg, nom)
        if sans_identite:
            ouvert_prod = False
        out[nom] = {"operationnel": ouvert, "connexion": k.get("connexion"), "objectif_48h": obj48, "objectif_72h": obj72,
                    "attente_humaine": attente, "plafond_attente": plein,
                    "programmees": n["buffer"], "confirmees": k.get("confirmees", 0), "validees": n["planifie"] + n["pret"],
                    "a_examiner": n["examiner"], "en_production": prod, "a_relire": relire,
                    **({"bloquees_hors_besoin": relire - garde} if hors_besoin else {}),
                    "couvert_48h": sum(1 for x in lignes if x["etat"] != "examiner" and x["quand"] < now + timedelta(hours=48)),
                    "a_valider": max(0, obj48 - validees) if ouvert else 0,
                    "objectif": total, "horizon_h": r["couverture_heures"], "bloquees": rouges,
                    "a_produire": max(0, total - couvert) if ouvert_prod else 0}
        if sans_identite:
            out[nom]["identite_manquante"] = True
    return out


def run_identite(cfg: dict, nom: str) -> bool:
    """Le compte a-t-il une identité visuelle active (réglages + modifications de Studio) ?"""
    from .comptes_regles import identite_du_compte      # module léger : le passage du chef n'installe pas les outils de montage
    return not identite_du_compte(cfg, nom).get("bloque")


# ---------------------------------------------------------------- classement des campagnes
def vitesse_budget(cid: str, etat: dict) -> float | None:
    """€ dépensés par jour, d'après nos lectures successives du site (au moins 3 h d'écart). None = inconnu."""
    pts = {}
    for x in (etat.get("budgets") or {}).get(cid, []):
        pts[x.get("lu")] = x.get("restant")
    for x in (etat.get("lectures_budget") or {}).get(cid, []):
        pts[x.get("le")] = x.get("budget")
    serie = sorted((t, v) for k, v in pts.items() if (t := _date(k)) and isinstance(v, (int, float)))
    if len(serie) < 2 or serie[-1][0] - serie[0][0] < timedelta(hours=3):
        return None
    jours = (serie[-1][0] - serie[0][0]).total_seconds() / 86400
    return max(0.0, (serie[0][1] - serie[-1][1]) / jours)


def par_1000(c: dict) -> float | None:
    r = c.get("remuneration") or {}
    if r.get("type") == "vues" and r.get("montant") is not None and r.get("pour_vues"):
        return r["montant"] * 1000 / r["pour_vues"]
    return None


def noter(cid: str, c: dict, etat: dict, now: datetime, poids: dict, ressources: float, historique: float | None,
          reference_vues: float) -> dict:
    """Note sur 100. Donnée absente → valeur NEUTRE (0,5), comptée dans `incertitude` (part de la note non prouvée)."""
    tarif, budget = par_1000(c), float(c.get("budget_restant") or 0)
    vitesse = vitesse_budget(cid, etat)
    try:
        jours = (datetime.fromisoformat(str(c.get("date_fin"))[:10]).date() - now.astimezone(PARIS).date()).days + 1
    except ValueError:
        jours = None
    epuise = budget / vitesse if vitesse else None
    reste = min([x for x in (jours, epuise) if x is not None], default=None)
    vues = vitesse / tarif * 1000 if vitesse is not None and tarif else None
    brut = {
        "potentiel": math.sqrt(min(1.0, vues / reference_vues)) if vues is not None else None,
        "remuneration": min(1.0, tarif / 1.2) if tarif is not None else None,
        "urgence": max(0.0, min(1.0, 1 - (reste - 1) / 13)) if reste is not None else None,
        "ressources": ressources, "historique": historique, "budget": min(1.0, math.sqrt(budget / 1000)),
    }
    total = sum(poids.values()) or 1
    notes = {k: round(100 * poids[k] / total * (NEUTRE if brut[k] is None else brut[k]), 1) for k in poids}
    inconnus = [k for k in poids if brut[k] is None]
    return {"note": round(sum(notes.values()), 1), "detail": notes, "inconnus": inconnus,
            "incertitude": round(sum(poids[k] for k in inconnus) / total, 2), "jours_utiles": None if reste is None else round(reste, 1),
            "euros_par_jour": None if vitesse is None else round(vitesse, 1), "vues_par_jour": None if vues is None else round(vues)}


def secondes_artiste(banque: dict, cle: str) -> float:
    return sum(float(p.get("duree") or 0) for p in ((banque or {}).get(f"banque-{cle}") or {}).values())


def historique_artiste(perf: dict, cle: str) -> float | None:
    """0,5 = dans la moyenne de nos comptes ; None tant que les chiffres manquent (moins de 2 vidéos)."""
    vids = (perf or {}).get("videos") or {}
    par = (perf or {}).get("par_morceau") or {}
    lot = [(v["vues_moyennes"], v["videos"]) for k, v in par.items() if k.startswith(cle + "/")]
    if not vids or sum(n for _, n in lot) < 2:
        return None
    moy = sum(v.get("vues") or 0 for v in vids.values()) / len(vids)
    mien = sum(a * n for a, n in lot) / sum(n for _, n in lot)
    return min(1.0, mien / moy / 2) if moy else None


def clip_de_campagne(medias: dict | None, cid: str, cle: str, titre: str) -> tuple[str, float] | None:
    """(fichier, secondes) du clip officiel COMPLET rattaché à la campagne, vérifié, avec son ; None s'il manque une preuve."""
    for m in ((medias or {}).get("medias") or {}).values():
        q = m.get("qualite") or {}
        if m.get("type") != "clip_officiel" or cid not in (m.get("campagnes") or []) or m.get("statut") != "QUALITE_VERIFIEE" \
                or q.get("ok") is not True or not q.get("audio") or not q.get("video") or m.get("son") is False \
                or m.get("autorisation", "inconnue") in (None, "", "inconnue") or float(m.get("duree") or 0) < 60 \
                or agence_simplifier(m.get("artiste")) != agence_simplifier(cle) or strategie.norm(m.get("titre")) != strategie.norm(titre):
            continue
        for e in m.get("emplacements") or []:
            if e.startswith("release:entrees/"):
                return e.rsplit("/", 1)[-1], float(m["duree"])
    return None


def agence_simplifier(x) -> str:
    from .artistes_sources import slug
    return slug(str(x or ""))


# ---------------------------------------------------------------- pistes (morceau d'une campagne, prêt à monter)
def pistes(camps: dict, evals: dict, sons: list[str], banque: dict, listes: dict, medias: dict | None, cfg: dict,
           now: datetime, trouver=None) -> tuple[list[dict], dict]:
    """Morceaux réellement montables. Conditions OBLIGATOIRES d'abord : campagne rejointe, active, budget lu et > 0
    (même quelques euros), assez de temps, accord, son présent, images présentes. Sinon : motif, aucune production."""
    a, r = cfg.get("agence") or {}, regles(cfg)
    aujourd_hui = now.astimezone(PARIS).date().isoformat()
    out, refus = [], {}
    for cid, c in camps.items():
        ev = evals.get(cid) or {}
        if c.get("statut") in ("TERMINEE", "IGNOREE", "DECOUVERTE", "ANALYSEE", "ELIGIBLE"):
            continue
        if cid in (a.get("campagnes_en_pause") or []):
            refus[cid] = "campagne suspendue"
        elif not exploitation.campagne_ok(c, aujourd_hui):
            refus[cid] = "campagne terminée, fermée ou budget incertain"
        elif ev.get("decision") != "PRODUIRE":
            refus[cid] = " ; ".join(ev.get("motifs") or []) or "campagne à examiner"
        elif c.get("date_fin") and datetime.fromisoformat(c["date_fin"][:10]).replace(tzinfo=PARIS) + timedelta(days=1) \
                < now + timedelta(hours=r["production_min_heures"]):
            refus[cid] = "fin trop proche pour un nouveau montage"
        if cid in refus:
            continue
        cle = ev["artiste"]
        projet = strategie.type_campagne(c)["type"] in albums.PROJETS
        titres = listes.get(cid, []) if projet else [strategie.titre_campagne(c)[1]]
        if projet and not titres:
            refus[cid] = "tracklist de l'album pas encore vérifiée"
            continue
        secondes = secondes_artiste(banque, cle)
        if not secondes and not projet and strategie_prod.active("compositions", cfg) and (clip := clip_de_campagne(medias, cid, cle, titres[0])):
            # 02/01 : pas de banque d'images, mais le clip officiel complet est là → il sert de base (son et images), avec du lifestyle
            out.append({"campagne": cid, "artiste": cle, "titre": titres[0], "morceau": albums.cle_titre(titres[0], cle), "source": clip[0],
                        "projet": False, "secondes_artiste": clip[1], "mode": "base"})
            continue
        if not secondes:
            refus[cid] = "aucune image de l'artiste"
            continue
        for t in titres:
            son = (trouver(cid, cle, t) if trouver else "") or albums.son_du_morceau(sons, cle, t)
            if son:
                out.append({"campagne": cid, "artiste": cle, "titre": t, "morceau": albums.cle_titre(t, cle), "source": son,
                            "projet": projet, "secondes_artiste": secondes})
        if not any(p["campagne"] == cid for p in out):
            refus[cid] = "aucun son complet disponible"
    return out, refus


def plafond(p: dict, c: dict, r: dict, deja: int, vues_moyennes: float, hors_matiere: int = 0) -> int:
    """Variantes possibles pour CE morceau maintenant : matière (≈ 13 s de l'artiste par vidéo), budget restant.
    `hors_matiere` : vidéos comptées dans `deja` mais qui ne consomment pas la matière (bloquées par décision)."""
    par_video = 13 * (strategie_prod.regles()["images_differentes_min"] if strategie_prod.active("reutilisation") else 1)
    matiere = max(1, int(p["secondes_artiste"] // par_video)) - max(0, deja - hors_matiere)
    tarif = par_1000(c)
    budget = math.ceil(float(c.get("budget_restant") or 0) / tarif * 1000 / max(vues_moyennes, 1000)) if tarif else 1
    if p.get("max"):
        return p["max"]
    return max(0, min(r["variantes_max_par_morceau"], matiere, budget - deja))


def repartir(besoins: dict, lot: list[dict], camps: dict, scores: dict, stock: Counter, cfg: dict, perf: dict | None = None,
             suspendues: set | None = None, secours: dict | None = None, now: datetime | None = None,
             hors_matiere: Counter | None = None) -> list[dict]:
    """Attribue les vidéos UNE PAR UNE à la piste la plus utile à cet instant : le nombre de variantes découle de la
    note, de ce qui existe déjà et de la matière ; aucun nombre fixé d'avance. `stock` : {(morceau, compte): vidéos en vie}."""
    r = regles(cfg)
    reste = {n: b["a_produire"] for n, b in besoins.items() if b["a_produire"] > 0}
    vids = (perf or {}).get("videos") or {}
    moy = sum(v.get("vues") or 0 for v in vids.values()) / len(vids) if vids else 0
    cle = lambda p: (p["artiste"], p["morceau"])  # noqa: E731
    total = lambda p: sum(n for (m, _), n in stock.items() if m == cle(p))  # noqa: E731
    places = {id(p): plafond(p, camps[p["campagne"]], r, total(p), moy, (hors_matiere or {}).get(cle(p), 0)) for p in lot}
    faits, jobs = Counter(), {}

    def permis(p, nom):
        ok = camps[p["campagne"]].get("comptes_compatibles")
        n = jobs.get((id(p), nom), {}).get("nb", 0)
        return places[id(p)] > faits[id(p)] and (not ok or nom in ok) and n < r["videos_max_par_montage"] \
            and (cle(p), nom) not in (suspendues or ()) and (p.get("artiste"), nom) not in (suspendues or ()) \
            and (n or len(jobs) < r["montages_max_par_cycle"]) \
            and (not secours or nom not in secours or p["campagne"] in secours[nom]) \
            and (not besoins[nom].get("lancement_seul") or p["campagne"] in besoins[nom]["lancement_seul"])      # compte hybride : secours permis ici ?

    def valeur(p, nom):
        note = scores[p["campagne"]]["note"]
        if now is not None and not strategie_prod.active("priorites", cfg):         # priorité aux campagnes récentes, pour les comptes qui la demandent (absente = × 1)
            note *= hybride.bonus_nouveaute(cfg, nom, camps[p["campagne"]], now)
        ici = stock[(cle(p), nom)] + jobs.get((id(p), nom), {}).get("nb", 0)
        # chaque vidéo de plus sur un même morceau vaut 15 % de moins ; regrouper dans un montage déjà ouvert aide un peu
        return note * 0.85 ** (ici + 0.5 * (total(p) + faits[id(p)] - ici)) * (1.05 if (id(p), nom) in jobs else 1)

    def ajouter(p, nom):
        j = jobs.setdefault((id(p), nom), {**{k: p[k] for k in ("campagne", "artiste", "titre", "source", "projet", "mode", "options") if k in p},
                                           "compte": nom, "nb": 0, "note": scores[p["campagne"]]["note"], "deja": total(p)})
        j["nb"] += 1
        faits[id(p)] += 1
        reste[nom] -= 1

    limite = min(r["videos_max_par_cycle"], sum(reste.values()))
    # 02/01 : un compte marqué `production_apres_les_autres` (nouveau compte, réserve vide) ne passe qu'une fois les autres
    # comptes servis : son gros besoin ne retire rien aux comptes en place. Aucun compte marqué = ordre habituel.
    apres = {str(ch.get("nom")) for ch in cfg.get("chaines") or [] if ch.get("production_apres_les_autres") is True}
    # … et leur part du passage se calcule sans lui : la place « découverte » ne s'ouvre pas à cause de son besoin.
    avant = [n for n in reste if n not in apres]
    limite_decouverte = min(limite, sum(reste[n] for n in avant)) if apres and avant else limite
    if r["decouverte"] and limite_decouverte >= 4:     # découverte : le meilleur morceau jamais essayé a une place
        nom = max(avant or reste, key=reste.get)
        bonus = lambda p: 1.0 if now is None or strategie_prod.active("priorites", cfg) else hybride.bonus_nouveaute(cfg, nom, camps[p["campagne"]], now)  # noqa: E731
        neufs = [(scores[p["campagne"]]["note"] * bonus(p), -i, p) for i, p in enumerate(lot) if not total(p)]
        neufs = [x for x in neufs if permis(x[2], nom)]
        if neufs:
            ajouter(max(neufs, key=lambda x: x[:2])[2], nom)
            next(iter(jobs.values()))["decouverte"] = True
    while sum(faits.values()) < limite:
        choix = [(reste[n], valeur(p, n), -i, p, n) for n in reste if reste[n] > 0 for i, p in enumerate(lot) if permis(p, n)]
        if apres:
            choix = [x for x in choix if x[4] not in apres] or choix
        if not choix:
            break
        _, _, _, p, nom = max(choix, key=lambda x: x[:3])
        ajouter(p, nom)
    return sorted(jobs.values(), key=lambda j: (j["compte"] in apres, -j["note"]))      # comptes « après les autres » en dernier


# ---------------------------------------------------------------- passage complet
def en_production(en_cours: dict, bilan: dict) -> tuple[dict, Counter]:
    """Vidéos encore attendues des montages lancés : ({compte: n}, {(morceau, compte): n})."""
    par_compte, par_son = Counter(), Counter()
    for cid, v in (en_cours or {}).items():
        lot = v.get("pistes") or {"": v}
        b = bilan.get(cid) or {}
        reste = b.get("restant", sum(int(x.get("nb") or 0) for x in lot.values()))
        par_piste = b.get("restant_pistes") or {}
        for cle, x in lot.items():
            if cle in par_piste:                        # 01/01 : ce qui manque à CETTE piste, pas le restant global
                n = min(int(par_piste[cle]), int(x.get("nb") or 0))     # distribué dans l'ordre d'insertion
            else:
                n = min(reste, int(x.get("nb") or 0))
                reste -= n
            par_compte[x.get("compte") or ""] += n
            par_son[((x.get("artiste"), albums.cle_titre(x.get("titre") or "", x.get("artiste") or "")), x.get("compte") or "")] += n
    return dict(par_compte), par_son


def lancements_prioritaires(cfg: dict, besoins: dict, camps: dict, lot: list[dict], tableau: dict, decisions: dict, clips: list[dict],
                            prod: dict, now: datetime) -> None:
    """02/01 : une réserve déjà pleine n'empêche pas de se positionner sur une campagne nouvelle ou rendue prioritaire.
    Chaque compte en place reçoit de quoi faire ses premières vidéos (`par_compte_et_jour`), pas davantage."""
    if not strategie_prod.active("priorites", cfg):
        return
    ids = {c.get("code"): c.get("id") for c in clips}
    vivantes = Counter((v["compte"], (decisions.get(ids.get(k)) or {}).get("campagne")) for k, v in tableau["videos"].items()
                       if v["etat"] in ("pret", "planifie", "buffer", "examiner", "paroles", "publie", "soumise", "a_confirmer"))
    visees = {p["campagne"] for p in lot if strategie_prod.niveau(p["campagne"], camps[p["campagne"]], now, cfg)[0] <= 1}
    for nom, b in besoins.items():
        if not b.get("operationnel") or not visees:
            continue
        manque = {cid: strategie_prod.regles(cfg)["par_compte_et_jour"] - vivantes[(nom, cid)] for cid in visees
                  if not camps[cid].get("comptes_compatibles") or nom in camps[cid]["comptes_compatibles"]}
        manque = {k: v for k, v in manque.items() if v > 0}
        deja = b.get("en_production") or 0
        n = sum(manque.values()) - (deja if isinstance(deja, int) else 0)
        if n > b["a_produire"]:
            if b["a_produire"] == 0:
                b["lancement_seul"] = sorted(manque)
            b.update(a_produire=n, lancement_prioritaire=sorted(manque))


def passage(cfg: dict, camps: dict, evals: dict, clips: list[dict], decisions: dict, etat: dict, tableau: dict, reg: dict,
            sons: list[str], banque: dict, listes: dict, now: datetime, *, medias=None, perf=None, en_cours=None,
            bilan=None, trouver=None, filtrer=None, autres=(), bibliotheques=None, registre_natif=None) -> dict:
    """Les 10 étapes du chef d'agence, sans rien lancer. `filtrer(jobs)` retire les pistes en attente (paroles, échecs)."""
    r = regles(cfg)
    lot, refus = pistes(camps, evals, sons, banque, listes, medias, cfg, now, trouver)
    for j in autres:       # campagnes sans son séparé (interview, vidéo officielle 2424) : inventaire existant réutilisé
        if (j["campagne"], albums.cle_titre(j["titre"], j["artiste"])) not in {(p["campagne"], p["morceau"]) for p in lot} \
                and j.get("mode") == "base" and exploitation.campagne_ok(camps[j["campagne"]], now.astimezone(PARIS).date().isoformat()):
            lot.append({**{k: j[k] for k in ("campagne", "artiste", "titre", "source")}, "projet": bool(j.get("projet")), "max": j["nb"],
                        "mode": "base", "options": j.get("options", ""), "morceau": albums.cle_titre(j["titre"], j["artiste"]),
                        "secondes_artiste": 13.0 * j["nb"]})
            refus.pop(j["campagne"], None)
    if filtrer:
        gardees = {(j["campagne"], j["titre"]) for j in filtrer([dict(p, nb=1) for p in lot])}
        for p in lot:
            if (p["campagne"], p["titre"]) not in gardees:
                refus[f"{p['campagne']}/{p['titre']}"] = "en attente (paroles à relire ou échecs répétés)"
        lot = [p for p in lot if (p["campagne"], p["titre"]) in gardees]
    scores = {}
    for cid, c in camps.items():
        siennes = [p for p in lot if p["campagne"] == cid]
        if exploitation.campagne_ok(c, now.astimezone(PARIS).date().isoformat()):
            cle = (evals.get(cid) or {}).get("artiste") or ""
            sec = secondes_artiste(banque, cle)
            matiere = (0.5 if siennes else 0) + 0.5 * min(1.0, sec / 120)
            nouvelle = strategie_prod.active("priorites", cfg)
            poids = strategie_prod.regles(cfg)["poids"] if nouvelle else r["poids"]
            scores[cid] = {**noter(cid, c, etat, now, poids, matiere, historique_artiste(perf, cle), r["vues_jour_reference"]),
                           "titre": c.get("titre"), "eligible": bool(siennes), "motif": refus.get(cid, "")}
            if nouvelle:      # 02/01 : nouvelle campagne d'abord, puis budget restant, puis campagnes en cours, puis résultats
                n, pourquoi = strategie_prod.niveau(cid, c, now, cfg)
                scores[cid].update(note=round(scores[cid]["note"] * strategie_prod.facteur(cid, c, now, cfg), 1),
                                   niveau=n, justification=pourquoi)
    prod, prod_son = en_production(en_cours, bilan or {})
    notes = {k: v["note"] for k, v in scores.items()}
    valide = planning(cfg, tableau, clips, decisions, camps, reg, now, r["objectifs"]["couverture_heures"], False, notes, True)
    complet = planning(cfg, tableau, clips, decisions, camps, reg, now, r["objectifs"]["couverture_heures"], True, notes, True)
    etat_stock = sante(cfg, tableau, clips, decisions, reg, prod)
    besoins = besoins_comptes(cfg, tableau, complet, prod, now, etat_stock)
    # 02/01 : compte à stratégie « bibliothèque native » → natives d'abord, montage seulement en secours (musique/hybride.py).
    # Aucun compte de ce type = rien n'est lu ni modifié.
    jour = now.astimezone(PARIS).date().isoformat()
    lancements_prioritaires(cfg, besoins, camps, lot, tableau, decisions, clips, prod, now)
    secours = hybride.appliquer(cfg, besoins, camps, lambda nom: [
        cid for cid, c in camps.items() if exploitation.campagne_ok(c, jour)
        and (not c.get("comptes_compatibles") or nom in c["comptes_compatibles"])], now, bibliotheques, registre_natif)
    suspendues = {k for k, p in etat_stock["pistes"].items() if p["suspendue"]} | set(etat_stock["artistes"])
    suspendues |= {(m, nom) for m in etat_stock.get("partout") or {} for nom in tableau["comptes"]}
    st = r["stock"]
    stock, hors_matiere = Counter(prod_son), Counter()
    par_code = {c["code"]: c for c in clips if c.get("code")}
    comptees = ("pret", "planifie", "buffer", "examiner", "paroles") + (ARRETEES if st.get("controle_dans_variantes") is True else ())
    for code, v in tableau["videos"].items():
        if v["etat"] in comptees and code in par_code and code in reg:
            stock[((par_code[code].get("artiste"), reg[code]["morceau"]), v["compte"])] += 1
            if st.get("decision_hors_matiere") is True and (decisions.get(par_code[code].get("id")) or {}).get("statut") == "bloque":
                hors_matiere[(par_code[code].get("artiste"), reg[code]["morceau"])] += 1
    jobs = repartir(besoins, lot, camps, scores, stock, cfg, perf, suspendues, secours, now, hors_matiere)
    alertes = []
    for ((artiste, morceau), nom), p in sorted(etat_stock["pistes"].items(), key=lambda x: str(x[0])):
        if p["suspendue"]:
            alertes.append({"type": "morceau_suspendu", "compte": nom, "artiste": artiste, "morceau": morceau, "cause": p["cause"],
                            "codes": sorted(p["codes"]),
                            "texte": f"{nom} : {morceau} en attente, {len(p['codes'])} vidéo(s) bloquée(s) ({p['cause']})"})
    for (artiste, morceau), x in sorted((etat_stock.get("partout") or {}).items()):
        alertes.append({"type": "morceau_suspendu_partout", "artiste": artiste, "morceau": morceau, "cause": x["cause"],
                        "texte": f"{morceau} en attente sur tous les comptes : paroles à régler ({x['cause']}), vu sur "
                                 + ", ".join(sorted(x["comptes"]))})
    for (artiste, nom), a in sorted(etat_stock["artistes"].items()):
        alertes.append({"type": "artiste_suspendu", "compte": nom, "artiste": artiste, "cause": a["cause"],
                        "texte": f"{nom} : {artiste} en attente ({a['morceaux']} morceaux bloqués : {a['cause']})"})
    for nom, b in besoins.items():
        if b.get("plafond_attente"):
            alertes.append({"type": "attente", "compte": nom, "nombre": b["attente_humaine"],
                            "texte": f"{nom} : {b['attente_humaine']} vidéo(s) attendent ta décision, plus de commande avant"})
    for nom, b in besoins.items():
        if not b["operationnel"]:
            alertes.append({"type": "compte", "compte": nom, "texte": f"{nom} : hors planning ({'pause' if tableau['comptes'][nom]['pause'] else 'connexion Buffer à rétablir'})"})
            continue
        if b["a_valider"]:
            alertes.append({"type": "validation", "compte": nom, "nombre": b["a_valider"], "disponibles": b["a_examiner"],
                            "texte": f"{nom} : il manque {b['a_valider']} vidéo(s) validée(s) pour 48 h ({b['a_examiner']} à examiner)"})
        s = b.get("strategie")
        if s and (s.get("motif") or s.get("questions") or s.get("attentes")):
            quoi = s.get("motif") or "; ".join(x for x in (
                f"{len(s['questions'])} campagne(s) : publication directe à confirmer" if s.get("questions") else "",
                f"{len(s['attentes'])} campagne(s) : bibliothèque en attente de lecture" if s.get("attentes") else "") if x)
            alertes.append({"type": "strategie", "compte": nom, "campagnes": list(s.get("questions") or []), "texte": f"{nom} : {quoi}"})
        if b.get("identite_manquante"):
            alertes.append({"type": "identite", "compte": nom, "texte": f"{nom} : aucune identité visuelle active, aucun montage commandé"})
        if b["a_relire"]:
            alertes.append({"type": "paroles", "compte": nom, "nombre": b["a_relire"],
                            "texte": f"{nom} : {b['a_relire']} vidéo(s) attendent la relecture des paroles"})
        lance = sum(j["nb"] for j in jobs if j["compte"] == nom)
        if b["a_produire"] > lance:
            pourquoi = "limite de ce passage atteinte" if jobs else "aucune campagne utilisable : " + ("; ".join(sorted(set(refus.values()))) or "aucune campagne active")
            if st.get("lancements_reels") is True and jobs:
                pourquoi = raison_du_manque(nom, jobs, r, suspendues)
            alertes.append({"type": "production", "compte": nom, "nombre": b["a_produire"] - lance,
                            "texte": f"{nom} : {b['a_produire'] - lance} vidéo(s) encore à trouver ({pourquoi})"})
    for code, x in complet["collisions"].items():
        alertes.append({"type": "collision", "code": code, "texte": f"{code} : trop proche de {x[0]['avec']}, qui sort le même jour ({x[0]['compte']})"})
    return {"maj": now.isoformat(timespec="seconds"), "besoins": besoins, "classement": dict(sorted(scores.items(), key=lambda x: -x[1]["note"])),
            "jobs": jobs, "refus": refus, "stock": {"comptes": etat_stock["comptes"], "artistes": [
                {"artiste": a, "compte": n, **v} for (a, n), v in sorted(etat_stock["artistes"].items())], "suspendues": [
                {"artiste": a, "morceau": m, "compte": n, "cause": p["cause"], "codes": sorted(p["codes"])}
                for ((a, m), n), p in sorted(etat_stock["pistes"].items(), key=lambda x: str(x[0])) if p["suspendue"]]},
            "planning": valide, "planning_avec_examen": complet, "alertes": alertes}


def preparer(jobs: list[dict], evals: dict, ambiance, duree: str) -> list[dict]:
    """Met les montages au format de lancement habituel. `projet` : une entrée « en cours » par morceau ET par compte."""
    out, rang = [], Counter()
    for j in jobs:
        n = j["deja"] + rang[(j["artiste"], j["titre"])]
        rang[(j["artiste"], j["titre"])] += j["nb"]
        out.append({**j, "projet": True, "par_compte": True, "deja": n, "duree": duree, "mode": j.get("mode") or "son",
                    "contraintes": (evals.get(j["campagne"]) or {}).get("contraintes", []),
                    "options": f"{j.get('options') or '--tags ' + ambiance(n)} --compte {j['compte']}"})
    return out


def raison_du_manque(nom: str, jobs: list[dict], r: dict, suspendues: set) -> str:
    """Pourquoi un compte n'a pas tout son besoin dans ce passage : la limite du passage seulement si elle est atteinte."""
    if sum(j["nb"] for j in jobs) >= r["videos_max_par_cycle"] or len(jobs) >= r["montages_max_par_cycle"]:
        return "limite de ce passage atteinte"
    morceaux = sum(1 for k in suspendues if k[1] == nom and isinstance(k[0], tuple))
    artistes = sum(1 for k in suspendues if k[1] == nom and not isinstance(k[0], tuple))
    if morceaux or artistes:
        return " et ".join(x for x in (f"{morceaux} morceau(x) en attente" if morceaux else "",
                                       f"{artistes} artiste(s) en attente" if artistes else "") if x) + " sur ce compte"
    return "plus de morceau disponible pour ce compte (matière ou budget des campagnes)"


def lancements_reels(p: dict, prepares: list[dict], gardes: list[dict], motif: str = "") -> None:
    """Après les garde-fous de l'agence : note les montages réellement gardés et, pour les autres, la raison.
    Ne change aucun calcul ; `pour_studio` n'affiche alors que les montages gardés."""
    cle = lambda j: (j.get("campagne"), j.get("titre"), j.get("compte"))  # noqa: E731
    tenus = Counter(cle(j) for j in gardes)
    p["lancements"], p["lancements_retires"] = [], []
    for j in prepares:
        ligne = {k: j.get(k) for k in ("campagne", "titre", "compte", "nb", "note")}
        if tenus[cle(j)] > 0:
            tenus[cle(j)] -= 1
            p["lancements"].append(ligne)
        else:
            p["lancements_retires"].append({**ligne, "raison": motif or "demande identique déjà livrée : la vidéo existe, elle n'est pas relancée"})
    for x in p["lancements_retires"]:
        p["alertes"].append({"type": "lancement_retire", "compte": x["compte"], "campagne": x["campagne"],
                             "texte": f"{x['compte']} : {x['titre']} non lancé ({x['raison']})"})


def pour_studio(p: dict) -> dict:
    """Vue enregistrée dans data/agence.json (privé), lue par Studio."""
    lignes = lambda x: [{"compte": l["compte"], "quand": l["quand"].isoformat(), "code": l["code"], "etat": l["etat"]}  # noqa: E731
                        for l in x["lignes"]]
    return {"maj": p["maj"], "besoins": p["besoins"], "alertes": p["alertes"], "planning": lignes(p["planning_avec_examen"]),
            "stock": p.get("stock") or {},
            "a_couvrir": [{"compte": x["compte"], "quand": x["quand"].isoformat()} for x in p["planning_avec_examen"]["manquants"]],
            "classement": [{"campagne": k, **{x: v[x] for x in ("titre", "note", "detail", "incertitude", "eligible", "motif", "jours_utiles")}}
                           for k, v in p["classement"].items()],
            "lancements": p["lancements"] if "lancements" in p else
            [{k: j[k] for k in ("campagne", "titre", "compte", "nb", "note")} for j in p["jobs"]],
            **({"lancements_retires": p["lancements_retires"]} if "lancements_retires" in p else {})}
