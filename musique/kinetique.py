"""Profil graphique « orange_kinetic » (27/12, compte @clipsgamebybon1) — typographie cinétique.

Paroles normales : Montserrat ExtraBold blanc, MAJUSCULES, apparaissent mot par mot (fondu 80 ms) en gardant les mots
précédents, 2 lignes maximum, groupes naturels de 2 à 6 mots. Mot fort : la phrase disparaît, le mot apparaît SEUL,
en Montserrat Black orange profond #F05A12, environ deux fois plus grand. Aucun contour, ombre noire légère.
Le profil « calligraphie_rose » (compte @clipgamebybon4) n'est pas touché.

Choix des mots orange (logique artistique, pas « toujours le dernier mot ») : mot plein (pas un petit mot), rime avec
la fin du vers précédent, accent de la voix (énergie du son au moment du mot), mot répété du refrain (alternance
blanc / orange), début de vers après un silence ; un écart minimum entre deux mots orange ; jamais un mot incertain.
"""
from __future__ import annotations

import re
import unicodedata

PETITS = set("""a à au aux de du des d en et l la le les un une un' ou où y je j tu il elle on nous vous ils elles me m
te t se s ce c ça ca ma mon mes ta ton tes sa son ses qui que qu ne n pas plus pour par sur dans avec sans est
c'est j'ai t'as y'a cest jai tas mais si comme quand the i you it to of and in on is my""".split())

DEFAUT = {"police": "Montserrat Black", "police_forte": "Montserrat Black", "couleur": "#FFFFFF",
          "couleur_forte": "#D9480F", "taille": 66, "taille_forte": 128, "y": 960, "ombre": 2,
          "frequence": 0.16, "ecart_min": 1.6, "fondu_ms": 80, "assombrissement": "sombre"}


def _ass_couleur(hexa: str, alpha: str = "00") -> str:
    h = hexa.lstrip("#")
    return f"&H{alpha}{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def _t(s: float) -> str:
    s = max(0.0, s)
    return f"{int(s // 3600)}:{int(s % 3600 // 60):02d}:{s % 60:05.2f}"


def _norm(m: str) -> str:
    m = unicodedata.normalize("NFKD", m.lower())
    return "".join(ch for ch in m if ch.isalnum() or ch == "'")


def _coeur(m: str) -> str:
    """« m'ont » → « ont », « l'heure » → « heure » : on juge le mot sans l'élision."""
    n = _norm(m)
    return n.split("'")[-1] if "'" in n and len(n.split("'")[0]) <= 3 else n


def _maj(m: str) -> str:
    return m.upper().replace("'", "’")


def _rime(a: str, b: str) -> bool:
    a, b = _norm(a), _norm(b)
    return len(a) > 2 and len(b) > 2 and a != b and a[-2:] == b[-2:]


def _nettoie(m: str) -> str:
    return re.sub(r"^[\"«(\-]+|[\"»),;:.!?…\-]+$", "", (m or "").strip())


def vers(mots: list[dict]) -> list[list[dict]]:
    """Vers = coupure sur majuscule de début de ligne ou silence (respiration)."""
    out, g = [], []
    for w in mots:
        if g and (w["mot"][:1].isupper() or w["debut"] - g[-1]["fin"] > 0.45):
            out.append(g)
            g = []
        g.append(w)
    if g:
        out.append(g)
    return out


def choisir_forts(mots: list[dict], energie=None, frequence: float = 0.16, ecart_min: float = 1.6) -> set[int]:
    """Indices des mots mis en orange. energie(t) -> 0..1 (accent de la voix), facultatif."""
    if not mots:
        return set()
    vs = vers(mots)
    fin_vers = {}
    idx = 0
    for v in vs:
        for k in range(len(v)):
            fin_vers[idx + k] = (k == len(v) - 1, idx, idx + len(v) - 1)
        idx += len(v)
    compte = {}
    for w in mots:
        compte[_norm(w["mot"])] = compte.get(_norm(w["mot"]), 0) + 1
    scores = []
    fins = [vs_i[-1]["mot"] for vs_i in vs]
    for i, w in enumerate(mots):
        n = _coeur(w["mot"])
        if not n or n in PETITS or len(n) < 4 or w.get("incertain"):
            scores.append(-9)
            continue
        s = min(len(n), 9) / 9                                  # mot plein
        dernier, debut_v, fin_v = fin_vers[i]
        if dernier:
            v_num = sum(1 for x in fin_vers.values() if x[0] and x[2] < i)
            if v_num and _rime(w["mot"], fins[v_num - 1]):
                s += 0.8                                        # rime avec le vers précédent
            s += 0.15                                           # fin de phrase : un peu, pas systématiquement
        if i == debut_v and i and w["debut"] - mots[i - 1]["fin"] > 0.4:
            s += 0.3                                            # attaque après une respiration
        if compte.get(n, 0) >= 3:
            s += 0.5                                            # mot du refrain
        if energie:
            s += 1.2 * float(energie(w["debut"]))               # accent de la voix
        scores.append(s)
    cible = max(1, round(len(mots) * frequence))
    ordre = sorted(range(len(mots)), key=lambda i: -scores[i])
    forts: list[int] = []
    for i in ordre:
        if scores[i] <= 0 or len(forts) >= cible:
            break
        if all(abs(mots[i]["debut"] - mots[j]["debut"]) >= ecart_min for j in forts):
            forts.append(i)
    # refrain : un mot répété alterne blanc / orange (une occurrence sur deux)
    rep = {}
    for i in sorted(forts):
        n = _norm(mots[i]["mot"])
        rep[n] = rep.get(n, 0) + 1
    final = set()
    vus = {}
    for i in sorted(forts):
        n = _norm(mots[i]["mot"])
        vus[n] = vus.get(n, 0) + 1
        if rep[n] == 1 or vus[n] % 2 == 1:
            final.add(i)
    return final


def _taille_forte(mot: str, base: int) -> int:
    return int(min(base, 860 / max(1, len(mot) * 0.70)))


def styles(r: dict) -> list[str]:
    noir = _ass_couleur("#000000", "70")
    return [f"Style: KinNormal,{r['police']},{r['taille']},{_ass_couleur(r['couleur'])},{_ass_couleur(r['couleur'])},"
            f"&H00000000,{noir},0,0,0,0,100,100,1,0,1,0,{r['ombre']},5,60,60,0,1",
            f"Style: KinFort,{r['police_forte']},{r['taille_forte']},{_ass_couleur(r['couleur_forte'])},"
            f"{_ass_couleur(r['couleur_forte'])},&H00000000,{noir},0,0,0,0,100,100,1,0,1,0,{r['ombre']},5,60,60,0,1"]


def evenements(mots: list[dict], duree: float, reglage: dict | None = None, energie=None, x: int = 540) -> list[str]:
    """Chronologie STRICTE (28/12) : un seul affichage à la fois, chaque texte disparaît avant le suivant
    (jamais un mot écrit sur un autre). Mot fort en fin de phrase → seul, en grand ; mot fort au milieu d'une
    phrase → en orange DANS la phrase, avec les mots blancs (ex. 2 blancs + le 3e orange)."""
    r = {**DEFAUT, **(reglage or {})}
    ms = []
    for w in mots:
        m = _nettoie(w.get("mot", ""))
        if m and w["fin"] > 0 and w["debut"] < duree and not w.get("cache"):
            ms.append({**w, "mot": m})
    forts = choisir_forts(ms, energie, r["frequence"], r["ecart_min"])
    fondu = int(r["fondu_ms"])
    orange = _ass_couleur(r["couleur_forte"])
    pos = f"\\an5\\pos({x},{r['y']})"
    taille_inline = int(r["taille"] * 1.18)
    # groupes de 2–6 mots par vers ; un mot fort en FIN de groupe part seul en grand
    groupes = []
    for v in vers(ms):                      # vers trop long : morceaux équilibrés de 6 mots au plus
        n = -(-len(v) // 6)
        t = -(-len(v) // n)
        groupes += [v[i:i + t] for i in range(0, len(v), t)]
    affichages = []   # (debut, style, texte)
    for g in groupes:
        idx = [ms.index(w) for w in g]
        seul = idx[-1] in forts and len(g) >= 2
        corps = g[:-1] if seul else g
        coupe = len(corps) if len(corps) <= 3 else -(-len(corps) // 2)
        for j, w in enumerate(corps):
            morceaux = []
            for q, x2 in enumerate(corps[: j + 1]):
                t = _maj(x2["mot"])
                if ms.index(x2) in forts:
                    t = f"{{\\c{orange}\\fs{taille_inline}}}{t}{{\\c{_ass_couleur(r['couleur'])}\\fs{r['taille']}}}"
                if q == j:
                    t = f"{{\\alpha&HFF&\\t(0,{fondu},\\alpha&H00&)}}{t}"
                morceaux.append(t + ("\\N" if q == coupe - 1 and q < j else " "))
            affichages.append((w["debut"], "KinNormal", f"{{{pos}}}" + "".join(morceaux).strip(), w))
        if seul:
            w = g[-1]
            affichages.append((w["debut"], "KinFort",
                               f"{{{pos}\\fs{_taille_forte(w['mot'], r['taille_forte'])}\\fad({fondu},0)}}{_maj(w['mot'])}", w))
        affichages.append((None, None, None, g[-1]))           # fin du groupe
    lignes = []
    vrais = [a for a in affichages if a[0] is not None]
    for k, (deb, style, texte, w) in enumerate(affichages):
        if deb is None:
            continue
        suivant = next((a[0] for a in affichages[k + 1:] if a[0] is not None), duree)
        fin_groupe = next((a[3] for a in affichages[k + 1:] if a[0] is None), w)
        # le texte reste jusqu'au mot suivant ; en fin de groupe il disparaît après le mot (ou au suivant)
        dernier = affichages[k + 1][0] is None if k + 1 < len(affichages) else True
        fin = min(suivant, max(w["fin"] + 0.35, deb + 0.45)) if dernier else suivant
        fin = min(fin, suivant, duree)
        if fin - deb < 0.04:
            continue
        lignes.append(f"Dialogue: 1,{_t(deb)},{_t(fin)},{style},,0,0,0,,{texte}")
    return lignes
