"""Passage forcé recalé sur le TEMPS : des extraits placés bout à bout ne se recouvrent jamais (registre anti-doublon)."""
import sys

import pytest

from musique import passages, run

B = [round(0.5 * i, 3) for i in range(200)]
A = {"beats": B, "duree": 100.0, "energie": [0.5] * 200, "drop": [0.0] * 200, "mesures": B[::4]}


def test_mesure_par_defaut_temps_sur_demande():
    p = passages.passage_force(10.6, 41.1, A)
    assert (p["debut"] - passages.mesures(A)[0]) % 2 == 0                       # règle d'avant, inchangée
    p = passages.passage_force(10.6, 41.1, A, sur_temps=True)
    q = passages.passage_force(41.1, 71.6, A, sur_temps=True)
    assert (p["debut"], p["fin"]) == (10.5, 41.0) and q["debut"] == p["fin"]


def test_option_de_lancement(monkeypatch):
    vu = {}

    def stop(params):
        vu.update(params)
        raise SystemExit(0)
    monkeypatch.setattr(run, "etape_recherche", stop)
    monkeypatch.setattr(sys, "argv", ["run", "--mode", "base", "--source", "x.mp4", "--artiste", "a", "--sur-temps", "recherche"])
    with pytest.raises(SystemExit):
        run.main()
    assert vu["sur_temps"] is True
