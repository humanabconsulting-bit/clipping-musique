"""Fixtures silencieuses, faux échange de fichiers, aucune requête réseau."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from musique import agence, ressources


class RapprochementAudio(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.reg = {"version": 1, "medias": {}}
        self.suivi = {"version": 1, "liens": {}}
        self.assets = {"sons": [], "banque-azur": ["azur_image.mp4"]}
        self.files = []
        network = patch("socket.socket.connect", side_effect=AssertionError("réseau interdit"))
        network.start()
        self.addCleanup(network.stop)

    def media(self, nom, titre, artiste, duree=3):
        f = self.root / nom
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "anullsrc=r=44100:cl=stereo", "-t", str(duree), "-metadata", f"title={titre}",
                        "-metadata", f"artist={artiste}", str(f)], check=True)
        self.files.append(f)

    def campagne(self, titre):
        return {"c": {"id": "c", "titre": "Azur - "+titre, "artiste_ou_streamer": "Azur",
                       "brief": "", "statut_site": "en_cours", "date_fin": "2099-01-01",
                       "budget_restant": 1500, "ressources": [
                           {"nom": "MASTER AUDIO", "url": "https://drive.google.com/faux"}]}}

    def tel(self, url, dossier):
        return [Path(shutil.copy(f, dossier / f.name)) for f in self.files]

    def ranger(self, f, tag, artiste):
        self.assertTrue(f.exists())
        nom = f.name if f.name.startswith(artiste+"_") else artiste+"_"+f.name
        self.assets.setdefault(tag, []).append(nom)
        return f"release:{tag}/{nom}"

    def acquisition(self, c):
        return ressources.traiter(ressources.file_attente(c, self.reg, self.suivi), self.reg,
                                  self.suivi, telecharger=self.tel, ranger=self.ranger)

    def jobs(self, c, pistes=()):
        ev = {"c": {"decision": "PRODUIRE", "artiste": "azur"}}
        return agence.besoins(ev, c, [], {}, {}, agence.regl({}), self.assets["sons"],
                              {"banque-azur": {"azur_image.mp4": {}}}, medias=self.reg,
                              tracklist=lambda *_: pistes, assets=self.assets)

    def test_single_arrivee(self):
        c = self.campagne("Horizon")
        self.assertFalse(self.jobs(c))
        # 40 s : un master doit couvrir un montage de 30–45 s (règle du 25/12, un son de 3 s ne suffit plus)
        self.media("master-001.flac", "Horizon", "Azur", duree=40)
        self.acquisition(c)
        j = self.jobs(c)
        self.assertEqual([(x["titre"], x["mode"]) for x in j], [("Horizon", "son")])
        self.assertRegex(j[0]["source"], r"^azur_source-[0-9a-f]{64}\.flac$")
        self.assertIn(j[0]["source"], self.assets["sons"])
        self.assertEqual(ressources.file_attente(c, self.reg, self.suivi)[0]["action"], "DEJA_LA")

    def test_album_plusieurs_pistes(self):
        c = self.campagne("Album Soleil")
        self.media("01.flac", "Horizon", "Azur")
        self.media("02.flac", "Lune", "Azur", duree=4)
        self.media("03.flac", "Ancien", "Azur", duree=5)
        self.acquisition(c)
        j = self.jobs(c, ["Horizon", "Lune", "Manquant"])
        self.assertEqual({x["titre"] for x in j}, {"Horizon", "Lune"})
        self.assertEqual(len({x["source"] for x in j}), 2)
        self.assertTrue(all(x["source"] in self.assets["sons"] for x in j))
        self.assertFalse(self.jobs(c, []))

    def test_titre_ou_artiste_contradictoires(self):
        c = self.campagne("Horizon")
        self.media("horizon.flac", "Horizon", "Autre")
        self.media("master-02.flac", "Horizon Bleu", "Azur", duree=4)
        self.media("master-03.flac", "Horizon", "", duree=5)
        self.acquisition(c)
        self.assertEqual(self.assets["sons"], [])
        self.assertFalse(self.jobs(c))

    def test_version_non_demandee(self):
        c = self.campagne("Horizon")
        self.media("horizon-remix.flac", "Horizon", "Azur")
        self.acquisition(c)
        self.assertFalse(self.jobs(c))

    def test_master_meme_nom_autre_campagne(self):
        c = self.campagne("Horizon")
        self.media("master.flac", "Horizon", "Azur")
        self.acquisition(c)
        premier = self.assets["sons"][0]
        self.files[0].unlink()
        self.files.clear()
        c = self.campagne("Lune")
        c["c"]["id"] = "d"
        c["c"]["ressources"][0]["url"] = "https://drive.google.com/faux-2"
        self.media("master.flac", "Lune", "Azur")
        self.acquisition(c)
        self.assertEqual(len(set(self.assets["sons"])), 2)
        self.assertEqual(self.assets["sons"][0], premier)
