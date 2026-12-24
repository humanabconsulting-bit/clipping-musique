import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from urllib.request import urlopen, Request
from urllib.error import HTTPError

from agent import clips_2424 as b, taches, interface, centre
from agent.base import Base


class Bibliotheque(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.r = Path(tmp.name)
        self.cid = "fauxrejointe00001"
        self.cfg = {"dossier_import": str(self.r/"entree"), "depot_donnees": str(self.r),
                    "port_interface": 0, "github_code": "code", "github_donnees": "prive"}
        self.rep = b.racine(self.cfg)/self.cid
        self.rep.mkdir(parents=True)
        self.f = self.rep/"clip.mp4"
        (self.r/"data").mkdir()
        self.camp = {"titre": "Projet fictif", "budget_restant": 100, "brief": "FAKE REACT INTERDIT", "statut": "REJOINTE",
                     "date_fin": "2099-12-30", "bibliotheque_proposee": True}
        self.sauver()
        self.base = Base(self.r/"test.db")
        self.addCleanup(self.base.c.close)
        self.ctx = SimpleNamespace(base=self.base, cfg=self.cfg, reel=True, donnees=self.r,
                                   code=self.r/"code", import_=self.r/"entree", mettre_a_jour=lambda *_: False)
        self.doc = dict(adaptation_autorisee=True, sans_texte=True, paroles_verifiees=True,
                        mots=[dict(mot="Exemple", debut=0, fin=1)])

    def sauver(self):
        (self.r/"data"/"campagnes.json").write_text(json.dumps({"campagnes": {self.cid: self.camp}}))

    def etat(self):
        return json.loads(self.base.lire_etat(b.ETAT, "{}"))

    def source(self, texte=False, son=True):
        cmd = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:r=12:d=2"]
        if son:
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo:d=2"]
        if texte:
            cmd += ["-vf", "drawtext=text=EXEMPLE:fontsize=80:fontcolor=white:x=(w-tw)/2:y=(h-th)/2"]
        subprocess.run(cmd+["-c:v", "libx264", "-threads", "2", str(self.f)], check=True)

    def test_annexe(self):
        self.assertTrue(b.paroles(self.doc, 2))
        for cle in self.doc:
            self.assertFalse(b.paroles({**self.doc, cle: False}, 2))
        for mot in ("{test}", "test\n", "a b", ""):
            self.assertFalse(b.paroles({**self.doc, "mots": [dict(mot=mot, debut=0, fin=1)]}, 2))
        self.assertFalse(b.paroles(self.doc, .5))

    def test_simulation_et_pause(self):
        self.ctx.reel = False
        b.synchroniser(self.ctx)
        self.assertFalse(self.etat())
        self.ctx.reel = True
        centre.ajouter_commande(self.r, "pause")
        b.synchroniser(self.ctx)
        self.assertFalse(self.etat())

    def test_expiration_et_liens(self):
        self.f.symlink_to(self.r/"test.db")
        b.synchroniser(self.ctx)
        self.assertEqual(self.etat()["erreurs"], 0)
        self.f.unlink()
        self.f.write_bytes(b"invalide")
        for changement in ({"statut": "DECOUVERTE"}, {"statut": "REJOINTE", "date_fin": "2021-01-01"}):
            self.camp.update(changement)
            self.sauver()
            b.synchroniser(self.ctx)
            self.assertEqual(self.etat()["erreurs"], 0)

    def test_ouverture_et_budget(self):
        self.rep.rmdir()
        self.rep.parent.rmdir()
        self.camp["budget_restant"] = 99
        self.sauver()
        b.synchroniser(self.ctx)
        self.assertFalse(self.rep.exists())
        self.camp["budget_restant"] = 100
        self.sauver()
        b.synchroniser(self.ctx)
        self.assertTrue(self.rep.is_dir())

    def test_sans_audio(self):
        self.source(son=False)
        b.synchroniser(self.ctx)
        self.assertEqual(self.etat()["erreurs"], 1)

    def test_invitation(self):
        d = centre.donnees(self.r)
        self.assertIn("Bibliothèque proposée", centre.sections(d))
        self.assertIn(self.cid, centre.sections(d))

    @unittest.skipUnless(shutil.which("tesseract"), "OCR local facultatif")
    def test_texte_incruste(self):
        self.source(texte=True)
        self.assertEqual(b.ocr(self.f, 2), "texte probable")
        self.f.with_suffix(".json").write_text(json.dumps(self.doc))
        b.synchroniser(self.ctx)
        self.assertEqual(self.etat()["clips"][0]["style"], "original à examiner")

    def test_cycle(self):
        self.source()
        origine = b.empreinte(self.f)
        shutil.copyfile(self.f, self.rep/"double.mp4")
        (self.rep/"mauvais.mp4").write_bytes(b"erreur")
        with patch.object(b, "ocr", return_value="indisponible"):
            taches.synchroniser(self.ctx, {})
        self.assertEqual(self.etat()["erreurs"], 1)
        self.assertEqual(self.etat()["clips"][0]["style"], "original à examiner")
        self.f.with_suffix(".json").write_text(json.dumps(self.doc))
        with patch.object(b, "ocr", return_value="aucun texte repéré"):
            taches.synchroniser(self.ctx, {})
        clip, = self.etat()["clips"]
        self.assertTrue(clip["hd"])
        self.assertEqual(clip["style"], "calligraphie rose")
        self.assertEqual(origine, b.empreinte(self.f))
        chemin = b.racine(self.cfg)/".apercus"/(clip["id"]+".mp4")
        self.assertEqual(b.sonde(chemin), 2)
        pixels = subprocess.check_output(["ffmpeg","-v","error","-ss","0.5","-i",str(chemin),
            "-vf","crop=800:400:140:760","-frames:v","1","-pix_fmt","rgb24","-f","rawvideo","-"])
        self.assertTrue(any(r > 160 and r > g+15 and bl > g for r,g,bl in zip(*[iter(pixels)]*3)))
        with patch.object(b, "rendu", side_effect=AssertionError):
            b.synchroniser(self.ctx)
        self.assertFalse(self.base.liste())
        self.assertFalse((self.r/"data"/"clips.json").exists())
        serveur = interface.serveur(self.base, self.cfg)
        self.addCleanup(serveur.server_close)
        threading.Thread(target=serveur.serve_forever, daemon=True).start()
        self.addCleanup(serveur.shutdown)
        url = f"http://127.0.0.1:{serveur.server_port}/"
        with urlopen(url) as page:
            visible = page.read().decode()
            self.assertIn(clip["id"], visible)
            self.assertIn("FAKE REACT INTERDIT", visible)
        video = url+"projection/"+clip["id"]
        with urlopen(Request(video, headers={"Range":"bytes=0-31"})) as r:
            self.assertEqual(r.status, 206)
            self.assertEqual(r.read(), chemin.read_bytes()[:32])
        for requete in (video+"x", url+"projection/../test.db", Request(video, headers={"Host":"site.invalid"})):
            with self.assertRaises(HTTPError):
                urlopen(requete)
