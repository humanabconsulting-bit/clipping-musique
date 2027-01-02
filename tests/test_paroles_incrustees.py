"""Paroles incrustées dans une vidéo (référence non officielle) : réglage coupé par défaut, zones, mots animés,
instants, dédoublonnage, mesures. Textes inventés, aucune vraie parole, aucun réseau."""
import tempfile
import unittest
from pathlib import Path

from musique import paroles_incrustees as p


def ligne(texte, y, h=40, x0=100, x1=900, conf=0.9):
    return {"texte": texte, "conf": conf, "x0": x0, "x1": x1, "y0": y, "y1": y + h}


def lu(t, texte, actif=None, conf=0.9):
    return {"t": t, "texte": texte, "mots": p.jetons(texte), "conf": conf, "actif": actif}


class Reglage(unittest.TestCase):
    def test_coupe_par_defaut(self):
        for cfg in (None, {}, {"paroles_incrustees": None}, {"paroles_incrustees": {}}, {"paroles_incrustees": {"actif": "oui"}},
                    {"paroles_incrustees": {"actif": 1}}, {"paroles_incrustees": "true"}):
            self.assertFalse(p.reglages(cfg)["actif"], cfg)
        self.assertTrue(p.reglages({"paroles_incrustees": {"actif": True, "images_par_seconde": 8}})["actif"])
        self.assertEqual(p.reglages({"paroles_incrustees": {"actif": True, "images_par_seconde": 8}})["images_par_seconde"], 8)

    def test_coupe_rien_n_est_lu(self):
        def interdit(_image):
            raise AssertionError("aucune lecture quand le réglage est coupé")
        r = p.extraire("/chemin/inexistant.mp4", {}, lecteur=interdit)
        self.assertEqual((r["actif"], r["statut"]), (False, "coupe"))


class Zones(unittest.TestCase):
    def echantillons(self):
        paroles = ["LE CIEL EST", "BLEU CE SOIR", "ON MARCHE", "SOUS LA PLUIE", "ENCORE UNE", "FOIS ICI"]
        traduction = ["The sky is blue tonight", "The sky is blue tonight", "We walk in the rain", "We walk in the rain",
                      "One more time here", "One more time here"]
        out = []
        for i in range(6):
            out.append({"t": i * 0.5, "lignes": [
                ligne("Un titre qui ne bouge pas", 300, h=60), ligne(paroles[i], 1300, h=56, x0=300, x1=780),
                ligne(traduction[i], 1760, h=34), ligne("#exemple #fictif #essai", 1850, h=30),
                ligne("@compte.fictif", 80, h=28)]})
        out[2]["lignes"].append(ligne("ENSEIGNE", 700))            # décor vu une seule fois
        return out

    def test_classement(self):
        z = {x["type"]: x for x in p.detecter_zones(self.echantillons(), 1920)}
        self.assertEqual(set(z), {"titre", "paroles", "sous_titres_secondaires", "hashtags", "credit"})
        self.assertEqual((z["paroles"]["y0"], z["paroles"]["y1"]), (1300, 1356))
        self.assertIn("plus grosse écriture", z["paroles"]["raison"])
        self.assertEqual(z["titre"]["stabilite"], 1.0)

    def test_la_reference_entendue_departage(self):
        # même si la traduction était écrite plus gros, la bande qui ressemble à ce qui est chanté est retenue
        e = self.echantillons()
        for x in e:
            x["lignes"][2]["y1"] = x["lignes"][2]["y0"] + 90
        sans = {x["type"]: x for x in p.detecter_zones(e, 1920)}
        self.assertEqual(sans["paroles"]["y0"], 1760)
        avec = {x["type"]: x for x in p.detecter_zones(e, 1920, ["le", "ciel", "est", "bleu", "marche", "pluie"])}
        self.assertEqual(avec["paroles"]["y0"], 1300)
        self.assertIn("mots entendus", avec["paroles"]["raison"])

    def test_aucun_texte_qui_change(self):
        e = [{"t": i * 0.5, "lignes": [ligne("Un titre qui ne bouge pas", 300)]} for i in range(6)]
        self.assertEqual([x["type"] for x in p.detecter_zones(e, 1920)], ["titre"])
        self.assertEqual(p.detecter_zones([{"t": 0, "lignes": []}], 1920), [])

    def test_nature_du_texte(self):
        self.assertEqual(p.classer_texte("#un #deux #trois"), "hashtags")
        self.assertEqual(p.classer_texte("@compte.fictif"), "credit")
        self.assertEqual(p.classer_texte("Prod. by Quelquun"), "credit")
        self.assertEqual(p.classer_texte("LE CIEL EST BLEU"), "texte")


class Assemblage(unittest.TestCase):
    PAS = 0.1

    def test_mot_actif_donne_l_instant_de_chaque_mot(self):
        l = [lu(0.0, "LE CIEL BLEU", 0), lu(0.1, "LE CIEL BLEU", 0), lu(0.2, "LE CIEL BLEU", 1), lu(0.3, "LE CIEL BLEU", 1),
             lu(0.4, "LE CIEL BLEU", 2), lu(0.5, "LE CIEL BLEU", 2), None, None, None,
             lu(0.9, "ON MARCHE", 0), lu(1.0, "ON MARCHE", 1)]
        c = p.assembler(l, self.PAS)
        self.assertEqual([x["texte"] for x in c], ["LE CIEL BLEU", "ON MARCHE"])
        self.assertEqual([(m["mot"], m["debut"], m["fin"]) for m in c[0]["mots"]],
                         [("LE", 0.0, 0.2), ("CIEL", 0.2, 0.4), ("BLEU", 0.4, 0.6)])
        self.assertTrue(c[0]["coloration"])
        self.assertEqual((c[0]["debut"], c[0]["fin"]), (0.0, 0.6))          # apparition / disparition du carton
        self.assertEqual([m["debut"] for m in c[1]["mots"]], [0.9, 1.0])

    def test_apparition_progressive_sans_couleur(self):
        l = [lu(0.0, "LE"), lu(0.1, "LE"), lu(0.2, "LE CIEL"), lu(0.3, "LE CIEL"), lu(0.4, "LE CIEL BLEU"), lu(0.5, "LE CIEL BLEU")]
        c = p.assembler(l, self.PAS)
        self.assertEqual(len(c), 1)
        self.assertFalse(c[0]["coloration"])
        self.assertEqual([(m["mot"], m["debut"]) for m in c[0]["mots"]], [("LE", 0.0), ("CIEL", 0.2), ("BLEU", 0.4)])

    def test_fondu_et_lecture_isolee_fausse(self):
        # deux images illisibles pendant un fondu et une lecture fausse isolée : un seul carton, le bon texte
        l = [lu(0.0, "SOUS LA PLUIE"), None, None, lu(0.3, "SOUS LA PLUIE"), lu(0.4, "SOUS LA PLU1E", conf=0.5),
             lu(0.5, "SOUS LA PLUIE"), lu(0.6, "SOUSLA PLUIE")]
        c = p.assembler(l, self.PAS)
        self.assertEqual([x["texte"] for x in c], ["SOUS LA PLUIE"])
        self.assertEqual(c[0]["images"], 5)

    def test_doublon_colle_fusionne_mais_vraie_repetition_gardee(self):
        l = [lu(0.0, "ENCORE UNE FOIS"), lu(0.1, "ENCORE UNE FOIS"), None, None, None, lu(0.5, "ENCORE UNE FOIS"),
             *[None] * 10, lu(1.6, "ENCORE UNE FOIS"), lu(1.7, "ENCORE UNE FOIS")]
        c = p.assembler(l, self.PAS)
        self.assertEqual([(x["debut"], x["fin"]) for x in c], [(0.0, 0.6), (1.6, 1.8)])
        self.assertEqual(c[0]["fusions"], 1)
        rep = p.repetitions(c)
        self.assertEqual(rep["textes_repetes"], 1)
        self.assertEqual(rep["occurrences"][0]["instants"], [0.0, 1.6])

    def test_confiance_selon_la_note_de_lecture(self):
        c = p.assembler([lu(0.1 * i, "MOT DOUTEUX", conf=0.55) for i in range(4)], self.PAS)
        self.assertEqual([m["confiance"] for m in c[0]["mots"]], ["faible", "faible"])
        c = p.assembler([lu(0.1 * i, "MOT NET", conf=0.93) for i in range(4)], self.PAS)
        self.assertEqual([m["confiance"] for m in c[0]["mots"]], ["elevee", "elevee"])

    def test_lecture_longue_isolee_ne_gagne_pas(self):
        l = [lu(0.0, "MOT PARASITE"), lu(0.1, "MOT"), lu(0.2, "MOT"), lu(0.3, "MOT")]
        self.assertEqual([x["texte"] for x in p.assembler(l, self.PAS)], ["MOT"])

    def test_images_du_fondu_rattachees_au_carton(self):
        # 2 images lues de travers pendant le fondu d'entrée, collées au carton : pas de faux carton, début avancé
        l = [lu(0.0, "LE CIEL"), lu(0.1, "LE CIEL"), lu(0.2, "LE CIEL"), lu(0.3, "s0 Ia p!", conf=0.5), lu(0.4, "SOU LA PL", conf=0.6),
             lu(0.5, "SOUS LA PLUIE"), lu(0.6, "SOUS LA PLUIE"), lu(0.7, "SOUS LA PLUIE")]
        c = p.assembler(l, self.PAS)
        self.assertEqual([(x["texte"], x["debut"], x["fin"]) for x in c], [("LE CIEL", 0.0, 0.3), ("SOUS LA PLUIE", 0.3, 0.8)])
        self.assertEqual(c[1]["minutage"], "carton")
        self.assertEqual({m["debut"] for m in c[1]["mots"]}, {0.3})

    def test_carton_court_net_et_isole_garde(self):
        l = [lu(0.0, "OUI", conf=0.95), *[None] * 6, lu(0.7, "ENCORE UNE FOIS"), lu(0.8, "ENCORE UNE FOIS"), lu(0.9, "ENCORE UNE FOIS")]
        self.assertEqual([x["texte"] for x in p.assembler(l, self.PAS)], ["OUI", "ENCORE UNE FOIS"])

    def test_decoupe_lue_dans_l_image_preferee(self):
        colle = dict(lu(0.0, "SOUSLAPLUIE"), decoupe="lecture")
        net = dict(lu(0.1, "SOUS LA PLUIE"), decoupe="lettres")
        c = p.assembler([colle, dict(colle, t=0.2), dict(colle, t=0.3), net], self.PAS)
        self.assertEqual((c[0]["texte"], c[0]["decoupe"]), ("SOUS LA PLUIE", "lettres"))

    def test_lettres_visibles_non_lues_signalees(self):
        # l'image montre 10 lettres, la lecture n'en donne que 9 sur la plupart des images : carton signalé
        l = [dict(lu(0.1 * i, "EST PAS LA", conf=0.9), lettres_image=10) for i in range(4)]
        c = p.assembler(l, self.PAS)[0]
        self.assertEqual(c["alerte"], "lettres visibles non lues")
        self.assertEqual({m["confiance"] for m in c["mots"]}, {"moyenne"})
        l = [dict(lu(0.1 * i, "EST PAS LA", conf=0.9), lettres_image=8, lettres_hors_boite=1) for i in range(3)] + [lu(0.3, "C'EST PAS LA")]
        c = p.assembler(l, self.PAS)[0]
        self.assertEqual((c["texte"], c["alerte"]), ("EST PAS LA", "lettres visibles non lues"))
        self.assertEqual(c["variantes"], [{"texte": "C'EST PAS LA", "images": 1}])
        l = [dict(lu(0.1 * i, "EST PAS LA", conf=0.9), lettres_image=8) for i in range(4)]
        self.assertNotIn("alerte", p.assembler(l, self.PAS)[0])

    def test_rien_lu(self):
        self.assertEqual(p.assembler([None, None], self.PAS), [])


class Lecture(unittest.TestCase):
    """Sur une petite image fabriquée (lettres blanches à contour noir), avec un faux lecteur : aucune dépendance OCR."""

    def bande(self, mots, couleurs=None, fond=(120, 150, 90)):
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont
        police = ImageFont.truetype(str(Path(__file__).resolve().parent.parent / "polices" / "Montserrat-Black.ttf"), 56)
        im = Image.new("RGB", (900, 160), fond)
        d = ImageDraw.Draw(im)
        def avance(c):
            return d.textlength(c, font=police) + (4 if c != " " else 0)      # lettres bien séparées par leur contour
        texte = " ".join(mots)
        x = x0 = (900 - sum(avance(c) for c in texte)) / 2
        for i, m in enumerate(mots):
            for c in m + " ":
                d.text((x, 80), c, font=police, fill=(couleurs or {}).get(i, (255, 255, 255)), anchor="lm", stroke_width=4, stroke_fill=(0, 0, 0))
                x += avance(c)
        boite = {"x0": x0 - 4, "x1": x + 4, "y0": 50, "y1": 110}
        return np.array(im)[..., ::-1].copy(), boite

    def test_mots_colles_recoupes_par_les_lettres(self):
        bande, boite = self.bande(["SOUS", "LA", "PLUIE"])
        self.assertEqual(p.decoupe_par_lettres(bande, boite, "SOUSLAPLUIE"), ["SOUS", "LA", "PLUIE"])
        self.assertEqual(p.decoupe_par_lettres(bande, boite, "SOUSLA PLUIE"), ["SOUS", "LA", "PLUIE"])

    def test_apostrophe_ne_coupe_pas(self):
        bande, boite = self.bande(["ON", "S'Y", "PERD"])
        self.assertEqual(p.decoupe_par_lettres(bande, boite, "ONS'YPERD"), ["ON", "S'Y", "PERD"])

    def test_compte_de_lettres_faux_rien_n_est_devine(self):
        bande, boite = self.bande(["SOUS", "LA", "PLUIE"])
        self.assertIsNone(p.decoupe_par_lettres(bande, boite, "SOUSLAPLUI"))
        self.assertIsNone(p.decoupe_par_lettres(bande, boite, "SOUSLAPLUIES"))

    def test_mot_en_couleur_lu_a_sa_place(self):
        # le mot en couleur est détecté dans une boîte à part, un peu plus haute : il reste à gauche, à sa place
        bande, boite = self.bande(["PLUIE", "ET", "VENT"], couleurs={0: (40, 110, 255)})

        def lecteur(_image):
            return [{"texte": "ET VENT", "conf": 0.9, "x0": 400, "x1": 700, "y0": 52, "y1": 108},
                    {"texte": "PLUiE", "conf": 0.8, "x0": 200, "x1": 390, "y0": 55, "y1": 112}]
        l = p.lire_bande(bande, lecteur, (1.0,))
        self.assertEqual(l["mots"], ["PLUIE", "ET", "VENT"])

    def test_mot_coupe_par_la_couleur_recolle(self):
        # « PLUVIEUX ET » : la détection coupe le mot en couleur et lit deux fois la lettre de la jointure
        bande, _ = self.bande(["PLUVIEUX", "ET"])

        def lecteur(_image):
            return [{"texte": "PLUVI", "conf": 0.9, "x0": 200, "x1": 420, "y0": 52, "y1": 108},
                    {"texte": "IEUX ET", "conf": 0.9, "x0": 400, "x1": 700, "y0": 52, "y1": 108}]
        self.assertEqual(p.lire_bande(bande, lecteur, (1.0,))["texte"], "PLUVIEUX ET")
        # deux boîtes qui ne se chevauchent pas restent deux mots
        self.assertEqual(p._joindre([{"texte": "LE", "x0": 0, "x1": 90, "y0": 0, "y1": 50},
                                     {"texte": "ETE", "x0": 110, "x1": 260, "y0": 0, "y1": 50}]), "LE ETE")

    def test_capitales_sur_toute_la_video(self):
        l = [lu(0.1 * i, "LE CIEL BLEU") for i in range(4)] + [None] * 5 + [lu(1.0 + 0.1 * i, "Tout ca", conf=0.6) for i in range(4)] \
            + [None] * 5 + [lu(2.0 + 0.1 * i, "SOUS LA PLUIE") for i in range(4)]
        self.assertEqual([c["texte"] for c in p.assembler(l, 0.1)], ["LE CIEL BLEU", "TOUT CA", "SOUS LA PLUIE"])
        # une vidéo écrite en minuscules n'est pas touchée
        l = [lu(0.1 * i, "le ciel bleu") for i in range(4)]
        self.assertEqual([c["texte"] for c in p.assembler(l, 0.1)], ["le ciel bleu"])

    def test_secours_seulement_si_rien_n_est_lu(self):
        bande, _ = self.bande(["MOT"])
        appels = []

        def lecteur(image):
            appels.append(image.shape)
            return [] if len(appels) < 4 else [{"texte": "MOT", "conf": 0.7, "x0": 700, "x1": 1100, "y0": 100, "y1": 220}]
        l = p.lire_bande(bande, lecteur, (1.0, 0.5))
        self.assertEqual((l["texte"], l["variante"]), ("MOT", "x2"))
        self.assertEqual(len(appels), 4)                 # brut, luminosité, réduite, puis 1re variante de secours
        self.assertEqual(l["boite"]["x0"], 350)          # ramenée à la taille de la bande
        self.assertIsNone(p.lire_bande(bande, lambda _i: [], (1.0,)))


class Mesures(unittest.TestCase):
    def test_comparaison(self):
        lus = [{"mot": "LE", "debut": 1.0}, {"mot": "CIEL", "debut": 1.3}, {"mot": "BLEU", "debut": 1.6}, {"mot": "XYZ", "debut": 2.0}]
        ref = [{"mot": "le", "debut": 1.1}, {"mot": "ciel", "debut": 1.5}, {"mot": "est", "debut": 1.6}, {"mot": "bleu", "debut": 1.8}]
        m = p.comparer(lus, ref)
        self.assertEqual((m["communs_dans_l_ordre"], m["taux_lus_retrouves"], m["taux_reference_retrouvee"]), (3, 0.75, 0.75))
        self.assertEqual(m["ordre"], 1.0)
        self.assertEqual(m["ecart_absolu_median"], 0.2)
        self.assertEqual(m["non_retrouves"], ["XYZ"])
        inverse = p.comparer(list(reversed(lus[:3])), ref)
        self.assertLess(inverse["ordre"], 0.5)
        self.assertIsNone(p.comparer([], ref)["taux_lus_retrouves"])

    def test_accent_repris_seulement_si_memes_lettres(self):
        mots = [{"mot": "TETE"}, {"mot": "ETE"}, {"mot": "PRES"}, {"mot": "AUTRE"}]
        n = p.reprendre_accents(mots, ["tête", "été", "près", "prés", "autrement"])
        self.assertEqual(n, 2)
        self.assertEqual([m["mot"] for m in mots], ["TÊTE", "ÉTÉ", "PRES", "AUTRE"])     # deux écritures possibles : rien
        self.assertEqual(mots[0]["mot_lu"], "TETE")

    def test_banque_jamais_valide(self):
        c = p.assembler([lu(0.0, "LE CIEL", 0), lu(0.1, "LE CIEL", 1)], 0.1)
        e = p.vers_banque(c, 60.0, "essai:sous_titres_incrustes")
        self.assertEqual(e["zones_valides"], [])
        self.assertEqual(e["reference"], "reference_non_officielle")
        self.assertEqual({m["statut"] for m in e["mots"]}, {"auto"})
        self.assertEqual([m["t"] for m in e["mots"]], [60.0, 60.1])
        self.assertTrue(e["mots"][0]["phrase"])
        from musique import paroles_verifiees
        self.assertIsNone(paroles_verifiees.mots_valides("k", 60.0, 61.0, {"k": e}), "jamais réutilisée comme validée")


def _video_synthetique(chemin: Path, cartons, ips=8, taille=(540, 960)):
    """Mots animés connus : 2–3 mots au milieu, le mot actif d'une autre couleur, fondu à l'apparition ; titre fixe en
    haut, hashtags en bas, fond qui bouge."""
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    racine = Path(__file__).resolve().parent.parent / "polices"
    gras = ImageFont.truetype(str(racine / "Montserrat-Black.ttf"), 44)
    petit = ImageFont.truetype(str(racine / "Montserrat-ExtraBold.ttf"), 26)
    l, h = taille
    sortie = cv2.VideoWriter(str(chemin), cv2.VideoWriter_fourcc(*"mp4v"), ips, taille)
    fin = max(c[1] for c in cartons) + 0.25
    for n in range(int(fin * ips)):
        t = n / ips
        fond = np.zeros((h, l, 3), dtype=np.uint8)
        yy, xx = np.mgrid[0:h, 0:l]
        fond[..., 0] = (60 + 40 * np.sin((xx + 40 * t) / 90)).astype(np.uint8)
        fond[..., 1] = (70 + 30 * np.cos((yy - 25 * t) / 70)).astype(np.uint8)
        fond[..., 2] = 50
        im = Image.fromarray(fond)
        d = ImageDraw.Draw(im)
        d.text((l / 2, 150), "Un titre inventé fixe", font=petit, fill=(255, 255, 255), anchor="mm")
        d.text((l / 2, 900), "#exemple #fictif #essai", font=petit, fill=(255, 255, 255), anchor="mm")
        for debut, finc, mots in cartons:
            if not debut <= t < finc:
                continue
            alpha = min(1.0, (t - debut) / 0.15 + 0.35)
            duree = (finc - debut) / len(mots)
            actif = min(len(mots) - 1, int((t - debut) / duree))
            largeurs = [d.textlength(m, font=gras) for m in mots]
            esp = d.textlength(" ", font=gras)
            x = (l - sum(largeurs) - esp * (len(mots) - 1)) / 2
            for i, m in enumerate(mots):
                coul = (255, 140, 0) if i == actif else (255, 255, 255)
                d.text((x, 480), m, font=gras, fill=tuple(int(c * alpha) for c in coul), anchor="lm")
                x += largeurs[i] + esp
        sortie.write(cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR))
    sortie.release()


class BoutEnBoutSynthetique(unittest.TestCase):
    """Vidéo fabriquée avec des mots connus : mesure l'outil, pas une vraie vidéo. Lent (vraie lecture OCR, ~40 s) :
    ne tourne que sur demande — PAROLES_OCR=1 python3 -m pytest tests/test_paroles_incrustees.py -k Synthetique"""

    CARTONS = [(0.25, 1.0, ["LE", "CIEL", "BLEU"]), (1.25, 1.75, ["ON", "MARCHE"]), (2.0, 2.75, ["SOUS", "LA", "PLUIE"])]

    def test_mots_ordre_instants(self):
        import os
        if not os.environ.get("PAROLES_OCR"):
            self.skipTest("essai OCR réel, sur demande : PAROLES_OCR=1")
        try:
            import cv2  # noqa: F401
            import rapidocr_onnxruntime  # noqa: F401
        except ImportError:
            self.skipTest("OCR local (rapidocr-onnxruntime) ou OpenCV absent")
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "synthese.mp4"
            _video_synthetique(f, self.CARTONS)
            r = p.extraire(f, {"paroles_incrustees": {"actif": True, "images_par_seconde": 8, "echelles": [1.0]}})
        types = {z["type"] for z in r["zones"]}
        self.assertTrue({"titre", "paroles", "hashtags"} <= types, types)
        self.assertEqual(r["statut"], "reference_non_officielle")
        self.assertTrue(any("titre" in t.lower() for t in r["titre"]), r["titre"])
        self.assertTrue(r["hashtags"] and all("#" in t for t in r["hashtags"]))
        attendus = [{"mot": m, "debut": a + i * (b - a) / len(mots)} for a, b, mots in self.CARTONS for i, m in enumerate(mots)]
        lus = [m for c in r["cartons"] for m in c["mots"]]
        m = p.comparer(lus, attendus, tolerance=0.25)
        self.assertGreaterEqual(m["taux_reference_retrouvee"], 0.9, m)
        self.assertGreaterEqual(m["taux_lus_retrouves"], 0.9, m)
        self.assertEqual(m["ordre"], 1.0, m)
        self.assertLessEqual(m["ecart_absolu_median"], 0.2, m)
        self.assertEqual([c["texte"] for c in r["cartons"]], ["LE CIEL BLEU", "ON MARCHE", "SOUS LA PLUIE"])
        self.assertEqual([c["minutage"] for c in r["cartons"]], ["mot", "mot", "mot"])        # mot actif en couleur
        if os.environ.get("PAROLES_MESURES"):
            print("\nMESURES_SYNTHESE", {k: v for k, v in m.items() if k != "non_retrouves"}, [(x["mot"], x["debut"]) for x in lus])


if __name__ == "__main__":
    unittest.main()
