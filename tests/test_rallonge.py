import unittest

from musique import rallonge as r


class Rallonge(unittest.TestCase):
    def test_quand_rallonger(self):
        self.assertTrue(r.a_rallonger(29, 30))
        self.assertTrue(r.a_rallonger(20, 30))          # 12 s à combler : encore possible
        self.assertFalse(r.a_rallonger(19, 30))         # trop court : il faut le son complet
        self.assertFalse(r.a_rallonger(35, 30))         # déjà assez long
        self.assertTrue(r.a_rallonger_ou_assez(35, 30))
        self.assertFalse(r.a_rallonger_ou_assez(15, 30))

    def test_mesures_sur_le_tempo(self):
        beats = [i * 0.5 for i in range(59)]             # 120 BPM, dernier temps à 29,0 s
        debut, coupe = r.mesures_a_reprendre(beats, 29.0, 3.0)
        self.assertEqual(coupe, 28.5)                     # dernier temps avant la fin
        self.assertAlmostEqual(coupe - debut, 4.0)        # 2 mesures entières (2 s chacune) pour couvrir 3 s
        self.assertIsNone(r.mesures_a_reprendre([1.0, 1.5], 29.0, 3.0))

    def test_choix_du_plan(self):
        plans = [{"nom": "court", "duree": 2, "palier": "hd", "luminosite": 0.2},
                 {"nom": "deja_vu", "duree": 10, "palier": "hd", "luminosite": 0.2, "orientation": "vertical"},
                 {"nom": "sombre", "duree": 10, "palier": "hd", "luminosite": 0.15, "orientation": "vertical"},
                 {"nom": "clair", "duree": 10, "palier": "hd", "luminosite": 0.9, "orientation": "vertical"},
                 {"nom": "flou", "duree": 10, "palier": "refuse", "luminosite": 0.15}]
        self.assertEqual(r.choisir_plan(plans, 0.16, {"deja_vu": 1}, 5)["nom"], "sombre")
        self.assertIsNone(r.choisir_plan(plans[:1], 0.16, {}, 5))


if __name__ == "__main__":
    unittest.main()
