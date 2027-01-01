"""01/01 : l'écriture orange A6 affiche les mots courants en BLANC ; ils comptent comme des paroles visibles (M0232, M0236)."""
import unittest

import numpy as np

from musique.controle_export import mot_visible


class Orange(unittest.TestCase):
    def image(self, lettres=False, tache=False):
        i = np.full((384, 540, 3), 30)
        if lettres:
            for x in range(200, 330, 12):
                i[185:200, x:x + 5] = 250
        if tache:
            i[150:225, 110:300] = 250
        return i

    def test_mot_blanc(self):
        self.assertTrue(mot_visible(self.image(lettres=True), "neon_rouge"))

    def test_fond_seul(self):
        self.assertFalse(mot_visible(self.image(), "neon_rouge"))
        self.assertFalse(mot_visible(self.image(tache=True), "neon_rouge"))

    def test_rose_inchange(self):
        self.assertFalse(mot_visible(self.image(lettres=True), "calligraphie_rose"))


if __name__ == "__main__":
    unittest.main()
