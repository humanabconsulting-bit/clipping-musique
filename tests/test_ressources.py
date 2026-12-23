"""File d'attente des ressources 2424 → registre (sans réseau)."""
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from musique import ressources

CAMP = {
    "a": {"id": "a", "statut_site": "offre", "date_fin": "2027-01-09", "artiste_ou_streamer": "DAKEEZ",
          "ressources": [{"nom": "MASTER AUDIO", "url": "https://www.swisstransfer.com/d/x1"},
                         {"nom": "INTERVIEW 1", "url": "https://www.youtube.com/watch?v=abc"},
                         {"nom": "BOUCLE", "url": "https://vm.tiktok.com/Z1/"},
                         {"nom": "TEASER", "url": "https://f.io/t1"}]},
    "b": {"id": "b", "statut_site": "terminee", "artiste_ou_streamer": "X",
          "ressources": [{"nom": "CLIP", "url": "https://we.tl/t-fini"}]},
    "c": {"id": "c", "statut_site": "en_cours", "date_fin": "2027-01-02", "artiste_ou_streamer": "LECRIME FEAT GIMS",
          "ressources": [{"nom": "EXCLU", "url": "https://we.tl/t-c"}]},
}


class Ressources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp())
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=2",
                        "-f", "lavfi", "-i", "sine=r=44100:d=2", "-c:v", "libx264", "-preset", "ultrafast",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(cls.d / "clip.mp4")], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def setUp(self):
        self.reg, self.suivi = {"version": 1, "medias": {}}, {"version": 1, "liens": {}}

    def test_file_et_ordre(self):
        f = ressources.file_attente(CAMP, self.reg, self.suivi)
        self.assertNotIn("b", {e["campagne"] for e in f}, "campagne terminée ignorée")
        a_recup = [e for e in f if e["action"] == "A_RECUPERER"]
        self.assertEqual([e["hote"] for e in a_recup[:2]], ["we.tl", "www.swisstransfer.com"],
                         "liens qui expirent d'abord, puis campagne qui finit tôt")
        yt = next(e for e in f if "youtube" in e["hote"])
        self.assertEqual(yt["action"], "SOURCE_MANQUANTE")
        self.assertEqual(next(e for e in f if e["nom"] == "MASTER AUDIO")["type"], "master_audio")
        self.assertEqual(next(e for e in f if e["campagne"] == "c")["artiste"], "lecrime")

    def test_suivi_des_essais(self):
        m = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
        cle = lambda u: ressources.empreinte_lien(u)  # noqa: E731
        self.suivi["liens"] = {
            cle("https://www.swisstransfer.com/d/x1"): {"statut": "LIEN_EXPIRE", "essais": 1},
            cle("https://f.io/t1"): {"statut": "VALIDATION_NECESSAIRE", "essais": 3},
            cle("https://vm.tiktok.com/Z1/"): {"statut": "ACCES_REFUSE", "essais": 1,
                                               "dernier": (m - timedelta(hours=1)).isoformat()},
        }
        f = {e["nom"]: e["action"] for e in ressources.file_attente(CAMP, self.reg, self.suivi, m)}
        self.assertEqual(f["MASTER AUDIO"], "LIEN_EXPIRE")
        self.assertEqual(f["TEASER"], "ABANDON")
        self.assertEqual(f["BOUCLE"], "ATTENTE")
        f2 = {e["nom"]: e["action"] for e in ressources.file_attente(CAMP, self.reg, self.suivi, m + timedelta(hours=3))}
        self.assertEqual(f2["BOUCLE"], "A_RECUPERER", "réessai au passage suivant")

    def test_traiter_echec_ne_bloque_pas_et_doublon(self):
        def tel(url, dossier):
            if "swisstransfer" in url:
                raise RuntimeError("LIEN_EXPIRE : page de partage")
            if "tiktok" in url:
                raise ValueError("panne inattendue")
            shutil.copy(self.d / "clip.mp4", dossier / "clip.mp4")
            return [dossier / "clip.mp4"]
        f = ressources.file_attente(CAMP, self.reg, self.suivi)
        faits = ressources.traiter(f, self.reg, self.suivi, maximum=10, telecharger=tel)
        statuts = {x["nom"]: x["resultats"][0]["statut"] for x in faits}
        self.assertEqual(statuts["MASTER AUDIO"], "LIEN_EXPIRE")
        self.assertEqual(statuts["BOUCLE"], "VALIDATION_NECESSAIRE")
        self.assertEqual(statuts["EXCLU"], "QUALITE_VERIFIEE")
        teaser = next(x for x in faits if x["nom"] == "TEASER")["resultats"][0]
        self.assertFalse(teaser["nouveau"], "même fichier par un autre lien : fusionné dans la fiche existante")
        self.assertEqual(len([m for m in self.reg["medias"].values() if m["type"] != "audio"]), 1)
        self.assertTrue(all(any(o.startswith("extrait:") for o in m.get("origines", [])) for m in self.reg["medias"].values()
                            if m["type"] == "audio"), "son extrait automatiquement de la vidéo")
        f2 = {e["nom"]: e["action"] for e in ressources.file_attente(CAMP, self.reg, self.suivi)}
        self.assertEqual(f2["MASTER AUDIO"], "LIEN_EXPIRE")
        self.assertEqual(f2["EXCLU"], "DEJA_LA")
        self.assertEqual(f2["BOUCLE"], "ATTENTE")


if __name__ == "__main__":
    unittest.main()
