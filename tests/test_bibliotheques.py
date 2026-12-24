import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from agent.bibliotheques import chercher, youtube_id


class Bibliotheque(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d=Path(tmp.name)
        self.cfg={"bibliotheques_autorisees":{"azur":[tmp.name]}}
        self.lien="https://youtu.be/AbCdEfGh123"
        self.c={"ressources":[{"url":self.lien}]}
        self.tags={}
        self.f=self.d/"inconnu.mp4"
        self.f.touch()

    def lire(self,single=True):
        return chercher(self.cfg,"azur","Azur","Bleu Nuit",self.c,{}, {},single=single,
                        sonder=lambda f:dict(tags=self.tags,lisible=True,son=True,duree=140))

    def test_video(self):
        self.tags={"purl":"https://www.youtube.com/watch?v=AbCdEfGh123&x=1"}
        self.assertEqual(self.lire()[0]["preuve"],"ID_VIDEO")

    def test_lien_seul(self):
        self.assertFalse(self.lire())

    def test_domaine(self):
        self.assertFalse(youtube_id("https://youtube.com.exemple.invalid/watch?v=AbCdEfGh123"))

    def test_album(self):
        self.tags={"purl":self.lien}
        self.assertFalse(self.lire(False))

    def test_isrc(self):
        self.c["isrc"]="FR-ZZZ-26-00001"
        self.tags={"isrc":"FRZZZ2600001"}
        self.assertEqual(self.lire()[0]["preuve"],"ISRC")

    def test_incompatible(self):
        self.c["isrc"]="FR-ZZZ-26-00001"
        self.tags={"isrc":"FRZZZ2600002","purl":self.lien}
        self.assertFalse(self.lire())

    def test_ambigu(self):
        (self.d/"bis.mp4").touch()
        self.tags={"artist":"Azur","title":"Bleu Nuit"}
        self.assertFalse(self.lire())

    def test_artist(self):
        self.tags={"artist":"Autre","purl":self.lien}
        self.assertFalse(self.lire())

    def test_ffprobe_sur_fichier_silencieux(self):
        import subprocess
        f = self.d/"piste.flac"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","anullsrc=r=8000:cl=mono",
                        "-t","81","-metadata","comment="+self.lien,str(f)],check=True)
        res=chercher(self.cfg,"azur","Azur","Bleu Nuit",self.c,{}, {},single=True)
        self.assertEqual(res[0]["chemin"],str(f))
        self.assertEqual(res[0]["preuve"],"ID_VIDEO")
