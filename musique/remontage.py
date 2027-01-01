"""Remontages standards demandés dans Studio, sans Claude (chantier 3, étape E).

Studio envoie « Corriger les paroles · Changer les extraits Lifestyle · texte libre ». Les cases connues deviennent
des options du moteur ; dès qu'une phrase libre reste, la demande va à Claude, et à lui seul.
Coupé par défaut (`agence.remontage_auto`) : le chef note seulement ce qu'il AURAIT lancé, à comparer pendant 7 jours
avec la tâche Claude. La nouvelle version a un nouveau numéro et attend toujours une validation dans Studio.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

PAROLES, PASSAGE, EXTRAITS = "Corriger les paroles", "Changer le passage musical", "Changer les extraits Lifestyle"
IMAGE, LUMIERE, RYTHME = "Changer la première image", "Ajuster la luminosité", "Revoir le rythme du montage"
PLANS = re.compile(r"Remplacer les extraits (\d{1,2}(?:, \d{1,2})*)")
TEMPS = re.compile(r"(?:passage\s*)?(\d{1,2}):([0-5]\d)\s*(?:-|à|–)\s*(\d{1,2}):([0-5]\d)", re.I)


def lire_demande(consignes: str) -> dict:
    """{actions, debut, fin, libre}"""
    actions, libre, temps, plans = [], [], None, []
    for p in [x.strip() for x in str(consignes or "").split(" · ") if x.strip()]:
        if p in (PAROLES, PASSAGE, EXTRAITS, IMAGE):
            actions.append(p)
        elif (m := PLANS.fullmatch(p)):
            plans = [int(n) for n in m[1].split(", ")]
        elif (m := TEMPS.fullmatch(p.strip(" ."))):
            a, b, c, d = map(int, m.groups())
            temps = (a * 60 + b, c * 60 + d)
        else:
            libre.append(p)                   # luminosité et rythme compris : le rendu validé n'est jamais changé seul
    return {"actions": actions, "debut": temps[0] if temps else None, "fin": temps[1] if temps else None, "plans": plans,
            "libre": " · ".join(libre)}


def identifiant(code: str, demande_le: str) -> str:
    return f"remontage-{code}-" + hashlib.sha1(f"{code}|{demande_le}".encode()).hexdigest()[:8]


def paroles_pretes(c: dict, bibliotheque: dict, demande_le: str) -> bool:
    e = bibliotheque.get(c.get("paroles_cle") or "") or {}
    return any(a <= c["debut"] and b >= c["fin"] for a, b in e.get("zones_valides") or [])


def preparer(c: dict, d: dict, bibliotheque: dict) -> dict:
    """Une demande → {etat: pret|claude|intervention, motif, job}. Ne lance rien."""
    a = d["a_refaire"]
    q, out = lire_demande(a.get("consignes")), {"code": c["code"], "id": identifiant(c["code"], str(a.get("demande_le")))}
    if q["libre"] or not q["actions"] and not q["plans"]:
        return {**out, "etat": "claude", "motif": "instruction libre"}
    if not c.get("source") or not c.get("compte_cible") and not d.get("chaine_prevue"):
        return {**out, "etat": "intervention", "motif": "montage d'origine ou compte inconnu"}
    if PAROLES in q["actions"] and not paroles_pretes(c, bibliotheque, str(a.get("demande_le"))):
        return {**out, "etat": "intervention", "motif": "paroles à corriger d'abord dans l'éditeur"}
    debut, fin = c["debut"], c["fin"]
    if PASSAGE in q["actions"]:
        if q["debut"] is None:
            return {**out, "etat": "intervention", "motif": "passage à préciser, par exemple 0:34 à 1:12"}
        if not 10 <= q["fin"] - q["debut"] <= 60:
            return {**out, "etat": "intervention", "motif": "passage de 10 à 60 secondes attendu"}
        debut, fin = q["debut"], q["fin"]
        opts = ""                                       # autre passage = autre découpe : les plans ne peuvent pas être repris
    else:
        if not c.get("plans"):
            return {**out, "etat": "intervention", "motif": "plans d'origine inconnus"}
        if q["plans"] and max(q["plans"]) > len(c["plans"]):
            return {**out, "etat": "intervention", "motif": "extraits à remplacer introuvables"}
        opts = f"--refaire {c['code']} " + ("--images-neuves " if EXTRAITS in q["actions"] else
                                            f"--remplacer-plans {','.join(map(str, q['plans']))} " if q["plans"] else "")
    if IMAGE in q["actions"]:
        opts += "--ouverture-artiste "
    opts += f"--debut {debut} --fin {fin} --compte {c.get('compte_cible') or d['chaine_prevue']} --demande {out['id']}"
    return {**out, "etat": "pret", "motif": " · ".join([*q["actions"], *([f"{len(q['plans'])} extrait(s) à remplacer"] if q["plans"] else [])]),
            "job": {"mode": c.get("mode", "son"), "source": Path(c["source"]).name, "artiste": c["artiste"],
                    "titre": c.get("titre_son", ""), "nb": 1, "options": opts}}


def options_exactes(c: dict, d: dict, bibliotheque: dict) -> str:
    """01/01 — « Remplacer les extraits 1, 3 » demandé dans Studio : les options exactes du montage, pour que la tâche qui
    fabrique la nouvelle version ne change QUE ces extraits. Vide si la demande n'est pas de ce type ou n'est pas prête."""
    try:
        if not lire_demande((d.get("a_refaire") or {}).get("consignes"))["plans"]:
            return ""
        r = preparer(c, d, bibliotheque)
    except (KeyError, TypeError, ValueError):
        return ""
    return r["job"]["options"] if r.get("etat") == "pret" else ""


def traiter(clips: list[dict], decisions: dict, bibliotheque: dict, *, actif: bool, maintenant: str, lancer=None,
            intentions: dict | None = None, sauver=None, maximum: int = 4) -> list[dict]:
    """Un passage. Ce qui est lancé l'est UNE fois : intention durable avant le lancement, relue au passage suivant."""
    from .agence import a_refaire
    par_code = {c["code"]: c for c in clips if c.get("code")}
    for c in clips:                                      # nouvelles versions arrivées : demande terminée
        m = re.fullmatch(r"remontage-(M\d+)-[0-9a-f]{8}", str(c.get("demande") or ""))
        ancien = par_code.get(m[1]) if m else None
        d = decisions.get((ancien or {}).get("id")) or {}
        if actif and ancien and isinstance(d.get("a_refaire"), dict) and not d["a_refaire"].get("fait") and not c.get("ecartee"):
            d["a_refaire"].update(fait=True, nouvelle_version=c["code"], fait_le=maintenant)
            decisions.setdefault(c["id"], {})["refait_depuis"] = ancien["code"]
    out = []
    for x in a_refaire(clips, decisions):
        c = par_code[x["code"]]
        d = decisions[c["id"]]
        r = preparer(c, d, bibliotheque)
        job = r.pop("job", None)
        if r["etat"] == "pret":
            cle = "montage|" + r["id"]
            if d["a_refaire"].get("lance_le") or cle in (intentions or {}):
                r["etat"] = "lance"
            elif not actif:
                r["etat"] = "simulation"
            elif sum(1 for y in out if y["etat"] == "lance") >= maximum:
                r["etat"] = "attente"
            else:
                try:
                    intentions[cle] = {"etat": "en_cours", "le": maintenant}
                    sauver()
                except Exception:  # noqa: BLE001 — pas de trace durable : pas de lancement
                    intentions.pop(cle, None)
                    r["etat"] = "attente"
                else:
                    r["etat"] = "lance"
                    d["a_refaire"]["lance_le"] = maintenant
                    try:
                        lancer(job)
                    except Exception as e:  # noqa: BLE001 — résultat inconnu : jamais relancé à l'aveugle
                        r.update(etat="intervention", motif=f"lancement à vérifier ({type(e).__name__})")
        out.append(r)
    return out
