"""Stratégie de production et de publication (décisions du propriétaire, 02/01/2027).

Réglage : `agence.strategie` dans config/reglages.json. Absent ou `actif` ≠ true = toutes les anciennes règles s'appliquent
(retour arrière : remettre `actif: false`). Chaque partie a son interrupteur :
- `reutilisation`  : un passage musical peut resservir (même compte, autre compte, autre jour) si au moins
                     `images_differentes_min` des plans sont nouveaux et si la première image est différente ;
- `cycle_passages` : 3 vidéos sur un passage fort, puis 1 sur un passage alternatif ;
- `compositions`   : la composition la moins utilisée parmi celles que la matière permet ;
- `priorites`      : nouvelles campagnes, puis budget restant, puis campagnes en cours, puis résultats ;
- `reorganisation` : "non", "proposer" (écrit seulement les propositions) ou "auto" (déplace, avec preuve Buffer).
Aucun seuil de qualité, aucune identité visuelle et aucun refus du propriétaire ne dépend de ce module."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .commun import CONFIG, DATA, lire, reglages

DEFAUT = {
    "actif": False,
    "reutilisation": True, "images_differentes_min": 0.8,
    "cycle_passages": True, "forts_par_cycle": 3,
    "compositions": True,
    "priorites": True,
    "poids": {"budget": 30, "remuneration": 20, "potentiel": 15, "urgence": 15, "ressources": 15, "historique": 5},
    "nouvelle_jours": 4, "nouvelle_bonus": 0.6, "prioritaire_bonus": 1.0,
    "campagnes_prioritaires": [],          # choix personnel du propriétaire
    "par_compte_et_jour": 2,               # une même campagne : deux des trois créneaux d'un compte, au plus
    "reorganisation": "non", "reorganisation_heures": 48, "deplacements_max": 2, "deplacements_par_passage": 3,
    "marge_minutes": 60,
    "creneaux_verrouilles": [],            # « compte|2027-01-03T15:30 » (heure de France) ou « compte|2027-01-03 »
}
_cache: dict = {}
_ordres: dict = {}


def preferences(commandes: list, prioritaires, verrous) -> tuple[list, list]:
    """Choix faits dans l'application, par-dessus les réglages : la commande la plus récente fait foi. Ordre mal formé : ignoré."""
    camp, crens = {x: True for x in prioritaires or []}, {x: True for x in verrous or []}
    for c in sorted((c for c in commandes or [] if isinstance(c, dict)), key=lambda c: str(c.get("le") or "")):
        cible, valeur = c.get("cible"), c.get("valeur")
        if not isinstance(cible, str) or not cible or not isinstance(valeur, bool):
            continue
        if c.get("action") == "campagne_prioritaire":
            camp[cible] = valeur
        elif c.get("action") == "verrouiller_creneau":
            try:
                quand = datetime.strptime(str(c.get("creneau")), "%Y-%m-%dT%H:%M")
            except ValueError:
                continue
            crens[f"{cible}|{quand:%Y-%m-%dT%H:%M}"] = valeur
    return sorted(k for k, v in camp.items() if v), sorted(k for k, v in crens.items() if v)


def _commandes() -> list:
    f = DATA / "commandes_studio.json"
    try:
        m = f.stat().st_mtime_ns
    except OSError:
        return []
    if _ordres.get("m") != m:
        brut = lire(f, {"commandes": []}) or {}
        _ordres.update(m=m, l=[c for c in brut.get("commandes", []) if isinstance(c, dict)
                               and c.get("action") in ("campagne_prioritaire", "verrouiller_creneau")])
    return _ordres["l"]


def regles(cfg: dict | None = None) -> dict:
    """Réglages complets ; sans `cfg`, ceux du dépôt de données (relus seulement si le fichier change)."""
    if cfg is None:
        try:
            m = CONFIG.stat().st_mtime_ns
        except OSError:
            m = None
        if _cache.get("m", ()) != m:
            _cache.update(m=m, cfg=reglages())
        cfg = _cache["cfg"]
    s = ((cfg or {}).get("agence") or {}).get("strategie")
    s = s if isinstance(s, dict) else {}
    r = {**DEFAUT, **s, "poids": {**DEFAUT["poids"], **(s.get("poids") or {})}}
    if ordres := _commandes():
        r["campagnes_prioritaires"], r["creneaux_verrouilles"] = preferences(ordres, r["campagnes_prioritaires"], r["creneaux_verrouilles"])
    return r


def active(partie: str, cfg: dict | None = None) -> bool:
    r = regles(cfg)
    return r["actif"] is True and r.get(partie) is True


def part_commune_max(cfg: dict | None = None) -> float:
    """Part maximale d'images déjà montrées (1 - images différentes exigées)."""
    return round(1 - float(regles(cfg)["images_differentes_min"]), 4)


# ---------------------------------------------------------------- 3 + 1
def place_cycle(rang: int, cfg: dict | None = None) -> str:
    """Place de la `rang`-ième vidéo du morceau (0 = la première) : « fort » ou « alternatif »."""
    n = max(1, int(regles(cfg)["forts_par_cycle"]))
    return "alternatif" if rang % (n + 1) == n else "fort"


def _commun(a, b) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))


def meme_passage(a, b) -> bool:
    """Même passage musical : plus de la moitié du plus court des deux est commune."""
    return _commun(a, b) > 0.5 * min(a[1] - a[0], b[1] - b[0])


def choisir_cycle(choisir, nombre: int, faits: list[tuple[float, float]], cfg: dict | None = None) -> list[dict]:
    """Passages des `nombre` prochaines vidéos d'un morceau. `choisir(nombre, deja)` = passages.choisir déjà réglé.
    Fort = le meilleur passage. Alternatif = le meilleur passage qui ne le touche pas, le moins exploité d'abord."""
    fort = choisir(1, [])
    if not fort:
        return []
    f = fort[0]
    autres = choisir(4, [(f["debut"], f["fin"])])
    usage = lambda p: sum(meme_passage((p["debut"], p["fin"]), x) for x in faits)  # noqa: E731
    out, rang = [], len(faits)
    for k in range(nombre):
        place = place_cycle(rang + k, cfg)
        if place == "alternatif" and autres:
            p = min(autres, key=lambda a: (usage(a) + sum(x["debut"] == a["debut"] for x in out), -a["score"]))
        else:
            p, place = f, "fort"
        out.append({**p, "place_cycle": place, "doute": False})
    return out


# ---------------------------------------------------------------- priorités commerciales
def _instant(t):
    try:
        d = datetime.fromisoformat(str(t).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def nouvelle(c: dict, now: datetime, cfg: dict | None = None) -> float:
    """1 le jour de la détection, 0 au bout de `nouvelle_jours`. Date inconnue = jamais supposée nouvelle."""
    t, n = _instant(c.get("decouverte_le")), float(regles(cfg)["nouvelle_jours"])
    return 0.0 if t is None or n <= 0 else max(0.0, 1 - max(0.0, (now - t).total_seconds() / 86400) / n)


def niveau(cid: str, c: dict, now: datetime, cfg: dict | None = None) -> tuple[int, str]:
    """Rang commercial et sa justification, affichés dans l'application."""
    if cid in (regles(cfg)["campagnes_prioritaires"] or []):
        return 0, "rendue prioritaire par le propriétaire"
    if nouvelle(c, now, cfg) > 0:
        return 1, "nouvelle campagne"
    b = float(c.get("budget_restant") or 0)
    total = float(c.get("budget_total") or 0)
    if b >= 500 or (total and b / total >= 0.6):
        return 2, f"budget restant important ({b:.0f} €)"
    return 3, f"campagne déjà en cours ({b:.0f} € restants)"


def facteur(cid: str, c: dict, now: datetime, cfg: dict | None = None) -> float:
    r = regles(cfg)
    if not active("priorites", cfg):
        return 1.0
    return 1 + r["nouvelle_bonus"] * nouvelle(c, now, cfg) + (r["prioritaire_bonus"] if cid in r["campagnes_prioritaires"] else 0)


def verrouille(compte: str, quand_paris: datetime, cfg: dict | None = None) -> bool:
    jour = quand_paris.date().isoformat()
    return bool({f"{compte}|{jour}", f"{compte}|{jour}T{quand_paris:%H:%M}"} & set(regles(cfg)["creneaux_verrouilles"] or []))


# ---------------------------------------------------------------- réorganisation du planning
def deplacements(cfg: dict, lignes: list[dict], candidates: list[dict], camps: dict, now: datetime, compatible, libre_apres) -> list[dict]:
    """Propositions, sans rien modifier. `lignes` : créneaux occupés {compte, quand, code, campagne, etat, deplacee, verrou} ;
    `candidates` : vidéos PRÊTES {code, compte, campagne, quand (créneau normal ou None)} ; `compatible(code, compte, quand)` :
    règles anti-doublons du jour ; `libre_apres(compte, quand, fin)` : prochain créneau libre de ce compte, ou None."""
    r, out = regles(cfg), []
    occ = [dict(x) for x in lignes]
    limite = now + timedelta(hours=r["reorganisation_heures"])
    rang = lambda cid: niveau(cid, camps.get(cid) or {}, now, cfg)  # noqa: E731
    recus: dict = {}
    for c in sorted(candidates, key=lambda x: (rang(x["campagne"])[0], x["code"])):
        if len(out) >= r["deplacements_par_passage"]:
            break
        n, motif = rang(c["campagne"])
        if n > 1:
            continue                       # seules une campagne nouvelle ou rendue prioritaire déplacent une publication
        for x in sorted((x for x in occ if x["compte"] == c["compte"]), key=lambda x: x["quand"]):
            q = x["quand"]
            if not now + timedelta(minutes=r["marge_minutes"]) <= q <= limite or c.get("quand") and q >= c["quand"]:
                continue
            if x["campagne"] == c["campagne"] or rang(x["campagne"])[0] <= n or x.get("verrou") \
                    or verrouille(x["compte"], q, cfg) or int(x.get("deplacee") or 0) >= r["deplacements_max"]:
                continue
            jour = q.date()
            if sum(y["compte"] == x["compte"] and y["quand"].date() == jour and y["campagne"] == c["campagne"] for y in occ) \
                    >= r["par_compte_et_jour"] or not compatible(c["code"], c["compte"], q):
                continue
            # l'ancienne doit retrouver un créneau pendant que sa campagne est encore ouverte
            fin = str((camps.get(x["campagne"]) or {}).get("date_fin") or "")[:10]
            neuf = libre_apres(x["compte"], q, recus.get(x["compte"], []))
            if neuf is None or fin and neuf.date().isoformat() > fin:
                continue
            recus.setdefault(x["compte"], []).append(neuf)
            out.append({"nouvelle": c["code"], "ancienne": x["code"], "compte": x["compte"], "etat": x["etat"], "quand": q,
                        "nouvel_horaire": neuf, "motif": f"{motif} : passe avant « {rang(x['campagne'])[1]} »"})
            x.update(code=c["code"], campagne=c["campagne"], etat="nouvelle", verrou=True)
            break
    return out
