import unittest
from musique import visuels, variantes


def plan(n, d):
    return {"nom":n, "duree":d, "origine":"banque"}


class PlansStricts(unittest.TestCase):
    def test_interdit(self):
        with self.assertRaises(visuels.VisuelsRefuses):
            visuels.choisir_plans([plan("a",5)], [(0,2,.5)],"x",ouvertures_interdites={"a":[0]})

    def test_recent_reste_possible(self):
        choix=visuels.choisir_plans([plan("a",5), plan("b",2)],[(0,2,.5)],"x",
                                    recents={"b":200},ouvertures_interdites={"a":[0]})
        self.assertEqual(choix[0]["nom"],"b")

    def test_epuise(self):
        with self.assertRaises(visuels.VisuelsRefuses):
            visuels.choisir_plans([plan("a",3)], [(0,2,.5),(2,4,.5)],"x")

    def test_trop_court(self):
        self.assertIsNone(variantes.depart_libre(1.9,2,[],0))

    def test_fenetre_etroite(self):
        d=variantes.depart_libre(100,2,[(0,3.54),(5.96,100)],0)
        self.assertIsNotNone(d)
        self.assertFalse(variantes.chevauche([(0,3.54),(5.96,100)],d,2))

    def test_compacter(self):
        for i in range(25):
            choix=visuels.choisir_plans([plan("a",4.21)],[(0,2,.5),(2,4,.5)],str(i))
            x,y=sorted(p["depart"] for p in choix)
            self.assertGreaterEqual(y-x,2.2)
            self.assertLessEqual(y+2,4.21)

    def test_reserver_plan_long(self):
        for i in range(25):
            choix=visuels.choisir_plans([plan("long",4),plan("court",2)],[(0,2,.5),(2,6,.5)],str(i))
            self.assertEqual([x["nom"] for x in choix],["court","long"])
