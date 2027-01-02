"""Règles communes des soumissions 2424 (chantier 2) : veto, rattrapage, reprise progressive, urgence, rapprochement.

Fonctions pures, aucun envoi. La commande `controler-liens` lit seulement l'oEmbed public de TikTok (sans session).
  rapprocher()  compare publications TikTok, décisions, registre 2424 et gains ; corrige SEULEMENT ce qui est certain et
                réversible (code ou compte manquant au registre, décision en retard sur une réception prouvée), sans jamais
                toucher à un refus, un report ou une opposition du propriétaire. Le reste est listé, jamais deviné.
  python -m musique.suivi2424 [bilan | controler-liens] [--ecrire]
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

ACTIVES = {"REJOINTE", "CONTENUS_DISPONIBLES", "MONTAGE_EN_COURS", "EN_ATTENTE_VALIDATION", "APPROUVEE",
           "PROGRAMMEE", "PUBLIEE", "SOUMISE", "SUIVIE"}
REPRISES_H = (0, 0, 12, 22)      # attente après 0, 1, 2, 3 échecs AVANT le clic (jamais après un clic)


def numero(url) -> str | None:
    """Numéro de la vidéo TikTok : seule identité fiable (le même lien existe avec et sans « www »)."""
    m = re.match(r"https://(?:www\.|m\.)?tiktok\.com/@[\w.\-]+/video/(\d+)", str(url or ""), re.I)
    return m[1] if m else None


def compte_du_lien(url) -> str:
    m = re.match(r"https://(?:www\.|m\.)?tiktok\.com/(@[\w.\-]+)/", str(url or ""), re.I)
    return m[1].lower() if m else ""


def instant(s) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def veto(commandes: list[dict], code: str, maintenant: datetime) -> str | None:
    """« refus » ou « report » si la DERNIÈRE décision du propriétaire sur cette vidéo interdit l'envoi automatique.
    Un report sans date reste valable jusqu'à une nouvelle décision ; `jusqu_au` lui donne une fin."""
    dernier = None
    for c in commandes:
        codes = c.get("codes")
        a = c.get("action")
        if a in ("refuser_soumission_2424", "reporter_soumission_2424"):
            if not isinstance(codes, list) or code in codes:      # commande incomplète : dans le doute, on bloque
                dernier = c
        elif a == "soumettre_2424" and isinstance(codes, list) and code in codes:
            dernier = c
    if not dernier or dernier["action"] == "soumettre_2424":
        return None
    if dernier["action"].startswith("refuser"):
        return "refus"
    fin = instant(dernier.get("jusqu_au"))
    return None if fin and fin <= maintenant else "report"


def mode_valide(mode, maintenant: datetime) -> bool:
    """Réglage ON écrit par Studio au nom du propriétaire. Absent, abîmé ou futur = OFF."""
    le = instant(mode.get("le")) if isinstance(mode, dict) else None
    exclus = mode.get("comptes_exclus", []) if isinstance(mode, dict) else None
    return bool(le and le <= maintenant and mode.get("auto") is True and mode.get("source") == "studio"
                and mode.get("par") == "proprietaire" and isinstance(mode.get("revision"), str) and mode["revision"]
                and isinstance(exclus, list) and all(isinstance(x, str) for x in exclus))


def tentatives_de(fichier: dict, lien: str) -> list[dict]:
    """Toutes les tentatives connues pour cette vidéo (journal permanent, demande du jour, anciennes demandes)."""
    n = numero(lien)
    dem = [fichier.get("demande") or {}, *(fichier.get("historique") or [])]
    tout = [*(fichier.get("tentatives") or []), *(r for x in dem for r in x.get("resultats") or [])]
    vues, res = set(), []
    for r in tout:
        cle = (r.get("le"), r.get("ok"), r.get("erreur"))
        if numero(r.get("lien")) == n and cle not in vues:
            vues.add(cle)
            res.append(r)
    return sorted(res, key=lambda r: str(r.get("le") or ""))


def a_reprendre(tent: list[dict], maintenant: datetime, urgent: bool = False) -> bool:
    """Un clic incertain ou un succès n'est jamais retenté ; un échec avant le clic l'est, de plus en plus espacé."""
    if any(r.get("ok") or r.get("incertain") for r in tent):
        return False
    rates = [r for r in tent if r.get("erreur") not in (None, "simulation")]
    dernier = instant(rates[-1].get("le")) if rates else None
    if urgent or not dernier:
        return True
    return maintenant - dernier >= timedelta(hours=REPRISES_H[min(len(rates), 3)])


def urgence(camp: dict, maintenant: datetime) -> dict:
    """Heures avant la clôture et avant l'épuisement OBSERVÉ du budget (None = inconnu, jamais inventé)."""
    fin = instant(str(camp.get("date_fin") or "") + "T22:59:00+00:00")
    h_fin = (fin - maintenant).total_seconds() / 3600 if fin else None
    rel = [(instant(r.get("le")), r.get("restant")) for r in camp.get("budget_releves") or []]
    rel = [(t, float(v)) for t, v in rel if t and isinstance(v, (int, float)) and t <= maintenant]
    rel = [x for x in rel if maintenant - x[0] <= timedelta(days=4)]
    h_budget = None
    if len(rel) >= 2:
        (t0, v0), (t1, v1) = rel[0], rel[-1]
        duree = (t1 - t0).total_seconds() / 3600
        if duree >= 6 and v0 > v1 and v1 >= 0:
            h_budget = max(0.0, v1 / ((v0 - v1) / duree) - (maintenant - t1).total_seconds() / 3600)
    connus = [h for h in (h_fin, h_budget) if h is not None]
    return dict(fin_h=h_fin, budget_h=h_budget, reste_h=min(connus) if connus else None,
                urgent=bool(connus) and min(connus) <= 72)


def candidats_auto(d: dict, lot: list[dict], commandes: list[dict], mode, maintenant) -> dict[str, str]:
    """{code: révision du réglage} des liens que le mode ON peut soumettre, ANCIENNES vidéos comprises (rattrapage).
    Tout le reste passe par « Mes interventions ». Les derniers contrôles se font sur 2424 juste avant l'envoi."""
    now = instant(maintenant)
    if not now or not mode_valide(mode, now):
        return {}
    exclus = {x.lower() for x in mode.get("comptes_exclus") or []}
    from .comptes_regles import comptes_musique
    connus = comptes_musique(d.get("reglages"))          # comptes des réglages : un compte inconnu n'est jamais soumis
    ids = {x["code"]: x["id"] for x in d["clips"]}
    camps = (d.get("campagnes") or {}).get("campagnes", {})
    out = {}
    for it in lot:
        dec = d["decisions"].get(ids.get(it["code"]), {})
        compte = str(dec.get("chaine") or "").lower()
        pub, verif = instant(dec.get("publie_le")), instant(dec.get("lien_verifie_le"))
        camp = camps.get(it["campagne"], {})
        if (compte not in connus or compte in exclus or compte_du_lien(it["lien"]) != compte
                or not pub or not verif or not pub <= verif <= now
                or dec.get("soumission_2424") != "A_SOUMETTRE" or camp.get("brief_complet") is False
                or any(dec.get(k) for k in ("echec_publication", "opposition", "doublon", "verification_requise",
                                            "indisponible_le"))
                or veto(commandes, it["code"], now)
                or not a_reprendre(tentatives_de(d.get("soumissions") or {}, it["lien"]), now, urgence(camp, now)["urgent"])):
            continue
        out[it["code"]] = mode["revision"]
    return out


# ------------------------------------------------------------------------------------------------ rapprochement
def _publie_au_meme_instant(num: str, compte: str, campagne, clips, decisions) -> list[str]:
    """Le numéro TikTok contient l'heure de mise en ligne : retrouve notre envoi (même compte, même campagne, ±2 min)."""
    t = datetime.fromtimestamp(int(num) >> 32, timezone.utc)
    res = []
    for c in clips:
        d = decisions.get(c["id"]) or {}
        for b in (d.get("buffer") or {}).values():
            le = instant(b.get("prevu") or b.get("le"))
            if (str(b.get("chaine")).lower() == compte and d.get("campagne") == campagne and le
                    and abs((le - t).total_seconds()) <= 120):
                res.append(c["code"])
    return sorted(set(res))


def rapprocher(clips: list[dict], decisions: dict, publications: dict, campagnes: dict, revenus: dict | None,
               maintenant: datetime) -> dict:
    """Corrige sur place les divergences certaines ; retourne {corrections, divergences}."""
    corrections, div = [], []
    pubs = publications.get("publications") or {}
    par_num: dict[str, list] = {}
    for c in clips:
        d = decisions.get(c["id"]) or {}
        if numero(d.get("lien_tiktok")):
            par_num.setdefault(numero(d["lien_tiktok"]), []).append((c["code"], d))
        for f in (d.get("publications") or {}).values():      # publication du même montage sur un autre compte
            if numero(f.get("lien")):
                f.setdefault("campagne", d.get("campagne"))
                par_num.setdefault(numero(f["lien"]), []).append((c["code"], f))
    registre: dict[str, dict] = {}

    def signaler(genre, code, motif, **plus):
        div.append(dict(genre=genre, code=code, motif=motif, **plus))

    for lien, p in pubs.items():
        num = numero(p.get("lien") or lien)
        if not num:
            continue
        if num in registre:
            signaler("doublon_registre", p.get("code"), "Vidéo présente deux fois dans le registre", lien=lien)
            continue
        registre[num] = p
        compte = compte_du_lien(p.get("lien") or lien)
        nos = par_num.get(num, [])
        if not p.get("compte") and compte:
            p["compte"] = compte
            corrections.append(dict(genre="compte_complete", code=p.get("code"), lien=lien))
        if len(nos) != 1:
            if p.get("code"):
                continue
            proposes = _publie_au_meme_instant(num, compte, p.get("campagne"), clips, decisions)
            signaler("soumise_inconnue", None, "Présente sur 2424, pas encore rattachée à une de nos vidéos", lien=lien,
                     campagne=p.get("campagne"), propose=proposes[0] if len(proposes) == 1 else None)
            continue
        code, d = nos[0]
        if d.get("campagne") != p.get("campagne"):
            signaler("campagne_differente", code, "Soumise dans une autre campagne que celle notée", lien=lien)
            continue
        if p.get("code") and p["code"] != code:
            signaler("code_different", code, f"Registre rattaché à {p['code']}", lien=lien)
            continue
        if not p.get("code"):
            p["code"] = code
            corrections.append(dict(genre="code_complete", code=code, lien=lien))
        if p.get("statut") == "SOUMISE" and (d.get("soumission_2424") == "A_SOUMETTRE" or "preuve" in d and not d.get("soumise_le")):
            d.update(soumission_2424="SOUMISE", soumise_le=p.get("soumise_le") or p.get("confirmee_le"))
            corrections.append(dict(genre="reception_reportee", code=code, lien=lien))
        if p.get("absente_site_le"):
            signaler("disparue_du_site", code, "Reçue auparavant, absente de « Mes vidéos » à la dernière lecture", lien=lien)

    for cid, x in ((revenus or {}).get("campagnes") or {}).items():
        for num in x.get("videos") or {}:
            if num not in registre:
                signaler("absente_du_registre", next((c for c, _ in par_num.get(num, [])), None),
                         "2424 lui attribue des gains, absente de notre registre", campagne=cid)
    for c in clips:
        d = decisions.get(c["id"]) or {}
        camp = campagnes.get(d.get("campagne") or "")
        if d.get("statut") != "publie" or not camp:
            continue
        lien, pub = d.get("lien_tiktok"), instant(d.get("publie_le"))
        num = numero(lien)
        if not num:
            if pub and maintenant - pub > timedelta(hours=2):
                signaler("lien_manquant", c["code"], "Publiée, lien TikTok introuvable", campagne=d["campagne"])
            continue
        if compte_du_lien(lien) != str(d.get("chaine") or "").lower():
            signaler("compte_different", c["code"], f"Lien de {compte_du_lien(lien)}, vidéo notée sur {d.get('chaine')}", lien=lien)
        if num in registre:
            continue
        if d.get("soumission_2424") == "SOUMISE":
            signaler("absente_du_registre", c["code"], "Notée soumise, pas encore retrouvée au registre 2424", lien=lien,
                     campagne=d["campagne"])
        elif d.get("soumission_2424") == "A_SOUMETTRE" and not d.get("opposition"):
            ouverte = camp.get("statut") in ACTIVES and camp.get("statut_site") == "en_cours"
            if not ouverte:
                signaler("perdue", c["code"], "Campagne terminée sans soumission de ce lien", lien=lien, campagne=d["campagne"])
            elif pub and maintenant - pub > timedelta(hours=24):
                signaler("oubliee", c["code"], "Publiée depuis plus de 24 h, jamais soumise", lien=lien, campagne=d["campagne"])
    return dict(corrections=corrections, divergences=div)


def passer(dossier, maintenant: datetime | None = None, ecrire: bool = True) -> dict:
    """Rapprochement sur les fichiers locaux. N'écrit que si quelque chose a changé (aucun commit vide)."""
    import json
    from pathlib import Path
    data = Path(dossier) / "data"
    now = maintenant or datetime.now(timezone.utc)

    def lire(nom, defaut):
        f = data / f"{nom}.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else defaut
    clips, dec = lire("clips", []), lire("decisions", {})
    clips = clips.get("clips", []) if isinstance(clips, dict) else clips
    pubs, ancien = lire("publications_2424", {}), lire("rapprochement_2424", {})
    r = rapprocher(clips, dec, pubs, lire("campagnes", {}).get("campagnes", {}), lire("revenus_2424", {}), now)
    if ecrire:
        def poser(nom, v):
            (data / f"{nom}.json").write_text(json.dumps(v, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        le = now.isoformat(timespec="seconds")
        if r["corrections"]:
            poser("decisions", dec)
            poser("publications_2424", pubs)
        if r["corrections"] or r["divergences"] != ancien.get("divergences"):
            poser("rapprochement_2424", dict(version=1, maj=le, divergences=r["divergences"], corrections=(
                (ancien.get("corrections") or []) + [dict(c, le=le) for c in r["corrections"]])[-200:]))
    return r


# ------------------------------------------------------------------------------------------------ liens publics
def controler_liens(clips, decisions, campagnes, maintenant: datetime, lire_oembed) -> dict:
    """Vidéos à soumettre (à chaque passage) ou déjà soumises à une campagne ouverte (une fois par jour) : toujours en
    ligne ? `lire_oembed(lien)` → (code HTTP | None, auteur). Une panne de TikTok ne change rien ; « indisponible » exige
    deux réponses nettes à une heure d'écart au moins. Rien n'est jamais supprimé de nos données."""
    res = dict(publiques=[], indisponibles=[], inconnues=[])
    for c in clips:
        d = decisions.get(c["id"]) or {}
        camp = campagnes.get(d.get("campagne") or "", {})
        lien = d.get("lien_tiktok")
        if (d.get("soumission_2424") not in ("A_SOUMETTRE", "SOUMISE") or not numero(lien)
                or camp.get("statut") not in ACTIVES or camp.get("statut_site") != "en_cours"):
            continue
        vu = instant(d.get("lien_controle_le"))
        if d["soumission_2424"] == "SOUMISE" and vu and maintenant - vu < timedelta(hours=20) and not d.get("absence_vue_le"):
            continue
        http, auteur = lire_oembed(lien)
        if http == 200 and (not auteur or "@" + auteur.lower() == compte_du_lien(lien)):
            d["lien_controle_le"] = maintenant.isoformat(timespec="seconds")
            d.pop("indisponible_le", None)
            d.pop("absence_vue_le", None)
            res["publiques"].append(c["code"])
        elif http in (400, 404, 410) or http == 200:
            premiere = instant(d.setdefault("absence_vue_le", maintenant.isoformat(timespec="seconds")))
            if maintenant - premiere >= timedelta(hours=1):
                d.setdefault("indisponible_le", maintenant.isoformat(timespec="seconds"))
            res["indisponibles"].append(c["code"])
        else:
            res["inconnues"].append(c["code"])
    return res


def _oembed(lien):
    import json
    import urllib.error
    import urllib.parse
    import urllib.request
    # 31/12 : TikTok répond « 400 » à une adresse sans « www » (forme donnée par Buffer) alors que la vidéo est en ligne.
    lien = re.sub(r"^https://(?:m\.)?tiktok\.com/", "https://www.tiktok.com/", lien, flags=re.I)
    q = urllib.request.Request("https://www.tiktok.com/oembed?url=" + urllib.parse.quote(lien, safe=""),
                               headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(q, timeout=15) as r:
            return r.status, json.loads(r.read()).get("author_unique_id")
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception:  # noqa: BLE001 - réseau : état inconnu
        return None, None


def main(argv=None) -> int:
    import argparse
    from .commun import CLIPS, DATA, DECISIONS, ecrire, lire
    p = argparse.ArgumentParser(description="Suivi des soumissions 2424 (aucun envoi)")
    p.add_argument("commande", nargs="?", default="bilan", choices=["bilan", "controler-liens"])
    p.add_argument("--ecrire", action="store_true")
    a = p.parse_args(argv)
    if a.commande == "bilan":
        r = passer(DATA.parent, ecrire=a.ecrire)
        print(f"corrections={len(r['corrections'])} divergences={len(r['divergences'])}")      # journal public : nombres seuls
        return 0
    dec = lire(DECISIONS, {})
    r = controler_liens(lire(CLIPS, []), dec, lire(DATA / "campagnes.json", {}).get("campagnes", {}),
                        datetime.now(timezone.utc), _oembed)
    if a.ecrire and (r["publiques"] or r["indisponibles"]):
        ecrire(DECISIONS, dec)
    print(" ".join(f"{k}={len(v)}" for k, v in r.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
