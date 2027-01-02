"""Entrée d'une vidéo NATIVE (version « avec » sous-titres d'une bibliothèque de clips) dans la chaîne du moteur (02/01).

Ce que fait ce module, pour UNE vidéo déjà téléchargée et destinée à UN compte à stratégie « bibliotheque_native » :
  1. contrôles avant tout (rien n'est créé si l'un échoue) :
       - stratégie ouverte pour le compte, campagne rejointe, publication directe AUTORISÉE explicitement ;
       - fichier : lisible, 1080×1920 (ou mieux, vertical), son présent, durée dans les limites du brief
         (`limites.duree_min / duree_max`) et, à défaut, dans `duree_min_secondes`–`duree_max_natif` des réglages ;
       - son imposé : si un master est fourni, le son de la vidéo doit s'y retrouver (corrélation des attaques) ;
       - même vidéo jamais deux fois : empreinte du fichier (sha256) inconnue du registre natif ET des vidéos déjà
         enregistrées, tous comptes confondus ;
       - même morceau le même jour sur un autre compte : refusé sauf passages prouvés distincts ;
       - limites propres à la campagne (total, par compte, par jour) ;
       - accord de l'artiste, nudité, passage muet : règles communes (`controles.publiable`) ;
  2. numéro de série M suivant (jamais réutilisé), fiche de la vidéo `mode: "native"`, `compte_cible` = le compte,
     `version_maitre` = le fichier d'origine au bit près (jamais réencodé, écriture d'origine jamais retouchée) ;
  3. légende : celle fournie par la bibliothèque si elle existe (complétée par la mention obligatoire de l'artiste),
     sinon la légende habituelle du moteur ;
  4. décision `{campagne, chaine_prevue}` SANS statut : la vidéo entre dans la salle comme les autres et passe par la
     validation (propriétaire, ou automatique si `comptes.bibliotheque_native.validation_auto` est ouvert) puis par
     le planning existant (`exploitation`) et l'envoi existant (`publier`). Ce module n'envoie rien.
Tout est coupé par défaut : sans `comptes.bibliotheque_native.actif` à true ET compte à stratégie native, `preparer`
refuse. Le dépôt du fichier (Release du mois) est confié à l'appelant : ici, aucune écriture distante.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import bibliotheque, bibliotheque_native as native, controles, fiches_comptes
from .commun import artiste as fiche_artiste

PREFIXE = "M"
DUREE_MAX_DEFAUT = 61          # sans limite écrite dans le brief : jamais plus long (plafond des réglages sinon)
SEUIL_SON = 0.6                # corrélation minimale du son de la vidéo avec le master


def artiste_et_titre(cfg: dict, campagne: dict) -> tuple[dict, str]:
    """Fiche de l'artiste et titre du morceau d'une campagne (champs `artiste` / `titre_son` s'ils sont notés, sinon
    le titre « ARTISTE - MORCEAU » de la campagne). Artiste inconnu des réglages = fiche sans accord."""
    from . import strategie
    a, t = strategie.titre_campagne(campagne)
    cle = campagne.get("artiste") or campagne.get("artiste_cle") or campagne.get("artiste_ou_streamer") or a or ""
    return fiche_artiste(cfg, str(cle).strip()), str(campagne.get("titre_son") or t or "").strip()


ERREURS_PAROLES_MAX = 0.25     # règle du propriétaire (02/01) ; réglage `comptes.bibliotheque_native.erreurs_paroles_max`


def erreurs_paroles_max(cfg: dict) -> float:
    c = cfg.get("comptes") if isinstance(cfg.get("comptes"), dict) else {}
    r = c.get("bibliotheque_native") if isinstance(c.get("bibliotheque_native"), dict) else {}
    x = r.get("erreurs_paroles_max")
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x <= 1 else ERREURS_PAROLES_MAX


def motifs_paroles(cfg: dict, paroles: dict | None, valide: bool = False) -> list[str]:
    """Sous-titres d'origine comparés aux paroles de référence : `paroles` = {mots: mots AFFICHÉS dans l'extrait,
    erreurs: mots faux, sens_change: une erreur change gravement le sens}. Jusqu'au seuil (25 %) la vidéo est
    acceptée ; au-delà, ou si le sens change : une autre vidéo, ou la validation du propriétaire (`valide`).
    Sans comparaison faite (None) : aucun motif ici, l'incertitude reste un avertissement de la validation."""
    if not isinstance(paroles, dict) or valide:
        return []
    pb = []
    try:
        mots, erreurs = int(paroles.get("mots") or 0), int(paroles.get("erreurs") or 0)
    except (TypeError, ValueError):
        return ["contrôle des paroles illisible"]
    seuil = erreurs_paroles_max(cfg)
    if mots <= 0:
        return ["contrôle des paroles sans mot affiché"]
    if erreurs / mots > seuil:
        pb.append(f"paroles : {round(100 * erreurs / mots)} % d'erreurs sur les mots affichés (plus de {round(100 * seuil)} %) : "
                  "autre vidéo ou validation du propriétaire")
    if paroles.get("sens_change"):
        pb.append("paroles : une erreur change gravement le sens : validation du propriétaire")
    return pb


def reglage_auto(cfg: dict) -> bool:
    """Validation automatique des vidéos natives : seulement si `comptes.bibliotheque_native.validation_auto` est
    exactement true. Absent = chaque vidéo native attend la validation du propriétaire."""
    c = cfg.get("comptes") if isinstance(cfg.get("comptes"), dict) else {}
    r = c.get("bibliotheque_native") if isinstance(c.get("bibliotheque_native"), dict) else {}
    return r.get("validation_auto") is True


def prochain_code(clips: list[dict], en_cours: list[str] | None = None) -> str:
    n = max([int(str(x.get("code", "M0"))[1:] or 0) for x in clips if str(x.get("code", "")).startswith(PREFIXE)]
            + [int(c[1:]) for c in (en_cours or [])] + [0])
    return f"{PREFIXE}{n + 1:04d}"


def correlation_son(video: str | Path, master: str | Path) -> dict:
    """Le son de la vidéo se retrouve-t-il dans le master ? {trouve, correlation, debut (s dans le morceau)}.
    Comparaison des attaques (librosa), robuste au volume et à la compression ; rien n'est envoyé nulle part."""
    import subprocess
    import numpy as np
    import librosa

    def enveloppe(f):
        brut = subprocess.run(["ffmpeg", "-v", "error", "-i", str(f), "-ac", "1", "-ar", "8000", "-f", "f32le", "-"],
                              capture_output=True, check=True).stdout
        e = librosa.onset.onset_strength(y=np.frombuffer(brut, dtype=np.float32), sr=8000, hop_length=80, n_fft=512)
        return (e - e.mean()) / (e.std() + 1e-9)
    a, b = enveloppe(video), enveloppe(master)
    if len(a) < 200 or len(b) < len(a):
        return {"trouve": False, "correlation": None, "debut": None}
    c = np.correlate(b, a, mode="valid") / len(a)
    i = int(c.argmax())
    return {"trouve": bool(c[i] >= SEUIL_SON), "correlation": round(float(c[i]), 3), "debut": round(i * 80 / 8000, 2)}


def _limites_duree(cfg: dict, campagne: dict) -> tuple[float, float]:
    lim = campagne.get("limites") if isinstance(campagne.get("limites"), dict) else {}
    ok = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)  # noqa: E731
    dmin = lim["duree_min"] if ok(lim.get("duree_min")) else cfg.get("duree_min_natif", 8)
    dmax = lim["duree_max"] if ok(lim.get("duree_max")) else cfg.get("duree_max_natif", DUREE_MAX_DEFAUT)
    return float(dmin), float(dmax)


def controler(cfg: dict, compte: str, cid: str, campagne: dict, video: dict, info: dict, clips: list[dict],
              registre_natif: dict, jour: str | None = None, son: dict | None = None,
              autres_sorties: list[dict] | None = None) -> list[str]:
    """Tous les motifs qui interdisent de faire entrer cette vidéo (vide = conforme). Ne modifie rien.
    `video` : entrée de l'inventaire « avec » (+ `sha256`) ; `info` : sonde du fichier (musique/medias.controler)
    + contrôles déjà faits (`nudite`, `nudite_doute`, `silence_max`) ; `son` : résultat de `correlation_son` ou None."""
    pb = []
    if not native.active(cfg, compte):
        pb.append("stratégie « bibliothèque native » coupée ou compte à montage personnalisé")
    f = fiches_comptes.trouver(cfg, compte) or {}
    if f.get("actif") is False:
        pb.append("compte inactif dans les réglages")
    if video.get("version") != "avec":
        pb.append("ce n'est pas la version « avec » sous-titres")
    fa, titre = artiste_et_titre(cfg, campagne)
    pb += native.controler(video, info, campagne, fa, cfg)
    v = info.get("video") or {}
    l, h = v.get("largeur") or 0, v.get("hauteur") or 0
    if not (l >= 1080 and h >= 1920 and h > l):
        pb.append(f"format {l}x{h} (1080x1920 vertical exigé)")
    dmin, dmax = _limites_duree(cfg, campagne)
    d = float(info.get("duree") or 0)
    if not dmin <= d <= dmax:
        pb.append(f"durée {d:.0f} s hors {dmin:.0f}–{dmax:.0f} s")
    pb += motifs_paroles(cfg, video.get("paroles_controle"), bool(video.get("paroles_ok")))
    if son is not None and not son.get("trouve"):
        pb.append("le son de la vidéo n'est pas retrouvé dans le morceau de la campagne")
    sha = video.get("sha256")
    if not sha:
        pb.append("empreinte du fichier absente : doublon non vérifiable")
    else:
        deja = next((c.get("code") for c in clips if (c.get("native") or {}).get("sha256") == sha), None)
        if deja:
            pb.append(f"même vidéo déjà enregistrée ({deja})")
    prise = native.prises(registre_natif).get(native.cle_video(video))
    if prise and not (prise.get("compte") == compte and prise.get("etat") == "prevue" and not prise.get("code")):
        pb.append("vidéo déjà prise" + ("" if prise.get("compte") == compte else " par un autre compte"))
    if native.meme_morceau_meme_jour(registre_natif, video, compte, jour, autres_sorties):
        pb.append("même morceau le même jour sur un autre compte (extrait non distinct)")
    permis = native.limite_campagne(campagne, compte, registre_natif, cid, jour)
    if permis == 0 and not prise:
        pb.append("limite de la campagne atteinte")
    return list(dict.fromkeys(pb))


def legende(cfg: dict, campagne: dict, video: dict, fiche: dict, clip: dict) -> tuple[str, str]:
    """(texte, origine). La légende de la bibliothèque est celle de la campagne : on la garde telle quelle et on
    ajoute seulement la mention @ de l'artiste si elle manque. Sans légende fournie : légende habituelle du moteur."""
    from . import legende as L
    fournie = str(video.get("legende") or "").strip()
    if fournie and "<code>" not in fournie:
        m = L.mention(fiche)
        texte = fournie if not m or m.lower() in fournie.lower() else f"{fournie} {m}"
        if fiche.get("contenu_de_marque") and not texte.startswith("Publicité"):
            texte = f"Publicité · {texte}"
        return texte, "bibliotheque"
    return L.legende(clip, fiche, cfg), "moteur"


def preparer(cfg: dict, compte: str, cid: str, campagne: dict, video: dict, info: dict, clips: list[dict],
             registre_natif: dict, maintenant: str, jour: str | None = None, son: dict | None = None,
             autres_sorties: list[dict] | None = None, en_cours: list[str] | None = None) -> dict:
    """→ {ok, motifs} ou {ok: True, clip, decision, reservation}. Ne modifie ni `clips` ni le registre : l'appelant
    enregistre (`enregistrer`) une fois le fichier déposé."""
    motifs = controler(cfg, compte, cid, campagne, video, info, clips, registre_natif, jour, son, autres_sorties)
    if motifs:
        return {"ok": False, "motifs": motifs}
    fa, titre = artiste_et_titre(cfg, campagne)
    v = info.get("video") or {}
    code = prochain_code(clips, en_cours)
    clip = {
        "id": code, "code": code, "artiste": fa["cle"], "artiste_nom": fa.get("nom", ""), "titre_son": titre,
        "mode": "native", "source": f"{video.get('onglet')}/{video.get('nom')}", "duree": round(float(info["duree"]), 2),
        "duree_libre": True, "format": f"{v.get('largeur')}x{v.get('hauteur')}", "compte_cible": compte, "texte": "origine",
        "essai": False, "demo": False,
        "native": {"cle": native.cle_video(video), "onglet": video.get("onglet"), "nom": video.get("nom"), "campagne": cid,
                   "sha256": video["sha256"], "octets": info.get("octets") or video.get("octets"),
                   "ecriture": "origine", "remontage": False, "couleur": native.normaliser_couleur((video.get("texte") or {}).get("couleur"))},
        "version_maitre": {"sha256": video["sha256"], "reencodee": False},
        "nudite": bool(info.get("nudite")), "nudite_doute": bool(info.get("nudite_doute")), "silence_max": info.get("silence_max") or 0,
        "controle_natif": {"ok": True, "le": maintenant, "publication_directe": "autorisee",
                           "son": son if son is not None else {"trouve": None},
                           **({"paroles": video["paroles_controle"]} if isinstance(video.get("paroles_controle"), dict) else {}),
                           "classe": bibliotheque.classer(info, video.get("onglet") or "")},
        "controle_qualite": {"ok": True, "motifs": [], "origine": "controle_natif"},
        "cree_le": maintenant,
    }
    if son and son.get("debut") is not None:
        clip["debut"], clip["fin"] = son["debut"], round(son["debut"] + clip["duree"], 2)
    clip["legende"], clip["legende_origine"] = legende(cfg, campagne, video, fa, clip)
    decision = {"campagne": cid, "chaine_prevue": compte, "legende": clip["legende"], "native": True}
    reservation = {"compte": compte, "campagne": cid, "etat": "prevue", "le": maintenant, "code": code,
                   "morceau": video.get("morceau") or "", **({"jour": jour} if jour else {})}
    return {"ok": True, "clip": clip, "decision": decision, "reservation": reservation}


def enregistrer(prep: dict, clips: list[dict], decisions: dict, registre_natif: dict, video_depot: dict | None = None) -> str:
    """Pose la vidéo préparée dans les listes données (en mémoire : l'appelant les écrit, dans le dépôt privé).
    `video_depot` : {type: "release", tag, nom} une fois le fichier maître déposé ; sans lui la vidéo reste
    « sans fichier » pour le planning (jamais programmée)."""
    c = dict(prep["clip"])
    if video_depot:
        c["video"] = video_depot
    clips.append(c)
    decisions[c["code"]] = dict(prep["decision"])
    registre_natif.setdefault("videos", {})[c["native"]["cle"]] = dict(prep["reservation"])
    return c["code"]


def niveau(c: dict, d: dict, cfg: dict, campagne: dict | None, compte: str | None, rouges: list[str], jour: str | None = None) -> dict:
    """Niveau de validation d'une vidéo native (appelé par validation.niveau, après les blocages explicites).
    Les preuves d'un montage (paroles gravées par le moteur, ouverture choisie au montage) n'existent pas ici :
    elles sont remplacées par le contrôle natif. Sans `validation_auto` ouvert, la vidéo attend le propriétaire."""
    rouges, oranges = list(rouges), []
    ctl = c.get("controle_natif") if isinstance(c.get("controle_natif"), dict) else {}
    if ctl.get("ok") is not True:
        rouges.append("contrôle de la vidéo native absent ou en échec")
    if (c.get("version_maitre") or {}).get("sha256") != (c.get("native") or {}).get("sha256") or (c.get("version_maitre") or {}).get("reencodee"):
        rouges.append("le fichier n'est plus la version d'origine de la bibliothèque")
    if not reglage_auto(cfg):
        rouges.append("vidéo de la bibliothèque : validation par le propriétaire (validation automatique des natives coupée)")
    l, _, h = str(c.get("format") or "").partition("x")
    if not (l.isdigit() and h.isdigit() and int(l) >= 1080 and int(h) >= 1920 and int(h) > int(l)):
        rouges.append(f"format {c.get('format') or 'inconnu'} (1080x1920 vertical exigé)")
    fa = fiche_artiste(cfg, c.get("artiste"))
    rouges += controles.publiable(c, fa, dict(d, paroles_ok=True, ouverture_ok=True))
    if fa.get("contenu_de_marque"):
        rouges.append("contenu de marque : option à cocher à la main dans TikTok")
    # 02/01 : une boucle TikTok seulement proposée par la campagne ne bloque rien (publication automatique, son
    # intégré) ; seule une obligation EXPLICITE (décision, campagne ou réglage général) renvoie à la main.
    if d.get("son_tiktok") and d.get("son_tiktok_obligatoire") is not False:
        rouges.append("son TikTok imposé : publication à la main")
    if (cfg.get("son_tiktok_obligatoire") or (campagne or {}).get("son_tiktok_obligatoire") is True) and not d.get("son_tiktok_ok"):
        rouges.append("son TikTok à choisir dans l'appli")
    rouges += motifs_paroles(cfg, ctl.get("paroles"), bool(d.get("paroles_ok")))
    if campagne is not None:
        from . import exploitation
        if not compte:
            rouges.append("aucun compte attribué")
        if not exploitation.campagne_ok(campagne, jour or datetime.now().date().isoformat()):
            rouges.append("campagne terminée, suspendue ou sans budget")
        if native.publication_directe(campagne) != "autorisee":
            rouges.append("publication directe non autorisée explicitement par la campagne")
    if (ctl.get("son") or {}).get("trouve") is None:
        oranges.append("son de la vidéo non comparé au morceau de la campagne")
    if isinstance(ctl.get("paroles"), dict):
        p = ctl["paroles"]
        if p.get("erreurs"):
            oranges.append(f"paroles d'origine : {p.get('erreurs')} erreur(s) sur {p.get('mots')} mots affichés (toléré)")
        oranges.append("début avec l'artiste non vérifié par le moteur (vidéo fournie par la campagne)")
    else:
        oranges.append("début avec l'artiste et paroles d'origine non vérifiés par le moteur (vidéo fournie par la campagne)")
    rouges, oranges = list(dict.fromkeys(rouges)), list(dict.fromkeys(oranges))
    return {"niveau": "rouge" if rouges else "orange", "motifs": rouges, "avertissements": oranges,
            "preuves": {"export": False, "natif": ctl.get("ok") is True, "paroles_source": "origine", "accord": None}}
