"""Passages RÉPÉTÉS d'un morceau (refrains, pré-refrains) et choix de la meilleure occurrence (02/01/2027).

Constat : une vidéo a été montée sur le 2e refrain d'un morceau, qui se terminait par 14 s chantées sans paroles, avec
un texte relevé à l'écoute seule. Une transcription du morceau ENTIER montre pourtant que le refrain et le pré-refrain
reviennent deux fois : leurs occurrences se repèrent par la répétition du texte, au même écart de temps.

C. `sections(segments)` : sections répétées, occurrences alignées, et par ligne un texte de consensus + un niveau
   (`concordant` : toutes les occurrences donnent les mêmes mots ; `divergent` : variantes gardées telles qu'entendues).
   `question_unique(sections)` : seulement les lignes divergentes, pour UNE question au propriétaire.
D. `classer(...)` compare les occurrences du refrain (brief, paroles présentes sur toute la durée, concordance, énergie,
   répétition avec les vidéos existantes, durée exploitable) ; `raccourcir(...)` arrête un passage à la fin de la
   dernière ligne fiable au lieu de le prolonger par du chant sans paroles, sans sortir des bornes de durée.

Entrée : segments minutés `{a, b, t}` (+ `p`, confiance moyenne du segment, facultatif). Fonctions pures : aucun réseau,
aucun fichier. Rien n'est inventé : un consensus ne contient que des mots entendus ; une ligne divergente reste une question.
Branché dans `run.py` derrière `choix_passage.actif`, COUPÉ par défaut (réglage manquant ou abîmé = comportement d'avant).
"""
from __future__ import annotations

import difflib
import re
import unicodedata

DEFAUT = {"actif": False, "fin_sans_paroles_max": 4.0}
ECART_MIN = 15.0          # deux occurrences d'une section sont séparées d'au moins 15 s (sinon : bégaiement de l'écoute)
FENETRE = 3.0             # tolérance sur l'écart de temps entre deux occurrences
PAIRES_MIN = 8            # paires de mots consécutifs identiques, au même écart, pour parler de section répétée
TROU_SECTION = 8.0        # au-delà, deux groupes de mots répétés sont deux sections
PAUSE = 1.5               # pause entre deux lignes qui sépare pré-refrain et refrain dans un bloc répété
DUREE_SECTION_MIN = 6.0
CONFIANCE_MIN_LOG = -1.0  # `p` négatif = log-probabilité moyenne (Whisper) ; `p` entre 0 et 1 = probabilité
CONFIANCE_MIN = 0.35
BRUITS = ("musique", "soustitrage", "soustitres", "mercidavoirregarde", "abonnezvous")
POIDS = {"brief": 0.30, "couverture": 0.25, "concordance": 0.15, "energie": 0.10, "inedit": 0.10, "duree": 0.10}


def reglage(cfg: dict) -> dict:
    """{actif, fin_sans_paroles_max}. `actif` exige `true` ; tout autre contenu = coupé."""
    x = cfg.get("choix_passage") if isinstance(cfg.get("choix_passage"), dict) else {}
    n = x.get("fin_sans_paroles_max")
    return {"actif": x.get("actif") is True,
            "fin_sans_paroles_max": float(n) if type(n) in (int, float) and 1 <= n <= 15 else DEFAUT["fin_sans_paroles_max"]}


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return re.sub(r"[^a-z0-9]", "", "".join(ch for ch in t if not unicodedata.combining(ch)))


ELISIONS = {"je": "j", "le": "l", "de": "d", "que": "qu", "me": "m", "te": "t", "se": "s", "ne": "n", "ce": "c"}


def jetons(mot: str) -> list[str]:
    """Un mot → ses jetons de COMPARAISON (jamais affichés) : « j'voulais » et « je voulais » donnent les mêmes, comme
    « brrr » et « brr » ou « Hawaii » et « Hawaï ». Une vraie différence de mot (« le » / « les ») reste une différence."""
    out = []
    for x in re.split(r"[’'`\-]", mot or ""):
        n = re.sub(r"(.)\1+", r"\1", norm(x))
        if n:
            out.append(ELISIONS.get(n, n))
    return out


def _mots(segments: list[dict]) -> list[dict]:
    """Jetons {n (comparaison), mot (texte d'origine, porté par le 1er jeton du mot), t, ligne} ; l'instant est réparti dans
    le segment selon la longueur du texte."""
    out = []
    for k, s in enumerate(segments):
        mots = [m for m in str(s.get("t") or "").split() if jetons(m)]
        total, fait = sum(len(m) for m in mots) or 1, 0
        for m in mots:
            for x, n in enumerate(jetons(m)):
                out.append({"n": n, "mot": m if x == 0 else "", "t": float(s["a"]) + (float(s["b"]) - float(s["a"])) * fait / total, "ligne": k})
            fait += len(m)
    return out


def _texte(lot: list[dict]) -> str:
    return " ".join(w["mot"] for w in lot if w["mot"])


def lignes_depuis_mots(mots: list[dict], pause: float = 0.6, maximum: int = 12) -> list[dict]:
    """Segments `{a, b, t, p}` à partir de mots horodatés `{debut, fin, mot, proba}` (transcription rapide du morceau)."""
    out: list[dict] = []
    for w in sorted(mots or [], key=lambda x: float(x["debut"])):
        if out and float(w["debut"]) - out[-1]["b"] < pause and out[-1]["n"] < maximum:
            s = out[-1]
            s.update(b=float(w["fin"]), t=s["t"] + " " + w["mot"].strip(), n=s["n"] + 1, s=s["s"] + float(w.get("proba", 1.0)))
        else:
            out.append({"a": float(w["debut"]), "b": float(w["fin"]), "t": w["mot"].strip(), "n": 1, "s": float(w.get("proba", 1.0))})
    return [{"a": s["a"], "b": s["b"], "t": s["t"], "p": round(s["s"] / s["n"], 3)} for s in out]


# ------------------------------------------------------------------------------------------------ fiabilité d'une ligne
def _proche(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def fiables(segments: list[dict]) -> list[bool]:
    """Une ligne est fiable si elle n'est ni un bruit connu de l'écoute (« Musique », « Sous-titrage… »), ni sous le seuil
    de confiance, ni la RÉPÉTITION immédiate de la ligne précédente (boucle de l'écoute sur un passage mal entendu : la
    première ligne reste fiable, les suivantes non)."""
    out = []
    for k, s in enumerate(segments):
        n = norm(s.get("t") or "")
        p = s.get("p")
        faible = isinstance(p, (int, float)) and not isinstance(p, bool) and (p < CONFIANCE_MIN_LOG if p <= 0 else p < CONFIANCE_MIN)
        bruit = not n or any(n.startswith(x) for x in BRUITS)
        boucle = k > 0 and float(s["a"]) - float(segments[k - 1]["b"]) < 6 and _proche(n, norm(segments[k - 1].get("t") or "")) >= 0.75 \
            and len(n) >= 12
        out.append(not (faible or bruit or boucle))
    return out


# ------------------------------------------------------------------------------------------------ C. sections répétées
def _blocs(mots: list[dict]) -> list[tuple[float, list[tuple[int, int]]]]:
    """[(écart, [(i, j)])] : groupes de paires de mots consécutifs identiques, séparées du même écart de temps."""
    ou: dict[tuple[str, str], list[int]] = {}
    for i in range(len(mots) - 1):
        ou.setdefault((mots[i]["n"], mots[i + 1]["n"]), []).append(i)
    paires = sorted((mots[j]["t"] - mots[i]["t"], i, j) for lot in ou.values() for x, i in enumerate(lot) for j in lot[x + 1:]
                    if mots[j]["t"] - mots[i]["t"] >= ECART_MIN)
    out = []
    while paires:
        meilleur, debut = 0, 0
        for k in range(len(paires)):                           # fenêtre la plus dense sur l'écart
            n = sum(1 for x in paires[k:] if x[0] - paires[k][0] <= FENETRE) if k == 0 or paires[k][0] != paires[k - 1][0] else 0
            if n > meilleur:
                meilleur, debut = n, k
        if meilleur < PAIRES_MIN:
            break
        lot = paires[debut:debut + meilleur]
        out.append((sum(x[0] for x in lot) / len(lot), sorted((i, j) for _, i, j in lot)))
        pris = {i for _, i, _ in lot} | {j for _, _, j in lot}
        paires = [x for x in paires if x not in lot and not (x[1] in pris and x[2] in pris)]
    return out


def _aligner(ref: list[dict], autre: list[dict], lignes_ref: list[int]) -> dict[int, list[dict]]:
    """Mots de l'autre occurrence rangés sous chaque ligne de la référence (alignement de séquences)."""
    sm = difflib.SequenceMatcher(None, [w["n"] for w in ref], [w["n"] for w in autre], autojunk=False)
    rang = {k: [] for k in lignes_ref}
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "delete":
            continue
        if op == "insert":
            for w in autre[j1:j2]:          # mot en plus : sous la ligne d'avant s'il est dit dans le même souffle, sinon la suivante
                avant = i1 > 0 and (i1 >= len(ref) or (j1 > 0 and w["ligne"] == autre[j1 - 1]["ligne"]))
                rang[ref[i1 - 1 if avant else i1]["ligne"]].append(w)
            continue
        if op == "equal":
            for x, w in enumerate(autre[j1:j2]):
                rang[ref[i1 + x]["ligne"]].append(w)
            continue
        # remplacé : chaque mot va sous le mot de référence qui lui ressemble le plus, sans jamais revenir en arrière
        a, b = ref[i1:i2], autre[j1:j2]
        note = [[_proche(x["n"], y["n"]) for x in a] for y in b]
        cout = [[0.0] * len(a) for _ in b]
        for y in range(len(b)):
            for x in range(len(a)):
                cout[y][x] = note[y][x] + (max(cout[y - 1][:x + 1]) if y else 0.0)
        x = max(range(len(a)), key=lambda k: (cout[-1][k], -k))
        places = [0] * len(b)
        for y in range(len(b) - 1, -1, -1):
            places[y] = x
            if y:
                x = max(range(x + 1), key=lambda k: (cout[y - 1][k], -k))
        for y, w in enumerate(b):
            rang[a[places[y]]["ligne"]].append(w)
    return rang


def sections(segments: list[dict], titre: str = "") -> list[dict]:
    """Sections répétées du morceau, de la première à la dernière :
    {type, occurrences: [[a, b], …], lignes: [{n, a, b, texte, niveau, consensus, variantes: [{a, b, texte}]}], concordance}.
    `type` : « refrain » pour la partie du bloc répété qui contient le titre du morceau (et ce qui la suit), « pre_refrain »
    pour ce qui la précède ; sans titre reconnu : « section_repetee » (on n'affirme pas ce qu'on ne sait pas)."""
    segments = sorted((s for s in segments if norm(s.get("t") or "")), key=lambda s: float(s["a"]))
    mots = _mots(segments)
    blocs = []
    for ecart, paires in _blocs(mots):
        groupes: list[list[tuple[int, int]]] = []
        for i, j in paires:
            if groupes and mots[i]["t"] - mots[groupes[-1][-1][0]]["t"] <= TROU_SECTION:
                groupes[-1].append((i, j))
            else:
                groupes.append([(i, j)])
        for g in groupes:
            if len(g) < PAIRES_MIN:
                continue
            l0, l1 = mots[g[0][0]]["ligne"], mots[g[-1][0] + 1]["ligne"]
            m0, m1 = mots[g[0][1]]["ligne"], mots[g[-1][1] + 1]["ligne"]
            if l1 >= m0 or float(segments[l1]["b"]) - float(segments[l0]["a"]) < DUREE_SECTION_MIN:
                continue
            blocs.append({"ref": (l0, l1), "autres": [(m0, m1)]})
    fusion: list[dict] = []                                     # même référence vue avec plusieurs écarts : 3 occurrences ou plus
    for b in sorted(blocs, key=lambda x: x["ref"]):
        meme = next((f for f in fusion if min(f["ref"][1], b["ref"][1]) - max(f["ref"][0], b["ref"][0]) + 1
                     >= 0.5 * (b["ref"][1] - b["ref"][0] + 1)), None)
        if meme:
            meme["ref"] = (min(meme["ref"][0], b["ref"][0]), max(meme["ref"][1], b["ref"][1]))
            meme["autres"] += b["autres"]
        elif not any(b["ref"][0] >= o[0] and b["ref"][1] <= o[1] for f in fusion for o in f["autres"]):
            fusion.append(b)
    out = []
    for b in fusion:
        out += _decouper(b, segments, mots, norm(titre))
    return out


def _decouper(bloc: dict, segments: list[dict], mots: list[dict], titre: str) -> list[dict]:
    l0, l1 = bloc["ref"]
    ref = [w for w in mots if l0 <= w["ligne"] <= l1]
    rangs = [_aligner(ref, [w for w in mots if m0 <= w["ligne"] <= m1], list(range(l0, l1 + 1))) for m0, m1 in bloc["autres"]]
    lignes = []
    for k in range(l0, l1 + 1):
        s = segments[k]
        attendu = [w["n"] for w in ref if w["ligne"] == k]
        variantes, communs = [{"a": round(float(s["a"]), 2), "b": round(float(s["b"]), 2), "texte": s["t"].strip()}], set(range(len(attendu)))
        egales = True
        for r in rangs:
            lot = r.get(k) or []
            variantes.append({"a": round(lot[0]["t"], 2) if lot else None, "b": round(lot[-1]["t"], 2) if lot else None,
                              "texte": _texte(lot)})
            egales = egales and [w["n"] for w in lot] == attendu
            blocs = difflib.SequenceMatcher(None, attendu, [w["n"] for w in lot], autojunk=False).get_matching_blocks()
            communs &= {x.a + d for x in blocs for d in range(x.size)}
        mots_ligne = [w for w in ref if w["ligne"] == k]
        lignes.append({"n": k, "a": variantes[0]["a"], "b": variantes[0]["b"], "texte": s["t"].strip(),
                       "niveau": "concordant" if egales else "divergent",
                       "consensus": s["t"].strip() if egales else _texte([w for x, w in enumerate(mots_ligne) if x in communs]),
                       "variantes": [] if egales else variantes})
    seules = lambda x: bool(x["variantes"]) and not any(v["texte"] for v in x["variantes"][1:])  # noqa: E731
    while lignes and seules(lignes[0]):                          # ligne du bord sans équivalent ailleurs : hors de la section
        lignes.pop(0)
    while lignes and seules(lignes[-1]):
        lignes.pop()
    if not lignes:
        return []
    # pré-refrain / refrain : coupe aux pauses entre lignes ; la partie qui contient le titre ouvre le refrain
    parts: list[list[dict]] = [[]]
    for x in lignes:
        if parts[-1] and x["a"] - parts[-1][-1]["b"] >= PAUSE:
            parts.append([])
        parts[-1].append(x)
    du_titre = next((k for k, p in enumerate(parts) if titre and any(titre in norm(x["texte"]) for x in p)), None)
    if du_titre is None:
        groupes = [("section_repetee", lignes)]
    else:
        avant = [x for p in parts[:du_titre] for x in p]
        groupes = ([("pre_refrain", avant)] if avant else []) + [("refrain", [x for p in parts[du_titre:] for x in p])]
    out = []
    for genre, lot in groupes:
        occ = [[lot[0]["a"], lot[-1]["b"]]]
        for r in range(len(bloc["autres"])):
            ts = [v for x in lot for v in ([x["variantes"][r + 1]] if x["variantes"] else [_variante(rangs[r], x["n"])]) if v["a"] is not None]
            if ts:
                occ.append([ts[0]["a"], _fin_ligne(segments, ts[-1]["b"])])
        ok = sum(1 for x in lot if x["niveau"] == "concordant")
        out.append({"type": genre, "occurrences": occ, "lignes": lot, "concordance": round(ok / len(lot), 2)})
    return out


def _variante(rang: dict, k: int) -> dict:
    lot = rang.get(k) or []
    return {"a": round(lot[0]["t"], 2) if lot else None, "b": round(lot[-1]["t"], 2) if lot else None}


def _fin_ligne(segments: list[dict], t: float) -> float:
    """Fin du segment qui contient l'instant `t` (l'instant d'un mot est estimé : la fin de sa ligne est mesurée)."""
    return next((round(float(s["b"]), 2) for s in segments if float(s["a"]) - 0.01 <= t <= float(s["b"]) + 0.01), round(t, 2))


def mmss(t: float | None) -> str:
    return "?" if t is None else f"{int(t // 60)}:{int(t % 60):02d}"


def question_unique(secs: list[dict], maximum: int = 8) -> dict | None:
    """UNE question pour le propriétaire : seulement les lignes où les occurrences ne donnent pas les mêmes mots.
    {question, lignes: [{section, minutages, commun, variantes}], divergentes, concordantes, restantes}. None = rien à demander."""
    lot = [(s["type"], x) for s in secs for x in s["lignes"] if x["niveau"] == "divergent"]
    total = sum(len(s["lignes"]) for s in secs)
    if not lot:
        return None
    lignes = [{"section": genre, "minutages": [[v["a"], v["b"]] for v in x["variantes"] if v["a"] is not None],
               "commun": x["consensus"], "variantes": list(dict.fromkeys(v["texte"] for v in x["variantes"] if v["texte"]))}
              for genre, x in lot[:maximum]]
    return {"question": f"Pour {len(lot)} ligne(s) du passage répété, les deux écoutes ne donnent pas les mêmes mots : "
                        "quelle est la bonne phrase ? (les autres lignes concordent)",
            "lignes": lignes, "divergentes": len(lot), "concordantes": total - len(lot), "restantes": max(0, len(lot) - maximum)}


# ------------------------------------------------------------------------------------------------ D. choix du passage
def derniere_fiable(segments: list[dict], debut: float, fin: float, trou: float) -> float | None:
    """Fin de la dernière ligne fiable d'une suite SANS trou de plus de `trou` secondes à partir de `debut`, au plus tard
    à `fin`. None : aucune ligne fiable dans le passage."""
    ok = fiables(segments)
    t = None
    for s, f in zip(segments, ok):
        a, b = float(s["a"]), float(s["b"])
        if not f or b <= debut or b > fin + 0.05:
            continue
        if t is not None and a - t > trou:
            break
        if t is None and a - debut > trou:
            return None
        t = b
    return t


def couverture(segments: list[dict], debut: float, fin: float) -> float:
    """Part de la durée couverte par des lignes fiables (0–1)."""
    ok = fiables(segments)
    d = sum(max(0.0, min(float(s["b"]), fin) - max(float(s["a"]), debut)) for s, f in zip(segments, ok) if f)
    return round(min(1.0, d / max(fin - debut, 0.1)), 3)


def raccourcir(debut: float, fin: float, segments: list[dict], duree_min: float, trou: float = DEFAUT["fin_sans_paroles_max"]) -> dict:
    """Ne pas finir un passage par une longue partie chantée sans paroles : la fin est ramenée à la fin de la dernière
    ligne fiable si la queue sans paroles dépasse `trou` et si la durée reste ≥ `duree_min`. {debut, fin, raccourci, motif}."""
    t = derniere_fiable(segments, debut, fin, trou)
    if t is None:
        return {"debut": debut, "fin": fin, "raccourci": False, "motif": "aucune ligne fiable dans le passage"}
    if fin - t <= trou:
        return {"debut": debut, "fin": fin, "raccourci": False, "motif": ""}
    neuve = max(t, debut + duree_min)                           # jamais sous la durée minimale existante
    if fin - neuve < 1.0:
        return {"debut": debut, "fin": fin, "raccourci": False,
                "motif": f"{fin - t:.0f} s sans paroles fiables à la fin, mais la durée est déjà au minimum ({duree_min:g} s)"}
    return {"debut": debut, "fin": round(neuve, 2), "raccourci": True, "derniere_ligne_fiable": round(t, 2),
            "motif": f"{fin - neuve:.0f} s sans paroles fiables retirées à la fin"
                     + (f" (il en reste {neuve - t:.1f} s pour tenir la durée minimale)" if neuve > t + 0.05 else "")}


def classer(secs: list[dict], segments: list[dict], duree_min: float, duree_max: float, *, exige: str = "refrain",
            energie=None, deja: list[tuple[float, float]] | None = None, trou: float = DEFAUT["fin_sans_paroles_max"]) -> list[dict]:
    """Une proposition par occurrence de la section exigée (« refrain » ; sinon toutes les sections répétées), de la
    meilleure à la moins bonne : {debut, fin, duree, occurrence, note, criteres, ecarte}. Le passage commence à
    l'occurrence, se prolonge sur les lignes fiables qui suivent (jamais au-delà de `duree_max`, jamais à travers un trou
    sans paroles) puis, s'il reste trop court, remonte sur les lignes fiables qui précèdent. `energie(a, b)` → 0–1 (absente :
    neutre). `deja` : passages des vidéos existantes du morceau."""
    segments = sorted(segments, key=lambda s: float(s["a"]))
    ok = fiables(segments)
    cibles = [s for s in secs if s["type"] == exige] or ([] if exige == "refrain" and any(s["type"] == "refrain" for s in secs) else secs)
    out = []
    for s in cibles:
        for rang, (a, b) in enumerate(s["occurrences"]):
            fin = derniere_fiable(segments, a, a + duree_max, trou)
            debut = a
            if fin is not None and fin - debut < duree_min:      # trop court : lignes fiables juste avant, sans trou
                for x, f in sorted(zip(segments, ok), key=lambda k: -float(k[0]["a"])):
                    if float(x["a"]) >= debut or not f:
                        if float(x["a"]) < debut:
                            break
                        continue
                    if debut - float(x["b"]) > trou or fin - float(x["a"]) > duree_max:
                        break
                    debut = float(x["a"])
                    if fin - debut >= duree_min:
                        break
            duree = 0.0 if fin is None else fin - debut
            pris = max((max(0.0, min(fin or a, z) - max(debut, d)) / max(duree, 0.1) for d, z in deja or []), default=0.0)
            crit = {"brief": 1.0 if s["type"] == exige or exige != "refrain" else 0.0,
                    "couverture": 0.0 if fin is None else couverture(segments, debut, fin),
                    "concordance": s["concordance"],
                    "energie": 0.5 if energie is None or fin is None else round(float(energie(debut, fin)), 3),
                    "inedit": round(1.0 - min(1.0, pris), 3),
                    "duree": round(min(1.0, duree / max(duree_max, 1)), 3)}
            ecarte = "" if duree >= duree_min else "durée exploitable insuffisante (paroles fiables trop courtes)"
            out.append({"debut": round(debut, 2), "fin": None if fin is None else round(fin, 2), "duree": round(duree, 2),
                        "section": s["type"], "occurrence": rang + 1, "refrain": [a, b], "criteres": crit, "ecarte": ecarte,
                        "note": round(sum(POIDS[k] * v for k, v in crit.items()), 3)})
    return sorted(out, key=lambda x: (bool(x["ecarte"]), -x["note"], x["debut"]))


def ajuster_choisis(choisis: list[dict], mots: list[dict], analyse: dict, cfg: dict, titre: str, duree_min: float, duree_max: float,
                    deja: list[tuple[float, float]] | None = None, log=print) -> list[dict]:
    """Branchement de `run.py` (coupé par défaut) : pour un passage choisi AUTOMATIQUEMENT, préfère la meilleure occurrence
    du refrain quand il y en a plusieurs, puis retire une fin sans paroles. Un passage imposé, de campagne ou retrouvé
    sur TikTok n'est jamais déplacé. Sans transcription du morceau : rien ne change."""
    r = reglage(cfg)
    if not r["actif"] or not choisis or not mots:
        return choisis
    from . import passages
    segments = lignes_depuis_mots(mots)
    secs = sections(segments, titre)
    beats = analyse.get("beats") or []

    def energie(a, b):
        return passages._moyenne(analyse["energie"], beats, a, b) if beats and analyse.get("energie") else 0.5
    propositions = [p for p in classer(secs, segments, duree_min, duree_max, energie=energie, deja=deja, trou=r["fin_sans_paroles_max"])
                    if not p["ecarte"]]
    out = []
    for k, c in enumerate(choisis):
        if c.get("source_passage", "auto") not in ("auto", "refrain_secours"):
            out.append(c)
            continue
        neuf = dict(c)
        if k == 0 and propositions and any(s["type"] == "refrain" for s in secs):
            p = propositions[0]
            if abs(p["debut"] - c["debut"]) > 1.0:
                cale = passages.passage_force(p["debut"], p["fin"], analyse)
                if duree_min <= cale["fin"] - cale["debut"] <= duree_max + 0.01:
                    log(f"   passage déplacé sur la meilleure occurrence du refrain : {mmss(cale['debut'])}–{mmss(cale['fin'])}")
                    neuf.update(debut=cale["debut"], fin=cale["fin"], source_passage="refrain_compare", type="refrain",
                                details=dict(c.get("details") or {}, occurrences=[{kk: p[kk] for kk in ("debut", "fin", "note", "occurrence")}
                                                                                   for p in propositions[:4]]))
        x = raccourcir(neuf["debut"], neuf["fin"], segments, duree_min, r["fin_sans_paroles_max"])
        if x["raccourci"]:
            bornes = [t for t in passages.mesures(analyse) + [analyse["duree"]] if x["fin"] <= t <= neuf["fin"] and t - neuf["debut"] >= duree_min]
            if bornes and bornes[0] < neuf["fin"] - 0.05:          # fin sur la 1re mesure après la dernière ligne fiable
                log(f"   fin du passage ramenée de {mmss(neuf['fin'])} à {mmss(bornes[0])} ({x['motif']})")
                neuf.update(fin=round(bornes[0], 2), fin_raccourcie=x["motif"])
        out.append(neuf)
    return out
