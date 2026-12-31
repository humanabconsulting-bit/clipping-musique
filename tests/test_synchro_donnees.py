import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "outils"))
import synchro_donnees as sd  # noqa: E402
from musique import suivi  # noqa: E402

L = "https://www.tiktok.com/@clipgamebybon4/video/123"


class Synchro(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        r = Path(self.t.name)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(r / "o")], check=True)
        self.a, self.b = r / "a", r / "b"
        subprocess.run(["git", "clone", "-q", str(r / "o"), str(self.a)], check=True, stderr=subprocess.DEVNULL)
        sd.g(self.a, "checkout", "-q", "-B", "main")
        self.ecrire(self.a, "journal_2424", {"version": 1, "entrees": [{"t": "1", "evenement": "x"}]})
        self.ecrire(self.a, "publications_2424", {"version": 1, "publications": {}})
        self.ecrire(self.a, "decisions", {"i": {"soumission_2424": "A_SOUMETTRE", "lien_tiktok": L}})
        self.ecrire(self.a, "mode_soumission", {"auto": False})
        (self.a / "note.txt").write_text("1\n")
        self.pousser(self.a)
        subprocess.run(["git", "clone", "-q", str(r / "o"), str(self.b)], check=True)

    def tearDown(self):
        self.t.cleanup()

    def ecrire(self, d, nom, v):
        (d / "data").mkdir(exist_ok=True)
        (d / "data" / f"{nom}.json").write_text(json.dumps(v))

    def lire(self, d, nom):
        return json.loads((d / "data" / f"{nom}.json").read_text())

    def pousser(self, d):
        sd.g(d, "add", "-A")
        sd.g(d, "commit", "-qm", "x")
        sd.g(d, "push", "-q", "origin", "HEAD:main")

    def test_conflit_du_journal_et_envoi_confirme_gardes(self):
        self.ecrire(self.a, "journal_2424", {"version": 1, "entrees": [{"t": "1", "evenement": "x"}, {"t": "3", "evenement": "chef"}]})
        self.ecrire(self.a, "decisions", {"i": {"soumission_2424": "A_SOUMETTRE", "lien_tiktok": L, "statut": "approuve"}})
        self.ecrire(self.a, "mode_soumission", {"auto": False, "maj": "studio"})
        self.pousser(self.a)
        self.ecrire(self.b, "journal_2424", {"version": 1, "entrees": [{"t": "1", "evenement": "x"}, {"t": "2", "evenement": "envoi"}]})
        self.ecrire(self.b, "decisions", {"i": {"soumission_2424": "SOUMISE", "lien_tiktok": L, "soumise_le": "2"}})
        self.ecrire(self.b, "mode_soumission", {"auto": True})
        r = sd.enregistrer(self.b, "envoi", ["data/journal_2424.json", "data/decisions.json", "data/mode_soumission.json"], lambda s: None)
        self.assertEqual(r, 0)
        self.assertEqual([e["evenement"] for e in self.lire(self.b, "journal_2424")["entrees"]], ["x", "envoi", "chef"])
        d = self.lire(self.b, "decisions")["i"]
        self.assertEqual((d["soumission_2424"], d["statut"], d["soumise_le"]), ("SOUMISE", "approuve", "2"))
        self.assertEqual(self.lire(self.b, "mode_soumission"), {"auto": False, "maj": "studio"})   # jamais activé ici
        self.assertEqual(sd.g(self.b, "rev-parse", "HEAD").stdout, sd.g(self.b, "rev-parse", "origin/main").stdout)

    def test_conflit_inconnu_rien_perdu(self):
        (self.a / "note.txt").write_text("2\n")
        self.pousser(self.a)
        (self.b / "note.txt").write_text("3\n")
        self.assertEqual(sd.enregistrer(self.b, "n", ["note.txt"], lambda s: None), 3)
        self.assertEqual((self.b / "note.txt").read_text(), "3\n")
        self.assertEqual(sd.g(self.b, "status", "--porcelain").stdout, "")

    def test_simple_recuperation(self):
        (self.a / "note.txt").write_text("2\n")
        self.pousser(self.a)
        self.assertEqual(sd.main([str(self.b)]), 0)
        self.assertEqual((self.b / "note.txt").read_text(), "2\n")

    def test_push_refuse_reessaye_sans_renvoyer(self):
        self.ecrire(self.b, "publications_2424", {"version": 1, "publications": {L: {"statut": "SOUMISE", "lien": L}}})
        vrai, n = sd.g, []

        def faux(d, *a, ok=True):
            if a[0] == "push":
                n.append(1)
                if len(n) < 3:
                    return subprocess.CompletedProcess(a, 1, "", "")
            return vrai(d, *a, ok=ok)
        sd.g = faux
        try:
            self.assertEqual(sd.enregistrer(self.b, "p", ["data/publications_2424.json"], lambda s: None), 0)
        finally:
            sd.g = vrai
        self.assertEqual(len(n), 3)

    def test_main_interdit_repli_sur_la_branche_de_la_session(self):
        """Les sessions planifiées n'écrivent que sur leur branche claude/* : l'enregistrement est réussi, rien n'est perdu."""
        sd.g(self.b, "checkout", "-q", "-b", "claude/essai")
        self.ecrire(self.b, "publications_2424", {"version": 1, "publications": {L: {"statut": "SOUMISE", "lien": L}}})
        self.ecrire(self.a, "decisions", {"i": {"soumission_2424": "A_SOUMETTRE", "lien_tiktok": L, "statut": "approuve"}})
        self.pousser(self.a)
        vrai, attentes = sd.g, []

        def faux(d, *a, ok=True):
            if a[0] == "push" and a[-1] == "HEAD:main":
                return subprocess.CompletedProcess(a, 1, "", "remote: Permission denied (403)")
            return vrai(d, *a, ok=ok)
        sd.g = faux
        try:
            self.assertEqual(sd.enregistrer(self.b, "p", ["data/publications_2424.json"], attentes.append), 0)
        finally:
            sd.g = vrai
        self.assertEqual(attentes, [])
        self.assertEqual(sd.g(self.b, "ls-remote", "origin", "claude/essai").stdout.split()[0], sd.g(self.b, "rev-parse", "HEAD").stdout.strip())
        self.assertEqual(self.lire(self.b, "decisions")["i"]["statut"], "approuve")


class FaussesAlertes(unittest.TestCase):
    def voir(self, d, pubs):
        dec = {"i": {"campagne": "c", "lien_tiktok": L, **d}}
        r = suivi.verifier({}, [{"id": "i", "code": "M0001"}], dec, {"c": {"statut": "REJOINTE"}}, pubs, datetime.now(timezone.utc))
        return [x["code"] for x in r["a_soumettre"]]

    def test_deja_soumise_jamais_signalee(self):
        self.assertEqual(self.voir({}, {}), ["M0001"])
        self.assertEqual(self.voir({"soumission_2424": "SOUMISE"}, {}), [])
        self.assertEqual(self.voir({"soumise_le": "2026-12-30"}, {}), [])
        self.assertEqual(self.voir({}, {"https://tiktok.com/@clipgamebybon4/video/123?x=1": {"statut": "SOUMISE"}}), [])
        self.assertEqual(self.voir({}, {"cle": {"lien": L}}), [])


if __name__ == "__main__":
    unittest.main()
