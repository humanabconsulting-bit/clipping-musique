"""Chantier 6 (complément « comptes ») : la typographie bleue de démonstration est un style À PART.
Le rose validé (ROSE_BPLUS_CODEX_MASTER_V1) et l'orange A6 restent identiques, au bit près. Mots neutres."""
import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from musique import bleu_codex, neon, rose_codex, texte

RACINE = Path(__file__).resolve().parent.parent
MOTS = [{"mot": m, "debut": 0.3 + i, "fin": 1.0 + i} for i, m in enumerate(["Lumière", "du", "matin", "Horizon"])]
A6 = {"variante": "A6"}


def ass_rose(d: Path, masque: bool) -> bytes:
    avant = (texte.INTENSITE, texte.CALLI_MASQUE_SEUL)
    texte.INTENSITE, texte.CALLI_MASQUE_SEUL = "calligraphie", masque
    try:
        return texte.fichier_ass(d / "r.ass", 5.0, "", "", MOTS, style_paroles="neon", couleurs=("#FFFFFF", "#81D8D0")).read_bytes()
    finally:
        texte.INTENSITE, texte.CALLI_MASQUE_SEUL = avant


def ass_orange(d: Path) -> bytes:
    avant = texte.IDENTITE
    texte.IDENTITE = dict(A6)
    try:
        return texte.fichier_ass(d / "o.ass", 5.0, "", "", MOTS, style_paroles="neon_rouge").read_bytes()
    finally:
        texte.IDENTITE = avant


def image_rose() -> bytes:
    g = np.random.default_rng(7)
    decor = g.uniform(0, 90, (96, 64, 3)).astype(np.float32)
    alpha = np.zeros((96, 64), dtype=np.float32)
    alpha[40:56, 12:52] = 1.0
    return np.clip(rose_codex.composer(decor, alpha), 0, 255).astype(np.uint8).tobytes()


def constantes(module) -> dict:
    return {k: repr(v) for k, v in vars(module).items() if k.isupper()}


class RoseEtOrangeIntacts(unittest.TestCase):
    def test_rendus_identiques_avant_et_apres_le_bleu(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            avant = (ass_rose(d, False), ass_rose(d, True), ass_orange(d), image_rose(),
                     constantes(texte), constantes(rose_codex), constantes(neon))
            # toute la chaîne bleue : masque des lettres + composition des trois variantes
            masque = bleu_codex.masque_ass(d / "b.ass", 5.0, MOTS).read_bytes()
            decor = np.full((96, 64, 3), 20, dtype=np.float32)
            alpha = np.zeros((96, 64), dtype=np.float32)
            alpha[40:56, 12:52] = 1.0
            for profil in bleu_codex.PROFILS.values():
                bleu_codex.composer(decor.copy(), alpha, profil)
            apres = (ass_rose(d, False), ass_rose(d, True), ass_orange(d), image_rose(),
                     constantes(texte), constantes(rose_codex), constantes(neon))
            self.assertEqual(avant, apres)
            self.assertEqual(masque, avant[1])          # mêmes lettres que la référence : police, taille, apparition
            self.assertEqual((texte.INTENSITE, texte.CALLI_MASQUE_SEUL, texte.IDENTITE), ("normal", False, {}))

    def test_parametres_de_la_reference_rose(self):
        self.assertEqual((rose_codex.REFERENCE, rose_codex.COEUR, rose_codex.DIRECTION, rose_codex.COUCHES),
                         ("ROSE_BPLUS_CODEX_MASTER_V1", (255, 128, 191), (1.0, 0.07, 0.42), ((36, 0.72), (12, 0.74), (4, 0.58))))
        self.assertEqual((texte.CALLI_ROSE_MASTER, texte.CALLI_HALO, texte.POLICE_CALLI), ("#FF80BF", "#DA76A2", "Monsieur La Doulaise"))

    def test_fichiers_de_rendu_existants_non_modifies(self):
        """Par rapport à la branche principale : aucun octet changé dans les moteurs de rendu rose et orange."""
        r = subprocess.run(["git", "rev-parse", "--verify", "-q", "origin/main"], cwd=RACINE, capture_output=True, text=True)
        if r.returncode != 0:
            self.skipTest("origin/main absent de cette copie")
        fichiers = ["musique/texte.py", "musique/rose_codex.py", "musique/neon.py", "musique/kinetique.py", "musique/montage.py",
                    "musique/montage_beat.py", "musique/rose_codex.py", "docs/ROSE_BPLUS_CODEX_MASTER_V1.md"]
        # 02/01 : musique/controle_typo.py lit désormais la référence du compte dans les réglages (demande du propriétaire) ;
        # ses diagnostics pour les deux comptes en place sont prouvés identiques dans tests/test_compte3.py. Son contrôle
        # de la couleur rose, lui, ne doit pas avoir bougé d'un caractère :
        avant = subprocess.run(["git", "show", "origin/main:musique/controle_typo.py"], cwd=RACINE, capture_output=True, text=True).stdout
        apres = (RACINE / "musique/controle_typo.py").read_text()
        debut = "# ---- 30/12 : CONTRÔLE COLORIMÉTRIQUE RÉEL APRÈS EXPORT"
        self.assertIn(debut, avant)
        self.assertEqual(avant[avant.index(debut):], apres[apres.index(debut):])
        mil = lambda s: s[s.index("# ------------------------------------------------------------------ catégories"):s.index(debut)]  # noqa: E731
        self.assertEqual(mil(avant), mil(apres))
        for f in fichiers:
            base = subprocess.run(["git", "show", f"origin/main:{f}"], cwd=RACINE, capture_output=True)
            if base.returncode != 0:
                continue
            self.assertEqual(hashlib.sha256(base.stdout).hexdigest(), hashlib.sha256((RACINE / f).read_bytes()).hexdigest(), f)


class Bleu(unittest.TestCase):
    def test_style_nomme_a_part_et_non_branche(self):
        self.assertTrue(all(n.startswith("BLEU_") and n.endswith("_DEMO_V1") for n in bleu_codex.PROFILS))
        self.assertEqual(bleu_codex.PROFILS["BLEU_TIFFANY_DEMO_V1"]["coeur"], (129, 216, 208))     # #81D8D0, couleur de la marque
        self.assertGreaterEqual(len(bleu_codex.PROFILS), 2)
        for f in sorted((RACINE / "musique").glob("*.py")):
            if f.name != "bleu_codex.py":
                self.assertNotIn("bleu_codex", f.read_text(), f.name)       # aucun rendu de production ne l'appelle
        self.assertNotIn("rose_codex", (RACINE / "musique" / "bleu_codex.py").read_text().split('"""', 2)[2])

    def test_lettres_nettes_et_bleues(self):
        decor = np.full((120, 120, 3), 24, dtype=np.float32)
        alpha = np.zeros((120, 120), dtype=np.float32)
        alpha[50:70, 30:90] = 1.0
        for nom, p in bleu_codex.PROFILS.items():
            img = bleu_codex.composer(decor.copy(), alpha, p)
            np.testing.assert_allclose(img[60, 60], p["coeur"], atol=0.01)  # cœur opaque : la couleur exacte, aucun flou
            halo = img[46, 60]                                              # juste au-dessus des lettres
            self.assertGreater(halo[2], halo[0] + 40, nom)                  # lueur bleue, pas grise
            self.assertLess(abs(float(img[0, 0].mean()) - 24), 12, nom)     # loin des lettres : décor presque intact
            self.assertTrue(np.isfinite(img).all())


if __name__ == "__main__":
    unittest.main()
