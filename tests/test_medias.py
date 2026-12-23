"""Étape 1 du Media Acquisition Engine : registre, anti-doublons, contrôle qualité (fichiers synthétiques)."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from musique import medias


def ff(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", *args], check=True)


class Medias(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp())
        d = cls.d
        ff("-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=3", "-f", "lavfi", "-i", "sine=f=440:r=48000:d=3",
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(d / "hd.mp4"))
        ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=3", "-c:v", "libx264", "-preset", "ultrafast",
           "-pix_fmt", "yuv420p", str(d / "muet720.mp4"))
        ff("-f", "lavfi", "-i", "sine=f=220:r=44100:d=3", str(d / "son.wav"))
        ff("-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=3", "-f", "lavfi", "-i", "sine=r=48000:d=6",
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(d / "desynchro.mp4"))
        data = (d / "hd.mp4").read_bytes()
        (d / "abime.mp4").write_bytes(data[: len(data) // 2])
        (d / "vide.mp4").write_bytes(b"")
        shutil.copy(d / "hd.mp4", d / "copie_autre_nom.mp4")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_1080_vertical_natif(self):
        qc = medias.controler(self.d / "hd.mp4")
        self.assertTrue(qc["ok"])
        self.assertEqual(qc["video"]["resolution"], "1080p")
        self.assertEqual(qc["video"]["orientation"], "verticale")
        self.assertEqual(qc["audio"]["frequence"], 48000)
        self.assertEqual(qc["alertes"], [])

    def test_720_reste_720_et_sans_son_signale(self):
        qc = medias.controler(self.d / "muet720.mp4")
        self.assertEqual(qc["video"]["resolution"], "720p")
        self.assertTrue(any("pas de piste audio" in a for a in qc["alertes"]))
        self.assertTrue(any("sous le 1080p" in a for a in qc["alertes"]))

    def test_audio_seul(self):
        qc = medias.controler(self.d / "son.wav")
        self.assertEqual(qc["genre"], "audio")
        self.assertIsNone(qc["video"])
        self.assertTrue(qc["ok"])

    def test_synchro(self):
        qc = medias.controler(self.d / "desynchro.mp4")
        self.assertTrue(any("synchro" in a for a in qc["alertes"]))

    def test_fichier_abime_et_vide(self):
        with self.assertRaises(medias.MediaInvalide):
            medias.controler(self.d / "vide.mp4")
        try:
            qc = medias.controler(self.d / "abime.mp4", complet=True)
            self.assertFalse(qc["ok"])
        except medias.MediaInvalide:
            pass  # illisible dès ffprobe : aussi refusé

    def test_registre_anti_doublons(self):
        reg = {"version": 1, "medias": {}}
        f1, n1 = medias.enregistrer(reg, self.d / "hd.mp4", artiste="genezio", titre="Oh Mama",
                                    type_media="clip_officiel", origine="wetransfer", campagne="c1",
                                    url="https://WE.TL/t-abc?utm_source=x", emplacement="release:banque-genezio/a.mp4")
        self.assertTrue(n1)
        self.assertEqual(f1["statut"], "QUALITE_VERIFIEE")
        self.assertEqual(f1["id"], "MD00001")
        # même fichier, autre nom, autre campagne : aucune nouvelle fiche
        f2, n2 = medias.enregistrer(reg, self.d / "copie_autre_nom.mp4", artiste="genezio", campagne="c2",
                                    url="https://drive.google.com/x")
        self.assertFalse(n2)
        self.assertIs(f2, f1)
        self.assertEqual(f1["campagnes"], ["c1", "c2"])
        self.assertEqual(len(reg["medias"]), 1)
        # vérification AVANT téléchargement par l'URL (normalisée)
        self.assertIs(medias.deja_la(reg, url="https://we.tl/t-abc/"), f1)
        self.assertIsNone(medias.deja_la(reg, url="https://we.tl/t-autre"))

    def test_qualite_douteuse_demande_validation(self):
        reg = {"version": 1, "medias": {}}
        qc = {"ok": False, "alertes": ["2 erreur(s) de décodage"], "duree": 3, "genre": "video", "video": None}
        f, _ = medias.enregistrer(reg, self.d / "son.wav", artiste="x", controle=qc)
        self.assertEqual(f["statut"], "VALIDATION_NECESSAIRE")
        self.assertEqual(medias.a_signaler(reg), [f])

    def test_statut_inconnu_refuse(self):
        with self.assertRaises(ValueError):
            medias.changer_statut({}, "N_IMPORTE_QUOI")


if __name__ == "__main__":
    unittest.main()
