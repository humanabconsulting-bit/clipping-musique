from datetime import datetime, timezone, timedelta
import unittest
from tests import test_rapprochement_audio as fixtures
from musique import ressources


class Reprise(unittest.TestCase):
    base = fixtures.RapprochementAudio
    media, tel, campagne, ranger = base.media, base.tel, base.campagne, base.ranger

    def setUp(self):
        self.base.setUp(self)
        self.c = self.campagne("Album Soleil")
        self.media("01.flac", "Horizon", "Azur")
        self.media("02.flac", "Lune", "Azur", 4)
        self.passage(self.panne)
        self.etat = next(iter(self.suivi["liens"].values()))

    def panne(self, *args):
        if self.assets["sons"]:
            raise OSError("panne")
        return self.ranger(*args)

    def file(self, heures=4):
        return ressources.file_attente(self.c, self.reg, self.suivi,
            datetime.now(timezone.utc) + timedelta(hours=heures))

    def passage(self, ranger):
        ressources.traiter(self.file(), self.reg, self.suivi, telecharger=self.tel, ranger=ranger)

    def test_album(self):
        self.assertEqual(self.etat["statut"], "DEPOT_INCOMPLET")
        self.assertEqual(self.file(0)[0]["action"], "ATTENTE")
        self.assertEqual(self.file()[0]["action"], "A_RECUPERER")
        self.files.append(self.files[-1])
        self.passage(self.ranger)
        self.assertEqual(len(self.assets["sons"]), 2)
        self.assertEqual(len(set(self.assets["sons"])), 2)
        self.assertEqual(len(self.reg["medias"]), 2)
        self.assertEqual(self.file()[0]["action"], "DEJA_LA")
        self.assertEqual(self.etat["statut"], "RECUPERE")

    def test_contenu_modifie(self):
        self.files.pop().unlink()
        self.media("02.flac", "Autre", "Azur", 5)
        self.passage(self.ranger)
        self.assertEqual(len(self.assets["sons"]), 1)
        self.assertEqual(len(self.reg["medias"]), 2)
        self.assertEqual(self.etat["essais"], 2)

    def test_limites(self):
        self.passage(self.panne)
        self.passage(self.panne)
        self.assertEqual(self.file()[0]["action"], "ABANDON")
        self.etat["statut"] = "LIEN_EXPIRE"
        self.assertEqual(self.file()[0]["action"], "LIEN_EXPIRE")

    def test_arrivee_pendant_montage(self):
        from musique import agence
        from datetime import datetime, timezone
        actif = {}
        def jobs():
            return agence.besoins({"c": {"decision": "PRODUIRE", "artiste": "azur"}},
                self.c, [], {}, actif, agence.regl({}), self.assets["sons"],
                {"banque-azur": {"azur_image.mp4": {}}}, medias=self.reg,
                tracklist=lambda *_: ["Horizon", "Lune"], assets=self.assets)
        premier, = jobs()
        actif["c"] = {"nb": 1}
        self.passage(self.ranger)
        self.assertFalse(jobs())  # verrou historique conservé
        actif.clear()
        maintenant = datetime.now(timezone.utc)
        agence.noter_lancement(actif, premier, maintenant)
        suivant, = jobs()
        self.assertNotEqual(premier["titre"], suivant["titre"])
        agence.noter_lancement(actif, suivant, maintenant + timedelta(hours=1))
        self.assertFalse(jobs())
        actif = agence.montages_actifs(actif, maintenant + timedelta(hours=3))
        self.assertEqual([j["titre"] for j in jobs()], [premier["titre"]])
