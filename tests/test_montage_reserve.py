"""Chantier 1 : le montage réserve son passage dans le dépôt de données AVANT le rendu (vrai Git local, aucun rendu)."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from musique import registre, run


class Journal:
    def __init__(self):
        self.lignes = []

    def __call__(self, m, *a):
        self.lignes.append(m)


class Passage(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        r = self.r = Path(self.t.name)
        g = lambda *a, cwd=r: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)  # noqa: E731
        g("init", "-q", "--bare", "-b", "main", "dep.git")
        g("clone", "-q", "dep.git", "don")
        for k, v in (("user.name", "t"), ("user.email", "t@t")):
            g("config", k, v, cwd=r / "don")
        g("checkout", "-q", "-B", "main", cwd=r / "don")
        (r / "don/data").mkdir()
        (r / "don/data/clips.json").write_text("[]")
        g("add", ".", cwd=r / "don")
        g("commit", "-q", "-m", "base", cwd=r / "don")
        g("push", "-q", "origin", "main", cwd=r / "don")
        self.cfg = {"agence": {"chef_v2": True}}
        d = r / "don/data"
        self.p = [patch.object(run, "DATA", d), patch.object(run, "CLIPS", d / "clips.json"), patch.object(run, "sauver_etat"),
                  patch.object(run, "reglages", lambda: self.cfg), patch.object(run, "sur_github", lambda: True),
                  patch.object(run.passages, "choisir", lambda an, mots, n, a, b, deja=None: [] if self.epuise else [
                      {"debut": 90.0, "fin": 120.0, "score": 1, "type": "refrain", "details": {}}])]
        self.epuise = False
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        self.t.cleanup()

    def monter(self, code, compte, debut, **k):
        c = {"id": code, "code": code, "artiste": "a", "titre_son": "Morceau", "source": "a.mp3", "debut": debut, "fin": debut + 30, "duree": 30, **k}
        log = Journal()
        run.reserver_passages({"candidats": [c], "prets": []}, {"compte": compte, "duree": "30-45"}, self.cfg, log)
        return c, log.lignes

    def reserves(self):
        t = subprocess.run(["git", "show", "main:data/reservations_extraits.json"], cwd=self.r / "dep.git", capture_output=True, text=True)
        return {x["code"]: x for x in json.loads(t.stdout or "[]")}

    def test_deuxieme_compte_prend_un_autre_passage(self):
        self.monter("M0001", "@un", 10)
        c, _ = self.monter("M0002", "@deux", 20)
        self.assertEqual(c["debut"], 90.0)
        self.assertEqual({k: v["debut"] for k, v in self.reserves().items()}, {"M0001": 10, "M0002": 90.0})

    def test_meme_compte_libre(self):
        self.monter("M0001", "@un", 10)
        self.assertEqual(self.monter("M0002", "@un", 20)[0]["debut"], 20)

    def test_passage_impose_ou_dernier_garde_et_signale(self):
        self.monter("M0001", "@un", 10)
        self.assertEqual(self.monter("M0002", "@deux", 10, source_passage="campagne")[0]["passage_partage"], "impose")
        self.epuise = True
        c, log = self.monter("M0003", "@deux", 10)
        self.assertEqual((c["debut"], c["passage_partage"]), (10, "aucun_autre"))
        self.assertIn("jamais le même jour", " ".join(log))

    def test_depot_injoignable_le_montage_continue(self):
        with patch.object(registre, "Verrou", side_effect=RuntimeError("réseau")):
            c, _ = self.monter("M0001", "@un", 10)
        self.assertTrue(c["reservation_absente"])

    def test_interrupteur_coupe_rien_nest_ecrit(self):
        self.cfg = {"agence": {}}
        self.monter("M0001", "@un", 10)
        self.assertEqual(self.reserves(), {})


if __name__ == "__main__":
    unittest.main()
