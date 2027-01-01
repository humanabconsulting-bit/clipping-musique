"""01/01 : les deux récupérations lancées à la main respectent aussi l'arrêt « ressources »."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from musique import deposer, ressources


class Chemins(unittest.TestCase):
    def dossier(self, suspendu):
        d = Path(tempfile.mkdtemp())
        (d / "data").mkdir()
        (d / "data" / "campagnes.json").write_text('{"campagnes": {}}')
        (d / "data" / "suspensions.json").write_text(json.dumps({"composants": {"ressources": {"suspendu": suspendu}}}))
        return d

    def test_ressources(self):
        for s, n in ((True, 0), (False, 1)):
            with mock.patch.object(ressources, "donnees", lambda d=self.dossier(s): d), mock.patch.object(ressources, "traiter", return_value=[]) as t, \
                    mock.patch.object(ressources.medias, "charger", return_value={}), mock.patch.object(ressources.medias, "sauver"), \
                    mock.patch.object(ressources, "charger_suivi", return_value={}), mock.patch.object(ressources, "sauver_suivi"), \
                    mock.patch.object(ressources, "file_attente", return_value=[]):
                ressources.main(["--reel"])
            self.assertEqual(t.call_count, n)

    def test_deposer(self):
        for s, n in ((True, 0), (False, 1)):
            with mock.patch.object(deposer, "DONNEES", self.dossier(s)), mock.patch.object(deposer, "recuperer", side_effect=SystemExit) as r, \
                    mock.patch("sys.argv", ["x", "--dossier", "sons", "--lien", "http://x"]):
                try:
                    deposer.main()
                except SystemExit:
                    pass
            self.assertEqual(r.call_count, n)


if __name__ == "__main__":
    unittest.main()
