import unittest

from musique import variantes


class Lignee(unittest.TestCase):
    def test_toutes_les_versions_remplacees(self):
        clips = [{"code": "M1"}, {"code": "M2", "corrige_de": "M1"}, {"code": "M3"}, {"code": "M4", "corrige_de": "M5"}, {"code": "M5", "corrige_de": "M4"}]
        self.assertEqual(variantes.lignee({"corrige_de": "M2"}, clips), {"M1", "M2"})
        self.assertEqual(variantes.lignee({}, clips), set())
        self.assertEqual(variantes.lignee({"corrige_de": "M4"}, clips), {"M4", "M5"})     # boucle : s'arrête


if __name__ == "__main__":
    unittest.main()
