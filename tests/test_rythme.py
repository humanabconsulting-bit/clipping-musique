"""Tests de l'étape 7 (rythme avancé). Lancer : python3 -m unittest tests/test_rythme.py
Données de synthèse uniquement."""
import unittest

import numpy as np

from musique import analyse_audio, montage_beat


def analyse(force, drop=None, tempo=120):
    n = len(force)
    return {"duree": n * 60 / tempo, "tempo": tempo, "beats": [i * 60 / tempo for i in range(n)], "phase_mesure": 0,
            "energie": list(force), "drop": list(drop if drop is not None else [0] * n)}


class Drops(unittest.TestCase):
    def test_un_drop_par_montee_sur_un_premier_temps(self):
        force = np.array([0.2] * 37 + [0.9] * 60 + [0.3] * 40 + [0.95] * 60)
        d = analyse_audio.detecter_drops(force)
        pics = [i for i, x in enumerate(d) if x > 0]
        self.assertEqual(len(pics), 2)                         # avant : des dizaines de temps « drop »
        self.assertTrue(all(i % 4 == 0 for i in pics))         # calés sur un 1er temps
        self.assertTrue(all(abs(i - v) <= 2 for i, v in zip(pics, [37, 137])))

    def test_pas_de_drop_sans_vraie_montee(self):
        rng = np.random.default_rng(0)
        self.assertEqual(analyse_audio.detecter_drops(0.5 + 0.03 * rng.standard_normal(300)).max(), 0)


class Coupes(unittest.TestCase):
    def test_coupe_pile_sur_le_drop_et_rafale(self):
        n = 120
        force = [0.3] * 42 + [0.9] * 78
        drop = [0.0] * n
        drop[44] = 1.0                                          # drop au temps 44 = 22 s
        segs = montage_beat.coupes(analyse(force, drop), 10.0, 40.0)
        self.assertTrue(any(abs(a - 12.0) < 0.01 for a, _, _ in segs))   # une coupe pile à 22 s
        courts = [b - a for a, b, _ in segs if 12.0 - 0.01 <= a < 16.0]
        self.assertEqual(len(courts), 4)                        # rafale : 4 demi-mesures après le drop
        self.assertTrue(all(c >= montage_beat.RAFALE_MIN for c in courts))
        self.assertAlmostEqual(segs[-1][1], 30.0, places=2)     # continu jusqu'à la fin
        for (a, b, _), (c, _, _) in zip(segs, segs[1:]):
            self.assertAlmostEqual(b, c, places=3)

    def test_pas_de_rafale_si_calme(self):
        n = 120
        drop = [0.0] * n
        drop[44] = 1.0
        segs = montage_beat.coupes(analyse([0.3] * n, drop), 10.0, 40.0)
        self.assertFalse(any(b - a < 1.5 for a, b, _ in segs))

    def test_dernier_plan_jamais_minuscule(self):
        segs = montage_beat.coupes(analyse([0.5] * 120), 10.0, 30.4)
        self.assertGreaterEqual(segs[-1][1] - segs[-1][0], 1.0)


if __name__ == "__main__":
    unittest.main()
