"""Contrôle du FICHIER EXPORTÉ (chantier 4, 31/12) : ce qui est réellement dans la vidéo, pas ce qui était prévu.
  - paroles visibles aux instants prévus, dès les premiers mots chantés (couleur de l'écriture au centre de l'image) ;
  - son de la vidéo au même moment que le passage (sinon toutes les paroles sont décalées) ;
  - artiste visible dès l'ouverture (ouverture.controler_export).
Aucun réglage d'écriture n'est modifié : ce module ne fait que lire.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

ECART_SON_MAX = 0.12        # s
PART_VISIBLE_MIN = 0.7


def _image(video: Path, t: float):
    import numpy as np
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{max(t, 0):.3f}", "-i", str(video), "-frames:v", "1",
                        "-vf", "crop=iw:ih*0.4:0:ih*0.3,scale=540:384", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    n = 540 * 384 * 3
    return np.frombuffer(r.stdout[:n], dtype=np.uint8).reshape(384, 540, 3).astype(int) if len(r.stdout) >= n else None


def part_lettres(img, identite: str) -> float:
    """Part de pixels de la couleur de l'écriture (orange A6, rose pastel, sinon très clair)."""
    r, g, b = img[..., 0], img[..., 1], img[..., 2]
    if identite in ("neon_rouge", "orange_kinetic"):
        m = (r > 190) & (g < 150) & (b < 90) & (r - g > 90)
    elif identite == "neon_bleu":                # bleu électrique (#1F9BFF) : bleu dominant et vif, rouge faible
        m = (b > 190) & (r < 110) & (b - r > 110) & (g > 90) & (b - g > 40)
    elif identite == "calligraphie_rose":
        m = (r > 195) & (r - g > 28) & (b > g - 6) & (g > 110) & (r - b > 8)
    else:
        m = (r > 215) & (g > 215) & (b > 215)
    return float(m.mean())


def lettres_blanches(img) -> bool:
    """Écriture orange A6 : les mots courants sont BLANCS, seuls les mots forts sont orange. Un mot blanc au milieu de l'image
    = une ligne étroite où blanc et fond alternent plusieurs fois (un ciel ou un phare fait une seule tache)."""
    import numpy as np
    m = (img.min(axis=2) > 205)[150:225, 110:430]          # milieu de l'image, à la hauteur de l'écriture
    passages = (np.abs(np.diff(m.astype(int), axis=1)).sum(axis=1) >= 8) & (m.mean(axis=1) < 0.6)
    return int(passages.sum()) >= 5


def mot_visible(img, identite: str) -> bool:
    return part_lettres(img, identite) >= 0.0012 or identite in ("neon_rouge", "orange_kinetic", "neon_bleu") and lettres_blanches(img)


def instants(mots: list, duree: float, combien: int = 12) -> list[float]:
    """Instants à regarder : les 3 premiers mots, puis des mots répartis sur toute la vidéo."""
    t = [float(m[0]) for m in mots if 0 <= float(m[0]) < duree - 0.3]
    if len(t) <= combien:
        return t
    return sorted({*t[:3], *(t[3 + round(k * (len(t) - 4) / (combien - 4))] for k in range(combien - 3))})


def paroles_visibles(video: Path, mots: list, duree: float, identite: str) -> dict:
    # un mot est lu juste après son apparition (l'animation d'entrée dure ~0,1 s) ; l'image sans texte sert de fond
    ts = instants(mots, duree)
    vus = []
    for t in ts:
        vus.append(any(mot_visible(i, identite) for d in (0.12, 0.2) if (i := _image(video, t + d)) is not None))
    return {"regardes": len(ts), "visibles": sum(vus), "premier_visible": bool(vus and any(vus[:3])),
            "manquants": [round(t, 1) for t, v in zip(ts, vus) if not v]}


def paroles_sur_chant(video: Path, entendus: list, duree: float, identite: str, combien: int = 14) -> dict:
    """La vidéo montre-t-elle des paroles PENDANT que ça chante ? Regardé aux instants où un mot est réellement entendu, pas
    aux horaires prévus : c'est ce qui voit un texte arrivé seulement à la moitié (M0207 livré : 3 instants sur 14)."""
    t = sorted(float(w["debut"]) for w in entendus if 0 <= float(w["debut"]) < duree - 0.6)
    if len(t) < 8:
        return {"regardes": 0, "visibles": 0, "manquants": []}
    ts = [t[round(k * (len(t) - 1) / (combien - 1))] for k in range(combien)]
    vus = [any(mot_visible(i, identite) for d in (0.15, 0.5) if (i := _image(video, x + d)) is not None) for x in ts]
    return {"regardes": len(ts), "visibles": sum(vus), "manquants": [round(x, 1) for x, v in zip(ts, vus) if not v]}


def ecart_son(video: Path, passage: Path) -> float | None:
    """Décalage (s) entre le son de la vidéo finie et le passage prévu ; None = mesure impossible."""
    import numpy as np

    def lire(f):
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(f), "-t", "20", "-ac", "1", "-ar", "8000", "-f", "f32le", "-"],
                           capture_output=True)
        return np.frombuffer(r.stdout, dtype=np.float32)
    a, b = lire(video), lire(passage)
    n = min(len(a), len(b))
    if n < 16000 or not a[:n].any() or not b[:n].any():
        return None
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    k = 2 ** int(np.ceil(np.log2(2 * n)))
    x = np.fft.irfft(np.fft.rfft(a, k) * np.conj(np.fft.rfft(b, k)), k)
    d = int(np.argmax(np.concatenate([x[-8000:], x[:8000]]))) - 8000
    return round(d / 8000, 3)


def controler(video: Path, c: dict, passage: Path | None = None, detecteur=None, entendus: list | None = None) -> dict:
    """{ok, motifs, avertissements, paroles, ecart_son, ouverture}. Une mesure impossible est un avertissement, pas un motif."""
    motifs, avert, out = [], [], {}
    duree = float(c.get("duree") or 0)
    if c.get("texte") in ("tout", "paroles") and c.get("paroles_mots"):
        p = out["paroles"] = paroles_visibles(video, c["paroles_mots"], duree, c.get("identite") or "")
        if p["regardes"] and p["visibles"] < PART_VISIBLE_MIN * p["regardes"]:
            motifs.append(f"paroles visibles sur {p['visibles']} instant(s) sur {p['regardes']} dans le fichier exporté")
        elif not p["premier_visible"]:
            motifs.append("premières paroles absentes du fichier exporté")
        if entendus:
            s = out["chant"] = paroles_sur_chant(video, entendus, duree, c.get("identite") or "")
            if s["regardes"] and s["visibles"] < 0.6 * s["regardes"]:
                motifs.append(f"passages chantés sans paroles : {s['visibles']} instant(s) sur {s['regardes']} avec du texte")
    if passage and Path(passage).exists():
        e = out["ecart_son"] = ecart_son(video, passage)
        if e is None:
            avert.append("écart entre le son et les paroles non mesuré")
        elif abs(e) > ECART_SON_MAX:
            motifs.append(f"son décalé de {e:+.2f} s par rapport aux paroles")
    if (c.get("ouverture") or {}).get("exigee"):
        from . import ouverture
        o = out["ouverture"] = ouverture.controler_export(video, detecteur)
        if not o["visage_debut"]:
            avert.append("artiste non confirmé sur les premières images")
    if isinstance(c.get("cadrage_intelligent"), dict):      # recadrage qui suit le sujet (réglage coupé par défaut) : visages gardés ?
        from . import cadrage_intelligent
        try:
            k = out["cadrage"] = cadrage_intelligent.controler_export(video, detecteur, attendu=c["cadrage_intelligent"].get("part_visage"))
            if k.get("ok") is False:
                avert.append(f"visage entier sur {int(k['part_visage_entier'] * 100)} % des images du fichier exporté, "
                             f"pour {int(k['attendu'] * 100)} % dans les sources : visages perdus au recadrage ?")
        except Exception as e:  # noqa: BLE001
            avert.append(f"visages conservés au recadrage non mesurés ({type(e).__name__})")
    return {"ok": not motifs, "motifs": motifs, "avertissements": avert, **out}
