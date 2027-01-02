"""Recadrage vertical INTELLIGENT (01/01/2027) : quand une source horizontale est recadrée en 9:16, la fenêtre se place sur
le sujet principal au lieu de rester au centre (cas vu : artiste à gauche de l'image, visage perdu dans l'export).

Réglage `cadrage_intelligent` de config/reglages.json — COUPÉ par défaut : tant que `actif` n'est pas `true`, le montage est
exactement celui d'avant (recadrage centré, ou centré sur `centre_visage` pour une ouverture).

Principe, par plan rendu (montage_beat.rendre_segment) :
  1. MESURE : visages détectés `ips` fois par seconde (cadrage._Detecteur), changements de plan repérés (PySceneDetect, sinon
     différence d'images) ; une détection isolée (moins de `suivi_min` mesures de suite) n'est pas suivie ;
  2. SUJET : le visage suivi (continuité d'une mesure à l'autre, sinon le plus grand) ; aucun visage dans le plan → le
     centre connu du plan (`centre_visage`), sinon le centre de l'image — comme avant ;
  3. MOUVEMENT sans tremblement : médiane + moyenne glissante (`lissage_s`), ZONE MORTE (`zone_morte`, part de la largeur
     source : en dessous, la fenêtre ne bouge pas), VITESSE MAXIMALE (`vitesse_max`, part de la largeur par seconde),
     position interpolée à chaque image (jamais de marche d'escalier). Le visage mesuré reste dans la fenêtre : cette
     contrainte passe avant la vitesse maximale. À chaque CHANGEMENT DE PLAN la fenêtre repart de zéro (saut net) ;
  4. ÉCRITURES CONNUES (musique/ecritures.py) : un texte incrusté en haut ou en bas est sorti du cadre en réduisant la
     hauteur utile, SEULEMENT si le visage (avec sa marge) reste entièrement dans le cadre, si l'agrandissement reste
     ≤ `zoom_max` et si la hauteur de source encore visible reste ≥ `hauteur_min_px`. Sinon le plan garde le cadre entier
     et il est SIGNALÉ « à écarter » (`a_ecarter`, avec le motif) : jamais un visage coupé pour enlever un texte, jamais de
     masque ni de flou. Un texte connu au milieu de l'image ne peut pas être retiré : plan signalé ;
  5. jamais d'agrandissement au-delà de `zoom_max` ; la taille de la fenêtre ne change qu'aux changements de plan.

Contrôle sur le fichier vertical final : `controler_export` (part des images où un visage est retrouvé entier dans le cadre).

Limites connues : le visage est DÉTECTÉ, pas reconnu (avec plusieurs personnes, c'est la continuité puis la taille qui
décident) ; un sujet sans visage détectable (de dos, très loin) n'est pas suivi ; les écritures ne sont prises en compte que
si leur analyse est connue ; une zone de texte n'a pas d'horaire propre dans l'analyse (celui de son intervalle est utilisé).
"""
from __future__ import annotations

import bisect
from pathlib import Path

DEFAUT = {
    "actif": False,               # coupé : recadrage centré, comme avant
    "ips": 6,                     # mesures du visage par seconde
    "suivi_min": 3,               # mesures de suite pour qu'un visage soit suivi (détection isolée ignorée)
    "lissage_s": 1.0,             # moyenne glissante (s)
    "zone_morte": 0.04,           # part de la largeur de la source : la fenêtre ne bouge pas pour moins
    "vitesse_max": 0.2,           # part de la largeur de la source par seconde
    "marge_visage": 0.25,         # part de la taille du visage gardée autour de lui dans le cadre
    "zoom_max": 1.15,             # agrandissement maximal par rapport au cadre de pleine hauteur
    "hauteur_min_px": 900,        # hauteur de SOURCE encore visible après resserrage (définition du cadre)
    "ecritures": True,            # sortir du cadre les écritures connues en haut / en bas (jamais masquer)
    "ecritures_base": "connues",  # vidéo de base sans analyse connue : "connues" (rien de plus) ou "analyser" (l'analyser au montage)
    "marge_texte": 0.02,          # part de la hauteur gardée entre le bord du cadre et le texte
    "ouverture_libre": True,      # mode base : le 1er plan peut venir d'un autre moment du clip (voir run._ouverture_libre)
    "visage_strict": True,        # ouverture : vérification fine des visages candidats (musique/visage_verifie.py)
    "textes_bas_autorises": [],   # noms de fichiers SOURCE dont le texte incrusté du bas est autorisé par le propriétaire (vide = aucun)
    "zone_basse": 0.75,           # un texte qui commence sous cette part de la hauteur est « en bas » (autorisation ci-dessus)
    "part_visage_min": 0.9,       # contrôle d'export : avertissement si moins de visages conservés que prévu
}
BANDE_BAS, BANDE_HAUT = 0.72, 0.28        # un texte qui commence sous 72 % (ou finit au-dessus de 28 %) peut sortir du cadre
SEUIL_COUPE = 26.0                        # différence moyenne d'images (0–255) qui marque un changement de plan (secours)


def reglage(cfg: dict | None) -> dict:
    """Réglage complet. Manquant ou invalide = coupé."""
    r = dict(DEFAUT)
    perso = (cfg or {}).get("cadrage_intelligent")
    if isinstance(perso, dict):
        r.update({k: v for k, v in perso.items() if k in DEFAUT})
    r["actif"] = r.get("actif") is True
    for k in ("ouverture_libre", "visage_strict", "ecritures"):
        r[k] = r["actif"] and r.get(k) is True
    return r


# ------------------------------------------------------------------ mesure
def coupes_simples(diffs: list[tuple[float, float]]) -> list[float]:
    """Changements de plan d'après la différence entre images qui se suivent : [(instant, différence)] → instants."""
    out, recents = [], []
    for t, d in diffs:
        calme = sorted(recents)[len(recents) // 2] if recents else 0.0
        if d >= SEUIL_COUPE and d >= 4 * calme + 6 and (not out or t - out[-1] >= 0.2):
            out.append(round(t, 3))
        recents = (recents + [d])[-12:]
    return out


def mesurer(video: Path, debut: float, duree: float, regl: dict | None = None, detecteur=None, coupes: list[float] | None = None) -> dict:
    """{largeur, hauteur, duree, ips_source, temps: [...], visages: [(cx, cy, l, h) | None], coupes: [...]} — temps RELATIFS
    à `debut`. `coupes` fourni : pas de recherche des changements de plan."""
    import cv2
    import numpy as np
    from . import cadrage
    regl = regl or dict(DEFAUT)
    det = detecteur or cadrage._Detecteur()
    cap = cv2.VideoCapture(str(video))
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    ips = cap.get(cv2.CAP_PROP_FPS) or 30.0
    if debut > 0:
        cap.set(cv2.CAP_PROP_POS_MSEC, debut * 1000)
    pas = max(1, int(round(ips / float(regl.get("ips") or DEFAUT["ips"]))))
    temps, visages, diffs, avant, k = [], [], [], None, 0
    t0 = None
    while True:
        ok, img = cap.read()
        if not ok:
            break
        pos = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        t0 = pos if t0 is None else t0
        t = pos - t0
        if t > duree + 1e-6:
            break
        petit = cv2.cvtColor(cv2.resize(img, (64, 36), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.int16)
        if avant is not None:
            diffs.append((t, float(np.abs(petit - avant).mean())))
        avant = petit
        if k % pas == 0:
            e = min(1.0, 640 / max(W, H, 1))
            p = cv2.resize(img, (max(2, int(W * e)), max(2, int(H * e)))) if e < 1 else img
            vs = [tuple(float(c) / e for c in v) for v in det.visages(p)]
            temps.append(round(t, 3))
            visages.append(vs)
        k += 1
    cap.release()
    if coupes is None:
        coupes = []
        try:
            from scenedetect import ContentDetector, detect
            scenes = detect(str(video), ContentDetector(threshold=27.0), start_time=debut, end_time=debut + duree)
            coupes = [round((s[0].seconds if hasattr(s[0], "seconds") else s[0].get_seconds()) - debut, 3) for s in scenes[1:]]
        except Exception:  # noqa: BLE001 - PySceneDetect absent ou en échec : différence d'images
            coupes = coupes_simples(diffs)
    coupes = sorted(c for c in coupes if 0.05 < c < duree - 0.05)
    return {"largeur": W, "hauteur": H, "duree": round(duree, 3), "ips_source": ips, "temps": temps,
            "visages": _suivre(temps, visages, coupes, int(regl.get("suivi_min") or DEFAUT["suivi_min"])), "coupes": coupes}


def _plan_de(t: float, coupes: list[float]) -> int:
    return bisect.bisect_right(coupes, t + 1e-6)


def _suivre(temps: list[float], lots: list[list], coupes: list[float], suivi_min: int) -> list:
    """Un visage par mesure : celui qui continue le précédent dans le même plan, sinon le plus grand. Les suites de moins
    de `suivi_min` mesures sont ignorées (faux positifs isolés), sauf si le plan lui-même est plus court."""
    choisis, precedent, plan = [], None, -1
    for t, vs in zip(temps, lots):
        p = _plan_de(t, coupes)
        if p != plan:
            precedent, plan = None, p
        v = None
        if vs:
            grand = max(vs, key=lambda v: v[2] * v[3])
            if precedent is not None:
                proches = [x for x in vs if abs(x[0] - precedent[0]) <= 0.8 * max(x[2], precedent[2])
                           and abs(x[1] - precedent[1]) <= 0.8 * max(x[3], precedent[3]) and x[3] >= 0.5 * grand[3]]
                v = min(proches, key=lambda x: abs(x[0] - precedent[0])) if proches else grand
            else:
                v = grand
        precedent = v if v is not None else precedent
        choisis.append(v)
    # suites trop courtes
    i, n = 0, len(choisis)
    while i < n:
        if choisis[i] is None:
            i += 1
            continue
        j = i
        while j + 1 < n and choisis[j + 1] is not None and _plan_de(temps[j + 1], coupes) == _plan_de(temps[i], coupes):
            j += 1
        dans_plan = sum(1 for k in range(n) if _plan_de(temps[k], coupes) == _plan_de(temps[i], coupes))
        if j - i + 1 < min(suivi_min, dans_plan):
            for k in range(i, j + 1):
                choisis[k] = None
        i = j + 1
    return choisis


# ------------------------------------------------------------------ plan de cadrage (fonction pure)
def _lisser(temps: list[float], centres: list[float], regl: dict, W: int) -> list[float]:
    """Centres mesurés d'UN plan → centres de fenêtre : médiane, moyenne glissante, zone morte, vitesse maximale."""
    import numpy as np
    arr = np.array(centres, dtype=float)
    n = len(arr)
    if n >= 5:
        arr = np.array([np.median(arr[max(0, j - 2):j + 3]) for j in range(n)])
    pas = (temps[-1] - temps[0]) / (n - 1) if n > 1 else 1.0
    fen = min(n, max(1, int(round(float(regl["lissage_s"]) / max(pas, 1e-3)))))
    if fen > 1:
        arr = np.convolve(np.pad(arr, (fen // 2, fen - 1 - fen // 2), mode="edge"), np.ones(fen) / fen, mode="valid")
    zone, vmax = float(regl["zone_morte"]) * W, float(regl["vitesse_max"]) * W
    pos, bouge, out = float(arr[0]), False, []
    for j in range(n):
        ecart = float(arr[j]) - pos
        if abs(ecart) > zone:
            bouge = True
        elif abs(ecart) < zone / 4:
            bouge = False
        if bouge and j:
            dt = max(temps[j] - temps[j - 1], 1e-3)
            pos += max(-vmax * dt, min(vmax * dt, 0.35 * ecart))
        out.append(pos)
    return out


def _zones_du_plan(textes: list[dict], a: float, b: float) -> list[dict]:
    return [z for e in textes or [] if min(float(e["fin"]), b) - max(float(e["debut"]), a) >= 0.1 for z in e.get("zones") or []]


def planifier(mesure: dict, regl: dict | None = None, textes: list[dict] | None = None, centre_defaut: float | None = None,
              ratio: float = 9 / 16) -> dict:
    """Mesure → plan de cadrage. `textes` : [{debut, fin, zones: [{x, y, l, h}]}] en temps RELATIFS et en parts de la source.
    Rend {largeur, hauteur, duree, ratio, plans: [{debut, fin, y, h, l, zoom, suivi, visages, a_ecarter, motif, temps, x}],
    part_visage, visage_conserve, a_ecarter: [[debut, fin, motif]]}. `x` = bord gauche de la fenêtre (px source) à chaque
    instant de `temps` ; entre deux instants la position est interpolée ; rien n'est interpolé d'un plan à l'autre."""
    regl = {**DEFAUT, **(regl or {})}
    W, H, duree = int(mesure["largeur"]), int(mesure["hauteur"]), float(mesure["duree"])
    temps, visages = list(mesure["temps"]), list(mesure["visages"])
    bornes = [0.0] + list(mesure.get("coupes") or []) + [duree + 1e-3]
    marge = float(regl["marge_visage"])
    plans, vus, gardes = [], 0, 0
    for a, b in zip(bornes, bornes[1:]):
        idx = [i for i, t in enumerate(temps) if a - 1e-6 <= t < b - 1e-6]
        faces = [(temps[i], visages[i]) for i in idx if visages[i] is not None]
        plan = {"debut": round(a, 3), "fin": round(min(b, duree), 3), "y": 0.0, "h": float(H), "zoom": 1.0, "suivi": bool(faces),
                "visages": len(faces), "a_ecarter": False, "motif": ""}
        # ---- hauteur utile : écritures connues
        haut, bas, motifs = 0.0, 1.0, []
        zones = _zones_du_plan(textes, a, min(b, duree)) if regl.get("ecritures") else []
        if zones:
            l0 = H * ratio
            if faces:
                gauche = max(0.0, min(v[0] for _, v in faces) - l0 / 2) / W
                droite = min(float(W), max(v[0] for _, v in faces) + l0 / 2) / W
            else:
                c = (centre_defaut if centre_defaut is not None else 0.5) * W
                gauche, droite = max(0.0, c - l0 / 2) / W, min(float(W), c + l0 / 2) / W
            for z in zones:
                if z["x"] + z["l"] <= gauche or z["x"] >= droite:
                    continue                                        # déjà hors du cadre
                if z["y"] >= BANDE_BAS:
                    bas = min(bas, z["y"] - float(regl["marge_texte"]))
                elif z["y"] + z["h"] <= BANDE_HAUT:
                    haut = max(haut, z["y"] + z["h"] + float(regl["marge_texte"]))
                elif any(abs(z["x"] + z["l"] / 2 - v[0] / W) <= (z["l"] / 2 + v[2] / W) and abs(z["y"] + z["h"] / 2 - v[1] / H) <= (z["h"] / 2 + v[3] / H)
                         for _, v in faces):
                    continue                                        # écriture SUR le sujet (vêtement) : ce n'est pas une incrustation à sortir
                else:
                    motifs.append("texte signalé au milieu de l'image pendant ce passage : impossible à sortir du cadre, à vérifier")
            if haut > 0 or bas < 1:
                h_utile = (bas - haut) * H
                zoom = H / max(h_utile, 1.0)
                if zoom > float(regl["zoom_max"]) + 1e-9:
                    motifs.append(f"texte incrusté : il faudrait agrandir de {zoom:.2f} (maximum {float(regl['zoom_max']):.2f})")
                elif h_utile < float(regl["hauteur_min_px"]):
                    motifs.append(f"texte incrusté : il ne resterait que {int(h_utile)} px de haut (minimum {int(regl['hauteur_min_px'])})")
                elif any(v[1] - v[3] * 0.6 < haut * H or v[1] + v[3] * 0.6 > bas * H or v[2] > h_utile * ratio for _, v in faces):
                    # le visage ENTIER (boîte + 10 % en haut et en bas) doit tenir dans le cadre resserré
                    motifs.append("texte incrusté : le retirer couperait le visage")
                else:
                    plan.update(y=round(haut * H, 2), h=round(h_utile, 2), zoom=round(zoom, 4))
        if motifs:
            plan.update(a_ecarter=True, motif=" ; ".join(dict.fromkeys(motifs)))
        l = plan["h"] * ratio
        plan["l"] = round(l, 2)
        # ---- position horizontale
        if faces:
            connus = {t: v for t, v in faces}
            premier, centres, dernier = faces[0][1][0], [], None
            for i in idx:
                dernier = connus[temps[i]][0] if temps[i] in connus else (dernier if dernier is not None else premier)
                centres.append(dernier)
            lisses = _lisser([temps[i] for i in idx], centres, regl, W)
            xs = []
            for i, c in zip(idx, lisses):
                x = c - l / 2
                v = connus.get(temps[i])
                if v is not None:                       # le visage mesuré reste dans la fenêtre (passe avant la vitesse maximale)
                    g, d = v[0] - v[2] * (0.5 + marge), v[0] + v[2] * (0.5 + marge)
                    x = (g + d - l) / 2 if d - g >= l else min(max(x, d - l), g)
                xs.append(round(min(max(x, 0.0), W - l), 2))
            for i, x in zip(idx, xs):
                v = connus.get(temps[i])
                if v is not None:
                    vus += 1
                    gardes += int(x <= v[0] - v[2] / 2 + 0.5 and v[0] + v[2] / 2 <= x + l + 0.5
                                  and plan["y"] <= v[1] - v[3] / 2 + 0.5 and v[1] + v[3] / 2 <= plan["y"] + plan["h"] + 0.5)
        else:
            c = (centre_defaut if centre_defaut is not None else 0.5) * W
            xs = [round(min(max(c - l / 2, 0.0), W - l), 2)] * len(idx)
        if not idx:                                     # plan plus court que le pas de mesure : centre par défaut
            c = (centre_defaut if centre_defaut is not None else 0.5) * W
            idx_t, xs = [round(a, 3)], [round(min(max(c - l / 2, 0.0), W - l), 2)]
        else:
            idx_t = [temps[i] for i in idx]
        plan.update(temps=idx_t, x=xs)
        plans.append(plan)
    return {"largeur": W, "hauteur": H, "duree": round(duree, 3), "ratio": ratio, "plans": plans,
            "part_visage": round(vus / max(len(temps), 1), 3), "visage_conserve": round(gardes / vus, 3) if vus else None,
            "a_ecarter": [[p["debut"], p["fin"], p["motif"]] for p in plans if p["a_ecarter"]]}


def position(plan_cadrage: dict, t: float) -> tuple[float, dict]:
    """(bord gauche en px source, plan) à l'instant `t` : interpolé dans le plan, jamais d'un plan à l'autre."""
    plans = plan_cadrage["plans"]
    p = next((p for p in plans if p["debut"] - 1e-6 <= t < p["fin"] - 1e-6), plans[-1] if t >= plans[-1]["debut"] else plans[0])
    ts, xs = p["temps"], p["x"]
    j = bisect.bisect_right(ts, t)
    if j <= 0:
        return xs[0], p
    if j >= len(ts):
        return xs[-1], p
    k = (t - ts[j - 1]) / max(ts[j] - ts[j - 1], 1e-6)
    return xs[j - 1] + (xs[j] - xs[j - 1]) * k, p


def conserve_centre(mesure: dict, centre: float | None = None, ratio: float = 9 / 16) -> float | None:
    """Pour comparer : part des visages mesurés qui restent entiers dans le recadrage FIXE habituel (centré, ou sur `centre`)."""
    W, H = mesure["largeur"], mesure["hauteur"]
    l = H * ratio
    g = min(max(W * centre - l / 2, 0), W - l) if centre is not None else (W - l) / 2
    vs = [v for v in mesure["visages"] if v is not None]
    return round(sum(1 for v in vs if g <= v[0] - v[2] / 2 and v[0] + v[2] / 2 <= g + l) / len(vs), 3) if vs else None


# ------------------------------------------------------------------ rendu
def textes_genants(regl: dict | None, source: str, textes: list[dict]) -> list[dict]:
    """Écritures à traiter pour cette source : toutes, sauf — source listée dans `textes_bas_autorises` — celles qui restent
    en bas de l'image (début sous `zone_basse`). Un texte plus haut reste traité et signalé. Réglage absent = tout traiter."""
    regl = regl or {}
    permis = regl.get("textes_bas_autorises")
    if not isinstance(permis, list) or source not in permis:
        return textes
    try:
        bas = min(max(float(regl.get("zone_basse", DEFAUT["zone_basse"])), 0.5), 1.0)      # jamais plus haut que le milieu
    except (TypeError, ValueError):
        return textes
    out = []
    for e in textes or []:
        zones = [z for z in e.get("zones") or [] if float(z["y"]) < bas]
        if zones:
            out.append(dict(e, zones=zones))
    return out


def textes_relatifs(analyse_ecritures: dict | None, debut: float, duree: float) -> list[dict]:
    """Analyse gardée de musique/ecritures.py → écritures du passage [debut, debut + duree], en temps relatifs."""
    out = []
    for f in (analyse_ecritures or {}).get("a_exclure") or []:
        datees = f.get("zones_datees")                     # horaire propre de chaque zone ; analyse plus ancienne : tout l'intervalle
        lot = [(z["debut"], z["fin"], [{k: z[k] for k in ("x", "y", "l", "h")}]) for z in datees] if datees else [(f["debut"], f["fin"], f.get("zones"))]
        for d, e, zones in lot:
            a, b = float(d) - debut, float(e) - debut
            if b > 0 and a < duree and zones:
                out.append({"debut": round(max(a, 0.0), 3), "fin": round(min(b, duree), 3), "zones": zones})
    return out


def _pair(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


def morceaux(plan_cadrage: dict, nb_images: int, ips: int) -> list[tuple[int, int, dict]]:
    """[(1re image, image de fin, plan)] : une suite d'images par taille de fenêtre (elle ne change qu'aux changements de plan)."""
    out = []
    for p in plan_cadrage["plans"]:
        import math
        i0, i1 = min(nb_images, math.ceil(p["debut"] * ips - 1e-6)), min(nb_images, math.ceil(p["fin"] * ips - 1e-6))
        if p is plan_cadrage["plans"][-1]:
            i1 = nb_images
        if i1 <= i0:
            continue
        if out and (out[-1][2]["y"], out[-1][2]["h"]) == (p["y"], p["h"]):
            out[-1] = (out[-1][0], i1, out[-1][2])
        else:
            out.append((i0, i1, p))
    if out and out[0][0] > 0:
        out[0] = (0, out[0][1], out[0][2])
    return out


def rendre(source: Path, depart: float, nb_images: int, sortie: Path, plan_cadrage: dict, largeur: int, hauteur: int,
           avant: str = "", apres: str = "", filtre: str = "") -> Path:
    """Rend `nb_images` images `largeur`×`hauteur` de `source` à partir de `depart`, la fenêtre suivant `plan_cadrage`.
    L'image est d'abord mise à l'échelle (Lanczos), puis la fenêtre glisse dessus image par image (sendcmd → crop)."""
    from . import montage
    from .montage import IPS, chemin_ass, executer
    W, H, ips_src = plan_cadrage["largeur"], plan_cadrage["hauteur"], float(plan_cadrage.get("ips_source") or IPS)
    parts, fichiers = morceaux(plan_cadrage, nb_images, IPS), []
    for n, (i0, i1, p) in enumerate(parts):
        e = hauteur / p["h"]
        sl, sh = _pair(W * e), _pair(H * e)
        e = sh / H
        y = int(min(max(round(p["y"] * e), 0), sh - hauteur))
        t0, duree = i0 / IPS, (i1 - i0) / IPS
        lignes, k = [], 0
        while k / ips_src <= duree + 1 / ips_src:
            x, _ = position(plan_cadrage, min(t0 + k / ips_src, i1 / IPS - 1e-4))
            lignes.append(f"{max(k / ips_src - 0.4 / ips_src, 0.0):.4f} crop@suivi x {min(max(x * e, 0.0), sl - largeur):.1f};")
            k += 1
        cmd = sortie.with_name(f"{sortie.stem}_suivi{n}.txt")
        cmd.write_text("\n".join(lignes) + "\n", encoding="utf-8")
        x0 = min(max(position(plan_cadrage, t0)[0] * e, 0.0), sl - largeur)
        vf = (f"{avant}scale={sl}:{sh}:flags=lanczos,sendcmd=f='{chemin_ass(cmd)}',crop@suivi={largeur}:{hauteur}:{x0:.1f}:{y}"
              f"{apres},setsar=1,fps={IPS}" + (f",{filtre}" if filtre else ""))
        f = sortie if len(parts) == 1 else sortie.with_name(f"{sortie.stem}_p{n}{sortie.suffix}")
        executer(["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-ss", f"{depart + t0:.3f}", "-i", str(source),
                  "-vf", vf, "-frames:v", str(i1 - i0), "-an", *montage.OPTIONS_INTERMEDIAIRES, str(f)])
        fichiers.append(f)
    if len(fichiers) > 1:
        liste = sortie.with_name(f"{sortie.stem}_parts.txt")
        liste.write_text("".join(f"file '{f.resolve()}'\n" for f in fichiers), encoding="utf-8")
        executer(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(liste), "-c", "copy", str(sortie)])
    return sortie


def resume(plan_cadrage: dict, mesure: dict | None = None, centre: float | None = None) -> dict:
    """Ce qui est gardé dans la fiche de la vidéo (pas les positions image par image)."""
    out = {"plans": len(plan_cadrage["plans"]), "suivis": sum(1 for p in plan_cadrage["plans"] if p["suivi"]),
           "part_visage": plan_cadrage["part_visage"], "visage_conserve": plan_cadrage["visage_conserve"],
           "zoom_max": max(p["zoom"] for p in plan_cadrage["plans"]), "a_ecarter": plan_cadrage["a_ecarter"]}
    if mesure is not None:
        out["visage_conserve_centre"] = conserve_centre(mesure, centre, plan_cadrage["ratio"])
    return out


def pour_segment(source: Path, depart: float, duree: float, suivi: dict, centre: float | None, ratio: float,
                 largeur_source: int, hauteur_source: int) -> dict | None:
    """Plan de cadrage d'un plan du montage, ou None quand il n'y a rien à suivre (source déjà verticale, réglage coupé).
    `suivi` : {reglage, detecteur?, ecritures: {nom de fichier: analyse gardée}, journal: [...]} préparé par run.py."""
    regl = suivi.get("reglage") or {}
    if not regl.get("actif") or largeur_source / max(hauteur_source, 1) <= ratio + 1e-3:
        return None
    if suivi.get("detecteur") is None:             # un seul détecteur pour tous les plans de la vidéo
        from . import cadrage
        suivi["detecteur"] = cadrage._Detecteur()
    m = mesurer(source, depart, duree, regl, suivi["detecteur"])
    if (m["largeur"], m["hauteur"]) != (largeur_source, hauteur_source) or not m["temps"]:
        return None                       # vidéo tournée (métadonnée de rotation) ou illisible : recadrage habituel
    if m["temps"][-1] < duree - 0.5:
        return None                       # source plus courte que le plan (le rendu reboucle) : recadrage habituel
    textes = textes_relatifs((suivi.get("ecritures") or {}).get(Path(source).name), depart, duree) if regl.get("ecritures") else []
    textes = textes_genants(regl, Path(source).name, textes)
    p = planifier(m, regl, textes, centre, ratio)
    p["ips_source"] = m["ips_source"]
    if isinstance(suivi.get("journal"), list):
        suivi["journal"].append({"source": Path(source).name, "depart": round(depart, 3), "duree": round(duree, 3), **resume(p, m, centre)})
    return p


# ------------------------------------------------------------------ contrôle du fichier final
def controler_export(video: Path, detecteur=None, ips: float = 4.0, attendu: float | None = None, part_min: float | None = None) -> dict:
    """Contrôle du FICHIER VERTICAL FINAL : part des images regardées où un visage est retrouvé, et où il est ENTIER dans le
    cadre (aucun bord touché). `attendu` = part des images de la source où un visage était suivi : en dessous de
    `part_min` × attendu, `ok` est faux (visages perdus au recadrage). L'image est éclaircie pour la mesure seulement."""
    import cv2
    from . import cadrage
    det = detecteur or cadrage._Detecteur()
    cap = cv2.VideoCapture(str(video))
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    pas = max(1, int(round((cap.get(cv2.CAP_PROP_FPS) or 30) / ips)))
    k = images = avec = entiers = 0
    while cap.grab():
        if k % pas == 0:
            ok, img = cap.retrieve()
            if not ok:
                break
            e = min(1.0, 640 / max(H, 1))
            p = cv2.convertScaleAbs(cv2.resize(img, (max(2, int(W * e)), max(2, int(H * e)))), alpha=1.8, beta=25)
            vs = det.visages(p)
            images += 1
            if vs:
                avec += 1
                x, y, w, h = max(vs, key=lambda v: v[2] * v[3])
                entiers += int(x - w / 2 >= 1 and x + w / 2 <= p.shape[1] - 1 and y - h / 2 >= 1 and y + h / 2 <= p.shape[0] - 1)
        k += 1
    cap.release()
    part = round(entiers / images, 3) if images else 0.0
    out = {"images": images, "avec_visage": avec, "visage_entier": entiers, "part_visage": round(avec / images, 3) if images else 0.0,
           "part_visage_entier": part}
    if attendu is not None:
        seuil = DEFAUT["part_visage_min"] if part_min is None else float(part_min)
        out.update(attendu=round(float(attendu), 3), ok=bool(part >= seuil * float(attendu) - 1e-9))
    return out
