"""Tests de l'étape 3 (choix du passage, ordre de priorité). Lancer : python3 -m unittest tests/test_passages.py
Données fictives / de synthèse uniquement."""
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from musique import montage, passages, run


def analyse_fictive(energie, drop=None, repetition=None, tempo=120):
    """1 valeur par temps ; 4 temps par mesure ; 0,5 s par temps (120 BPM)."""
    n = len(energie)
    return {"duree": n * 0.5, "tempo": tempo, "beats": [i * 0.5 for i in range(n)], "phase_mesure": 0,
            "energie": list(energie), "drop": list(drop or [0] * n), "repetition": list(repetition or [0] * n),
            "voix_bande": [0.5] * n, "basses": [0.5] * n}


class Score(unittest.TestCase):
    def test_refrain_seulement_en_dernier_recours(self):
        # morceau calme partout (aucun passage fort) avec un refrain répété au milieu → le refrain reprend la main
        n = 160
        rep = [0.0] * n
        rep[64:112] = [1.0] * 48
        an = analyse_fictive([0.3] * n, repetition=rep)
        ch = passages.choisir(an, [], 1, 15, 25)
        self.assertEqual(ch[0]["source_passage"], "refrain_secours")
        self.assertGreaterEqual(ch[0]["debut"], 30)
        # même morceau avec un drop ailleurs : le drop passe devant le refrain
        dr = [0.0] * n
        dr[20] = 1.0
        ene = [0.3] * n
        ene[20:60] = [0.9] * 40
        an2 = analyse_fictive(ene, drop=dr, repetition=rep)
        ch2 = passages.choisir(an2, [], 1, 15, 25)
        self.assertEqual(ch2[0]["source_passage"], "auto")
        self.assertIn(ch2[0]["type"], ("drop", "montee"))
        self.assertLessEqual(ch2[0]["debut"], 10.5)

    def test_montee(self):
        ene = [0.2] * 40 + [0.9] * 40
        an = analyse_fictive(ene)
        self.assertGreater(passages.montee(an, 20.0, 35.0), 0.9)   # entre pile sur la montée
        self.assertEqual(passages.montee(an, 30.0, 39.0), 0.0)     # déjà en haut : pas de montée

    def test_doute_et_propositions(self):
        an = analyse_fictive([0.8] * 200)   # tout se vaut → doute
        ch = passages.choisir(an, [], 1, 15, 20)
        self.assertTrue(ch[0].get("doute"))
        self.assertGreaterEqual(len(ch[0]["alternatives"]), 2)
        for a in ch[0]["alternatives"]:   # propositions qui ne chevauchent pas le passage choisi
            self.assertFalse(a["debut"] < ch[0]["fin"] - 0.1 and ch[0]["debut"] + 0.1 < a["fin"])


    def test_propositions_sans_passage_deja_fait(self):
        an = analyse_fictive([0.8] * 200)
        ch = passages.choisir(an, [], 1, 15, 20, deja=[(0.0, 60.0)])
        for a in ch[0]["alternatives"]:
            self.assertGreaterEqual(a["debut"], 59.9)


class Priorites(unittest.TestCase):
    def setUp(self):
        self.an = analyse_fictive([0.5] * 400)
        self.logs = []
        self.log = lambda m, n="info": self.logs.append(m)

    def prio(self, params, fiche):
        return run._passage_prioritaire(params, fiche, self.an, Path("inexistant.wav"), 15, 30, self.log)

    def test_ordre(self):
        fiche = {"cle": "x", "sons": {"Mon Son": {"passage_impose": "1:00-1:20", "passage_tiktok": "0:30-0:50"}}}
        p = self.prio({"titre": "mon son", "debut": "0:10", "fin": "0:30"}, fiche)
        self.assertEqual((p[0]["source_passage"], p[0]["debut"]), ("impose", 10.0))       # 1. imposé
        p = self.prio({"titre": "MON SON"}, fiche)
        self.assertEqual((p[0]["source_passage"], p[0]["debut"]), ("campagne", 60.0))     # 1. campagne
        del fiche["sons"]["Mon Son"]["passage_impose"]
        p = self.prio({"titre": "Mon Son"}, fiche)
        self.assertEqual((p[0]["source_passage"], p[0]["type"], p[0]["debut"]), ("tiktok", "tiktok", 30.0))  # 2.
        self.assertEqual(self.prio({"titre": "Autre"}, fiche), [], "rien de noté → choix automatique")

    def test_reference_illisible(self):
        p = self.prio({"titre": "x", "reference": "introuvable_xyz.mp4"}, {"cle": "x"})
        self.assertEqual(p, [])
        self.assertTrue(any("choix automatique" in m for m in self.logs))


class Reference(unittest.TestCase):
    def test_retrouve_un_extrait_et_refuse_un_autre_son(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            son = montage.demo_son(d / "son.wav", 96, 90)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "40", "-t", "12", "-i", str(son),
                            "-af", "volume=-6dB", "-c:a", "aac", "-b:a", "48k", str(d / "ref.m4a")], check=True)
            r = passages.trouver_reference(son, d / "ref.m4a")
            self.assertIsNotNone(r)
            self.assertAlmostEqual(r["debut"], 40.0, delta=0.5)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=d=12:c=pink",
                            "-c:a", "aac", str(d / "bruit.m4a")], check=True)
            self.assertIsNone(passages.trouver_reference(son, d / "bruit.m4a"))

    def test_passage_reference_cale(self):
        an = analyse_fictive([0.5] * 400)
        p = passages.passage_reference({"debut": 41.3, "fin": 49.0, "similarite": 0.99, "ecart": 3}, an, 15, 30)
        self.assertEqual(p["source_passage"], "tiktok")
        self.assertGreaterEqual(p["fin"] - p["debut"], 14.5)   # ramené à la durée minimale
        self.assertEqual(p["debut"] % 2.0, 0.0)                # calé sur une mesure (2 s à 120 BPM)
        self.assertLessEqual(p["debut"], 41.3, "commence AVANT l'endroit retrouvé")
        self.assertLessEqual(p["fin"] - p["debut"], 30.05)


if __name__ == "__main__":
    unittest.main()
