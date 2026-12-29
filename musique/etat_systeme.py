"""État du système (29/12, demandé par le propriétaire) : un tableau lisible dans Clipping Studio (Réglages) pour
savoir si le programme tourne sans ouvrir Claude ni GitHub.

Règles :
- chaque ligne vient d'une donnée RÉELLE du dépôt privé ; sans donnée → « Inconnu » (jamais deviné) ;
- une notification UNIQUE quand un composant important tombe en panne, et une seule au rétablissement
  (mémoire dans data/etat_systeme.json → `notifies`).

Usage : python -m musique.etat_systeme            (affiche)
        python -m musique.etat_systeme --ecrire   (écrit data/etat_systeme.json, affiche les notifications à envoyer)
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

INCONNU = "inconnu"
IMPORTANTS = ("chef_agence", "surveillance_2424", "buffer", "moteur_musique", "synchronisation")


def _date(x):
    try:
        d = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _age(le, maintenant, ok_h, attention_h):
    """ok / attention / panne selon l'ancienneté du dernier passage réussi ; inconnu sans date."""
    d = _date(le)
    if not d:
        return INCONNU
    h = (maintenant - d).total_seconds() / 3600
    return "ok" if h <= ok_h else "attention" if h <= attention_h else "panne"


def _lire(dossier: Path, nom: str):
    try:
        return json.loads((dossier / nom).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def calculer(donnees: Path, maintenant: datetime | None = None) -> dict:
    maintenant = maintenant or datetime.now(timezone.utc)
    data, cfg = donnees / "data", _lire(donnees, "config/reglages.json") or {}
    agence = _lire(data, "agence.json") or {}
    lignes = {}

    def ligne(cle, nom, etat, info="", le=None):
        lignes[cle] = {"nom": nom, "etat": etat, "info": info or ("Inconnu" if etat == INCONNU else ""), "le": le}

    # Chef d'agence : toutes les 3 h → normal jusqu'à 4 h, à surveiller jusqu'à 8 h
    ag = cfg.get("agence") or {}
    if ag.get("pause") is True:
        ligne("chef_agence", "Chef d'agence", "pause", "pause générale", agence.get("maj"))
    else:
        ligne("chef_agence", "Chef d'agence", _age(agence.get("maj"), maintenant, 4, 8),
              f"{len(agence.get('evaluations') or {})} campagne(s) évaluée(s)" if agence.get("maj") else "", agence.get("maj"))

    # Surveillance 2424 : dernière lecture des campagnes terminée
    j = ((_lire(data, "journal_2424.json") or {}).get("entrees")) or []
    fins = [x for x in j if x.get("evenement") == "fin" and (x.get("details") or {}).get("script") == "lire-campagnes"]
    der = fins[-1]["t"] if fins else None
    ligne("surveillance_2424", "Surveillance 2424", _age(der, maintenant, 4, 8), "dernière lecture réussie" if der else "", der)
    # Session 2424 : « expirée » seulement si une erreur de session suit la dernière lecture réussie
    erreurs = [x for x in j if x.get("evenement") == "erreur" and (x.get("t") or "") > (der or "")]
    sess = [x for x in erreurs if "session" in json.dumps(x.get("details") or {}, ensure_ascii=False).lower()]
    if sess:
        ligne("session_2424", "Session 2424", "panne", "expirée : à renouveler", sess[-1].get("t"))
    elif der and _age(der, maintenant, 8, 8) == "ok":
        ligne("session_2424", "Session 2424", "ok", "valide (lecture réussie)", der)
    else:
        ligne("session_2424", "Session 2424", INCONNU)

    # Agent du Mac : aucune donnée de présence dans le dépôt pour l'instant
    mac = _lire(data, "agent_mac.json") or {}
    ligne("agent_mac", "Agent Mac", _age(mac.get("vu_le"), maintenant, 2, 24) if mac else INCONNU, "", mac.get("vu_le"))

    drive = _lire(data, "drive.json") or {}
    ligne("drive", "Google Drive", _age(drive.get("dernier_passage"), maintenant, 2, 24), "", drive.get("dernier_passage"))

    bib = ((_lire(data, "bibliotheque_2424.json") or {}).get("campagnes")) or {}
    dates = [v.get(k) for v in bib.values() for k in ("lu_le", "absente_le") if v.get(k)]
    ligne("bibliotheques", "Bibliothèques", _age(max(dates), maintenant, 26, 72) if dates else INCONNU,
          f"{len(bib)} campagne(s) suivie(s)" if bib else "", max(dates) if dates else None)

    # Moteurs
    ed = _lire(data, "en_direct.json") or {}
    if ag.get("production_auto") is not True:
        ligne("moteur_musique", "Moteur Musique", "pause", "production automatique coupée", ed.get("maj"))
    elif str(ed.get("statut") or "").lower() in ("echec", "erreur", "failure"):
        ligne("moteur_musique", "Moteur Musique", "panne", str(ed.get("dernier_message") or "")[:80], ed.get("maj"))
    elif ed:
        ligne("moteur_musique", "Moteur Musique", "ok", str(ed.get("dernier_message") or "")[:80], ed.get("maj"))
    else:
        ligne("moteur_musique", "Moteur Musique", INCONNU)
    moteurs = cfg.get("moteurs") or {}
    for cle, nom in (("streamer", "Moteur Streamer"), ("youtube", "Moteur YouTube / émissions")):
        m = moteurs.get(cle)
        ligne("moteur_" + cle, nom, m if m in ("actif", "pause", "simulation") else INCONNU)

    # Buffer, par compte
    buf = _lire(data, "comptes_buffer.json") or {}
    comptes = {k: v for k, v in buf.items() if isinstance(v, dict)}
    if comptes:
        ko = [k for k, v in comptes.items() if v.get("ok") is False]
        ligne("buffer", "Buffer", "panne" if ko else _age(min(v.get("le") or "" for v in comptes.values()), maintenant, 3, 24),
              ("refusé : " + ", ".join(ko)) if ko else f"{len(comptes)} compte(s) connecté(s)",
              max(v.get("le") or "" for v in comptes.values()) or None)
        lignes["buffer"]["comptes"] = {k: ("ok" if v.get("ok") else "panne") for k, v in comptes.items()}
    else:
        ligne("buffer", "Buffer", INCONNU)

    cons = ((_lire(data, "consolidation.json") or {}).get("journal")) or []
    le = cons[-1].get("le") if cons else None
    ligne("synchronisation", "Synchronisation", _age(le, maintenant, 4, 12), "dernière consolidation" if le else "", le)

    st = (_lire(data, "stockage.json") or {})
    if isinstance(st.get("octets"), (int, float)) and isinstance(st.get("maximum"), (int, float)) and st["maximum"] > 0:
        pct = round(100 * st["octets"] / st["maximum"])
        ligne("stockage", "Stockage (salle)", "ok" if pct < 70 else "attention" if pct < 85 else "panne", f"{pct} % utilisé", st.get("le"))
    else:
        ligne("stockage", "Stockage (salle)", INCONNU)

    ligne("github_actions", "GitHub Actions", INCONNU, "consommation non lisible depuis le programme")

    att = agence.get("demandes_en_attente") or []
    ligne("erreurs", "À faire par toi", "attention" if att else "ok",
          f"{len(att)} demande(s) en attente" if att else "rien", agence.get("maj"))
    return {"maj": maintenant.isoformat(timespec="seconds"), "lignes": lignes}


def notifications(avant: dict | None, apres: dict) -> list[str]:
    """Une notification par passage panne ↔ rétablissement d'un composant important, jamais répétée."""
    notifies = dict((avant or {}).get("notifies") or {})
    msgs = []
    for cle in IMPORTANTS:
        x = (apres["lignes"].get(cle) or {})
        etat = x.get("etat")
        if etat == "panne" and notifies.get(cle) != "panne":
            msgs.append(f"🔴 {x.get('nom')} : en panne{' — ' + x['info'] if x.get('info') else ''}")
            notifies[cle] = "panne"
        elif etat == "ok" and notifies.get(cle) == "panne":
            msgs.append(f"🟢 {x.get('nom')} : fonctionne de nouveau")
            notifies[cle] = "ok"
    apres["notifies"] = notifies
    return msgs


if __name__ == "__main__":
    from .commun import DONNEES
    avant = _lire(DONNEES, "data/etat_systeme.json")
    etat = calculer(DONNEES)
    msgs = notifications(avant, etat)
    for x in etat["lignes"].values():
        print(f"{x['nom']:28} {x['etat']:10} {x['info']}")
    for m in msgs:
        print("NOTIFIER", m)
    if "--ecrire" in sys.argv:
        (DONNEES / "data" / "etat_systeme.json").write_text(json.dumps(etat, ensure_ascii=False, indent=2) + "\n",
                                                            encoding="utf-8")
