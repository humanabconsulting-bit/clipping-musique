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

REGLES = 1
ETAPES = ("production", "controle_qualite", "validation", "programmation", "publication", "correction")
DEFAUT = {"actif": False, "arret": False, "humaine_obligatoire": False,
          "production": True, "controle_qualite": True, "validation": True, "programmation": True, "publication": True,
          "correction": False, "tentatives_correction": 2, "niveaux_publiables": ["vert", "orange"],
          "accord_min": 0.70,            # part des mots entendus affichés au bon moment, mesurée au montage
          "paroles_visibles_min": 0.70,  # part des instants vérifiés sur le fichier exporté où les paroles se voient
          "chant_visible_min": 0.85}
OFFICIELLES = ("paroles_verifiees", "bibliotheque", "paroles_en_ligne", "fichier")   # texte de référence, pas une écoute seule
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
    out = dict(DEFAUT)
    for source in (base, (base.get("comptes") or {}).get(compte or "") or {}, choix, (choix.get("comptes") or {}).get(compte or "") or {}):
        for k, v in source.items():
            if k in DEFAUT and type(v) is type(DEFAUT[k]):
                out[k] = v
    sources = (base, (base.get("comptes") or {}).get(compte or "") or {}, choix, (choix.get("comptes") or {}).get(compte or "") or {})
    out["actif"] = base.get("actif") is True and not any(s.get("actif") is False for s in sources)
    out["arret"] = any(s.get("arret") is True for s in sources)
    out["humaine_obligatoire"] = any(s.get("humaine_obligatoire") is True for s in sources)
    out["niveaux_publiables"] = [n for n in out["niveaux_publiables"] if n in ("vert", "orange")]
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


def _officielle(source: str) -> bool:
    return str(source or "").startswith(OFFICIELLES)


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
        if abs(float(ex.get("ecart_son") or 0)) > 0.2:
            rouges.append(f"son décalé de {ex['ecart_son']} s sur le fichier")
        exigee = (c.get("ouverture") or {}).get("exigee")
        for a in ex.get("avertissements") or []:
            (rouges if exigee and "artiste" in str(a) else oranges).append(str(a)[:120])
    if c.get("format") != "1080x1920":
        rouges.append(f"format {c.get('format') or 'inconnu'} (1080x1920 exigé)")
    try:
        if not c.get("duree_libre") and not 30 <= float(c.get("duree")) <= 45:
            rouges.append(f"durée {float(c.get('duree')):.0f} s hors 30–45 s")
    except (TypeError, ValueError):
        rouges.append("durée inconnue")
    ouv = c.get("ouverture") or {}
    if ouv.get("a_verifier") and not d.get("ouverture_ok"):
        rouges.append("ouverture : " + str(ouv.get("motif") or "artiste non confirmé")[:100])
    # ---- règles de publication (accord de l'artiste, nudité, silence, visuels, compte et écriture)
    fiche = artiste(cfg, c.get("artiste"))
    rouges += [m for m in controles.publiable(c, fiche, dict(d, paroles_ok=True, ouverture_ok=True))]
    if fiche.get("contenu_de_marque"):
        rouges.append("contenu de marque : option à cocher à la main dans TikTok")
    if d.get("son_tiktok"):
        rouges.append("son TikTok imposé : publication à la main")
    if campagne is not None:
        from . import exploitation
        if not compte:
            rouges.append("aucun compte attribué")
        if not exploitation.campagne_ok(campagne, jour or _jour(cfg)):
            rouges.append("campagne terminée, suspendue ou sans budget")
        elif exploitation.brief_refuse(c, campagne):
            rouges.append("incompatible avec le brief de la campagne")
    # ---- paroles
    defaut = calage.defaut_livre(c)
    ctl = c.get("controle_paroles") if isinstance(c.get("controle_paroles"), dict) else None
    niv = c.get("paroles_niveaux") or {}
    caches = int(niv.get("faible") or 0) + int(niv.get("incomprehensible") or 0)
    acc = ((ctl or {}).get("mesures") or {}).get("accord")
    legeres = [a for a in (ctl or {}).get("anomalies") or [] if a.get("gravite") != "grave"]
    if defaut:
        rouges.append("paroles mal synchronisées : " + defaut[:120])
    if c.get("revision_paroles_requise") and not d.get("paroles_ok"):
        rouges.append("paroles corrigées depuis le montage : nouvelle version requise")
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
            if c.get("paroles_a_verifier") and not _officielle(c.get("paroles_source")):
                rouges.append("paroles transcrites à l'écoute, sans texte de référence")
            if ctl is not None and acc is None:
                rouges.append("synchronisation des paroles non mesurée")
            elif acc is not None and acc < r["accord_min"]:
                rouges.append(f"synchronisation incertaine ({int(acc * 100)} % des mots au bon moment, {int(r['accord_min'] * 100)} % exigés)")
            if c.get("paroles_a_verifier"):
                oranges.append(f"{int(niv.get('moyenne') or 0)} mot(s) à confiance moyenne sur {sum(int(v or 0) for v in niv.values())}"
                               + (f", {int(acc * 100)} % des mots au bon moment" if acc is not None else ""))
            oranges += [str(a.get("detail"))[:100] for a in legeres]
    rouges, oranges = list(dict.fromkeys(rouges)), list(dict.fromkeys(oranges))
    return {"niveau": "rouge" if rouges else "orange" if oranges else "vert", "motifs": rouges, "avertissements": oranges,
            "preuves": {"export": bool(isinstance(ex, dict) and ex.get("ok") is True), "paroles_source": c.get("paroles_source"),
                        "accord": acc, "regles": REGLES}}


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
    res = {"validees": [], "oranges": [], "rouges": [], "corrections": [], "interventions": []}
    for c in clips:
        v = (tableau.get("videos") or {}).get(c.get("code")) or {}
        if v.get("etat") not in ("examiner", "paroles"):
            continue
        d = decisions.setdefault(c["id"], {})
        compte = v.get("compte")
        r = reglage(cfg, compte, choix)
        conflit = v.get("conflit_extraits")
        n = niveau(c, d, cfg, camps.get(d.get("campagne")) or {}, compte, r, conflit, jour, bool(v.get("double")))
        note = {"niveau": n["niveau"], "motifs": n["motifs"], "avertissements": n["avertissements"]}
        if {k: (d.get("controle_auto") or {}).get(k) for k in note} != note:
            d["controle_auto"] = {**note, "le": maintenant, "regles": REGLES}
        res["rouges" if n["niveau"] == "rouge" else "oranges" if n["niveau"] == "orange" else "validees"].append(c["code"])
        if n["niveau"] == "rouge":
            if conflit and v.get("conflit_extraits") and len(n["motifs"]) == 1 and autorise(cfg, compte, "correction", choix):
                plans = sorted({int(p) for p in (v["conflit_extraits"].get("plans") or []) if str(p).isdigit()})
                if plans and tentatives(c, clips) < int(r["tentatives_correction"]) and not d.get("a_refaire"):
                    d["a_refaire"] = {"consignes": "Remplacer les extraits " + ", ".join(map(str, plans)), "demande_le": maintenant,
                                      "par": "auto", "tentative": tentatives(c, clips) + 1}
                    res["corrections"].append(c["code"])
                    continue
            if (all(m.startswith("ouverture") or "premières images" in m for m in n["motifs"]) and not d.get("a_refaire")
                    and autorise(cfg, compte, "correction", choix) and tentatives(c, clips) < int(r["tentatives_correction"])):
                d["a_refaire"] = {"consignes": "Changer la première image", "demande_le": maintenant, "par": "auto",
                                  "tentative": tentatives(c, clips) + 1}     # première image sans l'artiste : nouvelle ouverture
                res["corrections"].append(c["code"])
                continue
            res["interventions"].append({"code": c["code"], "motifs": n["motifs"]})
            continue
        if d.get("statut") not in ATTENTE or not autorise(cfg, compte, "validation", choix) or n["niveau"] not in r["niveaux_publiables"]:
            continue
        d.update(statut="approuve", approuve_par="auto", approuve_le=maintenant,
                 validation_auto={"niveau": n["niveau"], "avertissements": n["avertissements"], "le": maintenant, "regles": REGLES})
        if c.get("paroles_a_verifier"):
            d["paroles_ok_auto"] = True
    res["validees"] = [k for k in res["validees"] + res["oranges"]
                       if automatique(decisions.get(next(c["id"] for c in clips if c.get("code") == k), {}))]
    return res


def interventions(clips: list[dict], decisions: dict) -> list[dict]:
    """Une seule intervention par morceau et passage quand plusieurs vidéos partagent le même problème de paroles."""
    groupes: dict = {}
    for c in clips:
        a = (decisions.get(c["id"]) or {}).get("controle_auto") or {}
        if a.get("niveau") != "rouge":
            continue
        paroles = [m for m in a.get("motifs") or [] if "parole" in m or "synchronisation" in m or "mot(s)" in m or "passage du morceau" in m]
        cle = (c.get("paroles_cle") or f"{c.get('artiste')}|{c.get('titre_son')}", round(float(c.get("debut") or 0)), round(float(c.get("fin") or 0))) \
            if paroles else ("autre", c.get("code"), 0)
        g = groupes.setdefault(cle, {"artiste": c.get("artiste"), "titre": c.get("titre_son"), "debut": c.get("debut"), "fin": c.get("fin"),
                                     "type": "paroles" if paroles else "autre", "codes": [], "motifs": []})
        g["codes"].append(c["code"])
        g["motifs"] = list(dict.fromkeys(g["motifs"] + (paroles or a.get("motifs") or [])))
    return sorted(groupes.values(), key=lambda g: (-len(g["codes"]), str(g["titre"])))
