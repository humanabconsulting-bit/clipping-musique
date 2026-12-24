import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from musique import empreintes as e


class Empreintes(unittest.TestCase):
    def setUp(self):
        # Données fictives de 32 bits, aucun enregistrement musical.
        import random
        rng = random.Random(738)
        self.ref = tuple(rng.getrandbits(32) for i in range(240))
        self.autre = tuple(rng.getrandbits(32) for i in range(240))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.f = self.d / "ref.wav"
        with wave.open(str(self.f), "wb") as w:
            w.setparams((1,2,11025,0,"NONE","NONE"))
            w.writeframes(bytes(11025*2*18))

    def test_decalage(self):
        r=e.comparer(tuple(x ^ 3 for x in self.ref[62:157]),self.ref)
        self.assertEqual((r["etat"],r["decalage_trames"]),("CORRESPONDANCE_PROBABLE",62))

    def test_autre(self):
        self.assertEqual(e.comparer(self.ref,self.autre)["etat"],"NON_RECONNU")

    def test_silence_reel(self):
        self.assertEqual(e.rechercher(self.f,self.d)["etat"],"REFERENCE_INEXPLOITABLE")

    def test_court(self):
        self.assertEqual(e.comparer(self.ref[:30],self.ref)["etat"],"INDETERMINE")

    def test_ambigu(self):
        for nom in ("fichier1.mp4","fichier2.mp3"):
            (self.d / nom).touch()
        with patch.object(e,"lire",return_value=self.ref):
            self.assertEqual(e.rechercher(self.f,self.d)["etat"],"AMBIGU")
            self.assertEqual(e.rechercher(self.f,self.d,1)["etat"],"INCOMPLET")

    def test_fichier_renomme(self):
        (self.d/"anonyme.mp4").touch()
        (self.d/"erreur.wav").touch()
        (self.d/"lien.mp4").symlink_to(self.f)
        with patch.object(e,"lire",side_effect=lambda f:self.autre if f.name=="erreur.wav" else self.ref):
            r=e.rechercher(self.f,self.d)
        self.assertEqual(r["etat"],"CANDIDAT")
        self.assertEqual(r["resultats"][0]["fichier"],"anonyme.mp4")
        self.assertEqual(len(r["resultats"]),2)

    def test_ffmpeg_absent(self):
        with patch.object(e.subprocess,"run",side_effect=FileNotFoundError):
            self.assertFalse(e.lire(self.f))

    def test_url(self):
        with patch.object(e.subprocess,"run") as proc:
            self.assertFalse(e.lire("https://exemple.invalid/test.mp3"))
            proc.assert_not_called()

    def test_integration_master(self):
        from musique import sources
        fiche = {"artiste":"azur","titre":"ciel","type":"clip_officiel"}
        with patch.object(sources,"controle_audio",return_value={"ok":True}), \
             patch.object(sources,"identifier",return_value={"identifie":False}), \
             patch.object(e,"lire",return_value=self.ref):
            res = sources.traiter(self.d/"video.mp4",fiche,{"medias":{}},
                                  master={"id":"faux"}, lire_master=lambda _: self.f)
        self.assertIsNone(res["identification"]["identifie"])
        self.assertTrue(res["identification"]["a_verifier"])

    def test_empreinte_indisponible(self):
        from musique import sources
        fiche = {"artiste":"azur","titre":"ciel","type":"clip_officiel"}
        with patch.object(sources,"controle_audio",return_value={"ok":True}), \
             patch.object(sources,"identifier",return_value={"identifie":True}), \
             patch.object(e,"lire",return_value=()):
            res = sources.traiter(self.d/"video.mp4",fiche,{"medias":{}},
                                  master={"id":"faux"}, lire_master=lambda _: self.f)
        self.assertTrue(res["identification"]["identifie"])
