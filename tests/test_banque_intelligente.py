"""Tests de l'étape 5 (banque intelligente). Lancer : python3 -m unittest tests/test_banque_intelligente.py
Données fictives ; le modèle OpenCLIP est remplacé par des scores inventés (aucun téléchargement)."""
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from musique import semantique, visuels


def plan(nom, tags=(), tags_auto=(), moments=(), duree=20.0):
    return {"nom": nom, "duree": duree, "tags": list(tags), "tags_auto": list(tags_auto), "moments": list(moments),
            "mouvement": 0.5, "couleurs": [], "luminosite": 0.5, "origine": "generale"}


class Choix(unittest.TestCase):
    PAROLES = [{"debut": 1.0, "fin": 1.4, "mot": "gamos"}]   # « gamos » → ambiance voiture (THEMES)

    def test_video_qui_montre_les_paroles_passe_devant(self):
        plans = [plan("a.mp4"), plan("b.mp4", tags_auto=["voiture"]), plan("c.mp4")]
        ch = visuels.choisir_plans(plans, [(0.0, 3.0, 0.5)], "x", paroles=self.PAROLES)
        self.assertEqual(ch[0]["nom"], "b.mp4")

    def test_nom_du_fichier_reste_prioritaire(self):
        plans = [plan("voiture.mp4", tags=["voiture"]), plan("b.mp4", tags_auto=["voiture"])]
        ch = visuels.choisir_plans(plans, [(0.0, 3.0, 0.5)], "x", paroles=self.PAROLES)
        self.assertEqual(ch[0]["nom"], "voiture.mp4")

    def test_se_place_sur_le_bon_moment(self):
        p = plan("b.mp4", tags_auto=["voiture"], moments=[[2.0, ["villa"]], [12.0, ["voiture"]]])
        ch = visuels.choisir_plans([p], [(0.0, 4.0, 0.5)], "x", paroles=self.PAROLES)
        self.assertEqual(ch[0]["depart"], 10.0)                 # centré sur 12 s

    def test_moment_deja_pris(self):
        p = plan("b.mp4", moments=[[12.0, ["voiture"]], [18.0, ["voiture"]]])
        self.assertEqual(visuels.moment_voulu(p, {"voiture"}, 4.0, [(9.0, 14.0)]), 16.0)
        self.assertIsNone(visuels.moment_voulu(p, {"yacht"}, 4.0, []))


class Analyse(unittest.TestCase):
    def test_tags_et_moments(self):
        noms = list(semantique.CONCEPTS)
        lignes = []
        for vu in ["villa", "voiture", "voiture", "argent"]:
            ligne = np.full(len(noms), 0.01)
            ligne[noms.index(vu)] = 0.8
            lignes.append(ligne)
        imgs = [(float(2 * k), None) for k in range(4)]
        with mock.patch.object(semantique, "disponible", return_value=True), \
                mock.patch.object(semantique, "images", return_value=imgs), \
                mock.patch.object(semantique, "noter_images", return_value=np.array(lignes)):
            r = semantique.analyser(Path("fictif.mp4"))
        self.assertEqual(r["tags_auto"][0], "voiture")          # nette sur 2 images
        self.assertEqual(r["moments"][1], [2.0, ["voiture"]])

    def test_sans_openclip_rien_ne_change(self):
        with mock.patch.object(semantique, "disponible", return_value=False):
            self.assertEqual(semantique.analyser(Path("fictif.mp4")), {})


if __name__ == "__main__":
    unittest.main()
