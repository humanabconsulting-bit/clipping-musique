"""REGISTRE COMMUN DES EXTRAITS (chantier 1D §5, 31/12) — règle fondamentale du propriétaire :
un même morceau peut sortir le même jour sur les deux comptes, mais JAMAIS avec les mêmes extraits musicaux ou visuels.

- Une fiche par vidéo : morceau, campagne, compte, dates, passage musical, paroles, chaque extrait visuel
  (fichier source + début/fin dans CE fichier), première image, empreintes, format, statut.
- Un fichier est reconnu par son CONTENU (sha256 donné par GitHub ou data/medias.json), pas par son nom.
- Couleur, écriture, recadrage ou vitesse ne comptent pas : on compare les sources, pas le rendu.
- Montages simultanés : les passages sont RÉSERVÉS dans le dépôt privé avant le rendu (data/reservations_extraits.json,
  un commit par réservation, refusé par Git si un autre montage a réservé entre-temps).
data/registre_extraits.json (vue complète) est écrit par le chef d'agence seulement ; rien n'est supprimé.
"""
from __future__ import annotations

import difflib
import json
import math
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import albums, strategie, variantes, strategie_prod

PARIS = ZoneInfo("Europe/Paris")
MARGE_AUDIO = 0.5          # s de musique commune tolérées (bord de mesure)
PART_JUMELLES = 0.5       # même compte, même jour : au-delà, les deux vidéos se ressemblent trop
MARGE_IMAGE = 0.2          # s d'images communes tolérées (même marge que variantes.chevauche)
PAROLES_IDENTIQUES = 0.6   # part des paroles communes : même refrain chanté à deux endroits du morceau
MOTS_MIN = 8
RESERVATION_H = 6
HORS_JEU = ("archive", "opposition", "ecartee", "essai")


# ---------------------------------------------------------------- identité des fichiers
def empreintes_sources(medias: dict | None, publiees: dict | None = None) -> dict[str, str]:
    """{nom de fichier: sha256}. `publiees` : empreintes des fichiers des Releases (data/empreintes_sources.json)."""
    out = {str(k): v for k, v in (publiees or {}).items() if v}
    for m in ((medias or {}).get("medias") or {}).values():
        if m.get("sha256"):
            for e in m.get("emplacements") or []:
                out.setdefault(str(e).split("/")[-1], m["sha256"])
    return out


def source(nom: str, empreintes: dict | None = None) -> str:
    """Identité d'un fichier : son contenu si on le connaît, sinon son nom (sans la découpe « #10.48-15.62 »)."""
    base = Path(str(nom or "")).name.split("#")[0]
    return (empreintes or {}).get(base) or base.lower()


def _instant(t):
    try:
        d = datetime.fromisoformat(str(t).replace("Z", "+00:00"))
        return d if d.tzinfo else None
    except ValueError:
        return None


def jour(t) -> str | None:
    d = t if isinstance(t, datetime) else _instant(t)
    return d.astimezone(PARIS).date().isoformat() if d else None


# ---------------------------------------------------------------- fiches
def extraits(plans: list[dict], empreintes: dict | None = None) -> list[dict]:
    """Extraits visuels en temps ABSOLU du fichier source."""
    out = []
    for i, p in enumerate(plans or []):
        a = p.get("debut_source")
        if a is None:                       # vidéos d'avant le 28/12 : départ relatif à la séquence découpée
            _, _, coupe = str(p.get("nom") or "").partition("#")
            try:
                a = float(coupe.split("-")[0] or 0) + float(p.get("depart") or 0)
            except ValueError:
                a = float(p.get("depart") or 0)
        out.append({"i": i, "source": source(p.get("nom"), empreintes), "a": round(float(a), 2),
                    "b": round(float(a) + float(p.get("duree") or 0), 2), "origine": p.get("origine") or "",
                    **({"serie": p["serie"]} if p.get("serie") else {}), **({"joueur": p["joueur"]} if p.get("joueur") else {})})
    return out


def fiche(c: dict, d: dict | None = None, empreintes: dict | None = None, etat: str = "") -> dict:
    """Fiche de registre d'une vidéo (ou d'une réservation)."""
    d = d or {}
    emp = c["empreinte"] if isinstance(c.get("empreinte"), dict) else {}
    vis = extraits(c.get("plans") or [], empreintes)
    mots = [strategie.norm(m[1]) for m in c.get("paroles_mots") or [] if len(m) > 1]
    return {"code": c.get("code"), "artiste": c.get("artiste") or "", "morceau": albums.cle_titre(c.get("titre_son") or "", c.get("artiste") or ""),
            "titre": c.get("titre_son") or "", "son": source(c.get("source"), empreintes),
            "campagne": d.get("campagne") or c.get("campagne"),
            "compte": d.get("chaine") or d.get("chaine_prevue") or c.get("compte_cible") or "",
            "prevu": d.get("prevu_le"), "propose": d.get("horaire_propose"), "publie": d.get("publie_le"),
            "debut": c.get("debut"), "fin": c.get("fin"), "mots": [m for m in mots if m], "extraits": vis,
            "ouverture": {"image": emp.get("debut"), "source": vis[0]["source"] if vis else None, "a": vis[0]["a"] if vis else None},
            "images": emp.get("images") or [], "format": (c.get("composition") or {}).get("variante") or c.get("format_montage") or c.get("mode"),
            "serie": (c.get("composition") or {}).get("serie"), "identite": c.get("identite"),
            "impose": c.get("source_passage") in ("campagne", "impose"), "statut": etat or ("opposition" if d.get("opposition") or c.get("ecartee") or str(d.get("statut") or "").startswith(
                ("rejete", "refus", "rempl")) else "essai" if c.get("essai") else "montee")}


def construire(clips: list[dict], decisions: dict, empreintes: dict | None, etats: dict | None = None,
               reservations: list | None = None, maintenant: datetime | None = None) -> dict[str, dict]:
    """Registre complet {code: fiche} : vidéos + réservations encore actives des montages en cours."""
    out = {}
    for c in clips:
        if c.get("code"):
            e = ((etats or {}).get(c["code"]) or {}).get("etat", "")
            out[c["code"]] = fiche(c, decisions.get(c.get("id"), {}), empreintes, e)
    for r in reservations or []:
        le = _instant(r.get("le"))
        if r.get("code") in out or (maintenant and le and maintenant - le > timedelta(hours=RESERVATION_H)):
            continue
        out[r["code"]] = {"mots": [], "extraits": [], "images": [], "ouverture": {}, "prevu": None, "publie": None, **r,
                          "statut": "reservee"}
    return out


def meme_morceau(a: dict, b: dict) -> bool:
    return bool(a.get("artiste") == b.get("artiste") and a.get("morceau") and a["morceau"] == b.get("morceau")) \
        or bool(a.get("son") and a["son"] == b.get("son"))


# ---------------------------------------------------------------- comparaison
def commun(a0, a1, b0, b1) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def collisions(a: dict, b: dict) -> list[dict]:
    """Extraits communs à deux vidéos d'un même morceau. Liste vide = vraiment différentes."""
    out = []
    if not meme_morceau(a, b):
        return out
    if strategie_prod.active("reutilisation"):
        return _collisions_reutilisation(a, b)
    if None not in (a.get("debut"), a.get("fin"), b.get("debut"), b.get("fin")):
        s = commun(a["debut"], a["fin"], b["debut"], b["fin"])
        if s > MARGE_AUDIO:
            out.append({"type": "musique", "secondes": round(s, 1)})
    ma, mb = a.get("mots") or [], b.get("mots") or []
    if min(len(ma), len(mb)) >= MOTS_MIN and not any(x["type"] == "musique" for x in out):
        blocs = [x.size for x in difflib.SequenceMatcher(None, ma, mb, autojunk=False).get_matching_blocks() if x.size >= 4]
        if sum(blocs) >= PAROLES_IDENTIQUES * min(len(ma), len(mb)):
            out.append({"type": "paroles", "mots": sum(blocs)})
    plans = sorted({x["i"] for x in a.get("extraits") or [] for y in b.get("extraits") or []
                    if x["source"] == y["source"] and commun(x["a"], x["b"], y["a"], y["b"]) > MARGE_IMAGE})
    if plans:
        out.append({"type": "images", "plans": plans})
    oa, ob = a.get("ouverture") or {}, b.get("ouverture") or {}
    if (oa.get("image") and ob.get("image") and variantes.distance(oa["image"], ob["image"]) <= variantes.SEUIL_DEBUT) \
            or 0 in plans and any(x["source"] == ob.get("source") and x["i"] == 0 for x in a.get("extraits") or []):
        out.append({"type": "premiere_image"})
    ia, ib = a.get("images") or [], b.get("images") or []
    if ia and len(ia) == len(ib) and not plans:      # même contenu réencodé (autre fichier, autre recadrage léger)
        proches = sum(variantes.distance(x, y) <= variantes.SEUIL_IMAGE for x, y in zip(ia, ib))
        if proches >= variantes.PART_DOUBLON * len(ia):
            out.append({"type": "enchainement", "images": proches})
    return out


def _collisions_reutilisation(a: dict, b: dict) -> list[dict]:
    """02/01 (décision du propriétaire) : le même passage musical peut resservir. Ce qui compte : au moins 80 % de plans
    différents (mêmes moments des mêmes fichiers, reconnus par leur CONTENU : une couleur, un filtre ou un recadrage n'y
    change rien), une première image différente et pas le même enchaînement d'images."""
    out = []
    part = max(images_communes(a, b), images_communes(b, a))
    plans = plans_communs(a, b)
    if part > strategie_prod.part_commune_max() + 1e-6:
        out.append({"type": "images", "plans": plans, "part": round(min(part, 1), 2)})
    oa, ob = a.get("ouverture") or {}, b.get("ouverture") or {}
    if (oa.get("image") and ob.get("image") and variantes.distance(oa["image"], ob["image"]) <= variantes.SEUIL_DEBUT) \
            or 0 in plans and any(x["source"] == ob.get("source") and x["i"] == 0 for x in a.get("extraits") or []):
        out.append({"type": "premiere_image"})
    ia, ib = a.get("images") or [], b.get("images") or []
    if ia and len(ia) == len(ib) and not any(x["type"] == "images" for x in out):
        proches = sum(variantes.distance(x, y) <= variantes.SEUIL_IMAGE for x, y in zip(ia, ib))
        if proches >= variantes.PART_DOUBLON * len(ia):
            out.append({"type": "enchainement", "images": proches})
    return out


def meme_passage(a: dict, b: dict) -> bool:
    v = [a.get("debut"), a.get("fin"), b.get("debut"), b.get("fin")]
    return None not in v and strategie_prod.meme_passage((v[0], v[1]), (v[2], v[3]))


def seuil_jumelles(a: dict, b: dict) -> float:
    """Même compte : moitié des images au plus ; même passage musical (02/01) : 20 % au plus."""
    if strategie_prod.active("reutilisation") and meme_morceau(a, b) and meme_passage(a, b):
        return strategie_prod.part_commune_max() + 1e-6
    return PART_JUMELLES


def verifiable(f: dict) -> bool:
    return f.get("debut") is not None and f.get("fin") is not None and bool(f.get("extraits"))


def correction(cols: list[dict], impose: bool = False) -> str:
    """Plus petite correction possible : ouverture seule > passages concernés > autre passage musical > autre jour."""
    types = {c["type"] for c in cols}
    if not types:
        return ""
    if types & {"musique", "paroles"}:
        return "autre_jour" if impose else "autre_passage_ou_jour"
    if types == {"premiere_image"}:
        return "remplacer_ouverture"
    return "remplacer_plans" if "images" in types else "autre_jour"


def images_communes(a: dict, b: dict) -> float:
    """Part des plans de `a` déjà montrés dans `b` (quel que soit le morceau)."""
    ea, eb = a.get("extraits") or [], b.get("extraits") or []
    if min(len(ea), len(eb)) == 1:
        # 02/01 : vidéo d'un seul tenant (native) : compter des plans donnait 200 % → part de TEMPS commune, jamais plus de 100 %
        s = sum(max((commun(x["a"], x["b"], y["a"], y["b"]) for y in eb if x["source"] == y["source"]), default=0.0) for x in ea)
        total = min(sum(x["b"] - x["a"] for x in ea), sum(x["b"] - x["a"] for x in eb))
        return min(1.0, s / total) if total > 0 else 0.0
    n = sum(any(x["source"] == y["source"] and commun(x["a"], x["b"], y["a"], y["b"]) > MARGE_IMAGE for y in eb) for x in ea)
    return n / min(len(ea), len(eb)) if ea and eb else 0.0


def plans_communs(a: dict, b: dict) -> list[int]:
    """Numéros (à partir de 0) des plans de `a` dont le MOMENT exact du fichier source est aussi dans `b`."""
    return sorted({x["i"] for x in a.get("extraits") or [] for y in b.get("extraits") or []
                   if x["source"] == y["source"] and commun(x["a"], x["b"], y["a"], y["b"]) > MARGE_IMAGE})


def conflits(ordre: list[str], registre: dict, acceptes: dict | None = None) -> dict[str, dict]:
    """Vidéos presque jumelles d'un même morceau sur un même compte (31/12, M0192 / M0198 / M0199). `ordre` : la plus
    prioritaire d'abord ; elle garde sa place, les suivantes attendent. Doublons EXACTS seulement (même fichier, même
    moment) : deux images qui se ressemblent ne bloquent jamais. Des vidéos différentes d'un même morceau restent libres."""
    out, gardees = {}, []
    for code in ordre:
        f = registre.get(code)
        if not f or not f.get("extraits"):
            continue
        avec, plans, minimum, part = [], set(), 0, 0.0
        for g in gardees:
            if g["compte"] != f["compte"] or not meme_morceau(f, g) or g["code"] in (acceptes or {}).get(code, ()):
                continue
            p = max(images_communes(f, g), images_communes(g, f))
            if p < PART_JUMELLES:
                continue
            miens = plans_communs(f, g)
            avec.append(g["code"])
            plans.update(miens)
            petit = min(len(f["extraits"]), len(g["extraits"]))
            minimum, part = max(minimum, len(miens) - math.ceil(PART_JUMELLES * petit) + 1), max(part, p)
        if avec:
            out[code] = {"avec": avec, "part": round(min(part, 1), 2), "plans": [i + 1 for i in sorted(plans)],
                         "total": len(f["extraits"]), "minimum": max(1, min(minimum, len(plans)))}
        else:
            gardees.append(f)
    return out


def remplacements(plans: list[dict], numeros: list[int], f: dict, registre: dict, banques: dict, empreintes: dict | None = None,
                  regles: dict | None = None) -> list[dict]:
    """Un autre extrait pour chaque plan demandé (numéros à partir de 1), le reste du montage intact. Jamais un moment déjà
    montré par une vidéo du même morceau, jamais la banque d'un autre artiste. Même calcul ici et au montage."""
    from .qualite import palier
    vivants = [g for k, g in registre.items() if k != f.get("code") and g.get("statut") not in HORS_JEU]
    memes = [g for g in vivants if meme_morceau(f, g)] + [f]
    usage: dict[str, int] = {}
    for g in vivants:
        if g.get("compte") == f.get("compte"):
            for s in {x["source"] for x in g.get("extraits") or []}:
                usage[s] = usage.get(s, 0) + 1
    fiches = {n: dict(x, nom=n, banque=b) for b, fs in (banques or {}).items() if b in ("banque-generale", f"banque-{f.get('artiste')}")
              for n, x in (fs or {}).items() if isinstance(x, dict) and x.get("duree")}
    libres = [x for x in fiches.values() if not regles or palier(x, regles) != "refuse"]
    pris = fenetres_prises(libres, memes, empreintes)
    # 01/01 : sans image de l'artiste, aucune série n'est permise (compositions du propriétaire, univers.py) ;
    # et la 1re image (miniature TikTok) ne vient jamais d'un fichier qui ouvre déjà une vidéo du même morceau
    from .univers import categorie
    avec_artiste = any(categorie({**(fiches.get(p.get("nom")) or {}), **p}) == "artiste" for i, p in enumerate(plans, 1) if i not in numeros)
    ouvertures = {x["source"] for g in memes for x in g.get("extraits") or [] if x["i"] == 0}
    out, faits = [], set()
    for n in numeros:
        p = plans[n - 1]
        vieux, besoin, choix = fiches.get(p.get("nom")) or {}, float(p["duree"]), []
        for x in libres:
            if x["nom"] in faits or x.get("serie") and (x.get("serie") != vieux.get("serie") or not avec_artiste):
                continue
            if n == 1 and source(x["nom"], empreintes) in ouvertures:
                continue
            t, fin = 0.0, float(x["duree"]) - besoin - 0.05
            while t <= fin and any(commun(t, t + besoin, a, b) > 0 for a, b in pris.get(x["nom"], [])):
                t += 0.25
            if t > fin:
                continue
            tags = {*(x.get("tags") or []), *(x.get("tags_auto") or [])} & {*(vieux.get("tags") or []), *(vieux.get("tags_auto") or [])}
            choix.append((usage.get(source(x["nom"], empreintes), 0) - 2 * min(len(tags), 3)
                          + 2 * abs((x.get("luminosite") or 0.3) - (vieux.get("luminosite") or 0.3)), x["nom"], round(t, 2)))
        if choix:
            _, nom, t = min(choix)
            faits.add(nom)
            out.append({"plan": n, "actuel": p.get("nom"), "nom": nom, "depart": t})
    return out


def du_jour(f: dict, le_jour: str, registre: dict, dates: dict | None = None) -> list[dict]:
    """Conflits si `f` sort ce jour-là : vidéos du même morceau, sur UN AUTRE compte, le même jour. Sur le MÊME compte :
    seulement deux vidéos presque jumelles, au moins la moitié des images en commun (31/12, ex. M0207 et M0212)."""
    out = []
    for code, autre in registre.items():
        if code == f.get("code") or not autre.get("compte") or autre.get("statut") in HORS_JEU:
            continue
        quand = (dates or {}).get(code) or jour(autre.get("publie") or autre.get("prevu"))
        if quand != le_jour:
            continue
        if autre["compte"] == f.get("compte"):
            part = images_communes(f, autre)
            if part >= seuil_jumelles(f, autre):
                out.append({"avec": code, "compte": autre["compte"], "communs": [{"type": "jumelles", "part": round(part, 2)}],
                            "correction": "autre_jour"})
            continue
        cols = collisions(f, autre)
        if not cols and meme_morceau(f, autre) and not (verifiable(f) and verifiable(autre)):
            cols = [{"type": "non_verifiable"}]        # extraits inconnus (anciennes vidéos) : dans le doute, un autre jour
        if cols:
            out.append({"avec": code, "compte": autre["compte"], "communs": cols, "correction": correction(cols, bool(f.get("impose")))})
    return out


# ---------------------------------------------------------------- avant le montage
def concurrentes(registre: dict, compte: str, artiste: str, titre: str, son: str, aujourd_hui: str) -> list[dict]:
    """Vidéos du même morceau, destinées à l'AUTRE compte, qui peuvent encore sortir (ou sorties aujourd'hui)."""
    moi = {"artiste": artiste, "morceau": albums.cle_titre(titre, artiste), "son": son}
    out = []
    for f in registre.values():
        if not f.get("compte") or f["compte"] == compte or f.get("statut") in HORS_JEU or not meme_morceau(moi, f):
            continue
        j = jour(f.get("publie"))
        if j is None or j >= aujourd_hui:
            out.append(f)
    return out


def passages_pris(autres: list[dict]) -> list[tuple[float, float]]:
    return [(f["debut"], f["fin"]) for f in autres if f.get("debut") is not None and f.get("fin") is not None]


def fenetres_prises(plans: list[dict], autres: list[dict], empreintes: dict | None) -> dict[str, list[tuple[float, float]]]:
    """{nom du plan: [(début, fin) interdits, en temps du plan]} pour visuels.choisir_plans."""
    par_source: dict[str, list] = {}
    for f in autres:
        for x in f.get("extraits") or []:
            par_source.setdefault(x["source"], []).append((x["a"], x["b"]))
    out: dict[str, list] = {}
    for p in plans:
        t0 = float(p.get("debut") or 0)
        for a, b in par_source.get(source(p.get("source") or p.get("nom"), empreintes), []):
            if commun(a, b, t0, t0 + float(p.get("duree") or 0)) > 0:
                out.setdefault(p["nom"], []).append((round(a - t0, 2), round(b - t0, 2)))
    return out


# ---------------------------------------------------------------- réservations (Git = verrou)
def reservation(f: dict, run: str, le: datetime) -> dict:
    return {**{k: f.get(k) for k in ("code", "artiste", "morceau", "titre", "son", "campagne", "compte", "debut", "fin")},
            "extraits": f.get("extraits") or [], "ouverture": f.get("ouverture") or {}, "run": run,
            "le": le.isoformat(timespec="seconds")}


def actives(resas: list, maintenant: datetime) -> list:
    return [r for r in resas or [] if (t := _instant(r.get("le"))) and maintenant - t <= timedelta(hours=RESERVATION_H)]


def meme_choix(n: dict, r: dict) -> bool:
    """Remplacement d'extraits : un extrait NEUF de `n` est déjà pris par un montage en cours du même morceau, quel que soit
    le compte (deux remplacements lancés ensemble), ou les deux vidéos s'ouvriraient sur le même fichier."""
    return meme_morceau(n, r) and any(
        x["source"] == y["source"] and (commun(x["a"], x["b"], y["a"], y["b"]) > 0 or x["i"] == 0 == y["i"])
        for x in n["extraits"] if x["i"] in n["neufs"] for y in r.get("extraits") or [])


def reserver(racine: Path, nouvelles: list[dict], maintenant: datetime, git, essais: int = 6, pause=None) -> list[dict]:
    """Réserve des extraits de façon atomique. `git(*args)` agit dans une copie de travail à part, à jour de main.
    Retourne [] si tout est réservé, sinon les réservations de l'autre compte qui bloquent (rien n'est alors écrit)."""
    f = Path(racine) / "data" / "reservations_extraits.json"
    codes = {n["code"] for n in nouvelles}
    for k in range(essais):
        git("fetch", "-q", "origin", "main")
        git("reset", "-q", "--hard", "origin/main")
        lues = actives(json.loads(f.read_text(encoding="utf-8")) if f.exists() else [], maintenant)
        autres = [r for r in lues if r["code"] not in codes]
        genes = [r for r in autres if any(meme_choix(n, r) if "neufs" in n else
                                          r.get("compte") != n.get("compte") and collisions({**n, "mots": []}, {**r, "mots": []})
                                          for n in nouvelles)]
        if genes:
            return genes
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(autres + nouvelles, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        git("add", "data/reservations_extraits.json")
        git("commit", "-q", "-m", f"Extraits réservés : {', '.join(sorted(codes))}")
        try:
            git("push", "-q", "origin", "HEAD:main")
            return []
        except Exception:  # noqa: BLE001 — un autre montage a poussé avant : on relit et on recommence
            if pause:
                pause(2 * (k + 1))
    raise RuntimeError("extraits non réservés (dépôt de données occupé)")


class Verrou:
    """Copie de travail jetable du dépôt de données : la réservation ne touche jamais aux fichiers du montage en cours."""

    def __init__(self, donnees: Path):
        import subprocess
        import tempfile
        self.source, self._sp = Path(donnees), subprocess
        self.dossier = Path(tempfile.mkdtemp(prefix="extraits_"))
        self._git(self.source, "fetch", "-q", "origin", "main")
        self._git(self.source, "worktree", "add", "-q", "--detach", "--force", str(self.dossier), "origin/main")

    def _git(self, ou, *a):
        self._sp.run(["git", "-C", str(ou), *a], check=True, capture_output=True, timeout=120)

    def git(self, *a):
        self._git(self.dossier, *a)

    def fermer(self):
        try:
            self._git(self.source, "worktree", "remove", "--force", str(self.dossier))
        except Exception:  # noqa: BLE001 — dossier temporaire : aucune incidence
            pass
