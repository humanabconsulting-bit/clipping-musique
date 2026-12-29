import unittest
from musique.bibliotheque import a_visiter

class Bibliotheque(unittest.TestCase):
    def visite(self,budget,ev=None,**kw):
        c=dict(statut="REJOINTE",budget_restant=budget,**kw)
        return a_visiter({"f":c},{"f":{"decision":"PRODUIRE",**(ev or {})}},{},{},"2030-01-01")
    def test_petit_budget(self):
        for montant in (0.01,49.99,50,99,100):
            self.assertEqual(self.visite(montant),["f"])
    def test_non_confirme(self):
        self.assertFalse(self.visite(50,budget_a_confirmer=True))
        self.assertFalse(self.visite(50,{"statut_production":"EN_ATTENTE_BUDGET"}))
        for montant in (None,False,0,-1,"50",float('nan')):
            self.assertFalse(self.visite(montant))
