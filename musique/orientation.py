"""Plan de routage 2424 en observation. Pas de réseau, écriture ou lancement."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation

from .seuils import budget_positif
from .strategie import norm, type_campagne

BINKS = "@binkstom6clip"
# 29/12 : affectation PAR DÉFAUT (organisation confirmée par le propriétaire le 29/12). Les réglages
# `affectations` (config/reglages.json, modifiables sans toucher au code, plus tard depuis le Studio) la remplacent :
# {"emission": "@compte_emissions", "football": "@compte_foot", ...}. Aucun compte n'est créé ici.
DESTINATIONS = dict.fromkeys(("streamer", "emission", "reaction"), BINKS)


def destination(mode, reglages=None):
    """Compte TikTok suggéré pour une catégorie : réglage `affectations` d'abord, sinon l'organisation par défaut.
    Un compte inconnu de `chaines` ou en pause n'est jamais proposé (→ None, à examiner)."""
    aff = ((reglages or {}).get("affectations") or {})
    compte = aff.get(mode) if isinstance(aff, dict) and aff.get(mode) else DESTINATIONS.get(mode)
    chaines = (reglages or {}).get("chaines")
    if compte and isinstance(chaines, list) and chaines and not any(ch.get("nom") == compte for ch in chaines):
        connus = (reglages or {}).get("comptes_hors_planning") or [BINKS]
        if compte not in connus:
            return None
    return compte
MOTEURS = {"musique": "musique", "streamer": "auto", "emission": "auto", "reaction": "auto"}
REACTION = r"\b(?:reacts?|reactions?|reagit|reagissent)\b"
STREAM = r"\b(?:streamers?|streameuses?|streams?|twitch|gameplay|vod|live kick)\b"
EMISSION = r"\b(?:interviews?|podcasts?|emissions?|planete rap|radio|plateau tv)\b"
SON = r"\b(?:morceau|single|album|refrain|son officiel|clip officiel|titre musical|freestyle|mixtape)\b"
INTERDIT = r"\b(?:sans|sauf|pas de|eviter|interdit de|aucune?|ne pas)\b[^.,;!\n]{0,40}?"


def classer(c):
    """Privilégier la consigne de montage. Un support seul ne suffit pas."""
    titre = norm(c.get("titre"))
    brief = c.get("brief") or ""
    if not titre or not brief.strip() or c.get("brief_complet") is not True:
        return None, "brief ou titre incomplet"
    # Retirer les URL et traiter les interdictions avant la détection.
    b = re.sub(r"https?://\S+", " ", brief, flags=re.I)
    clauses = [norm(x) for x in re.split(r"[.;!?,\n]", b)]
    positifs = []
    for x in clauses:
        # Garder le début positif, même si la restriction suit dans la même phrase.
        x = re.sub(INTERDIT + r"(?:" + "|".join((REACTION, STREAM, EMISSION, SON)) + ")", " ", x)
        x = re.sub(REACTION + r".{0,16}?\b(?:interdits?|interdites?|refuses?)\b", " ", x)
        positifs.append(x)
    texte = " ".join(positifs)
    if re.search(r"\b(?:reaction|react)\b", titre) and not re.search(REACTION, texte):
        return None, "réaction à confirmer"
    if re.search(REACTION, texte):
        if re.search(r"\b(?:ou|facultatif|optionnel|possible)\b", texte):
            return None, "plusieurs formats possibles"
        return "reaction", "réaction demandée"
    stream = bool(re.search(STREAM, titre+" "+texte))
    emission = bool(re.search(EMISSION, titre+" "+texte) or re.search(
        r"\b(?:clipper|decouper|extraire)\b.{0,48}\b(?:video youtube|passage youtube)\b", texte))
    musique = bool(re.search(SON, texte))
    if emission and not stream and re.search(r"\b(?:decouper|extraire|clipper)\b.{0,60}\b(?:passage|interview|emission|planete rap)\b", texte):
        return "emission", "découpe explicite d’une émission"
    if sum((stream, emission, musique)) > 1:
        return None, "brief mixte"
    if emission:
        return "emission", "émission ou vidéo longue"
    if stream:
        return "streamer", "stream ou gameplay"
    if musique or type_campagne(c)["type"] in {"album", "ep", "mixtape", "freestyle"}:
        return "musique", "promotion musicale"
    return None, "format à préciser"


def euros(valeur):
    try:
        n = Decimal(str(valeur))
        return n if n.is_finite() else None
    except InvalidOperation:
        return None


def orienter(cid, c, ev, jour, reglages=None):
    def fiche(etat, raison, mode=None):
        moteur = MOTEURS.get(mode)
        if mode == "reaction" and re.search(SON + r"|\b(?:un son|au son|le son|chanson|musique)\b", norm(c.get("brief"))):
            moteur = "musique"
        activite = ("musique" if moteur=="musique" else
                    "emission" if mode=="emission" else "streamer" if moteur=="auto" else None)
        return dict(campagne=cid, etat=etat, motif=raison, format=mode, moteur=moteur,
                    activite=activite, compte_suggere=destination(mode, reglages))
    if c.get("id", cid) != cid:
        return fiche("examiner", "identifiant incohérent")
    decision = ev.get("decision")
    site = norm(c.get("statut_site"))
    restant = c.get("budget_restant")
    pct = euros(c.get("pourcentage_utilise"))
    if (decision in ("ARRETER", "IGNORER") or site in ("terminee", "epuisee")
            or c.get("statut") in ("TERMINEE", "IGNOREE")):
        return fiche("exclue", "arrêt ou exclusion existante")
    if ev.get("statut_production") == "EN_ATTENTE_BUDGET" or c.get("budget_a_confirmer"):
        return fiche("examiner", "budget à confirmer")
    if not budget_positif(restant) or (pct is not None and pct >= 100):
        return fiche("examiner", "budget absent ou épuisé")
    if not isinstance(c.get("date_fin"), str):
        return fiche("examiner", "fin inconnue")
    try:
        fin = date.fromisoformat(c["date_fin"][:10])
    except ValueError:
        return fiche("examiner", "date illisible")
    if fin < jour:
        return fiche("exclue", "date dépassée")
    mode, raison = classer(c)
    if not mode:
        return fiche("examiner", raison)
    if not any(norm(x)=="tiktok" for x in c.get("plateformes") or []):
        return fiche("examiner", "TikTok non confirmé", mode)
    if decision == "PARTICIPER" and site=="offre" and c.get("statut") in ("DECOUVERTE","ANALYSEE","ELIGIBLE"):
        return fiche("offre", "accord de la marque requis", mode)
    if ev.get("bloque") or c.get("en_attente_decision") or c.get("participation_en_attente"):
        return fiche("examiner", "blocage existant", mode)
    if (decision != "PRODUIRE" or site != "en cours" or
            c.get("statut") not in {"REJOINTE","CONTENUS_DISPONIBLES","MONTAGE_EN_COURS",
                                    "EN_ATTENTE_VALIDATION","APPROUVEE","PROGRAMMEE","PUBLIEE","SOUMISE","SUIVIE"}):
        return fiche("examiner", "participation ou décision non confirmée", mode)
    return fiche("orientation", raison, mode)


def plan(campagnes, evaluations, jour, montages=(), *, actifs=(), pause=False, suspendues=()):
    """Un seul instantané pour les deux moteurs. Jamais de création de tâche."""
    existants = {j.get("campagne") for j in montages if isinstance(j,dict)}
    existants.update(actifs)
    lignes = []
    for cid, c in campagnes.items():
        try:
            r = orienter(cid, c, evaluations.get(cid, {}), jour)
            if (pause or cid in suspendues) and r["etat"] != "exclue":
                r.update(etat="pause", motif="suspension du chef d’agence")
            if cid in existants and r["etat"] == "orientation":
                r.update(etat="deja_prevue", motif="montage déjà prévu par le moteur existant")
            if r["etat"] == "orientation":
                # Clé stable malgré les fluctuations de budget ou de date de lecture.
                base = [cid, r["format"], r["moteur"], r["compte_suggere"], c.get("titre"), c.get("brief")]
                r["cle"] = hashlib.sha256(json.dumps(base, ensure_ascii=False).encode()).hexdigest()
        except (ValueError,TypeError,AttributeError,KeyError):
            r = dict(campagne=cid, etat="examiner", motif="fiche illisible", format=None, moteur=None)
        lignes.append(r)
    return {"simulation": True, "fiches": lignes, "totaux": dict(Counter(x["etat"] for x in lignes))}
