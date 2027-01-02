"""Programme principal « Clipping Musique » : clips verticaux TikTok (1080×1920) à partir de morceaux de rappeurs.

Usage :
    python -m musique.run --mode clip --source clip.mp4 --artiste ninho --titre "Jefe"
    python -m musique.run --mode son  --source son.mp3  --artiste ninho --titre "Jefe" --visuels pexels
    python -m musique.run --mode lifestyle --source son.mp3 --artiste ninho --tags nuit,voiture
    python -m musique.run --demo                       # test complet sans fichier ni clé

Modes :
    clip      : un clip officiel (fichier, ou lien — souvent bloqué depuis le cloud)
    video     : une vidéo fournie (même traitement que clip)
    son       : seulement le morceau → visuels autorisés (banque | clip_artiste | pexels) montés sur le beat
    lifestyle : le morceau + la banque lifestyle (plans choisis selon l'énergie, les couleurs, le mouvement)
    base      : une vidéo fournie sert de BASE (son de la vidéo, images synchronisées) + petits extraits de
                l'artiste / lifestyle glissés sur le beat ; paroles au milieu (style néon)
    react     : le morceau ; en haut (1/3) un streamer qui réagit à cet artiste, en bas (2/3) ses vidéos /
                la banque, paroles au milieu

Étapes (comme le programme stream) : recherche → montage → envoi → sauvegarde ; état dans travail/etat.json.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from . import (albums, analyse_audio, strategie_prod, rallonge, cadrage, controles, entrees, legende, montage, montage_beat, paroles, passages, react,
               texte, variantes, visuels)
from .commun import (CLIPS, DATA, EN_DIRECT, ETAT, PASSAGES, PREFIXE_CODE, SORTIE, TRAVAIL, Journal, artiste,
                     ecrire, lire, maintenant, reglages, sur_github)

MODES = ("clip", "video", "son", "lifestyle", "react", "base")
# Visuels pris dans les banques : `banque` = anciennes vidéos de l'artiste + banque générale
VISUELS_BANQUES = {"banque": ["artiste", "generale"], "artiste": ["artiste"], "generale": ["generale"],
                   "reacts": ["reacts"], "tout": ["artiste", "generale", "reacts"]}
TEXTES = ("tout", "paroles", "accroche", "perso", "aucun")


def slug(t: str, n: int = 24) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:n] or "son"


def mmss(s: float) -> str:
    return f"{int(s // 60)}:{int(s % 60):02d}"


# ---------------------------------------------------------------- état
def charger_etat() -> dict:
    return lire(ETAT, {})


def sauver_etat(etat: dict) -> None:
    ecrire(ETAT, etat)


def nouvel_etat(params: dict) -> dict:
    if TRAVAIL.exists():
        shutil.rmtree(TRAVAIL)
    TRAVAIL.mkdir(parents=True)
    etat = {
        "id": os.environ.get("GITHUB_RUN_ID") or datetime.now().strftime("%Y%m%d-%H%M%S"),
        "debut": maintenant(), "params": params, "demo": params.get("demo", False),
        "declencheur": os.environ.get("GITHUB_EVENT_NAME", "manuel"),
        "etape": "recherche", "candidats": [], "prets": [], "erreurs": 0,
        "progression": {"fait": 0, "total": 0},
    }
    sauver_etat(etat)
    return etat


def duree_bornes(texte_duree: str | None, cfg: dict) -> tuple[float, float]:
    """« 15-30 » → (15, 30)."""
    if texte_duree:
        m = re.match(r"\s*(\d+(?:\.\d+)?)\s*[-–à]\s*(\d+(?:\.\d+)?)", str(texte_duree))
        if m:
            return float(m.group(1)), float(m.group(2))
        if str(texte_duree).strip().replace(".", "").isdigit():
            d = float(texte_duree)
            return max(5.0, d - 3), d + 3
    return float(cfg.get("duree_min_secondes", 15)), float(cfg.get("duree_max_secondes", 30))


# ---------------------------------------------------------------- étape 1 : recherche des passages
def regles_qualite(params: dict, cfg: dict):
    """Paliers de qualité des extraits (réglage `qualite_lifestyle`, configurable) ; `--qualite-min` impose l'ancien
    seuil strict pour un montage précis."""
    if params.get("qualite_min") not in (None, ""):
        return None
    return cfg.get("qualite_lifestyle") or visuels.QUALITE_DEFAUT


def bornes_duree(duree_source: float, dmin: float, dmax: float, libre: bool = False):
    """RÈGLE (25/12) : nos montages font dmin–dmax s (30–45) de son CONTINU. Source trop courte → None (on ne boucle
    ni ne ralentit jamais le son) ; seule exception : vidéo déjà montée (`libre`), gardée à sa durée d'origine."""
    if duree_source >= dmin + 1:
        return dmin, dmax
    if not libre:
        return None
    haut = round(duree_source - 0.5, 1)
    return round(max(8.0, min(dmin, haut - 4)), 1), haut


def completer_variantes(choisis: list[dict], nb: int) -> list[dict]:
    """PRODUCTION AUTONOME (25/12) : le nombre demandé est produit. Moins de passages distincts que de vidéos
    (passage imposé, référence TikTok) → variantes du même passage ; le montage (graine = code, 1re image,
    extraits récents) les rend différentes."""
    out = list(choisis)
    while choisis and len(out) < nb:
        out.append(dict(choisis[len(out) % len(choisis)], variante=len(out) // len(choisis)))
    return out


def etape_recherche(params: dict) -> None:
    etat = nouvel_etat(params)
    log = Journal(etat)
    cfg = reglages()
    mode = params["mode"]
    fiche = artiste(cfg, params["artiste"])
    log(f"Passage {etat['id']} — mode « {mode} », artiste {fiche['nom']}"
        + (f", son « {params['titre']} »" if params.get("titre") else ""))
    if fiche.get("accord") is not True:
        log(f"⚠ {fiche['nom']} n'a pas `accord: true` dans les réglages : les clips seront fabriqués pour "
            "validation mais leur publication sera REFUSÉE tant que l'accord n'est pas noté.", "alerte")

    # 1. Fichier source
    if params.get("demo"):
        if mode in ("clip", "video", "base"):
            src = montage.demo_son(TRAVAIL / "demo_son.wav")
            video = montage.demo_video(TRAVAIL / "demo_clip_muet.mp4", 96)
            source = TRAVAIL / "demo_clip.mp4"
            montage.executer(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-i", str(src), "-map", "0:v",
                              "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-shortest", str(source)])
        else:
            source = montage.demo_son(TRAVAIL / "demo_son.wav")
        log("Mode démo : morceau de synthèse (couplets calmes / refrains forts)")
    else:
        source = entrees.recuperer(params["source"])
    info = montage.infos_video(source)
    if not info["son"]:
        raise RuntimeError(f"{source.name} n'a pas de son")
    if mode in ("clip", "video", "base") and not info["video"]:
        raise RuntimeError(f"{source.name} n'a pas d'image : utilise le mode « son » ou « lifestyle »")
    log(f"Source : {source.name} ({mmss(info['duree'])}"
        + (f", {info['largeur']}×{info['hauteur']}" if info["video"] else ", audio seul") + ")")

    # 1 bis. RALLONGE INTELLIGENTE (25/12, demande du propriétaire) : vidéo avec son un peu trop courte (ex. 29 s
    # de la bibliothèque 2424) → gardée en entier, complétée par un plan lifestyle et la reprise des dernières
    # mesures sur le tempo, jusqu'à dmin + 2 s. Au-delà de 12 s manquantes : il faut le morceau complet.
    dmin0, _ = duree_bornes(params.get("duree"), cfg)
    if (mode == "base" and info["video"] and not params.get("duree_libre") and not params.get("demo")
            and rallonge.a_rallonger(info["duree"], dmin0)):
        try:
            a0 = montage.extraire_audio(source, TRAVAIL / "source_courte.wav", taux=22050, mono=True)
            beats = analyse_audio.analyser(a0)["beats"]
            visuels.FAVORIS = [str(f).lower() for f in cfg.get("lifestyle_favoris", [])]
            plans = [dict(p, palier=visuels.palier(p, regles_qualite(params, cfg)))
                     for p in visuels.plans_banque(fiche["cle"], ["generale"])]
            besoin = dmin0 + rallonge.MARGE - info["duree"] + 2
            plan = rallonge.choisir_plan(plans, rallonge.luminosite_fin(source, info["duree"] - 0.5),
                                         _plans_recents(), besoin)
            if not plan:
                raise ValueError("aucun plan lifestyle assez long et de qualité suffisante")
            source, r = rallonge.rallonger(source, info, dmin0, visuels.chemin_plan(plan), beats, TRAVAIL,
                                              plan.get("debut") or 0.0)
            info = montage.infos_video(source)
            etat["rallonge"] = r
            log(f"Rallonge : vidéo gardée jusqu'à {r['coupe']:.1f} s, puis plan lifestyle « {plan['nom']} » "
                f"et reprise des dernières mesures → {r['duree']:.1f} s")
        except Exception as e:  # noqa: BLE001 — sans rallonge, la règle des 30 s s'applique (refus clair ci-dessous)
            log(f"Rallonge impossible ({e})", "alerte")

    # 2. Analyse du morceau
    audio = montage.extraire_audio(source, TRAVAIL / "morceau.wav", taux=22050, mono=True)
    analyse = analyse_audio.analyser(audio)
    ecrire(TRAVAIL / "analyse.json", analyse)
    log(f"Analyse : tempo {analyse['tempo']:.0f} BPM, {len(analyse['beats'])} temps")

    # 3. Transcription rapide du morceau entier (densité de voix + punchlines)
    mots = []
    if cfg.get("transcrire_morceau", True) and not params.get("demo"):
        try:
            mots, langue = montage.transcrire(audio, cfg.get("modele_whisper", "small"), cfg.get("langue"))
            etat["langue"] = langue
            log(f"Transcription rapide : {len(mots)} mot(s), langue détectée « {langue or '?'} »")
        except Exception as e:
            log(f"Transcription rapide impossible ({e}) : choix sur l'audio seul", "alerte")
    ecrire(TRAVAIL / "mots_morceau.json", mots)

    # 4. Choix des passages — ORDRE DE PRIORITÉ (23/12) : imposé > campagne > TikTok > meilleur détecté > refrain
    dmin, dmax = duree_bornes(params.get("duree"), cfg)
    bornes = bornes_duree(info["duree"], dmin, dmax, bool(params.get("duree_libre")))
    if bornes and bornes != (dmin, dmax):
        # exception réservée aux vidéos DÉJÀ montées (bibliothèque 2424, brief qui l'autorise) : durée d'origine
        dmin, dmax = bornes
        etat["params"]["duree"] = params["duree"] = f"{dmin:g}-{dmax:g}"
        log(f"Vidéo déjà montée ({info['duree']:.0f} s) : durée d'origine gardée ({dmin:g}–{dmax:g} s)")
    elif not bornes:
        # RÈGLE (25/12) : nos montages font 30–45 s, jamais moins. Le son ne se boucle pas et ne se ralentit pas :
        # une source trop courte ne sert que d'IMAGES ou de RÉFÉRENCE ; il faut le son complet.
        log(f"SOURCE_AUDIO_TROP_COURTE : {source.name} dure {info['duree']:.0f} s, le montage exige "
            f"{dmin:g}–{dmax:g} s de son continu → il faut le morceau complet (aucun montage raccourci)", "erreur")
        etat["erreurs"] += 1
        etat["motif_echec"] = "SOURCE_AUDIO_TROP_COURTE"
        etat["progression"] = {"fait": 0, "total": 0}
        sauver_etat(etat)
        return
    nb_voulu = int(params.get("nb") or cfg.get("nb_clips", 4))
    choisis = _passage_prioritaire(params, fiche, analyse, audio, dmin, dmax, log)
    if not choisis:
        deja = [(c["debut"], c["fin"]) for c in lire(CLIPS, [])
                if c.get("artiste") == fiche["cle"] and c.get("titre_son") == params.get("titre") and params.get("titre")]
        if strategie_prod.active("cycle_passages"):
            from . import registre
            # 02/01 : 3 vidéos sur un passage fort, puis 1 alternatif (toutes chaînes confondues, vidéos écartées non comptées)
            faits = [(c["debut"], c["fin"]) for c in lire(CLIPS, []) if c.get("artiste") == fiche["cle"] and c.get("fin")
                     and albums.cle_titre(c.get("titre_son") or "", fiche["cle"]) == albums.cle_titre(params.get("titre") or "", fiche["cle"])
                     and not (c.get("ecartee") or c.get("remplacee_par") or c.get("essai"))]
            codes = {c.get("code") for c in lire(CLIPS, [])}      # montages lancés en même temps : déjà réservés
            faits += [(x["debut"], x["fin"]) for x in registre.actives(lire(DATA / "reservations_extraits.json", []), datetime.now(timezone.utc))
                      if x.get("code") not in codes and x.get("artiste") == fiche["cle"] and x.get("fin")
                      and x.get("morceau") == albums.cle_titre(params.get("titre") or "", fiche["cle"])]
            choisis = strategie_prod.choisir_cycle(
                lambda n, pris: passages.choisir(analyse, mots, n, dmin, dmax, deja=pris), nb_voulu, faits)
            for p in choisis:
                log(f"   stratégie 3 + 1 : passage {p['place_cycle']} {mmss(p['debut'])}–{mmss(p['fin'])}")
        else:
            choisis = passages.choisir(analyse, mots, nb_voulu, dmin, dmax, deja=deja)
        if not choisis and deja:
            # tous les bons passages ont déjà été montés : nouvelles variantes sur les meilleurs passages,
            # avec d'autres images (1re image, extraits et ressemblance contrôlés au montage)
            choisis = passages.choisir(analyse, mots, nb_voulu, dmin, dmax, deja=[])
            if choisis:
                log("Passages déjà montés : nouvelles variantes (autres extraits, autre 1re image)")
        if choisis and choisis[0].get("source_passage") == "refrain_secours":
            log("Aucun passage fort (drop, montée, énergie, punchlines) : choix sur le refrain, en dernier recours", "alerte")
        if choisis and choisis[0].get("doute"):
            props = ", ".join(f"{mmss(x['debut'])}→{mmss(x['fin'])} ({x['type']})" for x in choisis[0]["alternatives"])
            log(f"⚠ Passage incertain : à valider. Autres propositions : {props}", "alerte")
    if choisis and mots:
        # 02/01 : meilleure occurrence du refrain et fin sans paroles retirée (`choix_passage.actif`, coupé par défaut)
        from . import passages_repetes
        choisis = passages_repetes.ajuster_choisis(
            choisis, mots, analyse, cfg, params.get("titre") or "", dmin, dmax,
            deja=[(c["debut"], c["fin"]) for c in lire(CLIPS, []) if c.get("artiste") == fiche["cle"]
                  and c.get("titre_son") == params.get("titre") and params.get("titre")], log=log)
    if choisis and len(choisis) < nb_voulu:
        distincts = len(choisis)
        choisis = completer_variantes(choisis, nb_voulu)
        log(f"{distincts} passage(s) distinct(s) pour {nb_voulu} vidéo(s) demandée(s) : "
            f"{nb_voulu - distincts} variante(s) de montage sur le(s) même(s) passage(s)")
    if not choisis:
        log(f"Aucun passage de {dmin:.0f}–{dmax:.0f} s trouvé (morceau trop court ?)", "erreur")
        etat["erreurs"] += 1
        etat["motif_echec"] = "AUCUN_PASSAGE"
    # NUMÉRO DE SÉRIE (règle permanente) : chaque vidéo fabriquée reçoit son propre numéro M0001, M0002…,
    # jamais réutilisé, même si on refait le même passage (l'ancienne version n'est jamais écrasée)
    numero = max([int(str(x.get("code", "M0"))[1:] or 0) for x in lire(CLIPS, [])] + [0])
    for k, p in enumerate(choisis):
        numero += 1
        code = f"{PREFIXE_CODE}{numero:04d}"
        cid = code
        etat["candidats"].append({
            "id": cid, "code": code, "artiste": fiche["cle"], "artiste_nom": fiche["nom"], "titre_son": params.get("titre", ""),
            "mode": mode, "source": params.get("source") or ("demo" if params.get("demo") else source.name),
            "source_fichier": str(source), "debut": p["debut"], "fin": p["fin"],
            "duree": round(p["fin"] - p["debut"], 2), "score": p["score"], "type": p["type"],
            "source_passage": p.get("source_passage", "auto"), "passage_doute": bool(p.get("doute")),
            "passages_alternatifs": p.get("alternatives", []),
            "details": p["details"], "texte": params.get("texte", "tout"),
            "texte_perso": params.get("texte_perso", ""), "visuels": params.get("visuels"),
            "paroles_fichier": params.get("paroles", ""), "clip": params.get("clip", ""), "tags": params.get("tags", ""),
            "react_impose": params.get("react", ""), "etalonnage": params.get("etalonnage", ""),
            "intensite": params.get("intensite", ""),
            "demo": bool(params.get("demo")),
        })
        d = p["details"]
        log(f"  {k + 1}. {mmss(p['debut'])} → {mmss(p['fin'])} ({p['fin'] - p['debut']:.0f} s) — {p['type']}, "
            f"score {p['score']:.2f} (refrain {d.get('refrain', '-')}, énergie {d.get('energie', '-')}, "
            f"voix {d.get('voix', '-')}, drop {d.get('drop', '-')})")
    etat["progression"] = {"fait": 0, "total": len(etat["candidats"])}
    sauver_etat(etat)


def fiche_son(fiche: dict, titre: str) -> dict:
    """Réglages d'un son dans la fiche de l'artiste (config/reglages.json, clé `sons`, par titre) :
    {"passage_impose": "1:12-1:40" (campagne), "passage_tiktok": "0:45-1:05", "reference_tiktok": "fichier.mp4"}."""
    for t, v in (fiche.get("sons") or {}).items():
        if variantes._norm(t) == variantes._norm(titre) and variantes._norm(titre):
            return v or {}
    return {}


def _plage(texte: str) -> tuple[float | None, float | None]:
    a, _, b = (texte or "").partition("-")
    return passages.lire_temps(a.strip() or None), passages.lire_temps(b.strip() or None)


def _passage_prioritaire(params: dict, fiche: dict, analyse: dict, audio: Path, dmin: float, dmax: float,
                         log) -> list[dict]:
    """Priorités 1 et 2 : passage imposé (ou de la campagne), puis passage qui marche déjà sur TikTok.
    Liste vide → choix automatique (priorités 3 à 5, passages.choisir)."""
    son = fiche_son(fiche, params.get("titre", ""))
    d0, d1 = passages.lire_temps(params.get("debut")), passages.lire_temps(params.get("fin"))
    origine = "impose"
    if d0 is None or d1 is None or d1 <= d0:
        (d0, d1), origine = _plage(son.get("passage_impose", "")), "campagne"
    if d0 is not None and d1 is not None and d1 > d0:
        p = passages.passage_force(d0, d1, analyse, sur_temps=origine == "impose" and bool(params.get("sur_temps")))
        p["source_passage"] = origine
        log(f"Passage {'imposé' if origine == 'impose' else 'de la campagne'} : {mmss(p['debut'])} → "
            f"{mmss(p['fin'])} (recalé sur la mesure)")
        return [p]
    d0, d1 = _plage(son.get("passage_tiktok", ""))
    if d0 is not None and d1 is not None and d1 > d0:
        p = passages.passage_force(d0, d1, analyse)
        p.update(type="tiktok", source_passage="tiktok")
        log(f"Passage qui marche sur TikTok (noté dans la fiche) : {mmss(p['debut'])} → {mmss(p['fin'])}")
        return [p]
    ref = params.get("reference") or son.get("reference_tiktok") or ""
    if ref:
        try:
            trouve = passages.trouver_reference(audio, entrees.recuperer(ref))
        except Exception as e:
            trouve = None
            log(f"Référence TikTok « {ref} » illisible ({e}) : choix automatique", "alerte")
        if trouve:
            p = passages.passage_reference(trouve, analyse, dmin, dmax)
            log(f"Passage TikTok retrouvé dans le morceau : {mmss(p['debut'])} → {mmss(p['fin'])} "
                f"(similarité {trouve['similarite']}, netteté {trouve['ecart']})")
            return [p]
        log(f"Référence TikTok « {ref} » non retrouvée dans le morceau avec assez de certitude : choix automatique",
            "alerte")
    return []


# ---------------------------------------------------------------- étape 2 : montage
def _visuels_pour(c: dict, params: dict, cfg: dict, fiche: dict, log, faits: list | None = None) -> list[dict]:
    mode = c["mode"]
    if c.get("demo"):  # plans de synthèse (couleurs et mouvements différents), rien n'est téléchargé
        plans = []
        for k, src in enumerate(["testsrc2", "smptehdbars", "rgbtestsrc", "yuvtestsrc"]):
            # 30 s par plan : la règle « jamais deux fois le même moment » (plans stricts) doit pouvoir remplir 45 s
            f = montage.demo_video(TRAVAIL / f"plan_demo_{k}.mp4", 30, src)
            plans.append(dict(visuels.bq.analyser(f), nom=f.name, chemin=str(f), origine="demo"))
        return plans
    choix_v = params.get("visuels") or ("banque" if mode == "lifestyle" else cfg.get("visuels_defaut", "banque"))
    if mode == "lifestyle" and choix_v not in VISUELS_BANQUES:
        choix_v = "banque"
    if choix_v in VISUELS_BANQUES:
        sources = VISUELS_BANQUES[choix_v]
        tags = [t for t in (params.get("tags") or "").split(",") if t.strip()]
        invites = visuels.invites_du_son(fiche["cle"], c.get("titre_son") or "") if "artiste" in sources else []
        if invites:
            log(f"   featuring : vidéos de {', '.join(invites)} ajoutées à celles de {fiche['nom']}")
        titre = c.get("titre_son") or ""
        from . import univers   # 28/12 : une seule série par vidéo, jamais celle d'une autre variante du morceau
        tous = visuels.plans_banque(fiche["cle"], sources, invites=invites, titre=titre)
        plans = tous
        demandee = ""
        if tags:
            # 31/12 : l'ambiance demandée est une PRÉFÉRENCE. Trop peu de plans → toute la banque, ambiance en tête.
            voulus = visuels.plans_banque(fiche["cle"], sources, tags, invites, titre)
            # demandée par son NOM (« snow,fall »), pas parce que l'analyse d'image y voit « nuit » ou « voiture »
            demandee = next((univers.categorie(p)[6:] for p in voulus if univers.categorie(p).startswith("serie:")
                             and {t.lower() for t in tags} & set(p.get("tags", []))), "")
            qmin = params.get("qualite_min")
            qmin = int(qmin if qmin not in (None, "") else cfg.get("qualite_min_px", 720))
            try:
                bons = visuels.filtrer_qualite([dict(p) for p in voulus], qmin, lambda *a: None, regles_qualite(params, cfg))
            except visuels.VisuelsRefuses:
                bons = []
            if visuels.suffisants(bons, float(c.get("fin") or 30) - float(c.get("debut") or 0)) \
                    and any(univers.categorie(p) == "lifestyle" for p in bons):
                noms = {p["nom"] for p in voulus}      # l'ambiance choisit le lifestyle ; artiste et séries restent
                plans = voulus + [p for p in tous if p["nom"] not in noms and univers.categorie(p) != "lifestyle"]
            else:
                noms = {p["nom"] for p in voulus}
                plans = [dict(p, ambiance_voulue=True) if p["nom"] in noms else p for p in tous]
                log(f"   ambiance « {', '.join(tags)} » : {len(bons)} plan(s) utilisable(s), trop peu → banque élargie")
        faits = lire(CLIPS, []) if faits is None else faits
        v = univers.choisir_variante(plans, fiche["cle"], titre, c.get("paroles", ""), faits, params.get("composition", ""),
                                     float(c.get("fin") or 30) - float(c.get("debut") or 0), demandee,
                                     bool(c.get("sur_base")))
        plans = univers.appliquer_variante(plans, v)
        c["composition"] = v
        log(f"   composition {v['variante']} : {univers.VARIANTES[v['variante']]}"
            + (f" (série {univers.SERIES.get(v['serie'], {}).get('nom', v['serie'])})" if v["serie"] else ""))
        if not plans:
            raise visuels.VisuelsRefuses(
                f"aucune vidéo pour {fiche['nom']} dans : {', '.join(sources)}. Dépose des vidéos dans les Releases "
                f"(banque-generale, banque-{fiche['cle']}, banque-reacts) puis lance « Banque : indexer »")
        log(f"   visuels : {len(plans)} plan(s) disponibles ({', '.join(sources)})")
        return plans
    if choix_v == "clip_artiste":
        nom = params.get("clip") or ""
        visuels.verifier_clip_artiste(nom, fiche["cle"])
        return visuels.plans_clip(entrees.recuperer(nom))
    if choix_v == "pexels":
        mots = [t for t in (params.get("tags") or "").split(",") if t.strip()] or fiche.get("pexels_mots")
        return visuels.plans_pexels(mots, log=log)
    raise visuels.VisuelsRefuses(f"visuels « {choix_v} » inconnus (banque | clip_artiste | pexels)")


def _registre(etat: dict, c: dict, log=None):
    """Registre commun à jour (vidéos + extraits réservés par les montages en cours) → (empreintes, concurrentes).
    Concurrentes = vidéos du même morceau destinées à l'AUTRE compte. Vide si le chef V2 est coupé ou sans compte."""
    from . import chef, registre
    if not chef.actif(reglages()) or not c.get("compte_cible") or c.get("essai") or c.get("demo"):
        return None, []
    clips = _clips_frais() + etat.get("prets", [])
    emp = registre.empreintes_sources(lire(DATA / "medias.json", {}), lire(DATA / "empreintes_sources.json", {}))
    maint = datetime.now(timezone.utc)
    reg = registre.construire(clips, lire(DATA / "decisions.json", {}), emp, None,
                              lire(DATA / "reservations_extraits.json", []), maint)
    reg.pop(c["code"], None)
    f = registre.fiche(c, {}, emp)
    return emp, registre.concurrentes(reg, c["compte_cible"], f["artiste"], f["titre"], f["son"], registre.jour(maint))


def _reserver(c: dict, emp: dict, log, neufs: list[int] | None = None) -> list[dict]:
    """Réserve le passage et les extraits de `c` dans le dépôt privé. Retourne les réservations concurrentes gênantes."""
    from . import registre
    if not sur_github():
        return []                   # essai local : rien n'est écrit dans le dépôt de données
    maint, verrou = datetime.now(timezone.utc), None
    try:
        verrou = registre.Verrou(DATA.parent)
        r = registre.reservation(registre.fiche(c, {}, emp), os.environ.get("GITHUB_RUN_ID", ""), maint)
        if neufs:
            r["neufs"] = neufs
        return registre.reserver(verrou.dossier, [r], maint, verrou.git, pause=time.sleep)
    except Exception as e:  # noqa: BLE001 — réservation impossible : le montage continue, le planning contrôle quand même
        c["reservation_absente"] = True
        log(f"   réservation des extraits impossible ({type(e).__name__}) : contrôle au planning", "alerte")
        return []
    finally:
        if verrou:
            verrou.fermer()


def reserver_passages(etat: dict, params: dict, cfg: dict, log) -> None:
    """AVANT tout rendu : chaque vidéo prend un passage que l'autre compte n'utilise pas pour ce morceau. Passage imposé
    par le brief, ou plus de passage libre : gardé, mais noté (les deux versions ne sortiront pas le même jour)."""
    dmin, dmax = duree_bornes(params.get("duree"), cfg)
    analyse, mots = lire(TRAVAIL / "analyse.json", {}), lire(TRAVAIL / "mots_morceau.json", [])
    for c in etat["candidats"]:
        c["compte_cible"] = params.get("compte", "") or c.get("compte_cible", "")
        if params.get("essai") or params.get("identite"):
            c["essai"] = True
        from . import registre
        for _ in range(4):
            emp, autres = _registre(etat, c)
            if emp is None:
                break
            pris = registre.passages_pris(autres)
            # 02/01 : un passage peut resservir sur un autre compte ; ce sont les images qui doivent être nouvelles
            gene = [] if strategie_prod.active("reutilisation") else [
                x for x in pris if registre.commun(c["debut"], c["fin"], *x) > registre.MARGE_AUDIO]
            if gene and c.get("source_passage") not in ("impose", "campagne") and not params.get("refaire"):
                siens = [(x["debut"], x["fin"]) for x in etat["candidats"] if x is not c]
                neuf = passages.choisir(analyse, mots, 1, dmin, dmax, deja=pris + siens) \
                    or passages.choisir(analyse, mots, 1, dmin, dmax, deja=pris)
                if neuf:
                    n = neuf[0]
                    log(f"   {c['code']} : passage {mmss(c['debut'])} déjà pris par l'autre compte → {mmss(n['debut'])}–{mmss(n['fin'])}")
                    c.update(debut=n["debut"], fin=n["fin"], duree=round(n["fin"] - n["debut"], 2), score=n["score"], type=n["type"],
                             source_passage=n.get("source_passage", "auto"), details=n["details"],
                             passages_alternatifs=n.get("alternatives", []), passage_doute=bool(n.get("doute")))
                    gene = []
            if gene:
                c["passage_partage"] = "impose" if c.get("source_passage") in ("impose", "campagne") else "aucun_autre"
                log(f"   {c['code']} : même passage que l'autre compte ({c['passage_partage']}) → jamais le même jour", "alerte")
                break
            if not _reserver(c, emp, log):
                break
    sauver_etat(etat)


def _meme_passage(a: dict, b: dict) -> bool:
    return None not in (a.get("debut"), a.get("fin"), b.get("debut"), b.get("fin")) \
        and strategie_prod.meme_passage((a["debut"], a["fin"]), (b["debut"], b["fin"]))


def _plans_du_choix(choix: list[dict]) -> list[dict]:
    return [{"nom": x["nom"], "depart": x["depart"], "duree": x["duree"], "origine": x["origine"],
             "debut_source": round(float((x.get("plan") or {}).get("debut") or 0) + float(x["depart"] or 0), 3)} for x in choix]


def _trop_proche(c: dict, autres: list[dict], emp: dict | None) -> tuple[str, float] | None:
    """(code, part d'images communes) de la vidéo la plus proche, si elle dépasse la part permise pour un même passage."""
    from . import registre
    f = registre.fiche(c, {}, emp)
    lot = [(registre.images_communes(f, g), x.get("code")) for x in autres for g in [registre.fiche(x, {}, emp)]]
    part, code = max(lot, default=(0.0, ""))
    return (code, part) if part > strategie_prod.part_commune_max() + 1e-6 else None


def _choix_son(c: dict, params: dict, cfg: dict, fiche: dict, segs: list, qmin: int, mots: list, faits: list, log,
               autres: list | None = None, emp: dict | None = None) -> list[dict]:
    """Choix des plans (mode son). 31/12 : un manque de matière simplifie la composition au lieu d'échouer :
    demande telle quelle → sans contrainte d'ambiance ni série. L'ouverture reste toujours inédite."""
    from . import univers
    memes = variantes.meme_son(faits, c["artiste"], c.get("titre_son", ""), c["code"])
    deja = variantes.ouvertures(memes)
    recents = _plans_recents()
    for x in memes:                       # mêmes extraits d'une variante à l'autre : en dernier recours seulement
        for nom in {p["nom"] for p in x.get("plans") or [] if p.get("origine") != "base"}:
            recents[nom] = recents.get(nom, 0) + 1
    evites = [{}]
    reutilise = [x for x in memes if strategie_prod.active("reutilisation") and _meme_passage(c, x)
                 and not (x.get("essai") or x.get("ecartee") or x.get("remplacee_par"))]
    if reutilise and not params.get("images_neuves"):
        log(f"   passage déjà utilisé par {len(reutilise)} vidéo(s) : images nouvelles exigées")
    if params.get("images_neuves") or reutilise:       # correction avec d'autres images : aucun MOMENT déjà montré par ce compte, si la banque suffit
        if params.get("images_neuves"):
            params = dict(params, composition=params.get("composition") or "B")
        miens = [x for x in faits if x.get("artiste") == c["artiste"] and x.get("compte_cible") == c.get("compte_cible")
                 and not (x.get("essai") or x.get("ecartee") or x.get("remplacee_par"))]
        def moments(lot):
            r: dict = {}
            for x in lot:
                for q in x.get("plans") or []:
                    if q.get("origine") != "base":
                        r.setdefault(q["nom"], []).append((float(q["depart"]), float(q["depart"]) + float(q["duree"])))
            return r
        for x in miens:
            for nom in moments([x]):
                recents[nom] = recents.get(nom, 0) + 1
        # banque trop petite : on relâche d'abord les vidéos les plus anciennes, celles du même son en dernier
        ordre = [x for x in miens if x not in memes] + [x for x in miens if x in memes and x not in reutilise] + reutilise
        evites = [moments(ordre[k:]) for k in range(len(ordre) + 1)]
    essais = [params]
    if params.get("tags") or not params.get("composition"):
        essais.append(dict(params, tags="", composition="B"))
    for i, p in enumerate(essais):
        try:
            plans = visuels.filtrer_qualite(_visuels_pour(c, p, cfg, fiche, log, faits), qmin, log, regles_qualite(params, cfg))
            plans = [dict(x, regulier=True) if univers.categorie(x) == "artiste" else x for x in plans]
            choix = _choisir_libres(plans, segs, c, mots, cfg, recents, deja, autres, emp, log,
                                    (c.get("composition") or {}).get("variante") == "E", evites, params.get("ouverture_a") or "")
            pb = univers.motifs({univers.categorie(dict(x.get("plan") or {}, nom=x["nom"], origine=x["origine"])) for x in choix})
            if pb:
                raise visuels.VisuelsRefuses(" ; ".join(pb))
            if reutilise and (trop := _trop_proche(dict(c, plans=_plans_du_choix(choix)), reutilise, emp)):
                raise visuels.VisuelsRefuses(f"passage déjà utilisé par {trop[0]} et {trop[1]:.0%} d'images communes (20 % au plus)")
            if (c.get("composition") or {}).get("variante") == "E" and choix[0]["origine"] != "artiste":
                c["composition"]["variante"] = "B"      # pas d'ouverture inédite de l'artiste : alternance
            return choix
        except visuels.VisuelsRefuses as e:
            if i == len(essais) - 1:
                raise
            log(f"   composition impossible ({e}) : nouvel essai avec toute la banque, sans série", "alerte")
    raise visuels.VisuelsRefuses("aucun plan")


def _choisir_libres(plans, segs, c, mots, cfg, recents, deja, autres, emp, log, intro: bool = False,
                    evites: list[dict] | None = None, ouverture_a: str = "") -> list[dict]:
    """visuels.choisir_plans sans les moments déjà pris par l'autre compte. Banque trop pauvre : le montage se fait quand
    même, et le planning interdira de publier les deux vidéos le même jour."""
    from . import registre
    pris = registre.fenetres_prises(plans, autres or [], emp)
    if ouverture_a:                       # moment réservé à la première image : jamais montré une 2e fois plus loin
        nom, _, t = ouverture_a.rpartition("@")
        for p in plans:
            dt = float(t) - float(p.get("debut") or 0)
            if p["nom"].split("#")[0] == nom and 0 <= dt <= float(p.get("duree") or 0):
                pris.setdefault(p["nom"], []).append((dt - 0.3, dt + (segs[0][1] - segs[0][0]) + 0.3))
    args = (plans, segs, c["id"], mots, cfg.get("themes_paroles"), recents, deja, intro)
    for k, moi in enumerate(evites or []):
        if not moi:
            break
        try:
            choix = visuels.choisir_plans(*args, reservees={n: [*pris.get(n, []), *moi.get(n, [])] for n in {*pris, *moi}})
            log(f"   images neuves : {len(evites) - 1 - k} vidéo(s) du compte sans aucun moment en commun")
            return choix
        except visuels.VisuelsRefuses:
            continue
    try:
        return visuels.choisir_plans(*args, reservees=pris) if pris else visuels.choisir_plans(*args)
    except visuels.VisuelsRefuses:
        if not pris:
            raise
        choix = visuels.choisir_plans(*args)
        c["images_partagees"] = True
        log("   pas assez d'images libres : certaines servent aussi à l'autre compte → jamais le même jour", "alerte")
        return choix


_ECRITURES_BASE: dict = {}      # analyses des écritures de la vidéo de base, gardées le temps du montage


def _ecritures_base(source: Path, cfg: dict, regl: dict) -> dict | None:
    """Écritures connues de la vidéo de base (registre), sinon analysées si `ecritures_base` = "analyser". None = inconnues."""
    from . import ecritures
    if source.name not in _ECRITURES_BASE:
        a = (ecritures._fiches_registre(lire(DATA / "medias.json", {}) or {}).get(ecritures.lieu("entrees", source.name)) or {}).get("ecritures")
        if not a and regl["ecritures_base"] == "analyser":
            a = ecritures.analyser(source, regl=ecritures.reglage(cfg))
        _ECRITURES_BASE[source.name] = a if isinstance(a, dict) else None
    return _ECRITURES_BASE[source.name]


def _plans_base_a_texte(c: dict, source: Path, segs: list, cfg: dict, log, centre: float | None = None) -> set:
    """Numéros des plans (hors 1er) où la base garderait un texte incrusté malgré le recadrage. Réglage coupé = aucun."""
    from . import cadrage_intelligent
    regl = cadrage_intelligent.reglage(cfg)
    if not (regl["actif"] and regl["ecritures"]):
        return set()
    try:
        a = _ecritures_base(source, cfg, regl)
        if not a or not a.get("a_exclure"):
            return set()
        info = montage.infos_video(source)
        suivi, out = {"reglage": regl, "ecritures": {source.name: a}}, set()
        for k, (x, y, _) in enumerate(segs):
            if k == 0:
                continue
            p = cadrage_intelligent.pour_segment(source, c["debut"] + x, y - x, suivi, centre, 9 / 16,
                                                 info["largeur"], info["hauteur"])
            if p and p.get("a_ecarter"):
                out.add(k)
        if out:
            log(f"   texte incrusté impossible à sortir du cadre sur {len(out)} plan(s) de la base : extraits à leur place en priorité", "alerte")
        return out
    except Exception as e:  # noqa: BLE001 - mesure impossible : montage habituel, le bilan du rendu signalera le texte
        log(f"   plans à texte de la base non mesurés ({type(e).__name__})", "alerte")
        return set()


def _surplus_base(c: dict, segs: list, faits: list, base: str, emp: dict | None, deja: set) -> set:
    """02/01 : plans de la base à remplacer pour qu'aucune autre vidéo du même morceau n'ait plus de plans communs avec celle-ci
    que la part permise (moins un plan de marge : un extrait peut aussi se retrouver ailleurs). Le 1er plan n'est pas touché."""
    from . import registre
    permis = max(0, int(strategie_prod.part_commune_max() * len(segs)) - 1)
    out: set = set()
    for x in variantes.meme_son(faits, c["artiste"], c.get("titre_son", ""), c.get("code")):
        if x.get("ecartee") or x.get("remplacee_par"):
            continue
        vus = [(e["a"], e["b"]) for e in registre.fiche(x, {}, emp).get("extraits") or [] if e["source"] == base]
        communs = [k for k, (a, b, _) in enumerate(segs) if k and k not in deja and k not in out
                   and any(registre.commun(c["debut"] + a, c["debut"] + b, u, v) > registre.MARGE_IMAGE for u, v in vus)]
        # répartis sur toute la vidéo plutôt que groupés
        for k in communs[::2] + communs[1::2]:
            if len(communs) - len(out & set(communs)) <= permis:
                break
            out.add(k)
    return out


def _extraits_deja_montres(c: dict, plans: list, faits: list, emp: dict | None) -> list[dict]:
    """02/01 : moments à ne pas reprendre pour les extraits posés sur une vidéo de base, du plus exigeant au plus souple : toutes
    les vidéos du même morceau, puis de moins en moins (celles du même passage musical sont relâchées en dernier)."""
    from . import registre
    memes = [x for x in variantes.meme_son(faits, c["artiste"], c.get("titre_son", ""), c.get("code"))
             if x.get("plans") and not (x.get("essai") or x.get("ecartee") or x.get("remplacee_par"))]
    fiches = [registre.fiche(x, {}, emp) for x in sorted(memes, key=lambda x: _meme_passage(c, x))]
    return [registre.fenetres_prises(plans, fiches[k:], emp) for k in range(len(fiches) + 1)]


def _choix_base(c: dict, source: Path, segs: list, params: dict, cfg: dict, fiche: dict, qmin: int, log,
                mots: list | None = None, faits: list | None = None, autres: list | None = None, emp: dict | None = None) -> list[dict]:
    """Mode `base` : la vidéo fournie est la BASE (son et images synchronisés), avec de petits extraits
    (vidéos de l'artiste / lifestyle) glissés sur certaines mesures. Réglage `part_extraits` (0,3 = 30 %)."""
    from . import banque as bq, registre
    fiche_base = dict(bq.analyser(source), nom=source.name, chemin=str(source), origine="base")
    info = montage.infos_video(source)
    if min(info["largeur"], info["hauteur"]) < qmin:
        log(f"   ⚠ la vidéo de base est en {info['largeur']}×{info['hauteur']} (sous {qmin}p) : rendu moins net", "alerte")
    part = float(params.get("part_extraits") or cfg.get("part_extraits", 0.3))
    # extraits : pas sur le 1er plan (on accroche avec la base), surtout sur les mesures les plus énergiques…
    n_ext = int(round(len(segs) * part))
    candidats = sorted(range(1, len(segs)), key=lambda k: -segs[k][2])
    # plans de la base dont le texte incrusté ne peut pas sortir du cadre (suivi actif seulement) : un extrait à leur place
    a_texte = _plans_base_a_texte(c, source, segs, cfg, log, fiche_base.get("centre_visage"))
    # première image choisie à la main dans la vidéo de base : ce moment n'est jamais remontré plus loin
    nom_ouv, _, t_ouv = str(params.get("ouverture_a") or "").rpartition("@")
    repris = set()
    if nom_ouv == source.name:
        t_ouv, d_ouv = float(t_ouv), segs[0][1] - segs[0][0]
        repris = {k for k, (x, y, _) in enumerate(segs)
                  if k and c["debut"] + x < t_ouv + d_ouv + 0.25 and t_ouv - 0.25 < c["debut"] + y}
    # … ni un moment déjà montré par une vidéo du même morceau PROGRAMMÉE sur un autre compte (jamais les mêmes images le même jour)
    base = registre.source(source.name, emp)
    vus = [(x["a"], x["b"]) for f in autres or [] if f.get("prevu") for x in f.get("extraits") or [] if x["source"] == base]
    montres = {k for k, (x, y, _) in enumerate(segs)
               if k and any(registre.commun(c["debut"] + x, c["debut"] + y, u, v) > registre.MARGE_IMAGE for u, v in vus)}
    if montres:
        log(f"   {len(montres)} plan(s) de la base déjà montré(s) par une vidéo programmée sur un autre compte : extraits à leur place")
    repris |= montres
    if strategie_prod.active("reutilisation"):
        surplus = _surplus_base(c, segs, [x for x in faits if x.get("plans")] if faits is not None else
                                [x for x in lire(CLIPS, []) if x.get("plans")], base, emp, repris)
        if surplus:
            log(f"   {len(surplus)} plan(s) de la base déjà vus sur ce passage dans une autre vidéo : extraits nouveaux à leur place")
        repris |= surplus
    a_texte = set(a_texte) | repris
    if a_texte:
        candidats = sorted(candidats, key=lambda k: (k not in repris, k not in a_texte))     # tri stable : l'énergie départage
        n_ext = max(n_ext, len(a_texte))
    # … SAUF si l'ouverture de la base a déjà servi pour ce son (règle 10 : jamais la même 1re image) :
    # la vidéo commence alors par un extrait
    deja = variantes.ouvertures(variantes.meme_son(faits if faits is not None else lire(CLIPS, []), c["artiste"],
                                                   c.get("titre_son", ""), c["code"]))
    ouvre_extrait = source.name in deja
    if ouvre_extrait:
        candidats, n_ext = [0] + candidats, n_ext + 1     # remplacée ensuite par l'ouverture choisie, s'il y en a une
        log("   ouverture de la base déjà utilisée pour ce son : la vidéo commence par un extrait")
    inserts, pris = [], set()
    for k in candidats:
        if len(inserts) >= n_ext:
            break
        # jamais deux extraits de suite : la base reste le fil conducteur (sauf aux 2–3 plans qui remontreraient l'ouverture choisie)
        if k not in repris and (k - 1 in pris or k + 1 in pris):
            continue
        inserts.append(k)
        pris.add(k)
    choix_ext = {}
    if inserts:
        try:
            plans = _visuels_pour(dict(c, mode="son", sur_base=True), dict(params, visuels=params.get("visuels") or "banque"),
                                  cfg, fiche, log, faits)
            plans = [p for p in plans if p["nom"] != source.name]
            plans = visuels.filtrer_qualite(plans, qmin, log, regles_qualite(params, cfg))
            evites = _extraits_deja_montres(c, plans, faits if faits is not None else lire(CLIPS, []), emp) \
                if strategie_prod.active("reutilisation") else None
            inserts.sort(key=lambda k: k != 0)  # l'ouverture éventuelle en premier (règle de la miniature)
            for k, x in zip(inserts, _choisir_libres(plans, [segs[k] for k in inserts], c, mots, cfg, _plans_recents(),
                                                        deja if 0 in inserts else None, autres, emp, log, False, evites)):
                choix_ext[k] = x
        except visuels.VisuelsRefuses as e:
            log(f"   pas d'extraits ajoutés ({e}) : la vidéo de base seule", "alerte")
    choix = []
    for k, (a, b, _) in enumerate(segs):
        if k in choix_ext:
            choix.append(choix_ext[k])
        else:  # la base, exactement au même moment que le son
            choix.append({"nom": source.name, "plan": fiche_base, "depart": round(c["debut"] + a, 3),
                          "duree": round(b - a, 3), "origine": "base"})
    log(f"   montage base : {len(segs) - len(choix_ext)} plan(s) de la vidéo de base + {len(choix_ext)} extrait(s)")
    return choix


def _choix_football(c: dict, params: dict, cfg: dict, source: Path, segs_beat: list, mots: list, duree: float,
                    etat: dict, log, beats: list | None = None, autres: list | None = None, emp: dict | None = None) -> tuple[list[dict], list]:
    """28/12 — formats Football (méthode TIMAR) : A1 (artiste ~3 s puis un seul joueur), A2 (alternance artiste /
    joueur sur les phrases), B (football intégral). Jamais de lifestyle, jamais deux footballeurs."""
    from . import football
    fmt = str(params["football"]).upper()
    idx = lire(football.INDEX, {}) or {}
    meme = variantes.meme_son(lire(CLIPS, []) + etat.get("prets", []), c["artiste"], c.get("titre_son", ""), c["code"])
    deja = [x.get("joueur_football") for x in meme if x.get("joueur_football")]
    joueur = football.choisir_joueur(idx, " ".join(w["mot"] for w in mots), params.get("joueur", ""), deja, duree)
    passages = football.passages_du_joueur(idx, joueur)
    clip = None
    premier = None
    if fmt in ("A1", "A2"):
        nom_clip = params.get("clip") or ""
        visuels.verifier_clip_artiste(nom_clip, c["artiste"])
        chemin = entrees.recuperer(nom_clip)
        dec = football.decalage_clip(chemin, source, c["debut"], duree)
        clip = {"nom": chemin.name, "chemin": str(chemin), "decalage": dec}
        log(f"   clip de l'artiste " + (f"calé sur sa voix (décalage {dec:+.2f} s)" if dec else "non calé (morceau absent du clip)"))
        if fmt == "A1":
            premier = (2.4, 3.6)
    segs = football.segments(segs_beat, mots, duree, premier)
    interdits = [x.get("ouverture_empreinte") for x in meme if x.get("ouverture_empreinte")]
    # 31/12 : une séquence prise par l'autre compte pour ce morceau est écartée tant qu'il en reste d'autres
    pris = {(x["source"], round(x["a"])) for f in autres or [] for x in f.get("extraits") or []}
    from . import registre
    libres = [p for p in passages if (registre.source(p.get("source") or p.get("nom"), emp), round(float(p.get("debut") or 0))) not in pris]
    passages = libres if len(libres) >= max(3, len(passages) // 2) else passages
    deja_vus = {pl.get("passage") for x in meme for pl in (x.get("plans") or []) if pl.get("passage")}
    if any(p.get("decoupe") == football.DECOUPE for p in passages):   # 28/12 : actions complètes
        temps = [round(x - c["debut"], 3) for x in (beats or []) if c["debut"] < x < c["debut"] + duree]
        choix, segs = football.composer_actions(fmt, temps or [b for _, b, _ in segs], duree, passages, c["debut"],
                                                c["id"], clip, interdits, deja_vus)
    else:
        choix = football.composer(fmt, segs, passages, c["debut"], c["id"], clip, interdits, deja_vus)
    pb = football.verifier(choix, fmt)
    if pb:
        raise RuntimeError("contrôle football : " + " ; ".join(pb))
    nom_j = football.joueurs(idx)[joueur]["nom"]
    c.update(format_montage=f"football_{fmt}", joueur_football=joueur, football_impose=bool(params.get("joueur")),
             ouverture_empreinte=(choix[0]["plan"].get("empreinte") if choix[0]["origine"] == "football" else None))
    actions = [x.get("action") for x in choix if x.get("action")]
    log(f"   football {fmt} : {nom_j} seul, {len(segs)} plan(s) de {min(b - a for a, b, _ in segs):.1f} à "
        f"{max(b - a for a, b, _ in segs):.1f} s" + (f", actions : {', '.join(dict.fromkeys(actions))}" if actions else ""))
    return choix, segs


CHANT_DEBUT = 1.5         # s : un mot chanté dans ce délai après le début du passage = l'artiste chante d'entrée


def _ouverture_libre(c: dict, choix: list[dict], d: float, analyses: dict, dedans: dict, corriges: dict, seul, tous: list,
                     memes: list, verifier, visage_min: float, log) -> list[dict] | None:
    """Mode `base`, réglage `cadrage_intelligent.ouverture_libre` : le 1er plan peut venir d'un AUTRE moment du clip de base
    (meilleure fenêtre d'`ouverture.fenetres` encore inédite, mêmes règles que pour la banque : `ouverture.choisir`), puis
    le montage rejoint les images du passage, synchronisées avec le son. Rend le nouveau choix, ou None (rien de mieux :
    suite habituelle, recherche dans la banque de l'artiste).

    Le début du passage est GARDÉ (pas d'autre ouverture) dans deux cas :
      a) l'artiste y CHANTE VISIBLEMENT et son visage est cadrable → on garde la synchronisation des lèvres ;
      b) son visage y est déjà une ouverture propre (net, de face, seul, assez grand, vérification fine « valide »).
    Heuristique de (a), sans reconnaissance de parole : un visage tient dans le cadre 9:16 dès la 1re image (fenêtre
    d'`ouverture.fenetres` à ± 0,3 s), la vérification fine ne le rejette pas, sa BOUCHE BOUGE pendant la première seconde
    (ouverture de la mâchoire mesurée par MediaPipe, amplitude ≥ visage_verifie.BOUCHE_AMPLITUDE) et, quand les paroles
    minutées sont connues, un mot est chanté dans les 1,5 premières secondes.
    Limites : une bouche couverte (cagoule, masque) ou des repères introuvables = mouvement non mesurable → pas de
    synchronisation « visible » ; une bouche qui bouge sans chanter (rire, mastication) peut être prise pour du chant quand
    les paroles ne sont pas minutées ; on ne vérifie pas que c'est l'ARTISTE qui chante (visage détecté, jamais reconnu)."""
    from . import ouverture
    base, p0 = choix[0], choix[0]["plan"]
    chemin = Path(visuels.chemin_plan(p0))
    nom = base["nom"]
    t0 = float(p0.get("debut") or 0) + float(base["depart"] or 0)
    try:
        if (analyses.get(nom) or {}).get("version") != ouverture.VERSION:
            analyses[nom] = ouverture.analyser(chemin, limite=1e9)       # tout le clip, au pas normal
        a = analyses[nom]
    except Exception as e:  # noqa: BLE001
        log(f"   ouverture libre : clip de base non analysé ({type(e).__name__})", "alerte")
        return None
    court = min(d, 1.5)
    ici = [f for f in ouverture.fenetres(a, court, max(0.0, t0 - 0.3), t0 + court + 0.3) if f["depart"] <= t0 + 0.3]
    if ici:
        f = ici[0]
        v = None
        if verifier:
            try:
                v = verifier(dict(p0, largeur=a["largeur"]), dict(f, depart=t0))
            except Exception:  # noqa: BLE001
                v = {"verdict": "incertain", "motifs": ["vérification fine impossible"]}
        from . import visage_verifie
        mots = [float(m[0]) for m in c.get("paroles_mots") or []]
        chante = bool(v and v.get("verdict") != "rejete" and visage_verifie.bouche_bouge(v) is True
                      and (not mots or min(mots) <= CHANT_DEBUT))
        propre = bool(f["net"] and f["seul"] and f["taille"] >= visage_min and (v is None or v.get("verdict") == "valide"))
        if chante or propre:
            identite = "fournie" if f["seul"] and propre else "a_confirmer"
            c["ouverture"] = {"exigee": True, "a_verifier": not propre, "source": nom, "visage": f["taille"], "seul": f["seul"],
                              "net": bool(f["net"]), "identite": identite, "libre": "gardee_chant" if chante else "gardee_propre",
                              "motif": "" if propre else "confirmer que c'est bien l'artiste sur la première image"}
            if v:
                c["ouverture"]["verification"] = {k: v.get(k) for k in ("verdict", "motifs", "couvert", "mesures") if k in v}
            log("   ouverture libre : début du passage gardé (" + ("l'artiste chante à l'image" if chante else "visage déjà propre") + ")")
            return [dict(base, plan=dict(p0, centre_visage=f["centre"]))] + choix[1:]
    # le clip est découpé en SCÈNES (suites de débuts possibles, 6 s au plus) : `choisir` garde les meilleures images de chacune
    occupes = list(dedans.get(nom, [])) + [(float(x["depart"]), float(x["depart"]) + float(x["duree"])) for x in choix if x["nom"] == nom]
    scenes: list[list[float]] = []
    for t in sorted(f["depart"] for f in ouverture.fenetres(a, d)):
        if scenes and t - scenes[-1][1] <= 1.0 and t - scenes[-1][0] <= 6.0:
            scenes[-1][1] = t
        else:
            scenes.append([t, t])
    plans = [{"nom": f"{nom}#o{k}", "chemin": str(chemin), "origine": "artiste", "officiel": True, "debut": s0, "duree": s1 - s0 + d,
              "largeur": a["largeur"], "hauteur": a["hauteur"]} for k, (s0, s1) in enumerate(scenes)]
    pris = {p["nom"]: [(x - p["debut"], y - p["debut"]) for x, y in occupes] for p in plans}
    neuf = ouverture.choisir(plans, d, lambda p: chemin, analyses, None, [(x.get("empreinte") or {}).get("debut") for x in tous],
                             variantes.empreinte_source, seul, pris=pris, log=log, exclus=corriges, visage_min=visage_min, verifier=verifier)
    if neuf:
        neuf["depart"] = round(float(neuf["plan"]["debut"]) + float(neuf["depart"]), 2)      # instant dans le clip entier
    if not neuf:
        log("   ouverture libre : aucune autre ouverture dans le clip de base → recherche habituelle")
        return None
    fiche = neuf.pop("ouverture")
    c["ouverture"] = dict(fiche, exigee=True, source=nom, libre="autre_moment", debut_source=neuf["depart"])
    log(f"   ouverture libre : 1er plan pris à {neuf['depart']} s du clip de base (le passage commence à {t0:.1f} s)"
        + (f" — à vérifier ({fiche['motif']})" if fiche["a_verifier"] else ""))
    return [{"nom": nom, "plan": dict(p0, centre_visage=neuf["plan"]["centre_visage"]), "depart": neuf["depart"], "duree": round(d, 3),
             "origine": "base", "ouverture_libre": True}] + choix[1:]


def _suivi_cadrage(choix: list[dict], cfg: dict, log) -> dict | None:
    """Réglage `cadrage_intelligent` actif : prépare le suivi du sujet pour chaque plan rendu (None = coupé, rien ne change).
    Les écritures CONNUES de chaque fichier (analyse gardée par musique/ecritures.py) sont jointes ; pour la vidéo de base
    sans analyse connue, `ecritures_base: "analyser"` la fait au montage."""
    from . import cadrage_intelligent, ecritures
    regl = cadrage_intelligent.reglage(cfg)
    if not regl["actif"]:
        return None
    suivi = {"reglage": regl, "ecritures": {}, "journal": []}
    if regl["ecritures"]:
        index, medias = lire(DATA / "banque.json", {}) or {}, lire(DATA / "medias.json", {}) or {}
        registre = ecritures._fiches_registre(medias)
        for x in choix:
            p = x.get("plan") or {}
            try:
                fichier = Path(visuels.chemin_plan(p)).name
                if fichier in suivi["ecritures"]:
                    continue
                a = None
                if p.get("banque"):
                    a = ecritures.analyse_gardee(p["banque"], p.get("source") or p["nom"], index, medias, registre)
                elif x.get("origine") == "base":
                    a = _ECRITURES_BASE.get(fichier) or (registre.get(ecritures.lieu("entrees", fichier)) or {}).get("ecritures")
                    if not a and regl["ecritures_base"] == "analyser":
                        a = ecritures.analyser(Path(visuels.chemin_plan(p)), regl=ecritures.reglage(cfg))
                        log(f"   cadrage intelligent : écritures de la vidéo de base analysées ({len(a.get('a_exclure') or [])} passage(s) avec texte)")
                suivi["ecritures"][fichier] = a if isinstance(a, dict) else None
            except Exception as e:  # noqa: BLE001 - écritures inconnues : le suivi du sujet se fait quand même
                log(f"   cadrage intelligent : écritures non lues pour un plan ({type(e).__name__})", "alerte")
    for x in choix:
        if not x.get("cadre"):
            x["suivi"] = suivi
    return suivi


def _bilan_cadrage(c: dict, suivi: dict | None, log) -> None:
    """Résumé du suivi dans la fiche de la vidéo : part des images avec visage, visages conservés (prévu), plans signalés."""
    if not suivi:
        return
    j = [x for x in suivi["journal"] if "erreur" not in x]
    total = sum(x["duree"] for x in j) or 1.0
    avec = [x for x in j if x.get("visage_conserve") is not None]
    poids = sum(x["duree"] * x["part_visage"] for x in avec) or 1.0
    centre = [x for x in avec if x.get("visage_conserve_centre") is not None]
    c["cadrage_intelligent"] = {
        "segments": len(j), "erreurs": len(suivi["journal"]) - len(j),
        "part_visage": round(sum(x["duree"] * x["part_visage"] for x in j) / total, 3),
        "visage_conserve": round(sum(x["duree"] * x["part_visage"] * x["visage_conserve"] for x in avec) / poids, 3) if avec else None,
        "visage_conserve_centre": round(sum(x["duree"] * x["part_visage"] * x["visage_conserve_centre"] for x in centre) / poids, 3) if centre else None,
        "zoom_max": max((x["zoom_max"] for x in j), default=1.0),
        "a_ecarter": [{"source": x["source"], "debut": round(x["depart"] + a, 2), "fin": round(x["depart"] + b, 2), "motif": m}
                      for x in j for a, b, m in x.get("a_ecarter") or []]}
    b = c["cadrage_intelligent"]
    log(f"   cadrage intelligent : visage suivi sur {int(b['part_visage'] * 100)} % des images"
        + (f", conservé {int(b['visage_conserve'] * 100)} %" if b["visage_conserve"] is not None else "")
        + (f" (recadrage centré : {int(b['visage_conserve_centre'] * 100)} %)" if b["visage_conserve_centre"] is not None else "")
        + (f", {len(b['a_ecarter'])} passage(s) signalé(s) à écarter (texte incrusté)" if b["a_ecarter"] else ""),
        "alerte" if b["a_ecarter"] or b["erreurs"] else "info")


def _ouverture_base_validee(c: dict, choix: list[dict], d: float, analyses: dict, sures: dict, corriges: dict, dedans: dict,
                            tous: list, seul, verifier, visage_min: float, log) -> dict | None:
    """Ouverture prise dans la vidéo de base, à un moment validé par le propriétaire (`sures`). None = aucune : rien ne change."""
    from . import ouverture
    base = next((x for x in choix if x.get("origine") == "base" and sures.get(str(x["nom"]).split("#")[0])), None)
    if not base:
        return None
    try:
        duree = float(montage.infos_video(Path(visuels.chemin_plan(base["plan"])))["duree"])
        plan = dict(base["plan"], nom=base["nom"], debut=0.0, duree=duree, origine="artiste")
        neuf = ouverture.choisir([plan], d, visuels.chemin_plan, analyses, None, [(x.get("empreinte") or {}).get("debut") for x in tous],
                                 variantes.empreinte_source, seul, pris=dedans, log=lambda *a: None, exclus=corriges,
                                 visage_min=visage_min, verifier=verifier)
    except Exception as e:  # noqa: BLE001 - base illisible : comme avant
        log(f"   ouverture validée de la base non mesurée ({type(e).__name__})", "alerte")
        return None
    if not neuf or neuf["ouverture"]["identite"] != "confirmee" or neuf["ouverture"]["a_verifier"] \
            or neuf["ouverture"]["visage"] < visage_min:
        return None
    log("   ouverture prise dans la vidéo de base, à un moment validé par le propriétaire")
    return dict(neuf, origine="base")


def _ouvrir_sur_artiste(c: dict, choix: list[dict], params: dict, cfg: dict, qmin: int, faits: list, log) -> list[dict]:
    """31/12 (chantier 4) : le 1er plan montre l'artiste, clairement. Le reste du montage n'est pas touché."""
    from . import artistes_sources, ecritures, ouverture, ouvertures_validees, validation
    if c.get("demo") or not choix or choix[0]["origine"] == "football" or cfg.get("ouverture_artiste", True) is not True:
        return choix
    memes = variantes.meme_son(faits, c["artiste"], c.get("titre_son", ""), c["code"])
    # la 1re image est la miniature du compte : différente aussi des autres sons du même artiste
    tous = [x for x in faits if x.get("artiste") == c["artiste"] and x.get("code") not in (c["code"], params.get("refaire"))
            and not (x.get("essai") or x.get("ecartee") or x.get("remplacee_par"))]
    d = choix[0]["duree"]
    from . import cadrage_intelligent
    regl_ci = cadrage_intelligent.reglage(cfg)
    libre = bool(regl_ci["ouverture_libre"] and choix[0]["origine"] == "base" and not params.get("ouverture_a"))

    def garder_base(gardee: dict | None = None) -> bool:
        """Vidéo fournie par le propriétaire : gardée si une personne s'y voit dès le début (règle d'avant, inchangée)."""
        try:
            p0 = choix[0]["plan"]
            t0 = float(p0.get("debut") or 0) + float(choix[0]["depart"] or 0)
            vue = ouverture.fenetres(gardee or ouverture.analyser(Path(visuels.chemin_plan(p0))), min(d, 1.5), max(0.0, t0 - 0.3), t0 + min(d, 1.5) + 0.3)
            if any(f["net"] for f in vue):
                c["ouverture"] = {"exigee": True, "a_verifier": not vue[0]["seul"], "source": choix[0]["nom"], "visage": vue[0]["taille"],
                                  "seul": vue[0]["seul"], "net": bool(vue[0]["net"]), "identite": "fournie" if vue[0]["seul"] else "a_confirmer",
                                  "motif": "" if vue[0]["seul"] else "confirmer que c'est bien l'artiste sur la première image"}
                return True
        except Exception as e:  # noqa: BLE001
            log(f"   ouverture de la base non mesurée ({type(e).__name__})", "alerte")
        return False
    if choix[0]["origine"] == "base" and not libre and garder_base():
        return choix
    try:
        plans = visuels.filtrer_qualite(visuels.plans_banque(c["artiste"], ["artiste"], titre=c.get("titre_son") or ""), qmin,
                                        lambda *a: None, regles_qualite(params, cfg))
    except visuels.VisuelsRefuses:
        plans = []
    # jamais un moment déjà montré plus loin dans la même vidéo
    dedans = {}
    for x in choix[1:]:
        dedans.setdefault(x["nom"], []).append((float(x["depart"]), float(x["depart"]) + float(x["duree"])))
    for x in tous:
        p0 = (x.get("plans") or [{}])[0]
        if p0.get("nom"):
            dedans.setdefault(p0["nom"], []).append((float(p0.get("depart") or 0) - 2, float(p0.get("depart") or 0) + 5))   # même scène = même miniature
    permis, morceaux_, clips, ann = artistes_sources.contexte(c["artiste"], c.get("titre_son", ""))
    plans = [p for p in plans if not artistes_sources.exclu(artistes_sources.profil_fichier(
        p["nom"].split("#")[0], c["artiste"], clips, morceaux_, ann), permis)]

    decisions = lire(DATA / "decisions.json", {}) or {}
    sures = ouverture.confirmees(clips, decisions)
    # 01/01 : bibliothèque durable des passages validés / corrigés par le propriétaire (mise à jour ici en mémoire seulement :
    # le fichier est écrit par `python -m musique.ouvertures_validees`, au passage du chef d'agence)
    biblio = ouvertures_validees.lire_biblio()
    ouvertures_validees.mettre_a_jour(biblio, clips, decisions, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    for nom_, lot_ in ouvertures_validees.confirmes(biblio, c["artiste"]).items():
        sures.setdefault(nom_, []).extend(lot_)
    corriges = ouvertures_validees.exclus(biblio, c["artiste"])
    try:        # banque d'ouvertures par artiste : passages confirmés / refusés un par un par le propriétaire (fichier absent = rien)
        from . import ouvertures_banque
        banque_ouv = ouvertures_banque.lire_banque()
        for nom_, lot_ in ouvertures_banque.confirmes(banque_ouv, c["artiste"]).items():
            sures.setdefault(nom_, []).extend(lot_)
        for nom_, lot_ in ouvertures_banque.refuses(banque_ouv, c["artiste"]).items():
            corriges.setdefault(nom_, []).extend(lot_)
    except Exception as e:  # noqa: BLE001 - banque illisible : comme si elle était vide
        log(f"   banque d'ouvertures non lue ({type(e).__name__})", "alerte")
    for nom_ in list(sures):        # une correction passe avant une validation du même passage
        sures[nom_] = [(a, b) for a, b in sures[nom_] if not any(a < y and x < b for x, y in corriges.get(nom_, []))]
    officielles = ouverture.officielles(lire(DATA / "medias.json", {}))
    plans = [dict(p, officiel=p["nom"].split("#")[0] in officielles) for p in plans]

    def seul(p, t):
        prof = artistes_sources.profil_fichier(p["nom"].split("#")[0], c["artiste"], clips, morceaux_, ann)
        if prof["artistes"] - {artistes_sources.slug(c["artiste"])} or prof.get("passages"):
            return False
        return any(a - 2 <= t <= b + 2 for a, b in sures.get(p["nom"].split("#")[0], [])) or \
            prof["origine"] == "annotation" and bool(prof["artistes"])
    memoire = DATA / "ouvertures_analyse.json"
    analyses = lire(memoire, {}) or {}
    verifier = None
    if regl_ci["visage_strict"]:          # vérification fine des visages candidats (réglage cadrage_intelligent, coupé par défaut)
        from . import visage_verifie

        def verifier(p, f):
            return visage_verifie.verifier(Path(visuels.chemin_plan(p)), f["depart"], f["centre"] * float(p.get("largeur") or 0) or None,
                                           duree=min(d, visage_verifie.DUREE))
    if libre:
        neuf = _ouverture_libre(c, choix, d, analyses, dedans, corriges, seul, tous, memes, verifier,
                                validation.reglage(cfg, c.get("compte_cible"))["ouverture_visage_min"], log)
        ecrire(memoire, analyses)
        ecrire(TRAVAIL / memoire.name, analyses)
        if neuf:
            return neuf
        if garder_base(analyses.get(choix[0]["nom"])):      # rien de mieux ailleurs dans le clip : règle d'avant
            return choix
    if params.get("ouverture_a"):         # moment choisi à la main : fichier@seconde
        nom, _, t = str(params["ouverture_a"]).rpartition("@")
        t = float(t)
        p = next((p for p in plans if p["nom"].split("#")[0] == nom and float(p.get("debut") or 0) <= t
                  and t + d <= float(p.get("debut") or 0) + float(p.get("duree") or 0)), None)
        base = next((x["plan"] for x in choix if x.get("origine") == "base" and x["nom"] == nom), None)
        if not p and base:                # mode base : moment choisi dans la vidéo de base elle-même (elle n'est pas dans la banque)
            p = dict(base, nom=nom, debut=0.0, duree=float(montage.infos_video(Path(visuels.chemin_plan(base)))["duree"]))
            p = p if t + d <= p["duree"] else None
        if not p or variantes.chevauche(dedans.get(p["nom"], []), t - float(p.get("debut") or 0), d):
            raise RuntimeError(f"ouverture demandée impossible : {params['ouverture_a']} (absente, trop courte ou déjà utilisée)")
        vue = ouverture.a_cet_instant(ouverture.analyser(Path(visuels.chemin_plan(p))), t)
        if not vue:
            raise RuntimeError(f"ouverture demandée : aucun visage assez visible à {t} s dans {nom}")
        c["ouverture"] = {"exigee": True, "a_verifier": not vue["net"], "source": p["nom"], "visage": vue["taille"], "gros_plan": vue["gros_plan"],
                          "seul": vue["seul"], "net": bool(vue["net"]), "choisie": True, "identite": "choisie", "motif": "" if vue["net"] else "vérifier que le visage est assez visible sur la première image"}
        log(f"   ouverture choisie : {nom} à {t} s (visage {vue['taille']})")
        return [{"nom": p["nom"], "plan": dict(p, centre_visage=vue["centre"]), "depart": round(t - float(p.get("debut") or 0), 2),
                 "duree": round(d, 3), "origine": "base" if p.get("origine") == "base" else "artiste"}] + choix[1:]
    neuf = ouverture.choisir(plans, d, visuels.chemin_plan, analyses, variantes.ouvertures(memes),
                             [(x.get("empreinte") or {}).get("debut") for x in tous], variantes.empreinte_source,
                             seul, pris=dedans, log=log, exclus=ecritures.exclus_ouverture(plans, corriges),
                             visage_min=validation.reglage(cfg, c.get("compte_cible"))["ouverture_visage_min"], verifier=verifier)
    if not neuf or neuf["ouverture"]["a_verifier"]:
        # 02/01 : la banque n'a rien de sûr → moments de la vidéo de BASE que le propriétaire a lui-même validés, et seulement
        # eux. Mêmes règles que partout : jamais une image déjà vue en ouverture, jamais un passage remontré dans la vidéo.
        confirmee = _ouverture_base_validee(c, choix, d, analyses, sures, corriges, dedans, tous, seul, verifier,
                                            validation.reglage(cfg, c.get("compte_cible"))["ouverture_visage_min"], log)
        neuf = confirmee or neuf
    ecrire(memoire, analyses)
    ecrire(TRAVAIL / memoire.name, analyses)         # la sauvegarde repart des données à jour : copie gardée à part
    if not neuf:
        c["ouverture"] = {"exigee": True, "a_verifier": True, "epuisee": True, "identite": "a_confirmer",
                          "motif": "aucune image claire et inédite de l'artiste dans sa banque"}
        log("   ouverture : aucune image claire de l'artiste → à vérifier dans Studio", "alerte")
        return choix
    c["ouverture"] = dict(neuf.pop("ouverture"), exigee=True, source=neuf["nom"])
    log(f"   ouverture sur l'artiste : {neuf['nom']} à {neuf['depart']} s"
        + (f" — à vérifier ({c['ouverture']['motif']})" if c["ouverture"]["a_verifier"] else ""))
    return [neuf] + choix[1:]


def _choix_refaire(code: str, source: Path, log, remplacer: str = "", regles: dict | None = None) -> tuple[list[dict], list]:
    """28/12 — correction des paroles : MÊMES plans, mêmes instants, même ordre que la vidéo `code` ; seul le texte
    change (nouveau numéro de série, l'ancienne vidéo n'est jamais écrasée)."""
    from . import banque as bq, football
    ancien = next((x for x in lire(CLIPS, []) if x.get("code") == code), None)
    if not ancien or not ancien.get("plans"):
        raise RuntimeError(f"{code} : plans introuvables, correction impossible sans refaire le montage")
    index = {n: (b, f) for b, fs in bq.lire_index().items() for n, f in fs.items()}
    foot = {p["id"]: p for p in (lire(football.INDEX, {}) or {}).get("passages", [])}
    autres_plans = {}
    if remplacer:                         # conflit d'extraits : seuls ces plans changent, le reste du montage est repris
        from . import registre
        numeros = sorted({int(n) for n in remplacer.split(",")})
        if numeros[0] < 1 or numeros[-1] > len(ancien["plans"]):
            raise RuntimeError(f"{code} : extrait à remplacer hors du montage")
        emp = registre.empreintes_sources(lire(DATA / "medias.json", {}), lire(DATA / "empreintes_sources.json", {}))
        reg = registre.construire(lire(CLIPS, []), lire(DATA / "decisions.json", {}), emp,
                                  None, lire(DATA / "reservations_extraits.json", []), datetime.now(timezone.utc))
        autres_plans = {r["plan"]: r for r in registre.remplacements(ancien["plans"], numeros, reg[code], reg, bq.lire_index(), emp, regles)}
        if len(autres_plans) < len(numeros):
            raise visuels.VisuelsRefuses(f"{len(numeros) - len(autres_plans)} extrait(s) sans remplaçant libre dans la banque")
    choix, segs, t = [], [], 0.0
    for i, p in enumerate(ancien["plans"], 1):
        if i in autres_plans:
            nom = autres_plans[i]["nom"]
            p = {"nom": nom, "depart": autres_plans[i]["depart"], "duree": p["duree"],
                 "origine": "generale" if index[nom][0] == "banque-generale" else "artiste"}
        if p.get("origine") == "base":
            plan = {"chemin": str(source), "nom": source.name}
        elif p.get("origine") == "football" and p.get("passage") in foot:
            f = foot[p["passage"]]
            plan = {"banque": football.BANQUE, "source": f["source"], "nom": f["source"], "debut": f["debut"]}
        elif p.get("origine") == "artiste" and not index.get(p["nom"]):
            plan = {"chemin": str(entrees.recuperer(p["nom"])), "nom": p["nom"]}
        elif p["nom"] in index:
            b, f = index[p["nom"]]
            plan = dict(f, nom=p["nom"], banque=b)
        else:
            raise RuntimeError(f"{code} : extrait {p['nom']} introuvable dans les banques")
        choix.append({"nom": p["nom"], "plan": plan, "depart": p["depart"], "duree": p["duree"],
                      "origine": p.get("origine", ""), **{k: p[k] for k in ("joueur", "action", "passage", "masques", "filtre", "cadre") if p.get(k)}})
        segs.append((round(t, 3), round(t + p["duree"], 3), 0.5))
        t += p["duree"]
    log(f"   correction de {code} : {len(choix)} plans, " + (f"{len(autres_plans)} remplacé(s), le reste à l'identique"
        if autres_plans else "repris à l'identique, seul le texte change"))
    return choix, segs


def _clips_frais() -> list[dict]:
    """clips.json relu depuis le dépôt de données (les montages lancés en même temps ont pu finir avant)."""
    try:
        subprocess.run(["git", "-C", str(DATA.parent), "pull", "-q", "--rebase", "--autostash"], capture_output=True,
                       timeout=60)
    except Exception:  # noqa: BLE001 — sans réseau, la version locale suffit
        pass
    return lire(CLIPS, [])


OUVERTURE_REMPLACEE = 0.5      # s (règle du 28/12 : 0,3 à 0,7 s)


def _corriger_ouverture(c: dict, fini: Path, deja: list[dict], log) -> Path | None:
    """Remplace les ~0,5 premières secondes par un autre moment fort DU MÊME montage (de préférence un plan où
    l'artiste est visible), puis refait seulement l'habillage final (paroles, étalonnage, son inchangés)."""
    r = c["_rendu"]
    d = Path(r["dossier"])
    images, ass, audio = d / "segments" / "images.mp4", d / "texte.ass", d / "passage.wav"
    if not (images.exists() and ass.exists() and audio.exists()):
        return None
    duree = r["segs"][-1][1]
    plans = c.get("plans") or []
    debuts = [s[0] for s in r["segs"]]
    # 31/12 : la miniature corrigée montre toujours l'artiste (jamais une voiture ou un paysage pris plus loin)
    permis = [k for k in range(1, min(len(plans), len(debuts)))
              if not (c.get("ouverture") or {}).get("exigee") or plans[k].get("origine") == "artiste"]
    ordre = sorted(permis,
                   key=lambda k: (plans[k].get("origine") not in ("artiste", "base"), -(r["segs"][k][2] if len(r["segs"][k]) > 2 else 0), k))
    premier_mot = min((m[0] for m in c.get("paroles_mots") or []), default=9.0)
    coupe = round(max(0.3, min(OUVERTURE_REMPLACEE, premier_mot - 0.05)), 2)
    for k in ordre[:4]:
        t = debuts[k] + 0.3
        if t + coupe > duree - 0.5:
            continue
        neuf = d / f"images_ouverture_{k}.mp4"
        sortie = d / f"{fini.stem}_o{k}{fini.suffix}"
        try:
            montage.executer(["ffmpeg", "-y", "-loglevel", "error", "-i", str(images), "-filter_complex",
                              f"[0:v]trim={t:.3f}:{t + coupe:.3f},setpts=PTS-STARTPTS[a];"
                              f"[0:v]trim={coupe:.3f},setpts=PTS-STARTPTS[b];[a][b]concat=n=2:v=1:a=0[v]",
                              "-map", "[v]", *montage.OPTIONS_INTERMEDIAIRES, str(neuf)])
            montage.executer(["ffmpeg", "-y", "-loglevel", "error", "-i", str(neuf), "-i", str(audio),
                              "-filter_complex", f"[0:v]{montage.sous_titres(ass, r['etalonnage'])}[v]", "-map", "[v]",
                              "-map", "1:a", "-t", f"{duree:.3f}",
                              "-af", f"afade=t=out:st={max(duree - 0.4, 0):.2f}:d=0.4",
                              *montage.options_encodage(duree), str(sortie)])
        except Exception as e:  # noqa: BLE001
            log(f"   correction de la miniature impossible ({e})", "alerte")
            return None
        c.pop("meme_debut", None)
        verif = variantes.controler(sortie, duree, c, deja, log)
        if not verif.get("meme_debut"):
            c.update(verif, ouverture_corrigee={"depuis_plan": k, "secondes": coupe})
            log(f"   ✔ miniature corrigée : ouverture ({coupe} s) prise dans le plan {k + 1}, reste du montage inchangé")
            return sortie
        c["meme_debut"] = verif["meme_debut"]
    return None


def _plans_recents(n: int = 4) -> dict:
    """Vidéos lifestyle / extraits utilisés dans les n dernières vidéos QUI EN ONT (nom → nombre), pour varier."""
    compte: dict = {}
    avec = [c for c in lire(CLIPS, []) if any(p.get("origine") != "base" for p in c.get("plans") or [])]
    for c in avec[-n:]:
        for p in c.get("plans") or []:
            if p.get("origine") != "base":
                compte[p["nom"]] = compte.get(p["nom"], 0) + 1
    return compte


def _credit_video(cfg: dict, fiche: dict) -> str:
    """Petit texte en bas de la vidéo (réglage `credit_sur_video`) : "" = rien (choix du 24/11),
    "artiste" = @artiste, ou le nom de la chaîne (ex. "@machaine") quand elle sera créée."""
    v = (cfg.get("credit_sur_video") or "").strip()
    return legende.mention(fiche) if v == "artiste" else v


def _morceau(c: dict) -> dict | None:
    """Fiche du morceau dans la bibliothèque permanente (None si absente ou illisible : le montage continue sans elle)."""
    from . import morceaux
    try:
        return morceaux.lire_base()["morceaux"].get(morceaux.identifiant(c["artiste"], c.get("titre_son", "")))
    except (OSError, ValueError):
        return None


def _paroles_connues(c: dict, verifiees: list[dict] | None) -> list[tuple]:
    """Texte à caler, du plus sûr au moins sûr : corrigé par le propriétaire (dont les horaires ne tiennent pas), puis
    bibliothèque du morceau. Les horaires viennent toujours du même enregistrement, sinon seul le texte sert."""
    from . import morceaux
    if verifiees:
        lignes, bloc = [], []
        for k, w in enumerate(verifiees):
            bloc.append(w["mot"])
            if len(bloc) == 8 or k == len(verifiees) - 1:
                lignes.append({"debut": None, "texte": " ".join(bloc)})
                bloc = []
        connu = [("fichier_paroles", lignes)]
    else:
        connu = []
    return connu + morceaux.textes_classes(_morceau(c), Path(c.get("source") or "").name)


def _autre_passage(c: dict, etat: dict, params: dict, cfg: dict, refuses: list, log) -> bool:
    """Paroles impossibles à caler ici : autre passage du même morceau, libre pour ce compte. Jamais si le passage est imposé."""
    from . import registre
    if c.get("source_passage") in ("impose", "campagne") or c.get("type") in ("impose", "tiktok") or params.get("refaire") \
            or c.get("mode") not in ("son", "lifestyle"):
        return False
    dmin, dmax = duree_bornes(params.get("duree"), cfg)
    emp, autres = _registre(etat, c)
    pris = list(refuses) + [(x["debut"], x["fin"]) for x in etat["candidats"] if x is not c] + (registre.passages_pris(autres) if autres else [])
    neuf = passages.choisir(lire(TRAVAIL / "analyse.json", {}), lire(TRAVAIL / "mots_morceau.json", []), 1, dmin, dmax, deja=pris)
    if not neuf or any(registre.commun(neuf[0]["debut"], neuf[0]["fin"], *x) > 3 for x in refuses):
        return False
    n = neuf[0]
    log(f"   paroles impossibles à caler ici → autre passage du morceau : {mmss(n['debut'])}–{mmss(n['fin'])}", "alerte")
    c.update(debut=n["debut"], fin=n["fin"], duree=round(n["fin"] - n["debut"], 2), score=n["score"], type=n["type"],
             source_passage=n.get("source_passage", "auto"), details=n["details"])
    if emp is not None:
        _reserver(c, emp, log)
    return True


def _relever(c: dict, etat: dict, rapport: dict, signature: dict | None, echec: str = "") -> None:
    """Ce que ce montage a appris du morceau, rejoué sur la bibliothèque à jour au moment de la sauvegarde."""
    from . import controle_montage
    r = next((x for x in etat.setdefault("morceaux", []) if x["code"] == c["code"]), None)
    if r is None:
        r = {"code": c["code"], "artiste": c["artiste"], "titre": c.get("titre_son", ""), "version": Path(c.get("source") or "").name,
             "signature": signature, "textes": [], "passages": [], "moteur": controle_montage.empreinte_moteur()}
        etat["morceaux"].append(r)
    if rapport.get("lignes") and rapport.get("source") in ("lrclib", "lyrics.ovh", "fichier"):
        r["textes"] = [{"source": rapport["source"], "lignes": rapport["lignes"]}]
    r["passages"].append({"debut": c["debut"], "fin": c["fin"], "code": c["code"],
                          "rapport": {k: rapport.get(k) for k in ("methode", "source", "ecart", "accord", "controle", "entendus")}})
    if echec:
        r["suspendre"] = echec


def _refus_avant_montage(c: dict, etat: dict, params: dict, cfg: dict, prevision: dict, essais: list, log) -> bool:
    """Contrôle avant montage refusé pour ce passage. Note le refus dans le relevé du morceau, puis : autre passage
    (True : `c` est déplacé, le calage est à refaire) ou attente de paroles (False : rien n'est monté ; le morceau est
    suspendu avec sa cause, sauf si une autre vidéo du même passage de montage vient de réussir ou s'il s'agit d'une reprise)."""
    from . import avant_montage
    e = avant_montage.essai(c, prevision)
    essais.append(e)
    etat.setdefault("paroles_refusees", []).append(e)
    log(f"   contrôle avant montage : {' ; '.join(prevision['motifs'][:3])}", "alerte")
    releve = next((x for x in etat.get("morceaux") or [] if x["code"] == c["code"]), None)
    if releve and releve["passages"]:
        releve["passages"][-1]["rapport"]["refus"] = e
    pre = avant_montage.reglage(cfg)
    limite = dict(pre, passages_max=1) if etat.get("paroles_en_attente") else pre     # morceau déjà en attente : pas d'autre recherche
    deja = [(x["debut"], x["fin"]) for x in etat["paroles_refusees"]]
    if avant_montage.suite(prevision, essais, limite, True) == "autre_passage" and _autre_passage(c, etat, params, cfg, deja, log):
        return True
    motif = avant_montage.motif_attente(essais)
    reussi = any(x.get("source") == c.get("source") and x.get("texte") in ("tout", "paroles") and not x.get("essai") for x in etat["prets"])
    if releve and not reussi and not params.get("refaire"):
        releve["suspendre"], releve["cause"] = motif, e["cause"]
        etat["paroles_en_attente"] = {"cause": e["cause"], "du_morceau": prevision["du_morceau"], "motif": motif}
    return False


def monter_un(c: dict, params: dict, cfg: dict, etat: dict, log, essais: list | None = None) -> Path:
    fiche = artiste(cfg, c["artiste"])
    source = Path(c["source_fichier"])
    analyse = lire(TRAVAIL / "analyse.json", {})
    d = TRAVAIL / c["id"]
    d.mkdir(parents=True, exist_ok=True)
    duree = c["fin"] - c["debut"]
    audio_p = montage.extraire_audio(source, d / "passage.wav", c["debut"], duree)

    # Texte
    mots = []
    if c["texte"] in ("tout", "paroles"):
        f_paroles = None
        # 01/01 : contrôle AVANT montage (coupé par défaut). Seuils = ceux de la validation du compte de destination.
        from . import avant_montage, validation
        a_prevoir = avant_montage.reglage(cfg)["actif"] and not (c.get("demo") or params.get("essai") or params.get("identite"))
        seuils = validation.reglage(cfg, params.get("compte") or None) if a_prevoir else None
        essais = list(essais or [])
        ecoute_auto = False                   # paroles trouvées et calées par le moteur (pas un texte validé mot à mot)
        # paroles déjà notées pour ce son (réglage `paroles_par_son` : fichier du son → fichier de paroles)
        if not params.get("paroles"):
            connu = (cfg.get("paroles_par_son") or {}).get(Path(c.get("source", "")).name)
            if connu:
                params = dict(params, paroles=connu)
                log(f"   paroles de ce son déjà notées : {connu}")
        if params.get("paroles"):
            try:
                f_paroles = entrees.recuperer(params["paroles"])
            except Exception as e:
                log(f"   fichier de paroles introuvable ({e}) : transcription Whisper", "alerte")
        from . import paroles_verifiees as pv
        k_par = pv.cle(c["artiste"], c.get("titre_son", ""), Path(c.get("source", "")).name)
        verifiees = None if (c.get("demo") or params.get("paroles_exactes")) else \
            pv.mots_valides(k_par, c["debut"], c["fin"])
        # 31/12 (chantier 4) : un texte validé dont les horaires sont entassés garde ses MOTS ; seul le calage est refait
        a_recaler = None
        if verifiees and paroles.calage.controler(verifiees, duree)["etat"] == "defectueux":
            a_recaler, verifiees = verifiees, None
            log("   paroles validées, mais horaires défectueux : même texte, recalage sur la voix", "alerte")
        if verifiees:
            # 28/12 : paroles déjà VÉRIFIÉES par le propriétaire pour ce morceau (même fichier son) : réutilisées
            mots, origine, langue = verifiees, "paroles_verifiees", "fr"
            log(f"   paroles vérifiées réutilisées ({len(mots)} mots, bibliothèque)")
        elif c.get("demo"):
            mots = [{"debut": 0.8 + 0.6 * i, "fin": 1.3 + 0.6 * i, "mot": m, "phrase": i % 4 == 0}
                    for i, m in enumerate("ceci est un test du mode démo sans paroles réelles".split())]
            origine, langue = "demo", "fr"
        elif params.get("paroles_exactes") and f_paroles:
            # .lrc mot à mot déjà calé à la main (ex. relevé sur une vidéo de référence) : horaires pris TELS QUELS
            lig = [x for x in paroles.lire_paroles(f_paroles) if x["debut"] is not None]
            mots = []
            for i, x in enumerate(lig):
                suiv = lig[i + 1]["debut"] if i + 1 < len(lig) else x["debut"] + 0.6
                bouts = x["texte"].split()
                pas = max(0.05, min(suiv - x["debut"], 1.2) / len(bouts))
                for j, m in enumerate(bouts):
                    a = x["debut"] + j * pas - c["debut"]
                    if a >= 0:
                        mots.append({"debut": a, "fin": a + pas, "mot": m, "phrase": i == 0 and j == 0})
            origine, langue = "fichier_mot_a_mot", "fr"
            log(f"   paroles mot à mot prises telles quelles ({len(mots)} mots)")
        else:
            rapport, refuses, ecoute_auto = {}, [(e["debut"], e["fin"]) for e in etat.get("paroles_refusees") or []], True
            from . import morceaux
            try:
                signature = morceaux.signature(source)
            except Exception:  # noqa: BLE001
                signature = None
            while True:
                try:
                    connues = None if f_paroles else _paroles_connues(c, a_recaler)
                    mots, langue, origine = paroles.paroles_passage(
                        audio_p, d, cfg, f_paroles, c["debut"], log=log, fiche=fiche, titre=c.get("titre_son", ""),
                        rapide=bool(params.get("rapide")), rapport=rapport,
                        lignes_connues=connues,
                        duree_morceau=(signature or {}).get("duree"), accord_vise=seuils["accord_min"] if seuils else None)
                    _relever(c, etat, rapport, signature)
                    break
                except paroles.ParolesDefectueuses as e:
                    refuses.append((c["debut"], c["fin"]))
                    ok = len(refuses) < 3 and _autre_passage(c, etat, params, cfg, refuses, log)
                    _relever(dict(c, debut=refuses[-1][0], fin=refuses[-1][1]), etat, rapport, signature,
                             "" if ok or params.get("essai") or params.get("refaire") else f"paroles impossibles à caler ({len(refuses)} passage(s) essayé(s))")
                    if not ok:
                        raise RuntimeError(f"paroles non synchronisables ({e}) : vidéo non montée") from e
                    duree, a_recaler, rapport = c["fin"] - c["debut"], None, {}
                    audio_p = montage.extraire_audio(source, d / "passage.wav", c["debut"], duree)
            c["calage"] = {k: rapport.get(k) for k in ("methode", "ecart", "accord", "source")}
            decal = float(params.get("decalage_paroles") or 0)  # + = paroles affichées plus tard
            if decal:
                for w in mots:
                    w["debut"] = max(0.0, w["debut"] + decal)
                    w["fin"] = max(w["debut"] + 0.05, w["fin"] + decal)
                log(f"   paroles décalées de {decal:+.2f} s")
        if not verifiees and not c.get("demo") and mots:
            try:
                pv.enregistrer_auto(k_par, c["debut"], mots, origine)
                c["paroles_auto"] = {"cle": k_par, "debut": c["debut"], "origine": origine,
                                     "mots": [{k: w.get(k) for k in ("debut", "fin", "mot", "confiance")} for w in mots]}
            except Exception as e:  # noqa: BLE001
                log(f"   bibliothèque de paroles non mise à jour ({e})", "alerte")
        c["paroles_cle"] = k_par
        # ÉTAPE 4 (23/12) : confiance mot par mot ; seuls les mots sûrs sont écrits, jamais de mot inventé
        if not any("confiance" in w for w in mots):
            mots = paroles.filtrer_confiance(mots, origine, cfg, log)
        if not verifiees and not c.get("demo") and not params.get("paroles_exactes"):
            mots = pv.appliquer_zones(k_par, c["debut"], c["fin"], mots)
        bil = paroles.bilan(mots)
        mots = paroles.affiches(mots)
        c.update(paroles_source=origine, langue=langue, paroles=" ".join(w["mot"] for w in mots),
                 paroles_mots=[[round(w["debut"], 2), w["mot"]] for w in mots],  # mot par mot (pour vérifier)
                 paroles_confiance=bil["score"], paroles_niveaux=bil["niveaux"],
                 paroles_douteux=bil["mots_douteux"], paroles_a_verifier=bil["a_verifier"])
        log(f"   paroles : {len(mots)} mot(s) ({origine}{', ' + langue if langue else ''}), confiance {bil['score']} %"
            + (" — à vérifier dans la salle" if bil["a_verifier"] else ""))
        if not c.get("demo"):
            # contrôle AVANT le montage : ce qui sera réellement affiché, comparé à ce qui est chanté
            ecoute = locals().get("rapport", {}) or {}
            ctl = c["controle_paroles"] = paroles.calage.controler(mots, duree, ecoute.get("entendus") or [], ecoute.get("voix"))
            c["controle_paroles"]["niveau"] = {"defectueux": "rouge", "avertissement": "orange"}.get(ctl["etat"], "orange" if bil["a_verifier"] else "vert")
            if ctl["etat"] == "defectueux":
                raise RuntimeError("paroles défectueuses avant montage : " + " ; ".join(x["detail"] for x in ctl["anomalies"]))
            if a_prevoir and ecoute_auto:
                # mêmes définitions que la validation : une vidéo promise au rouge pour ses paroles n'est pas montée
                prev = avant_montage.prevoir(dict(c, duree=duree), seuils, mots, ecoute.get("entendus"),
                                             texte_connu=bool(f_paroles or connues))
                c["prevision_paroles"] = {k: prev[k] for k in ("ok", "motifs", "avertissements", "cause", "mesures")}
                if not prev["ok"]:
                    if _refus_avant_montage(c, etat, params, cfg, prev, essais, log):
                        return monter_un(c, params, cfg, etat, log, essais)      # autre passage : écoute et calage refaits
                    raise RuntimeError("paroles non conformes avant montage, vidéo non montée — " + avant_montage.motif_attente(essais))
    # en mise en page react, le haut est le visage du streamer : pas d'accroche sauf si demandée exprès
    style = (cfg.get("styles_paroles") or {}).get(c["mode"], "neon" if c["mode"] in ("lifestyle", "base") else "karaoke")
    # react (visage du streamer en haut) et style néon (comme l'exemple) : pas d'accroche sauf demandée exprès
    sans_accroche_auto = c["mode"] == "react" or style == "neon"
    avec_accroche = ("accroche", "perso") if sans_accroche_auto else ("tout", "accroche", "perso")
    c["accroche"] = (c["texte_perso"] if c["texte"] == "perso" else legende.choisir_accroche(c, cfg)) \
        if c["texte"] in avec_accroche else ""
    texte.INTENSITE = c.get("intensite") or cfg.get("neon_intensite", "normal")
    # 27/12 : identité visuelle du COMPTE de destination (connu avant le montage). Profil « orange_kinetic »
    # (@clipsgamebybon1) seulement si activé, ou demandé exprès (--identite) pour un essai ; sinon style habituel.
    ident = identite_du_compte(cfg, params.get("compte", ""), params.get("identite", ""))
    if ident.get("bloque"):            # 02/01 : plus jamais de rose par défaut pour un compte sans identité active
        raise RuntimeError(ident["bloque"])
    texte.IDENTITE, texte.ENERGIE = {}, None
    style_note = ""
    if c["mode"] != "react" and ident.get("profil") in ("orange_kinetic", "neon_rouge"):
        style = ident["profil"]
        texte.IDENTITE = {k: v for k, v in ident.items() if k not in ("profil", "actif")}
        texte.ENERGIE = energie_voix(audio_p)
    elif c["mode"] != "react" and ident.get("profil") == "neon_bleu":
        # 02/01 : écriture bleue = le moteur de l'orange A6, mêmes réglages, seules les quatre couleurs changent
        from . import bleu_a6
        style, style_note = "neon_rouge", bleu_a6.PROFIL
        texte.IDENTITE = bleu_a6.identite(ident.get("teinte") or bleu_a6.TEINTE_RETENUE)
        texte.ENERGIE = energie_voix(audio_p)
        c["teinte"] = ident.get("teinte") or bleu_a6.TEINTE_RETENUE
    c["compte_cible"] = params.get("compte", "") or c.get("compte_cible", "")
    c["identite"] = ident.get("profil", "calligraphie_rose")
    for k in ("demande", "variante"):      # 28/12 : traçabilité des variantes (identifiant unique de la demande)
        if params.get(k):
            c[k] = params[k]
    if params.get("essai") or params.get("identite"):
        c["essai"] = True          # démonstration : visible dans la salle, jamais planifiée ni publiée
    montage.TEXTE_FACTEUR = 2 if int(cfg.get("texte_superechantillonnage", 2) or 1) >= 2 else 1
    visuels.FAVORIS = [str(f).lower() for f in cfg.get("lifestyle_favoris", [])]
    glow, masque_ass = "", None            # interrupteur rose (OFF par défaut) ; renseigné plus bas si activé
    if c["mode"] == "react":
        ass = texte.fichier_ass(d / "texte.ass", duree, c["accroche"], _credit_video(cfg, fiche), mots,
                                y_paroles=react.Y_PAROLES_REACT, y_credit=react.Y_CREDIT_REACT)
    else:
        # style des paroles par mode (réglage styles_paroles) : karaoké jaune en bas, ou « deux couleurs » au milieu
        c["style_paroles"] = style_note or style
        couleurs = (cfg.get("couleurs_neon") or ["#FFFFFF", "#81D8D0"]) if style == "neon" else \
            (cfg.get("couleurs_paroles") or ["#FFFFFF", "#33B5FF", "#0B3D91"])
        ass = texte.fichier_ass(d / "texte.ass", duree, c["accroche"], _credit_video(cfg, fiche), mots,
                                style_paroles=style, couleurs=tuple(couleurs),
                                y_credit=(1920 - 320 - 60) if style == "neon" else None)
        # Interrupteur rose (cfg rose_moteur == "codex", OFF par défaut) : masque net des lettres pour le
        # glow NumPy ROSE_BPLUS_CODEX_MASTER_V1. Ne concerne que le profil calligraphie_rose (@clipgamebybon4).
        if (cfg.get("rose_moteur") == "codex" and c["identite"] == "calligraphie_rose"
                and texte.INTENSITE == "calligraphie"):
            texte.CALLI_MASQUE_SEUL = True
            try:
                masque_ass = texte.fichier_ass(d / "texte_masque.ass", duree, c["accroche"],
                                               _credit_video(cfg, fiche), mots,
                                               style_paroles=style, couleurs=tuple(couleurs))
                glow = "codex"
            finally:
                texte.CALLI_MASQUE_SEUL = False

    fichier = d / f"{c['code']}_{c['artiste']}_{slug(c['titre_son'] or 'son', 16)}.mp4"
    if c["mode"] in ("clip", "video"):
        traj = None
        try:
            t = cadrage.trajectoire(source, c["debut"], duree)
            c["cadrage"] = {"taux_visages": t["taux_visages"], "plans": len(t["plans"]) + 1}
            if t["taux_visages"] >= cfg.get("taux_visages_min", 0.25):
                traj = t
                log(f"   cadrage : visage suivi ({int(t['taux_visages'] * 100)} % des images, "
                    f"{len(t['plans']) + 1} plan(s))")
            else:
                log(f"   cadrage : peu de visages ({int(t['taux_visages'] * 100)} %) → vidéo centrée sur fond flou")
        except Exception as e:
            log(f"   cadrage impossible ({e}) → fond flou", "alerte")
        c["mise_en_page"] = "suivi_visage" if traj else "flou"
        cmd = cadrage.commandes(traj, d / "cadrage.txt") if traj else None
        filtre = (cadrage.filtre(traj, cmd, "[0:v]", "[cadre]")
                  + f";[cadre]{montage.sous_titres(ass)}[v]")
        montage.executer(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{c['debut']:.3f}", "-i", str(source),
                          "-t", f"{duree:.3f}", "-filter_complex", filtre, "-map", "[v]", "-map", "0:a",
                          "-af", f"afade=t=in:d=0.08,afade=t=out:st={max(duree - 0.4, 0):.2f}:d=0.4",
                          *montage.options_encodage(duree), str(fichier)])
        c["visuels_source"] = "clip_artiste" if c["mode"] == "clip" else "video_fournie"
    else:
        # mode base : une coupe à chaque mesure (rythme de l'exemple) ; sinon 2 mesures max
        segs = montage_beat.coupes(analyse, c["debut"], c["fin"], pas_max=1 if c["mode"] == "base" else 2)
        if params.get("sur_temps") and len(segs) > 1 and segs[0][1] - segs[0][0] < 1.0:
            segs[:2] = [(segs[0][0], segs[1][1], segs[1][2])]      # passage calé sur un temps : jamais un 1er plan trop court
        qmin = params.get("qualite_min")
        qmin = int(qmin if qmin not in (None, "") else cfg.get("qualite_min_px", 720))
        for essai in range(4):
            emp, autres = _registre(etat, c)       # extraits de l'autre compte, relus juste avant de choisir
            if params.get("refaire") and not params.get("images_neuves"):
                choix, segs = _choix_refaire(params["refaire"], source, log, params.get("remplacer_plans") or "", regles_qualite(params, cfg))
                if params.get("ouverture_artiste"):     # correction demandée : seul le 1er plan change
                    choix = _ouvrir_sur_artiste(c, choix, params, cfg, qmin, lire(CLIPS, []) + etat.get("prets", []), log)
                c["corrige_de"] = params["refaire"]
            elif params.get("football"):
                choix, segs = _choix_football(c, params, cfg, source, segs, mots, duree, etat, log, analyse.get("beats"), autres, emp)
            elif c["mode"] == "base":
                choix = _choix_base(c, source, segs, params, cfg, fiche, qmin, log, mots,
                                    lire(CLIPS, []) + etat.get("prets", []), autres, emp)
                choix = _ouvrir_sur_artiste(c, choix, params, cfg, qmin, lire(CLIPS, []) + etat.get("prets", []), log)
            else:
                faits = lire(CLIPS, []) + etat.get("prets", [])
                choix = _choix_son(c, params, cfg, fiche, segs, qmin, mots, faits, log, autres, emp)
                if params.get("refaire"):
                    c["corrige_de"] = params["refaire"]
                choix = _ouvrir_sur_artiste(c, choix, params, cfg, qmin, faits, log)
            c["plans"] = _plans_du_choix(choix)
            if params.get("refaire") and params.get("remplacer_plans") and not params.get("images_neuves") and emp is not None:
                # 01/01 : les extraits neufs sont réservés aussi, sinon deux remplacements lancés ensemble prennent les mêmes
                c.pop("reservation_absente", None)
                pris_ailleurs = _reserver(c, emp, log, [int(n) - 1 for n in params["remplacer_plans"].split(",")])
                if c.get("reservation_absente"):
                    raise visuels.VisuelsRefuses("extraits non réservés : remplacement à relancer")
                if not pris_ailleurs:
                    break
                if essai == 3:
                    raise visuels.VisuelsRefuses("extraits pris par d'autres montages en cours : remplacement à relancer")
                log(f"   extraits pris entre-temps par un autre montage : nouveau choix ({essai + 1})")
                continue
            if emp is None or c.get("passage_partage") or c.get("images_partagees") or params.get("refaire") and not params.get("images_neuves"):
                break                              # rien à réserver, ou versions déjà réservées à des jours différents
            if not _reserver(c, emp, log):
                break
            log(f"   extraits pris entre-temps par l'autre compte : nouveau choix ({essai + 1})")
        chemins = [visuels.chemin_plan(x["plan"]) for x in choix]
        suivi_cadrage = _suivi_cadrage(choix, cfg, log)          # None tant que `cadrage_intelligent.actif` n'est pas true
        c["visuels_source"] = choix[0]["origine"] if choix else ""
        c["plans"] = [{"nom": x["nom"], "depart": x["depart"], "duree": x["duree"], "origine": x["origine"],
                       "debut_source": round(float((x.get("plan") or {}).get("debut") or 0) + float(x["depart"] or 0), 3),
                       **{k: x[k] for k in ("joueur", "action", "passage", "masques", "filtre", "action_complete", "cadre", "ouverture_libre") if x.get(k)},
                       **{k: x["plan"][k] for k in ("univers", "serie") if (x.get("plan") or {}).get(k)}} for x in choix]
        credits = sorted({x["plan"].get("credit") for x in choix if x["plan"].get("credit")})
        if credits:
            c["credits_visuels"] = credits
        c["sources_visuels"] = sorted({x["origine"] for x in choix})
        log(f"   montage sur le beat : {len(segs)} plan(s) ({c['visuels_source']})")
        if c["mode"] == "react":
            if c.get("demo"):
                r = {"nom": "react_demo.mp4", "chemin": str(montage.demo_video(TRAVAIL / "react_demo.mp4", 30, "smptehdbars")),
                     "duree": 30.0, "streamer": "streamer_demo", "origine": "reacts"}
            else:
                reacts = visuels.plans_banque(fiche["cle"], ["reacts"])
                r = react.choisir_react(reacts, duree, c["id"], params.get("react", ""))
            r_chemin = visuels.chemin_plan(r)
            r_depart = round(max(0.0, min(r.get("duree", duree) - duree - 0.5, r.get("duree", duree) * 0.2)), 2)
            cadre = react.cadre_camera(r_chemin, r_depart, duree)
            bas = montage_beat.images_sur_le_beat(choix, chemins, segs, d / "segments", cfg.get("zooms", True),
                                                  montage.LARGEUR, react.H_BAS,
                                                  fondu=float(cfg.get("transition_fondu", 0) or 0))
            react.monter(r_chemin, r_depart, cadre, bas, audio_p, ass, duree, fichier)
            credit = f"react @{r.get('streamer') or '?'}"
            c["react"] = {"nom": r["nom"], "streamer": r.get("streamer"), "depart": r_depart,
                          "camera_trouvee": bool(cadre)}
            c["credits_visuels"] = sorted(set(c.get("credits_visuels", [])) | {credit})
            log(f"   react : {r['nom']} ({credit}, " + ("caméra du streamer trouvée" if cadre else
                "pas de caméra fixe : react entier recadré") + ")")
        else:
            etal = c.get("etalonnage") or (cfg.get("etalonnage") or {}).get(c["mode"], "sombre" if style == "neon" else "")
            montage_beat.monter(choix, chemins, segs, audio_p, ass, fichier, d / "segments",
                                zoom=cfg.get("zooms", True), fondu=float(cfg.get("transition_fondu", 0) or 0),
                                etalonnage=etal, glow=glow, masque_ass=masque_ass)
            c["_rendu"] = {"dossier": str(d), "etalonnage": etal, "segs": [list(x) for x in segs]}
        _bilan_cadrage(c, suivi_cadrage, log)
    return fichier


def _controle_typo(c: dict, cfg: dict, fini) -> None:
    """P1 : contrôle typo au moment du rendu. Compare le style RÉELLEMENT appliqué à la
    référence du compte (@clipgamebybon4 = rose M0176, @clipsgamebybon1 = orange A6) et attache
    la preuve + le diagnostic au clip. Gardé : ne doit jamais faire échouer un montage.
    `rendu_verifie=False` tant que le contrôle visuel après compression n'est pas fait → jamais
    déclaré conforme sur les seuls paramètres (règle du propriétaire)."""
    if not (cfg.get("controle_typo") or {}).get("auto"):
        return
    try:
        from . import controle_typo
        compte = (c.get("compte_cible") or "").lower().lstrip("@")
        ref = controle_typo.reference_du_compte(compte, cfg)      # d'après l'identité du compte dans les réglages
        if not ref:
            c["typo_diag"] = "COMPTE_A_VERIFIER"
            return
        profil = c.get("identite")
        if profil in ("neon_rouge", "orange_kinetic"):          # style orange réellement appliqué
            reglage = {"reference": ref, "coeur": "#FF4D00", "halos": 2,
                       "animation": [107, 100, 80], "centre": True, "lettre_bord": 1.6}
        elif profil == "neon_bleu":                              # style bleu réellement appliqué (teinte notée au rendu)
            from . import bleu_a6
            reglage = {"reference": c.get("teinte") or "", "coeur": (bleu_a6.TEINTES.get(c.get("teinte")) or {}).get("coeur"),
                       "halos": 2, "animation": [107, 100, 80], "centre": True, "lettre_bord": 1.6}
        elif profil == "calligraphie_rose":                      # style rose réellement appliqué
            from .texte import PROFIL_CALLI_ROSE_MASTER as P     # SOURCE UNIQUE du profil MASTER
            reglage = {"reference": ref, "police": P["police"], "couleur": P["couleur"],
                       "halo": P["halo"], "mots": P["mots"], "centre": True,
                       "lettre_bord": P["lettre_bord"], "export_cible_rgb": list(P["export_cible_rgb"])}
        else:
            c["typo_diag"] = "A_VERIFIER"
            return
        largeur = c.get("largeur_texte") or (660 if ref == "M0176" else 820)
        # VÉRIFICATION RÉELLE après export (profil rose) : mesure le cœur des lettres dans le FICHIER
        # (masque ASS), rendu_verifie=True seulement si la couleur est effectivement conforme à M0176.
        rendu_verifie = False
        if profil == "calligraphie_rose":
            ass = Path(fini).parent / "texte.ass"
            ok, detail = controle_typo.verifier_couleur_apres_export(fini, ass, reference=ref)
            rendu_verifie = ok
            c["controle_couleur"] = detail
        preuve, diag = controle_typo.controler_rendu(
            compte, reglage, fini, largeur, test_reference=bool(c.get("essai")),
            rendu_verifie=rendu_verifie)
        if preuve is not None:
            c["preuve_typo"] = preuve
        c["typo_diag"] = diag
    except Exception:
        pass   # jamais bloquant pour un montage


def etape_montage() -> None:
    etat = charger_etat()
    etat["etape"] = "montage"
    log = Journal(etat)
    cfg = reglages()
    params = etat.get("params", {})
    import time
    debut = time.time()
    budget = cfg.get("budget_montage_minutes", 50) * 60
    reserver_passages(etat, params, cfg, log)
    dmin, _ = duree_bornes(params.get("duree"), cfg)
    for i, c in enumerate(etat["candidats"]):
        if time.time() - debut > budget:
            log(f"Temps de montage dépassé : {len(etat['candidats']) - i} passage(s) non monté(s)", "alerte")
            break
        try:
            log(f"[{i + 1}/{len(etat['candidats'])}] {c['artiste_nom']} — {mmss(c['debut'])} → {mmss(c['fin'])}")
            attente = etat.get("paroles_en_attente") or {}
            if attente.get("du_morceau") and c.get("texte") in ("tout", "paroles") and not c.get("demo"):
                # le défaut tient au morceau entier (ex. aucun texte de référence) : inutile de réécouter chaque variante
                raise RuntimeError("paroles non conformes avant montage, vidéo non montée — " + attente["motif"])
            fini = monter_un(c, params, cfg, etat, log)
            pb = controles.son_et_duree(fini, min(dmin, c["duree"]) if c.get("type") in ("impose", "tiktok") else dmin)
            if pb:
                raise RuntimeError("contrôle échoué : " + " ; ".join(pb))
            c["silence_max"] = round(montage.plus_long_silence(fini), 1)
            c.update(controles.nudite(fini, log))
            fiche = artiste(cfg, c["artiste"])
            c["legende"] = legende.legende(c, fiche, cfg)
            c.update(fichier=fini.name, chemin=str(fini), duree=round(montage.duree_video(fini), 1),
                     taille_mo=round(fini.stat().st_size / 1e6, 2), format="1080x1920")
            _controle_typo(c, cfg, fini)   # P1 : preuve + diagnostic typo attachés au rendu
            # vidéos vraiment différentes (étape 2, 23/12) : empreinte + comparaison avec le même son
            # 28/12 : vidéos du même son terminées ENTRE-TEMPS (montages en parallèle) relues avant le contrôle
            deja_faits = [x for x in _clips_frais() + etat["prets"] if not x.get("essai")]
            remplacees = variantes.lignee(c, deja_faits)       # jamais comparée aux versions qu'elle remplace
            deja_faits = [x for x in deja_faits if x.get("code") not in remplacees]
            c.update(variantes.controler(fini, c["duree"], c, deja_faits, log))
            if strategie_prod.active("reutilisation") and not c.get("quasi_doublon"):
                # 02/01 : même passage musical que n'importe quelle vidéo déjà faite → 80 % de plans différents, quel que soit le mode
                from . import registre
                memes = [x for x in variantes.meme_son(deja_faits, c["artiste"], c.get("titre_son", ""), c["code"])
                         if _meme_passage(c, x) and x.get("plans") and not (x.get("ecartee") or x.get("remplacee_par"))]
                if trop := _trop_proche(c, memes, registre.empreintes_sources(lire(DATA / "medias.json", {}),
                                                                              lire(DATA / "empreintes_sources.json", {}))):
                    c["quasi_doublon"], c["ressemblance"] = trop[0], round(trop[1], 2)
            if c.get("meme_debut") and c.get("_rendu"):
                # miniature en double : on remplace SEULEMENT l'ouverture (≈ 0,5 s), le reste du montage est gardé
                fini = _corriger_ouverture(c, fini, deja_faits, log) or fini
                c.update(fichier=fini.name, chemin=str(fini), taille_mo=round(fini.stat().st_size / 1e6, 2))
                if c.get("ouverture_corrigee") and (c.get("ouverture") or {}).get("exigee"):
                    # 01/01 : la première image n'est plus celle qui a été mesurée → jamais acceptée sans le propriétaire
                    c["ouverture"].update(a_verifier=True, identite="a_confirmer",
                                          motif="miniature remplacée après le montage : confirmer la première image")
            rendu = c.pop("_rendu", None) or {}
            if not c.get("demo") and c["mode"] != "react":
                # contrôle du fichier RÉELLEMENT exporté, après un éventuel changement de miniature
                from . import controle_export
                try:
                    x = c["controle_export"] = controle_export.controler(
                        fini, c, Path(rendu["dossier"]) / "passage.wav" if rendu.get("dossier") else None,
                        entendus=next((p["rapport"].get("entendus") for m in etat.get("morceaux") or [] if m["code"] == c["code"]
                                       for p in reversed(m["passages"])), None))
                    for m in x["motifs"] + x["avertissements"]:
                        log(f"   contrôle du fichier exporté : {m}", "alerte")
                    if "artiste non confirmé sur les premières images" in x["avertissements"]:
                        c["ouverture"].update(a_verifier=True, identite="a_confirmer",
                                              motif="artiste non confirmé sur les premières images de l'export")
                except Exception as e:  # noqa: BLE001
                    c["controle_export"] = {"ok": None, "motifs": [], "avertissements": [f"contrôle impossible ({type(e).__name__})"]}
            emp, autres = _registre(etat, c)      # contrôle APRÈS montage : ce qui reste commun impose un autre jour
            if autres:
                from . import registre
                f_ = registre.fiche(c, {}, emp)
                communs = {a["code"]: cols for a in autres if (cols := registre.collisions(f_, a))}
                if communs:
                    c["collisions_comptes"] = {k: registre.correction(v, f_["impose"]) for k, v in communs.items()}
                    log(f"   extraits communs avec {', '.join(communs)} (autre compte) : jamais publiées le même jour", "alerte")
            c["duree_libre"] = bool(params.get("duree_libre"))
            qc = controles.avant_salle(c, cfg)
            c["controle_qualite"] = qc
            if not qc["ok"]:
                # ÉCARTÉE : gardée (numéro jamais réutilisé) mais jamais montrée ni programmée ; une autre sera relancée
                c["ecartee"] = True
                log(f"   ✘ écartée par le contrôle qualité : {' ; '.join(qc['motifs'])}", "alerte")
            etat["prets"].append(c)
            log(f"   ✔ prêt : {fini.name} ({c['taille_mo']} Mo) — légende : {c['legende']}")
        except Exception as e:
            etat["erreurs"] += 1
            log(f"   ✘ échec : {e}", "erreur")
        etat["progression"] = {"fait": i + 1, "total": len(etat["candidats"])}
        sauver_etat(etat)


# ---------------------------------------------------------------- étape 3 : envoi
def etape_envoi() -> None:
    etat = charger_etat()
    etat["etape"] = "envoi"
    log = Journal(etat)
    if not etat["prets"]:
        log("Aucun clip à envoyer")
        sauver_etat(etat)
        return
    if sur_github() and not etat.get("demo"):
        tag = "clips-" + datetime.now(timezone.utc).strftime("%Y-%m")
        if subprocess.run(["gh", "release", "view", tag], capture_output=True).returncode != 0:
            subprocess.run(["gh", "release", "create", tag, "--title", f"Clips musique {tag[6:]}",
                            "--notes", "Clips générés automatiquement."], check=True, capture_output=True)
        for c in etat["prets"]:
            # sans --clobber : un master déjà en ligne n'est jamais écrasé (31/12)
            subprocess.run(["gh", "release", "upload", tag, c["chemin"]], check=True, capture_output=True)
            c["video"] = {"type": "release", "tag": tag, "nom": c["fichier"]}
            log(f"Envoyé sur GitHub : {c['fichier']}")
            from . import affiches          # 1re image en petit pour l'application ; un échec ne touche jamais le montage
            affiches.pour_clip(c, c["chemin"], log)
    else:
        SORTIE.mkdir(exist_ok=True)
        for c in etat["prets"]:
            shutil.copy2(c["chemin"], SORTIE / c["fichier"])
            c["video"] = {"type": "local", "chemin": f"sortie/{c['fichier']}"}
        log(f"{len(etat['prets'])} clip(s) copié(s) dans sortie/")
    sauver_etat(etat)


# ---------------------------------------------------------------- étape 4 : sauvegarde
def etape_sauvegarde() -> None:
    etat = charger_etat()
    etat["etape"] = "sauvegarde"
    log = Journal(etat)
    cfg = reglages()
    if etat.get("demo"):
        log(f"Mode démo : {len(etat['prets'])} clip(s) dans sortie/, rien n'est enregistré dans data/")
        return
    clips = lire(CLIPS, [])
    statut = "approuve" if cfg.get("auto_approuver") else "en_attente"
    numero = max([int(str(x.get("code", "M0"))[1:] or 0) for x in clips] + [0])
    _garder_morceaux(etat, log)
    _garder_ouvertures()
    _garder_paroles(etat, log)          # avant l'écriture des fiches : le relevé brut n'y reste pas
    for c in etat["prets"]:
        if not c.get("code") or any(x.get("code") == c["code"] and x["id"] != c["id"] for x in clips):
            numero += 1
            c["code"] = f"{PREFIXE_CODE}{numero:04d}"
        if (cfg.get("agence") or {}).get("controle_paroles_v4") is True and c.get("texte") in ("tout", "paroles"):
            from . import paroles_verifiees as pv
            c["controle_paroles_v4"] = True         # la vidéo sera recomparée à la bibliothèque juste avant l'envoi
            if pv.motif(c):
                c["paroles_a_verifier"] = c["revision_paroles_requise"] = True
        c["statut"] = "en_attente" if c.get("revision_paroles_requise") else statut
        c["traite_le"] = maintenant()
        for k in ("chemin", "source_fichier"):
            c.pop(k, None)
        clips = [x for x in clips if x["id"] != c["id"]] + [c]
    ecrire(CLIPS, clips)
    passages_ = lire(PASSAGES, [])
    fin = maintenant()
    from . import controle_montage
    p_ = etat.get("params", {})
    passages_.append({
        "id": etat["id"], "debut": etat["debut"], "fin": fin, "params": etat.get("params", {}),
        "trouves": len(etat["candidats"]), "prets": len(etat["prets"]), "erreurs": etat["erreurs"],
        "statut": "ok" if etat["erreurs"] == 0 else ("partiel" if etat["prets"] else "echec"),
        "codes": [c["code"] for c in etat["prets"]], "journal": etat.get("journal", []),
        "moteur": controle_montage.empreinte_moteur(), "matiere": controle_montage.matiere(DATA, p_.get("artiste", "")),
    })
    ecrire(PASSAGES, passages_[-200:])
    log(f"Passage terminé : {len(etat['prets'])} clip(s) ajouté(s) "
        f"({', '.join(c['code'] for c in etat['prets'])}), {etat['erreurs']} erreur(s)")
    ecrire(EN_DIRECT, {"passage": etat["id"], "etape": "termine", "statut": "termine", "maj": fin,
                       "dernier_message": f"{len(etat['prets'])} clip(s) ajouté(s)",
                       "progression": etat["progression"]})


def _garder_paroles(etat: dict, log) -> None:
    """31/12 : le workflow recharge les données juste avant la sauvegarde ; les paroles relevées pendant le montage
    étaient donc perdues. Elles sont rejouées ici sur la bibliothèque À JOUR : `enregistrer_auto` ne touche jamais un mot
    validé ni une zone corrigée par le propriétaire, même si la correction est arrivée pendant le montage."""
    from . import paroles_verifiees as pv
    lots = [c.pop("paroles_auto") for c in etat["prets"] if c.get("paroles_auto")]
    if not lots:
        return
    try:
        base = pv._lecture_stricte()
    except (OSError, ValueError):
        # fichier abîmé : surtout ne pas le remplacer (les corrections du propriétaire seraient perdues)
        log("Bibliothèque de paroles illisible : gardée telle quelle, relevés de ce passage non ajoutés", "alerte")
        return
    for x in lots:
        pv.enregistrer_auto(x["cle"], x["debut"], x["mots"], x["origine"], base)
    ecrire(pv.FICHIER, base)
    log(f"Bibliothèque de paroles : {len(lots)} relevé(s) gardé(s), corrections du propriétaire intactes")


def _garder_ouvertures() -> None:
    """Analyses d'images déjà faites : ajoutées au fichier À JOUR, pour ne lire chaque vidéo qu'une fois."""
    from . import ouverture
    neuves = {k: v for k, v in (lire(TRAVAIL / "ouvertures_analyse.json", {}) or {}).items() if v.get("version") == ouverture.VERSION}
    if neuves:
        ecrire(DATA / "ouvertures_analyse.json", {**(lire(DATA / "ouvertures_analyse.json", {}) or {}), **neuves})


def _garder_morceaux(etat: dict, log) -> None:
    """Bibliothèque des morceaux : relevés rejoués sur le fichier À JOUR (montages simultanés). Un fichier abîmé n'est
    jamais remplacé."""
    from . import morceaux
    lots = etat.get("morceaux") or []
    if not lots:
        return
    try:
        base = morceaux.lire_base()
    except (OSError, ValueError):
        log("Bibliothèque des morceaux illisible : gardée telle quelle", "alerte")
        return
    for x in lots:
        morceaux.fusionner(base, x)
    base["maj"] = maintenant()
    ecrire(morceaux.FICHIER, base)


from .comptes_regles import identite_du_compte  # noqa: E402,F401 — module léger : le chef la lit sans charger le montage


def energie_voix(audio: Path):
    """t -> 0..1 : force de l'attaque de la voix / du son autour de t (accents vocaux, changements de rythme)."""
    try:
        import librosa
        import numpy as np
        y, sr = librosa.load(str(audio), sr=22050, mono=True)
        env = librosa.onset.onset_strength(y=y, sr=sr)
        env = env / (np.percentile(env, 98) or 1)
        pas = librosa.frames_to_time(1, sr=sr)
        return lambda t: float(min(1.0, env[max(0, int(t / pas) - 2): int(t / pas) + 4].max(initial=0)))
    except Exception:  # noqa: BLE001 — sans analyse du son, le choix des mots se fait sur le texte seul
        return None


def main() -> int:
    p = argparse.ArgumentParser(description="Clipping Musique")
    p.add_argument("etape", nargs="?", default="tout", choices=["tout", "recherche", "montage", "envoi", "sauvegarde"])
    p.add_argument("--mode", choices=MODES, default="clip")
    p.add_argument("--source", default="", help="fichier (Release « entrees ») ou lien")
    p.add_argument("--artiste", default="", help="clé de l'artiste dans config/reglages.json")
    p.add_argument("--titre", default="", help="titre du son")
    p.add_argument("--nb", default="", help="nombre de clips (défaut 4)")
    p.add_argument("--duree", default="", help="durée, ex. 15-30")
    p.add_argument("--texte", choices=TEXTES, default="tout")
    p.add_argument("--texte-perso", dest="texte_perso", default="")
    p.add_argument("--paroles", default="", help="fichier .txt ou .lrc (Release « entrees »)")
    p.add_argument("--debut", default="", help="forcer un passage, ex. 1:12")
    p.add_argument("--fin", default="", help="forcer un passage, ex. 1:40")
    p.add_argument("--sur-temps", dest="sur_temps", action="store_true", help="passage forcé recalé sur le temps, pas sur la mesure")
    p.add_argument("--reference", default="", help="son TikTok / vidéo populaire (Release « entrees ») : le passage "
                   "entendu est retrouvé dans le morceau (priorité 2)")
    p.add_argument("--visuels", default="", choices=["", "banque", "artiste", "generale", "reacts", "tout", "clip_artiste", "pexels"])
    p.add_argument("--clip", default="", help="clip du même artiste pour --visuels clip_artiste")
    p.add_argument("--part-extraits", dest="part_extraits", default="", help="mode base : part d'extraits (0.3 = 30 %%)")
    p.add_argument("--qualite-min", dest="qualite_min", default="", help="forcer la qualité minimale (px), 0 = tout accepter")
    p.add_argument("--react", default="", help="mode react : fichier précis de banque-reacts (sinon choisi seul)")
    p.add_argument("--tags", default="", help="tags de la banque / mots Pexels, séparés par des virgules")
    p.add_argument("--etalonnage", default="", choices=["", "sombre", "clair", "aucun"],
                   help="couleur de l'image : sombre (néon), clair (vidéo déjà sombre), aucun")
    p.add_argument("--decalage-paroles", dest="decalage_paroles", default="",
                   help="décaler toutes les paroles (secondes, + = plus tard), ex. 0.6")
    p.add_argument("--intensite", default="", choices=["", "normal", "forte", "padres"],
                   help="écriture néon : normal (validé le 30/11) ou forte (plus grosse, halo plus intense)")
    p.add_argument("--paroles-exactes", dest="paroles_exactes", action="store_true",
                   help="le .lrc est déjà calé mot à mot : ne pas réaligner")
    p.add_argument("--rapide", action="store_true", help="paroles en ligne sans séparer la voix (plus rapide)")
    p.add_argument("--duree-libre", dest="duree_libre", action="store_true",
                   help="vidéo déjà montée (bibliothèque 2424, brief qui l'autorise) : garder sa durée d'origine")
    p.add_argument("--composition", default="", choices=["", "A", "B", "C", "D", "E", "F"],
                   help="composition imposée (docs/REGLES_ARTISTIQUES.md) ; vide = choisie selon le morceau et les variantes")
    p.add_argument("--compte", default="", help="compte TikTok de destination (choisit l'identité visuelle)")
    p.add_argument("--identite", default="", choices=["", "calligraphie_rose", "orange_kinetic", "neon_rouge", "neon_bleu"],
                   help="forcer un profil graphique (essais)")
    p.add_argument("--football", default="", choices=["", "A1", "A2", "B"],
                   help="format Football : A1 artiste puis joueur, A2 alternance, B football intégral (mode son)")
    p.add_argument("--joueur", default="", help="footballeur imposé (nom ou surnom) ; sinon choisi seul")
    p.add_argument("--images-neuves", action="store_true",
                   help="avec --refaire : même passage et même compte, mais d'autres images")
    p.add_argument("--remplacer-plans", default="", help="avec --refaire : numéros des seuls extraits à remplacer (« 3,7 »)")
    p.add_argument("--refaire", default="", help="code d'une vidéo : mêmes images, paroles corrigées (bibliothèque)")
    p.add_argument("--ouverture-artiste", dest="ouverture_artiste", action="store_true",
                   help="avec --refaire : remplace seulement le 1er plan par une image claire de l'artiste")
    p.add_argument("--ouverture-a", dest="ouverture_a", default="", help="première image choisie à la main : fichier@seconde")
    p.add_argument("--essai", action="store_true", help="vidéo de démonstration : jamais publiée")
    p.add_argument("--demande", default="", help="identifiant unique de la demande (variante, concept, version)")
    p.add_argument("--variante", default="", help="numéro de variante (lancement à la main de variantes différentes)")
    p.add_argument("--demo", action="store_true")
    # options supplémentaires du workflow (champ « options »), ex. --paroles jefe.lrc --debut 1:12 --fin 1:40
    import shlex
    a = p.parse_args(sys.argv[1:] + shlex.split(os.environ.get("OPTIONS_SUPP", "")))
    demo = a.demo or os.environ.get("MODE_DEMO", "").lower() in ("1", "true")
    params = {k: v for k, v in vars(a).items() if k != "etape"}
    params["demo"] = demo
    if demo and not params["artiste"]:
        params.update(artiste="demo", titre="Son de démo")
    if a.etape in ("tout", "recherche"):
        if not demo and not (params["source"] and params["artiste"]):
            p.error("--source et --artiste sont obligatoires (ou --demo)")
        etape_recherche(params)
    if a.etape in ("tout", "montage"):
        etape_montage()
    if a.etape in ("tout", "envoi"):
        etape_envoi()
    if a.etape in ("tout", "sauvegarde"):
        etape_sauvegarde()
    etat = charger_etat()
    return 0 if etat.get("prets") or etat.get("etape") != "sauvegarde" else 1


if __name__ == "__main__":
    sys.exit(main())
