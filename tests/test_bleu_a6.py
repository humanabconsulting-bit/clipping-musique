"""Style BLEU_A6 : l'écriture orange A6 en bleu. Tout est identique à l'orange sauf quatre couleurs ; l'orange A6
et le rose ne bougent pas. Mots neutres."""
import hashlib
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from musique import bleu_a6, bleu_codex, neon, rose_codex, texte

RACINE = Path(__file__).resolve().parent.parent
MOTS = [{"mot": m, "debut": t0, "fin": t1} for m, t0, t1 in
        [("Lumière", 0.3, 1.0), ("du", 1.1, 1.25), ("matin", 1.25, 1.95), ("Horizon", 2.15, 2.95), ("Silence", 3.2, 3.9)]]
COULEUR = re.compile(r"\\(?:3c|c)&H[0-9A-Fa-f]{6,8}&?")


def orange(d: Path) -> str:
    """L'orange A6 tel que la production le demande au moteur (identité du compte : variante A6)."""
    avant = texte.IDENTITE
    texte.IDENTITE = {"variante": "A6"}
    try:
        return texte.fichier_ass(d / "o.ass", 5.0, "", "", MOTS, style_paroles="neon_rouge").read_text()
    finally:
        texte.IDENTITE = avant


def rose(d: Path, masque: bool) -> bytes:
    avant = (texte.INTENSITE, texte.CALLI_MASQUE_SEUL)
    texte.INTENSITE, texte.CALLI_MASQUE_SEUL = "calligraphie", masque
    try:
        return texte.fichier_ass(d / "r.ass", 5.0, "", "", MOTS, style_paroles="neon").read_bytes()
    finally:
        texte.INTENSITE, texte.CALLI_MASQUE_SEUL = avant


def constantes(module) -> dict:
    return {k: repr(v) for k, v in vars(module).items() if k.isupper()}


class BleuA6(unittest.TestCase):
    def test_identique_a_l_orange_sauf_la_couleur(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            ref = orange(d)
            self.assertEqual(bleu_a6.fichier_ass(d / "ref.ass", 5.0, MOTS).read_text(), ref)     # référence = production
            for teinte, t in bleu_a6.TEINTES.items():
                bleu = bleu_a6.fichier_ass(d / "b.ass", 5.0, MOTS, teinte).read_text()
                self.assertNotEqual(bleu, ref)
                # police, tailles, position, ombre, halos, flous, opacités, animations, minutage : tout pareil
                self.assertEqual(COULEUR.sub("<c>", bleu), COULEUR.sub("<c>", ref), teinte)
                attendues = {neon._ass_couleur(t[k]) for k in bleu_a6.CLES_COULEUR}
                bgr = lambda x: x[x.index("&H") + 2:].rstrip("&")[-6:].upper()  # noqa: E731
                vues = {bgr(m) for m in COULEUR.findall(bleu)}
                self.assertEqual(vues - {"000000", "FFFFFF"}, {bgr(a) for a in attendues}, teinte)   # noir (ombre), blanc (petits mots)
                self.assertFalse(vues & {"004DFF", "0040FF", "0033FF"})                            # plus aucun orange (BGR)
                self.assertEqual({bgr(m) for m in COULEUR.findall(ref)} - {"000000", "FFFFFF"}, {"004DFF", "0040FF", "0033FF"})

    def test_memes_reglages_que_la_variante_a6(self):
        for teinte in bleu_a6.TEINTES:
            r = {**neon.DEFAUT, **neon.VARIANTES["A6"], **bleu_a6.identite(teinte)}
            o = {**neon.DEFAUT, **neon.VARIANTES["A6"], "variante": "A6"}
            self.assertEqual({k for k in r if r[k] != o[k]}, set(bleu_a6.CLES_COULEUR))
            self.assertEqual(set(r), set(o))
        self.assertEqual(bleu_a6.TEINTES["BLEU_A6_TIFFANY"]["coeur"], "#81D8D0")
        self.assertEqual(len(bleu_a6.TEINTES), 3)

    def test_orange_et_rose_intacts_avant_et_apres(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            etat = lambda: (orange(d), rose(d, False), rose(d, True), constantes(texte), constantes(neon), constantes(rose_codex),  # noqa: E731
                            constantes(bleu_codex), repr(neon.VARIANTES), repr(neon.DEFAUT))
            avant = etat()
            for teinte in bleu_a6.TEINTES:
                bleu_a6.fichier_ass(d / "b.ass", 5.0, MOTS, teinte)
            self.assertEqual(etat(), avant)
            self.assertEqual((texte.IDENTITE, texte.ENERGIE, texte.INTENSITE), ({}, None, "normal"))
        self.assertEqual(neon.VARIANTES["A6"]["coeur"], "#FF4D00")

    def test_moteurs_de_rendu_non_modifies_et_style_non_branche(self):
        r = subprocess.run(["git", "rev-parse", "--verify", "-q", "origin/main"], cwd=RACINE, capture_output=True, text=True)
        if r.returncode == 0:
            for f in ("musique/texte.py", "musique/neon.py", "musique/kinetique.py", "musique/rose_codex.py", "musique/montage.py"):
                base = subprocess.run(["git", "show", f"origin/main:{f}"], cwd=RACINE, capture_output=True).stdout
                self.assertEqual(hashlib.sha256(base).hexdigest(), hashlib.sha256((RACINE / f).read_bytes()).hexdigest(), f)
        # 02/01 : le bleu devient une identité de compte. Seuls le montage, ses contrôles et la lecture des réglages le
        # connaissent, et il ne s'applique qu'à un compte dont l'identité ACTIVE est « neon_bleu ».
        permis = {"bleu_a6.py", "run.py", "controle_typo.py", "comptes_regles.py"}
        for f in sorted((RACINE / "musique").glob("*.py")):
            if f.name not in permis:
                self.assertNotIn("bleu_a6", f.read_text(), f.name)
        from musique import run
        cfg = {"identites": {"@a": {"profil": "calligraphie_rose", "actif": True}, "@b": {"profil": "neon_rouge", "variante": "A6", "actif": True}}}
        self.assertEqual([run.identite_du_compte(cfg, n)["profil"] for n in ("@a", "@b", "")], ["calligraphie_rose", "neon_rouge", "calligraphie_rose"])


if __name__ == "__main__":
    unittest.main()
