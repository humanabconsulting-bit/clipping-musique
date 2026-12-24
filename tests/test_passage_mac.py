import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from agent import base, taches, suivi_montage


class PassageMac(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        (d/"data").mkdir()
        self.path = d/"file.db"
        self.db = base.Base(self.path)
        self.addCleanup(self.db.c.close)
        self.db.ajouter("monter","fictif",{"artiste":"azur","source":"fictif.wav"})
        self.ctx = SimpleNamespace(base=self.db, reel=True, donnees=d,
            cfg={"github_code":"test/code","github_donnees":"test/prive"},
            gh=Mock(), mettre_a_jour=Mock())
        self.ctx.lancer_montage = lambda p: suivi_montage.suivre(self.ctx,p)
        self.f = d/"data/passages.json"
        self.f.write_text(json.dumps([{"id":"43","codes":["M9999"]},{"id":"42","codes":["M0001"]}]))
        self.ok = dict(id=42, path=".github/workflows/musique.yml", status="completed", conclusion="success")
        self.reponse = json.dumps({"workflow_run_id":42})

    def tour(self):
        return taches.executer(self.ctx, dict(self.ctx.base.prochaine()))

    def test_interruption(self):
        self.ctx.gh.side_effect = [self.reponse,json.dumps(dict(self.ok,status="queued")),json.dumps(self.ok)]
        self.assertEqual(self.tour(), "attente")
        self.assertIsNone(self.db.prochaine())
        self.assertEqual(self.db.liste()[0]["essais"], 0)
        self.db.c.execute("UPDATE taches SET prochain=NULL")
        self.ctx.base = base.Base(self.path)
        self.addCleanup(self.ctx.base.c.close)
        self.assertEqual(self.tour(),"faite")
        self.assertEqual(self.db.prochaine()["cle"],"salle:M0001")
        self.assertIsNone(self.db.prochaine())
        self.assertEqual(sum("POST" in c.args for c in self.ctx.gh.call_args_list),1)

    def test_incertain(self):
        self.ctx.gh.side_effect = TimeoutError("ne pas afficher")
        self.assertEqual(self.tour(),"abandon")
        self.db.relancer(1)
        self.assertEqual(self.tour(),"abandon")
        self.ctx.gh.assert_called_once()
        self.assertNotIn("ne pas afficher",self.db.liste()[0]["erreur"])

    def test_autre_passage(self):
        self.ctx.gh.side_effect = [self.reponse,json.dumps(dict(self.ok,id=43))]
        self.assertEqual(self.tour(),"abandon")
        self.ctx.mettre_a_jour.assert_not_called()

    def test_doublon(self):
        self.f.write_text("[]")
        steps = [{"name":"Vérifier les montages récents","conclusion":"success"},
                 {"name":"1. Analyse du morceau","conclusion":"skipped"}]
        self.ctx.gh.side_effect = [self.reponse,json.dumps(self.ok),json.dumps({"jobs":[{"steps":steps}]})]
        self.assertEqual(self.tour(),"faite")
        self.assertIsNone(self.db.prochaine())

    def test_echec(self):
        self.ctx.gh.side_effect = [self.reponse,json.dumps(dict(self.ok,conclusion="failure"))]
        self.assertEqual(self.tour(),"abandon")
        self.assertIsNone(self.db.prochaine())
