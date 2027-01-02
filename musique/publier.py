"""Planning + publication TikTok via Buffer (gratuit) — reprend la logique de pack.py et publier.py du stream.

Pour la musique il n'y a qu'une chaîne TikTok : pas de « paires » ni de pack à importer à la main.
À chaque passage (workflow « Publier », toutes les 4 h) :
  1. PLANNING : les vidéos VALIDÉES dans le tableau de bord (statut « approuve ») et publiables
     (accord de l'artiste, pas de nudité, pas de passage muet) reçoivent un créneau
     (`heures` de la chaîne, `par_jour` max, heure de France, au plus 1 clip par son et par jour) ;
  2. PROGRAMMATION : quand le créneau est dans moins de `fenetre_heures` (6 h), la vidéo est déposée sur
     le dépôt public tampon puis programmée sur Buffer (file gratuite : 10 posts max par chaîne) ;
  3. NETTOYAGE : retirée du dépôt public dès que Buffer l'a publiée (ou 12 h après le créneau),
     jamais des Releases GitHub : les masters sont conservés sans limite de durée (31/12).
Rien ne part sans validation (auto_approuver = false par défaut).

Usage : python -m musique.publier            (planning + programmation + nettoyage)
        python -m musique.publier planning   (planning seulement, sans rien envoyer)
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import agence, buffer, chef, cloud, comptes, controles, envois, exploitation, preuves, registre, releves, remplacements, retraits, strategie_prod, suivi, suspensions, validation
from .commun import CLIPS, DATA, DECISIONS, artiste, ecrire, lire, maintenant, reglages

ALERTE_MARQUE = ("⚠ {code} : {artiste} est en « contenu de marque » : l'API Buffer ne permet pas (à notre "
                 "connaissance) de cocher l'option TikTok « contenu de marque ». Coche-la à la main dans "
                 "TikTok après publication (… > Paramètres de la publication > Divulgation du contenu).")


def suspendue(d: dict) -> str:
    """29/12 : une demande de modification en cours (a_refaire non faite) ou une décision à vérifier après
    consolidation suspend la publication de CETTE version (raison, ou "" si publiable)."""
    if isinstance(d.get("a_refaire"), dict) and not d["a_refaire"].get("fait") and not d["a_refaire"].get("abandonne_le"):
        return "modification demandée"
    if d.get("verification_requise"):
        return "décision à vérifier"
    return ""


def statut(c: dict, decisions: dict) -> str:
    return decisions.get(c["id"], {}).get("statut", c.get("statut", "en_attente"))


def _minutes(h) -> int:
    """19 → 1140 ; "15:30" → 930."""
    if isinstance(h, str) and ":" in h:
        a, b = h.split(":", 1)
        return int(a) * 60 + int(b)
    return int(h) * 60


def campagnes_finies() -> set:
    """25/12 : une campagne terminée, épuisée ou ignorée → plus aucune vidéo planifiée pour elle."""
    out = set()
    evals = ((lire(DATA / "agence.json", {}) or {}).get("evaluations")) or {}
    auj = datetime.now(timezone.utc).date().isoformat()
    for cid, c in ((lire(DATA / "campagnes.json", {}) or {}).get("campagnes") or {}).items():
        ev = evals.get(cid) or {}
        if c.get("statut") in ("TERMINEE", "IGNOREE") or str(c.get("statut_site") or "").lower() in (
                "terminee", "terminée", "epuisee", "épuisée", "cloturee", "clôturée") \
                or ev.get("decision") == "ARRETER" or ev.get("statut_production") == "EN_ATTENTE_BUDGET" \
                or (c.get("date_fin") and str(c["date_fin"])[:10] < auj):
            out.add(cid)       # 25/12 : budget incertain / épuisé ou date passée → rien de programmé
    return out


def planifier(cfg: dict, clips: list[dict], decisions: dict, maintenant_utc: datetime) -> int:
    tz = ZoneInfo(cfg.get("fuseau", "Europe/Paris"))
    faits = 0
    ag = agence.regl(cfg, agence.charger_commandes())
    if agence.vrai(ag.get("pause")):
        print("Pause générale (agence.pause) : aucune nouvelle vidéo planifiée")
        return 0
    if "programmation" in ag["suspendus"]:
        print("Programmation suspendue dans Clipping Studio : aucune nouvelle vidéo planifiée")
        return 0
    if chef.actif(cfg):
        return planifier_besoins(cfg, clips, decisions, maintenant_utc)
    finies = campagnes_finies()
    contexte_stock = exploitation.contexte(cfg, clips, decisions, maintenant_utc)
    fiches = registre.construire(clips, decisions, registre.empreintes_sources(lire(DATA / "medias.json", {}),
                                                                             lire(DATA / "empreintes_sources.json", {})))
    for ch in [c for c in cfg.get("chaines", []) if c.get("actif") and c["nom"] not in ag["comptes_en_pause"]]:
        # créneaux : 19 ou "15:30" (heure de France) → minutes depuis minuit
        heures = sorted(_minutes(h) for h in (ch.get("heures") or agence.HEURES_DEFAUT))
        par_jour = ch.get("par_jour", len(heures))
        pris = {}  # jour → [heures prises]
        for d in decisions.values():
            if d.get("chaine") == ch["nom"] and d.get("prevu_le"):
                q = datetime.fromisoformat(d["prevu_le"]).astimezone(tz)
                pris.setdefault(q.date(), []).append(q.hour * 60 + q.minute)
        a_placer = [c for c in clips if statut(c, decisions) == "approuve"
                    and not decisions.get(c["id"], {}).get("prevu_le")
                    and decisions.get(c["id"], {}).get("chaine_prevue") in (None, "", ch["nom"])
                    and decisions.get(c["id"], {}).get("campagne") not in ag["campagnes_en_pause"]
                    and decisions.get(c["id"], {}).get("campagne") not in finies          # campagne terminée
                    and not decisions.get(c["id"], {}).get("opposition")
                    and not suspendue(decisions.get(c["id"], {}))
                    and (c.get("video") or {}).get("type") == "release"
                    and not c.get("ecartee")]          # écartée par le contrôle qualité : jamais programmée
        a_placer.sort(key=lambda c: (-(c.get("score") or 0)))
        for c in a_placer:
            if not exploitation.garde(cfg, c, decisions.get(c["id"], {}), ch["nom"], maintenant_utc, contexte_stock):
                continue
            fiche = artiste(cfg, c["artiste"])
            dc = decisions.get(c["id"], {})
            cible = str(c.get("compte_cible") or controles.compte_du_style(c, cfg) or "").lower().lstrip("@")
            if not dc.get("chaine_prevue") and cible and cible != ch["nom"].lower().lstrip("@"):
                continue                      # faite pour l'autre compte : elle attend son tour, jamais bloquée ici
            if validation.refus_envoi(cfg, c, dc, ch["nom"], "programmation"):
                continue                      # validation automatique coupée ou retirée : elle attend le propriétaire
            pb = controles.publiable(c, fiche, dict(dc, chaine=ch["nom"]))
            if pb:
                decisions.setdefault(c["id"], {})["bloque"] = pb
                print(f"• {c.get('code')} non planifiée : {' ; '.join(pb)}")
                continue
            son = f"{c['artiste']}/{c.get('titre_son', '')}"
            place = None
            for j in range(0, 14):
                jour = (maintenant_utc.astimezone(tz) + timedelta(days=j)).date()
                if len(pris.get(jour, [])) >= par_jour:
                    continue
                # 31/12 : plusieurs vidéos DIFFÉRENTES d'un même morceau le même jour sont permises ; jamais les mêmes
                # extraits (musique ou images) sur l'autre compte le même jour.
                if registre.du_jour({**fiches[c["code"]], "compte": ch["nom"]}, jour.isoformat(), fiches):
                    continue
                if not exploitation.garde(cfg, c, decisions.get(c["id"], {}), ch["nom"], maintenant_utc, contexte_stock, jour):
                    continue
                for h in heures:
                    quand = datetime.combine(jour, datetime.min.time(), tz).replace(hour=h // 60, minute=h % 60)
                    if h in pris.get(jour, []) or quand < maintenant_utc + timedelta(minutes=40):
                        continue
                    place = quand
                    break
                if place:
                    break
            if not place:
                print(f"• {c.get('code')} : plus de créneau libre sur 14 jours")
                continue
            pris.setdefault(place.date(), []).append(place.hour * 60 + place.minute)
            fiches[c["code"]].update(compte=ch["nom"], prevu=place.astimezone(timezone.utc).isoformat(timespec="seconds"))
            decisions.setdefault(c["id"], {}).update(
                chaine=ch["nom"], son=son, prevu_le=place.astimezone(timezone.utc).isoformat(timespec="seconds"),
                legende=decisions.get(c["id"], {}).get("legende") or c.get("legende", ""), maj=maintenant())
            decisions[c["id"]].pop("bloque", None)
            faits += 1
            print(f"✔ {c.get('code')} planifiée sur {ch['nom']} le {place:%d/%m à %Hh%M} (heure de France)")
    return faits


def planifier_besoins(cfg: dict, clips: list[dict], decisions: dict, maintenant_utc: datetime) -> int:
    """Chef d'agence V2 : créneaux des 72 h remplis avec le stock UNIQUE, collisions entre comptes exclues."""
    v = exploitation.vue(cfg, clips, decisions, maintenant_utc)
    par_code = {c["code"]: c for c in clips if c.get("code")}
    pl = chef.planning(cfg, v["tableau"], clips, decisions, v["camps"], v["registre"], maintenant_utc,
                       chef.regles(cfg)["objectifs"]["couverture_heures"], False, v["scores"])
    faits = 0
    for x in pl["lignes"]:
        if not x.get("nouveau"):
            continue
        c = par_code[x["code"]]
        d = decisions.setdefault(c["id"], {})
        if validation.refus_envoi(cfg, c, d, x["compte"], "programmation", v["camps"].get(d.get("campagne"))):
            continue                          # programmation automatique coupée pour ce compte, ou niveau retombé : elle attend
        pb = controles.publiable(c, artiste(cfg, c["artiste"]), dict(d, chaine=x["compte"]))
        if pb:
            d["bloque"] = pb
            print(f"• {c['code']} non planifiée : {' ; '.join(pb)}")
            continue
        d.update(chaine=x["compte"], son=f"{c['artiste']}/{c.get('titre_son', '')}",
                 prevu_le=x["quand"].astimezone(timezone.utc).isoformat(timespec="seconds"),
                 legende=d.get("legende") or c.get("legende", ""), maj=maintenant())
        d.pop("bloque", None)
        faits += 1
        print(f"✔ {c['code']} planifiée sur {x['compte']} le {x['quand']:%d/%m à %Hh%M} (heure de France)")
    for code, x in pl["collisions"].items():
        print(f"• {code} attend un autre jour : mêmes extraits que {x[0]['avec']} sur l'autre compte")
    return faits


def heberger(c: dict, d: dict) -> None:
    """Dépose la vidéo sur le dépôt public tampon, où Buffer viendra la lire, et le note."""
    v = c["video"]
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["gh", "release", "download", v["tag"], "-p", v["nom"], "-D", tmp], check=True, capture_output=True)
        d["cloud_url"] = cloud.envoyer(Path(tmp) / v["nom"], c["code"])
    d.update(cloud_id=c["code"], cloud_le=maintenant())
    d.pop("cloud_supprime", None)


def programmer(cfg: dict, clips: dict, decisions: dict, maintenant_utc: datetime, seulement: set | None = None) -> int:
    """`seulement` : identifiants des seules vidéos à envoyer (remplacement) ; les contrôles regardent toujours toutes les vidéos."""
    ag = agence.regl(cfg, agence.charger_commandes())
    if agence.vrai(ag.get("pause")):
        print("Pause générale (agence.pause) : rien n'est envoyé à Buffer")
        return 0
    if "publications" in ag["suspendus"]:
        print("Publications suspendues dans Clipping Studio : rien n'est envoyé à Buffer")
        return 0
    memoire = releves.Intentions()
    connus, legendes = envois_connus(clips, decisions)
    ordres = agence.charger_commandes()
    if seulement is None:
        lus: dict = {}
        lever_doutes(cfg, clips, decisions, memoire, ordres, connus, legendes, maintenant_utc, lus)
        confirmer_sorties(cfg, clips, decisions, memoire, ordres, connus, legendes, maintenant_utc, lus)
    registre_2424, releve_buffer = _source("publications_2424.json")[0], _source("buffer_file.json")[0]
    finies = campagnes_finies()
    contexte_stock = exploitation.contexte(cfg, list(clips.values()), decisions, maintenant_utc)
    fiches = registre.construire(list(clips.values()), decisions, registre.empreintes_sources(
        lire(DATA / "medias.json", {}), lire(DATA / "empreintes_sources.json", {})))
    chaines = {ch["nom"]: ch for ch in cfg.get("chaines", []) if ch.get("actif") and ch.get("buffer_id")
               and ch["nom"] not in ag["comptes_en_pause"]}
    total, pleins = 0, set()
    for cid, d in sorted(decisions.items(), key=lambda x: x[1].get("prevu_le", "")):
        if seulement is not None and cid not in seulement:
            continue
        c = clips.get(cid)
        ch = chaines.get(d.get("chaine", ""))
        if not c or not ch or ch["nom"] in pleins or not d.get("prevu_le") or ch["buffer_id"] in (d.get("buffer") or {}) \
                or d.get("envoi_a_verifier") or (d.get("sortie_prouvee") or {}).get("chaine") == ch["nom"]:
            # jamais renvoyée tant que le doute n'est pas levé, ni si sa sortie sur ce compte est prouvée
            continue
        if contexte_stock is not None and (d.get("statut") != "approuve" or
                not exploitation.garde(cfg, c, d, ch["nom"], maintenant_utc, contexte_stock)):
            continue
        refus = validation.refus_envoi(cfg, c, d, ch["nom"], "publication")
        if refus:                             # interrupteur coupé, étape coupée ou niveau retombé : rien n'est envoyé
            print(f"• {c.get('code')} pas envoyée : {refus[0]}")
            continue
        quand = datetime.fromisoformat(d["prevu_le"])
        if quand < maintenant_utc + timedelta(minutes=10) or quand > maintenant_utc + timedelta(hours=cfg.get("fenetre_heures", 6)):
            continue
        if d.get("campagne") in ag["campagnes_en_pause"] or d.get("campagne") in finies \
                or d.get("opposition") or d.get("statut") == "rejete" or suspendue(d):
            print(f"• {c.get('code')} : campagne en pause, vidéo refusée ou suspendue ({suspendue(d) or '-'}), pas envoyée")
            continue
        # Dernier contrôle avant l'envoi : l'horaire ou le compte a pu changer depuis le planning.
        memes = registre.du_jour({**fiches[c["code"]], "compte": ch["nom"]}, registre.jour(quand), fiches) if c.get("code") else []
        if memes:
            d["collision"] = {"avec": memes[0]["avec"], "correction": memes[0]["correction"], "le": maintenant()}
            d.pop("prevu_le", None)          # replacée un autre jour au prochain planning ; la vidéo n'est pas modifiée
            fiches[c["code"]]["prevu"] = None
            print(f"✘ {c.get('code')} pas envoyée : trop proche de {memes[0]['avec']}, qui sort le même jour ({memes[0]['compte']})")
            continue
        d.pop("collision", None)
        fiche = artiste(cfg, c["artiste"])
        # Contrôle typo : bloquant seulement si le réglage l'active (sinon simple observation).
        # Le diagnostic est celui écrit par le moteur de rendu (`typo_diag`) ; absent = pas de blocage.
        td = d.get("typo_diag") if (cfg.get("controle_typo") or {}).get("bloquant") else None
        pb = controles.publiable(c, fiche, d, typo_diag=td)  # revérifié juste avant (accord retiré entre-temps ?)
        if fiche.get("contenu_de_marque") and d.get("approuve_par") in ("exception", "auto"):
            pb.append("contenu de marque : la mention ne peut pas être cochée automatiquement")
        if pb:
            print(f"✘ {c.get('code')} bloquée : {' ; '.join(pb)}")
            continue
        deja = preuves.liens(c.get("code"), ch["nom"], d, registre_2424, releve_buffer)
        if deja:                              # 02/01 : un lien TikTok existe déjà sur ce compte → jamais un 2e post en silence
            d["envoi_a_verifier"] = {"motif": "un lien TikTok existe déjà sur ce compte", "le": maintenant(), "chaine": ch["nom"],
                                     "prevu": quand.isoformat()}
            preuves.annoter(d["envoi_a_verifier"], {"fortes": [{"source": "lien_tiktok", "texte": preuves.LIBELLES["lien_tiktok"], "detail": x}
                                                               for x in deja], "faibles": [], "illisibles": []}, "", maintenant())
            print(f"⚠ {c.get('code')} : déjà sortie sur ce compte d'après un lien TikTok, pas renvoyée")
            continue
        en_file = sum(1 for x in decisions.values() for b, info in (x.get("buffer") or {}).items()
                      if b == ch["buffer_id"] and info.get("prevu", "") > maintenant_utc.isoformat())
        if en_file >= cfg.get("buffer_file_max", 10):
            print(f"• file Buffer pleine sur {ch['nom']} ({en_file}) : {c.get('code')} attend le prochain passage")
            pleins.add(ch["nom"])     # seul ce compte attend ; les autres comptes continuent
            continue
        try:
            if not d.get("cloud_url") or d.get("cloud_supprime"):
                heberger(c, d)
            buffer.CLE = ch.get("buffer_cle", "BUFFER_API_KEY_MUSIQUE")
            texte = d.get("legende") or c.get("legende", "")
            pid, present = envois.envoyer(
                code=c["code"], chaine=ch["nom"], canal=ch["buffer_id"], texte=texte, quand=quand,
                maintenant=maintenant_utc, memoire=memoire, connus=connus, legende_unique=legendes[envois._texte(texte)] <= 1,
                lire_posts=lambda: buffer.posts(buffer.organisation_de(ch["buffer_id"]), [ch["buffer_id"]]),
                creer=lambda: buffer.programmer(ch["buffer_id"], "tiktok", texte, d["cloud_url"],
                                                quand.strftime("%Y-%m-%dT%H:%M:%S.000Z")))
            if present:
                print(f"• {c['code']} : déjà dans Buffer, reprise sans nouvel envoi")
            d.pop("envoi_a_verifier", None)
            d.setdefault("buffer", {})[ch["buffer_id"]] = {"post": pid, "chaine": ch["nom"], "le": maintenant(),
                                                           "prevu": quand.isoformat()}
            d.update(statut="publie", publie_le=quand.isoformat())
            total += 1
            print(f"✔ {c['code']} programmée sur {ch['nom']}")
            if fiche.get("contenu_de_marque"):
                d["marque_a_cocher"] = True
                print(ALERTE_MARQUE.format(code=c["code"], artiste=fiche["nom"]))
        except envois.AVerifier as e:
            d["envoi_a_verifier"] = {"motif": str(e), "le": maintenant(), "chaine": ch["nom"], "prevu": quand.isoformat()}
            print(f"⚠ {c.get('code')} : à vérifier dans Buffer ({e}), pas renvoyée")
        except Exception as e:
            print(f"✘ {c.get('code')} : {e}")
    return total


def envois_connus(clips: dict, decisions: dict) -> tuple[dict, Counter]:
    """({post Buffer: code}, combien de nos vidéos portent chaque légende)."""
    connus, legendes = {}, Counter()
    for k, c in clips.items():
        d = decisions.get(k) or {}
        legendes[envois._texte(d.get("legende") or c.get("legende", ""))] += 1
        for i in (d.get("buffer") or {}).values():
            if isinstance(i, dict) and i.get("post"):
                connus[i["post"]] = c.get("code")
    return connus, legendes


def _source(nom: str) -> tuple[dict, bool]:
    """(contenu, lisible ?) d'un fichier de preuves. Absent = rien d'enregistré ; abîmé = illisible, jamais pris pour vide."""
    try:
        x = json.loads((DATA / nom).read_text(encoding="utf-8"))
        return (x, True) if isinstance(x, dict) else ({}, False)
    except FileNotFoundError:
        return {}, True
    except (ValueError, OSError):
        return {}, False


def _post_seul(client, post: str) -> dict | None:
    """Un post relu par son numéro : {} s'il n'existe plus, None si Buffer n'a pas pu répondre."""
    try:
        return client.post(post) or {}
    except envois.Refus as e:
        return {} if "404" in str(e) else None
    except OSError:                           # réseau, délai dépassé, erreur du serveur (requests en hérite)
        return None
    except Exception:  # noqa: BLE001 — Buffer répond « introuvable » par une erreur
        return {}


def croiser(c: dict, d: dict, ch: dict, memoire, connus: dict, legendes, post: str | None = None, lus: dict | None = None,
            client=None) -> tuple[dict, list | None, dict | None, dict | None]:
    """(preuves croisées, file Buffer, intention, post connu relu). Lecture seule. `lus` : files déjà relues pendant ce passage."""
    client, lus = client or buffer, {} if lus is None else lus
    cid, texte = ch["buffer_id"], d.get("legende") or c.get("legende", "")
    buffer.CLE = ch.get("buffer_cle", "BUFFER_API_KEY_MUSIQUE")
    if cid not in lus:
        try:
            lus[cid] = client.posts(client.organisation_de(cid), [cid])
        except Exception as e:  # noqa: BLE001
            print(f"⚠ file Buffer illisible ({type(e).__name__})")
            lus[cid] = None
    posts, intention, historique = lus[cid], None, True
    try:
        intention = memoire.lire(envois.cle(c["code"], ch["nom"]))
    except Exception:  # noqa: BLE001
        historique = False
    post, seul = post or (intention or {}).get("post"), {}
    if post and posts is not None:
        seul = next((p for p in posts if p.get("id") == post), None) or _post_seul(client, post)
    (reg, ok1), (rel, ok2), (ret, ok3) = (_source(f) for f in ("publications_2424.json", "buffer_file.json", retraits.FICHIER))
    p = preuves.croiser(c["code"], ch["nom"], cid, d, posts=posts, seul=seul, intention=intention,
                        lisible={"historique": historique and ok3, "registre_2424": ok1, "releve_buffer": ok2},
                        registre=reg, releve=rel, retires=(ret.get(c["code"]) or {}).get("retires"), connus=connus, texte=texte,
                        legende_unique=legendes[envois._texte(texte)] <= 1)
    return p, posts, intention, seul


def _sortie_prouvee(c: dict, d: dict, ch: dict, memoire, prevu: str | None, par: str, now: datetime) -> None:
    """La vidéo est en ligne sur ce compte (lien daté, ou parole du propriétaire) : elle ne sera plus jamais renvoyée."""
    try:
        memoire.noter(envois.cle(c["code"], ch["nom"]), etat="confirmee", preuve=par, confirmee_le=now.isoformat())
    except Exception:  # noqa: BLE001 — la décision ci-dessous suffit à interdire l'envoi
        pass
    d["sortie_prouvee"] = {"chaine": ch["nom"], "par": par, "le": now.isoformat(timespec="seconds"), "prevu": prevu}
    d.update(statut="publie", chaine=d.get("chaine") or ch["nom"], publie_le=d.get("publie_le") or prevu, maj=maintenant())
    print(f"✔ {c['code']} : sortie confirmée ({'lien TikTok' if par == 'lien_tiktok' else 'dit par le propriétaire'}), aucun nouvel envoi")


def _libre(d: dict, fiche: dict, ch: dict, now: datetime) -> None:
    """Trace gardée de chaque envoi déclaré « pas sortie » et admis : pourquoi la vidéo a pu être reprogrammée."""
    d.setdefault("envois_sans_sortie", []).append({"chaine": ch["nom"], "prevu": fiche.get("prevu"), "le": now.isoformat(timespec="seconds"),
                                                   "par": "proprietaire", "traces": fiche.get("traces") or []})


def lever_doutes(cfg, clips, decisions, memoire, ordres, connus, legendes, now, lus: dict | None = None) -> None:
    """« Publications à vérifier » : même après le créneau, même vidéo en pause. Lecture de Buffer, jamais de création."""
    lus = {} if lus is None else lus
    for cid, d in decisions.items():
        doute = d.get("envoi_a_verifier")
        nom = (doute or {}).get("chaine") or d.get("chaine")
        ch = next((x for x in cfg.get("chaines", []) if x.get("nom") == nom and x.get("buffer_id")), None)
        if doute and ch and clips.get(cid) and verifier_envoi(clips[cid], d, ch, memoire, ordres, connus, legendes, now, lus) \
                and not d.get("buffer") and (d.get("sortie_prouvee") or {}).get("chaine") != nom \
                and (d.get("prevu_le") or "9") <= now.isoformat():
            d.pop("prevu_le", None)              # créneau passé : replacée au prochain planning


def verifier_envoi(c: dict, d: dict, ch: dict, memoire, ordres: list, connus: dict, legendes, now: datetime, lus: dict | None = None) -> bool:
    """Croise Buffer, les liens TikTok et l'historique pour une « Publication à vérifier », sans rien créer. Vrai = doute levé.
    Une seule preuve de sortie, ou une source illisible : la réponse « pas sortie » ne suffit pas (musique/preuves.py)."""
    doute, texte = d["envoi_a_verifier"], d.get("legende") or c.get("legende", "")
    p, posts, _, _ = croiser(c, d, ch, memoire, connus, legendes, lus=lus)
    rep, rep_le = envois.reponse(ordres, c["code"], doute.get("le"))
    preuves.annoter(doute, p, rep, now.isoformat(timespec="seconds"))
    prevu = doute.get("prevu") or d.get("prevu_le")
    etat, pid = "a_verifier", None
    if posts is not None:
        admise = "absente" if preuves.reponse_suffisante(rep, rep_le, p, doute) else "presente" if rep == "presente" else ""
        try:
            etat, pid = envois.resoudre(
                code=c["code"], chaine=ch["nom"], canal=ch["buffer_id"], texte=texte, memoire=memoire, maintenant=now, connus=connus,
                legende_unique=legendes[envois._texte(texte)] <= 1, reponse=admise, lire_posts=lambda: posts)
        except Exception as e:  # noqa: BLE001 — illisible : le doute reste
            print(f"⚠ {c['code']} : toujours à vérifier dans Buffer ({type(e).__name__})")
            return False
    if etat == "a_verifier":
        reg, rel = _source("publications_2424.json")[0], _source("buffer_file.json")[0]
        lien = preuves.lien_de_ce_creneau(preuves.liens(c["code"], ch["nom"], d, reg, rel), prevu)
        en_file = posts is None or any(x["source"] == "buffer_programme" for x in p["fortes"])
        if lien or rep == "presente" and not en_file:
            d.pop("envoi_a_verifier", None)
            _sortie_prouvee(c, d, ch, memoire, prevu, "lien_tiktok" if lien else "proprietaire", now)
            return True
        print(f"⚠ {c['code']} : toujours à vérifier, pas renvoyée ({len(p['fortes']) + len(p['faibles'])} trace(s), "
              f"{len(p['illisibles'])} source(s) illisible(s))")
        return False
    d.pop("envoi_a_verifier", None)
    if etat == "confirmee":
        d.setdefault("buffer", {})[ch["buffer_id"]] = {"post": pid, "chaine": ch["nom"], "le": maintenant(), "prevu": prevu}
        d.update(statut="publie", publie_le=prevu, prevu_le=prevu, chaine=ch["nom"])
        connus[pid] = c["code"]
        print(f"✔ {c['code']} : retrouvée dans Buffer, aucun nouvel envoi")
    else:
        _libre(d, doute, ch, now)
    return True


def confirmer_sorties(cfg, clips, decisions, memoire, ordres, connus, legendes, now, lus: dict | None = None) -> None:
    """Heure passée depuis 2 h et aucun lien TikTok : `sortie_a_confirmer` dit ce que montrent les sources. Rien n'est jamais
    renvoyé tout seul. « pas sortie » (propriétaire) ne remet la vidéo au planning que si aucune source ne dit le contraire."""
    lus = {} if lus is None else lus
    chaines = {x["buffer_id"]: x for x in cfg.get("chaines", []) if x.get("buffer_id")}
    reg, rel = _source("publications_2424.json")[0], _source("buffer_file.json")[0]
    for ident, d in decisions.items():
        c = clips.get(ident)
        if not c or not isinstance(d, dict) or d.get("envoi_a_verifier"):
            continue
        fiche = d.get("sortie_a_confirmer")
        cas = None
        for canal, info in (d.get("buffer") or {}).items():
            ch = chaines.get(canal)
            q = envois._d(info.get("prevu")) if isinstance(info, dict) else None
            if ch and q and info.get("post") not in (None, "manuel") and q < now - timedelta(hours=2) \
                    and (d.get("sortie_prouvee") or {}).get("chaine") != ch["nom"] \
                    and not preuves.liens(c["code"], ch["nom"], d, reg, rel):
                cas = (canal, info, ch)
                break
        if not cas or d.get("soumise_le") or d.get("opposition") or d.get("statut") != "publie":
            d.pop("sortie_a_confirmer", None)
            continue
        canal, info, ch = cas
        if not fiche or fiche.get("post") != info["post"]:
            fiche = d["sortie_a_confirmer"] = {"le": now.isoformat(timespec="seconds"), "chaine": ch["nom"], "post": info["post"],
                                               "prevu": info["prevu"]}
        p, posts, _, seul = croiser(c, d, ch, memoire, connus, legendes, post=info["post"], lus=lus)
        etat = (seul or {}).get("status")
        fiche["buffer"] = "illisible" if posts is None or seul is None else "absent" if not etat else "envoye" if etat == "sent" \
            else "en_erreur" if etat in envois.MORTS else "programme"
        rep, rep_le = envois.reponse(ordres, c["code"], fiche["le"])
        preuves.annoter(fiche, p, rep, now.isoformat(timespec="seconds"))
        if rep == "presente" and fiche["buffer"] not in ("illisible", "programme"):
            d.pop("sortie_a_confirmer")
            _sortie_prouvee(c, d, ch, memoire, info["prevu"], "proprietaire", now)
        elif preuves.reponse_suffisante(rep, rep_le, p, fiche):
            try:
                memoire.noter(envois.cle(c["code"], ch["nom"]), etat="annulee", motif="pas sortie, dit par le propriétaire")
            except Exception:  # noqa: BLE001 — sans historique à jour, elle ne pourrait pas repartir : on réessaie au prochain passage
                continue
            d.pop("sortie_a_confirmer")
            _libre(d, fiche, ch, now)
            d["buffer"].pop(canal)
            connus.pop(info["post"], None)
            if not d["buffer"]:
                for k in ("buffer", "publie_le", "prevu_le", "echec_publication", "lien_manquant"):
                    d.pop(k, None)
                d.update(statut="approuve", maj=maintenant())
            print(f"• {c['code']} : pas sortie, confirmé par les sources et par le propriétaire ; remise au planning")
        else:
            print(f"⚠ {c['code']} : heure passée sans lien TikTok, confirmation du propriétaire attendue")


def nettoyer(cfg: dict, clips: list[dict], decisions: dict, maintenant_utc: datetime) -> None:
    # 1. Dépôt public : retrait dès que Buffer a publié (ou 12 h après le créneau)
    statuts, tous = {}, {}
    for ch in [c for c in cfg.get("chaines", []) if c.get("actif") and c.get("buffer_id")]:
        try:
            buffer.CLE = ch.get("buffer_cle", "BUFFER_API_KEY_MUSIQUE")
            org = buffer.organisation_de(ch["buffer_id"])
            for p in buffer.posts(org, [ch["buffer_id"]]):
                statuts[p["id"]] = p["status"]
                tous[p["id"]] = p
        except Exception as e:
            print(f"Buffer (statuts) : {e}")
    # 0. Suivi : lien TikTok publié, échecs, doublons, file de soumission 2424 (soumission = action verrouillée)
    try:
        camps = (lire(DATA / "campagnes.json", {}) or {}).get("campagnes", {})
        soumis = (lire(DATA / "publications_2424.json", {}) or {}).get("publications", {})
        r = suivi.verifier(tous, clips, decisions, camps, soumis, maintenant_utc)
        for k, v in r.items():
            if v:
                print(f"Suivi {k} : {', '.join(x if isinstance(x, str) else x['code'] for x in v)}")
    except Exception as e:  # noqa: BLE001 — le suivi n'empêche jamais le nettoyage
        print(f"Suivi : {type(e).__name__}")
    for d in decisions.values():
        if not d.get("cloud_id") or d.get("cloud_supprime"):
            continue
        infos = [i for i in (d.get("buffer") or {}).values() if i.get("post")]
        fini = bool(infos) and all(statuts.get(i["post"]) == "sent" for i in infos)
        vieux = all(datetime.fromisoformat(i["prevu"]) < maintenant_utc - timedelta(hours=12) for i in infos) \
            if infos else datetime.fromisoformat(d["cloud_le"]) < maintenant_utc - timedelta(hours=12)
        if fini or vieux:
            try:
                if cloud.supprimer(d["cloud_id"]):
                    d["cloud_supprime"] = maintenant()
                    print(f"Dépôt public : {d['cloud_id']} retirée")
            except Exception as e:
                print(f"Suppression {d['cloud_id']} : {e}")
    # 2. Masters (Releases « clips-… ») : JAMAIS effacés (31/12, P0 du propriétaire). L'ancien réglage
    # `supprimer_apres_heures` n'est plus lu ; tests/test_conservation.py empêche son retour.


def maintenant_code(code: str) -> None:
    """Publie TOUT DE SUITE une vidéo validée (sur la 1ʳᵉ chaîne active), en remplaçant son créneau prévu.
    « M0022:notif » : envoyée en notification Buffer (le propriétaire ajoute le son TikTok dans l'appli)."""
    code, _, option = code.partition(":")
    code, _, nom_chaine = code.partition("@")  # « M0078@clipsgamebybon1 » : sur cette chaîne-là
    notif = option.strip().lower().startswith("notif")
    cfg = reglages()
    clips_l = lire(CLIPS, [])
    decisions = lire(DECISIONS, {})
    c = next((x for x in clips_l if x.get("code") == code.strip().upper()), None)
    if not c:
        raise SystemExit(f"{code} introuvable")
    if "publications" in suspensions.charger(DATA):
        raise SystemExit("Publications suspendues dans Clipping Studio : rien n'est envoyé")
    d = decisions.setdefault(c["id"], {})
    fiche = artiste(cfg, c["artiste"])
    if nom_chaine:
        ch = next(x for x in cfg.get("chaines", []) if x.get("buffer_id")
                  and x["nom"].lstrip("@").lower() == nom_chaine.strip().lstrip("@").lower())
    else:
        ch = next(x for x in cfg.get("chaines", []) if x.get("actif") and x.get("buffer_id"))
    pb = controles.publiable(c, fiche, dict(d, chaine=ch["nom"]))
    pb += validation.refus_envoi(cfg, c, d, ch["nom"], "publication")     # validation automatique coupée : jamais envoyée
    if d.get("envoi_a_verifier"):
        pb.append("envoi précédent à vérifier dans Buffer")
    if (lire(DATA / "comptes_buffer.json", {}) or {}).get(ch["nom"], {}).get("ok") is False:
        pb.append("connexion Buffer du compte à rétablir")
    if d.get("statut") != "approuve" and d.get("statut") != "publie":
        pb.append("vidéo pas validée dans la salle de projection")
    if pb:
        raise SystemExit(f"{c['code']} bloquée : {' ; '.join(pb)}")
    buffer.CLE = ch.get("buffer_cle", "BUFFER_API_KEY_MUSIQUE")
    for bid, info in (d.get("buffer") or {}).items():  # ancien post PROGRAMMÉ sur cette chaîne : supprimé
        if bid == ch["buffer_id"] and info.get("post") and d.get("statut") != "publie":
            try:
                buffer.supprimer(info["post"])
                releves.Intentions().noter(envois.cle(c["code"], ch["nom"]), etat="annulee", post=info["post"])
            except Exception as e:      # l'ancien post existe peut-être encore : un 2e envoi ferait un doublon
                raise SystemExit(f"{c['code']} pas envoyée : ancien post non retiré ({type(e).__name__})") from e
    heberger(c, d)
    texte = d.get("legende") or c.get("legende", "")
    connus, legendes = envois_connus({x["id"]: x for x in clips_l}, decisions)
    instant = datetime.now(timezone.utc)
    try:                                  # même réservation que l'envoi programmé : jamais deux créations
        pid, _ = envois.envoyer(
            code=c["code"], chaine=ch["nom"], canal=ch["buffer_id"], texte=texte, quand=instant, maintenant=instant,
            memoire=releves.Intentions(), connus=connus, legende_unique=legendes[envois._texte(texte)] <= 1, immediat=True,
            lire_posts=lambda: buffer.posts(buffer.organisation_de(ch["buffer_id"]), [ch["buffer_id"]]),
            creer=lambda: buffer.programmer(ch["buffer_id"], "tiktok", texte, d["cloud_url"], None, notification=notif))
    except envois.AVerifier as e:
        d["envoi_a_verifier"] = {"motif": str(e), "le": maintenant(), "chaine": ch["nom"], "prevu": instant.isoformat()}
        ecrire(DECISIONS, decisions)
        raise SystemExit(f"{c['code']} : résultat inconnu, à vérifier dans Buffer avant tout nouvel essai") from e
    except (envois.Attendre, envois.Refus) as e:
        raise SystemExit(f"{c['code']} pas envoyée : {e}") from e
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    d.setdefault("buffer", {})[ch["buffer_id"]] = {"post": pid, "chaine": ch["nom"], "le": maintenant(), "prevu": now}
    if d.get("statut") == "publie" and d.get("chaine") and d["chaine"] != ch["nom"]:
        d.setdefault("autres_chaines", {})[ch["nom"]] = now
    else:
        d.update(statut="publie", chaine=ch["nom"], prevu_le=now, publie_le=now)
    d["maj"] = maintenant()
    ecrire(DECISIONS, decisions)
    if notif:
        d["mode_publication"] = "notification"
    print(f"✔ {c['code']} envoyée tout de suite sur {ch['nom']} (post Buffer {pid})"
          + (" — en notification : à finir dans l'appli TikTok" if notif else ""))


def annuler_codes(codes: str, raison: str = "", clips_l: list | None = None, decisions: dict | None = None) -> None:
    """Annule des vidéos déjà programmées (« M0047,M0049 ») : post Buffer supprimé, fichier retiré du dépôt
    public, vidéo sortie du planning (statut « rejete », ou « remplace » gardé).
    29/12 : avec `decisions` (passage de publication), modifie ces décisions EN MÉMOIRE sans écrire le fichier —
    avant, le passage réécrivait ensuite sa copie et effaçait l'annulation (post supprimé mais créneau gardé)."""
    cfg = reglages()
    en_memoire = decisions is not None
    clips_l = clips_l if clips_l is not None else lire(CLIPS, [])
    decisions = decisions if en_memoire else lire(DECISIONS, {})
    cles = {ch.get("buffer_id"): ch.get("buffer_cle", "BUFFER_API_KEY_MUSIQUE") for ch in cfg.get("chaines", [])}
    for code in [x.strip().upper() for x in codes.split(",") if x.strip()]:
        c = next((x for x in clips_l if x.get("code") == code), None)
        if not c:
            print(f"✘ {code} introuvable")
            continue
        d = decisions.setdefault(c["id"], {})
        rates = []
        for bid, info in (d.get("buffer") or {}).items():
            if info.get("post"):
                buffer.CLE = cles.get(bid, "BUFFER_API_KEY_MUSIQUE")
                try:
                    buffer.supprimer(info["post"])
                    print(f"✔ {code} : post Buffer supprimé")
                    releves.Intentions().noter(envois.cle(code, info.get("chaine", "")), etat="annulee", post=info["post"])
                except Exception as e:
                    print(f"✘ {code} : post Buffer non supprimé ({e}) → nouvel essai au prochain passage")
                    rates.append({"canal": bid, "post": info["post"], "chaine": info.get("chaine", ""), "prevu_le": d.get("prevu_le"), "depuis": maintenant()})
        if rates:                             # 02/01 : un retrait refusé par Buffer n'est jamais tenu pour fait
            d["buffer_a_retirer"] = rates
        if d.get("cloud_id") and not d.get("cloud_supprime"):
            try:
                if cloud.supprimer(d["cloud_id"]):
                    d["cloud_supprime"] = maintenant()
                    print(f"✔ {code} : retirée du dépôt public")
            except Exception as e:
                print(f"✘ {code} : dépôt public ({e})")
        for k in ("buffer", "prevu_le", "publie_le", "chaine", "son"):
            d.pop(k, None)
        if d.get("statut") != "remplace":
            d.update(statut="rejete", raison=raison or "annulée")
        d["maj"] = maintenant()
        print(f"✔ {code} : sortie du planning")
    if not en_memoire:
        ecrire(DECISIONS, decisions)


def _envoi_impossible(cfg: dict, c: dict, d: dict, compte: str, creneau: datetime, now: datetime) -> list[str]:
    """Ce qui empêcherait `programmer` d'envoyer la vidéo maintenant : vérifié AVANT de retirer l'ancienne de Buffer, sinon le
    créneau resterait vide (ni la nouvelle ni l'ancienne ne pourraient y entrer)."""
    ag = agence.regl(cfg, agence.charger_commandes())
    pb = []
    if agence.vrai(ag.get("pause")):
        pb.append("pause générale")
    if {"publications", "programmation"} & set(ag["suspendus"]):
        pb.append("publications ou programmation suspendues")
    if compte in ag["comptes_en_pause"]:
        pb.append("compte en pause")
    if d.get("campagne") in ag["campagnes_en_pause"] or d.get("campagne") in campagnes_finies():
        pb.append("campagne en pause ou terminée")
    if d.get("opposition") or suspendue(d) or d.get("envoi_a_verifier"):
        pb.append(f"{c.get('code')} est refusée, suspendue ou a un envoi à vérifier")
    if creneau > now + timedelta(hours=cfg.get("fenetre_heures", 6)):
        pb.append("créneau encore trop loin pour que la nouvelle entre dans Buffer")
    return pb


MARGE_RETRAIT = timedelta(minutes=15)       # après le dépôt du fichier : en dessous, on ne touche plus à l'ancienne


def _avant_retrait(cfg: dict, n: dict, dn: dict, ch: dict, creneau: datetime, ancien_post: str, clips_l: list, decisions: dict,
                   memoire, client, now: datetime) -> list[str]:
    """Dernières vérifications, Buffer relu : tout ce qui ferait échouer la nouvelle APRÈS le retrait de l'ancienne."""
    nom, pb = ch["nom"], []
    essai = dict(dn, statut="approuve", chaine=nom, prevu_le=creneau.isoformat(timespec="seconds"))
    ctx = exploitation.contexte(cfg, clips_l, decisions, now)
    if ctx is not None and not exploitation.garde(cfg, n, essai, nom, now, ctx):
        pb.append(f"{n['code']} n'est pas disponible pour ce compte maintenant")
    connus, legendes = envois_connus({c["id"]: c for c in clips_l}, decisions)
    p, posts, intention, _ = croiser(n, dn, ch, memoire, connus, legendes, client=client)
    if p["illisibles"]:
        pb.append("vérification impossible (source illisible : " + ", ".join(p["illisibles"]) + ")")
    if p["fortes"] or p["faibles"]:
        pb.append(f"{n['code']} est peut-être déjà sortie ou programmée ({(p['fortes'] + p['faibles'])[0]['texte']})")
    if intention and (intention.get("etat") not in envois.LIBRES
                      or intention["etat"] == "refusee" and intention.get("essais", 1) >= envois.ESSAIS_MAX):
        pb.append(f"{n['code']} a déjà un envoi sans réponse, ou refusé par Buffer")
    autres = [x for x in posts or [] if x.get("id") != ancien_post]
    texte = dn.get("legende") or n.get("legende", "")
    _, possibles, prise = envois.chercher(autres, code=n["code"], canal=ch["buffer_id"], texte=texte, quand=creneau, connus=connus)
    if possibles or prise:
        pb.append("un autre post Buffer occupe déjà ce créneau")
    en_file = sum(1 for d in decisions.values() for b, i in (d.get("buffer") or {}).items()
                  if b == ch["buffer_id"] and isinstance(i, dict) and i.get("post") != ancien_post and i.get("prevu", "") > now.isoformat())
    if en_file >= cfg.get("buffer_file_max", 10):
        pb.append("file Buffer pleine")
    return pb


def _fichier_pret(c: dict, d: dict) -> str:
    """Le fichier public existe ET répond (déposé au besoin) → "" ; sinon la raison."""
    try:
        if not d.get("cloud_url") or d.get("cloud_supprime") or not cloud.joignable(d["cloud_url"]):
            heberger(c, d)
            if not cloud.joignable(d["cloud_url"]):
                return "fichier déposé mais injoignable"
    except Exception as e:  # noqa: BLE001
        return f"fichier non déposé ({type(e).__name__})"
    return ""


def _relire(post: str, canal: str, quand: datetime, client) -> str:
    """« presente » seulement si Buffer, relu, montre ce post, vivant et à la bonne heure. Trois lectures au plus."""
    etat = "illisible"
    for tour in range(3):
        if tour:
            time.sleep(3 * tour)
        try:
            p = next((x for x in client.posts(client.organisation_de(canal), [canal]) if x.get("id") == post), None)
        except Exception:  # noqa: BLE001
            etat = "file Buffer illisible"
            continue
        if not p:
            etat = "absente de la file relue"
            continue
        if p.get("status") in envois.MORTS:
            return "en erreur dans Buffer"
        t = envois._d(p.get("dueAt") or p.get("sentAt"))
        return "presente" if t is None or abs(t - quand) <= envois.MARGE else "à une autre heure dans Buffer"
    return etat


def _tenter(cfg: dict, c: dict, d: dict, par_id: dict, decisions: dict, ch: dict, creneau: datetime, memoire, client) -> tuple[str, str]:
    """Envoie UNE vidéo au créneau et relit Buffer → ("entree" | "incertaine" | "pas_entree", motif). « pas_entree » exige que
    l'historique prouve qu'aucun post n'a pu être créé."""
    motif = ""
    try:
        programmer(cfg, par_id, decisions, datetime.now(timezone.utc), seulement={c["id"]})
    except Exception as e:  # noqa: BLE001 — quoi qu'il arrive, on regarde ce qui est vrai
        motif = f"erreur pendant l'envoi ({type(e).__name__})"
    buffer.CLE = ch.get("buffer_cle", "BUFFER_API_KEY_MUSIQUE")
    post = ((d.get("buffer") or {}).get(ch["buffer_id"]) or {}).get("post")
    if post:
        vu = _relire(post, ch["buffer_id"], creneau, client)
        return ("entree", "") if vu == "presente" else ("incertaine", f"acceptée par Buffer mais {vu}")
    if d.get("envoi_a_verifier"):
        return "incertaine", d["envoi_a_verifier"].get("motif") or "résultat inconnu"
    try:
        i = memoire.lire(envois.cle(c["code"], ch["nom"]))
        certain = i is None or i.get("etat") in envois.LIBRES
    except Exception:  # noqa: BLE001
        certain = False
    if certain:
        return "pas_entree", motif or (i or {}).get("motif") or "refusée par Buffer ou par un contrôle"
    motif = motif or "historique des envois illisible ou envoi sans réponse"
    d["envoi_a_verifier"] = {"motif": motif, "le": maintenant(), "chaine": ch["nom"], "prevu": creneau.isoformat()}
    return "incertaine", motif


def remplacer_code(nouvelle: str, ancienne: str, client=None) -> dict:
    """La vidéo `nouvelle`, prête et conforme, prend le créneau de `ancienne`, qui reste validée et reçoit le prochain
    créneau libre. Rien n'est retiré de Buffer avant que la nouvelle ait passé TOUS les contrôles et que son fichier soit en
    ligne. Ensuite chaque issue est relue dans Buffer et écrite dans data/remplacements.json (musique/remplacements.py) :
    refusée pour de bon → l'ancienne reprend sa place ; résultat inconnu → rien n'est remis (deux posts possibles).
    Créneau vide ou incertain : `NonAbouti`, le passage échoue et le propriétaire est prévenu."""
    ligne = {"le": maintenant(), "nouvelle": nouvelle, "ancienne": ancienne, "compte": "", "creneau": None, "etat": "refusee", "motif": "",
             "verifie": False}

    def conclure(etat, motif="", **plus):
        ligne.update(etat=etat, motif=motif[:300], fini_le=maintenant(), **plus)
        ecrire(DATA / remplacements.FICHIER, remplacements.ajouter(lire(DATA / remplacements.FICHIER, {}), ligne))
        return ligne

    def refuser(texte):
        conclure("refusee", texte)
        raise SystemExit(texte)
    client = client or buffer
    cfg = agence.comptes_utilisables(validation.appliquer_reserve(reglages()))
    clips_l, decisions, now = lire(CLIPS, []), lire(DECISIONS, {}), datetime.now(timezone.utc)
    par_code = {c.get("code"): c for c in clips_l}
    n, a = par_code.get(nouvelle), par_code.get(ancienne)
    if not n or not a:
        raise SystemExit("vidéo introuvable")
    v = exploitation.vue(cfg, clips_l, decisions, now)
    validation.passer(cfg, clips_l, decisions, v["camps"], v["tableau"], maintenant())
    dn, da = decisions.setdefault(n["id"], {}), decisions.get(a["id"]) or {}
    nom = da.get("chaine")
    ch = next((x for x in cfg.get("chaines", []) if x["nom"] == nom and x.get("actif") and x.get("buffer_id")), None)
    info = (da.get("buffer") or {}).get((ch or {}).get("buffer_id")) or {}
    creneau = datetime.fromisoformat(da["prevu_le"]) if da.get("prevu_le") else None
    ligne.update(compte=nom or "", creneau=da.get("prevu_le"))
    memoire, pb = releves.Intentions(), []
    if not ch or not info.get("post") or not creneau or creneau < now + timedelta(minutes=20):
        pb.append(f"{ancienne} n'est pas programmée dans Buffer, ou sort dans moins de 20 minutes")
    else:
        if dn.get("statut") != "approuve" or dn.get("buffer"):
            pb.append(f"{nouvelle} n'est pas validée, ou est déjà programmée")
        pb += validation.refus_envoi(cfg, n, dn, nom, "publication", v["camps"].get(dn.get("campagne"))) or []
        pb += controles.publiable(n, artiste(cfg, n["artiste"]), dict(dn, chaine=nom))
        if str(dn.get("chaine_prevue") or n.get("compte_cible") or nom) != nom:
            pb.append(f"{nouvelle} est faite pour un autre compte")
        fiches = registre.construire(clips_l, decisions, registre.empreintes_sources(
            lire(DATA / "medias.json", {}), lire(DATA / "empreintes_sources.json", {})))
        if registre.du_jour({**fiches[nouvelle], "compte": nom}, registre.jour(creneau), fiches):
            pb.append(f"{nouvelle} est trop proche d'une vidéo du même jour")
        pb += _envoi_impossible(cfg, n, dn, nom, creneau, now)
        if not pb:                            # Buffer n'est interrogé que si tout le reste est bon
            pb += _avant_retrait(cfg, n, dn, ch, creneau, info["post"], clips_l, decisions, memoire, client, now)
    if pb:
        refuser("remplacement refusé, rien n'a été touché : " + " ; ".join(pb))
    souci = _fichier_pret(n, dn)
    ecrire(DECISIONS, decisions)              # le fichier déposé est noté : il sera nettoyé même si la suite s'arrête
    if not souci and creneau < datetime.now(timezone.utc) + MARGE_RETRAIT:
        souci = "créneau devenu trop proche pendant le dépôt du fichier"
    if souci:
        refuser(f"remplacement refusé, rien n'a été touché : {nouvelle}, {souci}")
    buffer.CLE = ch.get("buffer_cle", "BUFFER_API_KEY_MUSIQUE")
    r = retraits.retirer(info["post"], ch["buffer_id"], client)
    if r["etat"] == "deja_sortie" or r["etat"] == "echec" and r.get("present"):
        refuser(f"{ancienne} : retrait non prouvé ({r['etat']}), rien n'a été remplacé")
    if r["etat"] != "confirme":               # suppressions demandées, puis file illisible : l'ancienne est là… ou pas
        raise remplacements.NonAbouti(conclure("incertaine", f"retrait demandé mais file Buffer illisible ({r['motif']})",
                                               video_incertaine=ancienne))
    print(f"✔ {ancienne} : retirée de Buffer, vérifié")
    try:
        res = _apres_retrait(cfg, n, dn, a, da, ch, creneau, clips_l, decisions, info["post"], memoire, client)
    except Exception as e:  # noqa: BLE001 — jamais un créneau perdu en silence
        res = ("incertaine", f"erreur inattendue ({type(e).__name__})", {"video_incertaine": nouvelle})
        if not dn.get("buffer"):
            dn.setdefault("envoi_a_verifier", {"motif": res[1], "le": maintenant(), "chaine": nom, "prevu": creneau.isoformat()})
    ecrire(DECISIONS, decisions)
    conclure(res[0], res[1], **res[2])
    print(f"{'✔' if not ligne['alerte'] else '🔴'} {remplacements.phrase(ligne)}")
    if ligne["alerte"]:
        raise remplacements.NonAbouti(ligne)
    return ligne


def _apres_retrait(cfg, n, dn, a, da, ch, creneau, clips_l, decisions, ancien_post, memoire, client) -> tuple[str, str, dict]:
    """Le créneau est libre : la nouvelle y entre, ou l'ancienne y revient, ou on dit exactement ce qui manque."""
    nom, par_id, avant = ch["nom"], {c["id"]: c for c in clips_l}, copy.deepcopy(dn)

    def noter_retrait():
        """Le retrait prouvé est noté dans l'historique des envois, sinon l'ancienne y resterait « déjà envoyée »."""
        try:
            memoire.noter(envois.cle(a["code"], nom), etat="annulee", post=ancien_post)
            return True
        except Exception:  # noqa: BLE001
            return False

    def placer(c, d):
        d.update(statut="approuve", chaine=nom, son=f"{c['artiste']}/{c.get('titre_son', '')}", maj=maintenant(),
                 prevu_le=creneau.isoformat(timespec="seconds"), legende=d.get("legende") or c.get("legende", ""))
    note = noter_retrait()
    da["buffer"].pop(ch["buffer_id"])
    for k in ("prevu_le", "publie_le", "chaine", "buffer"):
        if k != "buffer" or not da["buffer"]:
            da.pop(k, None)
    da["statut"] = "approuve"
    placer(n, dn)
    ecrire(DECISIONS, decisions)              # le retrait est enregistré même si la suite échoue
    etat, motif = _tenter(cfg, n, dn, par_id, decisions, ch, creneau, memoire, client)
    if etat == "incertaine":
        return "incertaine", motif, {"video_incertaine": n["code"]}        # l'ancienne n'est PAS remise : deux posts possibles
    if etat == "entree":
        if not note:
            noter_retrait()
        try:
            planifier(cfg, clips_l, decisions, datetime.now(timezone.utc))
        except Exception as e:  # noqa: BLE001 — l'ancienne sera replacée au prochain passage
            print(f"{a['code']} pas encore replacée : {type(e).__name__}")
        return "remplacee", "", {"verifie": True}
    print(f"✘ {n['code']} n'est pas entrée dans Buffer : {a['code']} reprend son créneau")
    garde = {k: v for k, v in dn.items() if k.startswith("cloud_")}
    dn.clear()
    dn.update({k: v for k, v in avant.items() if not k.startswith("cloud_")}, **garde)
    cause = f"{n['code']} refusée : {motif}"
    placer(a, da)
    ecrire(DECISIONS, decisions)
    if not note and not noter_retrait():
        return "creneau_vide", f"{cause} ; historique des envois injoignable, {a['code']} non remise", {}
    if souci := _fichier_pret(a, da):
        return "creneau_vide", f"{cause} ; {a['code']} : {souci}", {}
    if creneau < datetime.now(timezone.utc) + timedelta(minutes=10):
        return "creneau_vide", f"{cause} ; trop tard pour remettre {a['code']}", {}
    etat, motif = _tenter(cfg, a, da, par_id, decisions, ch, creneau, memoire, client)
    if etat == "entree":
        return "restauree", cause, {"verifie": True}
    if etat == "incertaine":
        return "incertaine", f"{cause} ; {a['code']} : {motif}", {"video_incertaine": a["code"]}
    return "creneau_vide", f"{cause} ; {a['code']} : {motif}", {}


def reorganiser(cfg: dict, clips_l: list[dict], decisions: dict, now: datetime, echanger=None) -> tuple[list[dict], bool]:
    """02/01 : une campagne nouvelle (ou rendue prioritaire) prend un créneau d'une campagne moins prioritaire, qui reçoit le
    prochain créneau libre. « proposer » : noté, rien n'est modifié ; « auto » : fait. Un post déjà dans Buffer n'est échangé que par
    `remplacer_code` (contrôles complets, retrait PROUVÉ) : un seul par passage. Rend (déplacements, fichiers réécrits)."""
    r = strategie_prod.regles(cfg)
    mode = r["reorganisation"]
    if not r["actif"] or mode not in ("proposer", "auto") or not chef.actif(cfg):
        return [], False
    ag = agence.regl(cfg, agence.charger_commandes())
    if agence.vrai(ag.get("pause")) or {"programmation", "publications"} & set(ag["suspendus"]):
        return [], False
    v = exploitation.vue(cfg, clips_l, decisions, now)
    tz, par_code = chef.PARIS, {c["code"]: c for c in clips_l if c.get("code")}
    dec = lambda code: decisions.get((par_code.get(code) or {}).get("id")) or {}  # noqa: E731
    comptes_ok = {n for n, k in v["tableau"]["comptes"].items() if k["ok"] is True and not k["pause"]}
    occupes, candidates = [], []
    for code, x in v["tableau"]["videos"].items():
        d, compte = dec(code), x["compte"]
        if compte not in comptes_ok or code not in v["registre"]:
            continue
        q = datetime.fromisoformat(d["prevu_le"]).astimezone(tz) if d.get("prevu_le") else None
        if x["etat"] in ("buffer", "planifie") and q:
            occupes.append({"compte": compte, "quand": q, "code": code, "campagne": d.get("campagne"), "etat": x["etat"],
                            "deplacee": d.get("deplacee", 0), "verrou": bool(d.get("reporte_le") or d.get("remplace"))})
        if x["etat"] in ("pret", "planifie") and not x.get("double") and d.get("campagne") and not d.get("reporte_le"):
            if not validation.refus_envoi(cfg, par_code[code], d, compte, "programmation", v["camps"].get(d["campagne"])) \
                    and not controles.publiable(par_code[code], artiste(cfg, par_code[code]["artiste"]), dict(d, chaine=compte)):
                candidates.append({"code": code, "compte": compte, "campagne": d["campagne"], "quand": q})
    pris = {(x["compte"], x["quand"]) for x in occupes}
    for d in decisions.values():              # envoi au résultat inconnu : son créneau est peut-être pris
        x = d.get("envoi_a_verifier")
        if isinstance(x, dict) and (t := envois._d(x.get("prevu"))):
            pris.add((x.get("chaine"), t.astimezone(tz)))
    dates = {x["code"]: registre.jour(x["quand"]) for x in occupes}

    def compatible(code, compte, quand):
        fin = str((v["camps"].get(dec(code).get("campagne")) or {}).get("date_fin") or "")[:10]
        return not (fin and quand.date().isoformat() > fin) and \
            not registre.du_jour({**v["registre"][code], "compte": compte}, registre.jour(quand), v["registre"], dates)

    def libre_apres(compte, quand, recus):
        return next((t for t in exploitation.creneaux(v["tableau"]["comptes"][compte], now, 24 * 7)
                     if t > quand and (compte, t) not in pris and t not in recus), None)
    faits, buffer_fait, memoire = [], False, lire(DATA / "deplacements.json", {}) or {}
    histo = memoire.setdefault("historique", [])
    for x in strategie_prod.deplacements(cfg, occupes, candidates, v["camps"], now, compatible, libre_apres):
        ligne = {"le": maintenant(), "compte": x["compte"], "nouvelle": x["nouvelle"], "ancienne": x["ancienne"],
                 "ancien_horaire": x["quand"].astimezone(timezone.utc).isoformat(timespec="seconds"),
                 "nouvel_horaire": x["nouvel_horaire"].astimezone(timezone.utc).isoformat(timespec="seconds"),
                 "motif": x["motif"], "etat": "propose", "detail": ""}
        if mode == "auto" and x["etat"] == "buffer":
            if buffer_fait:
                continue                      # un seul échange dans Buffer par passage : le suivant attendra
            buffer_fait = True
            ecrire(DECISIONS, decisions)      # remplacer_code relit les fichiers : il doit voir l'état courant
            try:
                (echanger or remplacer_code)(x["nouvelle"], x["ancienne"])
                ligne["etat"] = "fait"
            except remplacements.NonAbouti as e:      # créneau vide ou incertain : jamais dit « fait » ni « rien touché »
                ligne.update(etat="refuse", remplacement=e.ligne["etat"], detail=str(e)[:200])
            except SystemExit as e:           # refusé : rien n'a été touché
                ligne.update(etat="refuse", detail=str(e)[:200])
            frais = lire(DECISIONS, {})
            decisions.clear()
            decisions.update(frais)
            if ligne["etat"] == "fait" and not dec(x["nouvelle"]).get("buffer"):
                ligne.update(etat="refuse", detail="la nouvelle n'est pas entrée dans Buffer : l'ancienne a repris sa place")
            if ligne["etat"] == "fait" and dec(x["ancienne"]).get("prevu_le"):
                ligne["nouvel_horaire"] = dec(x["ancienne"])["prevu_le"]
        elif mode == "auto":                  # rien dans Buffer pour l'ancienne : simple échange du planning
            dn, da = dec(x["nouvelle"]), dec(x["ancienne"])
            son = lambda c: f"{c['artiste']}/{c.get('titre_son', '')}"  # noqa: E731
            dn.update(chaine=x["compte"], son=son(par_code[x["nouvelle"]]), prevu_le=ligne["ancien_horaire"], maj=maintenant(),
                      legende=dn.get("legende") or par_code[x["nouvelle"]].get("legende", ""))
            da.update(prevu_le=ligne["nouvel_horaire"], maj=maintenant())
            ligne["etat"] = "fait"
        if ligne["etat"] == "fait":
            da = dec(x["ancienne"])
            da["deplacee"] = int(da.get("deplacee") or 0) + 1
        faits.append(ligne)
        print(f"{'✔' if ligne['etat'] == 'fait' else '•'} déplacement {ligne['etat']} : {x['nouvelle']} prend le créneau de {x['ancienne']}")
    # une proposition identique n'est pas répétée à chaque passage
    vues = {(h["nouvelle"], h["ancienne"], h["ancien_horaire"], h["etat"]) for h in histo}
    nouvelles = [h for h in faits if (h["nouvelle"], h["ancienne"], h["ancien_horaire"], h["etat"]) not in vues]
    if nouvelles:
        memoire["historique"] = (histo + nouvelles)[-500:]
        ecrire(DATA / "deplacements.json", memoire)
    return faits, buffer_fait


def reprendre_retraits(decisions: dict, chaines: list[dict], supprimer=None, lire_post=None) -> list[str]:
    """Retraits Buffer refusés ou en erreur (`buffer_a_retirer`) : réessayés à chaque passage, jusqu'à preuve.
    Le post est relu d'abord : déjà parti → signalé (jamais dit « retiré ») ; encore en file → supprimé. Une erreur
    garde la ligne pour le passage suivant. Rend les identifiants des vidéos dont le retrait est confirmé."""
    supprimer, lire_post = supprimer or buffer.supprimer, lire_post or buffer.post
    cles = {ch.get("buffer_id"): ch.get("buffer_cle", "BUFFER_API_KEY_MUSIQUE") for ch in chaines}
    faits = []
    for ident, d in decisions.items():
        if not isinstance(d, dict) or not d.get("buffer_a_retirer"):
            continue
        restent = []
        for x in d["buffer_a_retirer"]:
            buffer.CLE = cles.get(x.get("canal"), "BUFFER_API_KEY_MUSIQUE")
            try:
                if (lire_post(x["post"]) or {}).get("status") == "sent":
                    d["sortie_malgre_retrait"] = {"post": x["post"], "chaine": x.get("chaine"), "le": maintenant()}
                    print(f"✘ {ident} : déjà sortie avant le retrait → à supprimer dans TikTok")
                    continue
                supprimer(x["post"])
                print(f"✔ {ident} : post Buffer supprimé (nouvel essai)")
            except Exception as e:  # noqa: BLE001
                print(f"✘ {ident} : retrait Buffer toujours impossible ({type(e).__name__})")
                restent.append(x)
        if restent:
            d["buffer_a_retirer"] = restent
        else:
            d.pop("buffer_a_retirer")
            if not d.get("sortie_malgre_retrait"):
                faits.append(ident)
    return faits


def annuler_fins_de_campagne(cfg: dict, clips_l: list[dict], decisions: dict, campagnes: dict,
                             maintenant_utc: datetime, supprimer=None, lectures: dict | None = None) -> list[str]:
    """Autorisation du propriétaire (25/12) : posts Buffer FUTURS d'une campagne formellement terminée / épuisée
    annulés automatiquement. Jamais un post déjà parti (créneau passé ou vidéo publiée) ; en cas de doute :
    rien, simple signalement dans la notification. Retourne les codes annulés."""
    if not cfg.get("annulation_auto_campagnes_finies"):
        return []
    supprimer = supprimer or buffer.supprimer
    cles = {ch.get("buffer_id"): ch.get("buffer_cle", "BUFFER_API_KEY_MUSIQUE") for ch in cfg.get("chaines", [])}
    faits = []
    marge = (maintenant_utc + timedelta(minutes=15)).isoformat()
    for x in agence.buffer_fin_campagne(clips_l, decisions, campagnes, maintenant_utc, lectures):
        if not x["certain"]:
            continue
        d = decisions[x["id"]]
        ok = True
        for bid, info in x["posts"]:
            if (info.get("prevu") or "") <= marge:       # trop près du créneau : peut-être déjà en cours d'envoi
                ok = False
                continue
            buffer.CLE = cles.get(bid, "BUFFER_API_KEY_MUSIQUE")
            try:
                supprimer(info["post"])
                d["buffer"].pop(bid, None)
                releves.Intentions().noter(envois.cle(x["code"], info.get("chaine", "")), etat="annulee", post=info["post"])
            except Exception as e:  # noqa: BLE001
                ok = False
                print(f"✘ {x['code']} : annulation Buffer impossible ({type(e).__name__})")
        if ok:
            d.update(statut="rejete", raison=f"publication annulée automatiquement : {x['motif']}",
                     annule_auto=maintenant(), annule_motif=x["motif"], annule_creneau=x["creneau"],
                     annule_chaine=d.get("chaine"), maj=maintenant())
            for k in ("prevu_le", "chaine"):
                d.pop(k, None)
            faits.append(x["code"])
    if faits:
        print(f"✔ {len(faits)} publication(s) future(s) annulée(s) : campagne terminée")
    return faits


def verifier_comptes(cfg: dict, maintenant_utc: datetime, client=None) -> dict:
    """Connexion réelle de chaque compte à Buffer, notée dans data/comptes_buffer.json : clé acceptée ET bonne chaîne
    TikTok ET chaîne connectée (musique/comptes.py). Sinon le compte sort de la capacité, du planning et des envois."""
    avant = lire(DATA / "comptes_buffer.json", {}) or {}
    etat = comptes.verifier(cfg, avant, maintenant_utc, client or buffer)
    for n, v in etat.items():
        if v.get("ok") is False:
            print(f"✘ {n} : {v.get('erreur')} → hors capacité et hors planning")
    ecrire(DATA / "comptes_buffer.json", etat)
    try:                       # comptes en préparation (inactifs, avec leur clé) : relevé PRIVÉ, rien dans ce journal public
        prep = comptes.decouvrir(cfg, maintenant_utc, client or buffer)
        if prep or (DATA / "comptes_a_connecter.json").exists():
            ecrire(DATA / "comptes_a_connecter.json", prep)
            print(f"Comptes en préparation contrôlés : {len(prep)} (détail dans les données privées)")
    except Exception as e:  # noqa: BLE001 — jamais un blocage pour les comptes en place
        print(f"comptes en préparation non contrôlés : {type(e).__name__}")
    return {"nouvelles_pannes": [n for n, v in etat.items() if v.get("ok") is False and (
                (avant.get(n) or {}).get("ok") is not False or (avant.get(n) or {}).get("etat", v.get("etat")) != v.get("etat"))],
            "reparés": [n for n, v in etat.items() if v.get("ok") is True and (avant.get(n) or {}).get("ok") is False]}


def main(planning_seul: bool = False) -> None:
    cfg = validation.appliquer_reserve(reglages())
    try:
        verifier_comptes(cfg, datetime.now(timezone.utc))
    except Exception as e:  # noqa: BLE001 — le contrôle ne bloque jamais la publication des autres comptes
        print(f"contrôle des comptes Buffer impossible : {e}")
    cfg = agence.comptes_utilisables(cfg)
    clips_l = lire(CLIPS, [])
    decisions = lire(DECISIONS, {})
    maintenant_utc = datetime.now(timezone.utc)
    # ordres du centre de contrôle (refus, approbation, annulation d'un post pas encore publié)
    etat = lire(DATA / "agence.json", {"version": 1})
    deja = set(etat.get("commandes_appliquees", []))
    for code in retraits.appliquer(clips_l, decisions, lire(DATA / retraits.FICHIER, {}) or {}):
        print(f"✔ {code} : retrait immédiat de Buffer déjà prouvé, sortie du planning")
    for code in agence.appliquer_commandes(agence.charger_commandes(), clips_l, decisions, deja):
        try:
            annuler_codes(code, "annulée depuis le centre de contrôle", clips_l, decisions)
        except Exception as e:  # noqa: BLE001 — une annulation ratée est signalée, les autres continuent
            print(f"✘ annulation {code} : {e}")
    reprendre_retraits(decisions, reglages().get("chaines", []))
    etat["commandes_appliquees"] = sorted(deja)[-2000:]
    ag = agence.regl(cfg, agence.charger_commandes())      # pauses et arrêts demandés dans l'application : pour TOUT le passage
    cfg = agence.avec_arrets(cfg, ag)
    etat["arrets"] = agence.arrets_vus(ag, maintenant_utc.isoformat(timespec="seconds"), "publication")
    campagnes = (lire(DATA / "campagnes.json", {}) or {}).get("campagnes") or {}
    agence.noter_lectures(etat, campagnes)
    ecrire(DATA / "agence.json", etat)
    try:
        if "publications" not in suspensions.charger(DATA):     # arrêt d'urgence : aucune annulation silencieuse non plus
            annuler_fins_de_campagne(cfg, clips_l, decisions, campagnes, maintenant_utc,
                                     lectures=etat.get("lectures_budget"))
    except Exception as e:  # noqa: BLE001
        print(f"annulation des campagnes terminées impossible : {type(e).__name__}")
    try:      # 01/01 : validation automatique des vidéos conformes (coupée par défaut), avant le planning
        if validation.observe(cfg) and "programmation" not in suspensions.charger(DATA):
            v = exploitation.vue(cfg, clips_l, decisions, maintenant_utc)
            r = validation.passer(cfg, clips_l, decisions, v["camps"], v["tableau"], maintenant())
            print(f"Validation automatique : {len(r['validees'])} validée(s), {len(r['interventions'])} à voir, "
                  f"{len(r['corrections'])} correction(s) demandée(s)")
    except Exception as e:  # noqa: BLE001 — jamais un blocage : sans validation, les vidéos attendent simplement
        print(f"validation automatique non faite : {type(e).__name__}")
    n = planifier(cfg, clips_l, decisions, maintenant_utc)
    print(f"Planning : {n} nouvelle(s) vidéo(s) planifiée(s)")
    if not planning_seul and cfg.get("publication_auto"):
        try:      # 02/01 : campagnes nouvelles d'abord (coupé par défaut) ; un échec ne bloque jamais la publication
            reorganiser(cfg, clips_l, decisions, maintenant_utc)
        except Exception as e:  # noqa: BLE001
            print(f"réorganisation du planning non faite : {type(e).__name__}")
    if not planning_seul:
        if not cfg.get("publication_auto"):
            print("Publication automatique désactivée (publication_auto = false) : planning seulement")
        else:
            t = programmer(cfg, {c["id"]: c for c in clips_l}, decisions, maintenant_utc)
            print(f"Programmation : {t} post(s) Buffer")
            nettoyer(cfg, clips_l, decisions, maintenant_utc)
    ecrire(DECISIONS, decisions)
    ecrire(CLIPS, clips_l)


if __name__ == "__main__" and sys.argv[1:2] == ["comptes"]:
    # contrôle horaire (workflow comptes-buffer.yml) : un compte qui VIENT de tomber en panne fait échouer le
    # passage → GitHub envoie aussitôt un e-mail d'alerte au propriétaire (une seule fois par panne)
    if "--si-ancien" in sys.argv:      # reprise sans Claude : GitHub saute souvent le contrôle horaire (31/12)
        limite = float(sys.argv[sys.argv.index("--si-ancien") + 1])
        ages = [exploitation.instant(v.get("le")) for v in (lire(DATA / "comptes_buffer.json", {}) or {}).values()]
        if ages and all(ages) and datetime.now(timezone.utc) - min(ages) < timedelta(minutes=limite):
            print("Comptes Buffer : contrôle déjà récent")
            sys.exit(0)
    r = verifier_comptes(reglages(), datetime.now(timezone.utc))
    try:                       # file réelle de Buffer → dépôt PRIVÉ ; le journal public ne montre que des nombres
        f_ = exploitation.relire_file(reglages(), lire(CLIPS, []), lire(DECISIONS, {}), datetime.now(timezone.utc), buffer)
        ecrire(DATA / "buffer_file.json", f_)
        print("File Buffer relue :", ", ".join(f"{n} {v['etat']}" for n, v in f_["comptes"].items()), f"— {len(f_['ecarts'])} écart(s)")
    except Exception as e:  # noqa: BLE001 — la file est une information en plus, jamais un blocage
        print(f"file Buffer non relue : {type(e).__name__}")
    for n in r["reparés"]:
        print(f"✔ {n} : connexion Buffer rétablie")
    if r["nouvelles_pannes"]:
        etats = lire(DATA / "comptes_buffer.json", {})
        print("🔴 ALERTE : " + " ; ".join(f"{n} : {etats[n].get('erreur')}" for n in r["nouvelles_pannes"])
              + " → clé Buffer à corriger ; ce compte est retiré du planning en attendant")
        sys.exit(2)
    print("Comptes Buffer : contrôle fait")
    sys.exit(0)
def rafraichir_etat() -> None:
    """Après chaque commande qui change une décision (planning, envoi, annulation, remplacement) : l'application voit l'état à jour.
    Jamais un blocage : une panne ici n'annule ni ne masque le résultat de la publication."""
    try:
        now = datetime.now(timezone.utc)
        cfg = agence.comptes_utilisables(validation.appliquer_reserve(reglages()))
        cfg = agence.avec_arrets(cfg, agence.regl(cfg, agence.charger_commandes()))
        ok = exploitation.rafraichir(cfg, lire(CLIPS, []), lire(DECISIONS, {}), now)
        print("État des vidéos mis à jour pour l'application" if ok else "État des vidéos gardé tel quel (inventaire incomplet)")
    except Exception as e:  # noqa: BLE001
        print(f"état des vidéos non mis à jour : {type(e).__name__}")


def commande(args: list[str]) -> None:
    try:
        if args[:1] == ["maintenant"]:
            maintenant_code(args[1])
        elif args[:1] == ["remplacer"]:
            remplacer_code(args[1].strip().upper(), args[2].strip().upper())
        elif args[:1] == ["annuler"]:
            annuler_codes(args[1], " ".join(args[2:]))
        else:
            main(planning_seul=args[:1] == ["planning"])
    finally:      # même après un échec : ce qui a déjà changé (ancien post retiré…) doit se voir
        rafraichir_etat()


if __name__ == "__main__":
    if sys.argv[1:2] == ["alerte"]:         # après la sauvegarde : le passage échoue → GitHub prévient par e-mail
        for x_ in (l_ := remplacements.du_passage(lire(DATA / remplacements.FICHIER, {}), os.environ.get("GITHUB_RUN_ID", ""))):
            print(f"::error::{remplacements.phrase(x_)}")
        sys.exit(1 if l_ else 0)
    commande(sys.argv[1:])
