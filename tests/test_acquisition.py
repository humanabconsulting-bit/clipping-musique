"""Prototype d'acquisition : anti-doublon avant téléchargement, échec classé sans bloquer (sans réseau)."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from musique import acquisition


class Acquisition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp())
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=2",
                        "-f", "lavfi", "-i", "sine=r=44100:d=2", "-c:v", "libx264", "-preset", "ultrafast",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(cls.d / "clip.mp4")], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def faux(self, source, dossier):
        shutil.copy(self.d / "clip.mp4", dossier / "clip.mp4")
        (dossier / "fiche.txt").write_text("x")
        self.appels += 1
        return [dossier / "clip.mp4", dossier / "fiche.txt"]

    def test_parcours_et_doublon(self):
        self.appels = 0
        reg = {"version": 1, "medias": {}}
        r = acquisition.acquerir("https://we.tl/t-faux", artiste="genezio", type_media="clip_officiel",
                                 campagne="c1", reg=reg, telecharger=self.faux)
        self.assertEqual([x["statut"] for x in r], ["QUALITE_VERIFIEE"])
        self.assertEqual(r[0]["fiche"]["a_deposer"]["release"], "banque-genezio")
        r2 = acquisition.acquerir("https://we.tl/t-faux/", artiste="genezio", campagne="c2", reg=reg, telecharger=self.faux)
        self.assertEqual(r2[0]["statut"], "DEJA_LA")
        self.assertEqual(self.appels, 1, "rien re-téléchargé")
        self.assertEqual(r[0]["fiche"]["campagnes"], ["c1", "c2"])

    def test_echec_classe_sans_lever(self):
        def refuse(source, dossier):
            raise RuntimeError("WeTransfer a refusé le téléchargement (403)")
        r = acquisition.acquerir("https://we.tl/t-x", artiste="a", reg={"version": 1, "medias": {}}, telecharger=refuse)
        self.assertEqual(r[0]["statut"], "ACCES_REFUSE")
        self.assertEqual(acquisition.statut_erreur("lien expiré"), "LIEN_EXPIRE")
        self.assertEqual(acquisition.statut_erreur(
            "WeTransfer a refusé le téléchargement (403). Le lien a peut-être expiré (7 jours)."), "ACCES_REFUSE",
            "un « peut-être expiré » n'est jamais définitif")
        self.assertEqual(acquisition.statut_erreur("HTTP 410 Gone"), "LIEN_EXPIRE")
        self.assertEqual(acquisition.statut_erreur("ProxyError: Max retries"), "ACCES_REFUSE")
        self.assertNotIn("http", acquisition.raison_sure("échec sur https://we.tl/t-abc et host='x.wetransfer.com'"))
        self.assertEqual(acquisition.statut_erreur("404 introuvable"), "SOURCE_MANQUANTE")

    def test_ranger(self):
        reg = {"version": 1, "medias": {}}
        envoyes = []
        def ranger(f, tag, artiste):
            self.assertTrue(f.exists(), "envoi AVANT l'effacement du dossier temporaire")
            envoyes.append(tag)
            return f"release:{tag}/x.mp4"
        r = acquisition.acquerir("https://we.tl/t-r", artiste="genezio", reg=reg, telecharger=self.faux_simple,
                                 ranger=ranger)
        self.assertEqual(envoyes, ["banque-genezio"])
        self.assertNotIn("a_deposer", r[0]["fiche"])
        self.assertEqual(r[0]["fiche"]["emplacements"], ["release:banque-genezio/x.mp4"])
        def rate(f, tag, artiste):
            raise RuntimeError("réseau")
        reg2 = {"version": 1, "medias": {}}
        r2 = acquisition.acquerir("https://we.tl/t-r2", artiste="genezio", reg=reg2, telecharger=self.faux_simple, ranger=rate)
        self.assertEqual(r2[0]["statut"], "QUALITE_VERIFIEE")
        self.assertIn("a_deposer", r2[0]["fiche"], "envoi raté : gardé pour plus tard")
        self.assertEqual(r2[0]["fiche"]["emplacements"], [])

    def faux_simple(self, source, dossier):
        shutil.copy(self.d / "clip.mp4", dossier / "clip.mp4")
        return [dossier / "clip.mp4"]

    def test_release_cible(self):
        self.assertEqual(acquisition.release_cible("master_audio", "dakeez"), "sons")
        self.assertEqual(acquisition.release_cible("rushs", "dakeez"), "banque-dakeez")


if __name__ == "__main__":
    unittest.main()
