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


def _commandes_soumission(commandes: list[dict], jour: str, vues: set[str],
                          maintenant: datetime | None = None,
                          limite_h: int = VALIDITE_AUTORISATION_H) -> dict | None:
    """Dernière commande de soumission non encore vue et ENCORE VALIDE (≤ limite_h après son horodatage `le`,
    quel que soit le jour de la demande). None sinon. Une décision ultérieure (refus/report) l'emporte toujours ;
    la correspondance exacte (codes + sélection lien/campagne) avec la demande du jour est revérifiée dans `appliquer`."""
    pertinentes = ("soumettre_2424", "refuser_soumission_2424", "reporter_soumission_2424")
    limite = (maintenant - timedelta(hours=limite_h)) if maintenant else None
    trouvee = None
    for cmd in commandes:
        if cmd.get("action") not in pertinentes:
            continue
        if cmd.get("id") in vues:
            trouvee = None  # ne jamais revenir à une décision plus ancienne
            continue
        if limite is not None and cmd.get("action") == "soumettre_2424":   # un refus, même sans date, annule toujours
            trouvee = None                         # une autorisation plus ancienne ne ressert jamais
            le = _parse_instant(cmd.get("le"))
            if le is None or le < limite or le > maintenant:   # autorisation expirée (> limite_h) : à renouveler
                continue
        trouvee = cmd                              # la dernière gagne (ordre des commandes)
    return trouvee


def appliquer(fichier_soum: dict, commandes: list[dict], campagnes: dict, jour: str, maintenant: str,
              soumettre_un=None) -> dict:
    """Applique la décision du propriétaire pour la demande du jour.

    - `refuser_soumission_2424` / `reporter_soumission_2424` : aucune soumission, statut noté.
    - `soumettre_2424` : pour CHAQUE lien à la fois présenté dans la demande ET encore éligible ET
      explicitement autorisé (codes listés, ou "TOUTES"), on écrit l'autorisation écrite dans
      campagnes.json puis on appelle `soumettre_un(campagne, lien)` (l'action verrouillée). On ne marque
      « soumis » que si le rappel confirme le succès ; on ne soumet jamais deux fois le même lien.

    Retourne {fichier, campagnes, soumissions:[...], journal:[...], notification}. Sans commande de
    soumission du jour : ne touche à rien."""
    fichier_soum = dict(fichier_soum or {})
    demande = fichier_soum.get("demande") or {}
    journal: list[dict] = []
    if demande.get("statut") == "OBSOLETE" or demande.get("id") != jour or not demande.get("items"):
        return {"fichier": fichier_soum, "campagnes": campagnes, "soumissions": [], "journal": journal,
                "notification": ""}
    vues = set(fichier_soum.get("commandes_vues") or [])
    cmd = _commandes_soumission(commandes, jour, vues, _parse_instant(maintenant))
    if cmd and cmd.get("source") == "studio":
        ids = cmd.get("codes")
        exact = {x["code"]: [x["campagne"], x["lien"]] for x in demande["items"]}
        # Plus de verrou « demande du jour » : la validité est la fenêtre de 48 h (voir _commandes_soumission).
        # On exige toujours que les codes autorisés ET leur sélection (campagne+lien) correspondent EXACTEMENT
        # à la demande du jour encore éligible — si la vidéo, le lien, le compte ou la campagne changent, refus.
        if (cmd.get("par") != "proprietaire"
                or not isinstance(ids, list) or not ids or not all(isinstance(x, str) for x in ids)
                or len(set(ids)) != len(ids) or any(x not in exact for x in ids)
                or cmd.get("selection") != {x: exact[x] for x in ids}):
            cmd = None
    if not cmd:
        return {"fichier": fichier_soum, "campagnes": campagnes, "soumissions": [], "journal": journal,
                "notification": ""}
    vues.add(cmd.get("id"))
    fichier_soum["commandes_vues"] = sorted(x for x in vues if x)[-500:]
    demande["decide_le"] = maintenant

    if cmd["action"] in ("refuser_soumission_2424", "reporter_soumission_2424"):
        demande["statut"] = "REFUSEE" if cmd["action"].startswith("refuser") else "REPORTEE"
        journal.append({"evt": "soumission_decision", "demande": jour, "statut": demande["statut"],
                        "par": "proprietaire", "le": maintenant})
        fichier_soum["demande"] = demande
        return {"fichier": fichier_soum, "campagnes": campagnes, "soumissions": [], "journal": journal,
                "notification": f"🟦 2424 — demande du {jour} {demande['statut'].lower()}."}

    # Autorisation : codes explicitement présentés et encore éligibles.
    presentes = {it["code"]: it for it in demande["items"]}
    demandes_codes = cmd.get("codes")
    if demandes_codes == "TOUTES":
        codes_ok = list(presentes)
    else:
        codes_ok = [c for c in (demandes_codes if isinstance(demandes_codes,list) else []) if c in presentes]  # jamais hors des liens présentés
    par = cmd.get("par") or "proprietaire"
    note = f"autorisation depuis l'application le {maintenant} (demande {jour})"
    campagnes = dict(campagnes)
    soumissions: list[dict] = []
    resultats = demande.get("resultats") or []
    deja_faits = {r["lien"] for r in resultats if r.get("ok")}
    for code in dict.fromkeys(codes_ok):
        it = presentes[code]
        cid, lien = it["campagne"], it["lien"]
        if lien in deja_faits:                      # jamais deux fois
            continue
        fin = str((campagnes.get(cid, {}) or {}).get("date_fin") or "")
        if not _actif(campagnes.get(cid, {}), jour):                      # date limite revérifiée au moment de soumettre
            resultats.append({"code": code, "lien": lien, "campagne": cid, "ok": False,
                              "erreur": "campagne dépassée"})
            journal.append({"evt": "soumission_ignoree", "code": code, "raison": "date_limite"})
            continue
        # Autorisation écrite exigée par outils/2424/actions/soumettre-video.js.
        fiche = dict(campagnes.get(cid, {}))
        fiche["autorisation_soumission"] = {"par": par, "le": jour, "note": note}
        campagnes[cid] = fiche
        ok, erreur = True, None
        if soumettre_un is not None:
            try:
                r = soumettre_un(cid, lien) or {}
                ok = r.get("ok") is True and not r.get("erreur")
                erreur = r.get("erreur")
                if r.get("simulation"):
                    ok, erreur = False, "simulation"
            except Exception as e:                  # jamais « soumis » sur exception
                ok, erreur = False, type(e).__name__
        else:
            ok, erreur = False, "aucun_rappel"      # pas de réseau fourni → rien n'est soumis
        resultats.append({"code": code, "lien": lien, "campagne": cid, "ok": ok, "erreur": erreur})
        if ok:
            deja_faits.add(lien)
        soumissions.append({"code": code, "campagne": cid, "lien": lien, "ok": ok, "erreur": erreur})
        journal.append({"evt": "soumission", "code": code, "campagne": cid, "ok": ok,
                        "erreur": erreur, "le": maintenant})
    faits = sum(1 for r in resultats if r.get("ok"))
    restants = [it for it in demande["items"] if it["lien"] not in deja_faits]
    demande["resultats"] = resultats
    demande["statut"] = "SOUMISE" if not restants else "SOUMISE_PARTIEL"
    fichier_soum["demande"] = demande
    notif = (f"🟦 2424 — {faits} lien(s) soumis"
             + (f", {len(restants)} à refaire" if restants else "")
             + (f", {len(codes_ok) - faits} échec(s)" if (len(codes_ok) - faits) else "") + ".")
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
    }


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
        return lambda cid, lien: {"simulation": True}
    import subprocess
    def un(cid, lien):
        import os
        from .commun import DATA, ecrire, lire, maintenant
        try:
            camps = lire(DATA / "campagnes.json", {"campagnes": {}})
            fiche = camps["campagnes"][cid]
            if not fiche.get("autorisation_soumission"):     # trace écrite de la validation faite dans Studio
                fiche["autorisation_soumission"] = {"par": "proprietaire", "le": jour_fr(),
                                                    "note": f"validée dans Studio, envoyée le {maintenant()}"}
                ecrire(DATA / "campagnes.json", camps)
            p = subprocess.run(
                ["node", "outils/2424/actions/soumettre-video.js", cid, lien, "--confirmer", lien],
                capture_output=True, text=True, timeout=240, env={**os.environ, "DRY_RUN": "false"})
            pubs = (lire(DATA / "publications_2424.json", {}) or {}).get("publications") or {}
            fait = any(_id(x.get("lien")) == _id(lien) and x.get("campagne") == cid and x.get("statut") == "SOUMISE"
                       for x in pubs.values())
            if p.returncode == 0 and fait:
                return {"ok": True}
            sortie = (p.stdout or "") + (p.stderr or "")
            return {"ok": False, "erreur": (sortie.strip().splitlines() or ["échec"])[-1][:200]}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "erreur": type(e).__name__}
    return un


def main(argv=None):
    import argparse, os
    from .commun import ecrire, maintenant, reglages
    from . import agence
    ap = argparse.ArgumentParser(description="Soumission 2424 validée par le propriétaire")
    ap.add_argument("commande", choices=["preparer", "appliquer"])
    ap.add_argument("--ecrire", action="store_true", help="écrit les fichiers (sinon simulation)")
    a = ap.parse_args(argv)
    d = _charger()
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

    # Une ancienne notification ne donne aucun droit sur un lien nouveau.
    offres = eligibles(d["clips"], d["decisions"], d["campagnes"]["campagnes"], d["publications"], jour)
    permis = {(x["code"], x["campagne"], x["lien"]) for x in offres}
    lot = (d["soumissions"].get("demande") or {}).get("items", [])
    if len({x["code"] for x in lot}) != len(lot) or any(
        (x["code"], x["campagne"], x["lien"]) not in permis for x in lot
    ):
        raise SystemExit("LOT_OBSOLETE_REVALIDATION_REQUISE")
    # L'envoi réel n'existe que dans l'environnement qui détient la session 2424 : l'action y contrôle le site en direct.
    if not dry and os.environ.get("SESSION_2424_RESEAU") != "1":
        raise SystemExit("ENVIRONNEMENT_2424_REQUIS")
    r = appliquer(d["soumissions"], [x for x in agence.charger_commandes() if x.get("source") == "studio"], d["campagnes"]["campagnes"], jour, now,
                  soumettre_un=_soumettre_reel(dry))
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
