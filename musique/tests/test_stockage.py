import unittest
from musique import stockage as S


class Tests(unittest.TestCase):
    def test_taille(self):
        self.assertEqual(S.taille_lisible(0), "0 o")
        self.assertEqual(S.taille_lisible(1536), "1.5 Ko")
        self.assertTrue(S.taille_lisible(5*1024**3).endswith("Go"))

    def test_conservation(self):
        self.assertEqual(S.conservation("publiee"), "protégée")
        self.assertEqual(S.conservation("refusee"), "archivage après 7 jours")
        self.assertEqual(S.conservation("reference"), "permanente")

    def test_doublons_par_empreinte_confirme(self):
        a = [{"nom": "x.mp4", "taille": 10, "digest": "sha256:aa"},
             {"nom": "y.mp4", "taille": 99, "digest": "sha256:aa"}]
        d = S.doublons_candidats(a)
        self.assertEqual(len(d), 1)
        self.assertEqual(d[0]["certitude"], "confirmé")
        self.assertEqual(d[0]["recuperable"], 99)

    def test_doublons_taille_seule_jamais_certain(self):
        # même nom+taille mais sans empreinte -> JAMAIS déclaré identique
        a = [{"nom": "x.mp4", "taille": 10}, {"nom": "x.mp4", "taille": 10}]
        d = S.doublons_candidats(a)
        self.assertEqual(d[0]["certitude"], "à confirmer par empreinte")

    def test_doublons_tailles_differentes_pas_doublon(self):
        a = [{"nom": "x.mp4", "taille": 10}, {"nom": "x.mp4", "taille": 11}]
        self.assertEqual(S.doublons_candidats(a), [])

    def test_croissance(self):
        clips = [{"cree_le": "2026-12-01"}, {"cree_le": "2026-12-31"}, {"cree_le": "2026-12-16"}]
        r = S.croissance_mensuelle(clips)
        self.assertGreater(r["videos_par_mois"], 0)
        self.assertEqual(r["fenetre_jours"], 30)


if __name__ == "__main__":
    unittest.main(verbosity=2)
