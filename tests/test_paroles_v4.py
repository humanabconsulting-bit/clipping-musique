"""Paroles (V4 Codex, adaptée le 31/12) : bornes exactes, fichier abîmé jamais écrasé, texte gravé recomparé avant l'envoi."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from musique import controles, paroles_verifiees as pv

ACCORD = {"accord": True}


class TestParolesV4(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.f = Path(tmp.name) / "paroles.json"
        p = patch.object(pv, "FICHIER", self.f)
        p.start()
        self.addCleanup(p.stop)
        self.mots = [dict(debut=0, fin=.5, mot="alpha"), dict(debut=1, fin=1.5, mot="beta")]
        self.c = dict(paroles_cle="k", debut=10, fin=14, paroles_mots=[[0, "alpha"], [1, "beta"]], controle_paroles_v4=True)

    def garder(self):
        from musique import run
        run._garder_paroles({"prets": [{"paroles_auto": dict(cle="k", debut=10, origine="test", mots=self.mots)}]}, lambda *a: None)

    def test_correction_arrivee_pendant_le_montage(self):
        pv.corriger("k", 11, 14, [[0, "gamma"]])
        self.garder()
        e = pv._lecture_stricte()["k"]
        self.assertEqual([(w["mot"], w["statut"]) for w in e["mots"]], [("alpha", "auto"), ("gamma", "valide")])
        self.assertTrue(pv.motif(self.c))
        self.c["paroles_mots"][1][1] = "gamma"
        self.assertIsNone(pv.motif(self.c))

    def test_fichier_abime_jamais_ecrase(self):
        self.f.write_text("{")
        self.garder()
        self.assertEqual(self.f.read_text(), "{")
        self.assertTrue(pv.motif(self.c))

    def test_bornes_exactes(self):
        pv.corriger("k", 10, 13.8, [[0, "alpha"]])
        self.assertIsNone(pv.mots_valides("k", 10, 14))
        self.assertTrue(pv.mots_valides("k", 10, 13.8))

    def test_autre_version_audio(self):
        pv.corriger("k2", 10, 14, [[0, "gamma"]])
        self.assertIsNone(pv.motif(self.c))

    def test_correction_avant_envoi(self):
        self.assertFalse(controles.publiable(self.c, ACCORD, {}))
        pv.corriger("k", 10, 14, [[0, "gamma"]])
        self.assertTrue(controles.publiable(self.c, ACCORD, {}))
        self.assertFalse(controles.publiable(self.c, ACCORD, {"paroles_ok": True}))   # relues par le propriétaire
        del self.c["controle_paroles_v4"]                                               # réglage éteint : rien ne change
        self.assertFalse(controles.publiable(self.c, ACCORD, {}))

    def test_sans_preuve(self):
        self.assertTrue(pv.motif(dict(self.c, paroles_mots=[])))
        self.assertTrue(pv.motif(dict(self.c, paroles_source="paroles_verifiees")))


if __name__ == "__main__":
    unittest.main()
