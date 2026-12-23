"""Centre de contrôle : lecture des données, ordres et page servie en local (127.0.0.1)."""
import json
import shutil
import tempfile
import threading
import unittest
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from agent import base as agent_base
from agent import centre, interface


class Centre(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "data").mkdir()
        (self.d / "config").mkdir()
        (self.d / "config" / "reglages.json").write_text(json.dumps({
            "publication_auto": True, "chaines": [{"nom": "@c1", "actif": True, "par_jour": 3, "heures": ["15:30"]}],
            "agence": {"actif": False}}))
        (self.d / "data" / "campagnes.json").write_text(json.dumps({"campagnes": {
            "a": {"titre": "ARTISTEA - MINUIT", "statut": "REJOINTE", "brief": "<script>x</script>",
                  "remuneration": {"montant": 0.6, "pour_vues": 1000}, "budget_restant": 700, "date_fin": "2027-01-10"},
            "b": {"titre": "NOUVELLE", "statut": "DECOUVERTE"}}}))
        (self.d / "data" / "clips.json").write_text(json.dumps([
            {"id": "i1", "code": "M1", "artiste": "artistea", "titre_son": "Minuit", "duree": 22},
            {"id": "i2", "code": "M2", "artiste": "artistea", "titre_son": "Minuit", "duree": 25}]))
        (self.d / "data" / "decisions.json").write_text(json.dumps({
            "i1": {"statut": "approuve", "prevu_le": "2026-12-24T14:30:00+00:00", "chaine": "@c1", "campagne": "a"}}))
        (self.d / "data" / "agence.json").write_text(json.dumps({"evaluations": {"a": {"decision": "PRODUIRE", "motifs": []}}}))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_donnees_et_html_echappe(self):
        d = centre.donnees(self.d, datetime(2026, 12, 23, 20, 0, tzinfo=timezone.utc))
        self.assertEqual([c["id"] for c in d["campagnes"]], ["a", "b"])
        self.assertEqual(len(d["nouvelles"]), 1)
        self.assertEqual({v["code"]: v["etat"] for v in d["videos"]}, {"M1": "planifiée", "M2": "à valider"})
        self.assertEqual(len(d["comptes"][0]["a_venir"]), 1)
        h = centre.sections(d)
        self.assertNotIn("<script>x", h)
        self.assertIn("15:30", h)
        self.assertIn("24/12 15:30", h, "heure de Paris")

    def test_pauses(self):
        centre.ajouter_commande(self.d, "pause")
        centre.ajouter_commande(self.d, "pause_campagne", "a")
        d = centre.donnees(self.d)
        self.assertTrue(d["pauses"]["generale"])
        self.assertTrue(d["campagnes"][0]["en_pause"])
        centre.ajouter_commande(self.d, "reprise")
        self.assertFalse(centre.donnees(self.d)["pauses"]["generale"])
        cible = centre.ajouter_commande(self.d, "refuser", "M1'><img src=x>", "raison")["cible"]
        self.assertNotIn("<", cible)

    def test_page_locale_et_ordre(self):
        b = agent_base.Base(self.d / "agent.db")
        srv = interface.serveur(b, {"depot_donnees": str(self.d), "port_interface": 0, "mode": "simulation"})
        port = srv.server_port
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            ouvre = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            page = ouvre.open(f"http://127.0.0.1:{port}/").read().decode()
            self.assertIn("Vue générale", page)
            self.assertIn("ARTISTEA - MINUIT", page)
            req = urllib.request.Request(f"http://127.0.0.1:{port}/commande", data=b"action=refuser&cible=M2&raison=flou",
                                         headers={"Origin": f"http://127.0.0.1:{port}"})
            ouvre.open(req)
            cmds = json.loads((self.d / "data" / "commandes.json").read_text())["commandes"]
            self.assertEqual((cmds[-1]["action"], cmds[-1]["cible"]), ("refuser", "M2"))
            self.assertEqual(b.lire_etat("synchro_demandee"), "1")
            autre = urllib.request.Request(f"http://127.0.0.1:{port}/commande", data=b"action=pause",
                                           headers={"Origin": "https://site-malveillant.example"})
            with self.assertRaises(urllib.error.HTTPError) as e:
                ouvre.open(autre)
            self.assertEqual(e.exception.code, 403)
            self.assertEqual(len(json.loads((self.d / "data" / "commandes.json").read_text())["commandes"]), 1)
            api = json.loads(ouvre.open(f"http://127.0.0.1:{port}/api/centre").read())
            self.assertIn("campagnes", api)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
