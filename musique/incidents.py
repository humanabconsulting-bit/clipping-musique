"""Incidents du chef d'agence : ce qui empêche de produire ou de publier, dit UNE fois, avec sa cause et ses solutions.

Écrits dans data/agence.json → `chef.incidents` (lus par Studio), chacun :
  {type, titre, cause, depuis, consequences, solutions[], gravite: "urgent" | "a_faire", compte | comptes, campagne, codes}
Types : campagne_suspendue, blocage_production, ressources_manquantes, paroles_manquantes, campagne_sans_publication,
deficit_reserve (persistant, avec sa durée), compte_incapable.

Notification (même canal que les autres alertes du chef : lignes en tête de `python -m musique.agence notification`) :
à l'APPARITION, une RELANCE seulement si la gravité monte (« à faire » → « urgent »), une CONFIRMATION à la résolution,
jamais de répétition. Le suivi est gardé dans data/agence.json → `incidents_suivi`.

Coupé par défaut : `agence.chef.incidents.actif: true` pour l'allumer. Coupé = rien n'est calculé, écrit ni notifié.
Ce module ne lance rien, ne met rien en pause et ne change aucun calcul du chef : il lit son résultat.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from . import exploitation
from .chef import PARIS, regles

URGENT, A_FAIRE = "urgent", "a_faire"
PAROLES = ("paroles_absentes", "paroles_incertaines")
RESSOURCES = {"aucune image de l'artiste": ("aucune image de l'artiste dans la banque", ["Dépose des vidéos de l'artiste (lien ou fichiers)"]),
              "aucun son complet disponible": ("le son du morceau manque", ["Dépose le fichier du son dans les entrées"]),
              "tracklist de l'album pas encore vérifiée": ("la liste des morceaux de l'album n'est pas vérifiée", ["Confirme la liste des morceaux"])}
ETATS_FINIS = ("TERMINEE", "IGNOREE", "DECOUVERTE", "ANALYSEE", "ELIGIBLE")


def actif(cfg: dict) -> bool:
    return regles(cfg)["incidents"].get("actif") is True


def _iso(x) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(x))
        return d if d.tzinfo else d.replace(tzinfo=PARIS)
    except (TypeError, ValueError):
        return None


def _heures(depuis: str, now: datetime) -> float:
    d = _iso(depuis)
    return max(0.0, (now - d).total_seconds() / 3600) if d else 0.0


def duree(heures: float) -> str:
    return f"{int(heures)} h" if heures < 48 else f"{int(heures // 24)} jours"


def _jours_restants(c: dict, now: datetime) -> int | None:
    fin = _iso((c.get("date_fin") or "")[:10])
    return None if not fin else (fin.date() - now.astimezone(PARIS).date()).days


def _nom(c: dict, cid: str) -> str:
    return c.get("titre") or cid


def calculer(cfg: dict, p: dict, camps: dict, clips: list[dict], decisions: dict, suivi: dict, now: datetime) -> tuple[list[dict], dict]:
    """Incidents du passage `p` (résultat de chef.passage) et suivi mis à jour. Aucune écriture."""
    r = regles(cfg)["incidents"]
    a = cfg.get("agence") or {}
    jour = now.astimezone(PARIS).date().isoformat()
    trouves: dict[str, dict] = {}

    def noter(cle: str, declare: str | None = None, **inc):
        trouves[cle] = {"cle": cle, "_declare": declare, **inc}

    besoins, jobs, refus = p.get("besoins") or {}, p.get("jobs") or [], p.get("refus") or {}
    par_code = {c["code"]: c for c in clips if c.get("code")}
    campagne_de = lambda code: (decisions.get((par_code.get(code) or {}).get("id")) or {}).get("campagne")  # noqa: E731
    prevues = {campagne_de(x["code"]) for x in (p.get("planning_avec_examen") or {}).get("lignes") or []}
    actives = {cid: c for cid, c in camps.items() if c.get("statut") not in ETATS_FINIS and exploitation.campagne_ok(c, jour)}
    en_pause = set(a.get("campagnes_en_pause") or [])

    # 1. campagne active suspendue
    for cid, c in actives.items():
        if cid not in en_pause:
            continue
        reste = _jours_restants(c, now)
        noter(f"campagne_suspendue:{cid}", (a.get("campagnes_en_pause_depuis") or {}).get(cid), type="campagne_suspendue",
              titre=f"{_nom(c, cid)} : campagne active en pause", cause="campagne mise en pause (réglage ou ordre du centre de contrôle)",
              consequences=f"aucune vidéo commandée ni programmée pour cette campagne ; budget restant {c.get('budget_restant')} €"
                           + (f", fin dans {reste} jour(s)" if reste is not None else ""),
              solutions=["Lever la pause de la campagne", "La garder en pause (rien d'autre à faire)"], campagne=cid, codes=[],
              _urgent=reste is not None and reste <= r["fin_proche_jours"], _urgent_apres=r["urgent_apres_heures"])

    # 2. ressources manquantes (par campagne)
    for cid, motif in refus.items():
        if motif in RESSOURCES and cid in actives:
            cause, solutions = RESSOURCES[motif]
            reste = _jours_restants(actives[cid], now)
            noter(f"ressources_manquantes:{cid}", type="ressources_manquantes", titre=f"{_nom(actives[cid], cid)} : {cause}", cause=cause,
                  consequences="aucun montage possible pour cette campagne", solutions=solutions, campagne=cid, codes=[],
                  _urgent=reste is not None and reste <= r["fin_proche_jours"], _urgent_apres=r["urgent_apres_heures"])

    # 3. paroles manquantes ou incertaines (par morceau, tous comptes réunis)
    morceaux: dict[tuple, dict] = {}
    for s in (p.get("stock") or {}).get("suspendues") or []:
        if s.get("cause") in PAROLES:
            m = morceaux.setdefault((s["artiste"], s["morceau"]), {"comptes": [], "codes": [], "cause": s["cause"]})
            m["comptes"].append(s["compte"])
            m["codes"] += s.get("codes") or []
    for (artiste, morceau), m in morceaux.items():
        cid = next((campagne_de(c) for c in m["codes"] if campagne_de(c)), None)
        noter(f"paroles_manquantes:{artiste}/{morceau}", type="paroles_manquantes", titre=f"{artiste} — {morceau} : paroles à vérifier",
              cause="paroles absentes sur le passage" if m["cause"] == "paroles_absentes" else "paroles incertaines (relevées à l'écoute ou mal calées)",
              consequences=f"{len(m['codes'])} vidéo(s) bloquée(s), morceau en attente sur {', '.join(sorted(set(m['comptes'])))}",
              solutions=["Relire et corriger les paroles du passage", "Fournir le texte de référence du morceau"],
              comptes=sorted(set(m["comptes"])), campagne=cid, codes=sorted(m["codes"]), _urgent=False, _urgent_apres=r["urgent_apres_heures"])
    couverts = {n for m in morceaux.values() for n in m["comptes"]}
    for nom, b in besoins.items():
        if b.get("a_relire") and nom not in couverts:
            noter(f"paroles_manquantes:@{nom}", type="paroles_manquantes", titre=f"{nom} : {b['a_relire']} vidéo(s) attendent la relecture des paroles",
                  cause="paroles à relire avant la salle", consequences="ces vidéos ne peuvent être ni validées ni programmées",
                  solutions=["Relire les paroles de ces vidéos"], compte=nom, campagne=None, codes=[], _urgent=False,
                  _urgent_apres=r["urgent_apres_heures"])

    # 4. campagne active sans aucune publication prévue (les campagnes en pause ont déjà leur incident)
    for cid, c in actives.items():
        if cid in en_pause or cid in prevues or f"ressources_manquantes:{cid}" in trouves:
            continue
        reste = _jours_restants(c, now)
        noter(f"campagne_sans_publication:{cid}", type="campagne_sans_publication", titre=f"{_nom(c, cid)} : aucune publication prévue",
              cause=refus.get(cid) or "aucune vidéo validée ni à examiner pour cette campagne",
              consequences=f"opportunité non exploitée : budget restant {c.get('budget_restant')} €" + (f", fin dans {reste} jour(s)" if reste is not None else ""),
              solutions=["Valider les vidéos en attente de cette campagne", "Débloquer ce qui empêche le montage (voir la cause)"],
              campagne=cid, codes=[], _urgent=reste is not None and reste <= r["fin_proche_jours"], _urgent_apres=r["urgent_apres_heures"])

    # 5. comptes qui ont un besoin et aucune commande : compte incapable, ou blocage général de la production
    texte_prod = {x["compte"]: x["texte"] for x in p.get("alertes") or [] if x.get("type") == "production"}
    avec_job = {j["compte"] for j in jobs}
    sans = [n for n, b in besoins.items() if b.get("operationnel") and b.get("a_produire", 0) > 0 and n not in avec_job and not b.get("en_production")]
    general = []
    for nom in sans:
        b = besoins[nom]
        s = b.get("strategie") or {}
        propre = "aucune identité visuelle active" if b.get("identite_manquante") else (
            s.get("motif") or ("publication directe des vidéos natives à confirmer" if s.get("questions") else
                               "bibliothèque en attente de lecture" if s.get("attentes") else ""))
        if not propre and not avec_job:
            general.append(nom)
            continue
        cause = propre or (texte_prod.get(nom, "").split("(", 1)[-1].rstrip(")") or "aucun morceau disponible pour ce compte")
        noter(f"compte_incapable:{nom}", type="compte_incapable", titre=f"{nom} : connecté mais aucune vidéo ne peut être produite", cause=cause,
              consequences=f"{b['a_produire']} vidéo(s) à produire, aucune commandée ; {b.get('couvert_48h', 0)} créneau(x) couvert(s) sur 48 h",
              solutions=["Régler la cause indiquée", "Mettre le compte en pause s'il ne doit pas produire"], compte=nom, campagne=None,
              codes=[], _urgent=not b.get("couvert_48h"), _urgent_apres=r["urgent_apres_heures"])
    if general:
        motifs = sorted(set(refus.values())) or ["aucune campagne active"]
        attente = len((p.get("stock") or {}).get("suspendues") or [])
        cause = "; ".join(motifs) if not attente else f"{attente} morceau(x) en attente après des échecs répétés" + ("; " + "; ".join(motifs) if refus else "")
        noter("blocage_production", type="blocage_production", titre="Production bloquée : aucun montage commandé", cause=cause,
              consequences=f"{sum(besoins[n]['a_produire'] for n in general)} vidéo(s) à produire sur {', '.join(general)}, aucune commandée",
              solutions=["Débloquer les vidéos en attente (paroles, ouvertures)", "Apporter des ressources (sons, images de l'artiste)",
                         "Autoriser une reprise d'un morceau en attente"], comptes=general, campagne=None, codes=[],
              _urgent=any(not besoins[n].get("couvert_48h") for n in general), _urgent_apres=r["urgent_apres_heures"])

    # 6. déficit de réserve (incident seulement s'il dure)
    for nom, b in besoins.items():
        if b.get("operationnel") and b.get("a_valider", 0) > 0:
            noter(f"deficit_reserve:{nom}", type="deficit_reserve",
                  titre=f"{nom} : réserve insuffisante", cause=f"il manque {b['a_valider']} vidéo(s) validée(s) pour les 48 prochaines heures",
                  consequences=f"{b.get('couvert_48h', 0)} créneau(x) couvert(s) sur 48 h : des créneaux vont rester vides",
                  solutions=["Valider les vidéos à examiner", "Débloquer les vidéos en attente"], compte=nom, campagne=None, codes=[],
                  _urgent=not b.get("couvert_48h"), _urgent_apres=r["urgent_apres_heures"], _latent=r["deficit_persistant_heures"])

    # suivi : ancienneté, gravité, résolution
    nouveau, incidents = {}, []
    for cle, inc in trouves.items():
        ancien = suivi.get(cle) or {}
        depuis = inc.pop("_declare") or (ancien.get("depuis") if not ancien.get("resolu_le") else None) or now.isoformat(timespec="seconds")
        h = _heures(depuis, now)
        latent = h < inc.pop("_latent", 0)
        inc["gravite"] = URGENT if inc.pop("_urgent") or h >= inc.pop("_urgent_apres") else A_FAIRE
        inc.pop("_urgent_apres", None)
        inc["depuis"] = depuis
        if inc["type"] == "deficit_reserve":
            inc["titre"] += f" depuis {duree(h)}"
            inc["duree_heures"] = int(h)
        nouveau[cle] = {"depuis": depuis, "type": inc["type"], "titre": inc["titre"], "gravite": inc["gravite"],
                        "notifie": ancien.get("notifie") if not ancien.get("resolu_le") else None, **({"latent": True} if latent else {})}
        if not latent:
            incidents.append(inc)
    for cle, ancien in suivi.items():
        if cle not in nouveau and ancien.get("notifie"):        # disparu après avoir été annoncé : confirmation à envoyer
            nouveau[cle] = {**ancien, "resolu_le": ancien.get("resolu_le") or now.isoformat(timespec="seconds")}
    incidents.sort(key=lambda x: (x["gravite"] != URGENT, x["depuis"], x["cle"]))
    return incidents, nouveau


def appliquer(cfg: dict, etat: dict, p: dict, camps: dict, clips: list[dict], decisions: dict, now: datetime) -> list[dict] | None:
    """Écrit `etat["chef"]["incidents"]` et le suivi. Coupé : ne touche à rien. Ne lève jamais d'erreur."""
    if not actif(cfg):
        return None
    try:
        incidents, suivi = calculer(cfg, p, camps, clips, decisions, etat.get("incidents_suivi") or {}, now)
    except Exception as e:  # noqa: BLE001 — un incident mal calculé n'arrête jamais le passage du chef
        print(f"⚠ incidents non calculés ({type(e).__name__})")
        return None
    etat["incidents_suivi"] = suivi
    etat.setdefault("chef", {})["incidents"] = incidents
    return incidents


def lignes(cfg: dict, etat: dict, now: datetime) -> list[str]:
    """Lignes à mettre dans la prochaine notification, chacune UNE fois : apparition, relance si la gravité monte,
    confirmation à la résolution. Marque ce qui est annoncé dans `etat["incidents_suivi"]`."""
    if not actif(cfg):
        return []
    suivi = etat.get("incidents_suivi") or {}
    par_cle = {x.get("cle"): x for x in (etat.get("chef") or {}).get("incidents") or []}
    out = []
    for cle in sorted(suivi, key=lambda k: (suivi[k].get("gravite") != URGENT, suivi[k].get("depuis") or "")):
        s = suivi[cle]
        if s.get("resolu_le"):
            out.append(f"✅ Résolu : {s.get('titre')} (a duré {duree(_heures(s.get('depuis'), _iso(s['resolu_le']) or now))})")
            del suivi[cle]
            continue
        if s.get("latent") or cle not in par_cle:
            continue
        inc = par_cle[cle]
        if not s.get("notifie"):
            tete = "🔴 URGENT" if inc["gravite"] == URGENT else "🟠 À faire"
        elif s["notifie"] == A_FAIRE and inc["gravite"] == URGENT:
            tete = "🔴 RELANCE (devenu urgent)"
        else:
            continue
        out.append(f"{tete} — {inc['titre']}\n  cause : {inc['cause']}\n  depuis : {duree(_heures(inc['depuis'], now))}\n"
                   f"  conséquences : {inc['consequences']}\n  solutions : " + " / ".join(inc["solutions"]))
        s["notifie"] = inc["gravite"]
        s["notifie_le"] = now.isoformat(timespec="seconds")
    etat["incidents_suivi"] = suivi
    return out
