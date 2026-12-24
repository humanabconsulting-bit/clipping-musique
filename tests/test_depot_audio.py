"""FFmpeg réel, fichier de test silencieux, aucun accès réseau."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from musique import acquisition, montage, ressources, sources


class DepotAudio(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.f = self.d / "Plan Été.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=size=128x128:rate=5",
                        "-f","lavfi","-i","anullsrc=r=44100","-t","1","-c:v","mpeg4","-c:a","aac",
                        str(self.f)],check=True)
        self.run = subprocess.run
        self.fail = False
        def local(cmd,*a,**kw):
            if cmd[0] == "gh":
                if cmd[2] == "upload":
                    self.assertTrue(Path(cmd[4]).is_file())
                    self.assertEqual(Path(cmd[4]).name, "azur_plan-ete.mp4")
                    return subprocess.CompletedProcess(cmd, int(self.fail), "", "test")
                return subprocess.CompletedProcess(cmd, 0)
            if cmd[0] not in ("ffmpeg","ffprobe"):
                raise AssertionError(cmd[0])
            return self.run(cmd,*a,**kw)
        mock = patch("subprocess.run", side_effect=local)
        mock.start()
        self.addCleanup(mock.stop)

    def test_piste_apres_depot(self):
        self.assertTrue(montage.infos_video(self.f)["son"])
        ressources.ranger_release(self.f,"banque-azur","azur")
        self.assertTrue(self.f.exists())
        self.assertTrue(montage.infos_video(self.f)["son"])
        self.assertNotEqual(sources.controle_audio(self.f).get("probleme"),"pas de piste audio")
        self.assertFalse(sources.controle_audio(self.f)["ok"])

    def test_echec_original_intact(self):
        self.fail = True
        with self.assertRaises(RuntimeError):
            ressources.ranger_release(self.f,"banque-azur","azur")
        self.assertTrue(self.f.exists())

    def test_collision_locale(self):
        voisin = self.d / "azur_plan-ete.mp4"
        voisin.write_bytes(b"intact")
        ressources.ranger_release(self.f,"banque-azur","azur")
        self.assertEqual(voisin.read_bytes(),b"intact")

    def test_cycle(self):
        def fournir(_,d):
            copie = d / self.f.name
            copie.write_bytes(self.f.read_bytes())
            return [copie]
        res = acquisition.acquerir("test:1",artiste="azur",type_media="tiktok",reg={"medias":{}},
                                    telecharger=fournir,ranger=ressources.ranger_release,apres=sources.apres())
        fiche = res[0]["fiche"]
        self.assertTrue(fiche["qualite"]["audio"])
        self.assertIn("volume_max_db",fiche["traitement"]["audio"])
        self.assertFalse(fiche["traitement"]["audio"]["ok"])
