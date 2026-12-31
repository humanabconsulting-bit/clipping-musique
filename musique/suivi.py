"""Suivi après publication (23/12) : à chaque passage de la publication, d'après la liste des posts Buffer.
- post publié (« sent ») → lien TikTok récupéré (externalLink), vérifié (forme d'un lien de vidéo TikTok) et noté ;
- post en erreur → échec noté avec la raison de Buffer (la vidéo reste approuvée : reprogrammable) ;
- publié sans lien depuis plus de 2 h → signalé « lien non récupéré » ;
- doublon : le même lien pour deux codes, ou le même code publié deux fois sur le même compte → signalé ;
- lien d'une vidéo liée à une campagne 2424 rejointe, pas encore soumis → mis dans la file « à soumettre ».
  La soumission elle-même reste l'action verrouillée outils/2424/actions/soumettre-video.js (simulation par défaut).
Fonctions pures : aucun appel réseau ici."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from . import publications

RE_TIKTOK = re.compile(r"^https://(www\.)?tiktok\.com/@[\w.\-]+/video/\d+")
ACTIVES = {"REJOINTE", "CONTENUS_DISPONIBLES", "MONTAGE_EN_COURS", "EN_ATTENTE_VALIDATION", "APPROUVEE",
           "PROGRAMMEE", "PUBLIEE", "SOUMISE", "SUIVIE"}


def verifier(posts: dict, clips: list[dict], decisions: dict, campagnes: dict, deja_soumis: dict,
             maintenant_utc: datetime) -> dict:
    """posts : {id du post Buffer: {status, externalLink, sentAt, error, channelId}}. Met à jour `decisions`.
    Retourne {publiees, echecs, sans_lien, doublons, a_soumettre}."""
    res = {"publiees": [], "echecs": [], "sans_lien": [], "doublons": [], "a_soumettre": []}
    par_lien = {}
    # 31/12 : comparaison par numéro de vidéo TikTok (avec ou sans « www », paramètres…) : fini les fausses alertes
    numero = lambda x: (re.search(r"/video/(\d+)", str(x or "")) or [None, str(x or "")])[1]  # noqa: E731
    connus = {numero(x) for k, v in (deja_soumis or {}).items() for x in (k, (v or {}).get("lien") if isinstance(v, dict) else "") if x}
    for c in clips:
        d = decisions.get(c["id"], {})
        envoyes = {}
        for bid, info in (d.get("buffer") or {}).items():
            p = posts.get(info.get("post") or "")
            if not p:
                continue
            if p.get("status") == "error":
                d["echec_publication"] = ((p.get("error") or {}).get("message") or "erreur Buffer")[:200]
                res["echecs"].append(c["code"])
                continue
            if p.get("status") != "sent":
                continue
            envoyes.setdefault(bid, []).append(info["post"])
            lien = (p.get("externalLink") or "").split("?")[0].split("#")[0]   # sans les paramètres de suivi (utm…)
            if RE_TIKTOK.match(lien):
                # 31/12 : une fiche par compte ; le lien d'un compte n'écrase plus jamais celui de l'autre
                if publications.noter(d, info.get("chaine"), lien, info["post"], p.get("sentAt"),
                                      maintenant_utc.isoformat(timespec="seconds")) in ("principal", "fiche"):
                    res["publiees"].append(c["code"])
                d.pop("echec_publication", None)
                par_lien.setdefault(lien, set()).add(c["code"])
            elif p.get("sentAt") and datetime.fromisoformat(p["sentAt"].replace("Z", "+00:00")) \
                    < maintenant_utc - timedelta(hours=2):
                d["lien_manquant"] = True
                res["sans_lien"].append(c["code"])
        if any(len(v) > 1 for v in envoyes.values()):
            d["doublon"] = "publiée deux fois sur le même compte"
            res["doublons"].append(c["code"])
        camp = campagnes.get(d.get("campagne") or "", {})
        lien = d.get("lien_tiktok", "").split("?")[0]
        if lien and d.get("lien_tiktok") != lien:
            d["lien_tiktok"] = lien                    # anciens liens notés avec ?utm_… : nettoyés
        if lien and camp.get("statut") in ACTIVES and numero(lien) not in connus and not d.get("doublon") \
                and d.get("soumission_2424") in (None, "A_SOUMETTRE") and not d.get("soumise_le"):
            d.setdefault("soumission_2424", "A_SOUMETTRE")
            res["a_soumettre"].append({"code": c["code"], "campagne": d["campagne"], "lien": lien})
    for lien, codes in par_lien.items():
        if len(codes) > 1:
            for c in clips:
                if c["code"] in codes:
                    decisions[c["id"]]["doublon"] = f"même lien que {', '.join(sorted(codes - {c['code']}))}"
            res["doublons"] += sorted(codes)
            res["a_soumettre"] = [x for x in res["a_soumettre"] if x["lien"] != lien]
    return res
