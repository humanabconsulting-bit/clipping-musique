"""Affiches des vidéos (1re image pour l'application). Faux `gh`, faux réseau : rien n'est déposé ni téléchargé."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from musique import affiches, recuperer


class FauxOutils:
    """Remplace subprocess.run : note les commandes, simule `gh` et `ffmpeg`."""

    def __init__(self, releases=None, ffmpeg_ok=lambda source: True, upload_ok=True, telechargement_ok=True):
        self.releases = releases if releases is not None else {}
        self.ffmpeg_ok, self.upload_ok, self.telechargement_ok = ffmpeg_ok, upload_ok, telechargement_ok
        self.appels = []

    def __call__(self, cmd, **k):
        self.appels.append(cmd)
        rc, out = 0, ""
        if cmd[0] == "ffmpeg":
            source = cmd[cmd.index("-i") + 1]
            if self.ffmpeg_ok(source):
                Path(cmd[-1]).write_bytes(b"\xff\xd8" + b"x" * 9000)
            else:
                rc = 1
        elif cmd[:3] == ["gh", "release", "view"]:
            rc = 0 if cmd[3] in self.releases else 1
        elif cmd[:3] == ["gh", "release", "create"]:
            self.releases.setdefault(cmd[3], {})
        elif cmd[:3] == ["gh", "release", "upload"]:
            if self.upload_ok:
                self.releases.setdefault(cmd[3], {})[Path(cmd[4]).name] = 900 + len(self.appels)
            else:
                rc = 1
        elif cmd[:3] == ["gh", "release", "download"]:
            if self.telechargement_ok and cmd[5] in self.releases.get(cmd[3], {}):
                (Path(cmd[7]) / cmd[5]).write_bytes(b"video")
            else:
                rc = 1
        elif cmd[:2] == ["gh", "api"]:
            out = "\n".join(json.dumps({"tag": t, "assets": [{"name": n, "id": i} for n, i in a.items()]})
                            for t, a in self.releases.items())
        return subprocess.CompletedProcess(cmd, rc, out, "")

    def nb(self, *debut):
        return sum(1 for c in self.appels if c[: len(debut)] == list(debut))


class Format(unittest.TestCase):
    def test_fiche(self):
        self.assertEqual(affiches.fiche("affiches-2031-03", affiches.nom("m0282")),
                         {"type": "release", "tag": "affiches-2031-03", "nom": "M0282.jpg"})
        self.assertRegex(affiches.tag_du_mois(), r"^affiches-\d{4}-\d{2}$")
        for tag, n in (("affiches 2031", "M0001.jpg"), ("a" * 61, "M0001.jpg"), ("affiches_2031", "M0001.jpg"),
                       ("affiches-2031-03", "M0001_artiste.jpg"), ("affiches-2031-03", "../M0001.jpg"), ("affiches-2031-03", "M1.jpg")):
            with self.assertRaises(ValueError):
                affiches.fiche(tag, n)

    def test_commande_ffmpeg(self):
        cmd = affiches.commande_ffmpeg("v.mp4", Path("a.jpg"))
        self.assertEqual(cmd[-7:], ["-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "5", "a.jpg"])

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg absent")
    def test_vraie_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            v, image = Path(tmp) / "v.mp4", Path(tmp) / "M0001.jpg"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=30:duration=1", "-pix_fmt",
                            "yuv420p", str(v)], check=True)
            self.assertTrue(affiches.extraire(str(v), image))
            r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(image)],
                               capture_output=True, text=True)
            self.assertEqual(r.stdout.strip().rstrip(","), "360,640")
            self.assertLess(image.stat().st_size, 60000)
            self.assertFalse(affiches.extraire(str(Path(tmp) / "absent.mp4"), Path(tmp) / "x.jpg"))


class ApresLExport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.video = Path(self.tmp.name) / "M0282_artiste_morceau.mp4"
        self.video.write_bytes(b"video")

    def tearDown(self):
        self.tmp.cleanup()

    def test_image_deposee_et_fiche_ecrite(self):
        outils, c = FauxOutils(), {"code": "M0282"}
        f = affiches.pour_clip(c, self.video, lambda *a: None, "affiches-2031-03", outils)
        self.assertEqual(f, {"type": "release", "tag": "affiches-2031-03", "nom": "M0282.jpg"})
        self.assertEqual(c["affiche"], f)
        self.assertEqual(list(outils.releases["affiches-2031-03"]), ["M0282.jpg"])
        self.assertIn("--clobber", next(x for x in outils.appels if x[:3] == ["gh", "release", "upload"]))     # un seul fichier de ce nom

    def test_video_refaite_nouveau_code_nouvelle_image(self):
        outils = FauxOutils()
        for code in ("M0282", "M0290"):
            affiches.pour_clip({"code": code}, self.video, lambda *a: None, "affiches-2031-03", outils)
        self.assertEqual(sorted(outils.releases["affiches-2031-03"]), ["M0282.jpg", "M0290.jpg"])

    def test_un_echec_ne_fait_jamais_echouer_le_montage(self):
        def casse(*a, **k):
            raise OSError("outil absent")

        def journal_casse(*a):
            raise RuntimeError("journal")
        cas = [(FauxOutils(ffmpeg_ok=lambda s: False), print), (FauxOutils(upload_ok=False), print), (casse, print),
               (casse, journal_casse)]
        for outils, log in cas:
            c = {"code": "M0282"}
            with mock.patch("builtins.print"):
                self.assertIsNone(affiches.pour_clip(c, self.video, log, "affiches-2031-03", outils))
            self.assertNotIn("affiche", c)
        self.assertIsNone(affiches.pour_clip({"code": "M0282"}, Path(self.tmp.name) / "absent.mp4", lambda *a: None, None, FauxOutils()))
        self.assertIsNone(affiches.pour_clip({}, self.video, lambda *a: None, None, FauxOutils()))
        self.assertIsNone(affiches.pour_clip({"code": "../x"}, self.video, lambda *a: None, "affiches-2031-03", FauxOutils()))

    def test_branche_dans_l_envoi_apres_le_depot_du_master(self):
        import inspect

        from musique import run
        src = inspect.getsource(run.etape_envoi)
        self.assertLess(src.index('c["video"] = {"type": "release"'), src.index("affiches.pour_clip(c, c[\"chemin\"], log)"))


def clip(code, le, nom_video=None, tag="clips-2031-03", **k):
    return {"id": code, "code": code, "traite_le": le, "video": {"type": "release", "tag": tag, "nom": nom_video or f"{code}_a_b.mp4"}, **k}


class Rattrapage(unittest.TestCase):
    def lancer(self, clips, outils, adresse=lambda i: f"https://exemple.invalid/{i}", **k):
        ecrites = {}
        with mock.patch.object(affiches, "lire", return_value=clips), mock.patch.object(affiches, "tag_du_mois", return_value="affiches-2031-03"):
            b = affiches.rattraper(log=lambda *a: None, lancer=outils, adresse=adresse, sauver=ecrites.update, **k)
        return b, ecrites

    def test_extraction_sur_l_adresse_distante_sans_telechargement(self):
        clips = [clip("M0001", "2031-03-01"), clip("M0002", "2031-03-02")]
        outils = FauxOutils({"clips-2031-03": {"M0001_a_b.mp4": 11, "M0002_a_b.mp4": 12}})
        b, ecrites = self.lancer(clips, outils)
        self.assertEqual((b["distant"], b["telechargee"], b["echecs"], b["restent"]), (2, 0, 0, 0))
        self.assertEqual(outils.nb("gh", "release", "download"), 0)
        self.assertEqual(ecrites["M0002"], {"type": "release", "tag": "affiches-2031-03", "nom": "M0002.jpg"})
        sources = [c[c.index("-i") + 1] for c in outils.appels if c[0] == "ffmpeg"]
        self.assertEqual(sources, ["https://exemple.invalid/12", "https://exemple.invalid/11"])      # les plus récentes d'abord

    def test_sinon_telechargement_unitaire_puis_suppression(self):
        clips = [clip("M0001", "2031-03-01")]
        vus = []

        def ffmpeg_ok(source):
            vus.append(source)
            return not source.startswith("https://")
        outils = FauxOutils({"clips-2031-03": {"M0001_a_b.mp4": 11}}, ffmpeg_ok=ffmpeg_ok)
        b, ecrites = self.lancer(clips, outils)
        self.assertEqual((b["distant"], b["telechargee"]), (0, 1))
        self.assertEqual(outils.nb("gh", "release", "download"), 1)
        self.assertFalse(Path(vus[-1]).exists())                                   # fichier local supprimé
        self.assertIn("M0001", ecrites)

    def test_jamais_refaite_et_reprise(self):
        clips = [clip("M0001", "2031-03-01", affiche={"type": "release", "tag": "affiches-2031-02", "nom": "M0001.jpg"}),
                 clip("M0002", "2031-03-02"), clip("M0003", "2031-03-03"), clip("M0004", "2031-03-04"),
                 clip("M0005", "2031-03-05", nom_video="supprimee.mp4")]
        outils = FauxOutils({"clips-2031-03": {f"M000{i}_a_b.mp4": 10 + i for i in (1, 2, 3, 4)},
                             "affiches-2031-02": {"M0002.jpg": 50}})                # image en ligne, fiche jamais écrite
        b, ecrites = self.lancer(clips, outils, maximum=2)
        self.assertEqual((b["a_faire"], b["deja_en_ligne"], b["distant"], b["sans_fichier"], b["restent"]), (4, 0, 2, 1, 1))
        self.assertEqual(sorted(ecrites), ["M0003", "M0004"])
        for c in clips:
            if c["id"] in ecrites:
                c["affiche"] = ecrites[c["id"]]
        n = outils.nb("ffmpeg")
        b2, ecrites2 = self.lancer(clips, outils)                                   # relance : la suite seulement
        self.assertEqual(ecrites2, {"M0002": {"type": "release", "tag": "affiches-2031-02", "nom": "M0002.jpg"}})
        self.assertEqual((b2["deja_en_ligne"], outils.nb("ffmpeg") - n), (1, 0))    # déjà en ligne : aucune extraction
        for c in clips:
            if c["id"] in ecrites2:
                c["affiche"] = ecrites2[c["id"]]
        b3, ecrites3 = self.lancer(clips, outils)
        self.assertEqual((b3["a_faire"], ecrites3, outils.nb("ffmpeg") - n), (1, {}, 0))      # reste la vidéo sans fichier

    def test_budget_de_temps(self):
        clips = [clip(f"M000{i}", f"2031-03-0{i}") for i in range(1, 6)]
        outils = FauxOutils({"clips-2031-03": {f"M000{i}_a_b.mp4": i for i in range(1, 6)}})
        t = iter(range(0, 100000, 40))
        b, ecrites = self.lancer(clips, outils, minutes=2, horloge=lambda: next(t))
        self.assertEqual((len(ecrites), b["restent"]), (3, 2))

    def test_un_echec_n_arrete_pas_les_autres(self):
        clips = [clip("M0001", "2031-03-01"), clip("M0002", "2031-03-02")]
        outils = FauxOutils({"clips-2031-03": {"M0001_a_b.mp4": 11, "M0002_a_b.mp4": 12}},
                            ffmpeg_ok=lambda s: "M0002" not in s and not s.endswith("/12"), telechargement_ok=True)
        b, ecrites = self.lancer(clips, outils)
        self.assertEqual((b["echecs"], sorted(ecrites)), (1, ["M0001"]))

    def test_option_du_workflow_existant(self):
        self.assertEqual((affiches.depuis_code("affiches"), affiches.depuis_code("AFFICHES:12"), affiches.depuis_code(" Affiches ")), (8.0, 12.0, 8.0))
        for autre in ("M0012", "AFFICHES:", "AFFICHES:abc", "AFFICHESX", ""):
            self.assertIsNone(affiches.depuis_code(autre))
        with mock.patch.object(affiches, "rattraper") as r, mock.patch.object(recuperer, "lire") as lire:
            recuperer.main("affiches:5")
        r.assert_called_once_with(5.0)
        lire.assert_not_called()                                                   # aucune vidéo récupérée

    def test_fiches_ecrites_sur_les_donnees_a_jour(self):
        avant = [clip("M0001", "2031-03-01")]
        frais = [clip("M0001", "2031-03-01"), clip("M0009", "2031-03-09")]          # un montage a ajouté une vidéo entre-temps
        ecrits = {}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(affiches, "DATA", Path(tmp) / "data"), \
                mock.patch.object(affiches, "lire", return_value=frais), \
                mock.patch.object(affiches, "ecrire", lambda f, d: ecrits.update(d={c["id"]: c for c in d})):
            affiches._ecrire_fiches({"M0001": {"type": "release", "tag": "affiches-2031-03", "nom": "M0001.jpg"}})
        self.assertEqual(sorted(ecrits["d"]), ["M0001", "M0009"])
        self.assertEqual(ecrits["d"]["M0001"]["affiche"]["nom"], "M0001.jpg")
        self.assertNotIn("affiche", avant[0])


if __name__ == "__main__":
    unittest.main()
