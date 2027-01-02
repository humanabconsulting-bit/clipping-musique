"""Stratégie « bibliothèque native » (chantier 6, complément « comptes ») — COUPÉE par défaut.

Pour un compte dont la stratégie principale est `bibliotheque_native` : quand une campagne propose une bibliothèque
de clips exploitable, on choisit parmi les vidéos DÉJÀ MONTÉES avec sous-titres (version « avec » du portail) au lieu
de remonter. L'écriture d'origine est gardée telle quelle : rien n'est recouvert, effacé ni regravé.

Ce module ne fait que DÉCIDER, sur un inventaire qu'on lui donne : il ne se connecte à rien, ne télécharge rien,
ne programme rien et n'écrit aucun fichier. Le connecteur existant (outils/2424/bibliotheque/connecteur.js et
musique/bibliotheque.py) n'est pas modifié : aujourd'hui il ne liste et ne télécharge que la version « sans »
sous-titres ; la version « avec » reste à lui faire lire avant toute mise en service.

Règles :
  - interrupteur `comptes.bibliotheque_native.actif` absent ou autre que true → le module répond toujours
    « montage personnalisé » ; le chef, lui, ne commande alors rien pour un compte dont c'est la stratégie principale
    (musique/hybride.py : on n'installe pas le secours à la place de la stratégie principale) ;
  - publication directe : il faut une autorisation EXPLICITE sur la campagne (`bibliotheque.publication_directe`
    à true). Inconnue = bloquée, jamais supposée ; false = interdite ;
  - seules les vidéos avec sous-titres, techniquement bonnes (mêmes seuils que musique/bibliotheque.classer) et
    jamais prises par un autre compte sont retenues ; on ne demande que les téléchargements nécessaires ;
  - préférence : qualité d'abord, puis paroles animées au milieu de l'image, puis couleur préférée (bleu par défaut).
    La couleur ne départage que des vidéos de qualité égale : elle n'écarte ni ne retarde jamais une vidéo ;
  - bascule vers le montage personnalisé (stratégie secondaire du compte) si la bibliothèque est absente, vide,
    durablement inaccessible, sans vidéo exploitable, ou si la publication directe est interdite. Publication directe
    inconnue : bloquée, question posée, aucune bascule.
États d'une vidéo, toujours distincts : prevue → validee → programmee_buffer → publiee → soumise.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from . import bibliotheque, fiches_comptes

NATIVE, MONTAGE = fiches_comptes.NATIVE, fiches_comptes.MONTAGE
# Le connecteur (outils/2424/bibliotheque/connecteur.js + musique/bibliotheque.py) ne liste et ne télécharge aujourd'hui que
# la version « sans » sous-titres. Tant que ce n'est pas True, la stratégie native n'est opérationnelle pour aucun compte
# (musique/hybride.py) : à passer à True dans le même changement que la lecture de la version « avec ».
CONNECTEUR_AVEC = False
ETATS = ("prevue", "validee", "programmee_buffer", "publiee", "soumise")
DEFAUT = {
    "actif": False,
    "couleur_preferee": "bleu",     # départage à qualité égale ; "" = aucune préférence
    "echecs_avant_bascule": 3,      # lectures ratées de suite avant de dire « durablement inaccessible »
    "heures_avant_bascule": 24,     # … ou inaccessible depuis ce nombre d'heures
    "sons_modifies": False,         # onglets speed up / slowed / nightcore / remix : écartés (comme aujourd'hui)
    "par_passage": 4,               # téléchargements au plus par campagne et par passage (= bibliotheque.PAR_PASSAGE)
}
COULEURS = {"bleu": ("bleu", "blue", "cyan", "turquoise", "tiffany"), "jaune": ("jaune", "yellow"),
            "blanc": ("blanc", "white"), "rose": ("rose", "pink"), "orange": ("orange",), "rouge": ("rouge", "red"),
            "vert": ("vert", "green")}


def reglage(cfg: dict) -> dict:
    """Réglage lu dans `comptes.bibliotheque_native`. Absent, mal formé ou `actif` autre que true = coupé."""
    c = cfg.get("comptes") if isinstance(cfg.get("comptes"), dict) else {}
    r = c.get("bibliotheque_native") if isinstance(c.get("bibliotheque_native"), dict) else {}
    out = {**DEFAUT, **{k: v for k, v in r.items() if k in DEFAUT}}
    out["actif"] = r.get("actif") is True
    for k in ("echecs_avant_bascule", "heures_avant_bascule", "par_passage"):
        if not isinstance(out[k], (int, float)) or isinstance(out[k], bool) or out[k] < 1:
            out[k] = DEFAUT[k]
    return out


def active(cfg: dict, compte: str) -> bool:
    """La stratégie s'applique à ce compte : interrupteur général ET stratégie principale du compte."""
    return reglage(cfg)["actif"] and fiches_comptes.strategie(cfg, compte)[0] == NATIVE


def couleur_preferee(cfg: dict, compte: str) -> str:
    """Préférence du compte (`couleur_preferee` de sa fiche), sinon celle du réglage général."""
    f = fiches_comptes.trouver(cfg, compte) or {}
    return normaliser_couleur(f.get("couleur_preferee") or reglage(cfg)["couleur_preferee"])


def normaliser_couleur(nom) -> str:
    t = str(nom or "").strip().lower()
    return next((k for k, mots in COULEURS.items() if t in mots), t)


def publication_directe(campagne: dict) -> str:
    """« autorisee » seulement si la campagne le dit explicitement ; « interdite » si elle dit non ; sinon « inconnue »."""
    b = campagne.get("bibliotheque") if isinstance(campagne.get("bibliotheque"), dict) else {}
    v = b.get("publication_directe")
    return "autorisee" if v is True else "interdite" if v is False else "inconnue"


# ---------------------------------------------------------------- inventaire
def cle_video(v: dict) -> str:
    """Identité d'une vidéo de bibliothèque : son contenu si on le connaît (sha256), sinon onglet + nom."""
    return v.get("sha256") or f"{v.get('onglet', '')}/{v.get('nom', '')}".lower()


def motifs_techniques(v: dict, r: dict) -> list[str]:
    """Pourquoi une vidéo de l'inventaire n'est pas exploitable telle quelle (vide = exploitable)."""
    pb = []
    if v.get("version") != "avec" or v.get("sous_titres") is False:
        pb.append("sans sous-titres")
    hd = {"video": {"largeur": 1080, "hauteur": 1920}, "audio": True, "duree": 30}
    if bibliotheque.classer(hd, v.get("onglet") or "") == "matiere" and not r["sons_modifies"]:
        pb.append("son modifié (speed up, slowed…)")
    if v.get("largeur") is not None or v.get("hauteur") is not None or v.get("duree") is not None:   # déjà sondée
        info = {"video": {"largeur": v.get("largeur"), "hauteur": v.get("hauteur")}, "audio": v.get("audio", True),
                "duree": v.get("duree")}
        if bibliotheque.classer(info, "") == "inutilisable":
            pb.append("qualité insuffisante (image, son, taille ou durée)")
    elif v.get("audio") is False:
        pb.append("qualité insuffisante (image, son, taille ou durée)")
    return pb


def qualite(v: dict) -> int:
    """Palier de qualité (plus grand = mieux). Deux vidéos du même palier sont « de qualité égale »."""
    court = min(v.get("largeur") or 0, v.get("hauteur") or 0)
    return 3 if court >= 1080 else 2 if court >= 720 else 1 if not court else 0


def paroles_au_milieu(v: dict) -> bool:
    t = v.get("texte") if isinstance(v.get("texte"), dict) else {}
    return t.get("anime") is True and str(t.get("position") or "").lower() in ("milieu", "centre")


def classer(videos: list[dict], preferee: str = "bleu") -> list[dict]:
    """Ordre de préférence. La couleur vient APRÈS la qualité et la place des paroles : elle ne fait que départager."""
    p = normaliser_couleur(preferee)

    def cle(v):
        t = v.get("texte") if isinstance(v.get("texte"), dict) else {}
        return (-qualite(v), 0 if paroles_au_milieu(v) else 1,
                0 if p and normaliser_couleur(t.get("couleur")) == p else 1, str(v.get("onglet") or ""), str(v.get("nom") or ""))
    return sorted(videos, key=cle)


# ---------------------------------------------------------------- protections entre comptes
def prises(registre_natif: dict, campagne: str | None = None) -> dict[str, dict]:
    """{clé de vidéo: réservation} de toutes les vidéos natives déjà réservées ou sorties, tous comptes confondus."""
    return {k: r for k, r in (registre_natif.get("videos") or {}).items()
            if r.get("etat") != "liberee" and (campagne is None or r.get("campagne") == campagne)}


def limite_campagne(campagne: dict, compte: str, registre_natif: dict, cid: str, jour: str | None) -> int | None:
    """Vidéos encore permises par les limites PROPRES à la campagne (None = aucune limite écrite).
    `limites` : {"videos_total": n, "videos_par_compte": n, "videos_par_jour": n} — seules celles présentes comptent."""
    lim = campagne.get("limites") if isinstance(campagne.get("limites"), dict) else {}
    deja = list(prises(registre_natif, cid).values())
    restes = []
    if isinstance(lim.get("videos_total"), int):
        restes.append(lim["videos_total"] - len(deja))
    if isinstance(lim.get("videos_par_compte"), int):
        restes.append(lim["videos_par_compte"] - sum(1 for r in deja if r.get("compte") == compte))
    if isinstance(lim.get("videos_par_jour"), int) and jour:
        restes.append(lim["videos_par_jour"] - sum(1 for r in deja if r.get("jour") == jour))
    return max(0, min(restes)) if restes else None


def reserver(registre_natif: dict, v: dict, compte: str, cid: str, maintenant: str, jour: str | None = None) -> dict | None:
    """Réserve une vidéo pour un compte AVANT téléchargement et programmation. Retourne None si c'est fait, sinon la
    réservation existante qui bloque (autre compte : jamais la même vidéo sur deux comptes ; même compte : déjà prise).
    `registre_natif` est modifié sur place (l'appelant décide de l'écrire, dans le dépôt privé, avec son verrou)."""
    k = cle_video(v)
    deja = prises(registre_natif).get(k)
    if deja:
        return deja
    registre_natif.setdefault("videos", {})[k] = {"compte": compte, "campagne": cid, "etat": "prevue", "le": maintenant,
                                                 "morceau": v.get("morceau") or "", **({"jour": jour} if jour else {})}
    return None


def meme_morceau_meme_jour(registre_natif: dict, v: dict, compte: str, jour: str | None, autres_sorties: list[dict] | None = None) -> list[dict]:
    """Sorties du MÊME morceau, le même jour, sur un AUTRE compte. Le morceau peut sortir plusieurs fois ; ce qui est
    interdit, c'est le même extrait musical le même jour sur deux comptes. Une vidéo native ne dit pas quel passage
    elle contient (sauf `passage` renseigné) : sans preuve que les passages diffèrent, on prend un autre jour — même
    prudence que musique/registre.du_jour (« non_verifiable »).
    `autres_sorties` : sorties des montages personnalisés ({compte, morceau, jour, debut, fin})."""
    if not jour or not v.get("morceau"):
        return []
    out = []
    candidates = [dict(r, cle=k) for k, r in prises(registre_natif).items()] + list(autres_sorties or [])
    for r in candidates:
        if r.get("compte") == compte or r.get("jour") != jour or r.get("morceau") != v["morceau"]:
            continue
        a, b = v.get("passage"), r.get("passage") or ((r["debut"], r["fin"]) if r.get("debut") is not None and r.get("fin") is not None else None)
        if a and b and min(a[1], b[1]) - max(a[0], b[0]) <= 0.5:
            continue                                   # passages connus et distincts : permis
        out.append({"compte": r.get("compte"), "motif": "meme_extrait" if a and b else "non_verifiable"})
    return out


# ---------------------------------------------------------------- décision
def etat_bibliotheque(biblio: dict | None, r: dict, maintenant: datetime) -> str:
    """« presente », « absente », « vide », « inaccessible » (passagère) ou « inaccessible_durable »."""
    b = biblio or {}
    if b.get("etat") == "inaccessible" or b.get("erreur"):
        depuis = _instant(b.get("inaccessible_depuis"))
        durable = int(b.get("echecs") or 0) >= r["echecs_avant_bascule"] or (
            depuis is not None and maintenant - depuis >= timedelta(hours=r["heures_avant_bascule"]))
        return "inaccessible_durable" if durable else "inaccessible"
    if not b or b.get("etat") == "absente" or b.get("absente_le") or b.get("bibliotheque") is False:
        return "absente"
    return "presente" if b.get("inventaire") else "vide"


def _instant(t):
    try:
        d = datetime.fromisoformat(str(t).replace("Z", "+00:00"))
        return d if d.tzinfo else None
    except ValueError:
        return None


def decider(cfg: dict, compte: str, cid: str, campagne: dict, biblio: dict | None, registre_natif: dict,
            besoin: int, maintenant: datetime, jour: str | None = None, autres_sorties: list[dict] | None = None) -> dict:
    """Que faire pour CE compte et CETTE campagne, maintenant. Ne modifie rien.
    Retour : {mode, motif, videos (choisies, état « prevue »), a_telecharger, ecartees, attendre, a_confirmer}.
    `mode` : « bibliotheque_native », « montage_personnalise » (bascule ou stratégie du compte) ou None (rien à faire)."""
    principale, secondaire = fiches_comptes.strategie(cfg, compte)
    r = reglage(cfg)
    vide = {"videos": [], "a_telecharger": [], "ecartees": [], "attendre": False, "a_confirmer": False}
    if not r["actif"] or principale != NATIVE:
        return {**vide, "mode": MONTAGE, "motif": "strategie_du_compte" if principale != NATIVE else "bibliotheque_native_coupee"}

    def bascule(motif, **plus):
        return {**vide, "mode": secondaire if secondaire == MONTAGE else None, "motif": motif, "bascule": True, **plus}

    etat = etat_bibliotheque(biblio, r, maintenant)
    if etat == "inaccessible":
        return {**vide, "mode": NATIVE, "motif": "bibliotheque_inaccessible_passagere", "attendre": True}
    if etat != "presente":
        return bascule("bibliotheque_" + etat)
    directe = publication_directe(campagne)
    if directe == "inconnue":
        # 02/01 (décision du propriétaire) : inconnue = bloquée + question. Rien n'est supposé et on ne bascule PAS en
        # silence vers le montage personnalisé : la campagne attend la réponse.
        return {**vide, "mode": None, "motif": "publication_directe_inconnue", "a_confirmer": True}
    if directe != "autorisee":
        return bascule("publication_directe_" + directe)
    deja = prises(registre_natif)
    ecartees, bonnes = [], []
    for v in biblio["inventaire"]:
        pb = motifs_techniques(v, r)
        if cle_video(v) in deja:
            pb.append("déjà prise" + ("" if deja[cle_video(v)].get("compte") == compte else " par un autre compte"))
        conflits = meme_morceau_meme_jour(registre_natif, v, compte, jour, autres_sorties)
        if conflits:
            pb.append("même morceau le même jour sur un autre compte (extrait non distinct)")
        (ecartees.append({"nom": v.get("nom"), "onglet": v.get("onglet"), "motifs": pb}) if pb else bonnes.append(v))
    if not bonnes:
        return bascule("aucune_video_exploitable", ecartees=ecartees)
    permis = limite_campagne(campagne, compte, registre_natif, cid, jour)
    n = max(0, besoin) if permis is None else max(0, min(besoin, permis))
    if n == 0:
        return {**vide, "mode": NATIVE, "motif": "limite_de_campagne_atteinte" if permis == 0 else "aucun_besoin",
                "ecartees": ecartees}
    choisies, morceaux = [], set()
    for v in classer(bonnes, couleur_preferee(cfg, compte)):
        if len(choisies) >= n:
            break
        if jour and v.get("morceau") and v["morceau"] in morceaux:
            continue                     # règle existante : pas le même morceau deux fois le même jour sur un compte
        choisies.append(v)
        if v.get("morceau"):
            morceaux.add(v["morceau"])
    return {**vide, "mode": NATIVE, "motif": "bibliotheque_exploitable", "ecartees": ecartees,
            "videos": [{"cle": cle_video(v), "nom": v.get("nom"), "onglet": v.get("onglet"), "etat": "prevue",
                        "ecriture": "origine", "remontage": False,
                        "couleur": normaliser_couleur((v.get("texte") or {}).get("couleur"))} for v in choisies],
            "a_telecharger": [cle_video(v) for v in choisies if not v.get("telecharge")][: int(r["par_passage"])]}


# ---------------------------------------------------------------- après téléchargement
def controler(v: dict, info: dict, campagne: dict, fiche_artiste: dict, cfg: dict, decision: dict | None = None) -> list[str]:
    """Contrôles d'une vidéo native téléchargée, AVANT toute validation (vide = conforme). Réutilise les contrôles
    existants : classement technique de musique/bibliotheque, règles de musique/controles.publiable (accord de
    l'artiste, nudité, passage muet…). `info` : résultat de la sonde (musique/medias.controler) + contrôles déjà faits
    (`nudite`, `nudite_doute`, `silence_max`). L'écriture d'origine n'est jamais retouchée : si elle ne convient pas,
    la vidéo est écartée, pas corrigée."""
    from . import controles
    pb = []
    classe = bibliotheque.classer(info, v.get("onglet") or "")
    if classe == "inutilisable":
        pb.append("qualité insuffisante (image, son, taille ou durée)")
    if classe == "matiere" and not reglage(cfg)["sons_modifies"]:
        pb.append("son modifié (speed up, slowed…)")
    if publication_directe(campagne) != "autorisee":
        pb.append("publication directe non autorisée explicitement par la campagne")
    if campagne.get("statut") != "REJOINTE":
        pb.append("campagne non rejointe")
    duree = info.get("duree") or 0
    lim = campagne.get("limites") if isinstance(campagne.get("limites"), dict) else {}
    if isinstance(lim.get("duree_max"), (int, float)) and duree > lim["duree_max"]:
        pb.append("durée au-dessus de la limite du brief")
    if isinstance(lim.get("duree_min"), (int, float)) and duree < lim["duree_min"]:
        pb.append("durée au-dessous de la limite du brief")
    c = {"artiste": fiche_artiste.get("cle"), "nudite": info.get("nudite"), "nudite_doute": info.get("nudite_doute"),
         "silence_max": info.get("silence_max")}
    pb += controles.publiable(c, fiche_artiste, decision or {})
    return pb


def etat_video(d: dict) -> str | None:
    """État d'une vidéo native d'après sa décision, avec les mêmes preuves que le reste du moteur : « programmee_buffer »
    = un post Buffer est noté ; « publiee » = lien TikTok ; « soumise » = soumission 2424 confirmée."""
    if d.get("soumission_2424") == "SOUMISE" or d.get("soumise_le"):
        return "soumise"
    if d.get("lien_tiktok"):
        return "publiee"
    if any((x or {}).get("post") for x in (d.get("buffer") or {}).values()):
        return "programmee_buffer"
    if d.get("statut") == "approuve":
        return "validee"
    if d.get("statut") in ("rejete", "refuse") or d.get("opposition"):
        return None
    return "prevue"


def avancer(registre_natif: dict, cle: str, d: dict) -> str | None:
    """Reporte l'état réel d'une vidéo dans le registre natif. Une vidéo refusée est libérée (un autre compte peut la
    reprendre) ; une vidéo publiée ou soumise ne l'est jamais."""
    r = (registre_natif.get("videos") or {}).get(cle)
    if not r:
        return None
    e = etat_video(d)
    if e is None and r.get("etat") not in ("publiee", "soumise"):
        r["etat"] = "liberee"
    elif e is not None and ETATS.index(e) >= ETATS.index(r["etat"] if r.get("etat") in ETATS else "prevue"):
        r["etat"] = e
    return r["etat"]
