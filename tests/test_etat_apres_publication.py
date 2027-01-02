"""02/01 : l'état lu par l'application est recalculé après chaque passage de publication. Données fictives, aucun réseau."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from musique import exploitation, publier

MAINTENANT = datetime(2031, 2, 1, 17, 0, tzinfo=timezone.utc)
AVANT = {"maj": "2031-02-01T16:00:00+00:00", "videos": {"M9001": {"etat": "paroles"}}, "inventaire": True, "en_cours": 2,
         "liens": [{"code": "M9000", "etat": "campagne"}]}
BILAN = {"maj": MAINTENANT.isoformat(), "videos": {"M9001": {"etat": "planifie"}}, "inventaire": True}


class EtatApresPublication(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.f = Path(d.name) / "agence.json"
        self.ecrire({"exploitation": AVANT, "maj": "2031-02-01T16:00:00+00:00", "chef": {"x": 1}})
        for cible, nom, v in ((exploitation, "DATA", Path(d.name)), (exploitation, "unifie", lambda cfg: True)):
            p = patch.object(cible, nom, v)
            p.start()
            self.addCleanup(p.stop)

    def ecrire(self, x):
        self.f.write_text(json.dumps(x))

    def lu(self):
        return json.loads(self.f.read_text())

    def lancer(self, bilan):
        with patch.object(exploitation, "vue", return_value={"tableau": json.loads(json.dumps(bilan))}):
            return exploitation.rafraichir({}, [], {}, MAINTENANT)

    def test_la_decision_appliquee_se_voit_tout_de_suite(self):
        self.assertTrue(self.lancer(BILAN))
        e = self.lu()
        self.assertEqual(e["exploitation"]["videos"]["M9001"]["etat"], "planifie")
        self.assertEqual(e["exploitation"]["maj"], BILAN["maj"])
        self.assertEqual((e["exploitation"]["en_cours"], e["exploitation"]["liens"]), (2, AVANT["liens"]))     # rien n'est perdu
        self.assertEqual((e["maj"], e["chef"]), ("2031-02-01T16:00:00+00:00", {"x": 1}))       # dates du chef d'agence intactes

    def test_inventaire_incomplet_garde_l_ancien_etat(self):
        self.assertFalse(self.lancer({**BILAN, "inventaire": False}))
        self.assertEqual(self.lu()["exploitation"], AVANT)

    def test_toutes_les_commandes_rafraichissent_meme_en_echec(self):
        for args, nom in ((["maintenant", "M9001"], "maintenant_code"), (["remplacer", "M9001", "M9002"], "remplacer_code"),
                          (["annuler", "M9001"], "annuler_codes"), ([], "main"), (["planning"], "main")):
            with patch.object(publier, nom) as f, patch.object(publier, "rafraichir_etat") as r:
                publier.commande(args)
                self.assertEqual((f.call_count, r.call_count), (1, 1), args)
                f.side_effect = SystemExit("refus")
                with self.assertRaises(SystemExit):
                    publier.commande(args)
                self.assertEqual(r.call_count, 2, args)

    def test_une_panne_du_recalcul_ne_casse_rien(self):
        with patch.object(publier, "reglages", side_effect=ValueError):
            publier.rafraichir_etat()


if __name__ == "__main__":
    unittest.main()
