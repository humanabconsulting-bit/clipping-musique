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

    def test_negatifs_decor(self):
        # fonds/couleurs du décor qui NE DOIVENT PAS passer pour du rose M0176
        for name, rgb in [("corail", (240, 111, 112)), ("rouge", (220, 40, 40)),
                          ("coucher_soleil", (255, 140, 60)), ("neon_pale", (255, 200, 220)),
                          ("orange_A6", (255, 77, 0)), ("blanc", (250, 250, 250))]:
            with self.subTest(name=name):
                self.assertFalse(ct.conforme_rose(rgb)[0], f"{name} ne doit pas être conforme")

    def test_image_sans_paroles_bloque(self):
        # image pleine de décor rouge/corail, aucune lettre -> couleur_coeur None -> bloqué
        W = H = 24
        grid = [[(230, 90, 70)] * W for _ in range(H)]   # coucher de soleil, pas de texte
        px = type("P", (), {"__getitem__": staticmethod(lambda xy: grid[xy[1]][xy[0]])})()
        # sans masque, le filtre rose strict (b-g>=15) écarte le corail (b<g) -> None
        self.assertIsNone(ct.couleur_coeur(px, W, H))
        self.assertFalse(ct.conforme_rose(None)[0])

    def test_masque_exclut_decor(self):
        # décor rouge vif + lettres roses ; le masque isole les lettres -> conforme
        W = H = 40
        rouge, rose = (240, 30, 30), (255, 111, 182)
        img = [[rouge] * W for _ in range(H)]
        msk = [[0] * W for _ in range(H)]
        for y in range(16, 24):
            for x in range(10, 30):
                img[y][x] = rose; msk[y][x] = 255
        pxi = type("P", (), {"__getitem__": staticmethod(lambda xy: img[xy[1]][xy[0]])})()
        pxm = type("M", (), {"__getitem__": staticmethod(lambda xy: msk[xy[1]][xy[0]])})()
        c = ct.couleur_coeur(pxi, W, H, masque=pxm)
        self.assertIsNotNone(c)
        self.assertTrue(ct.conforme_rose(c)[0])


if __name__ == "__main__":
    unittest.main()
