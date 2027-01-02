"""VALIDATION AUTOMATIQUE (01/01/2027, décision du propriétaire) : une vidéo CONFORME n'attend plus sa validation.

Chaque vidéo en attente reçoit un niveau, calculé sur le fichier réellement exporté et sur les preuves de contrôle :
  - « vert »   : tout est conforme → validée, planifiée et publiée sans clic ;
  - « orange » : une incertitude mineure (mots à confiance moyenne sur un texte de référence, avertissement léger)
                 → publiable, avec l'avertissement affiché dans Studio ;
  - « rouge »  : défaut important, décision du propriétaire, ou contrôle obligatoire ABSENT → jamais publiée seule.
Une décision du propriétaire (validée, refusée, à refaire, bloquée) passe toujours avant : elle n'est jamais modifiée ici.
Tout est COUPÉ par défaut : `validation_auto.actif` dans les réglages (réglage manquant = arrêté). Couper l'interrupteur
remet aussitôt en « à examiner » les vidéos validées automatiquement qui ne sont pas encore parties dans Buffer.
Ne concerne ni la participation aux campagnes ni la soumission des liens 2424 (réglages séparés).
"""
from __future__ import annotations

from . import calage, controles
from .commun import DATA, artiste, lire

REGLES = 2       # 2 : conditions strictes de l'ouverture acceptée sans confirmation (01/01 au soir)
ETAPES = ("production", "controle_qualite", "validation", "programmation", "publication", "correction")
DEFAUT = {"actif": False, "arret": False, "humaine_obligatoire": False,
          "production": True, "controle_qualite": True, "validation": True, "programmation": True, "publication": True,
          "correction": False, "tentatives_correction": 2, "niveaux_publiables": ["vert", "orange"],
          "erreurs_paroles_max": 0.25,   # part d'erreurs tolérée sur les mots AFFICHÉS de l'extrait (mesure `paroles_erreurs` de la vidéo)
          "ouverture_artiste": True,     # la vidéo doit commencer par l'artiste, preuve exigée sur le fichier exporté
          "ouverture_artiste_seul": False,   # 01/01 : 1re image non confirmée acceptée si une seule personne, sur une source du seul artiste
          # conditions strictes de cette acceptation (01/01 au soir) — planchers : on peut durcir, jamais assouplir
          "ouverture_visage_min": 0.20,         # hauteur du visage / hauteur de l'image, mesurée au montage (= ouverture.TRES_GROS)
          "ouverture_visage_export_min": 0.12,  # idem sur la PREMIÈRE image du fichier exporté (= ouverture.SEUL_MIN)
          "accord_min": 0.70,            # part des mots entendus affichés au bon moment, mesurée au montage
          "paroles_visibles_min": 0.70,  # part des instants vérifiés sur le fichier exporté où les paroles se voient
          "chant_visible_min": 0.85}
# texte de référence, pas une écoute seule ; « paroles_2424 » = document reçu avec la campagne (morceaux.NOMS)
OFFICIELLES = ("paroles_verifiees", "bibliotheque", "paroles_en_ligne", "fichier", "paroles_2424")
ATTENTE = (None, "", "attente", "en_attente")


def studio() -> dict:
    """Réglages choisis dans Studio (data/validation_auto.json). Fichier absent ou abîmé = rien de plus que les réglages."""
    x = lire(DATA / "validation_auto.json", {})
    return x if isinstance(x, dict) else {}


def reglage(cfg: dict, compte: str | None = None, choix: dict | None = None) -> dict:
    """Réglage effectif d'un compte : défauts ← réglages ← compte ← Studio ← Studio pour ce compte.
    `actif` exige `true` dans les réglages (décision d'activation) ; Studio peut couper, jamais allumer à sa place."""
    base = cfg.get("validation_auto") if isinstance(cfg.get("validation_auto"), dict) else {}
    choix = studio() if choix is None else choix
    choix = choix if isinstance(choix, dict) else {}
    out, abime = dict(DEFAUT), False
    sources = []
    for racine in (base, choix):                      # réglage abîmé (mauvais type) = ARRÊTÉ pour ce compte, jamais une erreur
        comptes = racine.get("comptes")
        du_compte = comptes.get(compte or "") if isinstance(comptes, dict) else None
        abime = abime or comptes is not None and not isinstance(comptes, dict) or du_compte is not None and not isinstance(du_compte, dict)
        sources += [racine, du_compte if isinstance(du_compte, dict) else {}]
    for source in sources:
        for k, v in source.items():
            if k not in DEFAUT:
                continue
            if type(v) is type(DEFAUT[k]) or isinstance(DEFAUT[k], float) and type(v) in (int, float):
                out[k] = v
            else:
                abime = True
    for k, bas, haut in (("erreurs_paroles_max", 0.0, 0.5), ("accord_min", 0.5, 1.0), ("paroles_visibles_min", 0.5, 1.0), ("chant_visible_min", 0.5, 1.0),
                         ("ouverture_visage_min", DEFAUT["ouverture_visage_min"], 0.6),
                         ("ouverture_visage_export_min", DEFAUT["ouverture_visage_export_min"], 0.6)):
        out[k] = min(haut, max(bas, float(out[k])))   # un seuil ne peut pas être abaissé sous le plancher
    out["tentatives_correction"] = min(5, max(0, out["tentatives_correction"]))
    out["niveaux_publiables"] = out["niveaux_publiables"] if isinstance(out["niveaux_publiables"], list) else []
    out["actif"] = base.get("actif") is True and not any(s.get("actif") is False for s in sources)
    out["arret"] = abime or any(s.get("arret") is True for s in sources)
    out["humaine_obligatoire"] = any(s.get("humaine_obligatoire") is True for s in sources)
    out["niveaux_publiables"] = [n for n in out["niveaux_publiables"] if n in ("vert", "orange")] or ["vert"]
    return out


def observe(cfg: dict) -> bool:
    """Les niveaux sont-ils calculés à chaque passage ? (interrupteur allumé, ou simple observation sans rien valider)"""
    base = cfg.get("validation_auto") if isinstance(cfg.get("validation_auto"), dict) else {}
    return base.get("actif") is True or base.get("observation") is True


def appliquer_reserve(cfg: dict, choix: dict | None = None) -> dict:
    """Objectifs de réserve choisis dans Studio (`reserve {jours, validees, preparation}`) → objectifs du chef d'agence.
    Seulement quand la politique est activée dans les réglages ; valeurs hors bornes ignorées. Modifie et rend `cfg`."""
    base = cfg.get("validation_auto") if isinstance(cfg.get("validation_auto"), dict) else {}
    r = (studio() if choix is None else choix).get("reserve")
    if base.get("actif") is not True or not isinstance(r, dict):
        return cfg
    obj = cfg.setdefault("agence", {}).setdefault("chef", {}).setdefault("objectifs", {})
    if type(r.get("jours")) is int and 1 <= r["jours"] <= 14:
        obj["couverture_heures"] = r["jours"] * 24
    for source, cle in (("validees", "disponibles"), ("preparation", "preparation")):
        if type(r.get(source)) is int and 0 <= r[source] <= 30:
            obj[cle] = r[source]
    return cfg


def etat(cfg: dict, maintenant: str, choix: dict | None = None) -> dict:
    """État officiel de la politique, publié à chaque passage du chef d'agence (lu par Studio)."""
    base = cfg.get("validation_auto") if isinstance(cfg.get("validation_auto"), dict) else {}
    choix = studio() if choix is None else choix
    noms = [ch.get("nom") for ch in cfg.get("chaines") or [] if ch.get("nom")]
    return {"maj": maintenant, "actif": base.get("actif") is True, "observation": base.get("observation") is True,
            "regles": REGLES, "general": reglage(cfg, None, choix), "comptes": {n: reglage(cfg, n, choix) for n in noms}}


def autorise(cfg: dict, compte: str | None, etape: str, choix: dict | None = None) -> bool:
    r = reglage(cfg, compte, choix)
    return bool(r["actif"] and not r["arret"] and not r["humaine_obligatoire"] and r.get(etape) is True)


def automatique(d: dict) -> bool:
    return d.get("approuve_par") == "auto"


def tenue(cfg: dict, d: dict, compte: str | None, choix: dict | None = None) -> bool:
    """La validation automatique de cette décision vaut-elle encore ? (interrupteur allumé, niveau toujours publiable)"""
    if not automatique(d):
        return False
    r = reglage(cfg, compte, choix)
    return autorise(cfg, compte, "validation", choix) and (d.get("validation_auto") or {}).get("niveau") in r["niveaux_publiables"]


def paroles_admises(cfg: dict, d: dict, compte: str | None, choix: dict | None = None) -> bool:
    """Paroles relues par le propriétaire, ou jugées assez fiables par une validation automatique encore en vigueur."""
    return bool(d.get("paroles_ok")) or bool(d.get("paroles_ok_auto")) and tenue(cfg, d, compte, choix)


def retirer(d: dict, motifs: list[str], maintenant: str) -> None:
    """Annule une validation AUTOMATIQUE qui ne tient plus (jamais une décision du propriétaire) et libère son créneau
    si rien n'est parti dans Buffer."""
    if not automatique(d):
        return
    for k in ("statut", "approuve_par", "approuve_le", "validation_auto", "paroles_ok_auto"):
        d.pop(k, None)
    if not d.get("buffer") and not d.get("envoi_a_verifier"):
        d.pop("prevu_le", None)
        d.pop("chaine", None)
    d["validation_retiree"] = {"le": maintenant, "motifs": motifs[:5]}


def refus_envoi(cfg: dict, c: dict, d: dict, compte: str | None, etape: str, campagne: dict | None = None,
                jour: str | None = None) -> list[str]:
    """Dernier contrôle d'une validation AUTOMATIQUE avant de planifier (`programmation`) ou d'envoyer (`publication`) :
    interrupteur, étape du compte, et niveau RECALCULÉ à l'instant. Liste vide = permis. Décision du propriétaire : []."""
    if not automatique(d):
        return []
    if not (tenue(cfg, d, compte) and autorise(cfg, compte, etape)):
        return ["validation automatique coupée pour ce compte : à valider par le propriétaire"]
    r = reglage(cfg, compte)
    n = niveau(c, dict(d, statut=None), cfg, campagne, compte, r, None, jour)
    return [] if n["niveau"] in r["niveaux_publiables"] else ["validation automatique retirée : " + " ; ".join(n["motifs"][:3] or n["avertissements"][:3])]


def _officielle(source: str) -> bool:
    return str(source or "").startswith(OFFICIELLES)


def source_du_seul_artiste(c: dict) -> bool:
    """La 1re image vient d'un fichier de l'artiste (son clip officiel ou sa banque) où personne d'autre n'est connu :
    ni invité dans le morceau de ce fichier, ni annotation passage par passage. Le moindre doute ou la moindre erreur = non."""
    from . import artistes_sources as src
    try:
        ouv = c.get("ouverture") or {}
        nom, cle = str(ouv.get("source") or "").split("#")[0], src.slug(c.get("artiste") or "")
        if not nom or not cle or not src.slug(nom).startswith(cle) or ouv.get("rang") not in (1, 3):
            return False
        _, morceaux, clips, ann = src.contexte(c["artiste"], c.get("titre_son", ""))
        prof = src.profil_fichier(nom, c["artiste"], clips, morceaux, ann)
        return not (prof["artistes"] - {cle}) and not prof.get("passages")
    except Exception:  # noqa: BLE001
        return False


def ouverture_refus(c: dict, r: dict, preuve: bool | None = None) -> list[str]:
    """Décision du propriétaire (01/01) : sans sa confirmation, la 1re image ne passe que sous des conditions STRICTES, toutes
    exigées. Rend ce qui manque ([] = admise, comme ouverture PROBABLE — jamais « confirmée »). Le moindre doute = refus.
      1. interrupteur `ouverture_artiste_seul` allumé ;
      2. ouverture choisie au montage, sur le clip officiel ou la banque du SEUL artiste (aucun invité connu sur le fichier) ;
      3. une seule personne ;
      4. visage assez grand : ≥ `ouverture_visage_min` de la hauteur de l'image ;
      5. visage net et de face PROUVÉ : `net` vrai dans la fiche ; une fiche ancienne sans `net` n'est pas une preuve, sauf si
         la première image du fichier exporté a été mesurée de face (le contrôle d'export ne mesure ni le flou ni autre chose) ;
      6. première image du fichier exporté vérifiée : visage ≥ `ouverture_visage_export_min` sur l'image 0 elle-même, une seule
         personne quand c'est mesuré, et miniature non remplacée après le montage ;
      7. passage jamais corrigé par le propriétaire (« ce n'est pas l'artiste »)."""
    from . import ouverture as ouv_
    ouv = c.get("ouverture") or {}
    ex = c.get("controle_export") if isinstance(c.get("controle_export"), dict) else {}
    vue = ex.get("ouverture") if isinstance(ex.get("ouverture"), dict) else {}
    une = vue.get("premiere") if isinstance(vue.get("premiere"), dict) else {}
    preuve = vue.get("visage_debut") is True if preuve is None else preuve
    non = []
    if r.get("ouverture_artiste_seul") is not True:
        return ["acceptation sans confirmation coupée"]
    if not ouv.get("exigee") or ouv.get("epuisee") or not str(ouv.get("motif") or "").startswith("confirmer que c'est bien l'artiste"):
        non.append("aucune ouverture propre choisie au montage")
    if ouv.get("seul") is not True:
        non.append("plusieurs personnes")
    try:
        visage = float(ouv.get("visage") or 0)
    except (TypeError, ValueError):
        visage = 0.0
    if visage < float(r.get("ouverture_visage_min") or DEFAUT["ouverture_visage_min"]):
        non.append(f"visage trop petit ({visage:.2f} de la hauteur, {float(r.get('ouverture_visage_min') or DEFAUT['ouverture_visage_min']):.2f} exigé)")
    if ouv.get("net") is not True and not (ouv.get("net") is None and une.get("de_face") is True
                                           and float(une.get("taille") or 0) >= ouv_.NET):
        non.append("visage flou ou de profil" if ouv.get("net") is False else "netteté du visage non prouvée (fiche ancienne)")
    tailles = vue.get("tailles") if isinstance(vue.get("tailles"), list) else []
    try:
        premiere = float(tailles[0]) if tailles else 0.0
    except (TypeError, ValueError):
        premiere = 0.0
    if not preuve or premiere < float(r.get("ouverture_visage_export_min") or DEFAUT["ouverture_visage_export_min"]):
        non.append(f"visage non retrouvé sur la première image du fichier exporté ({premiere:.2f})")
    if une.get("visages") is not None and une.get("visages") != 1:
        non.append("plusieurs personnes sur la première image du fichier exporté")
    if c.get("ouverture_corrigee"):
        non.append("miniature remplacée après le montage : les mesures ne décrivent plus la première image")
    if not non and not source_du_seul_artiste(c):
        non.append("source partagée avec un autre artiste, ou qui n'est ni son clip ni sa banque")
    if not non:
        try:
            from . import ouvertures_validees as ov
            x = ov.passage(c)
            if not x or ov.etat_passage(ov.lire_biblio(), c.get("artiste"), x[0], x[1]) == "exclu":
                non.append("passage déjà corrigé par toi, ou introuvable dans la fiche")
        except Exception:  # noqa: BLE001 - bibliothèque illisible : jamais une acceptation
            non.append("bibliothèque des ouvertures illisible")
    return non


def ouverture_admise(c: dict, r: dict, preuve: bool | None = None) -> bool:
    return not ouverture_refus(c, r, preuve)


def identite_ouverture(c: dict, d: dict, r: dict, preuve: bool, manque: list[str] | None = None) -> str:
    """Ce qu'on SAIT de la personne sur la première image — jamais confondu :
      « confirmee »   : le propriétaire l'a validée lui-même (cette vidéo, ce passage de sa bibliothèque, ou une annotation) ;
      « choisie »     : moment désigné à la main ; « fournie » : vidéo de base donnée par le propriétaire ;
      « probable »    : acceptée par la règle stricte, sans lui (provenance + un visage ne prouvent pas l'identité) ;
      « a_confirmer » : il doit la regarder ; « non_prouvee » : rien ne montre l'artiste au début du fichier exporté."""
    ouv = c.get("ouverture") or {}
    if d.get("ouverture_ok") or d.get("statut") == "approuve" and d.get("approuve_par") not in ("exception", "auto"):
        return "confirmee"
    if not (ouv.get("exigee") and preuve):
        return "non_prouvee"
    if ouv.get("a_verifier") or c.get("ouverture_corrigee"):
        return "a_confirmer" if (ouverture_refus(c, r, preuve) if manque is None else manque) else "probable"
    return "choisie" if ouv.get("choisie") else ouv.get("identite") if ouv.get("identite") in ("confirmee", "fournie") else "confirmee"


def accord_mesure(c: dict) -> float | None:
    """Part des mots entendus affichés au bon moment, telle que mesurée au montage (None = pas de mesure)."""
    ctl = c.get("controle_paroles") if isinstance(c.get("controle_paroles"), dict) else None
    return ((ctl or {}).get("mesures") or {}).get("accord")


def motifs_paroles(c: dict, d: dict, r: dict) -> tuple[list[str], list[str]]:
    """(rouges, oranges) des PAROLES d'une vidéo : texte de référence, mots cachés, synchronisation mesurée, passage.
    Fonction pure, partagée par `niveau` (vidéo montée) et par le contrôle avant montage (vidéo pas encore rendue) :
    les deux appliquent exactement les mêmes définitions et les mêmes seuils (`accord_min`)."""
    rouges, oranges = [], []
    defaut = calage.defaut_livre(c)
    ctl = c.get("controle_paroles") if isinstance(c.get("controle_paroles"), dict) else None
    niv = c.get("paroles_niveaux") or {}
    caches = int(niv.get("faible") or 0) + int(niv.get("incomprehensible") or 0)
    acc = accord_mesure(c)
    legeres = [a for a in (ctl or {}).get("anomalies") or [] if a.get("gravite") != "grave"]
    if defaut:
        rouges.append("paroles mal synchronisées : " + defaut[:120])
    if c.get("revision_paroles_requise") and not d.get("paroles_ok"):
        rouges.append("paroles corrigées depuis le montage : nouvelle version requise")
    mes = c.get("paroles_erreurs") if isinstance(c.get("paroles_erreurs"), dict) else None
    if mes and not d.get("paroles_ok"):       # texte affiché comparé au texte de référence (mesure faite par qui fabrique la vidéo)
        taux = mes.get("taux")
        if mes.get("graves"):
            rouges.append("erreur de paroles qui change le sens : ta validation est demandée")
        if not isinstance(taux, (int, float)) or isinstance(taux, bool):
            rouges.append("erreurs de paroles non mesurées")
        elif taux > r["erreurs_paroles_max"] + 1e-9:
            rouges.append(f"{int(round(taux * 100))} % d'erreurs sur les paroles affichées ({int(round(r['erreurs_paroles_max'] * 100))} % tolérés)")
        elif taux > 0:
            oranges.append(f"{int(round(taux * 100))} % d'erreurs sur les paroles affichées (toléré)")
    if c.get("passage_doute") and not d.get("paroles_ok"):
        rouges.append("passage du morceau incertain")
    if not d.get("paroles_ok") and (c.get("paroles_mots") or c.get("paroles") or c.get("texte") in ("paroles", "tout")):
        verifiees = c.get("paroles_source") == "paroles_verifiees" and not c.get("paroles_a_verifier")
        if verifiees:                       # texte validé par le propriétaire pour ce passage : seul le rendu compte
            oranges += [str(a.get("detail"))[:100] for a in legeres if a.get("genre") != "chant_inconnu"]
        else:
            if ctl is None:
                rouges.append("contrôle des paroles indisponible")
            if caches:
                rouges.append(f"{caches} mot(s) trop incertain(s), cachés à l'écran")
            if not _officielle(c.get("paroles_source")):    # même sans mot douteux : l'écoute seule ne prouve pas le texte
                rouges.append("paroles transcrites à l'écoute, sans texte de référence")
            if ctl is not None and acc is None:
                rouges.append("synchronisation des paroles non mesurée")
            elif acc is not None and acc < r["accord_min"]:
                rouges.append(f"synchronisation incertaine ({int(acc * 100)} % des mots au bon moment, {int(r['accord_min'] * 100)} % exigés)")
            if c.get("paroles_a_verifier"):
                oranges.append(f"{int(niv.get('moyenne') or 0)} mot(s) à confiance moyenne sur {sum(int(v or 0) for v in niv.values())}"
                               + (f", {int(acc * 100)} % des mots au bon moment" if acc is not None else ""))
            oranges += [str(a.get("detail"))[:100] for a in legeres]
    return rouges, oranges


def erreurs_paroles(affiches: list[str], reference: list[str]) -> dict:
    """Mots AFFICHÉS comparés au texte de référence du même passage → {affiches, erreurs, taux, exemples}. Une erreur = un
    mot affiché qui n'est pas à sa place dans la référence (remplacé ou en trop). Les mots de la référence non affichés ne
    comptent pas ici (c'est le contrôle des paroles visibles). Aucun mot affiché : taux None (rien à juger)."""
    import difflib
    a = [calage.norm(m) for m in affiches or []]
    a = [m for m in a if m]
    b = [m for m in (calage.norm(m) for m in reference or []) if m]
    if not a:
        return {"affiches": 0, "erreurs": 0, "taux": None, "exemples": []}
    bons, exemples = 0, []
    for op, i0, i1, j0, j1 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            bons += i1 - i0
        elif i1 > i0 and len(exemples) < 12:
            exemples.append({"affiche": " ".join(a[i0:i1]), "reference": " ".join(b[j0:j1])})
    return {"affiches": len(a), "erreurs": len(a) - bons, "taux": round((len(a) - bons) / len(a), 3), "exemples": exemples}


def du_proprietaire_texte(d: dict) -> bool:
    """Vidéo approuvée par le propriétaire lui-même (ni « exception » ni « auto ») : il a vu l'image."""
    return d.get("statut") == "approuve" and d.get("approuve_par") not in ("exception", "auto")


def niveau(c: dict, d: dict, cfg: dict, campagne: dict | None = None, compte: str | None = None, r: dict | None = None,
           conflit: dict | None = None, jour: str | None = None, double: bool = False) -> dict:
    """{niveau, motifs (rouges), avertissements (oranges), preuves}. Aucune écriture, aucune lecture réseau."""
    r = r or reglage(cfg, compte)
    rouges, oranges = [], []
    # ---- décisions et blocages explicites : jamais contournés
    if d.get("opposition") or d.get("statut") in ("rejete", "refuse", "opposition"):
        rouges.append("refusée par le propriétaire")
    if d.get("statut") == "bloque" or d.get("motif_blocage"):
        rouges.append("bloquée : " + str(d.get("motif_blocage") or "décision enregistrée")[:120])
    if d.get("verification_requise"):
        rouges.append("vérification demandée : " + str(d["verification_requise"])[:120])
    if isinstance(d.get("a_refaire"), dict) and not d["a_refaire"].get("fait") and not d["a_refaire"].get("abandonne_le"):
        rouges.append("modification demandée, nouvelle version attendue")
    if d.get("validation_personnelle"):
        rouges.append("validation personnelle demandée pour cette vidéo")
    if c.get("essai") or c.get("demo"):
        rouges.append("essai : jamais publié")
    if c.get("ecartee") or c.get("remplacee_par"):
        rouges.append("écartée ou remplacée")
    if double and not conflit:
        rouges.append("une autre version de cette vidéo est déjà planifiée")
    if conflit:
        rouges.append("extraits trop proches de " + str(conflit.get("avec") or "une autre vidéo du même morceau"))
    # 02/01 : vidéo NATIVE d'une bibliothèque de clips (jamais montée par le moteur) → ses propres preuves
    if c.get("mode") == "native":
        from . import native_entree
        res = native_entree.niveau(c, d, cfg, campagne, compte, rouges, jour or (_jour(cfg) if campagne is not None else None))
        res["preuves"]["regles"] = REGLES
        return res
    # ---- preuves du fichier exporté : absentes = contrôle obligatoire indisponible
    if (c.get("controle_qualite") or {}).get("ok") is not True:
        rouges.append("contrôle qualité absent ou en échec")
    ex = c.get("controle_export")
    if not isinstance(ex, dict):
        rouges.append("contrôle du fichier exporté indisponible")
    elif ex.get("ok") is not True:
        rouges.append("fichier exporté non conforme : " + "; ".join(map(str, ex.get("motifs") or []))[:160])
    else:
        p = ex.get("paroles") or {}
        if not p.get("regardes"):
            rouges.append("paroles non vérifiées sur le fichier exporté")
        else:
            if p.get("visibles", 0) / p["regardes"] < r["paroles_visibles_min"]:
                rouges.append(f"paroles visibles sur {p.get('visibles', 0)}/{p['regardes']} instants du fichier")
            if p.get("premier_visible") is False:
                rouges.append("paroles absentes au début du chant")
        ch = ex.get("chant") or {}
        if ch.get("regardes"):
            if ch.get("visibles", 0) / ch["regardes"] < r["chant_visible_min"]:
                rouges.append(f"passage chanté sans paroles ({ch.get('visibles', 0)}/{ch['regardes']} instants)")
            elif ch.get("manquants"):
                oranges.append(f"{len(ch['manquants'])} instant(s) chanté(s) sans mot visible")
        if ex.get("ecart_son") is None:               # mesure absente ou impossible : contrôle obligatoire indisponible
            rouges.append("décalage entre le son et les paroles non mesuré sur le fichier")
        elif abs(float(ex["ecart_son"])) > 0.2:
            rouges.append(f"son décalé de {ex['ecart_son']} s sur le fichier")
        if p.get("regardes") and not ch.get("regardes"):
            oranges.append("paroles pendant le chant non vérifiées instant par instant")
        exigee = (c.get("ouverture") or {}).get("exigee")
        for a in ex.get("avertissements") or []:
            if "non mesuré" not in str(a):
                (rouges if exigee and "artiste" in str(a) else oranges).append(str(a)[:120])
    # texte incrusté que le recadrage n'a pas pu sortir de l'image (bilan écrit par le montage quand le suivi est actif) :
    # jamais de validation automatique, le propriétaire regarde
    reste = (c.get("cadrage_intelligent") or {}).get("a_ecarter") if isinstance(c.get("cadrage_intelligent"), dict) else None
    if reste and not du_proprietaire_texte(d):
        rouges.append(f"texte incrusté encore visible sur {len(reste)} plan(s) de la vidéo")
    if c.get("format") != "1080x1920":
        rouges.append(f"format {c.get('format') or 'inconnu'} (1080x1920 exigé)")
    try:
        if not c.get("duree_libre") and not 30 <= float(c.get("duree")) <= 45:
            rouges.append(f"durée {float(c.get('duree')):.0f} s hors 30–45 s")
    except (TypeError, ValueError):
        rouges.append("durée inconnue")
    ouv = c.get("ouverture") or {}
    du_proprietaire = d.get("statut") == "approuve" and d.get("approuve_par") not in ("exception", "auto")
    # 01/01 (refus de M0233 par le propriétaire) : la vidéo doit COMMENCER par l'artiste. Sans preuve sur le fichier exporté
    # (ouverture choisie au montage ET visage retrouvé sur les premières images), jamais de validation automatique.
    preuve = isinstance(ex, dict) and ((ex.get("ouverture") or {}).get("visage_debut") is True)
    if r.get("ouverture_artiste", True) and not (ouv.get("exigee") and preuve) and not d.get("ouverture_ok") and not du_proprietaire:
        rouges.append("début avec l'artiste non prouvé sur le fichier exporté")
    # miniature remplacée après le montage : la fiche ne décrit plus la première image → à confirmer, même notée sûre
    a_voir = bool((ouv.get("a_verifier") or ouv.get("exigee") and c.get("ouverture_corrigee")) and not d.get("ouverture_ok")
                  and not du_proprietaire)
    manque = ouverture_refus(c, r, preuve) if a_voir else []
    identite = identite_ouverture(c, d, r, preuve, manque)
    if a_voir:
        if identite == "probable":
            oranges.append("ouverture PROBABLE, non confirmée par toi : une seule personne, de face, visage à "
                           f"{float(ouv.get('visage') or 0):.2f} de la hauteur, image du clip ou de la banque de l'artiste")
        else:
            manque = manque if r.get("ouverture_artiste_seul") is True else []
            rouges.append("ouverture : " + str(ouv.get("motif") or "première image à confirmer")[:100]
                          + (" — " + " ; ".join(manque[:2]) if manque else ""))
    # ---- règles de publication (accord de l'artiste, nudité, silence, visuels, compte et écriture)
    fiche = artiste(cfg, c.get("artiste"))
    rouges += [m for m in controles.publiable(c, fiche, dict(d, paroles_ok=True, ouverture_ok=True))]
    if fiche.get("contenu_de_marque"):
        rouges.append("contenu de marque : option à cocher à la main dans TikTok")
    if d.get("son_tiktok"):
        rouges.append("son TikTok imposé : publication à la main")
    if cfg.get("son_tiktok_obligatoire") and not d.get("son_tiktok_ok"):
        rouges.append("son TikTok à choisir dans l'appli")
    if c.get("controle_paroles_v4") and not d.get("paroles_ok"):
        rouges.append("paroles corrigées depuis le montage (contrôle V4) : à relire")
    if campagne is not None:
        from . import exploitation
        if not compte:
            rouges.append("aucun compte attribué")
        if not exploitation.campagne_ok(campagne, jour or _jour(cfg)):
            rouges.append("campagne terminée, suspendue ou sans budget")
        elif exploitation.brief_refuse(c, campagne):
            rouges.append("incompatible avec le brief de la campagne")
    # ---- paroles (mêmes définitions que le contrôle AVANT montage : avant_montage.prevoir)
    rp, op = motifs_paroles(c, d, r)
    rouges += rp
    oranges += op
    acc = accord_mesure(c)
    rouges, oranges = list(dict.fromkeys(rouges)), list(dict.fromkeys(oranges))
    return {"niveau": "rouge" if rouges else "orange" if oranges else "vert", "motifs": rouges, "avertissements": oranges,
            "preuves": {"export": bool(isinstance(ex, dict) and ex.get("ok") is True), "paroles_source": c.get("paroles_source"),
                        "accord": acc, "regles": REGLES, "ouverture": identite},
            "ouverture": identite}


def _jour(cfg: dict) -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo(cfg.get("fuseau", "Europe/Paris"))).date().isoformat()


def tentatives(c: dict, clips: list[dict]) -> int:
    """Nombre de corrections déjà faites dans la lignée de cette vidéo (M0233 ← M0197 : 1)."""
    par_code, n, vus = {x.get("code"): x for x in clips}, 0, set()
    while c and c.get("corrige_de") and c["corrige_de"] not in vus:
        vus.add(c["corrige_de"])
        n += 1
        c = par_code.get(c["corrige_de"])
    return n


def passer(cfg: dict, clips: list[dict], decisions: dict, camps: dict, tableau: dict, maintenant: str,
           choix: dict | None = None, jour: str | None = None) -> dict:
    """Un passage : note le niveau de chaque vidéo en attente, valide les conformes si l'interrupteur le permet, et
    demande le remplacement des extraits en conflit (au plus `tentatives_correction` par lignée) si `correction` est allumé.
    Ne programme et ne publie rien : le planning et l'envoi gardent tous leurs contrôles."""
    choix = studio() if choix is None else choix
    res = {"validees": [], "oranges": [], "rouges": [], "corrections": [], "interventions": [], "retirees": []}
    for c in clips:
        v = (tableau.get("videos") or {}).get(c.get("code")) or {}
        d0 = decisions.get(c.get("id")) or {}
        if automatique(d0) and not d0.get("buffer") and v.get("etat") in ("pret", "planifie", "examiner", "paroles", "qualite"):
            # déjà validée automatiquement, pas encore partie : réévaluée à chaque passage (règle, fiche ou seuil changés)
            motifs = refus_envoi(cfg, c, d0, v.get("compte"), "validation", camps.get(d0.get("campagne")) or {}, jour) \
                if observe(cfg) else ["validation automatique coupée"]
            if motifs:
                retirer(d0, motifs, maintenant)
                res["retirees"].append(c["code"])
            continue
        if v.get("etat") not in ("examiner", "paroles"):
            continue
        d = decisions.setdefault(c["id"], {})
        compte = v.get("compte")
        r = reglage(cfg, compte, choix)
        conflit = v.get("conflit_extraits")
        n = niveau(c, d, cfg, camps.get(d.get("campagne")) or {}, compte, r, conflit, jour, bool(v.get("double")))
        note = {"niveau": n["niveau"], "motifs": n["motifs"], "avertissements": n["avertissements"], "ouverture": n.get("ouverture", "")}
        if {k: (d.get("controle_auto") or {}).get(k) for k in note} != note:
            d["controle_auto"] = {**note, "le": maintenant, "regles": REGLES}
        res["rouges" if n["niveau"] == "rouge" else "oranges" if n["niveau"] == "orange" else "validees"].append(c["code"])
        if n["niveau"] == "rouge":
            if d.get("statut") not in ATTENTE:          # décision déjà prise (propriétaire, exception) : jamais de correction seule
                res["interventions"].append({"code": c["code"], "motifs": n["motifs"]})
                continue
            if conflit and v.get("conflit_extraits") and len(n["motifs"]) == 1 and autorise(cfg, compte, "correction", choix):
                plans = sorted({int(p) for p in (v["conflit_extraits"].get("plans") or []) if str(p).isdigit()})
                if plans and tentatives(c, clips) < int(r["tentatives_correction"]) and not d.get("a_refaire"):
                    d["a_refaire"] = {"consignes": "Remplacer les extraits " + ", ".join(map(str, plans)), "demande_le": maintenant,
                                      "par": "auto", "tentative": tentatives(c, clips) + 1}
                    res["corrections"].append(c["code"])
                    continue
            # (jamais quand la matière de l'artiste est épuisée : refaire donnerait la même vidéo rouge, sans fin)
            if (all(m.startswith("ouverture") or "premières images" in m for m in n["motifs"]) and not d.get("a_refaire")
                    and not (c.get("ouverture") or {}).get("epuisee") and autorise(cfg, compte, "correction", choix) and tentatives(c, clips) < int(r["tentatives_correction"])):
                d["a_refaire"] = {"consignes": "Changer la première image", "demande_le": maintenant, "par": "auto",
                                  "tentative": tentatives(c, clips) + 1}     # première image sans l'artiste : nouvelle ouverture
                res["corrections"].append(c["code"])
                continue
            res["interventions"].append({"code": c["code"], "motifs": n["motifs"]})
            continue
        if d.get("statut") not in ATTENTE or not autorise(cfg, compte, "validation", choix) or n["niveau"] not in r["niveaux_publiables"]:
            continue
        d.update(statut="approuve", approuve_par="auto", approuve_le=maintenant,
                 validation_auto={"niveau": n["niveau"], "avertissements": n["avertissements"], "le": maintenant, "regles": REGLES,
                                  "ouverture": n.get("ouverture", "")})      # « probable » reste écrit : jamais compté comme une confirmation
        if c.get("paroles_a_verifier"):
            d["paroles_ok_auto"] = True
    ids = {c.get("code"): c["id"] for c in clips}
    res["validees"] = [k for k in res["validees"] + res["oranges"] if automatique(decisions.get(ids[k]) or {})]
    return res


def interventions(clips: list[dict], decisions: dict, tableau: dict | None = None) -> list[dict]:
    """Une seule intervention par morceau et passage quand plusieurs vidéos partagent le même problème de paroles.
    Seulement les vidéos encore en attente dans le stock (ni refusées, ni validées à la main, ni terminées)."""
    groupes: dict = {}
    vivants = (tableau or {}).get("videos")
    for c in clips:
        a = (decisions.get(c["id"]) or {}).get("controle_auto") or {}
        if a.get("niveau") != "rouge" or vivants is not None and (vivants.get(c.get("code")) or {}).get("etat") not in ("examiner", "paroles"):
            continue
        paroles = [m for m in a.get("motifs") or [] if "parole" in m or "synchronisation" in m or "mot(s)" in m or "passage du morceau" in m]
        cle = (c.get("paroles_cle") or f"{c.get('artiste')}|{c.get('titre_son')}", round(float(c.get("debut") or 0)), round(float(c.get("fin") or 0))) \
            if paroles else ("autre", c.get("code"), 0)
        g = groupes.setdefault(cle, {"artiste": c.get("artiste"), "titre": c.get("titre_son"), "debut": c.get("debut"), "fin": c.get("fin"),
                                     "type": "paroles" if paroles else "autre", "codes": [], "motifs": []})
        g["codes"].append(c["code"])
        g["motifs"] = list(dict.fromkeys(g["motifs"] + (paroles or a.get("motifs") or [])))
    return sorted(groupes.values(), key=lambda g: (-len(g["codes"]), str(g["titre"])))
