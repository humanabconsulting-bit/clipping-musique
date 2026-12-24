import unittest
from musique import agence as a


class BanqueProjet(unittest.TestCase):
    def setUp(self):
        self.f = dict(artiste="azur", campagnes=["c"], titre="Horizon", type="clip_officiel",
                      statut="QUALITE_VERIFIEE", autorisation="accord campagne",
                      qualite=dict(audio={"codec":"aac"}, video={"codec":"h264"}, ok=True),
                      emplacements=["release:banque-azur/azur_source.mp4"])
        self.reg = {"medias":{"m":self.f}}
        self.assets = {"banque-azur":["azur_source.mp4"]}

    def jobs(self, pistes, sons=None):
        ev = {"c":dict(decision="PRODUIRE", artiste="azur")}
        c = {"c":dict(titre="Azur - Album Soleil", budget_restant=120, brief="")}
        return a.besoins(ev, c, [], {}, {}, a.regl({}), sons or [],
                         {"banque-azur":{"azur_source.mp4":{}}}, medias=self.reg,
                         tracklist=lambda *_: pistes, assets=self.assets)

    def test_video_septieme(self):
        j = self.jobs([f"Piste {i}" for i in range(6)] + ["Horizon"])
        self.assertEqual([(x["titre"], x["source"], x["mode"]) for x in j],
                         [("Horizon", "azur_source.mp4", "base")])

    def test_master_prioritaire(self):
        self.assertEqual(self.jobs(["Horizon"], ["azur_horizon.flac"])[0]["mode"], "son")

    def test_sans_audio(self):
        self.f["qualite"]["audio"] = None
        self.assertFalse(self.jobs(["Horizon"]))

    def test_autre_campagne(self):
        self.f["campagnes"] = ["b"]
        self.assertFalse(self.jobs(["Horizon"]))

    def test_hors_album(self):
        self.assertFalse(self.jobs(["Lune"], ["azur_inedit.mp3"]))

    def test_sans_liste(self):
        self.assertFalse(self.jobs([], ["azur_album-soleil.mp3"]))

    def test_collision(self):
        self.assets["sons"] = ["azur_source.mp4"]
        self.assertFalse(self.jobs(["Horizon"]))

    def test_absence_release(self):
        self.assets.clear()
        self.assertFalse(self.jobs(["Horizon"]))

    def test_titre_partiel(self):
        self.assertFalse(a.trouver_son(["azur_horizon-bleu.mp3"], "azur", "Horizon"))

    def test_autorisation_inconnue(self):
        self.f["autorisation"] = "inconnue"
        self.assertFalse(self.jobs(["Horizon"]))

class MasterAlbum(unittest.TestCase):
    jobs = BanqueProjet.jobs
    def setUp(self):
        BanqueProjet.setUp(self)
        self.f.update(type="master_audio", qualite=dict(audio={"codec":"pcm"}, ok=True),
                      emplacements=["release:sons/azur_07.wav"])
        self.assets["sons"] = ["azur_07.wav"]

    def test_arrivee(self):
        self.assertFalse(self.jobs(["Horizon"]))
        jobs = self.jobs(["Horizon","Autre"], ["azur_07.wav"])
        self.assertEqual([(j["titre"],j["mode"],j["source"]) for j in jobs],
                         [("Horizon","son","azur_07.wav")])

    def test_priorite(self):
        self.assertEqual(self.jobs(["Horizon"], ["azur_Horizon.wav","azur_07.wav"])[0]["source"],"azur_07.wav")

    def test_hors_campagne(self):
        self.f["campagnes"] = ["autre"]
        self.assertFalse(self.jobs(["Horizon"], ["azur_07.wav"]))

    def test_conflit(self):
        self.f["emplacements"].append("release:sons/azur_08.wav")
        self.assertFalse(self.jobs(["Horizon"], ["azur_07.wav","azur_08.wav"]))
