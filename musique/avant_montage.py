"""CONTRÔLE DES PAROLES AVANT LE MONTAGE (01/01/2027, décision du propriétaire).

Constat : une vidéo était montée en entier, puis classée rouge pour un défaut de paroles déjà mesurable avant le rendu
(synchronisation sous le seuil, aucun texte de référence, mots cachés, chant sans mot affiché) ; et les variantes
suivantes du même morceau échouaient pareil. Ce module PRÉVOIT le classement des paroles avec les mêmes définitions et
les mêmes seuils que `validation.niveau` (fonction partagée `validation.motifs_paroles`), sur ce qui va être affiché.

Ordre de traitement demandé (rien n'est baissé pour « passer ») :
  1. paroles corrigées à la main (bibliothèque vérifiée, texte du propriétaire) : prises telles quelles, jamais écrasées ;
  2. ressources et documents 2424 ;  3. sources de paroles autorisées (LRCLIB, lyrics.ovh, fichier) ;
  4. recalage automatique (autre méthode de calage sur le même texte) ;
  5. autre passage du morceau ;  6. Studio : le morceau attend des paroles, avec la cause, et n'est plus monté.
Les étapes 1 à 4 sont dans `paroles.paroles_passage` (paramètre `accord_vise`), 5 et 6 dans `run.monter_un`.

COUPÉ par défaut : `controle_avant_montage.actif` dans les réglages (réglage manquant ou abîmé = comportement d'avant).
Fonctions pures : aucun réseau, aucun fichier, aucun seuil propre (ceux de `validation.reglage`).
"""
from __future__ import annotations

from . import validation

DEFAUT = {"actif": False, "passages_max": 3, "prealable": True}
SANS_TEXTE = "paroles transcrites à l'écoute, sans texte de référence"
PASSAGE_INCERTAIN = "passage du morceau incertain"
# La prévision du chant est un calcul sur les horaires, pas une lecture d'images : mesurée sur les vidéos du 01/01, elle
# s'écarte du contrôle du fichier de -3 à +1 instant sur 14. Un instant de marge évite de refuser à tort une vidéo qui
# passerait ; le seuil `chant_visible_min` du fichier exporté reste appliqué tel quel après le montage.
MARGE_CHANT = 1
# cause → (le défaut tient-il au MORCEAU entier ?, ce qu'il faut faire). Un défaut du morceau ne se corrige pas en
# changeant de passage : inutile de refaire la séparation de la voix et l'écoute ailleurs.
CAUSES = {
    "sans_texte": (True, "aucun texte de référence pour ce morceau : coller les paroles dans Studio (ou document 2424)"),
    "texte_hors_passage": (False, "un texte existe pour ce morceau, mais il ne correspond pas à ce passage (autre partie du morceau ou autre version) : choisir un passage couvert ou compléter le texte dans Studio"),
    "synchronisation": (False, "texte de référence présent, mais trop peu de mots entendus au bon moment : texte ou horaires à vérifier dans Studio"),
    "chant_sans_paroles": (False, "des moments chantés resteraient sans mot affiché : paroles incomplètes à compléter dans Studio"),
    "mots_caches": (False, "mots trop incertains cachés à l'écran : à confirmer ou corriger dans Studio"),
    "autre": (False, "contrôle des paroles indisponible ou défectueux"),
}


def reglage(cfg: dict) -> dict:
    """{actif, passages_max, prealable}. `actif` exige `true` ; tout autre contenu (absent, mauvais type) = coupé."""
    x = cfg.get("controle_avant_montage") if isinstance(cfg.get("controle_avant_montage"), dict) else {}
    n = x.get("passages_max")
    return {"actif": x.get("actif") is True,
            "passages_max": min(5, max(1, n)) if type(n) is int else DEFAUT["passages_max"],
            # contrôle préalable en trois niveaux (agence) : suit `actif` ; `prealable: false` le coupe seul
            "prealable": x.get("actif") is True and x.get("prealable") is not False}


def affichage(mots: list[dict], duree: float) -> list[tuple[float, float]]:
    """[(apparition, disparition)] de chaque mot : un mot reste à l'écran jusqu'au suivant s'il arrive vite (moins de 0,8 s
    après sa fin), sinon 0,35 s après sa fin — la règle de l'écriture un mot à la fois (lue ici, jamais modifiée)."""
    lot = sorted(mots, key=lambda w: float(w["debut"]))
    out = []
    for i, w in enumerate(lot):
        a = float(w["debut"])
        f = float(w["fin"]) if w.get("fin") is not None else a + 0.3
        suivant = float(lot[i + 1]["debut"]) if i + 1 < len(lot) else None
        fin = suivant if suivant is not None and suivant - f < 0.8 else f + 0.35
        out.append((a, min(max(fin, a + 0.12), duree)))
    return out


def chant_prevu(mots: list[dict], entendus: list[dict], duree: float, combien: int = 14) -> dict:
    """Prévision de `controle_export.paroles_sur_chant` : aux mêmes instants (mots réellement entendus, répartis sur la
    vidéo), un mot sera-t-il à l'écran 0,15 s ou 0,5 s plus tard ? {regardes, visibles, manquants}. Moins de 8 mots
    entendus : non mesurable (regardes = 0), comme le contrôle du fichier."""
    t = sorted(float(w["debut"]) for w in entendus or [] if 0 <= float(w["debut"]) < duree - 0.6)
    if len(t) < 8:
        return {"regardes": 0, "visibles": 0, "manquants": []}
    ts = [t[round(k * (len(t) - 1) / (combien - 1))] for k in range(combien)]
    ecran = affichage(mots, duree)
    vus = [any(a <= x + d < b for d in (0.15, 0.5) for a, b in ecran) for x in ts]
    return {"regardes": len(ts), "visibles": sum(vus), "manquants": [round(x, 1) for x, v in zip(ts, vus) if not v]}


def cause(motifs: list[str], texte_connu: bool = False) -> str:
    """Cause principale d'un refus, de la plus profonde à la plus locale (clé de `CAUSES`). "" = aucun refus.
    `texte_connu` : un texte existe pour ce morceau (fichier du propriétaire, bibliothèque) mais n'a pas tenu sur ce passage ;
    le défaut est alors celui du passage, pas du morceau."""
    if not motifs:
        return ""
    if SANS_TEXTE in motifs:
        return "texte_hors_passage" if texte_connu else "sans_texte"
    if any(m.startswith(("synchronisation", "paroles mal synchronisées")) for m in motifs):
        return "synchronisation"
    if any(m.startswith("passage chanté sans paroles") for m in motifs):
        return "chant_sans_paroles"
    if any("cachés à l'écran" in m for m in motifs):
        return "mots_caches"
    return "autre"


def prevoir(c: dict, r: dict, mots: list[dict] | None = None, entendus: list[dict] | None = None,
            texte_connu: bool = False) -> dict:
    """Classement PRÉVU des paroles de la vidéo `c` (pas encore rendue) pour le compte dont `r` = validation.reglage().
    `c` porte ce que le montage vient de calculer : paroles_source, paroles_niveaux, paroles_a_verifier, controle_paroles,
    paroles_mots ; `mots` = mots affichés avec leur fin, `entendus` = écoute du passage.
    {ok, motifs, avertissements, cause, du_morceau, mesures}. ok = aucun motif rouge de paroles prévu.
    « Passage du morceau incertain » attend une confirmation du propriétaire, pas une correction : noté en avertissement
    (`passage_a_confirmer`), il ne change ni de passage ni ne suspend le morceau."""
    rouges, oranges = validation.motifs_paroles(c, {}, r)
    a_confirmer = PASSAGE_INCERTAIN in rouges
    rouges = [m for m in rouges if m != PASSAGE_INCERTAIN]
    duree = float(c.get("duree") or 0) or float(c.get("fin") or 0) - float(c.get("debut") or 0)
    if mots is None:
        mots = [{"debut": float(m[0]), "mot": m[1]} for m in c.get("paroles_mots") or []]
    chant = chant_prevu(mots, entendus or [], duree)
    if chant["regardes"] and (chant["visibles"] + MARGE_CHANT) / chant["regardes"] < r["chant_visible_min"]:
        rouges.append(f"passage chanté sans paroles ({chant['visibles']}/{chant['regardes']} instants prévus)")
    rouges, oranges = list(dict.fromkeys(rouges)), list(dict.fromkeys(oranges))
    k = cause(rouges, texte_connu)
    return {"ok": not rouges, "motifs": rouges, "avertissements": oranges + ([PASSAGE_INCERTAIN] if a_confirmer else []),
            "cause": k, "du_morceau": bool(k and CAUSES[k][0]), "passage_a_confirmer": a_confirmer,
            "mesures": {"accord": validation.accord_mesure(c), "accord_min": r["accord_min"],
                        "chant": [chant["visibles"], chant["regardes"]], "chant_min": r["chant_visible_min"],
                        "source": c.get("paroles_source")}}


def essai(c: dict, prevision: dict) -> dict:
    """Trace d'un passage refusé avant montage (gardée dans l'état du montage et dans la bibliothèque du morceau)."""
    return {"debut": c["debut"], "fin": c["fin"], "cause": prevision["cause"], "motifs": prevision["motifs"][:4],
            "accord": prevision["mesures"]["accord"], "source": prevision["mesures"]["source"]}


def suite(prevision: dict, essais: list[dict], r: dict, passage_libre: bool) -> str:
    """Que faire après un refus ? « autre_passage » (étape 5) ou « attendre » (étape 6 : Studio).
    Jamais un autre passage si le défaut tient au morceau, si le passage est imposé, ou au-delà de `passages_max`."""
    if prevision["du_morceau"] or not passage_libre or len(essais) >= r["passages_max"]:
        return "attendre"
    return "autre_passage"


def motif_attente(essais: list[dict]) -> str:
    """Motif lisible par le chef d'agence et par Studio : la cause, ce qui a été essayé, ce qu'il faut faire."""
    if not essais:
        return ""
    k = next((e["cause"] for e in essais if CAUSES.get(e["cause"], (False,))[0]), essais[-1]["cause"])
    mesures = [e["accord"] for e in essais if e.get("accord") is not None]
    detail = f" (meilleure synchronisation : {int(max(mesures) * 100)} %)" if k == "synchronisation" and mesures else ""
    return f"contrôle avant montage, {len(essais)} passage(s) essayé(s) : {CAUSES.get(k, CAUSES['autre'])[1]}{detail}"


# ------------------------------------------------------------------------------------------------ contrôle préalable en trois niveaux
# 02/01/2027 (décision du propriétaire) : un montage complet n'est plus commandé quand on sait déjà que la vidéo risque
# d'être inutilisable. Pour (campagne, compte, morceau, passage) : « vert » (production autorisée), « orange » (sous
# conditions : incertitudes mineures listées) ou « rouge » (suspendue : une condition OBLIGATOIRE manque). En rouge, les
# résolutions sont proposées dans l'ordre AVANT de consommer un montage ; seule la piste morceau + compte est retenue,
# jamais le compte ni les autres morceaux. Fonction pure : les faits sont relevés par l'appelant (`agence.faits_prealables`).
OK, INCERTAIN, MANQUANT, NON_MESURE = "ok", "incertain", "manquant", "non_mesure"
RESOLUTIONS = {            # dans l'ordre où elles sont tentées
    "autre_passage": "choisir un autre passage du morceau (autre occurrence du refrain, passage couvert par les paroles)",
    "autre_source_paroles": "chercher les paroles ailleurs : corrections, fichiers de la campagne, ressources du morceau, sources en ligne autorisées",
    "recalage": "recaler le texte autrement sur l'écoute",
    "autre_ressource": "utiliser une autre ressource autorisée (autre fichier audio, autres images de l'artiste, banque générale)",
    "autre_jour_ou_compte": "garder ce morceau pour un autre jour ou pour l'autre compte",
    "question_proprietaire": "poser UNE question au propriétaire dans Studio (lignes divergentes, passage à confirmer, ouverture à valider)",
    "attendre": "ne rien monter pour cette piste tant que la condition manque",
}
EXTRAITS_MIN = 6           # extraits visuels différents pour une vidéo (une dizaine de plans, jamais deux fois le même)
FIN_PROCHE_H = 48
AFFICHE_PAROLES = ("tout", "paroles")


def _c(nom: str, etat: str, motif: str = "", resolutions=(), obligatoire: bool = True, cause: str = "") -> dict:
    return {"nom": nom, "etat": etat, "obligatoire": obligatoire, "motif": motif, "resolutions": list(resolutions), "cause": cause or nom}


def controle_prealable(piste: dict, faits: dict, r: dict | None = None) -> dict:
    """Niveau d'une piste AVANT montage. `piste` : {campagne, compte, artiste, titre, texte, passage: {debut, fin, impose}}.
    `faits` (tout ce qui manque est « non mesuré », jamais supposé bon ni mauvais) :
      audio       {present, duree, lisible}
      visuels     {extraits, minimum}
      ouverture   {exigee, restantes}                      (bibliothèque des ouvertures, lue sans être modifiée)
      brief       {exige, couvre, passage_doute}           (`exige` : « refrain » ; `couvre` : le passage le contient-il ?)
      paroles     {statut, cherchees, suspendu, motif}     (statut de `recherche_paroles.rapprocher`)
      synchro     {accord, fin_sans_paroles}
      repetitions {meme_jour_autre_compte, reserve}
      campagne    {hors_campagne, terminee, doute, budget_restant, fin_dans_heures}
    `r` : validation.reglage() du compte (seuil `accord_min`, jamais abaissé ici).
    Rend {niveau, controles, motifs, incertitudes, resolutions, cause, piste, portee}."""
    f = faits or {}
    ctl = []
    x = f.get("audio") or {}
    if not x:
        ctl.append(_c("audio", NON_MESURE, "fichier audio non contrôlé"))
    elif not x.get("present"):
        ctl.append(_c("audio", MANQUANT, "fichier audio absent", ["autre_ressource", "attendre"]))
    elif x.get("lisible") is False or (x.get("duree") is not None and float(x["duree"]) <= 0):
        ctl.append(_c("audio", MANQUANT, "fichier audio illisible ou vide", ["autre_ressource", "attendre"]))
    else:
        ctl.append(_c("audio", OK))
    x = f.get("visuels") or {}
    if x.get("extraits") is None:
        ctl.append(_c("visuels", NON_MESURE, "ressources visuelles non comptées"))
    elif int(x["extraits"]) < int(x.get("minimum") or EXTRAITS_MIN):
        ctl.append(_c("visuels", MANQUANT, f"{int(x['extraits'])} extrait(s) différent(s) disponible(s), {int(x.get('minimum') or EXTRAITS_MIN)} nécessaires",
                      ["autre_ressource", "attendre"]))
    else:
        ctl.append(_c("visuels", OK))
    x = f.get("ouverture") or {}
    if x.get("exigee") is False:
        ctl.append(_c("ouverture", OK, "ouverture avec l'artiste non exigée"))
    elif x.get("restantes") is None:
        ctl.append(_c("ouverture", NON_MESURE, "aucune ouverture connue à l'avance pour cet artiste"))
    elif int(x["restantes"]) <= 0:
        ctl.append(_c("ouverture", MANQUANT, "plus aucune ouverture exploitable avec l'artiste", ["autre_ressource", "question_proprietaire", "attendre"]))
    else:
        ctl.append(_c("ouverture", OK))
    x = f.get("brief") or {}
    if x.get("exige") and x.get("couvre") is False:
        ctl.append(_c("passage", MANQUANT, f"le brief demande le {x['exige']} et le passage ne le contient pas", ["autre_passage", "question_proprietaire"]))
    elif x.get("passage_doute"):
        ctl.append(_c("passage", INCERTAIN, "passage du morceau incertain", ["question_proprietaire"]))
    elif x.get("exige") and x.get("couvre") is None:
        ctl.append(_c("passage", NON_MESURE, f"le brief demande le {x['exige']} : passage pas encore choisi"))
    else:
        ctl.append(_c("passage", OK))
    x = f.get("paroles") or {}
    if (piste or {}).get("texte", "tout") not in AFFICHE_PAROLES:
        ctl.append(_c("paroles", OK, "aucune parole affichée sur cette vidéo"))
    elif x.get("suspendu"):
        ctl.append(_c("paroles", MANQUANT, "morceau en attente de paroles : " + str(x.get("motif") or "")[:140],
                      ["autre_source_paroles", "question_proprietaire", "attendre"], cause="paroles_suspendues"))
    elif x.get("statut") in ("proprietaire", "reference_concordante"):
        ctl.append(_c("paroles", OK))
    elif x.get("statut") == "reference_seule":
        ctl.append(_c("paroles", INCERTAIN, "texte de référence trouvé, pas encore confirmé par une 2e source ni par l'écoute"))
    elif x.get("statut") == "ecoute_seule" or (x.get("statut") == "absentes" and x.get("cherchees")):
        ctl.append(_c("paroles", MANQUANT, SANS_TEXTE, ["autre_source_paroles", "question_proprietaire", "attendre"], cause="sans_texte"))
    elif x.get("statut") == "absentes":
        # jamais cherchées : la recherche (légère) passe avant tout rendu, puis `prevoir` décide — pas encore un refus
        ctl.append(_c("paroles", INCERTAIN, "paroles pas encore cherchées pour ce morceau : recherche à faire avant le rendu", ["autre_source_paroles"]))
    else:
        ctl.append(_c("paroles", NON_MESURE, "état des paroles inconnu"))
    x = f.get("synchro") or {}
    mini = (r or {}).get("accord_min")
    if x.get("accord") is not None and mini is not None and float(x["accord"]) < float(mini):
        ctl.append(_c("synchronisation", MANQUANT, f"synchronisation préliminaire {int(float(x['accord']) * 100)} %, {int(float(mini) * 100)} % exigés",
                      ["recalage", "autre_passage", "question_proprietaire"]))
    elif x.get("fin_sans_paroles") and float(x["fin_sans_paroles"]) > 0:
        ctl.append(_c("synchronisation", INCERTAIN, f"{float(x['fin_sans_paroles']):.0f} s chantées sans paroles à la fin du passage", ["autre_passage"]))
    elif x.get("accord") is None:
        ctl.append(_c("synchronisation", NON_MESURE, "synchronisation pas encore mesurée (faite au calage)"))
    else:
        ctl.append(_c("synchronisation", OK))
    x = f.get("repetitions") or {}
    impose = bool(((piste or {}).get("passage") or {}).get("impose"))
    if x.get("meme_jour_autre_compte") and impose:
        ctl.append(_c("repetitions", MANQUANT, "même extrait imposé déjà prévu le même jour sur l'autre compte", ["autre_jour_ou_compte", "autre_passage"]))
    elif x.get("meme_jour_autre_compte") or x.get("reserve"):
        ctl.append(_c("repetitions", INCERTAIN, "ce morceau est déjà prévu aujourd'hui sur l'autre compte : un autre extrait sera exigé", ["autre_passage"]))
    else:
        ctl.append(_c("repetitions", OK))
    x = f.get("campagne") or {}
    if x.get("hors_campagne"):
        ctl.append(_c("campagne", OK, "hors campagne"))
    elif x.get("terminee"):
        ctl.append(_c("campagne", MANQUANT, "campagne terminée ou budget épuisé : " + str(x.get("motif") or "")[:100], ["attendre"]))
    elif x.get("fin_dans_heures") is not None and float(x["fin_dans_heures"]) <= 0:
        ctl.append(_c("campagne", MANQUANT, "date de fin de la campagne dépassée", ["attendre"]))
    elif x.get("doute") or (x.get("fin_dans_heures") is not None and float(x["fin_dans_heures"]) < FIN_PROCHE_H):
        ctl.append(_c("campagne", INCERTAIN, str(x.get("motif") or "") or f"la campagne finit dans moins de {FIN_PROCHE_H} h"))
    elif not x:
        ctl.append(_c("campagne", NON_MESURE, "campagne non contrôlée"))
    else:
        ctl.append(_c("campagne", OK))
    rouges = [c for c in ctl if c["etat"] == MANQUANT]
    oranges = [c for c in ctl if c["etat"] == INCERTAIN]
    ordre = list(RESOLUTIONS)
    resolutions = sorted({k for c in (rouges or oranges) for k in c["resolutions"]}, key=ordre.index)
    p = piste or {}
    return {"niveau": "rouge" if rouges else "orange" if oranges else "vert", "controles": ctl,
            "motifs": [f"{c['nom']} : {c['motif']}" for c in rouges], "incertitudes": [f"{c['nom']} : {c['motif']}" for c in oranges],
            "non_mesures": [c["nom"] for c in ctl if c["etat"] == NON_MESURE],
            "resolutions": [{"action": k, "detail": RESOLUTIONS[k]} for k in resolutions],
            "cause": rouges[0]["cause"] if rouges else "",
            "piste": {"campagne": p.get("campagne"), "compte": p.get("compte"), "artiste": p.get("artiste"), "titre": p.get("titre")},
            "portee": "piste"}                       # jamais « compte » ni « artiste » : un morceau en défaut n'arrête que lui


def noter_evite(etat: dict, piste: dict, cause: str, maintenant: str) -> bool:
    """Compteur PERSISTANT des montages évités (dans l'état de l'agence, data/agence.json) : total, par cause, 50 derniers.
    Une même piste écartée pour la même cause n'est comptée qu'une fois par jour (le chef repasse toutes les 3 h)."""
    m = etat.setdefault("montages_evites", {"total": 0, "par_cause": {}, "recents": [], "vus": {}})
    cle = "|".join(str(piste.get(k) or "") for k in ("artiste", "titre", "compte")) + "|" + cause
    jour = maintenant[:10]
    if m["vus"].get(cle) == jour:
        return False
    m["vus"] = {k: v for k, v in m["vus"].items() if v >= jour}          # les jours passés ne servent plus
    m["vus"][cle] = jour
    m["total"] += 1
    m["par_cause"][cause] = m["par_cause"].get(cause, 0) + 1
    m["recents"] = m["recents"][-49:] + [{"le": maintenant, "artiste": piste.get("artiste"), "titre": piste.get("titre"),
                                         "compte": piste.get("compte"), "campagne": piste.get("campagne"), "cause": cause}]
    return True


# ------------------------------------------------------------------------------------------------ simulation (lecture seule)
def simuler(clips: list[dict], decisions: dict, base: dict, cfg: dict, depuis: str = "") -> list[dict]:
    """Ce que le contrôle aurait décidé pour des vidéos DÉJÀ montées, avec l'écoute gardée dans la bibliothèque des morceaux
    (aucun son, aucun réseau, aucune écriture). Une ligne par vidéo avec paroles traitée depuis `depuis` :
    {code, niveau (validation actuelle), monte (décision du contrôle), cause, accord, chant, ecoute}. `ecoute` : « propre »
    (relevé de cette vidéo), « partagee » (autre vidéo, même passage) ou « absente » (chant non prévisible)."""
    from pathlib import Path
    out = []
    for c in clips:
        if c.get("texte") not in ("tout", "paroles") or c.get("demo") or c.get("essai") or str(c.get("traite_le") or "") < depuis:
            continue
        f = (base.get("morceaux") or {}).get("|".join(str(c.get("paroles_cle") or "").split("|")[:2])) or {}
        version = Path(c.get("source") or "").name
        lot = [p for p in f.get("passages") or [] if p.get("version") == version and p.get("entendus")]
        propres = [p for p in lot if p.get("code") == c.get("code")]
        memes = propres or [p for p in lot if abs(p["debut"] - c["debut"]) < 0.1 and abs(p["fin"] - c["fin"]) < 0.1]
        entendus = [{"debut": x[0], "fin": x[1], "mot": x[2]} for x in memes[-1]["entendus"]] if memes else None
        manuel = c.get("paroles_source") in ("paroles_verifiees", "fichier_mot_a_mot")       # jamais soumis au contrôle
        p = prevoir(c, validation.reglage(cfg, c.get("compte_cible") or None, {}), None, entendus, texte_connu=bool(f.get("textes")))
        out.append({"code": c.get("code"), "niveau": ((decisions.get(c.get("id")) or {}).get("controle_auto") or {}).get("niveau"),
                    "monte": bool(manuel or p["ok"]), "cause": "" if manuel else p["cause"], "accord": p["mesures"]["accord"],
                    "chant": p["mesures"]["chant"], "ecoute": "propre" if propres else "partagee" if memes else "absente"})
    return out


def main(argv=None) -> int:
    """`python -m musique.avant_montage [--depuis 2027-01-01T17]` : simulation sur les données, lecture seule.
    Journal public : codes et nombres seulement (ni artiste, ni titre, ni paroles)."""
    import argparse
    from collections import Counter
    from .commun import CLIPS, DATA, DECISIONS, lire, reglages
    a = argparse.ArgumentParser()
    a.add_argument("--depuis", default="")
    a = a.parse_args(argv)
    lignes = simuler(lire(CLIPS, []) or [], lire(DECISIONS, {}) or {}, lire(DATA / "morceaux.json", {}) or {}, reglages(), a.depuis)
    for x in lignes:
        print(f"{x['code']} niveau={x['niveau'] or '-'} controle={'monte' if x['monte'] else 'non montee'} cause={x['cause'] or '-'} "
              f"accord={x['accord']} chant={x['chant'][0]}/{x['chant'][1]} ecoute={x['ecoute']}")
    n = Counter("montee" if x["monte"] else x["cause"] for x in lignes)
    print(f"Simulation du contrôle avant montage : {len(lignes)} vidéo(s) — " + ", ".join(f"{k} {v}" for k, v in sorted(n.items())))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
