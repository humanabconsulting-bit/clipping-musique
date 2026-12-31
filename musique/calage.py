"""Calage des paroles sur la voix (chantier 4, 31/12) : texte et horaires contrôlés séparément, AVANT le montage.

Remplace l'ancien étalement qui pouvait poser 96 mots en 0,4 s quand un refrain répété servait de point d'accroche.
  caler()      1) horaires de lignes connus (LRCLIB, .lrc) et compatibles avec CE fichier son : chaque mot reste dans sa
                  ligne ; 2) sinon, seules les portions du texte vraiment entendues sont calées, bloc par bloc.
  controler()  concentration, absence sur un passage chanté, ordre, durées, dérive… mesurées par rapport au débit ENTENDU :
               un rap rapide n'est jamais pénalisé par un seuil arbitraire.
Fonctions pures : aucun réseau, aucun fichier. Temps en secondes, relatifs au PASSAGE sauf mention contraire.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from functools import lru_cache

DEBIT_MAX = 9.0           # mots/s : au-delà, on n'INVENTE pas d'horaire (un débit réellement entendu reste permis)
DEBIT_IMPOSSIBLE = 14.0   # mots/s : personne ne chante ça ; toujours une erreur de calage
TROU_LEGER, TROU_GRAVE = 4.0, 8.0   # s de chant sans paroles affichées
ACCORD_MIN = 0.35


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return re.sub(r"[^\w]", "", "".join(ch for ch in t if not unicodedata.combining(ch)))


@lru_cache(maxsize=200_000)
def ressemble(a: str, b: str) -> float:
    """1 = même mot, 0,6–1 = même mot écrit autrement (« folasses » / « follasses »), 0 = autre mot."""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 3:
        return 0.0
    r = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
    return r if r >= 0.75 else 0.0


def _aligner_local(a: list[str], b: list[str], trou_texte=0.5, trou_entendu=0.4) -> list[tuple[int, int]]:
    """Meilleure portion commune (Smith-Waterman) : un saut dans le texte coûte par mot sauté, donc on ne traverse
    jamais un couplet entier pour rejoindre un refrain identique plus loin. Retourne [(i texte, j entendu)]."""
    n, m = len(a), len(b)
    if not n or not m:
        return []
    H = [[0.0] * (m + 1) for _ in range(n + 1)]
    P = [[0] * (m + 1) for _ in range(n + 1)]
    meilleur, fin = 0.0, None
    for i in range(1, n + 1):
        h, haut, p, ai = H[i], H[i - 1], P[i], a[i - 1]
        for j in range(1, m + 1):
            s = ressemble(ai, b[j - 1])
            v, d = 0.0, 0
            if s:
                x = haut[j - 1] + (2.0 if len(ai) > 2 else 1.2) * s
                if x > v:
                    v, d = x, 1
            if haut[j] - trou_texte > v:
                v, d = haut[j] - trou_texte, 2
            if h[j - 1] - trou_entendu > v:
                v, d = h[j - 1] - trou_entendu, 3
            h[j], p[j] = v, d
            if v > meilleur:
                meilleur, fin = v, (i, j)
    out = []
    while fin:
        i, j = fin
        d = P[i][j]
        if d == 1:
            out.append((i - 1, j - 1))
            fin = (i - 1, j - 1)
        elif d == 2:
            fin = (i - 1, j)
        elif d == 3:
            fin = (i, j - 1)
        else:
            break
    return out[::-1]


def _blocs(a: list[str], entendus: list[dict], minimum=4) -> list[list[tuple[int, int]]]:
    """Portions du texte réellement chantées, dans l'ordre du SON. Un refrain écrit une fois mais chanté deux fois est
    retrouvé deux fois : le texte peut être relu, le temps n'avance que dans un sens."""
    b = [norm(w["mot"]) for w in entendus]

    def chercher(j0, j1):
        if j1 - j0 < minimum:
            return []
        paires = [(i, j + j0) for i, j in _aligner_local(a, b[j0:j1])]
        # sauts de texte impossibles à chanter dans le temps disponible : on coupe le bloc
        morceaux, cour = [], []
        for x in paires:
            if cour:
                sautes = x[0] - cour[-1][0] - 1
                temps = entendus[x[1]]["debut"] - entendus[cour[-1][1]]["fin"]
                if sautes > 2 and sautes > DEBIT_MAX * max(temps, 0.0) + 1:
                    morceaux.append(cour)
                    cour = []
            cour.append(x)
        morceaux.append(cour)
        gros = max(morceaux, key=len)
        if len(gros) < max(3, minimum - 1):
            return []
        return chercher(j0, gros[0][1]) + [gros] + chercher(gros[-1][1] + 1, j1)

    return chercher(0, len(b))


def _mots_des_lignes(lignes: list[dict]) -> list[dict]:
    out = []
    for k, li in enumerate(lignes):
        bouts = li["texte"].split()
        out += [{"mot": m, "ligne": k, "rang": r, "nb": len(bouts), "phrase": r == 0} for r, m in enumerate(bouts)]
    return out


def _repartir(mots: list[dict], t0: float, t1: float) -> None:
    """Place des mots non entendus entre deux instants, au prorata de leur longueur."""
    poids = [max(2, len(norm(w["mot"]))) for w in mots]
    total, t = sum(poids), t0
    for w, p in zip(mots, poids):
        d = (t1 - t0) * p / total
        w["debut"], w["fin"], w["entendu"] = t, t + d * 0.95, False
        t += d


def recoller(entendus: list[dict], texte: set[str]) -> list[dict]:
    """« every » + « day » → « everyday », « je » + « lui » → « j'lui » : deux mots entendus qui n'en font qu'un dans le texte."""
    out, k = [], 0
    longs = {x for x in texte if len(x) >= 4}
    while k < len(entendus):
        w = entendus[k]
        if k + 1 < len(entendus):
            y = entendus[k + 1]
            colle = norm(w["mot"]) + norm(y["mot"])
            if len(colle) >= 4 and y["debut"] - w["fin"] < 0.25 and not (norm(w["mot"]) in texte and norm(y["mot"]) in texte) \
                    and (colle in longs or any(ressemble(colle, x) >= 0.88 for x in longs)):
                out.append(dict(w, mot=f"{w['mot']} {y['mot']}", fin=y["fin"]))
                k += 2
                continue
        out.append(w)
        k += 1
    return out


# ------------------------------------------------------------------------------------------------ horaires connus
def decalage_lignes(lignes: list[dict], entendus: list[dict], debut: float) -> dict:
    """Les horaires des lignes collent-ils à ce fichier son ? Cherche l'écart constant qui place le plus de mots entendus
    dans leur ligne. {ecart, accord, sur} ; `sur` = assez de mots, et pas une autre version (vitesse, remix, live)."""
    temps = [x for x in lignes if x.get("debut") is not None]
    if not temps or not entendus:
        return {"ecart": 0.0, "accord": 0.0, "sur": False}
    bornes = [(x["debut"], temps[k + 1]["debut"] if k + 1 < len(temps) else x["debut"] + 6,
               {norm(m) for m in x["texte"].split()}) for k, x in enumerate(temps)]
    lot = [(debut + w["debut"], norm(w["mot"])) for w in entendus if len(norm(w["mot"])) > 1]
    if not lot:
        return {"ecart": 0.0, "accord": 0.0, "sur": False}

    def note(e, sous=lot):
        return sum(1 for t, m in sous if any(a - 0.5 <= t - e <= b + 0.5 and m in s for a, b, s in bornes)) / len(sous)

    essais = {round(k * 0.25, 2): 0.0 for k in range(-80, 81)}       # ± 20 s : intro coupée ou ajoutée
    for e in essais:
        essais[e] = note(e)
    haut = max(essais.values())
    # l'écart nul est l'hypothèse normale (même enregistrement) : un ou deux mots de mieux ailleurs ne la renversent pas
    if haut and essais[0.0] >= haut - max(0.05, 2.0 / len(lot)):
        haut_zero = essais[0.0]
        essais = {0.0: haut_zero}
    bons = [e for e, v in essais.items() if v >= haut - 0.02] or [0.0]
    ecart = min(bons, key=abs)
    # plusieurs écarts voisins aussi bons (la marge des lignes) : on prend le milieu du groupe contenant le meilleur
    groupe = [e for e in bons if abs(e - ecart) <= 1.5]
    ecart = 0.0 if 0.0 in groupe else sorted(groupe)[len(groupe) // 2]
    # même écart au début et à la fin du passage : sinon la vitesse diffère (accéléré, ralenti, live)
    stable = True
    if len(lot) >= 24:
        tiers = len(lot) // 3
        stable = all(note(ecart, x) >= 0.5 * haut for x in (lot[:tiers], lot[-tiers:]))
    return {"ecart": ecart, "accord": round(haut, 3), "sur": bool(haut >= 0.45 and stable and len(lot) >= 6)}


def caler_sur_lignes(lignes: list[dict], entendus: list[dict], duree: float, debut: float, ecart: float, voix: list | None = None) -> list[dict]:
    """Chaque ligne garde son horaire ; les mots entendus dans la ligne servent de repères, les autres se placent ENTRE eux."""
    temps = [x for x in lignes if x.get("debut") is not None]
    out = []
    for k, li in enumerate(temps):
        a = li["debut"] + ecart - debut
        suivante = temps[k + 1]["debut"] + ecart - debut if k + 1 < len(temps) else a + 8
        bouts = [{"mot": m, "phrase": r == 0} for r, m in enumerate(li["texte"].split())]
        if not bouts or suivante <= -0.2 or a >= duree - 0.2:
            continue
        pres = [w for w in entendus if a - 0.7 <= w["debut"] < suivante + 0.25]
        reperes = _aligner_local([norm(w["mot"]) for w in bouts], [norm(w["mot"]) for w in pres])
        # M0226 : « la » de la ligne d'avant pris pour celui de cette ligne → 5 mots écrasés devant lui. Un repère n'est gardé
        # que si les mots qui le précèdent ont le temps d'être chantés depuis le début de la ligne.
        while reperes and reperes[0][0] / DEBIT_MAX > pres[reperes[0][1]]["debut"] - (a - 0.7):
            reperes = reperes[1:]
        for i, j in reperes:
            bouts[i].update(debut=pres[j]["debut"], fin=pres[j]["fin"], entendu=True)
        # fin réelle de la ligne : la dernière voix entendue, sinon un débit parlé normal (jamais tout le silence qui suit)
        dernier = max((w["fin"] for w in pres), default=None)
        fin = min(suivante, max(a + 0.32 * len(bouts), dernier or 0.0))
        connus = [i for i, w in enumerate(bouts) if "debut" in w]
        # horaire de ligne posé avant la voix (M0217 : 1,4 s au lieu de 3,2 s) : le 1er mot attend que l'artiste chante
        if voix and not any(x <= a + 0.6 and y > a for x, y in voix):
            voisin = min((x for x, _ in voix if a < x < suivante), default=None)
            if voisin is not None and suivante - voisin >= len(bouts) / DEBIT_MAX:
                a = max(a, voisin - 0.2)
                fin = min(suivante, max(fin, a + 0.32 * len(bouts)))
        bords = [(-1, min(a, bouts[connus[0]]["debut"]) if connus else a)] + [(i, None) for i in connus] + [(len(bouts), None)]
        for (i, t), (j, _) in zip(bords, bords[1:]):
            trou = bouts[i + 1:j]
            if not trou:
                continue
            t0 = t if i < 0 else bouts[i]["fin"]
            t1 = bouts[j]["debut"] if j < len(bouts) else max(fin, t0 + 0.12 * len(trou))
            if len(trou) > DEBIT_MAX * max(t1 - t0, 0.001):          # repère douteux : place prise sur la voisine
                if i >= 0:
                    t0 = max(bouts[i]["debut"] + 0.08, t1 - len(trou) / DEBIT_MAX)
                    bouts[i]["fin"] = min(bouts[i]["fin"], t0)
                else:
                    t0 = t1 - len(trou) / DEBIT_MAX
            _repartir(trou, t0, t1)
        out += bouts
    return _finir(_ordonner(out), duree)


def _ordonner(mots: list[dict]) -> list[dict]:
    """Les mots s'affichent TOUJOURS dans l'ordre du texte (M0222 : fin d'une ligne et début de la suivante mélangés). Les mots
    entendus qui se suivent servent de repères ; entre deux repères, un groupe mal ordonné est replacé en entier."""
    lot = [w for w in mots if "debut" in w]
    if all(x["debut"] <= y["debut"] for x, y in zip(lot, lot[1:])):
        return mots
    meilleur, avant = {}, {}                       # plus longue suite croissante de mots entendus
    for i in (k for k, w in enumerate(lot) if w.get("entendu")):
        j = max((k for k in meilleur if lot[k]["debut"] < lot[i]["debut"]), key=lambda k: meilleur[k], default=None)
        meilleur[i], avant[i] = 1 + (meilleur[j] if j is not None else 0), j
    i, reperes = max(meilleur, key=meilleur.get, default=None), []
    while i is not None:
        reperes.insert(0, i)
        i = avant[i]
    for i, j in zip([-1, *reperes], [*reperes, len(lot)]):
        groupe = lot[i + 1:j]
        bas = lot[i]["debut"] if i >= 0 else float("-inf")
        haut = lot[j]["debut"] if j < len(lot) else float("inf")
        t = [bas, *(w["debut"] for w in groupe), haut]
        if not groupe or all(x <= y for x, y in zip(t, t[1:])):
            continue
        n = len(groupe)
        t0 = lot[i]["fin"] if i >= 0 else haut - 0.32 * n
        t1 = haut if j < len(lot) else t0 + 0.32 * n
        if n > DEBIT_MAX * max(t1 - t0, 0.001):
            t0 = max(bas + 0.08, t1 - n / DEBIT_MAX)
            if i >= 0:
                lot[i]["fin"] = min(lot[i]["fin"], t0)
        for w in groupe:
            w.pop("entendu", None)
        _repartir(groupe, t0, t1)
    return lot


# ------------------------------------------------------------------------------------------------ texte seul
def caler_sans_horaires(lignes: list[dict], entendus: list[dict], duree: float) -> list[dict]:
    texte = _mots_des_lignes(lignes)
    a = [norm(w["mot"]) for w in texte]
    blocs = _blocs(a, entendus)
    out, couverts = [], set()
    for n, bloc in enumerate(blocs):
        lot = {i: dict(texte[i], debut=entendus[j]["debut"], fin=entendus[j]["fin"], entendu=True) for i, j in bloc}
        couverts |= set(range(bloc[0][1], bloc[-1][1] + 1))
        for (i, j), (i2, j2) in zip(bloc, bloc[1:]):
            trou = [dict(texte[x]) for x in range(i + 1, i2)]
            if trou:
                t0, t1 = lot[i]["fin"], lot[i2]["debut"]
                if len(trou) > DEBIT_MAX * max(t1 - t0, 0.001):
                    t0 = max(lot[i]["debut"] + 0.08, t1 - len(trou) / DEBIT_MAX)
                    lot[i]["fin"] = min(lot[i]["fin"], t0)
                if len(trou) > 1.5 * DEBIT_MAX * max(t1 - t0, 0.001):
                    continue                                   # toujours impossible : mots non placés, jamais écrasés
                _repartir(trou, t0, t1)
                lot.update({i + 1 + k: w for k, w in enumerate(trou)})
        # début et fin de la phrase commencée : placés seulement s'il reste de la place dans le son
        tete, queue = bloc[0], bloc[-1]
        avant = [dict(texte[x]) for x in range(tete[0] - texte[tete[0]]["rang"], tete[0])]
        libre = entendus[blocs[n - 1][-1][1]]["fin"] if n else 0.0
        t1 = entendus[tete[1]]["debut"]
        if avant and t1 - libre >= len(avant) / 5:
            _repartir(avant, max(libre, t1 - len(avant) / 3.5), t1)
            lot.update({tete[0] - len(avant) + k: w for k, w in enumerate(avant)})
        apres = [dict(texte[x]) for x in range(queue[0] + 1, queue[0] + texte[queue[0]]["nb"] - texte[queue[0]]["rang"])]
        t0 = entendus[queue[1]]["fin"]
        limite = entendus[blocs[n + 1][0][1]]["debut"] if n + 1 < len(blocs) else duree
        if apres and limite - t0 >= len(apres) / 5:
            _repartir(apres, t0, min(limite, t0 + len(apres) / 3.5))
            lot.update({queue[0] + 1 + k: w for k, w in enumerate(apres)})
        out += [lot[i] for i in sorted(lot)]
    return _finir(out, duree)


def _finir(mots: list[dict], duree: float) -> list[dict]:
    """Ordre du texte conservé, aucun retour en arrière, rien hors de la vidéo."""
    lot = sorted((w for w in mots if "debut" in w), key=lambda w: w["debut"])
    out = []
    for w in lot:
        if not -0.05 <= w["debut"] < duree - 0.15:
            continue
        out.append({"debut": round(max(0.0, w["debut"]), 3), "fin": round(min(max(w["fin"], w["debut"] + 0.04), duree), 3),
                    "mot": w["mot"], "phrase": bool(w.get("phrase")), "entendu": bool(w.get("entendu"))})
    for x, y in zip(out, out[1:]):
        x["fin"] = min(x["fin"], max(y["debut"], x["debut"] + 0.02))
    return out


def completer(cales: list[dict], entendus: list[dict], trou: float = 2.5) -> list[dict]:
    """Voix entendue que le texte ne contient pas (couplet absent, ad-lib) : mots de la reconnaissance, marqués comme tels.
    Leur affichage dépend ensuite de leur propre confiance ; un mot non compris n'est jamais inventé."""
    if not cales:
        return cales
    fins = [0.0] + [w["fin"] for w in cales]
    debuts = [w["debut"] for w in cales] + [1e9]
    ajouts = []
    for a, b in zip(fins, debuts):
        dans = [w for w in entendus if a + 0.1 <= w["debut"] and w["fin"] <= b - 0.05]
        if len(dans) >= 4 and dans[-1]["fin"] - dans[0]["debut"] >= trou:
            ajouts += [dict(w, reconnu=True, entendu=True) for w in dans]
    return sorted([*cales, *ajouts], key=lambda w: w["debut"])


def caler(lignes: list[dict], entendus: list[dict], duree: float, debut: float = 0.0, voix: list | None = None) -> tuple[list[dict], dict]:
    """(mots calés, méthode). Le meilleur des deux calages est gardé ; aucun mot n'est étalé dans un temps impossible."""
    essais = []
    entendus = recoller(entendus, {norm(m) for x in lignes for m in x["texte"].split()})
    if any(x.get("debut") is not None for x in lignes):
        e = decalage_lignes(lignes, entendus, debut)
        if e["sur"]:
            m = caler_sur_lignes(lignes, entendus, duree, debut, e["ecart"], voix)
            essais.append((m, {"methode": "horaires_lignes", "ecart": e["ecart"], "accord_lignes": e["accord"]}))
    if not essais:
        essais.append((caler_sans_horaires(lignes, entendus, duree), {"methode": "texte_entendu", "ecart": None}))
    m, methode = essais[0]
    methode["accord"] = round(accord(m, entendus), 3)
    return m, methode


def presence_voix(fichier, pas: float = 0.1) -> list[list[float]]:
    """Moments où la piste VOIX (Demucs) contient vraiment du chant : [[debut, fin], …]. [] si non mesurable."""
    try:
        import librosa
        import numpy as np
        y, sr = librosa.load(str(fichier), sr=16000, mono=True)
        e = librosa.feature.rms(y=y, frame_length=2048, hop_length=int(sr * pas))[0]
        haut = float(np.percentile(e, 95))
        if haut < 0.01:
            return []
        actif = e > max(0.006, 0.18 * haut)
    except Exception:  # noqa: BLE001 - mesure en plus : son absence est notée, jamais bloquante
        return []
    out: list[list[float]] = []
    for k, on in enumerate(actif):
        if on and out and k * pas - out[-1][1] <= 0.45:
            out[-1][1] = round((k + 1) * pas, 2)
        elif on:
            out.append([round(k * pas, 2), round((k + 1) * pas, 2)])
    return [x for x in out if x[1] - x[0] >= 0.4]


def accord(cales: list[dict], entendus: list[dict]) -> float:
    """Part des mots entendus retrouvés dans les paroles calées AU MÊME MOMENT (± 1 s) : un texte en trop, ou au mauvais
    endroit, ne peut plus obtenir 100 %."""
    lot = [(w["debut"], norm(w["mot"])) for w in entendus if norm(w["mot"])]
    if not lot:
        return 0.0
    c = [(w["debut"], norm(w["mot"])) for w in cales]
    return sum(1 for t, m in lot if any(abs(t - u) <= 1.0 and ressemble(m, x) for u, x in c)) / len(lot)


# ------------------------------------------------------------------------------------------------ contrôle avant montage
def debit_max(mots: list[dict], fenetre: float = 1.0) -> tuple[int, float]:
    """(plus grand nombre de mots commencés dans une fenêtre, instant)."""
    t = sorted(w["debut"] for w in mots)
    haut, ou, i = 0, 0.0, 0
    for j, x in enumerate(t):
        while x - t[i] >= fenetre:
            i += 1
        if j - i + 1 > haut:
            haut, ou = j - i + 1, t[i]
    return haut, ou


def defaut_livre(c: dict) -> str:
    """Vidéo DÉJÀ montée : ses mots affichés sont-ils impossibles à lire (dizaines de mots au même instant) ? Mesuré sur ses
    propres horaires, sans nouvelle écoute. "" = pas de défaut certain (un rap rapide n'est jamais visé)."""
    e = (c.get("controle_paroles") or {})
    if e.get("etat") == "defectueux":
        return "; ".join(a["detail"] for a in e.get("anomalies") or [] if a.get("gravite") == "grave")[:160] or "paroles mal synchronisées"
    mots = [{"debut": float(m[0])} for m in c.get("paroles_mots") or [] if isinstance(m, (list, tuple)) and len(m) > 1
            and isinstance(m[0], (int, float))]
    n, t = debit_max(mots)
    return f"{n} mots en 1 s à {t:.0f} s" if n > DEBIT_IMPOSSIBLE else ""


def _chant(entendus: list[dict], voix: list | None) -> list[tuple[float, float]]:
    """Moments chantés : mots entendus (groupés) et, si fournie, présence de voix mesurée sur la piste séparée."""
    iv = sorted([(w["debut"], w["fin"]) for w in entendus] + [tuple(x) for x in voix or []])
    out: list[list[float]] = []
    for a, b in iv:
        if out and a - out[-1][1] <= 1.0:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out if b - a >= 0.6]


def controler(mots: list[dict], duree: float, entendus: list[dict] | None = None, voix: list | None = None) -> dict:
    """Mesure les mots AFFICHÉS. {etat: ok | avertissement | defectueux, anomalies, mesures}.
    `entendus` : reconnaissance du passage ; `voix` : [[debut, fin], …] de voix. Sans l'un ni l'autre, les absences ne
    peuvent pas être jugées : c'est noté (`chant_inconnu`), jamais deviné."""
    entendus = entendus or []
    an: list[dict] = []

    def noter(genre, gravite, a, b, detail):
        an.append({"genre": genre, "gravite": gravite, "debut": round(a, 2), "fin": round(b, 2), "detail": detail})

    chant = _chant(entendus, voix)
    chante = sum(b - a for a, b in chant)
    if not mots:
        if chante >= 3 or not chant:
            noter("aucune_parole", "grave", 0, duree, "aucune parole affichée")
        return {"etat": "defectueux" if an else "ok", "anomalies": an, "mesures": {"mots": 0, "chante": round(chante, 1)}}
    for x, y in zip(mots, mots[1:]):
        if y["debut"] < x["debut"] - 0.001:
            noter("horaires_inverses", "grave", y["debut"], x["debut"], f"« {y['mot']} » avant « {x['mot']} »")
            break
    hors = [w for w in mots if w["debut"] < -0.01 or w["debut"] >= duree]
    if hors:
        noter("hors_video", "grave", hors[0]["debut"], hors[-1]["debut"], f"{len(hors)} mot(s) hors de la vidéo")
    # concentration : comparée au débit réellement entendu au même moment
    t = sorted(w["debut"] for w in mots)
    te = sorted(w["debut"] for w in entendus)
    pire = None
    for i, a in enumerate(t):
        n = sum(1 for x in t[i:i + 60] if x < a + 1.0)
        reel = sum(1 for x in te if a - 0.4 <= x < a + 1.4)
        if n > DEBIT_IMPOSSIBLE or n > max(DEBIT_MAX, 1.5 * reel + 1):
            if not pire or n > pire[0]:
                pire = (n, a, reel)
    serres, k = [], 0
    while k < len(t) - 1:
        m = k
        while m + 1 < len(t) and t[m + 1] - t[m] < 0.06:
            m += 1
        if m - k + 1 >= 5:
            serres.append((t[k], t[m], m - k + 1))
        k = m + 1
    if serres or pire:
        n, a, b = (sum(x[2] for x in serres), serres[0][0], serres[-1][1]) if serres else (pire[0], pire[1], pire[1] + 1)
        noter("concentration", "grave", a, b, f"{n} mots en {max(b - a, 0.1):.1f} s")
    # absence : chant sans aucun mot affiché
    trous, libre = [], 0.0
    for w in [*sorted(mots, key=lambda x: x["debut"]), {"debut": duree, "fin": duree}]:
        if w["debut"] - libre >= TROU_LEGER:
            dedans = sum(max(0.0, min(b, w["debut"]) - max(a, libre)) for a, b in chant)
            if dedans >= TROU_LEGER:
                trous.append((libre, w["debut"], dedans))
        libre = max(libre, min(w["fin"], w["debut"] + 1.5))
    for a, b, s in trous:
        ou = " au début" if a < 0.5 else " à la fin" if b > duree - 0.5 else ""
        noter("absence_chant", "grave" if s >= TROU_GRAVE else "legere", a, b, f"{s:.0f} s chantées sans paroles{ou}")
    # écoute trop pauvre pour juger la synchronisation : jamais présentée comme « satisfaisante »
    sourd = 0.0
    te0 = [-9.0, *te, duree + 9.0]
    for x, y in zip(te0, te0[1:]):
        if y - x > 3 and (entendus or voix):
            sourd += sum(max(0.0, min(b, y) - max(a, x)) for a, b in voix or [])
    if voix and sourd >= 0.35 * max(sum(b - a for a, b in voix), 0.1):
        noter("ecoute_incomplete", "legere", 0, duree, f"{sourd:.0f} s chantées non reconnues : synchronisation à écouter")
    # paroles affichées alors que personne ne chante encore (ou plus)
    muets = [w for w in mots if voix and not any(x - 0.6 <= w["debut"] <= y + 0.6 for x, y in voix)]
    if len(muets) >= 4:
        noter("sans_voix", "legere", muets[0]["debut"], muets[-1]["debut"], f"{len(muets)} mots affichés sans voix")
    # mauvais passage : par tranches de 8 s, les mots entendus sont absents ici mais affichés ailleurs dans la vidéo
    mal = []
    for k in range(int(duree // 8) + 1):
        a, b = 8.0 * k, 8.0 * (k + 1)
        ici = [w for w in entendus if a <= w["debut"] < b and len(norm(w["mot"])) > 3]
        pres = [norm(w["mot"]) for w in mots if a - 2 <= w["debut"] < b + 2]
        loin = [norm(w["mot"]) for w in mots if not a - 4 <= w["debut"] < b + 4]
        if len(ici) >= 6 and len(pres) >= 4:
            pr = sum(any(ressemble(norm(w["mot"]), x) for x in pres) for w in ici) / len(ici)
            lo = sum(any(ressemble(norm(w["mot"]), x) for x in loin) for w in ici) / len(ici)
            if pr < 0.2:
                mal.append((a, b, lo))
    for a, b, lo in mal:
        noter("mauvais_passage", "grave" if lo >= 0.5 or len(mal) >= 2 else "legere", a, min(b, duree),
              "paroles d'un autre moment du morceau" if lo >= 0.5 else "paroles différentes de ce qui est entendu")
    if not chant:
        noter("chant_inconnu", "legere", 0, duree, "passages chantés non mesurés")
    # temps d'affichage réel : un mot reste à l'écran jusqu'au suivant
    rapides = [x for x, y in zip(mots, mots[1:]) if y["debut"] - x["debut"] < 0.08]
    if len(rapides) > max(3, 0.12 * len(mots)) and not serres:
        noter("lisibilite", "legere", rapides[0]["debut"], rapides[-1]["debut"], f"{len(rapides)} mots affichés moins de 0,08 s")
    # répétition : une même phrase affichée plus de fois qu'elle n'est entendue
    seq = [norm(w["mot"]) for w in mots]
    ent = " ".join(norm(w["mot"]) for w in entendus)
    for i in range(len(seq) - 7):
        q = seq[i:i + 4]
        if q == seq[i + 4:i + 8] and len(set(q)) > 1 and ent and " ".join(q + q) not in ent:
            noter("repetition", "legere", mots[i]["debut"], mots[i + 7]["fin"], "phrase répétée, entendue une seule fois")
            break
    # dérive : l'écart entre affiché et entendu grandit au fil du passage
    ecarts = []
    for w in entendus:
        m = norm(w["mot"])
        pres = [x["debut"] - w["debut"] for x in mots if abs(x["debut"] - w["debut"]) <= 2.5 and norm(x["mot"]) == m]
        if len(m) > 2 and pres:
            ecarts.append((w["debut"], min(pres, key=abs)))
    if len(ecarts) >= 12:
        med = lambda l: sorted(x for _, x in l)[len(l) // 2]  # noqa: E731
        d0, d1 = med(ecarts[:len(ecarts) // 3]), med(ecarts[-(len(ecarts) // 3):])
        if abs(d1 - d0) > 0.45:
            noter("derive", "grave", 0, duree, f"décalage de {d0:+.1f} s au début, {d1:+.1f} s à la fin")
        elif abs(med(ecarts)) > 0.45:
            noter("decalage", "grave", 0, duree, f"toutes les paroles décalées de {med(ecarts):+.1f} s")
    haut, ou = debit_max(mots)
    premier = min(w["debut"] for w in mots)
    etat = "defectueux" if any(x["gravite"] == "grave" for x in an) else "avertissement" if an else "ok"
    return {"etat": etat, "anomalies": an, "mesures": {
        "mots": len(mots), "chante": round(chante, 1), "debit_max": haut, "debit_max_a": round(ou, 1),
        "premier_mot": round(premier, 2), "premier_chant": round(chant[0][0], 2) if chant else None,
        "accord": round(accord(mots, entendus), 2) if entendus else None}}
