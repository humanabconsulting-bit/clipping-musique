"""Moteur des sources : ordre des sources, Dropbox, contrôle du son, identification du morceau, extraction du son
du clip, recherche du clip officiel (fausse API). Vidéos et sons synthétiques, sans réseau."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from musique import medias, sources

MELODIE_A = "sine=f=262:d=4[a];sine=f=330:d=4[b];sine=f=392:d=4[c];sine=f=494:d=4[e];sine=f=294:d=4[f];" \
            "sine=f=349:d=4[g];[a][b][c][e][f][g][a2][b2]concat=n=8:v=0:a=1"
MELODIE_B = "sine=f=440:d=4[a];sine=f=415:d=4[b];sine=f=370:d=4[c];sine=f=311:d=4[e];sine=f=277:d=4[f];" \
            "sine=f=466:d=4[g];[a][b][c][e][f][g][a2][b2]concat=n=8:v=0:a=1"


def melodie(m: str) -> str:
    return m.replace("[a2]", "[a2]").replace(";[a][b]", ";sine=f=262:d=4[a2];sine=f=330:d=4[b2];[a][b]") \
        if "262" in m else m.replace(";[a][b]", ";sine=f=440:d=4[a2];sine=f=415:d=4[b2];[a][b]")


def faire(chemin: Path, audio: str | None, video=True, duree=32):
    cmd = ["ffmpeg", "-nostdin", "-y", "-v", "error"]
    if video:
        cmd += ["-f", "lavfi", "-i", f"testsrc2=s=1080x1920:r=30:d={duree}"]
    if audio:
        cmd += ["-filter_complex", melodie(audio)]
    if video:
        cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    cmd += ["-c:a", "aac", "-b:a", "192k", "-shortest", str(chemin)]
    subprocess.run(cmd, check=True)
    return chemin


class Sources(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.reg = {"version": 1, "medias": {}}

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_dropbox_direct(self):
        self.assertEqual(sources.dropbox_direct("https://www.dropbox.com/scl/fi/x/clip.mp4?rlkey=k&dl=0"),
                         "https://www.dropbox.com/scl/fi/x/clip.mp4?rlkey=k&dl=1")
        self.assertEqual(sources.dropbox_direct("https://exemple.com/a?dl=0"), "https://exemple.com/a?dl=0")

    def test_ordre_des_sources(self):
        # 3) rien en banque, rien dans la campagne → recherche + demande du fichier (voie autorisée)
        p = sources.plan(self.reg, "ArtisteA", "Minuit", [],
                         chercher=lambda a, t: [{"url": "https://www.youtube.com/watch?v=abc"}])
        self.assertEqual((p["etape"], p["action"]), ("autorisee", "demander"))
        self.assertIn("youtube.com/watch?v=abc", p["detail"])
        # 2) lien de la campagne → récupéré avant toute recherche
        p = sources.plan(self.reg, "ArtisteA", "Minuit", ["https://we.tl/t-abc"],
                         chercher=lambda *_: self.fail("pas de recherche si la campagne fournit le fichier"))
        self.assertEqual(p["etape"], "campagne")
        # 1) déjà en banque → rien à télécharger
        f = faire(self.d / "clip.mp4", MELODIE_A, duree=4)
        fiche, _ = medias.enregistrer(self.reg, f, artiste="artistea", titre="Minuit", type_media="clip_officiel",
                                      emplacement="release:banque-artistea/artistea_clip.mp4")
        p = sources.plan(self.reg, "ArtisteA", "Minuit", ["https://we.tl/t-abc"], chercher=lambda *_: self.fail())
        self.assertEqual((p["etape"], p["detail"]), ("banque", fiche["id"]))
        # recherche en panne → on continue quand même vers la voie autorisée (pas de blocage)
        p = sources.plan({"medias": {}}, "X", "Y", [], chercher=lambda *_: (_ for _ in ()).throw(OSError("réseau")))
        self.assertEqual(p["action"], "demander")

    def test_identification_et_extraction(self):
        master = faire(self.d / "master.m4a", MELODIE_A, video=False)
        bon = faire(self.d / "bon.mp4", MELODIE_A)
        autre = faire(self.d / "autre.mp4", MELODIE_B)
        self.assertTrue(sources.identifier(bon, master)["identifie"])
        self.assertFalse(sources.identifier(autre, master)["identifie"])
        # sans master au registre : la piste audio du clip devient le son du morceau, rangée dans « sons »
        ranges = []
        fiche, _ = medias.enregistrer(self.reg, bon, artiste="artistea", titre="Minuit", type_media="clip_officiel",
                                      campagne="c1")
        res = sources.traiter(bon, fiche, self.reg, ranger=lambda f, tag, a: ranges.append(tag) or f"release:{tag}/{f.name}")
        self.assertTrue(res["audio"]["ok"])
        son = self.reg["medias"][res["son_extrait"]["fiche"]]
        self.assertEqual((son["type"], son["statut"], ranges), ("audio", "QUALITE_VERIFIEE", ["sons"]))
        self.assertEqual(son["campagnes"], ["c1"])
        self.assertEqual(son["emplacements"], ["release:sons/artistea_minuit.m4a"])
        # avec un master connu : identification au lieu d'une extraction
        fm, _ = medias.enregistrer(self.reg, master, artiste="artistea", titre="Minuit", type_media="master_audio",
                                   emplacement="release:sons/artistea_minuit.wav")
        fiche2, _ = medias.enregistrer(self.reg, autre, artiste="artistea", titre="Minuit", type_media="clip_officiel")
        res = sources.traiter(autre, fiche2, self.reg, lire_master=lambda m: master)
        self.assertEqual((res["identification"]["identifie"], res["identification"]["master"]), (False, fm["id"]))

    def test_sans_librosa(self):
        from unittest import mock

        from musique import passages
        master = faire(self.d / "m.m4a", MELODIE_A, video=False, duree=8)
        bon = faire(self.d / "b.mp4", MELODIE_A, duree=8)
        with mock.patch.object(passages, "trouver_reference", side_effect=ImportError("librosa")):
            self.assertIsNone(sources.identifier(bon, master)["identifie"])

    def test_clip_sans_son(self):
        muet = self.d / "muet.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:d=3",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(muet)], check=True)
        self.assertFalse(sources.controle_audio(muet)["ok"])

    def test_recherche_officielle(self):
        class R:
            def __init__(s, j, code=200):
                s.j, s.status_code, s.headers = j, code, {}

            def json(s):
                return s.j

            def raise_for_status(s):
                pass

        class Http:
            occupe = 2

            def get(s, url, params=None, headers=None, timeout=None):
                assert "@" not in headers["User-Agent"]       # aucune donnée privée envoyée
                if s.occupe:                                    # serveur « occupé » deux fois, puis répond
                    s.occupe -= 1
                    return R({}, 503)
                if url.endswith("/recording"):
                    return R({"recordings": [{"id": "r1", "score": 100}, {"id": "r2", "score": 40}]})
                return R({"relations": [{"type": "music video", "url": {"resource": "https://www.youtube.com/watch?v=zz"}},
                                        {"type": "streaming", "url": {"resource": "https://open.spotify.com/x"}}]})
        self.assertEqual([u["url"] for u in sources.chercher_officiel("ArtisteA", "Minuit", http=Http(), pause=0)],
                         ["https://www.youtube.com/watch?v=zz"])
        self.assertTrue(sources.officiel_probable({"titre": "ARTISTEA - Minuit (Clip officiel)", "chaine": "ArtisteA"},
                                                  "ArtisteA", "Minuit"))
        self.assertFalse(sources.officiel_probable({"titre": "Minuit reaction", "chaine": "ReactTV"}, "ArtisteA", "Minuit"))


class RechercheYouTube(unittest.TestCase):
    def test_api_officielle(self):
        class R:
            status_code = 200

            def raise_for_status(s):
                pass

            def json(s):
                return {"items": [
                    {"id": {"videoId": "ok1"}, "snippet": {"title": "ARTISTEA - MINUIT (Clip Officiel)", "channelTitle": "ArtisteA"}},
                    {"id": {"videoId": "non"}, "snippet": {"title": "Minuit réaction", "channelTitle": "ReactFR"}}]}

        class Http:
            def get(s, url, params=None, timeout=None):
                assert params["key"] == "cle-test"
                return R()
        r = sources.chercher_youtube("ArtisteA", "Minuit", cle="cle-test", http=Http())
        self.assertEqual([x["url"] for x in r], ["https://www.youtube.com/watch?v=ok1"])
        with self.assertRaises(RuntimeError):
            sources.chercher_youtube("ArtisteA", "Minuit", cle="")


class Variantes(unittest.TestCase):
    def test_espace(self):
        self.assertTrue(sources.officiel_probable(dict(chaine="Les Rives", titre="Bleu-Nuit (Lyrics Video)"), "LesRives feat Ami", "Bleu Nuit"))

    def test_paroles(self):
        self.assertEqual(sources.type_video("Bleu Nuit (Lyrics Video)"), "paroles")

    def test_homonyme(self):
        self.assertFalse(sources.officiel_probable(dict(chaine="Autre Music", titre="Bleu Nuit"), "LesRives", "Bleu Nuit"))

    def test_label(self):
        self.assertTrue(sources.officiel_probable(dict(chaine="Exemple Records", titre="Les Rives - Bleu Nuit"), "Les Rives", "Bleu Nuit"))

    def test_remix(self):
        self.assertFalse(sources.officiel_probable(dict(chaine="Les Rives", titre="Bleu Nuit remix"), "LesRives", "Bleu Nuit"))


if __name__ == "__main__":
    unittest.main()
