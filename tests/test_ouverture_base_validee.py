"""02/01 — quand la banque de l'artiste n'a rien, le montage essaie les moments de la base validés par le propriétaire."""
import pytest

from musique import ouverture, run

F = "base.mp4"


def fen(t, taille=0.3, seul=True, net=True):
    return {"depart": t, "taille": taille, "net": net, "seul": seul, "de_face": True, "gros_plan": True, "note": taille, "centre": 0.5}


@pytest.fixture
def essayer(monkeypatch):
    def f(fenetres, sures, dedans=None, corriges=None, tous=(), empreintes=None, nom=F):
        monkeypatch.setattr(run.montage, "infos_video", lambda p: {"duree": 200.0})
        monkeypatch.setattr(ouverture, "fenetres", lambda a, d, mn=0.0, mx=None: list(fenetres))
        monkeypatch.setattr(run.variantes, "empreinte_source", lambda ch, t, c=None: (empreintes or {}).get(t, "0" * 16))
        seul = lambda p, t: any(a - 2 <= t <= b + 2 for a, b in sures.get(p["nom"], []))  # noqa: E731
        choix = [{"nom": "x.mp4", "origine": "generale", "plan": {"chemin": "x"}, "depart": 0, "duree": 1.3},
                 {"nom": nom, "origine": "base", "plan": {"chemin": "b"}, "depart": 30, "duree": 2}]
        return run._ouverture_base_validee({}, choix, 1.3, {F: {"version": ouverture.VERSION}}, sures, corriges or {}, dedans or {},
                                           list(tous), seul, None, 0.2, lambda *a: None)
    return f


def test_moment_valide_repris_et_confirme(essayer):
    r = essayer([fen(50, 0.6), fen(99.5)], {F: [(99, 100.5)]})
    assert (r["depart"], r["origine"], r["ouverture"]["identite"], r["ouverture"]["a_verifier"]) == (99.5, "base", "confirmee", False)


def test_jamais_un_moment_non_valide(essayer):
    assert essayer([fen(50, 0.6)], {F: [(99, 100.5)]}) is None
    assert essayer([fen(99.5)], {}) is None


@pytest.mark.parametrize("k", [{"dedans": {F: [(97.0, 104.0)]}}, {"corriges": {F: [(99.0, 100.0)]}},
                               {"tous": [{"empreinte": {"debut": "0" * 16}}]}])
def test_deja_utilise_refuse_ou_meme_image(essayer, k):
    assert essayer([fen(99.5)], {F: [(99, 100.5)]}, **k) is None


@pytest.mark.parametrize("f", [fen(99.5, seul=False), fen(99.5, net=False), fen(99.5, taille=0.1)])
def test_visage_insuffisant_jamais_force(essayer, f):
    assert essayer([f], {F: [(99, 100.5)]}) is None
