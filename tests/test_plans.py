import subprocess
import tempfile
import unittest
from pathlib import Path

from musique import banque, plans, visuels


def video(chemin: Path) -> Path:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=30:duration=12",
                    "-f", "lavfi", "-i", "mandelbrot=size=720x1280:rate=30", "-filter_complex",
                    "[1]trim=duration=12,setpts=PTS-STARTPTS[m];[0][m]concat=n=2:v=1[v]", "-map", "[v]",
                    "-c:v", "libx264", "-preset", "ultrafast", str(chemin)], check=True)
    return chemin


class Plans(unittest.TestCase):
    def test_fenetres_et_empreintes(self):
        for a, b in plans.fenetres(0, 30):
            self.assertTrue(3 <= b - a <= 8)
        self.assertEqual(plans.distance("ff00", "ff00"), 0)
        self.assertEqual(plans.distance("ff00", "ff01"), 1)

    def test_meilleurs_sans_chevauchement(self):
        c = [{"debut": 0, "fin": 5, "score": .9}, {"debut": 3, "fin": 8, "score": .95}, {"debut": 8, "fin": 13, "score": .5}]
        g = plans.meilleurs(c, 60)
        self.assertEqual([(x["debut"], x["fin"]) for x in g], [(3, 8), (8, 13)])

    def test_doublons(self):
        nouveaux = [{"nom": "a#0-5", "empreinte": "ffff0000ffff0000"}, {"nom": "a#5-10", "empreinte": "ffff0000ffff0001"}]
        self.assertEqual(plans.marquer_doublons(nouveaux, {}), 1)
        self.assertEqual(nouveaux[1]["doublon_de"], "a#0-5")

    def test_stockage(self):
        e = plans.estimer_stockage(1000)
        self.assertLess(e["copie_travail_go"], e["originaux_go"])

    def test_decoupe_et_index(self):
        with tempfile.TemporaryDirectory() as d:
            v = video(Path(d) / "route_nuit.mp4")
            deja = {}
            fiche = {"tags": ["route", "nuit"], "type": "generale", "duree": 24}
            deja["route_nuit.mp4"] = fiche
            n = banque.ajouter_plans(deja, "route_nuit.mp4", fiche, v, v)
            self.assertGreaterEqual(n, 2)
            self.assertEqual(fiche["decoupee"], n)
            p = next(dict(x, nom=k, banque="banque-generale") for k, x in deja.items() if x.get("source"))
            self.assertIn("route", p["tags"])
            self.assertTrue(0 <= p["debut"] < p["fin"] <= 24.1)
            self.assertEqual(visuels.chemin_plan(p), v)  # le plan pointe vers le fichier d'origine


if __name__ == "__main__":
    unittest.main()
