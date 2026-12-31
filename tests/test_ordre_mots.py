import unittest

from musique import calage


class Ordre(unittest.TestCase):
    def test_fin_de_ligne_et_ligne_suivante_jamais_melangees(self):
        """M0222 : « affaires Billets everyday violets » au lieu de « affaires everyday Billets violets »."""
        lignes = [{"debut": 26.5, "texte": "On fait tourner les affaires everyday"}, {"debut": 28.21, "texte": "Billets violets billets verts everyday"}]
        entendus = [{"debut": a, "fin": b, "mot": m} for a, b, m in (
            (27.32, 27.5, "fait"), (27.5, 27.8, "tourner"), (27.8, 28.0, "les"), (28.0, 28.3, "affaires"), (28.3, 28.68, "évident"),
            (28.68, 29.38, "Pieds"), (29.38, 29.66, "violets,"), (29.98, 30.12, "vers"), (30.12, 30.48, "évident"))]
        r = calage.caler_sur_lignes(lignes, entendus, 34.6, 0.0, 0.0)
        self.assertEqual([w["mot"] for w in r], " ".join(x["texte"] for x in lignes).split())
        t = [w["debut"] for w in r]
        self.assertEqual(t, sorted(t))
        self.assertEqual({w["mot"]: w["debut"] for w in r}["violets"], 29.38)      # les mots entendus ne bougent pas

    def test_repere_double_et_texte_deja_ordonne(self):
        m = lambda mot, a, e=True: {"mot": mot, "debut": a, "fin": a + 0.2, "entendu": e}  # noqa: E731
        bon = [m("a", 1), m("b", 2, False), m("c", 3)]
        self.assertIs(calage._ordonner(bon), bon)
        r = calage._ordonner([m("a", 1), m("b", 5), m("c", 2), m("d", 3), m("e", 2.5, False), m("f", 6)])
        self.assertEqual([w["mot"] for w in sorted(r, key=lambda w: w["debut"])], list("abcdef"))


if __name__ == "__main__":
    unittest.main()
