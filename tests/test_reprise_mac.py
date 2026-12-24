"""Imports isolés : fichiers silencieux, vraie file SQLite, aucune connexion."""
import json
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from agent.base import Base
from agent import taches
from musique import medias


class Reprise(unittest.TestCase):
    def test_retour_import(self):
        self.synchro()
        job = self.base.prochaine()
        copie = self.file.rename(self.file.with_suffix(".part"))
        self.ctx.cfg["essais_max"] = 1
        self.assertEqual(taches.executer(self.ctx, job), "abandon")
        copie.rename(self.file)
        self.assertEqual(self.synchro()["import"], 1)
        self.assertEqual(self.synchro()["import"], 0)
        suite = self.base.prochaine()
        self.assertEqual(job["id"], suite["id"])
        self.assertEqual(taches.executer(self.ctx, suite), "faite")
        self.ranger.assert_called_once()

    def test_import_ne_change_pas_de_campagne(self):
        self.synchro()
        job = self.base.prochaine()
        self.base.echouer(job["id"], "SOURCE_MANQUANTE : fichier retiré du dossier d'import", 1)
        self.candidat["campagne_id"] = "autre"
        self.synchro()
        self.assertIsNone(self.base.prochaine())

    def test_import_abandon_qualite_conserve(self):
        self.synchro()
        job = self.base.prochaine()
        self.base.echouer(job["id"], "QUALITE_INSUFFISANTE", 1)
        self.synchro()
        self.assertIsNone(self.base.prochaine())

    def test_panne_privee_et_retour(self):
        self.ctx.mettre_a_jour.side_effect = [False, RuntimeError("faux-secret"), False, False, False, False]
        self.base.ajouter("synchroniser", "synchro-test", {})
        with patch.object(taches, "besoins_locaux", return_value=[self.candidat]) as recherche:
            self.assertEqual(taches.executer(self.ctx, self.base.prochaine()), "attente")
            recherche.assert_not_called()
            self.assertTrue(self.file.exists())
            self.assertFalse(self.base.lire_etat("derniere_synchro"))
            self.assertNotIn("faux-secret", str(self.base.journal()))
            self.assertIsNone(self.base.prochaine())
            self.base.c.execute("UPDATE taches SET prochain=NULL")
            self.assertEqual(taches.executer(self.ctx, self.base.prochaine()), "faite")
            self.synchro()
            job = self.base.prochaine()
            self.assertEqual(json.loads(job["params"])["campagne_id"], "faux")
            self.assertEqual(taches.executer(self.ctx, job), "faite")
            self.ranger.assert_called_once()
            self.assertIsNone(self.base.prochaine())

    def test_exception_recherche_pas_import_brut(self):
        with patch.object(taches, "besoins_locaux", side_effect=OSError("fictif")):
            with self.assertRaisesRegex(RuntimeError, "RECHERCHE_INDISPONIBLE"):
                taches.synchroniser(self.ctx, {})
        self.assertIsNone(self.base.prochaine())
        self.assertTrue(self.file.exists())
        self.assertEqual(self.synchro()["import"], 1)

    def test_code_indisponible_donnees_fraiches(self):
        self.ctx.mettre_a_jour.side_effect = [OSError("faux-secret"), False]
        self.assertEqual(self.synchro()["import"], 1)
        self.assertNotIn("faux-secret", str(self.base.journal()))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        self.file = d / "a-importer" / "azur" / "brut.wav"
        self.file.parent.mkdir(parents=True)
        with wave.open(str(self.file), "wb") as w:
            w.setparams((1, 2, 44100, 0, "NONE", "NONE"))
            w.writeframes(bytes(44100 * 2))
        self.base = Base(d / "tests.db")
        self.addCleanup(self.base.c.close)
        self.ranger = Mock(return_value="release:sons/azur_bleu-nuit.wav")
        self.ctx = SimpleNamespace(base=self.base, cfg=dict(chercher_sur_mac=True, github_code="code",
            github_donnees="data"), reel=True, donnees=d, code=d, medias=d/"data"/"medias.json",
            import_=self.file.parent.parent, mettre_a_jour=Mock(return_value=False), ranger=self.ranger,
            apres=lambda _: None, sauver_donnees=Mock())
        self.candidat = dict(chemin=str(self.file), titre="Bleu Nuit", artiste="azur", campagne_id="faux")
        self.params = dict(self.candidat, sha256=taches.empreinte_fichier(self.file))

    def synchro(self):
        with patch.object(taches, "besoins_locaux", return_value=[self.candidat]):
            return taches.synchroniser(self.ctx, {})

    def test_import_unique(self):
        self.synchro()
        self.synchro()
        job = self.base.prochaine()
        self.assertEqual(job["type"], "importer")
        self.assertIsNone(self.base.prochaine())
        self.assertEqual(taches.executer(self.ctx, job), "faite")
        self.assertEqual(self.ranger.call_args.args[1], "sons")
        self.assertEqual(self.ranger.call_args.args[0].name, "azur_bleu-nuit.wav")
        self.assertFalse(self.file.exists())
        fiche = next(iter(medias.charger(self.ctx.medias)["medias"].values()))
        self.assertEqual(fiche["campagnes"], ["faux"])

    def test_reprise_reelle(self):
        self.ranger.side_effect = [OSError("hors ligne"), "release:sons/azur_bleu-nuit.wav"]
        self.synchro()
        self.assertEqual(taches.executer(self.ctx, self.base.prochaine()), "attente")
        self.assertTrue(self.file.exists())
        self.base.c.execute("UPDATE taches SET prochain=NULL")
        self.assertEqual(taches.executer(self.ctx, self.base.prochaine()), "faite")
        self.assertEqual(self.ranger.call_count, 2)
        fiches = list(medias.charger(self.ctx.medias)["medias"].values())
        self.assertEqual(len(fiches), 1)
        self.assertNotIn("a_deposer", fiches[0])
        self.assertEqual(fiches[0]["emplacements"], ["release:sons/azur_bleu-nuit.wav"])

    def test_registre_indisponible(self):
        self.ctx.sauver_donnees.side_effect = [OSError("conflit"), None]
        with self.assertRaises(OSError):
            taches.importer(self.ctx, self.params)
        self.assertTrue(self.file.exists())
        taches.importer(self.ctx, self.params)
        self.assertEqual(self.ranger.call_count, 1)
        self.assertFalse(self.file.exists())

    def test_remplacement(self):
        self.file.write_bytes(b"remplacement")
        with self.assertRaisesRegex(RuntimeError, "contenu changé"):
            taches.importer(self.ctx, self.params)
        self.ranger.assert_not_called()

    def test_simulation_puis_reel(self):
        self.ctx.reel = False
        self.synchro()
        taches.executer(self.ctx, self.base.prochaine())
        self.ctx.reel = True
        self.assertEqual(self.synchro()["import"], 1)

    def test_conflit_artiste(self):
        self.candidat["artiste"] = "autre"
        self.synchro()
        self.assertIsNone(self.base.prochaine())

    def test_archive_preservee(self):
        archive = self.ctx.donnees / "importes" / "azur" / self.file.name
        archive.parent.mkdir(parents=True)
        archive.write_bytes(b"original")
        taches.importer(self.ctx, self.params)
        self.assertEqual(archive.read_bytes(), b"original")
        self.assertEqual(len(list(archive.parent.iterdir())), 2)
