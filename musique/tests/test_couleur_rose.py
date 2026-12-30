"""Profil CALLIGRAPHIE_ROSE_M0176_MASTER : contrôle colorimétrique du cœur des lettres après export."""
import unittest
from musique import controle_typo as ct
from musique import texte


class TestCouleurRose(unittest.TestCase):
    def test_master_sature(self):
        # la couleur d'entrée n'est plus le pâle #FFB6D5
        self.assertEqual(texte.CALLI_ROSE_MASTER, "#FF5CB6")
        self.assertEqual(texte.COULEURS_CALLI[0], texte.CALLI_ROSE_MASTER)
        self.assertEqual(texte.COULEURS_CALLI[1], "#DA76A2")   # halo inchangé

    def test_m0176_conforme(self):
        ok, _ = ct.conforme_rose((252, 111, 178))
        self.assertTrue(ok)

    def test_m0105_rejete(self):
        ok, motif = ct.conforme_rose((255, 190, 213))
        self.assertFalse(ok)
        self.assertIn("pâle", motif)

    def test_police_absente_bloque(self):
        ok, _ = ct.conforme_rose(None)
        self.assertFalse(ok)

    def test_mesure_coeur(self):
        # image factice 20x20 : bande centrale rose vif
        W = H = 20
        rose = (255, 111, 182)
        grid = [[(10, 10, 10)] * W for _ in range(H)]
        for y in range(int(H*0.40), int(H*0.60)):
            for x in range(W):
                grid[y][x] = rose
        px = type("P", (), {"__getitem__": staticmethod(lambda xy: grid[xy[1]][xy[0]])})()
        c = ct.couleur_coeur(px, W, H)
        self.assertIsNotNone(c)
        self.assertTrue(ct.conforme_rose(c)[0])


if __name__ == "__main__":
    unittest.main()
