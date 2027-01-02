"""02/01 — interrupteurs séparés : importation Drive, recherche de campagnes, collecte des statistiques."""
import json
from unittest.mock import patch

import pytest

from musique import agence, drive, suspensions


def poser(d, **c):
    (d / "suspensions.json").write_text(json.dumps({"composants": {k: {"suspendu": v} for k, v in c.items()}}))


def test_seul_un_arret_explicite_compte(tmp_path):
    assert suspensions.facultatifs(tmp_path) == set()
    poser(tmp_path, drive=True, campagnes=False)
    assert suspensions.facultatifs(tmp_path) == {"drive"}
    assert suspensions.charger(tmp_path) == set()                    # les arrêts d'urgence ne changent pas
    poser(tmp_path, ensemble=True)
    assert suspensions.facultatifs(tmp_path) == set() and suspensions.charger(tmp_path) == set(suspensions.COMPOSANTS)
    (tmp_path / "suspensions.json").write_text("{cassé")
    assert suspensions.facultatifs(tmp_path) == set()


@pytest.mark.parametrize("arret, lu", [(True, False), (False, True)])
def test_l_importation_drive_s_arrete_seule(tmp_path, monkeypatch, capsys, arret, lu):
    monkeypatch.setattr(drive, "DATA", tmp_path)
    monkeypatch.setattr(drive, "reglages", lambda: {"drive": {"actif": True, "racine": "r"}})
    poser(tmp_path, drive=arret)
    with patch.object(drive.Drive, "depuis_env", return_value=None) as d:
        assert drive.main([]) == 0
    assert d.called is lu
    assert ("Importation Drive suspendue" in capsys.readouterr().out) is arret


def test_la_preuve_dit_ce_que_le_moteur_a_vu(tmp_path, monkeypatch):
    monkeypatch.setattr("musique.commun.DATA", tmp_path)
    poser(tmp_path, statistiques=True, production=True)
    a = agence.regl({}, [{"action": "suspendre_composant", "cible": "production"}])
    v = agence.arrets_vus(a, "2027-01-02T15:00:00+00:00", "production")
    assert v["composants"] == ["production"] and v["facultatifs"] == ["statistiques"]
