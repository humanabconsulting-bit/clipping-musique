import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from musique.controle_montage import executer


class Controle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.env = dict(I_SOURCE="fictif.flac", I_ARTISTE="azur", I_TITRE="Lune", I_NB="1",
                        I_MODE="son", I_TEXTE="paroles", I_VISUELS="artiste", I_DUREE="30-45",
                        GITHUB_RUN_ID="11", DONNEES=str(self.root), GITHUB_OUTPUT=str(self.root/"out"))
        self.p = dict(id="11", statut="ok", codes=["M0001"], fin=self.now.isoformat())
        self.write("clips", [dict(id="x", code="M0001", video={"type":"release"})])

    def write(self, nom, contenu):
        (self.data/(nom+".json")).write_text(json.dumps(contenu))

    def noter(self):
        self.write("passages", [self.p])
        executer("noter", self.env, self.now)

    def autorise(self, minutes=1, **params):
        env = dict(self.env, GITHUB_RUN_ID="12")
        env.update(params)
        executer("verifier", env, self.now+timedelta(minutes=minutes))
        return Path(env["GITHUB_OUTPUT"]).read_text().splitlines()[-1] == "monter=oui"

    def test_deux_demandes_serialisees(self):
        self.assertTrue(self.autorise())
        self.noter()
        self.assertFalse(self.autorise())
        self.assertTrue(self.autorise(15))
        self.assertNotIn("fictif", (self.root/"out").read_text())

    def test_variantes(self):
        self.noter()
        for k, v in dict(OPTIONS_SUPP="--debut 0:08", I_SOURCE="bis.wav", I_TITRE="Soleil",
                         I_VISUELS="banque", I_NB="2", MODE_DEMO="true").items():
            self.assertTrue(self.autorise(**{k:v}))

    def test_partiel(self):
        self.p["statut"] = "partiel"
        self.noter()
        self.assertTrue(self.autorise())
        self.p.update(statut="ok", codes=[])
        self.noter()
        self.assertTrue(self.autorise())

    def test_refus_ou_perte(self):
        self.noter()
        self.write("decisions", {"x":{"statut":"rejete"}})
        self.assertTrue(self.autorise())
        self.write("decisions", {})
        self.write("clips", [])
        self.assertTrue(self.autorise())

    def test_mauvais_passage(self):
        self.p["id"] = "autre"
        with self.assertRaises(RuntimeError):
            self.noter()
        self.assertTrue(self.autorise())
