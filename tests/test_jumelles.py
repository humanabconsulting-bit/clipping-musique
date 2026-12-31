import unittest

from musique import registre as r


def f(code, compte, morceau, sources, prevu="2027-01-02T14:00:00+00:00"):
    return {"code": code, "compte": compte, "artiste": "x", "morceau": morceau, "son": morceau, "prevu": prevu, "debut": 0, "fin": 40,
            "extraits": [{"i": i, "source": s, "a": 0, "b": 2} for i, s in enumerate(sources)]}


class Jumelles(unittest.TestCase):
    def test_meme_compte_seulement_si_presque_identiques(self):
        a = f("M0212", "b4", "megane", "abcdefgh")
        for sources, n in (("abcdezyx", 1), ("abczyxwv", 0)):
            x = f("M0220", "b4", "everyday", sources)
            self.assertEqual(len(r.du_jour(x, "2027-01-02", {"M0212": a})), n, sources)
            self.assertEqual(r.du_jour(x, "2027-01-03", {"M0212": a}), [])

    def test_autre_compte_regle_inchangee(self):
        a = f("M0212", "b1", "megane", "abcdefgh")
        self.assertEqual(r.du_jour(f("M0220", "b4", "everyday", "abcdefgh"), "2027-01-02", {"M0212": a}), [])
        self.assertTrue(r.du_jour(f("M0220", "b4", "megane", "abcdefgh"), "2027-01-02", {"M0212": a}))


if __name__ == "__main__":
    unittest.main()
