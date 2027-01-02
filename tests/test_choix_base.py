"""Mode `base` : l'ouverture choisie dans la vidéo de base n'est jamais remontrée, ni les images programmées ailleurs."""
from pathlib import Path

import pytest

from musique import banque, montage, run, visuels

SEGS = [(2.0 * k, 2.0 * k + 2, 1.0) for k in range(10)]       # passage 100 → 120 s, dix plans de 2 s


@pytest.fixture
def choisir(monkeypatch):
    monkeypatch.setattr(banque, "analyser", lambda s: {})
    monkeypatch.setattr(montage, "infos_video", lambda s: {"largeur": 1920, "hauteur": 1080})
    monkeypatch.setattr(run, "_plans_base_a_texte", lambda *a: set())
    monkeypatch.setattr(run, "_visuels_pour", lambda *a: [{"nom": "x.mp4"}])
    monkeypatch.setattr(run, "_plans_recents", lambda: {})
    monkeypatch.setattr(visuels, "filtrer_qualite", lambda p, *a: p)
    monkeypatch.setattr(run, "_choisir_libres", lambda plans, segs, *a: [
        {"nom": f"e{i}.mp4", "depart": 0.0, "duree": b - a, "origine": "generale"} for i, (a, b, _) in enumerate(segs)])

    def f(**k):
        c = {"code": "M0002", "artiste": "x", "titre_son": "y", "debut": 100.0}
        params = {"part_extraits": 0.1, **({"ouverture_a": k["ouverture"]} if k.get("ouverture") else {})}
        return run._choix_base(c, Path("clip.mp4"), SEGS, params, {}, {}, 720, lambda *a: None, faits=[], autres=k.get("autres"), emp={})
    return f


def _base(choix, a, b):
    return [p for p in choix if p["nom"] == "clip.mp4" and p["depart"] < b and a < p["depart"] + p["duree"]]


def test_ouverture_a_cheval_sur_plusieurs_plans_jamais_remontree(choisir):
    choix = choisir(ouverture="clip.mp4@107.0")                 # touche les plans 106–108 et 108–110, qui se suivent
    assert not _base(choix[1:], 107.0, 109.0) and len(choix) == 10


def test_extraits_jamais_de_suite_sans_ouverture_choisie(choisir):
    ext = [i for i, p in enumerate(choisir()) if p["nom"] != "clip.mp4"]
    assert all(b - a > 1 for a, b in zip(ext, ext[1:]))


def test_images_programmees_sur_un_autre_compte_remplacees(choisir):
    autre = {"prevu": "2027-01-02T17:30:00+00:00", "extraits": [{"i": 0, "source": "clip.mp4", "a": 112.0, "b": 114.0}]}
    assert not _base(choisir(autres=[autre]), 112.1, 113.9)
    assert _base(choisir(autres=[dict(autre, prevu=None)]), 112.1, 113.9)     # pas programmée : rien à éviter
