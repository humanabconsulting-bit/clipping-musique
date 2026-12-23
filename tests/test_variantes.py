"""Tests de l'étape 2 (vidéos vraiment différentes). Lancer : python3 -m unittest tests/test_variantes.py
Données fictives uniquement."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from musique import variantes, visuels


def plan(nom, duree=20.0, mouvement=0.5):
    return {"nom": nom, "duree": duree, "mouvement": mouvement, "origine": "lifestyle", "tags": [],
            "orientation": "vertical", "couleurs": [], "luminosite": 0.5}


SEGS = [(0.0, 2.0, 0.5), (2.0, 4.0, 0.5), (4.0, 6.0, 0.8), (6.0, 8.0, 0.3)]


class Ouvertures(unittest.TestCase):
    def test_meme_son(self):
        clips = [{"code": "M1", "artiste": "a", "titre_son": "Été Fou"},
                 {"code": "M2", "artiste": "a", "titre_son": "ete fou"},
                 {"code": "M3", "artiste": "b", "titre_son": "Été Fou"},
                 {"code": "M4", "artiste": "a", "titre_son": ""}]
        self.assertEqual([c["code"] for c in variantes.meme_son(clips, "a", "ÉTÉ  FOU")], ["M1", "M2"])
        self.assertEqual(variantes.meme_son(clips, "a", ""), [], "sans titre : aucune comparaison")
        self.assertEqual([c["code"] for c in variantes.meme_son(clips, "a", "ete fou", sauf="M1")], ["M2"])

    def test_ouverture_jamais_reprise(self):
        plans = [plan("villa.mp4"), plan("yacht.mp4"), plan("route.mp4")]
        deja = {}
        premiers = []
        for k in range(3):  # 3 vidéos du même son : 3 ouvertures différentes
            choix = visuels.choisir_plans(plans, SEGS, f"graine{k}", ouvertures_interdites=deja)
            premiers.append(choix[0]["nom"])
            deja.setdefault(choix[0]["nom"], []).append(choix[0]["depart"])
        self.assertEqual(len(set(premiers)), 3, premiers)

    def test_ouvertures_lues_dans_clips(self):
        clips = [{"plans": [{"nom": "x.mp4", "depart": 3.0}, {"nom": "y.mp4", "depart": 1}]}, {"plans": []}]
        self.assertEqual(variantes.ouvertures(clips), {"x.mp4": [3.0]})


class MemeMoment(unittest.TestCase):
    def test_jamais_le_meme_moment_deux_fois(self):
        plans = [plan("seule.mp4", duree=30.0)]
        segs = [(i * 2.0, i * 2.0 + 2.0, 0.5) for i in range(6)]
        choix = visuels.choisir_plans(plans, segs, "g")
        f = [(x["depart"], x["depart"] + x["duree"]) for x in choix]
        for i, (a, b) in enumerate(f):
            for c, d in f[i + 1:]:
                self.assertFalse(a < d and c < b, f"chevauchement {f}")

    def test_depart_libre(self):
        self.assertEqual(variantes.depart_libre(10, 2, [], 3.0), 3.0)
        self.assertIsNone(variantes.depart_libre(4, 2, [(0, 2), (2, 4)], 0))
        d = variantes.depart_libre(10, 2, [(2, 4)], 2.5)
        self.assertFalse(variantes.chevauche([(2, 4)], d, 2))


class Empreintes(unittest.TestCase):
    def test_distance(self):
        self.assertEqual(variantes.distance("0" * 16, "0" * 16), 0)
        self.assertEqual(variantes.distance("0" * 16, "f" * 16), 64)
        self.assertEqual(variantes.distance(None, "0" * 16), 64)

    def test_comparer(self):
        emp = {"debut": "00000000000000ff", "images": ["0" * 16] * 8}
        pareil = {"code": "M7", "empreinte": {"debut": "00000000000000fe", "images": ["0" * 16] * 8}}
        autre = {"code": "M8", "empreinte": {"debut": "ffffffff00000000", "images": ["f" * 16] * 8}}
        r = variantes.comparer({}, emp, [autre, pareil])
        self.assertEqual(r["meme_debut"], "M7")
        self.assertEqual(r["quasi_doublon"], "M7")
        r = variantes.comparer({}, emp, [autre])
        self.assertNotIn("meme_debut", r)
        self.assertNotIn("quasi_doublon", r)

    def test_plans_communs(self):
        a = [{"nom": "b.mp4", "depart": 1.0}, {"nom": "b.mp4", "depart": 3.0}, {"nom": "x.mp4", "depart": 0}]
        b = [{"nom": "b.mp4", "depart": 1.2}, {"nom": "b.mp4", "depart": 3.1}, {"nom": "y.mp4", "depart": 0}]
        r = variantes.comparer({"plans": a}, {"debut": None, "images": []}, [{"code": "M9", "plans": b}])
        self.assertEqual(r["quasi_doublon"], "M9")

    def test_empreinte_video(self):
        with tempfile.TemporaryDirectory() as d:
            v1, v2 = Path(d) / "a.mp4", Path(d) / "b.mp4"
            for v, src in ((v1, "testsrc2"), (v2, "mandelbrot")):
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"{src}=s=270x480:r=30",
                                "-t", "3", "-pix_fmt", "yuv420p", str(v)], check=True)
            e1, e1b, e2 = variantes.empreinte(v1, 3), variantes.empreinte(v1, 3), variantes.empreinte(v2, 3)
            self.assertEqual(len(e1["images"]), variantes.NB_IMAGES)
            self.assertEqual(e1, e1b, "même vidéo → même empreinte")
            self.assertGreater(variantes.distance(e1["debut"], e2["debut"]), variantes.SEUIL_DEBUT)


if __name__ == "__main__":
    unittest.main()
