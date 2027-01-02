"""Fiche déclarative d'un compte de publication (chantier 6, complément « comptes »).

Une fiche décrit UN compte sans jamais porter de clé : identité, connexions (par RÉFÉRENCE de secret), direction
artistique, stratégie principale / secondaire, préférence de couleur, fréquence, horaires, réserve, état.
Elle est LUE dans les réglages existants (`chaines`, `identites`, `agence.comptes_en_pause`) : un réglage ancien,
sans aucun champ nouveau, donne exactement le comportement d'aujourd'hui (montage personnalisé, pas de stratégie
secondaire). Ce module ne publie rien, n'appelle aucun service et n'écrit aucun fichier : il ne fait que lire,
contrôler et préparer des réglages (fonctions pures), pour l'application et pour les tests à 2, 3, 5 ou 10 comptes.

  lire(cfg)                    → fiches de tous les comptes
  valider(fiche, cfg)          → raisons de refus (vide = fiche acceptable)
  dupliquer(fiche, nom)        → configuration ÉDITORIALE d'un compte recopiée, sans identifiant, accès ni historique
  ajouter(cfg, fiche)          → nouveaux réglages avec le compte en plus, TOUJOURS suspendu (activation à part)
  activer / suspendre(cfg, nom)
  parcours(fiche, cfg, ...)    → étapes du bouton « Ajouter un compte » (faites / à faire, liens officiels)
"""
from __future__ import annotations

import copy
import re

MONTAGE = "montage_personnalise"
NATIVE = "bibliotheque_native"
STRATEGIES = (MONTAGE, NATIVE)
SECRET_DEFAUT = "BUFFER_API_KEY_MUSIQUE"       # même défaut que musique/publier.py et musique/comptes.py
PROFIL_DEFAUT = None      # 02/01 : plus d'écriture par défaut. Sans identité active, run.identite_du_compte refuse le montage
REF_SECRET = re.compile(r"^BUFFER_API_KEY_[A-Z0-9_]{1,40}$")
NOM = re.compile(r"^@[A-Za-z0-9._]{2,24}$")
HEURE = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")
LIENS = {"buffer": "https://buffer.com", "buffer_api": "https://developers.buffer.com",
         "clipping_2424": "https://2424media.com", "tiktok": "https://www.tiktok.com"}
# Jamais recopié d'un compte à l'autre (identifiants, accès, historique).
PROPRES_AU_COMPTE = ("nom", "url", "buffer_cle", "buffer_id", "actif", "note", "clipping", "photo")
EDITORIAL = ("plateforme", "service", "par_jour", "heures", "themes", "strategie", "couleur_preferee", "reserve_jours",
             "regles_montage")


def _heure(h) -> str:
    return str(h) if ":" in str(h) else f"{int(h):02d}:00"


def reglage(cfg: dict) -> dict:
    """Interrupteurs du complément « comptes » (tous coupés par défaut ; absent ou invalide = coupé)."""
    c = cfg.get("comptes") if isinstance(cfg.get("comptes"), dict) else {}
    return {"cle_partagee": c.get("cle_partagee") is True}


def fiche(ch: dict, cfg: dict) -> dict:
    """Fiche d'un compte à partir de son entrée `chaines`. Aucun champ nouveau n'est exigé."""
    nom = ch.get("nom") or ""
    ident = (cfg.get("identites") or {}).get(nom) or {}
    identite_active = ident.get("actif") is True and bool(ident.get("profil"))
    strat = ch.get("strategie") if isinstance(ch.get("strategie"), dict) else {}
    heures = [_heure(h) for h in ch.get("heures") or []]
    par_jour = ch.get("par_jour", len(heures) or None)
    objectifs = (((cfg.get("agence") or {}).get("chef") or {}).get("objectifs")) or {}
    reserve = ch.get("reserve_jours")
    if reserve is None and objectifs.get("couverture_heures"):
        reserve = objectifs["couverture_heures"] / 24
    en_pause = nom in ((cfg.get("agence") or {}).get("comptes_en_pause") or [])
    clipping = ch.get("clipping") if isinstance(ch.get("clipping"), dict) else {}
    return {
        "nom": nom,
        "identite": {"plateforme": ch.get("plateforme") or "TikTok", "service": ch.get("service", "tiktok"),
                     "url": ch.get("url") or "", "photo": ch.get("photo") or ""},
        "connexions": {
            # le NOM du secret seulement ; `canal_configure` dit si un canal est renseigné, jamais lequel
            "buffer": {"secret": ch.get("buffer_cle") or SECRET_DEFAUT, "canal_configure": bool(ch.get("buffer_id"))},
            "clipping": {p: {"associe": v.get("associe") is True} for p, v in clipping.items() if isinstance(v, dict)},
        },
        "direction": {"profil": ident.get("profil") if identite_active else PROFIL_DEFAUT,
                      "variante": ident.get("variante") if identite_active else None,
                      "par_defaut": not identite_active},
        "strategie": {"principale": strat.get("principale") or MONTAGE, "secondaire": strat.get("secondaire") or None},
        "couleur_preferee": ch.get("couleur_preferee") or None,
        "frequence": {"par_jour": par_jour, "heures": heures,
                      "creneaux_semaine": par_jour * 7 if isinstance(par_jour, int) else None},
        "reserve": {"jours": reserve},
        "themes": list(ch.get("themes") or []),
        "regles_montage": copy.deepcopy(ch.get("regles_montage") or {}),
        "etat": "actif" if ch.get("actif") and not en_pause else "suspendu",
    }


def lire(cfg: dict) -> list[dict]:
    return [fiche(ch, cfg) for ch in cfg.get("chaines") or []]


def trouver(cfg: dict, nom: str) -> dict | None:
    return next((f for f in lire(cfg) if f["nom"] == nom), None)


def strategie(cfg: dict, nom: str) -> tuple[str, str | None]:
    """(principale, secondaire) d'un compte. Compte inconnu ou réglage absent : montage personnalisé seul."""
    f = trouver(cfg, nom)
    s = (f or {}).get("strategie") or {}
    principale = s.get("principale") if s.get("principale") in STRATEGIES else MONTAGE
    secondaire = s.get("secondaire") if s.get("secondaire") in STRATEGIES and s.get("secondaire") != principale else None
    return principale, secondaire


def ressemble_a_une_cle(v) -> bool:
    """Vrai si la valeur a l'air d'un secret collé (et non d'un NOM de secret)."""
    t = str(v or "")
    return bool(t) and not REF_SECRET.match(t)


def valider(f: dict, cfg: dict, nouveau: bool = False) -> list[str]:
    """Raisons qui empêchent d'enregistrer la fiche (vide = acceptable). Ne contacte aucun service."""
    pb = []
    autres = [x for x in lire(cfg) if x["nom"] != f.get("nom")]
    if not NOM.match(str(f.get("nom") or "")):
        pb.append("nom du compte attendu sous la forme @nom")
    if nouveau and any(x["nom"].lower() == str(f.get("nom") or "").lower() for x in lire(cfg)):
        pb.append("ce compte existe déjà")
    secret = ((f.get("connexions") or {}).get("buffer") or {}).get("secret")
    if secret and ressemble_a_une_cle(secret):
        pb.append("connexion Buffer : indiquer le NOM du secret, jamais la clé elle-même")
    elif secret and not reglage(cfg)["cle_partagee"] and any(
            x["connexions"]["buffer"]["secret"] == secret and x["etat"] == "actif" for x in autres) \
            and f.get("etat") == "actif":
        pb.append("ce secret Buffer sert déjà à un autre compte actif (réglage comptes.cle_partagee coupé)")
    s = f.get("strategie") or {}
    if s.get("principale") not in STRATEGIES:
        pb.append("stratégie principale inconnue")
    if s.get("secondaire") not in (None, *STRATEGIES) or (s.get("secondaire") and s.get("secondaire") == s.get("principale")):
        pb.append("stratégie secondaire inconnue ou identique à la principale")
    fr = f.get("frequence") or {}
    heures = fr.get("heures") or []
    if any(not HEURE.match(str(h)) for h in heures) or len(set(heures)) != len(heures):
        pb.append("horaires attendus sous la forme HH:MM, sans doublon")
    pj = fr.get("par_jour")
    if pj is not None and (not isinstance(pj, int) or isinstance(pj, bool) or pj < 1 or (heures and pj > len(heures))):
        pb.append("publications par jour : entre 1 et le nombre d'horaires")
    r = (f.get("reserve") or {}).get("jours")
    if r is not None and (not isinstance(r, (int, float)) or isinstance(r, bool) or r < 0 or r > 30):
        pb.append("réserve : entre 0 et 30 jours")
    return pb


def dupliquer(source: dict, nom: str) -> dict:
    """Nouvelle fiche avec la configuration ÉDITORIALE de `source` : direction artistique, stratégies, couleur,
    fréquence, horaires, réserve, thèmes, règles de montage. Ni identifiant, ni accès, ni historique ; suspendue."""
    return {
        "nom": nom,
        "identite": {"plateforme": source["identite"]["plateforme"], "service": source["identite"]["service"],
                     "url": "", "photo": ""},
        "connexions": {"buffer": {"secret": "", "canal_configure": False}, "clipping": {}},
        "direction": copy.deepcopy(source["direction"]),
        "strategie": dict(source["strategie"]),
        "couleur_preferee": source.get("couleur_preferee"),
        "frequence": copy.deepcopy(source["frequence"]),
        "reserve": dict(source["reserve"]),
        "themes": list(source.get("themes") or []),
        "regles_montage": copy.deepcopy(source.get("regles_montage") or {}),
        "etat": "suspendu",
        "duplique_de": source["nom"],
    }


def vers_chaine(f: dict) -> dict:
    """Entrée `chaines` correspondant à la fiche. Les champs par défaut ne sont pas écrits (réglage minimal)."""
    ch = {"nom": f["nom"], "plateforme": f["identite"]["plateforme"], "service": f["identite"]["service"]}
    if f["identite"].get("url"):
        ch["url"] = f["identite"]["url"]
    if f["connexions"]["buffer"].get("secret"):
        ch["buffer_cle"] = f["connexions"]["buffer"]["secret"]
    ch["actif"] = False                       # une création n'active jamais un compte
    fr = f.get("frequence") or {}
    if fr.get("par_jour") is not None:
        ch["par_jour"] = fr["par_jour"]
    if fr.get("heures"):
        ch["heures"] = list(fr["heures"])
    s = f.get("strategie") or {}
    if s.get("principale") != MONTAGE or s.get("secondaire"):
        ch["strategie"] = {"principale": s["principale"], "secondaire": s.get("secondaire")}
    for k in ("couleur_preferee", "themes", "regles_montage"):
        if f.get(k):
            ch[k] = copy.deepcopy(f[k])
    if (f.get("reserve") or {}).get("jours") is not None:
        ch["reserve_jours"] = f["reserve"]["jours"]
    return ch


def ajouter(cfg: dict, f: dict) -> dict:
    """Réglages avec le compte en plus (copie : `cfg` n'est pas modifié). Le compte est créé SUSPENDU, sans canal :
    il ne compte ni dans la capacité ni dans le planning tant qu'il n'est pas activé. Les comptes existants et leurs
    identités ne sont pas touchés. Lève ValueError si la fiche est refusée."""
    pb = valider({**f, "etat": "suspendu"}, cfg, nouveau=True)
    if pb:
        raise ValueError(" ; ".join(pb))
    out = copy.deepcopy(cfg)
    out.setdefault("chaines", []).append(vers_chaine(f))
    d = f.get("direction") or {}
    if d.get("profil") and not d.get("par_defaut"):
        # identité notée mais INACTIVE : aucun montage pour ce compte tant qu'elle n'est pas validée (plus de rose par défaut)
        out.setdefault("identites", {})[f["nom"]] = {"profil": d["profil"], "actif": False,
                                                    **({"variante": d["variante"]} if d.get("variante") else {})}
    return out


def _basculer(cfg: dict, nom: str, actif: bool) -> dict:
    out = copy.deepcopy(cfg)
    ch = next((c for c in out.get("chaines") or [] if c.get("nom") == nom), None)
    if ch is None:
        raise ValueError("compte inconnu")
    if actif:
        f = fiche({**ch, "actif": True}, out)
        pb = valider(f, out)
        if not ch.get("buffer_id"):
            pb.append("canal Buffer non renseigné")
        if pb:
            raise ValueError(" ; ".join(pb))
    ch["actif"] = actif
    return out


def activer(cfg: dict, nom: str) -> dict:
    """Active UN compte (les autres ne bougent pas). Refusé sans canal Buffer ou si la fiche est invalide.
    L'activation ne prouve pas la connexion : c'est le contrôle de musique/comptes.py qui le fait ensuite."""
    return _basculer(cfg, nom, True)


def suspendre(cfg: dict, nom: str) -> dict:
    return _basculer(cfg, nom, False)


def secrets_des_workflows(textes: list[str]) -> set[str]:
    """Noms des secrets Buffer transmis aux workflows (lus dans leur texte)."""
    return {m for t in textes for m in re.findall(r"secrets\.(BUFFER_API_KEY_[A-Z0-9_]+)", t)}


def parcours(f: dict, cfg: dict, etat_buffer: dict | None = None, secrets_workflows: set[str] | None = None) -> list[dict]:
    """Étapes du parcours « Ajouter un compte », dans l'ordre. `etat_buffer` : résultat de musique/comptes.py pour ce
    compte ({ok, etat}) s'il a déjà été contrôlé. Rien n'est vérifié ici auprès d'un service : on lit des états.
    `qui` : « proprietaire » = manipulation extérieure guidée ; « application » = réglage ; « automatique » = contrôle."""
    b = f["connexions"]["buffer"]
    secret_connu = bool(b["secret"]) and (secrets_workflows is None or b["secret"] in secrets_workflows)
    clipping = f["connexions"].get("clipping") or {}
    prouve = (etat_buffer or {}).get("ok") is True
    d = f.get("direction") or {}
    etapes = [
        ("nom", bool(NOM.match(f["nom"] or "")), "application", "Nom du compte TikTok", None),
        ("photo", bool(f["identite"].get("photo")), "application", "Photo de profil (facultative)", LIENS["tiktok"]),
        ("buffer_canal", b["canal_configure"], "proprietaire",
         "Connecter le compte TikTok à Buffer (nouveau canal)", LIENS["buffer"]),
        ("buffer_secret", secret_connu, "proprietaire",
         "Secret Buffer disponible pour les tâches planifiées (nom du secret seulement)", LIENS["buffer_api"]),
        ("buffer_verifie", prouve, "automatique", "Connexion Buffer prouvée (bon compte, canal connecté)", None),
        ("clipping", any(v.get("associe") for v in clipping.values()), "proprietaire",
         "Associer le compte à la plateforme de clipping", LIENS["clipping_2424"]),
        ("direction", not d.get("par_defaut"), "application", "Direction artistique", None),
        ("strategie", f["strategie"]["principale"] in STRATEGIES, "application", "Stratégie de production", None),
        ("frequence", bool(f["frequence"]["heures"]) and f["frequence"]["par_jour"] is not None, "application",
         "Fréquence et horaires", None),
        ("reserve", f["reserve"]["jours"] is not None, "application", "Réserve de vidéos", None),
    ]
    out = [{"cle": k, "fait": fait, "qui": qui, "titre": titre, **({"lien": lien} if lien else {})}
           for k, fait, qui, titre, lien in etapes]
    facultatives = {"photo"}
    pret = all(e["fait"] for e in out if e["cle"] not in facultatives)
    out.append({"cle": "activation", "fait": f["etat"] == "actif", "qui": "proprietaire",
                "titre": "Activation du compte (autorisation du propriétaire)", "possible": pret})
    return out


def sans_secret(objet) -> bool:
    """Vrai si la structure (fiche, parcours…) ne contient aucun identifiant de canal ni valeur de clé : seuls des
    NOMS de secrets peuvent y figurer. Sert de garde avant tout affichage ou journal."""
    if isinstance(objet, dict):
        return all(k not in ("buffer_id", "cle", "token", "jeton") and sans_secret(v) for k, v in objet.items())
    if isinstance(objet, (list, tuple)):
        return all(sans_secret(v) for v in objet)
    return True
