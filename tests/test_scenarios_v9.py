"""Scénarios P11 (29/12) qui n'avaient pas encore leur propre test : budget, fin de campagne, suspension, republication."""
import unittest
from datetime import datetime, timezone

from musique import agence, publier
from tests.test_agence import ARTISTES, MAINTENANT, campagne


def ev(c):
    return agence.evaluer(c, agence.regl({})["criteres"], {a["cle"]: a for a in ARTISTES}, MAINTENANT)["decision"]


class Budget(unittest.TestCase):
    def test_dix_euros_suffisent(self):
        self.assertEqual(ev(campagne("X", "ArtisteA", budget_restant=10)), "PARTICIPER")

    def test_budget_inconnu_attend(self):
        self.assertNotIn(ev(campagne("X", "ArtisteA", budget_restant=None)), ("PARTICIPER", "PRODUIRE"))

    def test_campagne_terminee_arretee(self):
        self.assertEqual(ev(campagne("X", "ArtisteA", statut="REJOINTE", statut_site="Terminée")), "ARRETER")
        self.assertEqual(ev(campagne("X", "ArtisteA", statut="REJOINTE", date_fin="2026-01-01")), "ARRETER")


class Suspension(unittest.TestCase):
    def test_modification_demandee_suspend(self):
        self.assertTrue(publier.suspendue({"a_refaire": {"demande_le": "2026-12-29", "fait": False}}))
        self.assertFalse(publier.suspendue({"a_refaire": {"demande_le": "2026-12-29", "fait": True}}))

    def test_contradiction_suspend_la_seule_video(self):
        self.assertTrue(publier.suspendue({"statut": "approuve", "verification_requise": "rejete → approuve"}))
        self.assertFalse(publier.suspendue({"statut": "approuve"}))


class PasDeRepublication(unittest.TestCase):
    def test_publiee_jamais_replanifiee(self):
        clips = [{"id": "a", "code": "M1", "artiste": "artistea", "video": {"type": "release"}}]
        dec = {"a": {"statut": "publie", "publie_le": "2026-12-20T18:00:00+00:00"}}
        cfg = {"fuseau": "Europe/Paris", "artistes": ARTISTES,
               "chaines": [{"nom": "@c", "actif": True, "heures": ["15:30"], "par_jour": 1}]}
        avant = dict(dec["a"])
        publier.planifier(cfg, clips, dec, datetime(2026, 12, 29, 3, tzinfo=timezone.utc))
        self.assertEqual(dec["a"], avant)
