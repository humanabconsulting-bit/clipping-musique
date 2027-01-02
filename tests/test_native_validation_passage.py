"""Une vidéo native dans le stock ne fait jamais échouer le passage de validation automatique des autres vidéos."""
from musique import validation


def _passage(monkeypatch, natif):
    autre = {"niveau": "vert", "motifs": [], "avertissements": [], "ouverture": "choisie", "preuves": {}}
    monkeypatch.setattr(validation, "niveau", lambda c, *a, **k: dict(natif if c["code"] == "M0001" else autre))
    monkeypatch.setattr(validation, "autorise", lambda *a, **k: True)
    clips = [{"code": "M0001", "id": "a", "mode": "native"}, {"code": "M0002", "id": "b"}]
    d = {"a": {}, "b": {}}
    tab = {"videos": {c["code"]: {"etat": "examiner", "compte": "@x"} for c in clips}}
    return validation.passer({}, clips, d, {}, tab, "2027-01-02T12:00:00+00:00", choix={}), d


def test_native_sans_champ_ouverture(monkeypatch):
    r, d = _passage(monkeypatch, {"niveau": "orange", "motifs": [], "avertissements": ["a"], "preuves": {}})
    assert set(r["validees"]) == {"M0001", "M0002"} and d["b"]["validation_auto"]["ouverture"] == "choisie"


def test_native_rouge_jamais_validee(monkeypatch):
    r, d = _passage(monkeypatch, {"niveau": "rouge", "motifs": ["défaut"], "avertissements": [], "preuves": {}})
    assert r["validees"] == ["M0002"] and d["a"].get("statut") is None
