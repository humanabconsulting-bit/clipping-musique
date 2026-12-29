"""Chef de production (25/12) : inventaire de la matière d'une campagne, statut, demandes de ressources.

Règles du propriétaire :
- AUDIO et IMAGES séparés : la durée du montage (30–45 s) dépend du SON continu disponible, jamais de la durée d'une
  vidéo. Un TikTok de 16 s ne sert que d'images et de RÉFÉRENCE (pour retrouver le passage dans le morceau complet) ;
  le son n'est jamais bouclé ni ralenti.
- Une campagne n'est pas « prête » parce qu'un fichier existe : durée audio exploitable, nombre de vidéos de l'artiste,
  lifestyle, variantes réalisables (une 1re image différente par vidéo).
- Une seule ressource manque → on ne demande qu'elle ; les deux → un seul message ; jamais une ressource déjà là ;
  jamais deux fois le même message (empreinte).
"""
from __future__ import annotations

from .commun import est_de_artiste

import hashlib
import re
from pathlib import Path

PRET_PRODUCTION = "PRET_PRODUCTION"
EN_ATTENTE_AUDIO_COMPLET = "EN_ATTENTE_AUDIO_COMPLET"
EN_ATTENTE_VIDEO_ARTISTE = "EN_ATTENTE_VIDEO_ARTISTE"
EN_ATTENTE_VISUEL_ARTISTE = "EN_ATTENTE_VISUEL_ARTISTE"   # 28/12 : aucune image utilisable de l'artiste
EN_ATTENTE_AUDIO_ET_VIDEO = "EN_ATTENTE_AUDIO_ET_VIDEO"
MATIERE_VIDEO_INSUFFISANTE = "MATIERE_VIDEO_INSUFFISANTE"
PRODUCTION_PARTIELLE = "PRODUCTION_PARTIELLE"
EN_PRODUCTION = "EN_PRODUCTION"
EN_ATTENTE_VALIDATION = "EN_ATTENTE_VALIDATION"
STATUTS = (PRET_PRODUCTION, EN_ATTENTE_AUDIO_COMPLET, EN_ATTENTE_VIDEO_ARTISTE, EN_ATTENTE_AUDIO_ET_VIDEO,
           MATIERE_VIDEO_INSUFFISANTE, PRODUCTION_PARTIELLE, EN_PRODUCTION, EN_ATTENTE_VALIDATION)

DUREE_MIN, DUREE_MAX = 30, 45          # nos montages : 30–45 s, toujours
LIFESTYLE_PAR_VARIANTE = 6             # sans vidéo de l'artiste, 6 vidéos lifestyle = de quoi ouvrir une variante
EXT_AUDIO = {".mp3", ".wav", ".m4a", ".flac", ".aac"}
EXT_VIDEO = {".mp4", ".mov", ".m4v", ".webm"}
DOSSIER_IMPORT = "~/ClippingMusique/a-importer"


def norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())


def slug(t: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")[:60] or "campagne"


def durees_connues(medias: dict) -> dict[str, float]:
    """Nom de fichier (dans une Release) → durée en secondes, d'après le registre data/medias.json."""
    out = {}
    for f in (medias or {}).get("medias", {}).values():
        if not f.get("duree"):
            continue
        for e in f.get("emplacements") or []:
            out[e.rsplit("/", 1)[-1]] = float(f["duree"])
    return out


def _de_l_artiste(nom: str, cle: str) -> bool:
    return est_de_artiste(nom, cle)


def _du_titre(nom: str, cle: str, titre: str) -> bool:
    reste = Path(nom).stem[len(cle) + 1:] if _de_l_artiste(nom, cle) else ""
    return bool(norm(titre)) and norm(reste).startswith(norm(titre))


def inventaire(cle: str, titre: str, *, assets: dict, medias: dict | None = None, banque: dict | None = None,
               audio_master: str = "", campagne_videos: list[str] | None = None, demande: int = 3,
               dmin: float = DUREE_MIN) -> dict:
    """Ce qu'on a vraiment pour UN morceau : son continu exploitable, images, variantes réalisables, statut.
    `assets` : {release: [noms]} ; `audio_master` : master déjà identifié par le registre (prioritaire) ;
    `campagne_videos` : vidéos rattachées à la campagne (TikTok, teaser…), quelle que soit leur durée."""
    durees = durees_connues(medias or {})
    sons = [n for t in ("sons", "entrees") for n in assets.get(t, [])]
    candidats_audio = []
    if audio_master:
        candidats_audio.append({"fichier": audio_master, "nature": "master", "duree": durees.get(audio_master)})
    for n in sons:
        ext = Path(n).suffix.lower()
        if n == audio_master or ext not in EXT_AUDIO | EXT_VIDEO or not _du_titre(n, cle, titre):
            continue
        candidats_audio.append({"fichier": n, "nature": "son" if ext in EXT_AUDIO else "video_avec_son",
                                "duree": durees.get(n)})
    for n in campagne_videos or []:
        if n not in {c["fichier"] for c in candidats_audio}:
            candidats_audio.append({"fichier": n, "nature": "video_avec_son", "duree": durees.get(n),
                                    "campagne": True})
    audio, courts = None, []
    for c in candidats_audio:
        # durée inconnue : un fichier audio nommé d'après le titre est un morceau complet ; une vidéo de campagne
        # de durée inconnue n'est PAS prise pour un son complet (souvent un TikTok d'annonce)
        long_ok = (c["duree"] or 0) >= dmin + 1 or (c["duree"] is None and not c.get("campagne"))
        if long_ok and audio is None:
            audio = c
        elif not long_ok and Path(c["fichier"]).suffix.lower() in EXT_VIDEO:
            courts.append(c["fichier"])
    # index des banques absent (simulation, test) : on ne sait pas → on ne bloque pas sur les images
    images_connues = banque is not None or any(k.startswith("banque-") for k in assets)
    banque = banque or {}
    vids_artiste = sorted(set(banque.get(f"banque-{cle}", {}) or [])
                          | {n for n in assets.get(f"banque-{cle}", []) if Path(n).suffix.lower() in EXT_VIDEO})
    vids_campagne = sorted({*(campagne_videos or []), *courts})
    lifestyle = len(banque.get("banque-generale", {}) or assets.get("banque-generale", []))
    sources_images = len(set(vids_artiste) | set(vids_campagne))
    if audio and audio["nature"] == "video_avec_son":
        sources_images += 1                  # le clip lui-même sert d'images
    # une variante = une 1re image différente : une source d'images distincte (artiste) ou un lot de lifestyle
    variantes = sources_images + lifestyle // LIFESTYLE_PAR_VARIANTE
    if not images_connues:
        variantes = max(variantes, demande)
    # 28/12 (cas M0122) : le lifestyle seul ne suffit JAMAIS — il faut au moins une image de l'artiste
    artiste_ok = sources_images >= 1 or not images_connues
    images_ok = variantes >= 1 and artiste_ok
    possibles = min(demande, variantes) if audio and images_ok else 0
    if not audio and not images_ok and variantes < 1:
        statut = EN_ATTENTE_AUDIO_ET_VIDEO
    elif not audio:
        statut = EN_ATTENTE_AUDIO_COMPLET
    elif not images_ok:     # 28/12 : lifestyle présent mais aucune image de l'artiste → statut dédié
        statut = EN_ATTENTE_VISUEL_ARTISTE if variantes >= 1 else EN_ATTENTE_VIDEO_ARTISTE
    elif possibles < demande:
        statut = PRODUCTION_PARTIELLE
    else:
        statut = PRET_PRODUCTION
    manque = []
    if not audio:
        manque.append("audio")
    if not images_ok:
        manque.append("images")
    elif possibles < demande and audio:
        manque.append("images_supplementaires")
    reference = next((n for n in vids_campagne if audio and n != audio["fichier"]), "")
    return {"titre": titre, "audio": audio, "audio_trop_courts": courts, "reference": reference,
            "images": {"artiste": len(vids_artiste), "campagne": len(vids_campagne), "lifestyle": lifestyle,
                       "variantes_possibles": variantes},
            "demande": demande, "possibles": possibles, "statut": statut, "manque": manque}


def mode_montage(inv: dict) -> str:
    """Clip / vidéo longue avec le bon son → base (le clip reste le fil, extraits autour) ; son seul → son."""
    a = inv.get("audio") or {}
    return "base" if a.get("nature") == "video_avec_son" else "son"


def options_job(inv: dict, tags: str) -> str:
    opts = f"--tags {tags}"
    if inv.get("reference"):
        opts += f" --reference {inv['reference']}"     # passage du TikTok retrouvé dans le morceau complet
    return opts


def dossier_depot(cle: str, campagne: dict) -> str:
    return f"{DOSSIER_IMPORT}/{cle}/{slug(campagne.get('titre') or campagne.get('id') or '')}"


DOSSIER_MAC = "/Users/macbookair/ClippingMusique/a-importer"


def etat_ressources(campagne: dict, cid: str, medias: dict | None) -> list[dict]:
    """Ressources listées par la campagne, chacune marquée disponible (déjà récupérée et contrôlée) ou non."""
    from urllib.parse import urlparse
    recues, par_type = {}, {}
    for mid, f in ((medias or {}).get("medias") or {}).items():
        if cid in (f.get("campagnes") or []) and (f.get("qualite") or {}).get("ok") is True:
            for u in f.get("urls") or []:
                recues[u.split("?")[0].rstrip("/")] = mid
            if not f.get("urls"):                       # fiche sans lien d'origine : rapprochement par nature
                par_type.setdefault(f.get("type") or "", []).append(mid)
    out = []
    for r in campagne.get("ressources") or []:
        u = (r.get("url") or "").strip()
        if not u:
            continue
        mid = recues.get(u.split("?")[0].rstrip("/"))
        if not mid and "tiktok" in urlparse(u).netloc and par_type.get("tiktok"):
            mid = par_type["tiktok"].pop(0)
        out.append({"nom": r.get("nom") or r.get("type") or "ressource", "url": u, "disponible": bool(mid),
                    "media": mid})
    return out


TITRES_PRIORITAIRES = 4      # albums : on ne demande que les 3–5 titres au meilleur potentiel


def prioriser_titres(campagne: dict, titres: list[str], stats: dict | None = None) -> list[str]:
    """Albums (25/12) : classe les titres par potentiel — cité dans le brief (focus, single, clip), cité dans les
    ressources, vues moyennes déjà mesurées sur nos vidéos, puis ordre de la tracklist (singles en tête)."""
    import unicodedata

    def n(t):
        t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
        return " " + re.sub(r"[^a-z0-9]+", " ", t).strip() + " "
    bc = campagne.get("brief_complet")
    brut = unicodedata.normalize("NFKD", (bc if isinstance(bc, str) else "") + " " + (campagne.get("brief") or "")
                                 ).encode("ascii", "ignore").decode().lower()
    brief = n(brut)
    res = n(" ".join(r.get("nom", "") for r in campagne.get("ressources") or []))
    st = {n(k).strip(): v for k, v in (stats or {}).items()}
    vmax = max(st.values(), default=0) or 1

    def score(i_t):
        i, t = i_t
        k = n(t)
        s = 0.0
        if len(k.strip()) >= 2 and k in brief:
            s += 3
            mot = re.escape(k.strip()).replace(r"\ ", r"\W+")
            if re.search(r"(focus|single|clip|en avant|priorit)[^.;\n]{0,4}\b" + mot, brut) or \
               re.search(mot + r"\b[^.;\n]{0,8}(focus|single|clip)", brut):
                s += 2
        if len(k.strip()) >= 2 and k in res:
            s += 2
        s += 2 * (st.get(k.strip(), 0) / vmax)
        return (-s, i)
    return [t for _, t in sorted(enumerate(titres), key=score)]


def _lien(r: dict) -> str:
    return f"[{r['nom']}]({r['url']})"


def demande_ressources(campagne: dict, cle: str, invs: list[dict], liens: list[str] | None = None,
                       identite: dict | None = None, ressources: list[dict] | None = None,
                       dossier_mac: str | None = None, dossier_drive: str | None = None,
                       stats_titres: dict | None = None) -> dict | None:
    """Message unique par campagne. 25/12 : trois parties — INDISPENSABLES pour commencer (seulement si rien ne
    peut démarrer), FACULTATIVES pour diversifier, DÉJÀ DISPONIBLES — avec liens cliquables et chemin exact.
    Une campagne n'attend jamais TOUS les fichiers : dès qu'une ressource suffit, la production démarre.
    None si rien ne manque."""
    manquent = [i for i in invs if {"audio", "images"} & set(i.get("manque") or [])]
    autres_titres = 0
    if len(invs) > TITRES_PRIORITAIRES and manquent:
        # album : seulement les meilleurs titres, et rien d'indispensable si un titre est déjà exploitable
        ordre = prioriser_titres(campagne, [i["titre"] for i in invs], stats_titres)
        prets_n = sum(1 for i in invs if i not in manquent)
        top = set(ordre[:TITRES_PRIORITAIRES])
        garde = [i for i in manquent if i["titre"] in top][:max(TITRES_PRIORITAIRES - prets_n, 1 if not prets_n else 0)]
        autres_titres = len(manquent) - len(garde)
        manquent = garde
    res_l = ressources or []
    absentes = [r for r in res_l if not r["disponible"]]
    if not manquent and not absentes:
        return None
    titre_c = campagne.get("titre") or "campagne"
    budget = campagne.get("budget_restant")
    l = [f"🟠 CAMPAGNE — {titre_c}" if manquent else f"🔵 CAMPAGNE — {titre_c} (production en cours, rien de bloquant)"]
    if budget is not None:
        l.append(f"Budget restant : {float(budget):.0f} €")
    l.append(f"Production prévue : {sum(int(i.get('demande') or 0) for i in invs)} vidéo(s)")
    l.append("")
    l.append("✅ Brief analysé" if campagne.get("brief_complet") or campagne.get("brief") else "⚠️ Brief incomplet")
    besoin_audio = [i["titre"] for i in manquent if "audio" in i["manque"]]
    besoin_images = [i["titre"] for i in manquent if "images" in i["manque"]]
    prets = [i["titre"] for i in invs if not {"audio", "images"} & set(i.get("manque") or [])]
    if len(invs) > 1 and prets:
        l.append(f"✅ {len(prets)} morceau(x) sur {len(invs)} prêt(s) : production lancée sans attendre les autres")
    if autres_titres:
        l.append(f"ℹ️ Album : je ne demande que les {len(manquent) or 'meilleurs'} titre(s) au meilleur potentiel ; "
                 f"{autres_titres} autre(s) titre(s) facultatif(s)")
    for i in invs:
        for n in (i.get("audio_trop_courts") or [])[:1]:
            l.append(f"✅ Vidéo courte disponible ({n}) : servira d'images et de référence")
        if i.get("audio"):
            l.append(f"✅ Son complet « {i['titre']} » disponible")
    im = invs[0].get("images") or {}
    nb_art = (im.get("artiste") or 0) + (im.get("campagne") or 0)
    if nb_art and not besoin_images_tot(manquent):
        l.append(f"✅ Images de l'artiste disponibles ({nb_art} vidéo(s))")
    if im.get("lifestyle"):
        l.append(f"✅ Lifestyle disponible ({im['lifestyle']} vidéo(s))")
    for t in besoin_audio:
        l.append(f"❌ Son complet manquant : « {t} »")
    for t in besoin_images:
        l.append(f"❌ Images de l'artiste manquantes : « {t} »")
    l.append("")
    if ressources is not None:
        dispo = [r for r in res_l if r["disponible"]]
        if manquent:
            l.append("🔴 Indispensable pour commencer :")
            if all(i.get("video_avec_son") for i in manquent):
                l.append("   UNE SEULE de ces vidéos avec le son suffit (les autres serviront à diversifier) :")
                l += [f"   • {_lien(r)}" for r in absentes] or ["   • une vidéo de l'artiste avec le son"]
            else:
                for i in manquent:
                    if "audio" in i["manque"]:
                        l.append(f"   • le morceau complet « {i['titre']} » (fichier audio ou clip avec le son)")
                    if "images" in i["manque"]:
                        l.append(f"   • des vidéos de l'artiste pour « {i['titre']} »")
        facult = [] if manquent and all(i.get("video_avec_son") for i in manquent) else absentes
        if facult:
            l.append("🟡 Facultatif, pour diversifier :")
            l += [f"   • {_lien(r)}" for r in facult]
        if dispo:
            l.append("🟢 Déjà disponible :")
            l += [f"   • {_lien(r)}" for r in dispo]
        refs = [u for u in (liens or []) if u and u not in {r["url"] for r in res_l}]
        if identite and identite.get("lien"):
            refs.append(identite["lien"])
        if identite and (identite.get("isrc") or identite.get("duree_s")):
            l.append(f"Référence officielle : ISRC {identite.get('isrc') or '?'}, {identite.get('duree_s') or '?'} s")
        if refs:
            l.append("Autres liens officiels : " + " · ".join(f"[lien]({u})" for u in dict.fromkeys(refs)))
        if dossier_drive:
            chemin = dossier_drive
            l.append(f"📁 Dépose dans ton Google Drive : `{chemin}` → Audio (son), Clips (clip), Rushs "
                     "(même depuis ton téléphone, rien d'autre à faire)")
        else:
            chemin = f"{dossier_mac or DOSSIER_MAC}/{cle}/{slug(campagne.get('titre') or campagne.get('id') or '')}/"
            l.append(f"📁 Dossier de dépôt sur le Mac : `{chemin}` (ou envoie les fichiers directement dans le chat Claude)")
        l.append("La production démarre dès qu'UNE ressource suffisante arrive (vérification toutes les 30 min).")
        besoin_audio = [i["titre"] for i in manquent if "audio" in i["manque"]]
        besoin_images = [i["titre"] for i in manquent if "images" in i["manque"]]
        cle_msg = hashlib.sha256(("|".join(sorted(besoin_audio)) + "#" + "|".join(sorted(besoin_images)) + "#"
                                  + "|".join(sorted(r["url"] for r in absentes)) + "#"
                                  + (campagne.get("id") or titre_c)).encode()).hexdigest()[:16]
        liens_l = [(r["nom"], r["url"]) for r in absentes]
        if identite and identite.get("lien"):
            liens_l.append(("lien officiel", identite["lien"]))
        return {"campagne": campagne.get("id") or titre_c, "texte": "\n".join(l), "empreinte": cle_msg,
                "audio": besoin_audio, "images": besoin_images, "dossier": chemin,
                "bloquant": bool(manquent), "titre": titre_c, "liens": liens_l}
    if manquent and all(i.get("video_avec_son") for i in manquent):
        l.append("J'ai besoin des vidéos AVEC LE SON citées dans le brief (émission, clip, freestyle) : "
                 "les liens de la campagne ne sont pas téléchargeables automatiquement (YouTube interdit, "
                 "WeTransfer refusé, TikTok à valider).")
    elif besoin_audio and besoin_images:
        l.append("J'ai besoin du morceau complet ET de vidéos de l'artiste (clip, promo, rushs).")
    elif besoin_audio:
        l.append("J'ai besoin uniquement du morceau complet"
                 + (f" ({len(besoin_audio)} titre(s))" if len(besoin_audio) > 1 else "") + " (fichier audio ou clip avec le son).")
    else:
        l.append("J'ai besoin uniquement de vidéos de l'artiste (clip, promo, coulisses, rushs).")
    refs = [u for u in (liens or []) if u]
    if identite and identite.get("lien"):
        refs.append(identite["lien"])
    if identite and (identite.get("isrc") or identite.get("duree_s")):
        l.append(f"Référence officielle : ISRC {identite.get('isrc') or '?'}, {identite.get('duree_s') or '?'} s")
    if refs:
        l.append("Liens officiels identifiés : " + " · ".join(dict.fromkeys(refs)))
    l.append(f"Dossier où déposer le fichier : {dossier_depot(cle, campagne)}")
    l.append("La production reprendra automatiquement dès réception (vérification toutes les 30 min).")
    texte = "\n".join(l)
    cle_msg = hashlib.sha256(("|".join(sorted(besoin_audio)) + "#" + "|".join(sorted(besoin_images))
                              + "#" + (campagne.get("id") or titre_c)).encode()).hexdigest()[:16]
    return {"campagne": campagne.get("id") or titre_c, "texte": texte, "empreinte": cle_msg,
            "audio": besoin_audio, "images": besoin_images, "dossier": dossier_depot(cle, campagne)}


def besoin_images_tot(manquent):
    return any("images" in (i.get("manque") or []) for i in manquent)


def nouvelles_demandes(demandes: list[dict], deja: dict) -> list[dict]:
    """Ne garde que les demandes jamais envoyées (même empreinte = même besoin = pas de répétition)."""
    return [d for d in demandes if deja.get(d["campagne"]) != d["empreinte"]]


def bilan_lancements(en_cours: dict, clips: list[dict]) -> dict:
    """Après chaque lancement : demandé / produit / restant, par campagne (vidéos du même artiste et du même morceau
    terminées depuis le lancement). Sert à relancer UNIQUEMENT les variantes manquantes."""
    out = {}
    for cid, v in (en_cours or {}).items():
        pistes = v.get("pistes") or {"": v}
        for piste, x in pistes.items():
            titre = x.get("titre") or v.get("titre") or piste
            faits = sorted({c["code"] for c in clips
                            if (c.get("traite_le") or "") >= x.get("lance_le", "9") and not c.get("ecartee")
                            and c.get("artiste") == (x.get("artiste") or v.get("artiste"))
                            and norm(c.get("titre_son", "")) == norm(titre)})
            b = out.setdefault(cid, {"demande": 0, "produit": 0, "restant": 0, "codes": []})
            b["demande"] += int(x.get("nb") or 0)
            b["produit"] += len(faits)
            b["codes"] += faits
            b["restant"] = max(b["demande"] - b["produit"], 0)
    return out
