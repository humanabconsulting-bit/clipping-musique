"""Ouverture sur l'artiste (chantier 4, 31/12) : la 1re image montre TOUJOURS l'artiste du morceau, clairement.

Ordre voulu par le propriétaire : 1) gros plan dans le clip officiel ; 2) passage du clip où l'artiste se voit bien ;
3) sa banque personnelle ; 4) photo autorisée animée. Jamais un paysage, une voiture, du lifestyle, une série, ni un
passage de clip vide. Football : l'intro TIMAR validée n'est pas concernée.

Le visage est DÉTECTÉ (présence, taille, durée), jamais « reconnu » : c'est la source qui dit de qui il s'agit (banque de
l'artiste, annotations de Studio). Plusieurs visages, ou source partagée avec un autre artiste → « à vérifier dans Studio ».
"""
from __future__ import annotations

from pathlib import Path

GROS_PLAN, NET, PETIT = 0.17, 0.085, 0.05     # hauteur du visage / hauteur de l'image finale 9:16
FACE_MIN = 0.28            # écart des yeux / largeur du visage : en dessous, profil ou tête tournée
TRES_GROS = 0.2            # si près, les gens autour ne gênent pas
SEUL_MIN = 0.12            # en dessous, « personne seule » n'est pas fiable
NETTETE_MIN = 150.0        # visage flou ou en mouvement : jamais en miniature
DUREE_SCAN = 90.0
VERSION = 3            # 31/12 : relecture avec le détecteur précis (il ne démarrait pas sur GitHub)


def _apres_recadrage(v, W: int, H: int, centre: float | None) -> tuple[float, float, float] | None:
    """(taille, x, y) du visage dans le cadre 9:16 réellement rendu par montage_beat ; None s'il est coupé."""
    x, y, w, h = v
    if W / H >= 9 / 16:
        l = H * 9 / 16
        g = min(max(W * centre - l / 2, 0), W - l) if centre is not None else (W - l) / 2
        a, b, taille, yy = (x - w / 2 - g) / l, (x + w / 2 - g) / l, h / H, y / H
    else:
        haut = W * 16 / 9
        dy = (H - haut) / 2
        a, b, taille, yy = (x - w / 2) / W, (x + w / 2) / W, h / haut, (y - dy) / haut
        if not 0.02 < yy < 0.98:
            return None
    return (float(taille), float((a + b) / 2), float(yy)) if a > -0.12 and b < 1.12 else None


def analyser(video: Path, detecteur=None, pas: float = 0.25, limite: float = DUREE_SCAN) -> dict:
    """{version, L, H, vues: [[t, taille, x_source, nb_visages, nettete, lumiere]]} : une ligne par image regardée."""
    import cv2
    from . import cadrage
    det = detecteur or cadrage._Detecteur()
    cap = cv2.VideoCapture(str(video))
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    ips = cap.get(cv2.CAP_PROP_FPS) or 30
    total = cap.get(cv2.CAP_PROP_FRAME_COUNT) / ips
    if total > limite:                       # longue source : on regarde partout, moins serré
        pas = pas * total / limite
    saut, k, vues = max(1, round(ips * pas)), 0, []
    while cap.grab():
        if k % saut == 0:
            ok, img = cap.retrieve()
            if not ok:
                break
            e = 640 / max(W, H, 1)
            p = cv2.resize(img, (max(2, int(W * e)), max(2, int(H * e)))) if e < 1 else img
            e = min(e, 1)
            vs = sorted(det.visages(p), key=lambda v: -v[2] * v[3])
            gris = cv2.cvtColor(p, cv2.COLOR_BGR2GRAY)
            if vs:
                x, y, w, h = vs[0]
                zone = gris[max(0, int(y - h / 2)):int(y + h / 2), max(0, int(x - w / 2)):int(x + w / 2)]
                net = float(cv2.Laplacian(zone, cv2.CV_64F).var()) if zone.size else 0.0
                grands = sum(1 for v in vs if v[3] >= 0.5 * h)
                vues.append([round(k / ips, 2), [round(c / e, 1) for c in vs[0]], grands, round(net, 1), round(float(zone.mean()) if zone.size else 0, 1),
                             det.faces.get(vs[0]) if hasattr(det, "faces") else 1.0])        # None : non mesuré
            else:
                vues.append([round(k / ips, 2), None, 0, 0.0, round(float(gris.mean()), 1), 0.0])
        k += 1
    cap.release()
    precis = bool(getattr(det, "mp", True))        # détecteur de secours : résultat utilisé, jamais gardé en mémoire
    return {"version": VERSION if precis else 0, "largeur": W, "hauteur": H, "duree": round(total, 2), "vues": vues}


def fenetres(a: dict, duree: float, debut_min: float = 0.0, debut_max: float | None = None) -> list[dict]:
    """Débuts possibles, du meilleur au moins bon : le visage est là dès la 1re image et reste au moins 1,2 s."""
    vues, out = a["vues"], []
    fin = min(a["duree"], debut_max if debut_max is not None else a["duree"])
    for i, (t, v, nb, net, lum, *_) in enumerate(vues):
        if v is None or t < debut_min or t + duree > fin + 0.05:
            continue
        centre = round(v[0] / a["largeur"], 3)
        lot = [x for x in vues[i:] if x[0] < t + min(duree, 2.0)]
        r = [_apres_recadrage(x[1], a["largeur"], a["hauteur"], centre) if x[1] else None for x in lot]
        vus = [x for x in r if x]
        if not r[0] or r[0][0] < PETIT or len(vus) < 0.75 * len(r) or not all(r[: max(1, len(r) // 2)]):
            continue
        taille = sorted(x[0] for x in vus)[len(vus) // 2]
        if taille < PETIT:
            continue
        if sorted(x[3] for x in lot)[len(lot) // 2] < NETTETE_MIN or net < NETTETE_MIN:
            continue
        # un petit visage dans une scène large ne prouve rien : d'autres personnes y sont souvent non détectées (M0218)
        # ni les autres personnes vues juste avant ou après : le détecteur en manque sur une image isolée (M0209, M0215)
        autour = [x for x in vues if t - 3 <= x[0] <= t + duree + 1]
        plusieurs = sum(1 for x in autour if x[2] > 1)
        debut = [x[2] for x in lot if x[0] < t + 1.3]          # la miniature et la première seconde : le plan peut s'élargir ensuite
        seul = max(debut) <= 1 and taille >= TRES_GROS or max(x[2] for x in lot) <= 1 and taille >= SEUL_MIN and not plusieurs
        # l'artiste doit être reconnaissable sur la miniature : de face, pas de profil
        mesures = [x[5] for x in lot if x[0] < t + 1.3 and len(x) > 5]
        de_face = not mesures or max((m for m in mesures if m is not None), default=0) >= FACE_MIN
        note = min(taille, 0.35) * 10 + (1.0 if seul else 0) + min(net, 300) / 300 + (0.5 if 45 <= lum <= 200 else -0.5) \
            + len(vus) / len(r)
        out.append({"depart": t, "centre": centre, "taille": round(taille, 3), "gros_plan": taille >= GROS_PLAN,
                    "net": taille >= NET and de_face, "seul": seul, "de_face": de_face, "note": round(note, 3)})
    return sorted(out, key=lambda x: -x["note"])


def a_cet_instant(a: dict, t: float) -> dict | None:
    """Moment choisi à la main : visage présent dès la 1re image et pendant la 1re seconde ? Sinon None."""
    lot = [x for x in a["vues"] if t - 0.13 <= x[0] <= t + 1.0]
    vus = [x for x in lot if x[1]]
    if len(vus) < 2 or vus[0][0] > t + 0.3:
        return None
    centre = round(vus[0][1][0] / a["largeur"], 3)
    tailles = sorted(r[0] for x in vus if (r := _apres_recadrage(x[1], a["largeur"], a["hauteur"], centre)))
    if not tailles or tailles[len(tailles) // 2] < SEUL_MIN:
        return None
    taille = tailles[len(tailles) // 2]
    return {"centre": centre, "taille": round(taille, 3), "gros_plan": taille >= GROS_PLAN, "seul": max(x[2] for x in vus) <= 1,
            "net": taille >= NET and max(x[5] or 0 for x in vus) >= FACE_MIN}


def officielles(medias: dict) -> set[str]:
    """Clips et teasers officiels reçus avec une campagne : regardés en premier. D'autres personnes y apparaissent (vu le 31/12 :
    M0216 s'ouvrait sur une figurante) → une image de ces fichiers n'est « sûre » qu'une fois confirmée par le propriétaire."""
    return {e.split("/")[-1] for m in ((medias or {}).get("medias") or {}).values() if m.get("type") in ("teaser", "clip", "clip_officiel")
            for e in m.get("emplacements") or []}


def confirmees(clips: list[dict], decisions: dict) -> dict[str, list[tuple[float, float]]]:
    """{source: [(début, fin)]} : moments déjà vus en ouverture dans une vidéo que le propriétaire a lui-même approuvée. Le MOMENT
    est confirmé, pas tout le fichier."""
    out: dict[str, list] = {}
    for c in clips:
        d = decisions.get(c.get("id")) or {}
        o = c.get("ouverture") or {}
        if o.get("source") and (d.get("ouverture_ok") or d.get("statut") == "approuve" and d.get("approuve_par") not in ("exception", "auto")):
            p = (c.get("plans") or [{}])[0]
            t = float(p.get("debut_source") if p.get("debut_source") is not None else p.get("depart") or 0)
            out.setdefault(o["source"].split("#")[0], []).append((t, t + float(p.get("duree") or 1.5)))
    return out


def rang(plan: dict) -> int:
    """1 = clip officiel, 3 = banque de l'artiste, 4 = photo (le rang 2 est donné par la taille du visage)."""
    tags = {str(x).lower() for x in [*(plan.get("tags") or []), plan.get("type") or "", plan.get("genre") or ""]}
    nom = str(plan.get("nom") or "").lower()
    if plan.get("officiel") or tags & {"clip", "clip_officiel", "officiel", "teaser"} or "clip" in nom:
        return 1
    return 4 if nom.endswith((".jpg", ".jpeg", ".png", ".webp")) else 3


def choisir(plans: list[dict], duree: float, chemin, analyses: dict | None = None, interdits: dict | None = None,
            empreintes_interdites: list[str] | None = None, empreinte=None, seul_artiste=None, maximum: int = 40,
            pris: dict | None = None, log=print) -> dict | None:
    """Meilleure ouverture parmi les vidéos de l'artiste. `chemin(plan)` donne le fichier (téléchargé à la demande) ;
    `interdits` : sources déjà vues en ouverture pour ce son ; `empreinte(fichier, t)` + `empreintes_interdites` : la
    1re image reste différente de toutes les autres variantes, même prise ailleurs dans une source déjà utilisée."""
    from .variantes import SEUIL_DEBUT, chevauche, distance
    analyses = analyses if analyses is not None else {}
    lot = [p for p in plans if p.get("origine") == "artiste" and float(p.get("duree") or 0) >= duree]
    neufs = [p for p in lot if p["nom"] not in (interdits or {})]
    candidats = []
    for source in (neufs, [p for p in lot if p not in neufs]):       # une source déjà ouverte : en dernier recours
        # on ne télécharge pas toute la banque : les plus nettes et les plus variées d'abord
        ordre = sorted(source, key=lambda p: (rang(p), p["nom"] not in analyses, -min(p.get("largeur") or 0, p.get("hauteur") or 0), p["nom"]))
        lus: set[str] = set()
        for p in ordre:
            cle = p["nom"].split("#")[0]
            # (chaque vidéo n'est lue qu'une fois, son analyse est gardée) — assez de choix : inutile de télécharger d'autres FICHIERS ; mais toutes les scènes d'un fichier déjà lu sont comparées
            if cle not in lus:
                if len(lus) >= maximum or any(c[0] <= 0 for c in candidats) or \
                        len({c[2] for c in candidats if c[0] <= 2}) >= 6 and cle not in analyses:
                    continue
                lus.add(cle)
            try:
                if (analyses.get(cle) or {}).get("version") != VERSION:
                    analyses[cle] = analyser(Path(chemin(p)))
            except Exception as e:  # noqa: BLE001 - une source illisible ne bloque pas les autres
                log(f"   ouverture : {cle} illisible ({type(e).__name__})", "alerte")
                continue
            base = float(p.get("debut") or 0)
            for f in fenetres(analyses[cle], duree, base, base + float(p["duree"]))[:12]:
                if chevauche((pris or {}).get(p["nom"], []), f["depart"] - base, duree):
                    continue
                r = rang(p)
                # plusieurs visages : on ne sait pas lequel est l'artiste → après toute image où une seule personne est nette
                confirme = f["net"] and f["seul"] and seul_artiste is not None and seul_artiste(p, f["depart"])
                candidats.append((-1 if confirme else 4 if not f["de_face"] else 3 if not f["seul"] or not f["net"] else 0 if f["gros_plan"] and r == 1 else 1 if r == 1 else 2,
                                  -f["note"], p["nom"], p, f, base))
        if any(c[0] <= 2 for c in candidats):
            break
    for _, _, _, p, f, base in sorted(candidats, key=lambda c: c[:3]):
        if empreinte and empreintes_interdites:
            h = empreinte(chemin(p), f["depart"], f["centre"])
            if any(distance(h, x) <= SEUIL_DEBUT + 2 for x in empreintes_interdites if x):
                continue
        sur = bool(f["net"] and f["seul"] and (seul_artiste is None or seul_artiste(p, f["depart"])))
        return {"nom": p["nom"], "plan": dict(p, centre_visage=f["centre"]), "depart": round(f["depart"] - base, 2),
                "duree": round(duree, 3), "origine": "artiste",
                "ouverture": {"visage": f["taille"], "gros_plan": f["gros_plan"], "seul": f["seul"], "net": bool(f["net"]), "a_verifier": not sur,
                              "rang": rang(p), "motif": "" if sur else "confirmer que c'est bien l'artiste sur la première image"}}
    return None


def controler_export(video: Path, detecteur=None, duree: float = 1.5) -> dict:
    """Contrôle du FICHIER FINAL : un visage bien visible dans les premières secondes, dès la 1re image."""
    import cv2
    from . import cadrage
    det = detecteur or cadrage._Detecteur()
    cap = cv2.VideoCapture(str(video))
    H, W = cap.get(cv2.CAP_PROP_FRAME_HEIGHT), cap.get(cv2.CAP_PROP_FRAME_WIDTH)
    tailles = []
    for k in range(6):
        cap.set(cv2.CAP_PROP_POS_MSEC, 1000 * duree * k / 5)
        ok, img = cap.read()
        if not ok:
            break
        # l'effet sombre baisse le contraste : l'image est éclaircie pour la mesure seulement
        e = 640 / max(H, 1)
        p = cv2.convertScaleAbs(cv2.resize(img, (int(W * e), 640)), alpha=1.8, beta=25)
        vs = det.visages(p)
        tailles.append(round(max((v[3] for v in vs), default=0) / 640, 3))
    cap.release()
    vus = sum(1 for t in tailles if t >= PETIT)
    return {"visage_debut": bool(tailles and tailles[0] >= PETIT or vus >= 3), "tailles": tailles, "vues": len(tailles)}
