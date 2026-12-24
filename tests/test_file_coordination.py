"""Deux connexions SQLite, campagnes fictives et zéro transfert réel."""
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock
from agent import base, taches
from musique import ressources


class Coordination(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.reg = {"medias": {}}
        self.suivi = {"liens": {}}
        self.c = {"id":"c", "titre":"Azur - Horizon", "statut_site":"en_cours",
                  "artiste_ou_streamer":"Azur", "ressources":[
                      {"nom":"MASTER AUDIO","url":"https://drive.google.com/faux"}]}
        self.job = ressources.file_attente({"c":self.c}, self.reg, self.suivi)[0]

    def test_deux_lecteurs(self):
        lecteurs = [base.Base(self.root/"file.sqlite") for _ in range(2)]
        for b in lecteurs:
            self.addCleanup(b.c.close)
        lecteurs[0].ajouter("monter", "m", {})
        barriere = threading.Barrier(2)
        def lire(b):
            barriere.wait(timeout=5)
            return b.prochaine()
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(r is not None for r in pool.map(lire, lecteurs)), 1)
        self.assertEqual(lecteurs[0].compte()["en_cours"], 1)

    def passage(self):
        data = self.root/"data"
        data.mkdir(exist_ok=True)
        (data/"campagnes.json").write_text(json.dumps({"campagnes":{"c":self.c}}))
        ctx = SimpleNamespace(reel=True, donnees=self.root, medias=data/"medias.json",
                              ranger=Mock(), sauver_donnees=Mock())
        with patch("musique.medias.charger", return_value=self.reg), \
             patch("musique.ressources.charger_suivi", return_value=self.suivi), \
             patch("musique.ressources.traiter", side_effect=AssertionError("transfert interdit")):
            resultat = taches.ressource(ctx, self.job)
        ctx.sauver_donnees.assert_not_called()
        return resultat["statuts"]

    def test_deja_transfere(self):
        self.reg["medias"]["m"] = {"id":"m","urls":[self.job["url"]], "emplacements":["release:sons/test"]}
        self.assertEqual(self.passage(), ["DEJA_LA"])

    def test_lien_remplace(self):
        self.c["ressources"][0]["url"] += "2"
        self.assertEqual(self.passage(), ["RESSOURCE_RETIREE"])

    def test_cloture(self):
        self.c["statut_site"] = "terminee"
        self.assertEqual(self.passage(), ["RESSOURCE_RETIREE"])

    def test_echec_cloud(self):
        for etat, attendu in [({"statut":"LIEN_EXPIRE"},"LIEN_EXPIRE"), ({"essais":3},"ABANDON")]:
            self.suivi["liens"][self.job["cle"]] = etat
            self.assertEqual(self.passage(), [attendu])

    def test_tour_concurrent_et_reprise(self):
        from agent import __main__ as cli
        a, b = [base.Base(self.root/"agent.db") for _ in range(2)]
        for db in (a, b):
            self.addCleanup(db.c.close)
        a.ajouter("monter", "m", {})
        def occupe(*args):
            self.assertIsNotNone(a.prochaine())
            self.assertEqual(cli.tour(SimpleNamespace(base=b), True), 0)
            self.assertEqual(b.compte()["en_cours"], 1)
            self.assertEqual(b.lire_etat("synchro_demandee"), "1")
            return 1
        with patch.object(cli, "_traiter_tour", side_effect=occupe):
            cli.tour(SimpleNamespace(base=a))
        with patch.object(cli, "_traiter_tour", return_value=0):
            cli.tour(SimpleNamespace(base=b))
        self.assertEqual(b.compte()["attente"], 1)

    def test_ressource_valide(self):
        data = self.root/"data"
        data.mkdir()
        (data/"campagnes.json").write_text(json.dumps({"campagnes":{"c":self.c}}))
        ctx = SimpleNamespace(reel=True, donnees=self.root, medias=data/"medias.json",
                              ranger=Mock(), sauver_donnees=Mock())
        with patch("musique.medias.charger", return_value=self.reg), \
             patch("musique.ressources.charger_suivi", return_value=self.suivi), \
             patch("musique.ressources.traiter", return_value=[{"resultats":[{"statut":"DEJA_LA"}]}]) as traiter, \
             patch("musique.medias.sauver"), patch("musique.ressources.sauver_suivi"):
            taches.ressource(ctx, self.job)
        traiter.assert_called_once()
