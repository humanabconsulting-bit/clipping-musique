"""31/12 : premier passage réel du chef V2 = montages lancés puis plantage à l'enregistrement (dates brutes dans le journal).
Ici, le passage est fait EN ÉCRITURE et son état est vraiment enregistré puis relu : aucun montage ne peut être oublié."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from musique import agence, chef, commun
from tests import test_chantier1 as f


class Enregistrement(unittest.TestCase):
    def passage(self, etat, lances):
        clips = [f.clip(1, f.B)]
        c, camps, dec, _, _ = f.monde(clips, {"M0001": {"statut": "attente"}})
        c["agence"].update(actif=True, production_auto=True)
        lots = {"sons": ["a_morceau.mp3"], "clips": ["M0001.mp4"], "banque-a": [f"v{i}.mp4" for i in range(5)]}
        con = {n: {"ok": True, "etat": "ok", "le": f.T.isoformat()} for n in (f.A, f.B)}
        vrai_lire = commun.lire
        with patch.object(commun, "lire", lambda p, d=None: con if Path(p).name == "comptes_buffer.json" else vrai_lire(p, d)):
            return agence.cycle(c, camps, clips, dec, etat, ["a_morceau.mp3"], f.T, ecrire=True,
                                lancer_montage=lambda j: lances.append(j) or 1000 + len(lances), assets=lots,
                                banque={"banque-a": {f"v{i}.mp4": {"duree": 100} for i in range(5)}})

    def test_etat_du_chef_enregistre_et_montages_retenus(self):
        etat, lances = {"version": 1}, []
        self.passage(etat, lances)
        self.assertTrue(lances)
        self.assertTrue(etat["chef"]["planning"])
        with tempfile.TemporaryDirectory() as t:
            json.dumps(etat)                          # sans aucune aide : l'état ne contient que du texte et des nombres
            commun.ecrire(Path(t) / "agence.json", etat)
            relu = json.loads((Path(t) / "agence.json").read_text())
        self.assertEqual({j["demande"] for j in lances}, set(relu["demandes_lancees"]))
        self.assertTrue(relu["en_cours"])
        suite = []
        self.passage(relu, suite)                     # passage suivant : ce qui est déjà en cours n'est pas relancé
        self.assertFalse({j["demande"] for j in suite} & {j["demande"] for j in lances})

    def test_date_oubliee_enregistree_en_texte(self):
        with tempfile.TemporaryDirectory() as t:
            commun.ecrire(Path(t) / "x.json", {"le": f.T})
            self.assertEqual(json.loads((Path(t) / "x.json").read_text())["le"], f.T.isoformat())
            with self.assertRaises(TypeError):
                commun.ecrire(Path(t) / "y.json", {"x": object()})
            self.assertFalse((Path(t) / "y.json").exists())


if __name__ == "__main__":
    unittest.main()
