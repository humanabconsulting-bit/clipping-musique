"""Index des PLANS de chaque vidéo des banques (23/12) : on ne garde plus seulement des vidéos entières.

Pour chaque vidéo : changements de plan (PySceneDetect), puis pour chaque plan :
  debut / fin (timecodes), netteté (variance du laplacien, OpenCV), luminosité, mouvement,
  visages (MediaPipe, OpenCV en secours) → cadrage : gros plan / plan moyen / plan large / sans personne,
  « performance » (personne cadrée + mouvement), ambiance (sombre / nuit / jour / vif),
  utilisable_autre_morceau : False pour un gros plan avec visage (synchronisation labiale incohérente si
  l'image vient d'un autre morceau que le son).
IDENTITÉ : aucune n'est attribuée automatiquement. `personne` = « présente », jamais un nom. Le champ
`artiste_confirme` n'est rempli que par une référence validée (photo de l'artiste fournie) ou à la main.
Historique : chaque utilisation d'un plan dans un montage est notée (code de la vidéo, date) ; les
performances de ces montages pourront y être rattachées.

  python -m musique.sequences indexer <video> --banque banque-<cle>     (écrit data/sequences.json)
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

DONNEES = Path(os.environ.get("DONNEES", "."))
FICHIER = DONNEES / "data" / "sequences.json"
PLAN_MIN_S = 0.8
NETTETE_MIN = 60.0          # en dessous : plan flou (variance du laplacien sur image 640 px)


def cadrage(hauteur_visage: float) -> str:
    """Taille du plus grand visage / hauteur de l'image."""
    if hauteur_visage <= 0:
        return "sans personne"
    return "gros plan" if hauteur_visage >= 0.28 else ("plan moyen" if hauteur_visage >= 0.12 else "plan large")


def ambiance(lum: float, sat: float) -> str:
    return "sombre" if lum < 0.18 else ("nuit" if lum < 0.32 else ("vif" if sat > 0.45 else "jour"))


def decrire(plan: dict) -> dict:
    """Ajoute les catégories à un plan mesuré {debut, fin, nettete, lum, sat, mouvement, visage_h, visages}."""
    p = dict(plan)
    p["cadrage"] = cadrage(p.get("visage_h", 0))
    p["personne"] = p["cadrage"] != "sans personne"
    p["performance"] = p["personne"] and p.get("mouvement", 0) >= 0.08
    p["ambiance"] = ambiance(p.get("lum", 0.5), p.get("sat", 0.3))
    p["net"] = p.get("nettete", 0) >= NETTETE_MIN
    p["utilisable_autre_morceau"] = p["cadrage"] != "gros plan"
    p["exploitable"] = p["net"] and (p["fin"] - p["debut"]) >= PLAN_MIN_S
    return p


def coupes(video: Path) -> list[tuple[float, float]]:
    from scenedetect import ContentDetector, detect
    sc = detect(str(video), ContentDetector(threshold=27.0))
    if not sc:
        import cv2
        cap = cv2.VideoCapture(str(video))
        d = (cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) / (cap.get(cv2.CAP_PROP_FPS) or 25)
        cap.release()
        return [(0.0, round(d, 2))]
    return [(round(a.get_seconds(), 2), round(b.get_seconds(), 2)) for a, b in sc]


def mesurer(video: Path, debut: float, fin: float, det) -> dict:
    """3 images dans le plan : netteté, luminosité, saturation, mouvement, visages."""
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(str(video))
    imgs = []
    for f in (0.25, 0.5, 0.75):
        cap.set(cv2.CAP_PROP_POS_MSEC, (debut + (fin - debut) * f) * 1000)
        ok, img = cap.read()
        if ok:
            h, w = img.shape[:2]
            imgs.append(cv2.resize(img, (640, max(1, int(h * 640 / w)))) if w > 640 else img)
    cap.release()
    if not imgs:
        return {"debut": debut, "fin": fin, "nettete": 0, "lum": 0, "sat": 0, "mouvement": 0, "visage_h": 0, "visages": 0}
    gris = [cv2.cvtColor(i, cv2.COLOR_BGR2GRAY) for i in imgs]
    hsv = cv2.cvtColor(imgs[len(imgs) // 2], cv2.COLOR_BGR2HSV)
    mouv = float(np.mean([np.mean(cv2.absdiff(gris[i], gris[i + 1])) / 255 for i in range(len(gris) - 1)])) if len(gris) > 1 else 0.0
    vis, hmax = 0, 0.0
    if det is not None:
        for i in imgs:
            vs = det.visages(i)
            vis = max(vis, len(vs))
            if vs:
                hmax = max(hmax, max(v[3] for v in vs) / i.shape[0])
    return {"debut": debut, "fin": fin, "nettete": round(float(np.mean([cv2.Laplacian(g, cv2.CV_64F).var() for g in gris])), 1),
            "lum": round(float(np.mean(hsv[..., 2])) / 255, 3), "sat": round(float(np.mean(hsv[..., 1])) / 255, 3),
            "mouvement": round(mouv, 3), "visage_h": round(hmax, 3), "visages": vis}


def indexer(video: Path, banque: str, *, source: str = "", droits: str = "") -> dict:
    """Index d'UNE vidéo (ne modifie pas la vidéo)."""
    try:
        from .cadrage import _Detecteur
        det = _Detecteur()
    except Exception:  # noqa: BLE001 — sans détecteur : plans sans visages, jamais d'erreur
        det = None
    plans = [decrire(mesurer(video, a, b, det)) for a, b in coupes(video) if b - a >= 0.3]
    return {"banque": banque, "fichier": video.name, "source": source, "droits": droits,
            "analyse_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "plans": plans, "utilisations": [],
            "resume": resumer(plans)}


def resumer(plans: list[dict]) -> dict:
    ok = [p for p in plans if p["exploitable"]]
    compte = lambda k, v: sum(1 for p in ok if p.get(k) == v)  # noqa: E731
    return {"plans": len(plans), "exploitables": len(ok),
            "gros_plans": compte("cadrage", "gros plan"), "plans_moyens": compte("cadrage", "plan moyen"),
            "plans_larges": compte("cadrage", "plan large"), "sans_personne": compte("cadrage", "sans personne"),
            "performances": sum(1 for p in ok if p["performance"]),
            "secondes_exploitables": round(sum(p["fin"] - p["debut"] for p in ok), 1)}


def choisir(index: dict, *, meme_morceau: bool, deja_utilises: set[tuple[str, float]] = frozenset(),
            ambiances: set[str] | None = None) -> list[dict]:
    """Plans exploitables d'une banque, les moins utilisés d'abord ; jamais de gros plan d'un AUTRE morceau."""
    res = []
    for cle, fiche in index.items():
        for p in fiche.get("plans", []):
            if not p.get("exploitable") or (not meme_morceau and not p.get("utilisable_autre_morceau")):
                continue
            if ambiances and p.get("ambiance") not in ambiances:
                continue
            res.append({"video": cle, **p, "_deja": (cle, p["debut"]) in deja_utilises})
    res.sort(key=lambda p: (p["_deja"], len([u for u in index[p["video"]].get("utilisations", [])
                                              if u.get("debut") == p["debut"]]), -p.get("nettete", 0)))
    return res


def noter_utilisation(index: dict, video: str, debut: float, code: str, quand: str) -> None:
    index.setdefault(video, {}).setdefault("utilisations", []).append({"debut": debut, "code": code, "le": quand})


def charger() -> dict:
    return json.loads(FICHIER.read_text()) if FICHIER.exists() else {"version": 1, "videos": {}}


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["indexer"])
    p.add_argument("video", type=Path)
    p.add_argument("--banque", required=True)
    p.add_argument("--source", default="")
    p.add_argument("--droits", default="")
    p.add_argument("--ecrire", action="store_true")
    a = p.parse_args(argv)
    fiche = indexer(a.video, a.banque, source=a.source, droits=a.droits)
    print(a.video.name, json.dumps(fiche["resume"], ensure_ascii=False))
    if a.ecrire:
        reg = charger()
        reg["videos"][f"{a.banque}/{a.video.name}"] = fiche
        FICHIER.parent.mkdir(parents=True, exist_ok=True)
        FICHIER.write_text(json.dumps(reg, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
