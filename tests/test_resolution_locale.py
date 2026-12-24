import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

from agent import taches
from musique import agence, recuperation as r


class Local(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.d = self.root / "a-importer"
        self.d.mkdir()
        self.f = self.d / "inconnu.flac"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono",
                        "-t", "82", "-metadata", "artist=Les Rives", "-metadata", "title=Bleu Nuit",
                        str(self.f)], check=True)

    def test_tags(self):
        res = r.depuis_mac([self.d], "lesrives", "LesRives", "Bleu-Nuit")
        self.assertEqual(res[0]["alertes"], [])
        self.assertEqual(res[0]["info"]["duree"], 82)

    def test_conflit(self):
        self.f.rename(self.d / "autre_bleu-nuit.flac")
        self.assertFalse(r.depuis_mac([self.d], "autre", "Autre", "Bleu Nuit"))

    def test_cache(self):
        s = Mock(wraps=r.sonder)
        cache = {}
        for titre in ("Bleu Nuit", "Lune"):
            r.depuis_mac([self.d], "lesrives", "Les Rives", titre, s, cache=cache)
        self.assertEqual(s.call_count, 1)

    def test_dossier_general(self):
        s = Mock()
        r.depuis_mac([self.root], "lesrives", "Les Rives", "Lune", s)
        s.assert_not_called()

    def test_sans_audio(self):
        s = lambda f: dict(lisible=True, son=False)
        self.assertFalse(r.depuis_mac([self.d], "lesrives", "Les Rives", "Inconnu", s))

    def test_lien(self):
        (self.d / "copie.flac").symlink_to(self.f)
        self.assertEqual(len(list(r.index_mac([self.d]))), 1)

    def test_panne_isolee(self):
        (self.d / "erreur.mp3").touch()
        def s(f):
            if f.suffix == ".mp3":
                raise subprocess.TimeoutExpired("ffprobe", 1)
            return r.sonder(f)
        self.assertEqual(len(r.depuis_mac([self.d], "lesrives", "Les Rives", "Bleu Nuit", s)), 1)

    def test_album_apres_six(self):
        for d in ("config", "data"):
            (self.root / d).mkdir()
        a = dict(cle="lesrives", nom="Les Rives", accord=True)
        c = dict(titre="Les Rives - Album Lumière", brief="")
        (self.root / "config/reglages.json").write_text(json.dumps(dict(artistes=[a])))
        (self.root / "data/campagnes.json").write_text(json.dumps(dict(campagnes={"test": c})))
        with patch.object(agence, "releases_assets", return_value={}), \
             patch.object(agence, "evaluer", return_value={"decision": "PRODUIRE"}), \
             patch.object(agence, "trouver_artiste", return_value=a), \
             patch.object(r, "tracklist_deezer", return_value=[f"Piste {i}" for i in range(6)] + ["Bleu Nuit"]):
            res = taches.besoins_locaux(SimpleNamespace(donnees=self.root), [self.d])
        self.assertEqual([x["titre"] for x in res], ["Bleu Nuit"])
