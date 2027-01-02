"""Écritures déjà présentes dans les vidéos sources (musique/ecritures.py) : détection par séquence sur des vidéos
synthétiques (tests/synth_ecritures.py), classement, recadrage, cache, priorités, quota et utilisation au montage."""
import copy
import subprocess
import tempfile
import unittest
from pathlib import Path

import synth_ecritures as synth
from musique import ecritures as ec
from musique import montage, montage_beat, visuels

REGL = ec.reglage({"ecritures": {"actif": True}})


def exclu(a: dict, debut: float, fin: float) -> float:
    """Part de [debut, fin] couverte par les passages à exclure."""
    return sum(max(0.0, min(fin, f["fin"]) - max(debut, f["debut"])) for f in a["a_exclure"]) / (fin - debut)


class Detection(unittest.TestCase):
    """Une vidéo synthétique par situation (décor dessiné filmé par une caméra qui bouge)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cas = {c["nom"][:-2]: c for c in synth.jeu((1,))}
        cls.analyses = {}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def analyse(self, nom: str) -> dict:
        if nom not in self.analyses:
            f = synth.fabriquer_cas(self.cas[nom], Path(self.tmp.name))
            self.analyses[nom] = ec.analyser(f, regl=REGL)
        return self.analyses[nom]

    def test_video_sans_texte(self):
        a = self.analyse("sans_texte_mobile")
        self.assertEqual(a["a_exclure"], [])
        self.assertEqual(a["exploitables"], [[0.0, a["duree"]]])
        self.assertFalse(a["insuffisant"])

    def test_titre_au_milieu_puis_passage_exploitable(self):
        a = self.analyse("titre_centre")
        self.assertGreaterEqual(exclu(a, 0.0, 3.5), 0.9)
        self.assertEqual(a["a_exclure"][0]["raison"], "titre au milieu")
        # la vidéo n'est PAS rejetée en entier : la suite reste exploitable
        self.assertEqual(len(a["exploitables"]), 1)
        self.assertLessEqual(a["exploitables"][0][0], 4.5)
        self.assertEqual(a["exploitables"][0][1], a["duree"])

    def test_sous_titres_en_bas(self):
        a = self.analyse("sous_titres")
        self.assertGreaterEqual(exclu(a, 2.0, 7.0), 0.9)
        self.assertEqual({f["raison"] for f in a["a_exclure"]}, {"sous-titres"})
        self.assertLessEqual(exclu(a, 0.0, 1.5), 0.01)

    def test_paroles_incrustees_mot_a_mot(self):
        a = self.analyse("paroles_incrustees")
        self.assertGreaterEqual(exclu(a, 3.0, 8.0), 0.9)
        self.assertEqual(a["a_exclure"][0]["raison"], "paroles incrustées")
        self.assertGreaterEqual(a["exploitables"][0][1], 2.0)

    def test_texte_anime(self):
        a = self.analyse("texte_anime")
        self.assertGreaterEqual(exclu(a, 1.0, 7.0), 0.7)

    def test_filigrane_en_coin_conserve(self):
        a = self.analyse("filigrane_coin")
        self.assertEqual(a["a_exclure"], [])
        self.assertIn("filigrane", {c["type"] for c in a["conserves"]})

    def test_texte_du_decor_accepte(self):
        a = self.analyse("decor_mobile")
        self.assertEqual(a["a_exclure"], [])

    def test_horizontal_texte_hors_du_cadre_vertical(self):
        a = self.analyse("horizontal_texte_au_bord")
        self.assertEqual(a["a_exclure"], [])
        self.assertTrue(a["hors_cadre"])          # gardé pour l'ouverture, cadrée autrement

    def test_fiche_complete_et_cache(self):
        a = self.analyse("titre_centre")
        for champ in ("version", "regles", "empreinte", "methode", "duree", "a_exclure", "exploitables", "conserves",
                      "hors_cadre", "confiance", "insuffisant"):
            self.assertIn(champ, a)
        self.assertEqual(a["version"], ec.VERSION)
        f = Path(self.tmp.name) / "titre_centre_1.mp4"
        self.assertEqual(ec.a_refaire(a, ec.empreinte_fichier(f, montage.infos_video(f)), REGL), "")
        self.assertEqual(ec.resume(a).split(" ; ")[0][:19], "00:00–00:03 exclure")


class Classement(unittest.TestCase):
    CADRE = (0.0, 0.0, 1.0, 1.0)

    def ecrit(self, x, y, l, h, **plus):
        return {"zone": {"x": x, "y": y, "l": l, "h": h}, "hauteur": h, "debut": 0.0, "fin": 4.0, "stabilite": "fixe",
                "change_par_s": 0.0, **plus}

    def test_places(self):
        t = lambda e: ec.classer(e, self.CADRE, ec.BANDE)      # noqa: E731
        self.assertEqual(t(self.ecrit(0.1, 0.47, 0.8, 0.05))["type"], "titre")
        self.assertEqual(t(self.ecrit(0.2, 0.48, 0.5, 0.025))["type"], "zone")
        self.assertEqual(t(self.ecrit(0.2, 0.47, 0.5, 0.06, change_par_s=2.0))["type"], "paroles")
        self.assertEqual(t(self.ecrit(0.1, 0.8, 0.8, 0.035))["type"], "sous_titres")
        self.assertEqual(t(self.ecrit(0.1, 0.15, 0.8, 0.06))["type"], "surimpression")
        self.assertEqual(t(self.ecrit(0.1, 0.45, 0.5, 0.06, stabilite="anime"))["type"], "anime")
        coin = t(self.ecrit(0.75, 0.95, 0.2, 0.02))
        self.assertEqual((coin["type"], coin["gene"]), ("filigrane", False))
        petit = t(self.ecrit(0.45, 0.5, 0.1, 0.02))
        self.assertEqual((petit["type"], petit["gene"]), ("discret", False))

    def test_cadre_standard_comme_le_montage(self):
        self.assertEqual(ec.cadre_standard(1080, 1920, None), (0.0, 0.0, 1.0, 1.0))
        x, y, l, h = ec.cadre_standard(1920, 1080, None)
        self.assertAlmostEqual(l, 1080 * 9 / 16 / 1920, places=4)
        self.assertAlmostEqual(x, (1 - l) / 2, places=4)
        self.assertEqual(ec.cadre_standard(1920, 1080, 0.0)[0], 0.0)          # visage à gauche : cadre collé au bord
        self.assertEqual(ec.classer(self.ecrit(0.02, 0.45, 0.2, 0.1), (x, y, l, h), ec.BANDE)["type"], "hors_cadre")

    def test_recadrage_propre(self):
        regl = dict(REGL)
        sous_titre = [self.ecrit(0.1, 0.9, 0.8, 0.04)]
        cadre = ec.recadrage(sous_titre, [], self.CADRE, 2160, 3840, None, regl)
        self.assertIsNotNone(cadre)
        self.assertLessEqual(cadre["y"] + cadre["h"], 0.9)                       # le texte sort du cadre
        self.assertAlmostEqual(cadre["l"] / cadre["h"], 1.0, places=2)            # même format (parts de la source)
        self.assertLessEqual(cadre["zoom"], regl["zoom_max"])
        # qualité du nouveau cadrage : source trop petite → pas de recadrage
        self.assertIsNone(ec.recadrage(sous_titre, [], self.CADRE, 720, 1280, None, regl))
        # texte au milieu : aucun cadrage ne l'écarte sans couper le sujet
        self.assertIsNone(ec.recadrage([self.ecrit(0.1, 0.47, 0.8, 0.06)], [], self.CADRE, 2160, 3840, None, regl))
        # un crédit visible serait coupé par le resserrage : refusé (les mentions obligatoires sont préservées)
        credit = [self.ecrit(0.75, 0.96, 0.2, 0.02)]
        self.assertIsNone(ec.recadrage(sous_titre, credit, self.CADRE, 2160, 3840, None, regl))
        # un crédit en haut reste entier dans le cadrage proposé
        haut = self.ecrit(0.75, 0.01, 0.2, 0.02)
        cadre = ec.recadrage(sous_titre, [haut], self.CADRE, 2160, 3840, None, regl)
        self.assertGreaterEqual(cadre["x"] + cadre["l"], 0.95)
        self.assertEqual(cadre["y"], 0.0)

    def test_intervalles_et_marge(self):
        ecrits = [dict(self.ecrit(0.1, 0.47, 0.8, 0.05), debut=0.0, fin=5.0, confiance=0.9, type="titre", gene=True),
                  dict(self.ecrit(0.1, 0.47, 0.8, 0.05), debut=18.0, fin=23.0, confiance=0.8, type="paroles", gene=True),
                  dict(self.ecrit(0.75, 0.95, 0.2, 0.02), debut=0.0, fin=30.0, confiance=0.9, type="filigrane", gene=False)]
        r = ec.intervalles(ecrits, 30.0, self.CADRE, 1080, 1920, None, REGL)
        self.assertEqual([(f["debut"], f["fin"], f["raison"]) for f in r["a_exclure"]],
                         [(0.0, 5.2, "titre au milieu"), (17.8, 23.2, "paroles incrustées")])
        self.assertEqual(r["exploitables"], [[5.2, 17.8], [23.2, 30.0]])
        self.assertEqual(r["conserves"][0]["type"], "filigrane")

    def test_doute_seulement_dans_la_bande(self):
        doute = dict(self.ecrit(0.1, 0.47, 0.8, 0.05), confiance=0.4, type="titre", gene=True)
        ailleurs = dict(self.ecrit(0.1, 0.15, 0.8, 0.05), confiance=0.4, type="surimpression", gene=True)
        self.assertEqual(len(ec.intervalles([doute, ailleurs], 10.0, self.CADRE, 1080, 1920, None, REGL)["a_exclure"]), 1)
        garder = dict(REGL, doute="garder")
        self.assertEqual(ec.intervalles([doute, ailleurs], 10.0, self.CADRE, 1080, 1920, None, garder)["a_exclure"], [])


class Cache(unittest.TestCase):
    def analyse(self, **plus):
        return {"version": ec.VERSION, "regles": ec.signature(REGL), "empreinte": {"sha256": "aa", "taille": 10, "duree": 12.0},
                "insuffisant": False, **plus}

    def test_rien_a_refaire_si_rien_ne_change(self):
        self.assertEqual(ec.a_refaire(self.analyse(), {"sha256": "aa"}, REGL), "")
        self.assertEqual(ec.a_refaire(self.analyse(empreinte={"taille": 10, "duree": 12.0, "largeur": 1080, "hauteur": 1920}),
                                      {"duree": 12.02, "largeur": 1080, "hauteur": 1920}, REGL), "")

    def test_raisons_de_refaire(self):
        self.assertEqual(ec.a_refaire(None, {"sha256": "aa"}, REGL), "jamais analysée")
        self.assertEqual(ec.a_refaire(self.analyse(), {"sha256": "bb"}, REGL), "fichier changé")
        self.assertEqual(ec.a_refaire(self.analyse(empreinte={"duree": 12.0, "largeur": 1080, "hauteur": 1920}),
                                      {"duree": 15.0, "largeur": 1080, "hauteur": 1920}, REGL), "fichier changé")
        self.assertEqual(ec.a_refaire(self.analyse(version=ec.VERSION - 1), {"sha256": "aa"}, REGL), "règle modifiée")
        self.assertEqual(ec.a_refaire(self.analyse(), {"sha256": "aa"}, dict(REGL, bande=[0.3, 0.7])), "règle modifiée")
        self.assertEqual(ec.a_refaire(self.analyse(insuffisant=True), {"sha256": "aa"}, REGL), "résultat insuffisant")
        self.assertEqual(ec.a_refaire(self.analyse(insuffisant=True, revue=True), {"sha256": "aa"}, REGL), "")

    def test_reglage_sans_effet_sur_le_resultat(self):
        # allumer le montage ou changer le quota ne relance aucune analyse
        self.assertEqual(ec.signature(REGL), ec.signature(ec.reglage({"ecritures": {"actif": False, "quota": {"fichiers": 2}}})))

    def test_coupe_par_defaut(self):
        self.assertFalse(ec.reglage(None)["actif"])
        self.assertFalse(ec.reglage({"ecritures": "oui"})["actif"])
        self.assertFalse(ec.reglage({"ecritures": {"actif": "true"}})["actif"])
        self.assertFalse(ec.reglage({"ecritures": {}})["recadrage"])


def analyse(duree, *exclure, hors_cadre=()):
    return {"version": ec.VERSION, "regles": ec.signature(REGL), "duree": duree, "hors_cadre": [list(x) for x in hors_cadre],
            "empreinte": {"duree": duree},
            "a_exclure": [dict({"debut": a, "fin": b, "raison": r}, **({"recadrage": k} if k else {})) for a, b, r, k in exclure]}


CADRE = {"x": 0.05, "y": 0.0, "l": 0.8, "h": 0.8, "zoom": 1.25}


class Montage(unittest.TestCase):
    def donnees(self):
        index = {"banque-generale": {
            "longue.mp4": {"duree": 30.0, "decoupee": 2, "largeur": 1080, "hauteur": 1920,
                           "ecritures": analyse(30.0, (0.0, 5.0, "titre au milieu", None), (18.0, 23.0, "paroles incrustées", None))},
            "longue.mp4#3.00-8.00": {"source": "longue.mp4", "debut": 3.0, "fin": 8.0, "duree": 5.0},
            "longue.mp4#1.00-4.50": {"source": "longue.mp4", "debut": 1.0, "fin": 4.5, "duree": 3.5},
            "longue.mp4#9.00-15.00": {"source": "longue.mp4", "debut": 9.0, "fin": 15.0, "duree": 6.0},
            "propre.mp4": {"duree": 8.0, "ecritures": analyse(8.0)},
            "jamais_vue.mp4": {"duree": 8.0},
            "changee.mp4": {"duree": 12.0, "ecritures": analyse(8.0, (0.0, 8.0, "sous-titres", None))},
            "bord.mp4": {"duree": 10.0, "ecritures": analyse(10.0, (2.0, 6.0, "sous-titres", CADRE))},
        }}
        medias = {"medias": {"MD00001": {"emplacements": ["release:banque-generale/registre.mp4"], "sha256": "aa",
                                         "ecritures": analyse(10.0, (0.0, 10.0, "sous-titres", None), hors_cadre=[(1, 2)])}}}
        index["banque-generale"]["registre.mp4"] = {"duree": 10.0}
        plans = [dict(f, nom=n, banque="banque-generale", origine="generale") for n, f in index["banque-generale"].items()
                 if not f.get("decoupee")]
        return index, medias, plans

    def test_coupe_ou_sans_analyse_rien_ne_change(self):
        index, medias, plans = self.donnees()
        avant = copy.deepcopy(plans)
        self.assertIs(ec.appliquer(plans, index, medias, ec.reglage(None)), plans)
        self.assertEqual(plans, avant)
        apres = {p["nom"]: p for p in ec.appliquer(plans, index, medias, REGL)}
        self.assertEqual(plans, avant)                                      # les fiches d'origine ne sont pas modifiées
        for nom in ("jamais_vue.mp4", "propre.mp4", "changee.mp4", "longue.mp4#9.00-15.00"):
            self.assertEqual(apres[nom], next(p for p in avant if p["nom"] == nom))

    def test_passages_exclus_par_plan(self):
        index, medias, plans = self.donnees()
        apres = {p["nom"]: p for p in ec.appliquer(plans, index, medias, REGL)}
        self.assertEqual(apres["longue.mp4#3.00-8.00"]["ecritures_exclues"], [(0.0, 2.0)])      # titre jusqu'à 5 s de la source
        self.assertNotIn("longue.mp4#1.00-4.50", apres)                     # entièrement sous le titre : plan retiré
        self.assertNotIn("registre.mp4", apres)                             # analyse lue dans la fiche du REGISTRE
        self.assertEqual(apres["bord.mp4"]["ecritures_exclues"], [(2.0, 6.0)])          # recadrage coupé : passage exclu
        avec = {p["nom"]: p for p in ec.appliquer(plans, index, medias, dict(REGL, recadrage=True))}
        self.assertNotIn("ecritures_exclues", avec["bord.mp4"])
        self.assertEqual(avec["bord.mp4"]["ecritures_cadres"], [(2.0, 6.0, CADRE)])

    def test_le_choix_des_plans_evite_les_ecritures(self):
        index, medias, plans = self.donnees()
        plans = [dict(p, mouvement=0.5) for p in ec.appliquer(plans, index, medias, REGL)]
        coupes = [(float(i) * 2, float(i) * 2 + 2, 0.5) for i in range(9)]
        for graine in ("a", "b", "c", "d"):
            for x in visuels.choisir_plans(plans, coupes, graine):
                for a, b in x["plan"].get("ecritures_exclues") or []:
                    self.assertFalse(x["depart"] < b and a < x["depart"] + x["duree"], (graine, x["nom"], x["depart"]))
                self.assertNotIn(x["nom"], ("registre.mp4", "longue.mp4#1.00-4.50"))

    def test_cadre_transmis_au_rendu(self):
        index, medias, plans = self.donnees()
        seul = [dict(p, mouvement=0.5) for p in ec.appliquer(plans, index, medias, dict(REGL, recadrage=True)) if p["nom"] == "bord.mp4"]
        choix = visuels.choisir_plans(seul, [(0.0, 2.0, 0.5), (2.0, 4.0, 0.5), (4.0, 6.0, 0.5)], "x")
        for x in choix:
            touche = x["depart"] < 6.0 and 2.0 < x["depart"] + x["duree"]
            self.assertEqual(x.get("cadre"), CADRE if touche else None)

    def test_ouverture_exclue_meme_hors_cadre(self):
        index, medias, plans = self.donnees()
        index["banque-generale"]["propre.mp4"]["ecritures"] = analyse(8.0, hors_cadre=[(1.0, 3.0)])
        apres = ec.appliquer(plans, index, medias, REGL)
        exclus = ec.exclus_ouverture(apres, {"longue.mp4": [(25.0, 26.0)]})
        self.assertEqual(exclus["propre.mp4"], [(1.0, 3.0)])
        self.assertEqual(exclus["longue.mp4"], [(25.0, 26.0), (0.0, 5.0)])      # ce que touchent les plans de cette source
        self.assertEqual(ec.exclus_ouverture(plans, {"a": [(1, 2)]}), {"a": [(1, 2)]})      # sans analyse : inchangé

    def test_passage_propre(self):
        a = analyse(30.0, (0.0, 5.0, "titre au milieu", None))
        self.assertIsNone(ec.passage_propre(None, 0, 10))
        self.assertFalse(ec.passage_propre(a, 4.0, 12.0))
        self.assertTrue(ec.passage_propre(a, 5.0, 12.0))

    def test_rendu_avec_cadre(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "s.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=2",
                            "-c:v", "libx264", "-preset", "ultrafast", str(src)], check=True)
            cadre = {"x": 0.4, "y": 0.1, "l": 0.8 * 720 * 9 / 16 / 1280, "h": 0.8}
            f = montage_beat.rendre_segment(src, 0.0, 6, Path(d) / "o.mp4", False, 1, 0.1, 270, 480, cadre=cadre)
            info = montage.infos_video(f)
            self.assertEqual((info["largeur"], info["hauteur"]), (270, 480))


class Priorites(unittest.TestCase):
    def donnees(self):
        index = {
            "banque-generale": {"ville.mp4": {"duree": 60.0}, "ville.mp4#1.00-5.00": {"source": "ville.mp4", "duree": 4.0},
                                "route.mp4": {"duree": 20.0, "ecritures": analyse(20.0)}},
            "banque-alpha": {"alpha_scene.mp4": {"duree": 90.0}, "alpha_studio.mp4": {"duree": 3.0, "largeur": 360, "hauteur": 640}},
            "banque-beta": {"beta_rue.mp4": {"duree": 40.0}, "beta_sortie.mp4": {"duree": 15.0}},
        }
        medias = {"medias": {
            "MD00001": {"genre": "video", "campagnes": ["c1"], "emplacements": ["release:entrees/alpha_teaser.mp4"], "sha256": "s1",
                        "duree": 45.0},
            "MD00002": {"genre": "video", "campagnes": ["c2"], "emplacements": ["release:entrees/ancien.mp4"], "sha256": "s2", "duree": 80.0},
            "MD00003": {"genre": "audio", "campagnes": ["c1"], "emplacements": ["release:sons/alpha.mp3"], "sha256": "s3", "duree": 200.0},
            "MD00004": {"genre": "video", "campagnes": ["c3"], "emplacements": ["release:entrees/offre.mp4"], "sha256": "s4", "duree": 10.0},
        }}
        campagnes = {"campagnes": {
            "c1": {"id": "c1", "statut": "REJOINTE", "statut_site": "en_cours", "date_fin": "2027-01-09", "artiste_ou_streamer": "ALPHA"},
            "c2": {"id": "c2", "statut": "TERMINEE", "statut_site": "terminee", "artiste_ou_streamer": "GAMMA"},
            "c3": {"id": "c3", "statut": "DECOUVERTE", "statut_site": "offre", "date_fin": "2027-01-05", "artiste_ou_streamer": "DELTA"},
        }}
        clips = [{"id": "M1", "plans": [{"nom": "beta_sortie.mp4"}]}, {"id": "M2", "plans": [{"nom": "beta_rue.mp4"}]}]
        decisions = {"M1": {"statut": "approuve"}, "M2": {"statut": "publie"}}
        return index, medias, campagnes, clips, decisions

    def file(self, regl=REGL):
        return ec.file_analyse(*self.donnees(), regl, cle_artiste=lambda c: c["artiste_ou_streamer"].lower())

    def test_ordre_demande(self):
        file = self.file()
        self.assertEqual([(e["rang"], e["nom"]) for e in file], [
            (1, "alpha_teaser.mp4"),                       # ressource d'une campagne rejointe
            (1, "alpha_studio.mp4"), (1, "alpha_scene.mp4"),    # banque de son artiste
            (1, "offre.mp4"),                              # campagne active pas encore rejointe
            (2, "beta_sortie.mp4"),                        # source d'une vidéo approuvée, pas encore publiée
            (3, "ville.mp4"),                              # bibliothèque permanente (route.mp4 est déjà analysée)
            (4, "beta_rue.mp4"), (4, "ancien.mp4")])       # le reste, les plus courtes d'abord
        self.assertNotIn("alpha.mp3", [e["nom"] for e in file])
        self.assertEqual(file[0]["sha256"], "s1")

    def test_quota(self):
        file = self.file()
        self.assertEqual(len(ec.limiter(file, 3, 999)), 3)
        self.assertEqual([e["nom"] for e in ec.limiter(file, 99, 1.5)], ["alpha_teaser.mp4", "alpha_studio.mp4"])   # 45 s + 3 s, puis 90 s de trop
        self.assertEqual(len(ec.limiter(file, 99, 0.1)), 1)          # le premier passe toujours
        self.assertEqual(ec.limiter([], 5, 5), [])
        self.assertEqual(ec.cout_estime(file[:2])["minutes_video"], 0.8)      # 48 s de vidéo

    def test_passage_enregistre_dans_la_fiche_puis_ne_recommence_pas(self):
        index, medias, campagnes, clips, decisions = self.donnees()
        with tempfile.TemporaryDirectory() as d:
            video = synth.fabriquer(Path(d) / "v.mp4", duree=3.0, incrustes=[dict(texte="TITRE ICI", t0=0, t1=3, y=0.5, taille=0.06)])
            lus = []

            def recuperer(release, nom):
                lus.append(f"{release}/{nom}")
                return video
            donnees = {"index": index, "medias": medias, "campagnes": campagnes, "clips": clips, "decisions": decisions,
                       "cle_artiste": lambda c: c["artiste_ou_streamer"].lower()}
            faits = ec.passer(REGL, 2, 99, recuperer, lambda *a: None, donnees)
            self.assertEqual(lus, ["entrees/alpha_teaser.mp4", "banque-alpha/alpha_studio.mp4"])
            self.assertTrue(video.exists())                # un fichier fourni n'est jamais supprimé
            # ressource du registre → fiche du registre ; vidéo de banque → fiche de l'index
            a = medias["medias"]["MD00001"]["ecritures"]
            self.assertEqual(a["empreinte"]["sha256"], "s1")
            self.assertTrue(a["a_exclure"])
            self.assertIn("ecritures", index["banque-alpha"]["alpha_studio.mp4"])
            self.assertEqual(len(faits), 2)
            # deuxième passage : ces deux ressources ne sont plus dans la file (même fichier, même règle)
            reste = [e["nom"] for e in ec.file_analyse(index, medias, campagnes, clips, decisions, REGL, donnees["cle_artiste"])]
            self.assertNotIn("alpha_teaser.mp4", reste)
            self.assertEqual(reste[0], "alpha_scene.mp4")
            # le fichier change (nouvelle empreinte au registre) : l'analyse est à refaire
            medias["medias"]["MD00001"]["sha256"] = "autre"
            self.assertEqual(ec.file_analyse(index, medias, campagnes, clips, decisions, REGL, donnees["cle_artiste"])[0]["raison"],
                             "fichier changé")


if __name__ == "__main__":
    unittest.main()
