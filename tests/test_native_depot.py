"""Dépôt d'une vidéo native préparée : le fichier maître garde son nom, les données ne sont écrites que si tout concorde.
Fichiers fictifs dans un dossier temporaire : aucun envoi."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from musique import deposer, native_depot as nd

REL = "clips-2031-03"
CONTENU = b"video fictive " * 500
SHA = __import__("hashlib").sha256(CONTENU).hexdigest()


def entree(code="M0042", sha=SHA, **clip):
    nom = f"{code}_artistea_morceau-un.mp4"
    c = {"id": code, "code": code, "mode": "native", "compte_cible": "@compte3", "artiste": "artistea",
         "native": {"cle": sha, "sha256": sha}, "version_maitre": {"sha256": sha, "reencodee": False}, "legende": "x", **clip}
    return {"fichier": nom, "clip": c, "decision": {"campagne": "campagnefictive01", "chaine_prevue": "@compte3", "legende": "x", "native": True},
            "reservation": {"compte": "@compte3", "campagne": "campagnefictive01", "etat": "prevue", "code": code}}


class Nom(unittest.TestCase):
    def test_maitre_garde_son_nom(self):
        self.assertEqual(deposer.nom_propre("M0042_artistea_morceau-un.mp4", "", REL), "M0042_artistea_morceau-un.mp4")
        self.assertEqual(deposer.nom_propre("M0042_artistea_morceau-un.mp4", "artistea", REL), "M0042_artistea_morceau-un.mp4")

    def test_ailleurs_rien_ne_change(self):
        self.assertEqual(deposer.nom_propre("M0042_artistea_morceau-un.mp4", "", "entrees"), "m0042_artistea_morceau-un.mp4")
        self.assertEqual(deposer.nom_propre("Mon Clip.MP4", "", REL), "mon-clip.mp4")
        self.assertEqual(deposer.nom_propre("M42_x.mp4", "", REL), "m42_x.mp4")
        self.assertEqual(deposer.nom_propre("1981 COLORS.mp4", "artistea", "banque-artistea"), "artistea_1981-colors.mp4")
        self.assertFalse(nd.est_maitre("M0042_a/../b.mp4", REL))
        self.assertFalse(nd.est_maitre("M0042_artistea.mp4.exe", REL))


class Entrer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        (self.d / "M0042_artistea_morceau-un.mp4").write_bytes(CONTENU)
        self.clips, self.dec, self.reg = [{"code": "M0041", "id": "M0041"}], {}, {}

    def tearDown(self):
        self.tmp.cleanup()

    def entrer(self, v, deposes=("M0042_artistea_morceau-un.mp4",), presents=None):
        return nd.entrer({"videos": [v]}, self.d, REL, list(deposes), presents or {}, self.clips, self.dec, self.reg)

    def test_tout_concorde(self):
        self.assertEqual(self.entrer(entree()), {"M0042": "écrite"})
        c = self.clips[-1]
        self.assertEqual(c["video"], {"type": "release", "tag": REL, "nom": "M0042_artistea_morceau-un.mp4"})
        self.assertEqual(self.dec["M0042"]["chaine_prevue"], "@compte3")
        self.assertNotIn("statut", self.dec["M0042"])
        self.assertEqual(self.reg["videos"][SHA]["code"], "M0042")
        avant = copy.deepcopy((self.clips, self.dec, self.reg))
        self.assertEqual(self.entrer(entree()), {"M0042": "déjà enregistrée"})                 # second passage : rien ne change
        self.assertEqual((self.clips, self.dec, self.reg), avant)

    def test_deja_en_ligne_meme_taille(self):
        self.assertEqual(self.entrer(entree(), deposes=(), presents={"M0042_artistea_morceau-un.mp4": len(CONTENU)}), {"M0042": "écrite"})

    def test_refus(self):
        autre = entree(sha="b" * 64)
        cas = [
            (entree(), dict(deposes=()), "non déposé"),
            (entree(), dict(deposes=(), presents={"M0042_artistea_morceau-un.mp4": 3}), "non déposé"),
            (autre, {}, "empreinte annoncée"),
            ({**entree(), "fichier": "m0042_artistea_morceau-un.mp4"}, {}, "nom de fichier"),
            ({**entree(), "fichier": "M0043_artistea_morceau-un.mp4"}, {}, "nom de fichier"),
            (entree(mode="son"), {}, "fiche incomplète"),
            (entree(compte_cible="@compte1"), {}, "fiche incomplète"),
            (entree(version_maitre={"sha256": SHA, "reencodee": True}), {}, "version maître"),
            (entree(version_maitre={"sha256": "c" * 64, "reencodee": False}), {}, "version maître"),
            ({**entree(), "decision": {**entree()["decision"], "statut": "approuve", "approuve_par": "auto"}}, {}, "validation automatique"),
            (entree(code="M0041"), {}, "numéro déjà pris"),
        ]
        for v, k, motif in cas:
            avant = copy.deepcopy((self.clips, self.dec, self.reg))
            b = self.entrer(v, **k)
            self.assertTrue(all(x.startswith("refus") and motif in x for x in b.values()), (motif, b))
            self.assertEqual((self.clips, self.dec, self.reg), avant)

    def test_numero_ou_video_deja_pris(self):
        self.clips.append({"code": "M0042", "id": "M0042", "mode": "son"})
        self.assertIn("numéro déjà pris", self.entrer(entree())["M0042"])
        self.clips[-1] = {"code": "M0040", "native": {"sha256": SHA}}
        self.assertIn("déjà un autre numéro", self.entrer(entree())["M0042"])
        self.clips.pop()
        self.dec["M0042"] = {"statut": "rejete"}
        self.assertIn("décision existe déjà", self.entrer(entree())["M0042"])
        self.dec.clear()
        self.reg["videos"] = {SHA: {"compte": "@compte1", "etat": "prevue"}}
        self.assertIn("réservée autrement", self.entrer(entree())["M0042"])


class Passage(unittest.TestCase):
    def test_sans_fichier_natives_rien(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "data").mkdir()
            self.assertEqual(nd.passage(d, d, REL, ["x.mp4"], d / "data"), {})
            (d / nd.FICHIER).write_text(json.dumps({"videos": [entree()]}))
            self.assertEqual(nd.passage(d, d, "entrees", ["x.mp4"], d / "data"), {})          # seulement les Releases de vidéos
            self.assertEqual(list((d / "data").iterdir()), [])

    def test_ecritures(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "data").mkdir()
            (d / "data" / "clips.json").write_text(json.dumps([{"code": "M0041", "id": "M0041"}]))
            (d / "M0042_artistea_morceau-un.mp4").write_bytes(CONTENU)
            (d / nd.FICHIER).write_text(json.dumps({"videos": [entree()]}))
            b = nd.passage(d, d, REL, ["M0042_artistea_morceau-un.mp4"], d / "data")
            self.assertEqual(b, {"M0042": "écrite"})
            self.assertEqual([c["code"] for c in json.loads((d / "data" / "clips.json").read_text())], ["M0041", "M0042"])
            self.assertIn("M0042", json.loads((d / "data" / "decisions.json").read_text()))
            self.assertIn(SHA, json.loads((d / "data" / "bibliotheque_native.json").read_text())["videos"])
            (d / nd.FICHIER).write_text("{pas du json")
            self.assertEqual(nd.passage(d, d, REL, [], d / "data"), {"?": "refus : natives.json illisible"})


if __name__ == "__main__":
    unittest.main()
