"""Soumission semi-automatique des liens à 2424, validée par le propriétaire depuis l'application (29/12).

Principe (demande du propriétaire) — une seule demande groupée par jour :
  1. `preparer` : liste les vidéos publiées dont le lien doit être soumis à une campagne 2424 rejointe,
     vérifie (lien présent, vidéo/campagne qui correspondent, pas déjà soumis, pas de doublon, campagne
     active ET avant la date limite), écrit data/soumissions_2424.json et prépare le texte de notification.
     Ne soumet RIEN. Aucune demande ni notification s'il n'y a aucune vidéo éligible.
  2. Le propriétaire autorise/refuse/reporte depuis l'app (Clipping Studio) → une commande
     (`soumettre_2424` / `refuser_soumission_2424` / `reporter_soumission_2424`) dans data/commandes_studio.json.
  3. `appliquer` : lit la commande du jour, n'agit QUE sur les liens réellement présentés dans la demande
     et encore éligibles, écrit l'autorisation écrite dans campagnes.json, puis délègue la soumission RÉELLE
     à l'action verrouillée outils/2424/actions/soumettre-video.js (via le rappel `soumettre_un`, injecté).
     Vérifie le résultat réel, ne marque jamais « soumis » sans confirmation, jamais deux fois le même lien.

Règles respectées : une demande/jour ; pas de notif si rien ; aucune soumission sans autorisation explicite ;
l'autorisation ne vaut que pour les liens présentés ; pas de doublon ; date limite vérifiée à chaque soumission ;
résultat réel vérifié ; historique complet ; tout tourne dans le cloud (aucune dépendance au Mac).

Les fonctions de calcul sont pures (aucun réseau) ; la soumission réelle passe par le rappel `soumettre_un`."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    _PARIS = ZoneInfo("Europe/Paris")
except Exception:  # pragma: no cover - zoneinfo toujours présent en 3.9+
    _PARIS = None

# Campagnes où une vidéo rejointe peut encore être soumise (repris de musique/suivi.py).
ACTIVES = {"REJOINTE", "CONTENUS_DISPONIBLES", "MONTAGE_EN_COURS", "EN_ATTENTE_VALIDATION", "APPROUVEE",
           "PROGRAMMEE", "PUBLIEE", "SOUMISE", "SUIVIE"}


def jour_fr(maintenant_utc: datetime | None = None) -> str:
    """Jour courant en heure de France (AAAA-MM-JJ) : l'identifiant d'une demande groupée du jour."""
    m = maintenant_utc or datetime.now(timezone.utc)
    if m.tzinfo is None:
        m = m.replace(tzinfo=timezone.utc)
    return (m.astimezone(_PARIS) if _PARIS else m).date().isoformat()


import re
from collections import Counter

def _id(url):
    m = re.fullmatch(r"https://(?:www\.)?tiktok\.com/@[a-z0-9._-]+/video/([0-9]+)/?(?:[?#].*)?", str(url), re.I)
    return m[1] if m else None

def _liens_soumis(publications):
    pubs = publications.get("publications", publications)
    return {_id(url) for k, v in pubs.items() for url in (k, (v or {}).get("lien") if isinstance(v,dict) else "")} - {None}

def _actif(camp, jour):
    try:
        fin = date.fromisoformat(camp["date_fin"])
        return (fin >= date.fromisoformat(jour) and camp.get("statut") in ACTIVES
                and str(camp.get("statut_site") or "en_cours").lower() in {"en_cours","active","actif"})
    except (TypeError, KeyError, ValueError):
        return False

def eligibles(clips: list[dict], decisions: dict, campagnes: dict, publications: dict,
              aujourd_hui: str | None = None) -> list[dict]:
    """Vidéos publiées prêtes à soumettre, encore valables. Liste triée, sans doublon de lien.

    Une vidéo est éligible si : lien TikTok présent et vérifié, campagne rejointe et ACTIVE,
    date limite non dépassée, lien pas déjà soumis, pas marquée doublon. L'autorisation déjà
    accordée n'exclut pas (le verrou `soumettre-video.js` refusera un lien déjà soumis)."""
    aujourd_hui = aujourd_hui or jour_fr()
    soumis = _liens_soumis(publications)
    occurrences = Counter(_id(x.get("lien_tiktok")) for x in decisions.values())
    codes = Counter(c["code"] for c in clips)
    res = []
    for c in clips:
        cid = c["code"]
        d = decisions.get(c["id"], {})
        lien = (d.get("lien_tiktok") or "").split("?")[0].split("#")[0]
        vid = _id(lien)
        camp_id = d.get("campagne")
        camp = campagnes.get(camp_id, {})
        if not vid or vid in soumis or occurrences[vid]!=1 or codes[cid]!=1:
            continue
        if d.get("statut")!="publie" or d.get("doublon") or d.get("opposition") or d.get("soumise_le"):
            continue
        if d.get("soumission_2424") not in (None,"A_SOUMETTRE") or not _actif(camp,aujourd_hui):
            continue
        if lien.split("/")[3].lower()!=str(d.get("chaine","")).lower():
            continue
        if camp.get("budget_restant") is not None:
            try:
                if not float(camp["budget_restant"]) > 0:
                    continue
            except (TypeError, ValueError):
                continue
        fin = camp["date_fin"]
        res.append({"code": c["code"], "campagne": camp_id,
                    "titre_campagne": camp.get("titre") or camp_id,
                    "lien": lien, "date_fin": fin or None})
    res.sort(key=lambda x: (x["date_fin"], x["code"]))
    return res


def texte_notification(items: list[dict]) -> str:
    """Texte court de la notification quotidienne. Vide s'il n'y a rien à soumettre (→ pas de notif)."""
    if not items:
        return ""
    par_camp: dict[str, list[dict]] = {}
    for it in items:
        par_camp.setdefault(it["titre_campagne"], []).append(it)
    lignes = [f"🟦 2424 — Soumissions en attente",
              f"{len(items)} vidéo(s) prête(s) à soumettre, à valider dans l'application."]
    for titre, lot in sorted(par_camp.items()):
        fins = sorted({x["date_fin"] for x in lot if x["date_fin"]})
        fin = f" (fin {min(fins)})" if fins else ""
        lignes.append(f"• {titre}{fin} : {len(lot)} vidéo(s)")
    return "\n".join(lignes)


def construire_demande(items: list[dict], jour: str, cree_le: str) -> dict:
    """Objet « demande du jour » écrit dans data/soumissions_2424.json."""
    return {"id": jour, "cree_le": cree_le, "items": items, "notifie": False,
            "statut": "EN_ATTENTE", "decide_le": None, "resultats": []}


def preparer(clips: list[dict], decisions: dict, campagnes: dict, publications: dict,
             fichier_soum: dict, jour: str, cree_le: str) -> dict:
    """Prépare (ou met à jour) la demande du jour SANS soumettre. Retourne un nouvel état de
    soumissions_2424.json + le texte de notification + le nombre de vidéos éligibles.

    Idempotent : une seule demande par jour. Si la demande du jour existe déjà et a été décidée
    (autorisée/refusée/reportée/soumise), on n'en recrée pas : on ne redemande pas la même chose."""
    fichier_soum = dict(fichier_soum or {})
    courante = fichier_soum.get("demande") or {}
    items = eligibles(clips, decisions, campagnes, publications, jour)
    deja_decidee = courante.get("id") == jour and courante.get("statut") not in (None, "EN_ATTENTE")
    if deja_decidee and courante.get("statut") in {"SOUMISE","SOUMISE_PARTIEL","REFUSEE","REPORTEE"}:
        anciens = courante.get("items") or []
        nouveaux = [x for x in items if not any(t["code"]==x["code"] or _id(t["lien"])==_id(x["lien"]) for t in anciens)]
        if nouveaux:
            fichier_soum["demande"] = dict(courante, items=anciens+nouveaux, statut="EN_ATTENTE")
            return {"fichier": fichier_soum, "notification":"", "nb":len(nouveaux), "raison":"deja_en_attente"}
    if deja_decidee:
        return {"fichier": fichier_soum, "notification": "", "nb": 0, "raison": "deja_decidee"}
    if not items:
        if courante.get("statut") == "EN_ATTENTE":
            fichier_soum["demande"] = dict(courante, statut="OBSOLETE")
            return {"fichier": fichier_soum, "notification": "", "nb": 0, "raison": "obsolete"}
        # Rien à soumettre : pas de demande, pas de notification.
        return {"fichier": fichier_soum, "notification": "", "nb": 0, "raison": "rien"}
    if courante.get("id") == jour and courante.get("statut") != "OBSOLETE":
        # Demande du jour déjà en attente : on rafraîchit la liste, on ne re-notifie pas.
        courante["items"] = items
        fichier_soum["demande"] = courante
        return {"fichier": fichier_soum, "notification": "", "nb": len(items), "raison": "deja_en_attente"}
    # Archive l'ancienne demande (autre jour) et crée celle du jour.
    if courante:
        fichier_soum.setdefault("historique", []).append(courante)
        fichier_soum["historique"] = fichier_soum["historique"][-60:]
    fichier_soum["demande"] = construire_demande(items, jour, cree_le)
    return {"fichier": fichier_soum, "notification": texte_notification(items), "nb": len(items),
            "raison": "nouvelle"}


def actualiser_file(chemin, clips, decisions, campagnes, publications, instant):
    """Préparation privée pour Studio. Jamais de notification ou d'envoi depuis ce chemin."""
    import json
    from copy import deepcopy
    from .commun import ecrire
    try:
        ancien = json.loads(chemin.read_text(encoding="utf-8")) if chemin.exists() else {}
        if not isinstance(ancien, dict) or not isinstance(publications.get("publications"), dict):
            return "registre_indisponible"
        r = preparer(clips, decisions, campagnes, publications, deepcopy(ancien),
                     jour_fr(instant), instant.isoformat())
        if ancien != r["fichier"]:
            ecrire(chemin, r["fichier"])
        return r["raison"]
    except (ValueError, TypeError, OSError, KeyError, AttributeError):
        print("File Studio non actualisée : vérifier les données privées.")
        return "erreur"


def _parse_instant(s):
    """Horodatage ISO → datetime aware (UTC si naïf). None si illisible."""
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


# Durée de validité d'une autorisation (demande du propriétaire, 31/12) : valable jusqu'au traitement,
# dans la limite de 48 h, tant que la vidéo / le lien / le compte / la campagne restent identiques et éligibles.
VALIDITE_AUTORISATION_H = 48


ACTIONS_STUDIO = ("soumettre_2424", "refuser_soumission_2424", "reporter_soumission_2424")


def _commandes_soumission(commandes: list[dict], items: list[dict], vues: set[str],
                          maintenant: datetime | None = None,
                          limite_h: int = VALIDITE_AUTORISATION_H) -> dict[str, dict]:
    """Décision du propriétaire PAR VIDÉO : la dernière commande qui la nomme fait foi (même règle que le contrôle de
    l'action JS). Un refus / report sans liste de codes vaut pour toutes les vidéos ; une autorisation plus ancienne ne
    ressert jamais. Retourne {code: commande} pour les seules commandes nouvelles et valables (autorisation ≤ limite_h,
    pas dans le futur, sélection campagne + lien identique à la demande du jour)."""
    derniere: dict[str, dict] = {}
    for cmd in commandes:
        if cmd.get("action") not in ACTIONS_STUDIO:
            continue
        codes, envoi = cmd.get("codes"), cmd["action"] == "soumettre_2424"
        for it in items:
            if (it["code"] in codes) if isinstance(codes, list) else (not envoi or codes == "TOUTES"):
                derniere[it["code"]] = cmd
    exact = {x["code"]: [x["campagne"], x["lien"]] for x in items}
    res = {}
    for code, cmd in derniere.items():
        if cmd.get("id") in vues:
            continue
        if cmd["action"] == "soumettre_2424":
            le = _parse_instant(cmd.get("le"))
            if maintenant and (le is None or le > maintenant or le < maintenant - timedelta(hours=limite_h)):
                continue
            if cmd.get("source") == "studio":
                ids, sel = cmd.get("codes"), cmd.get("selection")
                if (cmd.get("par") != "proprietaire" or not isinstance(ids, list) or len(set(map(str, ids))) != len(ids)
                        or not isinstance(sel, dict) or set(sel) != set(ids) or sel[code] != exact[code]):
                    continue          # vidéo, lien, compte ou campagne changés : nouvelle autorisation nécessaire
        res[code] = cmd
    return res


def candidats_auto(d, lot, commandes, mode, maintenant):
    """Liens que le mode ON peut soumettre, anciennes vidéos comprises (règles : musique/suivi2424.py)."""
    from .suivi2424 import candidats_auto as regle
    return regle(d, lot, commandes, mode, maintenant)


def appliquer(fichier_soum: dict, commandes: list[dict], campagnes: dict, jour: str, maintenant: str,
              soumettre_un=None, valables: set[str] | None = None, automatiques=None) -> dict:
    """Applique les décisions du propriétaire pour la demande du jour, vidéo par vidéo.

    - refus / report : aucune soumission, statut noté quand plus rien n'est autorisé ni en attente.
    - `soumettre_2424` : pour CHAQUE lien présenté dans la demande, encore éligible ET explicitement autorisé, on écrit
      l'autorisation dans campagnes.json puis on appelle `soumettre_un(campagne, lien)` (l'action verrouillée). On ne
      marque « soumis » que si le rappel confirme ; jamais deux fois le même lien.
    - Échec AVANT tout envoi (session expirée, page illisible…) : l'autorisation reste valable jusqu'à ses 48 h et le
      passage suivant réessaie. Réponse incertaine après le clic (`incertain`) : jamais de nouvel essai automatique.

    `valables` : codes encore éligibles au moment d'agir (None = tous). Retourne {fichier, campagnes, soumissions, journal,
    notification}. Sans décision nouvelle : ne touche à rien."""
    fichier_soum = dict(fichier_soum or {})
    demande = dict(fichier_soum.get("demande") or {})
    journal: list[dict] = []
    rien = {"fichier": fichier_soum, "campagnes": campagnes, "soumissions": [], "journal": journal, "notification": ""}
    if demande.get("statut") == "OBSOLETE" or demande.get("id") != jour or not demande.get("items"):
        return rien
    resultats = [dict(r) for r in demande.get("resultats") or []]
    deja_faits = {r["lien"] for r in resultats if r.get("ok")}
    restants = [x for x in demande["items"] if x["lien"] not in deja_faits]
    vues = set(fichier_soum.get("commandes_vues") or [])
    decisions = _commandes_soumission(commandes, restants, vues, _parse_instant(maintenant))
    for code, revision in (automatiques or {}).items():
        if valables and code in valables and not any(x.get("code")==code and x.get("incertain") for x in resultats):
            decisions.setdefault(code, {"action":"soumettre_2424", "id":f"auto-{revision}-{code}", "revision_auto":revision})
    if not decisions:
        return rien
    campagnes = dict(campagnes)
    soumissions: list[dict] = []
    a_garder: set = set()                 # commandes dont un lien autorisé reste à réessayer
    refus: list[str] = []
    traites: list[dict] = []
    for it in restants:
        code, cid, lien = it["code"], it["campagne"], it["lien"]
        cmd = decisions.get(code)
        if not cmd:
            continue
        traites.append(cmd)
        if cmd["action"] != "soumettre_2424":
            refus.append("REFUSEE" if cmd["action"].startswith("refuser") else "REPORTEE")
            journal.append({"evt": "soumission_decision", "demande": jour, "code": code, "statut": refus[-1],
                            "par": "proprietaire", "le": maintenant})
            continue
        if lien in deja_faits:                      # jamais deux fois
            continue
        if valables is not None and code not in valables:      # déjà au registre, budget épuisé, lien changé…
            journal.append({"evt": "soumission_ignoree", "code": code, "raison": "plus_eligible"})
            continue
        resultats = [r for r in resultats if r["lien"] != lien]
        if not _actif(campagnes.get(cid, {}), jour):           # date limite revérifiée au moment de soumettre
            resultats.append({"code": code, "lien": lien, "campagne": cid, "ok": False, "erreur": "campagne dépassée"})
            journal.append({"evt": "soumission_ignoree", "code": code, "raison": "date_limite"})
            continue
        # Autorisation écrite exigée par outils/2424/actions/soumettre-video.js.
        fiche = dict(campagnes.get(cid, {}))
        auto = (automatiques or {}).get(code) if cmd.get("revision_auto") else None
        if not auto:
            fiche["autorisation_soumission"] = {"par": cmd.get("par") or "proprietaire", "le": jour,
                                            "note": f"autorisation depuis l'application le {maintenant} (demande {jour})"}
        campagnes[cid] = fiche
        incertain = False
        if soumettre_un is not None:
            try:
                r = (soumettre_un(cid, lien, auto) if auto else soumettre_un(cid, lien)) or {}
                ok = r.get("ok") is True and not r.get("erreur")
                erreur, incertain = r.get("erreur"), bool(r.get("incertain"))
                if r.get("simulation"):
                    ok, erreur = False, "simulation"
            except Exception as e:                  # jamais « soumis » sur exception ; clic possible → pas de nouvel essai
                ok, erreur, incertain = False, type(e).__name__, True
        else:
            ok, erreur = False, "aucun_rappel"      # pas de réseau fourni → rien n'est soumis
        res = {"mode":"auto" if auto else "manuel", "le":maintenant, "code": code, "campagne": cid, "lien": lien, "ok": ok, "erreur": erreur}
        if incertain:
            res["incertain"] = True
        resultats.append(res)
        soumissions.append(dict(res))
        if erreur != "simulation":              # journal permanent : une nouvelle tentative n'efface jamais la précédente
            fichier_soum["tentatives"] = [*(fichier_soum.get("tentatives") or []), dict(res)][-1000:]
        if ok:
            deja_faits.add(lien)
        elif not incertain:
            a_garder.add(cmd.get("id"))
        journal.append({"evt": "soumission", "code": code, "campagne": cid, "ok": ok, "erreur": erreur, "le": maintenant})
    vues |= {c.get("id") for c in traites if c.get("id") not in a_garder}
    fichier_soum["commandes_vues"] = sorted(x for x in vues if x)[-500:]
    faits = sum(1 for x in soumissions if x["ok"])
    a_faire = [it for it in demande["items"] if it["lien"] not in deja_faits]
    if not a_faire:
        demande["statut"] = "SOUMISE"
    elif resultats:
        demande["statut"] = "SOUMISE_PARTIEL"
    elif len(refus) == len(a_faire):                # plus rien d'autorisé ni en attente
        demande["statut"] = "REFUSEE" if "REFUSEE" in refus else "REPORTEE"
    demande["resultats"], demande["decide_le"] = resultats, maintenant
    fichier_soum["demande"] = demande
    rates = len(soumissions) - faits
    if soumissions:
        notif = f"🟦 2424 — {faits} lien(s) soumis" + (f", {rates} échec(s)" if rates else "") + "."
    else:
        notif = f"🟦 2424 — demande du {jour} : décision enregistrée, aucun envoi."
    return {"fichier": fichier_soum, "campagnes": campagnes, "soumissions": soumissions,
            "journal": journal, "notification": notif}


# ----------------------------------------------------------------------------- ligne de commande
# `preparer` et `appliquer` lisent/écrivent les vrais fichiers. La soumission RÉELLE passe par
# l'action verrouillée outils/2424/actions/soumettre-video.js, et seulement si DRY_RUN=false.
# La tâche historique relaie la notification (PushNotification) ; cette CLI se contente de l'afficher.
def _charger():
    from .commun import DATA, lire
    clips = lire(DATA / "clips.json", {"clips": []})
    clips = clips.get("clips", clips) if isinstance(clips, dict) else clips
    return {
        "DATA": DATA, "clips": clips,
        "decisions": lire(DATA / "decisions.json", {}),
        "campagnes": lire(DATA / "campagnes.json", {"campagnes": {}}),
        "publications": lire(DATA / "publications_2424.json", {}),
        "soumissions": lire(DATA / "soumissions_2424.json", {}),
        "mode": lire(DATA / "mode_soumission.json", {}),
        "reglages": _reglages(),          # comptes connus (chaines) : règle des soumissions automatiques
    }


def _reglages():
    from .commun import reglages
    return reglages()


def _journaliser(DATA, entrees):
    from .commun import lire, ecrire
    if not entrees:
        return
    j = lire(DATA / "journal_2424.json", {"evenements": []})
    j.setdefault("evenements", []).extend(entrees)
    j["evenements"] = j["evenements"][-2000:]
    ecrire(DATA / "journal_2424.json", j)


def _soumettre_reel(dry_run: bool):
    """Rappel de soumission réelle : lance l'action verrouillée JS. En dry-run → aucune soumission.
    Succès = le registre `publications_2424.json` contient la vidéo au statut SOUMISE (écrit par l'action
    seulement après l'avoir vue dans « Mes vidéos »), jamais une simple phrase dans la sortie."""
    if dry_run:
        return lambda cid, lien, revision=None: {"simulation": True}
    import subprocess
    def un(cid, lien, revision=None):
        import os
        from .commun import DATA, ecrire, lire, maintenant

        def registre(statuts):
            pubs = (lire(DATA / "publications_2424.json", {}) or {}).get("publications") or {}
            return any(_id(x.get("lien")) == _id(lien) and x.get("campagne") == cid and x.get("statut") in statuts
                       for x in pubs.values())
        try:
            camps = lire(DATA / "campagnes.json", {"campagnes": {}})
            fiche = camps["campagnes"][cid]
            if not revision and not fiche.get("autorisation_soumission"):     # trace écrite de la validation faite dans Studio
                fiche["autorisation_soumission"] = {"par": "proprietaire", "le": jour_fr(),
                                                    "note": f"validée dans Studio, envoyée le {maintenant()}"}
                ecrire(DATA / "campagnes.json", camps)
            p = subprocess.run(
                ["node", "outils/2424/actions/soumettre-video.js", cid, lien, "--confirmer", lien],
                capture_output=True, text=True, timeout=240, env={**os.environ, "DRY_RUN": "false", "STUDIO_AUTO_REV":revision or ""})
            if p.returncode == 0 and registre({"SOUMISE"}):
                return {"ok": True}
            sortie = (p.stdout or "") + (p.stderr or "")
            # l'action note le lien au registre AVANT de cliquer : présent sans succès = envoi peut-être fait
            return {"ok": False, "erreur": (sortie.strip().splitlines() or ["échec"])[-1][:200],
                    "incertain": registre({"SOUMISE", "A_VERIFIER"}) or "RESERVATION_" in sortie}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "erreur": type(e).__name__, "incertain": True}
    return un


def main(argv=None):
    import argparse, os
    from .commun import ecrire, maintenant, reglages
    from . import agence, suspensions
    ap = argparse.ArgumentParser(description="Soumission 2424 validée par le propriétaire")
    ap.add_argument("commande", choices=["preparer", "appliquer"])
    ap.add_argument("--ecrire", action="store_true", help="écrit les fichiers (sinon simulation)")
    a = ap.parse_args(argv)
    d = _charger()
    if a.commande == "appliquer" and "soumissions" in suspensions.charger(d["DATA"]):
        print("Soumissions suspendues dans Clipping Studio : rien n'est envoyé.\nNOTIFICATION=(aucune)")
        return 0
    jour, now = jour_fr(), maintenant()
    reg = (reglages().get("auto_2424") or {})
    # DRY_RUN réel seulement si tout est explicitement ouvert (mêmes garde-fous que l'action verrouillée).
    dry = not (a.ecrire and reg.get("actif") is True and reg.get("dry_run") is False
               and os.environ.get("DRY_RUN") == "false")

    if a.commande == "preparer":
        r = preparer(d["clips"], d["decisions"], d["campagnes"]["campagnes"], d["publications"],
                     d["soumissions"], jour, now)
        if a.ecrire and r["raison"] in ("nouvelle", "deja_en_attente", "obsolete"):
            r["fichier"]["demande"]["notifie"] = bool(r["notification"])
            ecrire(d["DATA"] / "soumissions_2424.json", r["fichier"])
        print(f"NB={r['nb']} RAISON={r['raison']}")
        print("NOTIFICATION=" + (r["notification"] or "(aucune)"))
        return 0

    # Mode ON : la file est refaite sur place, sans attendre le prochain passage du chef d'agence.
    from .suivi2424 import instant, mode_valide, urgence
    if mode_valide(d.get("mode"), instant(now) or datetime.now(timezone.utc)):
        frais = preparer(d["clips"], d["decisions"], d["campagnes"]["campagnes"], d["publications"], d["soumissions"], jour, now)
        if frais["raison"] in ("nouvelle", "deja_en_attente"):
            dem = frais["fichier"]["demande"] = dict(frais["fichier"]["demande"])
            dem["items"] = sorted(dem["items"], key=lambda x: (     # campagnes qui ferment ou s'épuisent d'abord
                urgence(d["campagnes"]["campagnes"].get(x["campagne"], {}), instant(now))["reste_h"] or 1e9, x["code"]))
            d["soumissions"] = frais["fichier"]
            if not dry:
                ecrire(d["DATA"] / "soumissions_2424.json", d["soumissions"])      # relu par l'action verrouillée
    # Une ancienne notification ne donne aucun droit sur un lien nouveau.
    offres = eligibles(d["clips"], d["decisions"], d["campagnes"]["campagnes"], d["publications"], jour)
    permis = {(x["code"], x["campagne"], x["lien"]) for x in offres}
    demande = d["soumissions"].get("demande") or {}
    connus = _liens_soumis(d["publications"])                  # déjà soumis ou à vérifier : jamais renvoyé, jamais bloquant
    lot = [x for x in demande.get("items", []) if _id(x["lien"]) not in connus]
    if not lot:
        print("Rien à soumettre.\nNOTIFICATION=(aucune)")
        return 0
    if len({x["code"] for x in lot}) != len(lot):
        raise SystemExit("LOT_OBSOLETE_REVALIDATION_REQUISE")
    valables = {x["code"] for x in lot if (x["code"], x["campagne"], x["lien"]) in permis}
    if len(valables) < len(lot):                               # une vidéo devenue inéligible ne bloque pas les autres
        print(f"{len(lot) - len(valables)} vidéo(s) de la demande plus éligible(s) : ignorée(s).")
    # L'envoi réel n'existe que dans l'environnement qui détient la session 2424 : l'action y contrôle le site en direct.
    if not dry and os.environ.get("SESSION_2424_RESEAU") != "1":
        raise SystemExit("ENVIRONNEMENT_2424_REQUIS")
    commandes = [x for x in agence.charger_commandes() if x.get("source") == "studio"]
    auto = candidats_auto(d, lot, commandes, d.get("mode"), now)
    r = appliquer(d["soumissions"], commandes, d["campagnes"]["campagnes"], jour, now,
                  soumettre_un=_soumettre_reel(dry), valables=valables, automatiques=auto)
    print(("SIMULATION (DRY_RUN) — aucune soumission réelle" if dry else "RÉEL") +
          f" | soumissions tentées={len(r['soumissions'])} ok={sum(1 for x in r['soumissions'] if x['ok'])}")
    if not dry and r["soumissions"]:
        from .commun import DATA, lire
        decisions = lire(DATA / "decisions.json", {})
        ids = {c["code"]: c["id"] for c in d["clips"]}
        for x in r["soumissions"]:
            print(f"{'✔' if x['ok'] else '✘'} {x['code']}" + ("" if x["ok"] else f" : {x['erreur']}"))
            if x["ok"]:
                decisions[ids[x["code"]]].update(soumission_2424="SOUMISE", soumise_le=now)
        ecrire(DATA / "decisions.json", decisions)
    if not dry and r["fichier"] != d["soumissions"]:
        ecrire(d["DATA"] / "soumissions_2424.json", r["fichier"])     # un refus ou un report est noté aussi
    # Une simulation n'écrit jamais rien (ni décision, ni autorisation, ni résultat).
    print("NOTIFICATION=" + (r["notification"] or "(aucune)"))
    return 0


if __name__ == "__main__":                        # pragma: no cover
    raise SystemExit(main())
