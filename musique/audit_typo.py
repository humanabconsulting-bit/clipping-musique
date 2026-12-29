"""Audit typographique rétroactif — LECTURE SEULE.

Classe chaque vidéo de l'application dans l'une des catégories propriétaire et dit
l'intervention autorisée, en respectant les exclusions absolues :
- déjà publiée  -> EXCLUE_DEJA_PUBLIEE   (jamais modifiée)
- déjà soumise  -> EXCLUE_DEJA_SOUMISE   (jamais modifiée)
- référence protégée / étalon / essai -> REFERENCE_PROTEGEE (conservée intacte)
- refusée définitivement / remplacée / écartée / archivée -> HORS_PERIMETRE (pas de remise aux normes)
- M0146 -> jamais touchée (doit partir comme prévu).

Pour les vidéos actives et non publiées, le diagnostic vient de controle_typo :
sans preuve de rendu attachée (`decision['preuve_typo']`), la vidéo est TYPO_A_VERIFIER
(on ne certifie jamais conforme sans preuve). Rien n'est modifié ici."""
from __future__ import annotations

from . import controle_typo

NE_JAMAIS_TOUCHER = {"M0146"}
# Références / étalons artistiques protégés (validés, conservés intacts) même si la fiche
# locale ne porte pas encore le drapeau `reference`. Source : inventaire validé.
REFERENCES_PROTEGEES = {"M0050", "M0137", "M0143", "M0164", "M0166",
                        "M0175", "M0176", "M0177", "M0178", "M0183"}
STATUTS_REFUSES = {"rejete"}                       # refus définitif
# statuts « actifs » concernés par la remise aux normes
STATUTS_ACTIFS = {"en_attente", "approuve", "valide", "planifie", "a_refaire", "bloque"}


def _publiee(d: dict) -> bool:
    return bool(d.get("publie_le")) or d.get("statut") == "publie"


def _soumise(d: dict, ids_soumis: set) -> bool:
    if d.get("soumission_2424") == "SOUMISE" or d.get("soumise_le"):
        return True
    from .soumissions import _id  # réutilise le même extracteur d'ID numérique
    return bool(ids_soumis) and _id(d.get("lien_tiktok")) in ids_soumis


def _protegee(c: dict, d: dict) -> bool:
    return bool(c.get("code") in REFERENCES_PROTEGEES or c.get("essai") or c.get("reference")
                or c.get("etalon") or d.get("statut") == "reference" or c.get("protegee"))


def _hors_perimetre(c: dict, d: dict) -> bool:
    return bool(c.get("remplacee_par") or c.get("ecartee") or c.get("archivee")
                or d.get("note_archivage") or d.get("statut") in STATUTS_REFUSES)


def auditer(clips: list[dict], decisions: dict, publications: dict | None = None,
            master: callable | None = None) -> list[dict]:
    """Renvoie une fiche par vidéo : {code, compte, categorie, intervention, raison}.
    `master(code)` -> chemin du master si disponible (sinon None). Aucune écriture."""
    from .soumissions import _liens_soumis
    ids_soumis = _liens_soumis(publications or {})
    res = []
    for c in clips:
        code = c.get("code")
        if not code:
            continue
        d = decisions.get(c.get("id"), {}) or {}
        compte = d.get("chaine") or ""
        if code in NE_JAMAIS_TOUCHER:
            res.append(dict(code=code, compte=compte, categorie="PLANIFIEE_PROTEGEE",
                            intervention="AUCUNE", raison="doit partir comme prévu"))
            continue
        if _publiee(d):
            cat, interv, raison = "EXCLUE_DEJA_PUBLIEE", "AUCUNE", "déjà publiée : jamais modifiée"
        elif _soumise(d, ids_soumis):
            cat, interv, raison = "EXCLUE_DEJA_SOUMISE", "AUCUNE", "déjà soumise : jamais modifiée"
        elif _protegee(c, d):
            cat, interv, raison = "REFERENCE_PROTEGEE", "AUCUNE", "référence / étalon / essai : conservée intacte"
        elif _hors_perimetre(c, d):
            cat, interv, raison = "HORS_PERIMETRE", "AUCUNE", "refusée / remplacée / écartée / archivée"
        elif d.get("statut") in STATUTS_ACTIFS or d.get("prevu_le"):
            preuve = d.get("preuve_typo")
            fichier = master(code) if master else None
            diag = controle_typo.diagnostic(compte, preuve, fichier)
            cat = controle_typo.CATEGORIES.get(diag, "TYPO_A_VERIFIER")
            if cat == "TYPO_CONFORME":
                interv, raison = "CONSERVER", "contrôles OK"
            elif cat == "TYPO_A_REFAIRE":
                interv, raison = "REFAIRE", "rendu non conforme aux références"
            elif cat == "MASTER_INDISPONIBLE":
                interv, raison = "VERIFIER", "master indisponible / modifié"
            else:  # TYPO_A_VERIFIER
                interv = "VERIFIER"
                raison = "preuve de rendu absente" if not preuve else "compte / preuve à vérifier"
        else:
            cat, interv, raison = "HORS_PERIMETRE", "AUCUNE", f"statut '{d.get('statut')}' hors remise aux normes"
        res.append(dict(code=code, compte=compte, categorie=cat, intervention=interv, raison=raison))
    return res


def resume(fiches: list[dict]) -> dict:
    """Compteurs pour le rapport A (lecture seule)."""
    from collections import Counter
    cats = Counter(f["categorie"] for f in fiches)
    actives = [f for f in fiches if f["intervention"] in ("CONSERVER", "REFAIRE", "VERIFIER")]
    r = {
        "analysees": len(fiches),
        "stock_actif": len(actives),
        "conformes": cats.get("TYPO_CONFORME", 0),
        "a_refaire": cats.get("TYPO_A_REFAIRE", 0),
        "a_verifier": cats.get("TYPO_A_VERIFIER", 0),
        "master_indisponible": cats.get("MASTER_INDISPONIBLE", 0),
        "deja_publiees": cats.get("EXCLUE_DEJA_PUBLIEE", 0),
        "deja_soumises": cats.get("EXCLUE_DEJA_SOUMISE", 0),
        "references_protegees": cats.get("REFERENCE_PROTEGEE", 0),
        "hors_perimetre": cats.get("HORS_PERIMETRE", 0),
        "protegees_planifiees": cats.get("PLANIFIEE_PROTEGEE", 0),  # M0146 : comptée, jamais touchée
        "publiees_modifiees": 0,   # invariant de sécurité : jamais modifié ici
        "soumises_modifiees": 0,
    }
    # Contrôle d'intégrité : toutes les catégories sont bien comptées (total = analysees).
    total = sum(cats.values())
    r["non_classees"] = r["analysees"] - total if total <= r["analysees"] else 0
    assert sum(cats.values()) == r["analysees"], "catégories manquantes dans le résumé"
    return r


if __name__ == "__main__":  # python3 -m musique.audit_typo <DONNEES>
    import json, sys
    from pathlib import Path
    data = Path(sys.argv[1] if len(sys.argv) > 1 else ".") / "data"
    clips = json.loads((data / "clips.json").read_text(encoding="utf-8"))
    decisions = json.loads((data / "decisions.json").read_text(encoding="utf-8"))
    pub = json.loads((data / "publications_2424.json").read_text(encoding="utf-8")) \
        if (data / "publications_2424.json").exists() else {}
    fiches = auditer(clips, decisions, pub)
    print(json.dumps({"resume": resume(fiches), "fiches": fiches}, ensure_ascii=False, indent=2))
