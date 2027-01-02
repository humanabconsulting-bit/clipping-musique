"""Paroles lues sur une vidéo où elles sont déjà INCRUSTÉES (02/01) — par exemple la version « avec sous-titres »
d'une bibliothèque de clips. Sert de RÉFÉRENCE NON OFFICIELLE pour vérifier ou compléter l'écoute automatique :
ces sous-titres peuvent eux-mêmes être automatiques, ils ne sont donc jamais « vérifiés » ni « validés ».

Réglage `paroles_incrustees` de config/reglages.json, COUPÉ par défaut (réglage absent ou invalide = coupé) :
    {"actif": false, "images_par_seconde": 12, "echantillon_secondes": 0.5}

Étapes (OCR gratuit et local, rapidocr-onnxruntime ; aucune API payante, aucun envoi de la vidéo) :
  1. zones      : lecture d'une image toutes les 0,5 s → bandes horizontales de texte, classées
                  titre (texte fixe) / hashtags / credit / paroles (texte qui change) / sous_titres_secondaires ;
  2. lecture    : la bande des paroles est relue image par image, agrandie ou réduite (plusieurs échelles : les
                  espaces entre les mots ne survivent pas à toutes), puis seuillée par couleur et inversée si rien
                  n'est lu ; le mot ACTIF (d'une autre couleur) est repéré par sa couleur ;
  3. assemblage : images consécutives du même texte → un carton ; apparition progressive (le texte grandit) et
                  mot actif → instant de chaque mot ; disparition = fin du carton ; cartons identiques collés
                  dédoublonnés ; le vote entre les images corrige les lectures isolées ;
  4. mesures    : comparaison avec des mots entendus (taux, ordre, écart de temps), cohérence entre répétitions.
Rien n'est inventé : un mot n'existe que s'il a été lu ; un accent non lu n'est repris d'une référence que si les
lettres sont exactement les mêmes.

  python -m musique.paroles_incrustees <video> [--forcer] [--json sortie.json]
"""
from __future__ import annotations

import difflib
import json
import re
import statistics
import sys
import unicodedata
from pathlib import Path

DEFAUT = {
    "actif": False,               # coupé tant que le propriétaire ne l'a pas demandé
    "images_par_seconde": 12,     # lecture dense de la bande des paroles
    "echantillon_secondes": 0.5,  # pas de la recherche des zones
    "echelles": [1.0, 0.6],       # tailles de lecture de la bande (en plus de la lecture brute), puis on vote
    "trou_max_images": 2,         # images illisibles tolérées dans un carton (fondu)
}
STATUT = "reference_non_officielle"


def reglages(cfg: dict | None) -> dict:
    """Réglages fusionnés avec les valeurs par défaut. Tout ce qui n'est pas exactement `true` = coupé."""
    r = dict(DEFAUT)
    perso = (cfg or {}).get("paroles_incrustees")
    if isinstance(perso, dict):
        r.update({k: v for k, v in perso.items() if k in DEFAUT})
    r["actif"] = r.get("actif") is True
    return r


# ------------------------------------------------------------------------------------------------ texte
def sans_accent(t: str) -> str:
    n = unicodedata.normalize("NFKD", t or "")
    return "".join(c for c in n if not unicodedata.combining(c))


def compact(t: str) -> str:
    """Lettres et chiffres seulement, sans accent ni casse : deux lectures du même texte donnent la même clé."""
    return re.sub(r"[^a-z0-9]+", "", sans_accent(t).lower())


def jetons(t: str) -> list[str]:
    return [j for j in re.split(r"\s+", (t or "").strip()) if compact(j)]


def proche(a: str, b: str, seuil: float = 0.75) -> bool:
    a, b = compact(a), compact(b)
    if not a or not b:
        return False
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= seuil


def classer_texte(t: str) -> str:
    """hashtags | credit | texte — d'après le contenu seulement."""
    mots = jetons(t)
    if mots and sum(1 for m in mots if m.startswith("#")) * 2 >= len(mots):
        return "hashtags"
    if re.search(r"(^|\s)@[\w.]{2,}", t or "") or re.search(r"\b(prod|réal|real|dir)\.? ?(by|par)\b", (t or "").lower()):
        return "credit"
    return "texte"


# ------------------------------------------------------------------------------------------------ zones
def _bandes(echantillons: list[dict], hauteur: int) -> list[dict]:
    """Regroupe les lignes lues par position verticale. echantillons : [{t, lignes:[{texte, conf, x0,y0,x1,y1}]}]."""
    bandes: list[dict] = []
    for e in echantillons:
        for l in e["lignes"]:
            yc, h = (l["y0"] + l["y1"]) / 2, max(1, l["y1"] - l["y0"])
            for b in bandes:
                if abs(b["yc"] - yc) <= max(0.022 * hauteur, 0.6 * b["h"]):
                    b["vues"].append({"t": e["t"], **l})
                    n = len(b["vues"])
                    b["yc"] += (yc - b["yc"]) / n
                    b["h"] += (h - b["h"]) / n
                    break
            else:
                bandes.append({"yc": yc, "h": h, "vues": [{"t": e["t"], **l}]})
    return bandes


def detecter_zones(echantillons: list[dict], hauteur: int, reference: list[str] | None = None) -> list[dict]:
    """Bandes de texte classées. `reference` (mots entendus, facultatif) départage deux bandes qui changent :
    celle qui ressemble le plus à ce qui est chanté est la bande des paroles ; sans référence, la plus grosse
    écriture l'emporte (les sous-titres de traduction sont plus petits), puis la plus proche du milieu."""
    n = max(1, len(echantillons))
    ref = {compact(m) for m in (reference or []) if len(compact(m)) >= 3}
    zones = []
    for b in _bandes(echantillons, hauteur):
        instants = sorted({v["t"] for v in b["vues"]})
        if len(instants) < max(2, 0.08 * n):
            continue                                   # texte vu une ou deux fois : décor, logo de passage
        cles: dict[str, int] = {}
        for v in b["vues"]:
            k = compact(v["texte"])
            for c in cles:
                if proche(c, k, 0.8):
                    cles[c] += 1
                    break
            else:
                cles[k] = 1
        dominant = max(cles.values()) / len(b["vues"])
        presence = len(instants) / n
        nature = max((classer_texte(v["texte"]) for v in b["vues"]), key=lambda x: sum(
            1 for v in b["vues"] if classer_texte(v["texte"]) == x))
        fixe = dominant >= 0.7 and presence >= 0.5
        z = {"y0": int(min(v["y0"] for v in b["vues"])), "y1": int(max(v["y1"] for v in b["vues"])),
             "x0": int(min(v["x0"] for v in b["vues"])), "x1": int(max(v["x1"] for v in b["vues"])),
             "hauteur_lettres": round(b["h"], 1), "presence": round(presence, 2), "textes_differents": len(cles),
             "stabilite": round(dominant, 2), "exemples": [v["texte"] for v in b["vues"][:3]]}
        if nature != "texte":
            z["type"] = nature
        elif fixe:
            z["type"] = "titre"
        else:
            z["type"] = "candidat"
            vus = [compact(j) for v in b["vues"] for j in jetons(v["texte"])]
            z["accord_reference"] = round(sum(1 for j in vus if j in ref) / max(1, len(vus)), 2) if ref else None
        zones.append(z)
    cands = [z for z in zones if z["type"] == "candidat"]
    if cands:
        if ref and max(z["accord_reference"] for z in cands) > 0:
            choix = max(cands, key=lambda z: (z["accord_reference"], z["hauteur_lettres"]))
            raison = "ressemble le plus aux mots entendus"
        else:
            choix = max(cands, key=lambda z: (z["hauteur_lettres"], -abs((z["y0"] + z["y1"]) / 2 - hauteur / 2)))
            raison = "plus grosse écriture parmi les textes qui changent"
        for z in cands:
            z["type"] = "paroles" if z is choix else "sous_titres_secondaires"
        choix["raison"] = raison
    return sorted(zones, key=lambda z: z["y0"])


# ------------------------------------------------------------------------------------------------ lecture
def lecteur_rapidocr():
    """Lecteur par défaut : image BGR → [{texte, conf, x0, y0, x1, y1}]. Chargé seulement à l'usage."""
    from rapidocr_onnxruntime import RapidOCR
    moteur = RapidOCR()

    def lire(image):
        res, _ = moteur(image)
        out = []
        for boite, texte, conf in res or []:
            xs, ys = [p[0] for p in boite], [p[1] for p in boite]
            out.append({"texte": texte.strip(), "conf": float(conf), "x0": float(min(xs)), "y0": float(min(ys)),
                        "x1": float(max(xs)), "y1": float(max(ys))})
        return out
    return lire


def _variantes(bande, echelles):
    """La même bande lue de plusieurs façons, puis on vote : brute ; en « luminosité » (canal le plus fort : un mot
    en couleur devient blanc comme les autres, la lecture n'est plus coupée au changement de couleur) ; réduite
    (les espaces entre les mots ne survivent pas à toutes les tailles). En secours seulement si rien n'est lu :
    agrandie, seuillée par couleur (lettres claires ou très colorées → noir sur blanc) et inversée — utile pour
    une écriture fine ou colorée sur un fond chargé."""
    import cv2
    lum = cv2.cvtColor(bande.max(axis=2), cv2.COLOR_GRAY2BGR)
    yield "brut", bande, 1.0, False
    yield "luminosite", lum, 1.0, False
    for s in echelles:
        if s != 1.0:
            yield f"luminosite x{s}", cv2.resize(lum, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC), s, False
    grand = cv2.resize(bande, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    yield "x2", grand, 2.0, True
    hsv = cv2.cvtColor(grand, cv2.COLOR_BGR2HSV)
    masque = ((hsv[..., 2] > 170) & ((hsv[..., 1] < 70) | (hsv[..., 1] > 110))).astype("uint8") * 255
    yield "seuil", cv2.cvtColor(255 - masque, cv2.COLOR_GRAY2BGR), 2.0, True
    yield "inverse", 255 - grand, 2.0, True


def lettres_dans_l_image(bande, boite: dict) -> tuple[list[tuple[int, int]], float]:
    """Lettres à contour sombre vues dans la boîte du texte : [(x début, x fin)…] de gauche à droite, et la hauteur
    de la boîte. Chaque lettre est une tache claire isolée, cernée de sombre ; accents, apostrophes et points
    (trop petits) ne sont pas comptés."""
    import cv2
    import numpy as np
    h, w = bande.shape[:2]
    x0, x1 = max(0, int(boite["x0"]) - 6), min(w, int(boite["x1"]) + 6)
    y0, y1 = max(0, int(boite["y0"]) - 6), min(h, int(boite["y1"]) + 6)
    hl = boite["y1"] - boite["y0"]
    if x1 - x0 < 10 or hl < 8:
        return [], hl
    v = bande[y0:y1, x0:x1].max(axis=2)
    clair, sombre = (v > 150).astype("uint8"), (v < 70)
    n, etiquettes, stats, _ = cv2.connectedComponentsWithStats(clair, connectivity=4)
    taches = []
    for i in range(1, n):
        x, y, l, ht, _aire = stats[i]
        if ht < 0.45 * hl or ht > 1.15 * hl or l > 1.3 * hl:
            continue                                    # accent, apostrophe, point… ou morceau du décor
        if x == 0 or y == 0 or x + l >= v.shape[1] or y + ht >= v.shape[0]:
            continue
        m = (etiquettes[y - 1:y + ht + 1, x - 1:x + l + 1] == i).astype("uint8")
        anneau = cv2.dilate(m, np.ones((5, 5), np.uint8)) - m
        if sombre[y - 1:y + ht + 1, x - 1:x + l + 1][anneau > 0].mean() < 0.6:
            continue                                    # pas de contour sombre : ce n'est pas une lettre
        taches.append((int(x), int(x + l)))
    taches.sort()
    lettres: list[tuple[int, int]] = []
    for a, b in taches:
        if lettres and min(b, lettres[-1][1]) - a >= 0.5 * min(b - a, lettres[-1][1] - lettres[-1][0]):
            lettres[-1] = (lettres[-1][0], max(lettres[-1][1], b))      # deux morceaux de la même lettre
        else:
            lettres.append((a, b))
    return lettres, hl


def decoupe_par_lettres(bande, boite: dict, texte: str, lettres=None, hl: float | None = None) -> list[str] | None:
    """Recoupe un texte lu SANS espaces fiables (« DESMOTSCOLLES ») d'après l'image : un écart entre deux lettres
    nettement plus grand que les autres est un espace entre deux mots. N'est appliqué que si le nombre de lettres
    trouvées dans l'image est EXACTEMENT celui du texte lu (sinon None : on garde la lecture telle quelle, rien
    n'est deviné). Une apostrophe ne sépare pas deux mots."""
    import numpy as np
    if lettres is None:
        lettres, hl = lettres_dans_l_image(bande, boite)
    signes = [c for c in texte if not c.isspace()]
    pleins = [c for c in signes if c.isalnum()]
    if len(lettres) < 2 or len(lettres) != len(pleins):
        return None
    ecarts = [max(0, lettres[i + 1][0] - lettres[i][1]) for i in range(len(lettres) - 1)]
    seuil = max(1.6 * float(np.median(ecarts)), 0.11 * hl)
    mots, courant, k = [], "", 0                         # k : lettres pleines déjà posées
    for i, c in enumerate(signes):
        courant += c
        if not c.isalnum():
            continue
        k += 1
        suivant = signes[i + 1] if i + 1 < len(signes) else ""
        if k < len(lettres) and ecarts[k - 1] > seuil and suivant.isalnum():
            mots.append(courant)
            courant = ""
    if courant:
        mots.append(courant)
    return mots


def mot_actif(bande, ligne: dict, mots: list[str]) -> int | None:
    """Indice du mot d'une AUTRE couleur que les autres (mot actif), ou None. On cherche, dans la boîte du texte,
    les colonnes où les lettres sont très colorées, puis le mot qui couvre ces colonnes (lettres supposées de
    largeur voisine). Un seul mot, ou tous les mots de la même couleur : None (rien à distinguer)."""
    import cv2
    import numpy as np
    if len(mots) < 2:
        return None
    h, w = bande.shape[:2]
    x0, x1 = max(0, int(ligne["x0"])), min(w, int(ligne["x1"]))
    y0, y1 = max(0, int(ligne["y0"])), min(h, int(ligne["y1"]))
    if x1 - x0 < 8 or y1 - y0 < 4:
        return None
    hsv = cv2.cvtColor(bande[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    vif = (hsv[..., 1] > 150) & (hsv[..., 2] > 120)
    clair = (hsv[..., 1] < 60) & (hsv[..., 2] > 190)
    if vif.mean() < 0.03:
        return None
    teinte = int(np.bincount(hsv[..., 0][vif], minlength=180).argmax())
    ecart = np.abs(hsv[..., 0].astype(int) - teinte)
    vif &= np.minimum(ecart, 180 - ecart) <= 12        # une seule couleur : celle du mot actif
    col_vif, col_clair = vif.sum(axis=0), clair.sum(axis=0)
    total = sum(len(m) for m in mots) + (len(mots) - 1)
    notes, pos = [], 0
    for m in mots:
        a, b = int(pos / total * (x1 - x0)), max(int((pos + len(m)) / total * (x1 - x0)), int(pos / total * (x1 - x0)) + 1)
        v, c = col_vif[a:b].sum(), col_clair[a:b].sum()
        notes.append(v / max(1, v + c) if v > 0.08 * (b - a) * (y1 - y0) else 0.0)
        pos += len(m) + 1
    meilleur = max(range(len(mots)), key=lambda i: notes[i])
    autres = [n for i, n in enumerate(notes) if i != meilleur]
    if notes[meilleur] < 0.5 or max(autres) > 0.6 * notes[meilleur]:
        return None
    return meilleur


def _en_ordre(lignes: list[dict]) -> list[dict]:
    """Boîtes dans l'ordre de lecture : de haut en bas par lignes (boîtes qui se recouvrent en hauteur = même
    ligne), puis de gauche à droite. Un mot en couleur est souvent détecté à part : il reste à sa place."""
    rangs: list[list[dict]] = []
    for l in sorted(lignes, key=lambda l: (l["y0"] + l["y1"]) / 2):
        yc = (l["y0"] + l["y1"]) / 2
        if rangs and rangs[-1][0]["y0"] <= yc <= rangs[-1][0]["y1"]:
            rangs[-1].append(l)
        else:
            rangs.append([l])
    return [l for r in rangs for l in sorted(r, key=lambda l: l["x0"])]


def _joindre(lignes: list[dict]) -> str:
    """Texte des boîtes mises bout à bout. Un mot en couleur coupe souvent la détection au milieu d'un mot, et les
    deux boîtes se chevauchent : la lettre lue deux fois (fin de l'une = début de l'autre) n'est gardée qu'une fois
    et les deux morceaux sont recollés sans espace."""
    texte, avant = "", None
    for l in lignes:
        t = l["texte"].strip()
        if avant is not None:
            h = max(1.0, avant["y1"] - avant["y0"])
            meme_rang = avant["y0"] <= (l["y0"] + l["y1"]) / 2 <= avant["y1"]
            if meme_rang and l["x0"] < avant["x1"] - 0.1 * h:            # chevauchement net
                k = next((k for k in (3, 2, 1) if len(t) > k and texte[-k:].upper() == t[:k].upper() and t[:k].isalnum()), 0)
                texte += t[k:] if k else " " + t
                avant = l
                continue
            texte += " "
        texte += t
        avant = l
    return texte


def _casse(texte: str) -> str:
    """Écriture en capitales lue avec quelques minuscules (« PLuiE ») : tout repasse en capitales."""
    lettres = [c for c in texte if c.isalpha()]
    return texte.upper() if lettres and sum(c.isupper() for c in lettres) >= 0.6 * len(lettres) else texte


def lire_bande(bande, lecteur, echelles=(1.0, 0.6)) -> dict | None:
    """Une image de la bande → {texte, mots, conf, actif, variante, decoupe} ou None si rien de lisible.
    Vote entre les variantes sur les LETTRES lues ; les mots sont ensuite recoupés d'après l'image quand le compte
    des lettres tombe juste, sinon on garde la lecture qui sépare le mieux les mots."""
    lectures = []
    for nom, image, echelle, secours in _variantes(bande, echelles):
        if secours and lectures:
            break                                       # les variantes de secours ne servent que si rien n'est lu
        lignes = _en_ordre([l for l in lecteur(image) if compact(l["texte"])])
        if not lignes:
            continue
        texte = _casse(_joindre(lignes))
        boite = {"x0": min(l["x0"] for l in lignes) / echelle, "x1": max(l["x1"] for l in lignes) / echelle,
                 "y0": min(l["y0"] for l in lignes) / echelle, "y1": max(l["y1"] for l in lignes) / echelle}
        lectures.append({"texte": texte, "mots": jetons(texte), "variante": nom, "boite": boite, "rangs": len(lignes),
                         "conf": sum(l["conf"] * len(l["texte"]) for l in lignes) / sum(len(l["texte"]) for l in lignes)})
    if not lectures:
        return None
    groupes: dict[str, list[dict]] = {}
    for l in lectures:
        groupes.setdefault(compact(l["texte"]), []).append(l)
    cle = max(groupes, key=lambda k: (len(groupes[k]), sum(x["conf"] for x in groupes[k])))
    choix = max(groupes[cle], key=lambda l: (len(l["mots"]), l["conf"]))
    choix = dict(choix, accord=round(len(groupes[cle]) / len(lectures), 2), decoupe="lecture")
    lettres, hl = lettres_dans_l_image(bande, choix["boite"])
    choix["lettres_image"] = len(lettres)               # pour repérer une lettre affichée mais pas lue
    large, _ = lettres_dans_l_image(bande, dict(choix["boite"], x0=0, x1=bande.shape[1]))
    choix["lettres_hors_boite"] = max(0, len(large) - len(lettres)) if lettres else 0
    mots = decoupe_par_lettres(bande, choix["boite"], choix["texte"], lettres, hl)
    if mots:
        choix.update(mots=mots, texte=" ".join(mots), decoupe="lettres")
    choix["actif"] = mot_actif(bande, choix["boite"], choix["mots"])
    return choix


def images(video: str | Path, pas: float):
    """(instant, image BGR) tous les `pas` secondes, puis la durée de la vidéo."""
    import cv2
    cap = cv2.VideoCapture(str(video))
    ips = cap.get(cv2.CAP_PROP_FPS) or 25.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    saut = max(1, round(ips * pas))
    i = 0
    try:
        while True:
            ok = cap.grab()
            if not ok:
                break
            if i % saut == 0:
                ok, im = cap.retrieve()
                if ok:
                    yield i / ips, im
            i += 1
    finally:
        cap.release()
    yield (n or i) / ips, None


# ------------------------------------------------------------------------------------------------ assemblage
def _meme_carton(a: dict, b: dict) -> bool:
    """Deux lectures du même carton : même texte (à une lettre près) ou texte qui GRANDIT (apparition progressive)."""
    ka, kb = compact(a["texte"]), compact(b["texte"])
    if proche(ka, kb, 0.75):
        return True
    court, long_ = sorted((ka, kb), key=len)
    return len(court) >= 2 and long_.startswith(court)


def _cle_dominante(lus: list[dict]) -> str:
    """Les lettres du carton : la lecture la plus fréquente ; si le texte GRANDIT (apparition progressive), la plus
    longue lecture qui la prolonge et qui a été lue au moins deux fois."""
    compte: dict[str, int] = {}
    for l in lus:
        k = compact(l["texte"])
        compte[k] = compte.get(k, 0) + 1
    k0 = max(compte, key=lambda k: (compte[k], len(k)))
    suites = [k for k in compte if k != k0 and k.startswith(k0) and compte[k] >= 2]
    return max(suites, key=len) if suites else k0


def _grouper(lectures: list[dict], trou_max: int) -> list[list[dict]]:
    groupes, courant, trou = [], None, 0
    for i, l in enumerate(lectures):
        if l is None or not l.get("mots"):
            trou += 1
            if courant and trou > trou_max:
                groupes.append(courant)
                courant = None
            continue
        l = dict(l, i=i)
        if courant and (_meme_carton(courant[-1], l) or proche(_cle_dominante(courant), l["texte"], 0.75)):
            courant.append(l)
        else:
            if courant:
                groupes.append(courant)
            courant = [l]
        trou = 0
    if courant:
        groupes.append(courant)
    # lectures fugitives (1 ou 2 images) collées à un carton : ce sont les images du fondu d'entrée ou de sortie,
    # lues de travers. Elles allongent le carton voisin (son instant d'apparition) sans lui donner de texte.
    propres: list[list[dict]] = []
    for n, g in enumerate(groupes):
        if len(g) > 2:
            propres.append(g)
            continue
        suivant = groupes[n + 1] if n + 1 < len(groupes) else None
        douteux = statistics.mean(l["conf"] for l in g) < 0.8
        def ressemble(autre):
            return difflib.SequenceMatcher(None, compact(g[-1]["texte"]), _cle_dominante(autre)).ratio() >= 0.4
        if suivant and len(suivant) > 2 and suivant[0]["i"] - g[-1]["i"] <= trou_max + 1 and (douteux or ressemble(suivant)):
            suivant[:0] = [dict(l, fondu=True) for l in g]
        elif propres and g[0]["i"] - propres[-1][-1]["i"] <= trou_max + 1 and (douteux or ressemble(propres[-1])):
            propres[-1].extend(dict(l, fondu=True) for l in g)
        else:
            propres.append(g)
    return propres


def assembler(lectures: list[dict], pas: float, trou_max: int = 2) -> list[dict]:
    """lectures : [{t, texte, mots, conf, actif}] (None = image sans texte lu) dans l'ordre du temps →
    cartons [{debut, fin, texte, mots:[{mot, debut, fin, confiance, note, appui}], images, coloration, minutage}].
    `minutage` : « mot » si l'instant de chaque mot est lu dans l'image (mot qui change de couleur, texte qui
    grandit), sinon « carton » (tous les mots apparaissent ensemble : seul l'instant du carton est connu)."""
    out = []
    for lus in _grouper(lectures, trou_max):
        nets = [l for l in lus if not l.get("fondu")]
        cle = _cle_dominante(nets)
        finales = [l for l in nets if compact(l["texte"]) == cle]
        # découpe en mots : celle lue dans l'image (lettres comptées) si elle existe, puis la plus fréquente
        votes: dict[str, list[dict]] = {}
        for l in finales:
            votes.setdefault(" ".join(l["mots"]), []).append(l)
        texte = max(votes, key=lambda k: (sum(1 for l in votes[k] if l.get("decoupe") == "lettres"), len(votes[k]), len(k.split())))
        modele = votes[texte][0]["mots"]
        debut, fin = lus[0]["t"], lus[-1]["t"] + pas
        mots = []
        for m in modele:
            k = compact(m)
            presents = [l for l in nets if any(proche(k, compact(x), 0.8) for x in l["mots"]) or k in compact(l["texte"])]
            vus = [l for l in nets if any(proche(k, compact(x), 0.8) for x in l["mots"])]
            actifs = [l["t"] for l in nets if l.get("actif") is not None and l["actif"] < len(l["mots"])
                      and proche(k, compact(l["mots"][l["actif"]]), 0.8)]
            mots.append({"mot": m, "vu": vus[0]["t"] if vus else debut, "actif": min(actifs) if actifs else None,
                         "appui": round(len(presents) / len(nets), 2),
                         "note": round(statistics.mean(l["conf"] for l in presents), 3) if presents else 0.0})
        instants = [m["actif"] for m in mots if m["actif"] is not None]
        coloration = len(mots) > 1 and len(instants) >= max(2, (len(mots) + 1) // 2) and len(set(instants)) >= 2 \
            and instants == sorted(instants)
        grandit = len({m["vu"] for m in mots}) > 1 and [m["vu"] for m in mots] == sorted(m["vu"] for m in mots) \
            and compact(nets[0]["texte"]) != cle and cle.startswith(compact(nets[0]["texte"]))
        for m in mots:
            m["debut"] = m["actif"] if coloration and m["actif"] is not None else m["vu"] if grandit else debut
        if mots:
            mots[0]["debut"] = debut if not coloration else min(mots[0]["debut"], debut) if mots[0]["actif"] is None else mots[0]["debut"]
        for i in range(1, len(mots)):                    # jamais un mot avant le précédent
            mots[i]["debut"] = max(mots[i]["debut"], mots[i - 1]["debut"])
        for i, m in enumerate(mots):
            m["fin"] = mots[i + 1]["debut"] if i + 1 < len(mots) and mots[i + 1]["debut"] > m["debut"] else fin
            m["confiance"] = "elevee" if m["note"] >= 0.8 and m["appui"] >= 0.6 else \
                "moyenne" if m["note"] >= 0.6 and m["appui"] >= 0.4 else "faible"
            m["debut"], m["fin"] = round(m["debut"], 3), round(m["fin"], 3)
            del m["vu"], m["actif"]
        # lettres visibles dans l'image mais absentes de la lecture (début de mot mangé par le fondu, apostrophe
        # collée…) : le carton est signalé et ses mots ne sont plus de confiance « élevée »
        comptes = [max(l["lettres_image"] - sum(ch.isalnum() for ch in l["texte"]), l.get("lettres_hors_boite") or 0)
                   for l in finales if l.get("lettres_image")]
        alerte, autres = None, {}
        for l in nets:                                   # autres lectures du même carton, pour la relecture humaine
            if compact(l["texte"]) != cle:
                autres[l["texte"]] = autres.get(l["texte"], 0) + 1
        if comptes and sum(1 for d in comptes if d > 0) > len(comptes) / 2:
            alerte = "lettres visibles non lues"
            for m in mots:
                m["confiance"] = "moyenne" if m["confiance"] == "elevee" else m["confiance"]
        out.append({"debut": round(debut, 3), "fin": round(fin, 3), "texte": " ".join(modele), "mots": mots,
                    "images": len(lus), "coloration": coloration, **({"alerte": alerte} if alerte else {}),
                    "variantes": [{"texte": t, "images": n} for t, n in sorted(autres.items(), key=lambda x: -x[1])[:3]],
                    "minutage": "mot" if coloration or grandit else "carton",
                    "decoupe": "lettres" if any(l.get("decoupe") == "lettres" for l in votes[texte]) else "lecture"})
    lettres = [ch for c in out for ch in c["texte"] if ch.isalpha()]
    if lettres and sum(ch.isupper() for ch in lettres) >= 0.8 * len(lettres):     # écriture en capitales partout
        for c in out:
            for m in c["mots"]:
                m["mot"] = m["mot"].upper()
            c["texte"] = c["texte"].upper()
    return dedoublonner(out, pas)


def dedoublonner(cartons: list[dict], pas: float) -> list[dict]:
    """Deux cartons identiques qui se suivent sans vrai silence (lecture coupée par un fondu) n'en font qu'un.
    Une phrase réellement répétée plus tard (refrain) reste comptée deux fois."""
    out: list[dict] = []
    for c in cartons:
        p = out[-1] if out else None
        if p and compact(p["texte"]) == compact(c["texte"]) and c["debut"] - p["fin"] <= max(0.35, 3 * pas):
            p["fin"] = c["fin"]
            p["images"] += c["images"]
            p["mots"][-1]["fin"] = c["fin"]
            p["fusions"] = p.get("fusions", 0) + 1
        else:
            out.append(c)
    return out


# ------------------------------------------------------------------------------------------------ mesures
def comparer(mots: list[dict], reference: list[dict], tolerance: float = 0.6) -> dict:
    """Mots lus ({mot, debut}) contre des mots de référence ({mot, debut}) sur la MÊME échelle de temps :
    taux de mots lus retrouvés dans la référence (et l'inverse), respect de l'ordre, écart de temps."""
    a = [compact(m["mot"]) for m in mots]
    b = [compact(m["mot"]) for m in reference]
    paires = []
    for bloc in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        paires += [(bloc.a + k, bloc.b + k) for k in range(bloc.size)]
    ecarts = [mots[i]["debut"] - reference[j]["debut"] for i, j in paires]
    communs = sum(min(a.count(x), b.count(x)) for x in set(a))
    return {
        "mots_lus": len(a), "mots_reference": len(b), "communs_dans_l_ordre": len(paires), "communs_sans_ordre": communs,
        "taux_lus_retrouves": round(len(paires) / len(a), 3) if a else None,
        "taux_reference_retrouvee": round(len(paires) / len(b), 3) if b else None,
        "ordre": round(len(paires) / communs, 3) if communs else None,
        "ecart_median": round(statistics.median(ecarts), 3) if ecarts else None,
        "ecart_absolu_median": round(statistics.median(abs(e) for e in ecarts), 3) if ecarts else None,
        "ecart_absolu_max": round(max(abs(e) for e in ecarts), 3) if ecarts else None,
        "dans_la_tolerance": round(sum(1 for e in ecarts if abs(e) <= tolerance) / len(ecarts), 3) if ecarts else None,
        "non_retrouves": [mots[i]["mot"] for i in range(len(a)) if i not in {p[0] for p in paires}],
    }


def repetitions(cartons: list[dict]) -> dict:
    """Cohérence entre répétitions : les cartons au même texte (aux accents près) lus plusieurs fois."""
    groupes: dict[str, list[dict]] = {}
    for c in cartons:
        groupes.setdefault(compact(c["texte"]), []).append(c)
    rep = {k: v for k, v in groupes.items() if len(v) > 1}
    return {"cartons": len(cartons), "textes_repetes": len(rep),
            "occurrences": [{"texte": v[0]["texte"], "instants": [c["debut"] for c in v],
                             "ecritures": sorted({c["texte"] for c in v})} for v in rep.values()]}


def reprendre_accents(mots: list[dict], reference: list[str]) -> int:
    """L'OCR lit mal les accents des capitales. Un accent n'est repris d'une référence que si les lettres sont
    exactement les mêmes sans accent ET qu'une seule écriture existe dans la référence. Retourne le nombre repris."""
    formes: dict[str, set[str]] = {}
    for r in reference:
        formes.setdefault(compact(r), set()).add(r.lower().strip(".,;:!?…"))
    n = 0
    for m in mots:
        f = formes.get(compact(m["mot"])) or set()
        if len(f) == 1:
            bon = next(iter(f))
            if bon != m["mot"].lower() and sans_accent(bon) == sans_accent(m["mot"].lower()):
                m["mot_lu"], m["mot"] = m["mot"], bon.upper() if m["mot"].isupper() else bon
                n += 1
    return n


def vers_banque(cartons: list[dict], debut_dans_le_morceau: float, source: str) -> dict:
    """Entrée au format de la banque de paroles (musique/paroles_verifiees.py). Statut « auto » : JAMAIS « valide »,
    aucune zone validée ; la provenance dit que c'est une référence non officielle. Quand seul l'instant du carton
    est connu, ses mots sont répartis sur sa durée au prorata des lettres et marqués `minutage: "reparti"`."""
    mots = []
    for c in cartons:
        reparti = c.get("minutage") == "carton" and len(c["mots"]) > 1
        total, pose = sum(len(compact(m["mot"])) or 1 for m in c["mots"]), 0
        for i, m in enumerate(c["mots"]):
            t, f = m["debut"], m["fin"]
            if reparti:
                n = len(compact(m["mot"])) or 1
                t = c["debut"] + (c["fin"] - c["debut"]) * pose / total
                f = c["debut"] + (c["fin"] - c["debut"]) * (pose + n) / total
                pose += n
            x = {"t": round(debut_dans_le_morceau + t, 3), "f": round(debut_dans_le_morceau + f, 3),
                 "mot": m["mot"], "statut": "auto", "source": source, "confiance": m["confiance"]}
            if i == 0:
                x["phrase"] = True
            if reparti:
                x["minutage"] = "reparti"
            if m.get("mot_lu"):
                x["mot_lu"] = m["mot_lu"]
            mots.append(x)
    return {"mots": mots, "zones_valides": [], "historique": [], "reference": STATUT}


# ------------------------------------------------------------------------------------------------ parcours complet
def extraire(video: str | Path, cfg: dict | None = None, lecteur=None, reference: list[str] | None = None,
             forcer: bool = False, garder_lectures: bool = False) -> dict:
    """Parcours complet sur une vidéo. Coupé par défaut : sans `paroles_incrustees.actif: true` (ni `forcer`,
    réservé aux essais à la main), rien n'est lu et le résultat le dit."""
    r = reglages(cfg)
    if not (r["actif"] or forcer):
        return {"actif": False, "statut": "coupe", "motif": "réglage paroles_incrustees.actif absent ou faux"}
    lecteur = lecteur or lecteur_rapidocr()
    pas_zone = float(r["echantillon_secondes"])
    echantillons, hauteur, largeur, duree = [], 0, 0, 0.0
    for t, im in images(video, pas_zone):
        if im is None:
            duree = t
            break
        hauteur, largeur = im.shape[:2]
        echantillons.append({"t": round(t, 3), "lignes": lecteur(im)})
    zones = detecter_zones(echantillons, hauteur, reference)
    res = {"actif": True, "statut": STATUT, "duree": round(duree, 3), "image": [largeur, hauteur], "zones": zones,
           "titre": [], "hashtags": [], "credits": [], "secondaires": [], "cartons": []}
    for z in zones:
        textes = []
        for e in echantillons:
            for l in e["lignes"]:
                if z["y0"] - 2 <= (l["y0"] + l["y1"]) / 2 <= z["y1"] + 2 and not any(proche(l["texte"], x, 0.8) for x in textes):
                    textes.append(l["texte"])
        cible = {"titre": "titre", "hashtags": "hashtags", "credit": "credits", "sous_titres_secondaires": "secondaires"}.get(z["type"])
        if cible:
            res[cible] += textes
    zone = next((z for z in zones if z["type"] == "paroles"), None)
    if not zone:
        res["statut"] = "aucune_parole_incrustee"
        return res
    pas = 1.0 / float(r["images_par_seconde"])
    marge = int(0.7 * max(zone["hauteur_lettres"], 12))
    y0, y1 = max(0, zone["y0"] - marge), min(hauteur, zone["y1"] + marge)
    lectures = []
    for t, im in images(video, pas):
        if im is None:
            break
        l = lire_bande(im[y0:y1], lecteur, tuple(r["echelles"]))
        lectures.append(dict(l, t=round(t, 3)) if l else None)
    res["images_lues"] = len(lectures)
    if garder_lectures:
        res["pas"], res["lectures"] = pas, lectures
    res["images_avec_texte"] = sum(1 for l in lectures if l)
    res["cartons"] = assembler(lectures, pas, int(r["trou_max_images"]))
    res["repetitions"] = repetitions(res["cartons"])
    return res


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(description="Paroles incrustées dans une vidéo (référence non officielle).")
    p.add_argument("video")
    p.add_argument("--forcer", action="store_true", help="essai à la main, même si le réglage est coupé")
    p.add_argument("--json", help="fichier de sortie (hors dépôt)")
    a = p.parse_args(argv)
    from .commun import DATA, lire
    cfg = lire(DATA.parent / "config" / "reglages.json", {}) or {}
    res = extraire(a.video, cfg, forcer=a.forcer)
    if a.json:
        Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=1))
    if not res.get("actif"):
        print("Paroles incrustées : coupé (" + res["motif"] + ")")
        return 0
    mots = sum(len(c["mots"]) for c in res["cartons"])
    print(f"Paroles incrustées : {len(res['cartons'])} carton(s), {mots} mot(s), zones "
          + ", ".join(f"{z['type']}@{z['y0']}-{z['y1']}" for z in res["zones"]) + f" — {res['statut']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
