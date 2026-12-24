import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from outils import sync_artifact as salle


class Projection(unittest.TestCase):
    def setUp(self):
        self.c = {"id":"faux", "code":"M0001", "video":{"type":"release"}}

    def liste(self, asset, decision=None):
        return list(salle.a_preparer([self.c, self.c], {"faux":asset}, {"faux":decision}))

    def test_affiche_seule(self):
        self.assertEqual(self.liste({"affiche":"fictive"}), [self.c])
        self.assertEqual(self.liste({"video":"fictive"}), [])

    def test_opposition(self):
        self.assertFalse(self.liste({}, {"opposition":True}))
        self.assertFalse(self.liste({}, {"statut":"rejete"}))

    def test_aucune_fiche_vide(self):
        with tempfile.TemporaryDirectory() as t, patch.object(salle, "DONNEES", Path(t)):
            d = Path(t)/"data"
            d.mkdir()
            salle.ecrire(d/"clips.json", [self.c])
            for video in ("", "fictive"):
                salle.ecrire(d/"assets_artifact.json", {"faux":{"video":video}})
                salle.ecritures(Path(t))
                lot = json.loads((Path(t)/"ecritures.json").read_text())
                self.assertEqual(sum(x["collection"]=="clips" for x in lot), int(bool(video)))
