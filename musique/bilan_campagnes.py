"""Fiche stratégique de chaque campagne en cours (02/01/2027) : priorité, délais, passages, compositions, potentiel.

Lecture seule des données existantes → `data/strategie_campagnes.json` (dépôt privé), lu par l'application. Rien n'est décidé
ici. Une mesure impossible vaut None (« pas mesuré ») ; une composition déduite des images n'est jamais présentée comme notée."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from . import chef, exploitation, ouvertures_validees, strategie_prod, univers
from .commun import DATA, ecrire, lire, maintenant

VIVANTES = ("pret", "planifie", "buffer", "a_verifier", "examiner", "paroles", "publie", "soumise", "a_confirmer")
DUREE = 32.0                      # s : durée visée d'une vidéo


def _t(x):
    try:
        d = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _heures(a, b):
    a, b = _t(a), _t(b)
    return round((b - a).total_seconds() / 3600, 1) if a and b and b >= a else None


def composition(c: dict) -> tuple[str | None, bool]:
    """(lettre A–G ou nom, déduite des images ?)."""
    if c.get("mode") == "native":
        return "native", False
    v = (c.get("composition") or {}).get("variante")
    if v:
        return v, False
    if c.get("mode") == "football" or any(p.get("origine") == "football" for p in c.get("plans") or []):
        return "G", True
    vus = {"artiste" if p.get("origine") in ("base", "artiste") else univers.categorie(p) for p in c.get("plans") or []}
    if not vus:
        return None, True
    serie = next((x for x in vus if x.startswith("serie:")), None)
    if serie:
        return ("D" if "lifestyle" not in vus else "A"), True
    return ("B" if "artiste" in vus and "lifestyle" in vus else "F" if vus == {"artiste"} else "lifestyle seul"), True


def passages(lot: list[dict], forts: int) -> list[dict]:
    """Passages réellement montés, regroupés (même passage = même règle que le cycle 3 + 1)."""
    out: list[dict] = []
    for c in sorted(lot, key=lambda c: str(c.get("traite_le") or "")):
        if c.get("mode") == "native" or c.get("fin") is None:
            continue
        p = next((p for p in out if p["titre"] == c.get("titre_son") and strategie_prod.meme_passage((p["debut"], p["fin"]), (c["debut"], c["fin"]))), None)
        if not p:
            p = {"titre": c.get("titre_son"), "debut": c["debut"], "fin": c["fin"], "videos": []}
            out.append(p)
        p["videos"].append(c["code"])
    return sorted(out, key=lambda p: -len(p["videos"]))


def calculer(cfg: dict, camps: dict, clips: list[dict], decisions: dict, banque: dict, medias: dict, tableau: dict, perf: dict,
             classement: dict, now: datetime, ouvertures=None) -> dict:
    regles, out = strategie_prod.regles(cfg), {}
    if isinstance(classement, list):                        # forme enregistrée dans agence.json
        classement = {x.get("campagne"): x for x in classement}
    classement = classement or {}
    jour = now.astimezone(chef.PARIS).date().isoformat()
    vie = sum(float(p.get("duree") or 0) for p in (banque.get("banque-generale") or {}).values())
    vues = [v.get("vues") for v in (perf.get("videos") or {}).values() if isinstance(v.get("vues"), (int, float))]
    moyenne = sum(vues) / len(vues) if vues else None
    for cid, c in camps.items():
        if not exploitation.campagne_ok(c, jour):
            continue
        tous = [x for x in clips if (decisions.get(x.get("id")) or {}).get("campagne") == cid and not x.get("essai")]
        etat = lambda x: (tableau["videos"].get(x["code"]) or {}).get("etat")  # noqa: E731
        lot = [x for x in tous if not x.get("ecartee") and etat(x) in VIVANTES]
        cle = Counter(x.get("artiste") for x in tous).most_common(1)[0][0] if tous else ""
        cles = {x.get("artiste") for x in tous}
        artiste = sum(chef.secondes_artiste(banque, k) for k in cles if k)
        clip = [float(m.get("duree") or 0) for m in (medias.get("medias") or {}).values()
                if m.get("type") == "clip_officiel" and cid in (m.get("campagnes") or []) and m.get("emplacements")]
        artiste += max(clip, default=0)
        # potentiel : la plus petite des trois limites (images, premières images sûres, budget)
        neuf = DUREE * regles["images_differentes_min"]
        tarif = chef.par_1000(c)
        limites = {
            "images": int((artiste + vie) // neuf) if artiste else 0,
            "premieres_images": ouvertures(cle) if ouvertures and cle else None,
            "budget": int(float(c.get("budget_restant") or 0) / tarif * 1000 // max(moyenne, 1)) if tarif and moyenne else None}
        connues = {k: v for k, v in limites.items() if v is not None}
        frein = min(connues, key=connues.get) if connues else None
        parti = [x for x in lot if etat(x) in ("publie", "soumise", "a_confirmer")]
        premiers = sorted(str(x.get("traite_le")) for x in tous if x.get("traite_le"))
        sorties = sorted(str((decisions.get(x["id"]) or {}).get("publie_le")) for x in parti if (decisions.get(x["id"]) or {}).get("publie_le"))
        entree = next((h.get("le") or h.get("date") for h in c.get("historique") or [] if isinstance(h, dict) and "REJOINTE" in str(h)), None)
        comp = Counter()
        deduites = 0
        for x in lot:
            k, d = composition(x)
            comp[k or "inconnue"] += 1
            deduites += d
        n, pourquoi = strategie_prod.niveau(cid, c, now, cfg)
        out[cid] = {
            "titre": c.get("titre"), "niveau": n, "justification": pourquoi, "note": (classement.get(cid) or {}).get("note"),
            "detail_note": (classement.get(cid) or {}).get("detail"), "eligible": (classement.get(cid) or {}).get("eligible"),
            "motif_blocage": (classement.get(cid) or {}).get("motif") or "",
            "budget_restant": c.get("budget_restant"), "budget_total": c.get("budget_total"), "date_fin": c.get("date_fin"), "par_1000": tarif,
            "delais_heures": {"detection_participation": _heures(c.get("decouverte_le"), entree),
                              "detection_premier_montage": _heures(c.get("decouverte_le"), premiers[0] if premiers else None),
                              "detection_premiere_publication": _heures(c.get("decouverte_le"), sorties[0] if sorties else None)},
            "videos": {"en_vie": len(lot), "sorties_ou_a_confirmer": len(parti), "programmees_buffer": sum(etat(x) == "buffer" for x in lot),
                       "par_compte": dict(Counter(x.get("compte_cible") or (decisions.get(x["id"]) or {}).get("chaine") or "?" for x in lot))},
            "passages": passages(lot, regles["forts_par_cycle"]),
            "prochaine_place": strategie_prod.place_cycle(sum(x.get("mode") != "native" for x in lot), cfg),
            "compositions": dict(comp), "compositions_deduites": deduites,
            "potentiel": {"limites": limites, "frein": frein, "videos": connues.get(frein) if frein else None,
                          "note": "estimation théorique ; la production reste limitée par les créneaux et les contrôles"}}
    return {"maj": maintenant(), "regles": {k: regles[k] for k in ("actif", "reutilisation", "images_differentes_min", "cycle_passages", "forts_par_cycle",
            "compositions", "priorites", "par_compte_et_jour", "reorganisation", "campagnes_prioritaires", "creneaux_verrouilles")}, "campagnes": out}


def ecrire_bilan(cfg: dict, camps: dict, clips: list[dict], decisions: dict, banque: dict, medias: dict, perf: dict, classement: dict,
                 now: datetime) -> dict:
    v = exploitation.vue(cfg, clips, decisions, now)
    b = calculer(cfg, camps, clips, decisions, banque, medias, v["tableau"], perf, classement, now,
                 lambda cle: ouvertures_validees.restantes(cle, "", cfg))
    ecrire(DATA / "strategie_campagnes.json", b)
    return b


if __name__ == "__main__":
    import json

    from .commun import reglages
    L = lambda f, v: lire(DATA / f, v) or v  # noqa: E731
    print(json.dumps(ecrire_bilan(reglages(), L("campagnes.json", {})["campagnes"], L("clips.json", []), L("decisions.json", {}), L("banque.json", {}),
                                  L("medias.json", {}), L("performances.json", {}), (L("agence.json", {}).get("chef") or {}).get("classement"),
                                  datetime.now(timezone.utc)), ensure_ascii=False, indent=1))
