"""Analyse d'un son avant le montage (demande du 11/12) : paroles en ligne + QUI rappe QUAND.

Pour les sons en featuring, il faut savoir où est le couplet de l'artiste principal et où sont ceux
des invités, pour toujours mettre la partie de l'artiste (et les transitions invité → artiste).

- paroles : LRCLIB (gratuit, horaires ligne par ligne) ;
- voix : Demucs sépare la voix, puis chaque ligne reçoit une « empreinte de voix » (MFCC) ;
  les sons SOLO de l'artiste donnent sa voix de référence ; dans les featurings, les lignes sont
  rangées en 2 groupes et le groupe le plus proche de la référence = l'artiste.
Résultat (privé) : data/analyses/<fichier>.json dans le dépôt de données. Les journaux (publics) ne
montrent que les horaires et le nom de celui qui rappe, jamais les paroles.

Usage : python -m musique.analyse_son --artiste genezio --nom Genezio \
          --sons "oh-mama=OH MAMA=R2,pull-up=PULL UP=Leto" --references "everyday=EVERYDAY,ge-du-deconner=GÉ DU DECONNER"
"""
from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

import numpy as np

from . import paroles
from .commun import DATA, ecrire

TRAVAIL = Path("travail_analyse")


def _telecharger(nom: str) -> Path:
    TRAVAIL.mkdir(exist_ok=True)
    f = TRAVAIL / nom
    if not f.exists():
        subprocess.run(["gh", "release", "download", "sons", "-p", nom, "-D", str(TRAVAIL), "--clobber"], check=True)
    return f


def _segments(lrc: Path | None, duree: float) -> list[dict]:
    """Lignes horodatées (LRCLIB) ; sinon des fenêtres de 4 s."""
    if lrc and lrc.suffix == ".lrc":
        lignes = [x for x in paroles.lire_paroles(lrc) if x["debut"] is not None]
        segs = []
        for i, x in enumerate(lignes):
            fin = lignes[i + 1]["debut"] if i + 1 < len(lignes) else min(duree, x["debut"] + 5)
            segs.append({"debut": round(x["debut"], 2), "fin": round(min(fin, x["debut"] + 8), 2), "texte": x["texte"]})
        return segs
    return [{"debut": float(t), "fin": float(min(t + 4, duree)), "texte": ""} for t in np.arange(0, duree - 1, 4)]


def _empreintes(voix: Path, segs: list[dict]) -> np.ndarray:
    import librosa
    y, sr = librosa.load(str(voix), sr=16000, mono=True)
    out = []
    for s in segs:
        a, b = int(s["debut"] * sr), int(s["fin"] * sr)
        bout = y[a:b]
        if len(bout) < sr * 0.5 or float(np.sqrt(np.mean(bout ** 2))) < 0.01:
            out.append(None)  # pas (ou presque pas) de voix
            continue
        # on ne garde que les moments où la voix est forte (moins de bruit de fond)
        m = librosa.feature.mfcc(y=bout, sr=sr, n_mfcc=20)
        e = librosa.feature.rms(y=bout)[0]
        k = e >= np.percentile(e, 40)
        m = m[:, k[: m.shape[1]]] if k.any() else m
        cent = librosa.feature.spectral_centroid(y=bout, sr=sr)[0]
        out.append(np.concatenate([m[1:].mean(axis=1), m[1:].std(axis=1), [np.median(cent) / 1000]]))
    return out


def analyser_un(fichier: str, titre: str, nom: str, invites: str, log=print) -> dict:
    audio = _telecharger(fichier)
    import librosa
    duree = float(librosa.get_duration(path=str(audio)))
    lrc = paroles.chercher_en_ligne(nom, titre, TRAVAIL / Path(fichier).stem, log=lambda m, *a: log(m))
    segs = _segments(lrc, duree)
    voix = paroles.separer_voix(audio, TRAVAIL / "demucs" / Path(fichier).stem) or audio
    return {"fichier": fichier, "titre": titre, "invites": invites, "duree": round(duree, 2),
            "paroles_source": (lrc.name if lrc else "aucune"), "segments": segs, "_emp": _empreintes(voix, segs)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--artiste", required=True)
    ap.add_argument("--nom", required=True)
    ap.add_argument("--sons", default="", help="cle=TITRE=invités, séparés par des virgules")
    ap.add_argument("--references", default="", help="sons SOLO de l'artiste : cle=TITRE, séparés par des virgules")
    a = ap.parse_args()

    def lister(txt):
        for x in [t for t in txt.split(",") if t.strip()]:
            p = [s.strip() for s in x.split("=")]
            yield p[0], p[1] if len(p) > 1 else p[0], p[2] if len(p) > 2 else ""

    res = {}
    for cle, titre, inv in list(lister(a.references)) + list(lister(a.sons)):
        print(f"▶ {titre}")
        res[cle] = analyser_un(f"{a.artiste}_{cle}.mp3", titre, a.nom, inv)
        res[cle]["reference"] = cle in [c for c, _, _ in lister(a.references)]

    # voix de référence de l'artiste = ses sons solo
    ref = [e for r in res.values() if r["reference"] for e in r["_emp"] if e is not None]
    tout = [e for r in res.values() for e in r["_emp"] if e is not None]
    moy, ecart = np.mean(tout, axis=0), np.std(tout, axis=0) + 1e-6
    centre = ((np.array(ref) - moy) / ecart).mean(axis=0) if ref else None

    dossier = DATA / "analyses"
    for cle, r in res.items():
        emp = r.pop("_emp")
        idx = [i for i, e in enumerate(emp) if e is not None]
        X = np.array([(emp[i] - moy) / ecart for i in idx]) if idx else np.zeros((0, 1))
        etiquette = {}
        if r["reference"] or not r["invites"] or len(idx) < 4:
            etiquette = {i: a.nom for i in idx}
        else:
            from sklearn.cluster import KMeans
            km = KMeans(n_clusters=2, n_init=20, random_state=0).fit(X)
            d = [np.linalg.norm(km.cluster_centers_[k] - centre) for k in range(2)]
            art = int(np.argmin(d))
            for j, i in enumerate(idx):
                etiquette[i] = a.nom if km.labels_[j] == art else (r["invites"] or "invité")
        for i, s in enumerate(r["segments"]):
            s["voix"] = etiquette.get(i, "—")
            if centre is not None and emp[i] is not None:
                s["distance_artiste"] = round(float(np.linalg.norm((emp[i] - moy) / ecart - centre)), 2)
        # parties (lignes qui se suivent avec la même voix)
        parties = []
        for s in r["segments"]:
            if s["voix"] == "—":
                continue
            if parties and parties[-1]["voix"] == s["voix"] and s["debut"] - parties[-1]["fin"] < 6:
                parties[-1]["fin"] = s["fin"]
                parties[-1]["lignes"] += 1
            else:
                parties.append({"voix": s["voix"], "debut": s["debut"], "fin": s["fin"], "lignes": 1})
        r["parties"] = parties
        ecrire(dossier / f"{a.artiste}_{cle}.json", r)
        # journal public : horaires + voix seulement
        print(f"\n■ {r['titre']} ({r['duree']:.0f} s, paroles : {r['paroles_source']})")
        for p in parties:
            print(f"   {int(p['debut'] // 60)}:{p['debut'] % 60:04.1f} → {int(p['fin'] // 60)}:{p['fin'] % 60:04.1f}"
                  f"  {p['voix']} ({p['lignes']} lignes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
