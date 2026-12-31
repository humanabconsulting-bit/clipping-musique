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
    def passage(self, etat, lances, nouvelles=()):
        clips = [f.clip(1, f.B), *nouvelles]
        c, camps, dec, _, _ = f.monde(clips, {"M0001": {"statut": "attente"}})
        for x in nouvelles:
            dec.pop(x["id"])
        c["agence"].update(actif=True, production_auto=True)
        lots = {"sons": ["a_morceau.mp3"], "clips": [x["video"]["nom"] for x in clips], "banque-a": [f"v{i}.mp4" for i in range(5)]}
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

    def livrer(self, lances, **k):
        """Les vidéos demandées arrivent, comme après un vrai montage : aucune campagne notée, `demande` conservée."""
        out, n = [], 100
        for j in lances:
            for _ in range(j["nb"]):
                n += 1
                out.append(f.clip(n, j["compte"], debut=n * 40.0, demande=j["demande"], traite_le="2031-02-01T09:00:00+00:00", **k))
        return out

    def suivant(self, k):
        etat, lances = {"version": 1}, []
        self.passage(etat, lances)
        nouvelles, etat["en_cours"], suite = self.livrer(lances, **k), {}, []
        self.passage(etat, suite, nouvelles)
        return etat, lances, nouvelles, suite

    def test_videos_livrees_paroles_a_relire_jamais_refaites(self):
        etat, lances, nouvelles, suite = self.suivant({"paroles_a_verifier": True})
        self.assertFalse({j["demande"] for j in suite} & {j["demande"] for j in lances})
        self.assertLessEqual(sum(j["nb"] for j in lances + suite), 18)
        self.assertEqual(sum(b["a_relire"] for b in etat["chef"]["besoins"].values()), len(nouvelles))
        self.assertTrue(any(x["type"] == "paroles" for x in etat["chef"]["alertes"]))
        self.assertFalse({x["code"] for x in etat["chef"]["planning"]} & {c["code"] for c in nouvelles})

    def test_videos_livrees_comptees_des_leur_arrivee(self):
        etat, lances, nouvelles, suite = self.suivant({})
        self.assertFalse({j["demande"] for j in suite} & {j["demande"] for j in lances})
        self.assertEqual({etat["exploitation"]["videos"][c["code"]]["etat"] for c in nouvelles}, {"examiner"})

    def test_demande_deja_livree(self):
        j = {"campagne": "c", "titre": "Morceau", "compte": f.A, "nb": 2, "deja": 0}
        c = [{"code": x, "demande": agence.identifiant_demande(j)} for x in ("M1", "M2")]
        self.assertTrue(agence.deja_livree(j, c, {"M1": {"etat": "paroles"}, "M2": {"etat": "examiner"}}))
        self.assertFalse(agence.deja_livree(j, c, {"M1": {"etat": "opposition"}, "M2": {"etat": "examiner"}}))

    def test_date_oubliee_enregistree_en_texte(self):
        with tempfile.TemporaryDirectory() as t:
            commun.ecrire(Path(t) / "x.json", {"le": f.T})
            self.assertEqual(json.loads((Path(t) / "x.json").read_text())["le"], f.T.isoformat())
            with self.assertRaises(TypeError):
                commun.ecrire(Path(t) / "y.json", {"x": object()})
            self.assertFalse((Path(t) / "y.json").exists())


if __name__ == "__main__":
    unittest.main()
