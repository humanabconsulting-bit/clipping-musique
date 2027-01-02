"""Relevés de passage (chantier 3, étape A) : ce que chaque tâche a VRAIMENT fait, pour « État du système » de Studio.

Écrits sur la branche `releves` du dépôt PRIVÉ (jamais sur main : aucun conflit, aucune donnée du moteur touchée) :
- etat.json       : dernier passage de chaque tâche, opération réelle, faits par service ;
- intentions.json : envois Buffer annoncés avant d'être faits (musique/envois.py) ;
- cloudflare.json : pouls du réveil Studio, écrit par Studio, lu ici (surveillance indépendante).

Un relevé absent ou ancien n'est jamais « tout va bien » : Studio l'affiche « Inconnu ».
Le journal public n'affiche que des nombres. Un relevé raté ne fait jamais échouer la tâche.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import time
import uuid
from datetime import datetime, timedelta, timezone

from . import suspensions
from .commun import DATA, lire, reglages, sur_github
from .suspensions import initialise

BRANCHE = "releves"
TACHES = ("chef", "publication", "buffer", "drive", "consolidation", "montage", "rapport")
POULS_MAX_H = 5         # Studio écrit son pouls toutes les 2 h : au-delà, le réveil Cloudflare est jugé arrêté


class Illisible(RuntimeError):
    pass


# ------------------------------------------------------------------------------------------ branche `releves`
def _gh(*args, corps=None) -> tuple[int, str]:
    r = subprocess.run(["gh", "api", *args, *(["--input", "-"] if corps is not None else [])], text=True,
                       input=json.dumps(corps) if corps is not None else None, capture_output=True, timeout=60)
    return r.returncode, r.stdout if r.returncode == 0 else r.stdout + r.stderr


def _depot() -> str:
    return f"repos/{os.environ.get('GH_REPO') or os.environ.get('DEPOT_DONNEES', '')}"


def lire_branche(nom: str, gh=_gh) -> tuple[dict, str | None]:
    """(contenu, sha). Fichier ou branche absents : ({}, None). Toute autre erreur : Illisible, jamais « vide »."""
    code, t = gh(f"{_depot()}/contents/{nom}?ref={BRANCHE}")
    if code:
        if "404" in t:
            return {}, None
        raise Illisible(nom)
    try:
        j = json.loads(t)
        return json.loads(base64.b64decode(j["content"])), j["sha"]
    except (ValueError, KeyError) as e:
        raise Illisible(nom) from e


def _creer_branche(gh) -> None:
    code, t = gh(f"{_depot()}/git/trees", corps={"tree": [{"path": "LISEZMOI.txt", "mode": "100644", "type": "blob",
                 "content": "Relevés de fonctionnement écrits par le programme. Ne pas fusionner dans main.\n"}]})
    if not code:
        code, t = gh(f"{_depot()}/git/commits", corps={"message": "Relevés : création", "tree": json.loads(t)["sha"], "parents": []})
    if not code:
        gh(f"{_depot()}/git/refs", corps={"ref": f"refs/heads/{BRANCHE}", "sha": json.loads(t)["sha"]})


def modifier(nom: str, changer, message: str, gh=_gh, essais: int = 5, pause=time.sleep) -> dict:
    """Lecture → modification → écriture contrôlée par le sha : un passage simultané n'efface jamais l'autre."""
    for i in range(essais):
        doc, sha = lire_branche(nom, gh)
        doc = changer(doc) or doc
        corps = {"message": message, "branch": BRANCHE,
                 "content": base64.b64encode((json.dumps(doc, ensure_ascii=False, indent=1) + "\n").encode()).decode(),
                 **({"sha": sha} if sha else {})}
        code, t = gh("-X", "PUT", f"{_depot()}/contents/{nom}", corps=corps)
        if not code:
            return doc
        if sha is None and "404" in t:
            _creer_branche(gh)
        pause(1 + i)
    raise Illisible(f"{nom} : écriture refusée")


class Intentions:
    """Mémoire des envois Buffer. `reserver` est atomique : GitHub refuse l'écriture si le fichier a changé depuis la
    lecture (sha), et la réservation d'un autre passage est alors vue. Hors GitHub (tests, Mac) : mémoire vive."""

    def __init__(self, gh=_gh, durable: bool | None = None, pause=time.sleep):
        self.gh, self.durable, self.pause, self.vive = gh, sur_github() if durable is None else durable, pause, {}

    def _doc(self) -> dict:
        doc, sha = lire_branche("intentions.json", self.gh)
        if sha is None and initialise("intentions"):
            raise Illisible("intentions.json a disparu")      # jamais lu comme « aucun envoi »
        return doc

    def lire(self, k: str) -> dict | None:
        return (self._doc().get("envois") or {}).get(k) if self.durable else self.vive.get(k)

    def reserver(self, k: str, vue: dict | None, fiche: dict) -> bool:
        """Vrai seulement si l'état est encore celui lu (`vue`) : sinon un autre passage a réservé entre-temps."""
        fiche = {**fiche, "jeton": uuid.uuid4().hex, "passage": os.environ.get("GITHUB_RUN_ID", "")}
        if not self.durable:
            if self.vive.get(k) != vue:
                return False
            self.vive[k] = fiche
            return True
        pris = {}

        def changer(d):
            if not d and initialise("intentions"):
                raise Illisible("intentions.json a disparu")
            actuel = (d.get("envois") or {}).get(k)
            if actuel != vue and (actuel or {}).get("jeton") != fiche["jeton"]:
                raise DejaPris(k)
            d.setdefault("envois", {})[k] = fiche
            pris["ok"] = True
            return d
        try:
            modifier("intentions.json", changer, "Envoi Buffer : réservation", self.gh, pause=self.pause)
        except DejaPris:
            return False
        return bool(pris)

    def noter(self, k: str, **maj) -> None:
        if not self.durable:
            self.vive[k] = {**self.vive.get(k, {}), **maj}
            return

        def changer(d):
            e = d.setdefault("envois", {})
            e[k] = {**e.get(k, {}), **maj}
            return d
        modifier("intentions.json", changer, f"Envoi Buffer : {maj.get('etat', 'note')}", self.gh, pause=self.pause)


class DejaPris(Exception):
    pass


def intentions(maintenant: datetime, gh=_gh) -> tuple[dict, object]:
    """(mémoire, sauver) pour musique/remontage.py (lancements). Hors GitHub (tests, Mac) : mémoire vive seulement."""
    if not sur_github():
        return {}, lambda: None
    try:
        doc, _ = lire_branche("intentions.json", gh)
    except (Illisible, subprocess.SubprocessError, OSError):
        def refuser():
            raise Illisible("intentions")
        return {}, refuser                # sans mémoire durable, rien n'est lancé
    memoire = dict(doc.get("lancements") or {})

    def sauver():
        def changer(d):
            limite = (maintenant - timedelta(days=30)).isoformat()
            d["lancements"] = {k: v for k, v in {**(d.get("lancements") or {}), **memoire}.items() if str(v.get("le", "9")) >= limite}
            return d
        modifier("intentions.json", changer, "Remontage : intention", gh)
    return memoire, sauver


# ------------------------------------------------------------------------------------------ faits lus dans les données
def _d(s):
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _service(etat, le=None, info="", erreur="", consequence="", fraicheur_h=6, **plus) -> dict:
    return {"etat": etat, "le": le, "info": info, "erreur": erreur, "consequence": consequence, "fraicheur_h": fraicheur_h, **plus}


ILLISIBLE = "bilan Drive illisible"


def synchro_drive(dr: dict) -> tuple[str, str]:
    """(reussie | partielle | echouee | inconnue, phrase courte) d'après le bilan écrit par le passage Drive.
    Un bilan abîmé (bloc qui n'est pas un objet, nombre écrit en lettres) donne « inconnue », jamais une exception :
    sinon plus AUCUN relevé n'était écrit, pour toutes les tâches."""
    try:
        return _synchro_drive(dr)
    except (AttributeError, TypeError, ValueError):
        return "inconnue", ILLISIBLE


def _synchro_drive(dr: dict) -> tuple[str, str]:
    s = dr.get("synchro") or {}
    if not s:
        return ("reussie" if dr.get("dernier_passage") else "inconnue"), ""
    if s.get("etat") == "echouee":
        return "echouee", "synchronisation échouée" + (f" : {s.get('cause')}" if s.get("cause") else " : aucun fichier importé")
    n, act = int(s.get("erreurs") or 0), int(s.get("action_requise") or 0)
    if s.get("etat") == "partielle" or n:
        return "partielle", f"{n} import(s) en erreur" + (f", dont {act} à traiter dans Studio" if act else ", nouvel essai automatique")
    return "reussie", ""


def service_drive(dr: dict) -> dict:
    """Drive n'est « ok » que si le dossier a été relu ET qu'aucun import ne reste en erreur (01/01)."""
    niveau, phrase = synchro_drive(dr)
    if phrase == ILLISIBLE:
        return _service("inconnu", None, "", phrase, fraicheur_h=6)
    total = f"{len(dr.get('importes') or {})} fichier(s) importé(s) au total"
    if niveau == "echouee":
        return _service("panne", (dr.get("synchro") or {}).get("le"), total, phrase, "Les nouveaux fichiers déposés ne sont pas importés", 6)
    if niveau == "partielle":
        return _service("attention", dr.get("dernier_passage"), f"{total}, {phrase}", phrase,
                        "Ces fichiers ne sont pas disponibles pour les montages", 6,
                        erreurs=(dr.get("synchro") or {}).get("erreurs"), action_requise=(dr.get("synchro") or {}).get("action_requise"))
    return _service("ok" if dr.get("dernier_passage") else "inconnu", dr.get("dernier_passage"), total, fraicheur_h=6)


def retards_publication(cfg: dict, clips: list[dict], decisions: dict, now: datetime) -> list[str]:
    """Vidéos validées, avec un créneau dans la fenêtre d'envoi, et toujours absentes de Buffer."""
    codes = {c["id"]: c.get("code") for c in clips if c.get("id")}
    fin = now + timedelta(hours=cfg.get("fenetre_heures", 6))
    return sorted(codes[k] for k, d in decisions.items() if codes.get(k) and d.get("statut") == "approuve" and not d.get("buffer")
                  and not d.get("opposition") and (t := _d(d.get("prevu_le"))) and now < t <= fin)


def services(cfg: dict, d: dict, now: datetime) -> dict:
    """Faits par service. `d` : fichiers du dépôt de données déjà lus (None = absent ou illisible)."""
    out = {}
    clips, decisions = d.get("clips") or [], d.get("decisions") or {}
    actifs = [c for c in cfg.get("chaines", []) if c.get("actif") and c.get("service", "tiktok") == "tiktok"]
    ag = d.get("agence") or {}
    pause = {n for n, k in ((ag.get("exploitation") or {}).get("comptes") or {}).items() if k.get("pause")}
    for ch in actifs:                                            # Buffer : un service par compte, jamais regroupés
        nom, v = ch["nom"], (d.get("comptes_buffer") or {}).get(ch["nom"]) or {}
        f = ((d.get("buffer_file") or {}).get("comptes") or {}).get(nom) or {}
        n = len(f.get("lignes") or []) if f.get("etat") == "lue" else None
        info = f"{n} vidéo(s) programmée(s)" if n is not None else "file non lue"
        if nom in pause:
            s = _service("pause", v.get("le"), "Compte en pause", consequence="Rien n'est envoyé sur ce compte")
        elif v.get("ok") is True:
            s = _service("ok", v.get("le"), info)
        elif v.get("ok") is False:
            s = _service("panne", v.get("le"), info, str(v.get("erreur") or v.get("etat") or "connexion refusée")[:120],
                         "Envois suspendus sur ce compte seulement")
        else:
            s = _service("inconnu", v.get("le"), "Connexion pas encore vérifiée", consequence="Aucun envoi tant que le compte n'est pas vérifié")
        out[f"buffer:{nom}"] = {**s, "nom": f"Buffer {nom}"}
    s2 = d.get("session_2424")
    if not s2:
        out["2424"] = _service("inconnu", info="Aucune lecture enregistrée", fraicheur_h=10)
    else:
        ok = s2.get("etat") == "ok"
        out["2424"] = _service("ok" if ok else "panne", s2.get("derniere_reussie") if ok else s2.get("le"),
                               "Campagnes, liens et gains lus" if ok else "", "" if ok else "session refusée ou expirée",
                               "" if ok else "Campagnes et gains figés, aucune soumission", 10)
    ex = ag.get("exploitation") or {}
    n_al = len((ag.get("chef") or {}).get("alertes") or [])
    out["chef"] = _service("ok" if ag.get("maj") else "inconnu", ag.get("maj"),
                           f"{len(ag.get('en_cours') or {})} montage(s) suivi(s), {n_al} alerte(s)")
    p = d.get("passages") or []
    p = [x for x in p if isinstance(x, dict) and x.get("fin")][-1:] or [{}]
    ok = p[0].get("statut") == "ok" and bool(p[0].get("codes"))
    out["montage"] = _service("inconnu" if not p[0] else "ok" if ok else "attention", p[0].get("fin"),
                              f"{len(p[0].get('codes') or [])} vidéo(s) au dernier montage" if p[0] else "Aucun montage enregistré",
                              "" if ok or not p[0] else "dernier montage sans vidéo", fraicheur_h=None)
    par = d.get("paroles")
    if isinstance(par, dict):
        # 01/01 : seules comptent les vidéos réellement bloquées par leurs paroles (état exclusif du stock), pas les
        # essais, écartées, défectueuses ou campagnes terminées qui portent encore la marque « à vérifier » (47 au lieu de 11).
        etats = (ex.get("videos") or {})
        relire = sum(1 for c in clips if (etats.get(c.get("code")) or {}).get("etat") == "paroles"
                     and (decisions.get(c.get("id")) or {}).get("statut") in (None, "attente", "en_attente")) if etats else \
            sum(1 for c in clips if c.get("paroles_a_verifier") and not (decisions.get(c.get("id")) or {}).get("paroles_ok")
                and (decisions.get(c.get("id")) or {}).get("statut") in (None, "en_attente") and not c.get("ecartee"))
        valides = sum(1 for e in par.values() if isinstance(e, dict) and e.get("zones_valides"))
        out["paroles"] = _service("ok", now.isoformat(timespec="seconds"),
                                  f"{len(par)} morceau(x), {valides} avec passage validé, {relire} vidéo(s) à relire")
    else:
        out["paroles"] = _service("panne", now.isoformat(timespec="seconds"), "", "bibliothèque illisible", "Nouveaux montages sans paroles vérifiées")
    out["drive"] = service_drive(d.get("drive") or {})
    ret = retards_publication(cfg, clips, decisions, now)
    verif = sorted(c.get("code") for c in clips if (decisions.get(c.get("id")) or {}).get("envoi_a_verifier"))
    if verif:
        out["publications"] = _service("panne", now.isoformat(timespec="seconds"), "", f"{len(verif)} envoi(s) à vérifier dans Buffer",
                                       "Ces vidéos ne sont pas renvoyées", codes=verif[:20])
    elif cfg.get("publication_auto") is not True:
        out["publications"] = _service("pause", now.isoformat(timespec="seconds"), "Publication automatique coupée")
    else:
        # Un envoi en retard n'est jugé que par le passage de publication : ici, on donne la liste.
        prog = sum(1 for x in decisions.values() for i in (x.get("buffer") or {}).values()
                   if isinstance(i, dict) and (t := _d(i.get("prevu"))) and t > now)
        out["publications"] = _service("ok", now.isoformat(timespec="seconds"),
                                       f"{prog} programmée(s), {len(ret)} validée(s) à envoyer dans les 6 h", codes=ret[:20])
    pubs = ((d.get("publications_2424") or {}).get("publications") or {}).values()
    douteux = sum(1 for x in pubs if isinstance(x, dict) and "VERIFIER" in str(x.get("statut") or "").upper())
    attente = sum(1 for x in decisions.values() if x.get("soumission_2424") == "A_SOUMETTRE")
    mode = (d.get("mode_soumission") or {}).get("auto") is True
    out["soumissions"] = _service("panne" if douteux else "ok" if d.get("publications_2424") else "inconnu",
                                  (d.get("publications_2424") or {}).get("maj"),
                                  f"{attente} lien(s) en attente, envoi automatique {'activé' if mode else 'coupé'}",
                                  f"{douteux} envoi(s) à vérifier sur 2424" if douteux else "",
                                  "Ces liens ne sont pas renvoyés" if douteux else "", 10)
    co = (d.get("consolidation") or {}).get("journal") or []
    le = next((x.get("le") for x in reversed(co) if isinstance(x, dict) and x.get("le")), None)
    out["consolidation"] = _service("ok" if le else "inconnu", le, "Dernière fusion avec changement", fraicheur_h=None)
    arrets = suspensions.charger(d.get("DATA"))
    for comp, cles in {"participation": (), "ressources": ("drive",), "production": ("montage",), "programmation": (),
                       "publications": ("publications",), "soumissions": ("soumissions",)}.items():
        for k in cles if comp in arrets else ():
            out[k] = {**out[k], "etat": "pause", "info": "Suspendu dans Clipping Studio"}
    if "drive" in suspensions.facultatifs(d.get("DATA")) and "drive" in out:
        out["drive"] = {**out["drive"], "etat": "pause", "info": "Importation suspendue dans l'application"}
    return out


NOMS_FICHIERS = ("clips", "decisions", "agence", "comptes_buffer", "buffer_file", "session_2424", "passages", "drive",
                 "publications_2424", "mode_soumission", "consolidation", "revenus_2424")


def donnees() -> dict:
    return {**{n: lire(DATA / f"{n}.json", None) for n in NOMS_FICHIERS}, "paroles": lire(DATA / "paroles_verifiees.json", None), "DATA": DATA}


def effet(tache: str, cfg: dict, d: dict, now: datetime, debut: datetime) -> tuple[bool | None, str]:
    """L'opération a-t-elle RÉELLEMENT eu lieu ? None = impossible à dire. (« success » de GitHub ne suffit pas.)"""
    recent = lambda s: (t := _d(s)) is not None and t >= debut - timedelta(minutes=2)       # noqa: E731
    if tache == "publication":
        if "publications" in suspensions.charger(d.get("DATA")) or cfg.get("publication_auto") is not True:
            return None, "publications suspendues"
        n = sum(1 for x in (d.get("decisions") or {}).values() for i in (x.get("buffer") or {}).values()
                if isinstance(i, dict) and recent(i.get("le")))
        r = retards_publication(cfg, d.get("clips") or [], d.get("decisions") or {}, now)
        return not r, f"{n} envoyée(s) à Buffer" + (f", {len(r)} validée(s) non envoyée(s)" if r else "")
    if tache == "buffer":
        v = d.get("comptes_buffer") or {}
        lus = sum(1 for x in v.values() if recent(x.get("le")))
        return bool(v) and lus == len(v), f"{lus} compte(s) relu(s) sur {len(v)}"
    if tache == "drive":
        dr = d.get("drive") or {}
        niveau, phrase = synchro_drive(dr)
        if phrase == ILLISIBLE:
            return None, phrase
        if niveau == "echouee" and recent((dr.get("synchro") or {}).get("le")):
            return False, phrase
        if not recent(dr.get("dernier_passage")):
            return False, "dossier non relu"
        if niveau == "partielle":
            # Le dossier A été relu : la lecture compte pour la fraîcheur (derniere_reussie). Les imports en erreur
            # restent visibles ici et sont portés par le service drive = « attention » (service_drive), pas par un
            # faux « passage raté » qui faisait passer Drive en « intervention » tant qu'une décision attendait.
            return True, "dossier relu, mais " + phrase
        return True, "dossier relu"
    if tache == "chef":
        ok = recent((d.get("agence") or {}).get("maj"))
        return ok, "planning recalculé" if ok else "planning non recalculé"
    if tache == "montage":
        p = (d.get("passages") or [{}])[-1]
        if str(p.get("id")) != os.environ.get("GITHUB_RUN_ID", "?"):
            return None, "aucun montage enregistré pour ce passage"
        return p.get("statut") == "ok" and bool(p.get("codes")), f"{len(p.get('codes') or [])} vidéo(s) produite(s)"
    return None, ""


def noter(doc: dict, tache: str, *, cfg: dict, d: dict, now: datetime, debut: datetime, technique: str, passage: str,
          declencheur: str) -> dict:
    """Ajoute un passage à l'état. Rejouer le même passage le remplace, il n'est jamais compté deux fois."""
    ok, texte = effet(tache, cfg, d, now, debut) if technique == "success" else (False, "")
    if technique != "success" and tache == "drive":     # passage rouge : la cause écrite par le bilan Drive est gardée
        vu, cause = effet(tache, cfg, d, now, debut)
        texte = cause if vu is False else ""
    t = doc.setdefault("taches", {}).setdefault(tache, {})
    ligne = {"id": passage, "debut": debut.isoformat(timespec="seconds"), "fin": now.isoformat(timespec="seconds"),
             "duree_s": max(0, round((now - debut).total_seconds())), "technique": technique, "effet": ok,
             "info": texte, "par": declencheur}
    t["passages"] = [x for x in t.get("passages", []) if x.get("id") != passage][-59:] + [ligne]
    if technique == "success" and ok is not False:
        t["derniere_reussie"] = ligne["fin"]
    if technique != "success" or ok is False:
        t["derniere_erreur"] = {"le": ligne["fin"], "texte": texte or f"passage GitHub : {technique}"}
    if technique != "success" and tache == "drive":     # … et l'état du service Drive (« panne ») arrive tout de suite
        doc.setdefault("services", {})["drive"] = service_drive(d.get("drive") or {})
    if technique == "success":
        doc["services"] = services(cfg, d, now)
        doc["comptes"] = ((d.get("agence") or {}).get("exploitation") or {}).get("comptes") or {}
        doc["creneaux"] = creneaux(cfg, d, now)
        doc["chiffres"] = chiffres(d, now)
        doc["remontages"] = [{k: x.get(k) for k in ("code", "etat", "motif")} for x in (d.get("agence") or {}).get("remontages") or []][:30]
    doc.update(version=1, maj=now.isoformat(timespec="seconds"))
    return doc


def creneaux(cfg: dict, d: dict, now: datetime) -> list[dict]:
    """Prochains créneaux des vidéos validées : le réveil Studio prépare l'envoi avant l'heure. Sans titre ni artiste."""
    codes = {c["id"]: c.get("code") for c in d.get("clips") or [] if c.get("id")}
    out = [{"code": codes.get(k), "compte": x.get("chaine"), "le": x["prevu_le"], "envoyee": bool(x.get("buffer"))}
           for k, x in (d.get("decisions") or {}).items()
           if (t := _d(x.get("prevu_le"))) and now < t < now + timedelta(hours=72) and x.get("statut") in ("approuve", "publie")]
    return sorted(out, key=lambda x: x["le"])[:40]


def chiffres(d: dict, now: datetime) -> dict:
    """Chiffres du jour (heure de France) pour le rapport de Studio. Donnée absente = None, jamais 0 inventé."""
    from zoneinfo import ZoneInfo
    paris = ZoneInfo("Europe/Paris")
    jour = lambda s: (t := _d(s)) and t.astimezone(paris).date()                              # noqa: E731
    auj, demain = now.astimezone(paris).date(), (now + timedelta(days=1)).astimezone(paris).date()
    clips, dec = d.get("clips"), d.get("decisions")
    out = {"jour": auj.isoformat(), "le": now.isoformat(timespec="seconds")}
    if clips is None or dec is None:
        return out
    codes = {c["id"]: c.get("code") for c in clips if c.get("id")}
    out["produites"] = sorted(c["code"] for c in clips if c.get("code") and jour(c.get("traite_le")) == auj)
    out["publiees"] = sorted(codes[k] for k, x in dec.items() if codes.get(k) and jour(x.get("publie_le")) == auj)
    out["demain"] = [{"code": codes[k], "compte": x.get("chaine"), "le": i["prevu"]} for k, x in dec.items() if codes.get(k)
                     for i in (x.get("buffer") or {}).values() if isinstance(i, dict) and i.get("post") and jour(i.get("prevu")) == demain]
    if d.get("publications_2424"):
        out["soumises"] = sorted(codes[k] for k, x in dec.items() if codes.get(k) and x.get("soumission_2424") in ("SOUMISE", "DEJA_SOUMISE")
                                 and jour(x.get("soumise_le")) == auj)
    ex = (d.get("agence") or {}).get("exploitation") or {}
    if ex.get("comptes"):
        out["comptes"] = {n: {k: v.get(k) for k in ("examiner", "stock", "manque", "pause")} for n, v in ex["comptes"].items()}
    rev = d.get("revenus_2424") or {}
    if rev.get("campagnes"):                          # montants affichés par 2424, en centimes ; « en attente » n'est pas acquis
        som = lambda k: sum(x[k] for x in rev["campagnes"].values() if isinstance(x, dict) and isinstance(x.get(k), (int, float)))    # noqa: E731
        out["gains"] = {"en_attente": som("en_attente"), "a_venir": som("a_venir"), "recu": som("recu"), "le": rev.get("maj")}
    return out


# ------------------------------------------------------------------------------------------ surveillance de Cloudflare
def surveiller(pouls: dict | None, memoire: dict, now: datetime) -> tuple[str, bool]:
    """(état, signaler ?) : GitHub vérifie que le réveil Studio bat encore. Ne relance jamais rien (pas de boucle),
    et ne signale qu'une fois par panne."""
    if not pouls or not _d(pouls.get("le")):
        return "jamais_vu", False                  # réveil pas encore déployé : rien à signaler
    arrete = now - _d(pouls["le"]) > timedelta(hours=POULS_MAX_H)
    if not arrete:
        memoire.pop("panne_depuis", None)
        return "ok", False
    nouveau = memoire.get("panne_depuis") != pouls["le"]
    memoire["panne_depuis"] = pouls["le"]
    return "arrete", nouveau


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("commande", choices=["noter", "surveiller", "voir"])
    p.add_argument("tache", nargs="?", choices=TACHES, default="chef")
    p.add_argument("--statut", default="success")
    p.add_argument("--debut", default="")
    a = p.parse_args(argv)
    now = datetime.now(timezone.utc)
    if a.commande == "voir":                        # lecture privée, hors GitHub
        print(json.dumps(services(reglages(), donnees(), now), ensure_ascii=False, indent=1))
        return 0
    try:
        if a.commande == "surveiller":
            etat = {}

            def changer(doc):
                etat["r"] = surveiller(lire_branche("cloudflare.json")[0], doc.setdefault("surveillance", {}), now)
                doc["surveillance"].update(etat=etat["r"][0], verifie_le=now.isoformat(timespec="seconds"))
                return doc
            modifier("etat.json", changer, "Surveillance du réveil Studio")
            print("Réveil Studio :", etat["r"][0])
            if etat["r"][1]:
                print("::error::Le réveil de Clipping Studio (Cloudflare) ne répond plus. Les horaires GitHub continuent seuls.")
                return 1                            # passage rouge = e-mail GitHub, une seule fois par panne
            return 0
        debut = _d(a.debut) or now
        cfg, d = reglages(), donnees()
        modifier("etat.json", lambda doc: noter(
            doc, a.tache, cfg=cfg, d=d, now=now, debut=debut, technique=a.statut,
            passage=os.environ.get("GITHUB_RUN_ID", now.isoformat()), declencheur=os.environ.get("GITHUB_EVENT_NAME", "manuel")),
            f"Relevé : {a.tache}")
        print("Relevé enregistré")
    except Exception as e:  # noqa: BLE001 — un relevé manquant s'affiche « Inconnu » ; la tâche, elle, a réussi
        print(f"Relevé non enregistré : {type(e).__name__}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
