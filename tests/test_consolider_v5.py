"""Consolidation (31/12) : réglage ON/OFF jamais écrasé, réservations et gains repris des branches des tâches planifiées."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from outils import consolider_branches as cb


def sh(d, *a):
    subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)


class TestV5(unittest.TestCase):
    def test_branche_reelle(self):
        with tempfile.TemporaryDirectory() as t:
            o, d = Path(t) / "o.git", Path(t) / "d"
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(o)], check=True)
            subprocess.run(["git", "clone", "-q", str(o), str(d)], check=True, capture_output=True)
            w = lambda f, v: ((d / f).parent.mkdir(parents=True, exist_ok=True), (d / f).write_text(json.dumps(v)))  # noqa: E731
            for f, v in {"journal_2424": {"entrees": []}, "assets_artifact": {}, "decisions": {}, "campagnes": {"campagnes": {}},
                         "agence": {}, "publications_2424": {"publications": {}}, "bibliotheque_2424": {"campagnes": {}},
                         "soumissions_2424": {}, "mode_soumission": {"auto": False, "revision": "main"},
                         "tentatives_2424/1": {"statut": "TENTATIVE", "le": "2"}}.items():
                w(f"data/{f}.json", v)
            sh(d, "checkout", "-q", "-b", "main"); sh(d, "add", "."); sh(d, "commit", "-qm", "a"); sh(d, "push", "-q", "origin", "main")
            sh(d, "checkout", "-q", "-b", "claude/x")
            w("data/mode_soumission.json", {"auto": True, "revision": "vieux"})
            w("data/tentatives_2424/1.json", {"statut": "ANNULEE", "le": "1"})
            w("data/tentatives_2424/2.json", {"statut": "TENTATIVE", "le": "3"})
            w("data/revenus_2424.json", {"maj": "3", "campagnes": {"C": {"lu_le": "3", "total": 76}}, "releves": [{"le": "3", "campagne": "C", "compte": "@a", "centimes": 76}]})
            sh(d, "add", "."); sh(d, "commit", "-qm", "b"); sh(d, "push", "-q", "origin", "claude/x"); sh(d, "checkout", "-q", "main")
            r = cb.consolider(d, ecrire=True)
            lu = lambda f: json.loads((d / "data" / f).read_text())  # noqa: E731
            self.assertEqual(r["autres_fichiers"], [])
            self.assertEqual(lu("mode_soumission.json"), {"auto": False, "revision": "main"})
            self.assertEqual(lu("tentatives_2424/1.json")["statut"], "TENTATIVE")
            self.assertEqual(lu("tentatives_2424/2.json")["le"], "3")
            self.assertEqual(lu("revenus_2424.json")["campagnes"]["C"]["total"], 76)

    def test_gains_lecture_la_plus_recente(self):
        x = {"le": "1", "campagne": "C", "compte": "@a", "centimes": 5}
        main = {"maj": "2", "campagnes": {"C": {"lu_le": "2", "total": 9}}, "releves": [x]}
        r = cb.revenus(main, [{"maj": "1", "campagnes": {"C": {"lu_le": "1", "total": 5}}, "releves": [x]}])
        self.assertEqual((r["campagnes"]["C"]["total"], len(r["releves"])), (9, 1))
        self.assertIsNone(cb.revenus(None, []))


if __name__ == "__main__":
    unittest.main()
