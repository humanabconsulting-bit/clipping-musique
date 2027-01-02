"""Passages répétés (refrains, pré-refrains), consensus par ligne, question unique, choix de l'occurrence (02/01/2027).
Morceau inventé : aucun artiste, titre ni texte réel."""
import unittest

from musique import passages_repetes as pr

COUPLET1 = ["je marche seul dans la ville endormie", "les vitrines brillent comme des bijoux", "personne ne connait mon histoire",
            "je compte les pas jusqu'au matin", "la pluie efface toutes mes traces", "un taxi passe sans me regarder"]
PRE = ["mais quand la nuit tombe sur le quai", "tout redevient simple et clair", "je ferme les yeux pour mieux voir"]
REFRAIN = ["sous le lampadaire je t'attends encore", "la lumière danse au bord du trottoir", "on refait le monde jusqu'à l'aurore",
           "personne ne peut nous voir", "sous le lampadaire tout recommence", "je garde ta voix dans ma mémoire"]
COUPLET2 = ["le café ferme ses volets rouillés", "un chien aboie derrière le portail", "mes poches sont vides mais je souris",
            "demain peut attendre encore un peu", "le vent emporte les vieux journaux", "je rentre par le chemin des écoliers"]


def morceau(pre2=None, refrain2=None, queue=()):
    """Segments {a, b, t, p} : couplet, pré-refrain, refrain, couplet, pré-refrain, refrain, puis `queue`."""
    t, out = 10.0, []

    def bloc(lignes, pause=0.3, p=-0.2):
        nonlocal t
        for x in lignes:
            out.append({"a": round(t, 2), "b": round(t + 2.0, 2), "t": x, "p": p})
            t += 2.0 + pause
        t += 1.8                                           # respiration entre deux parties
    for lot in (COUPLET1, PRE, REFRAIN, COUPLET2, pre2 or PRE, refrain2 or REFRAIN):
        bloc(lot)
    for x, p in queue:
        bloc([x], p=p)
    return out


class Sections(unittest.TestCase):
    def test_refrain_et_pre_refrain_retrouves_par_repetition(self):
        s = pr.sections(morceau(), "Lampadaire")
        self.assertEqual([x["type"] for x in s], ["pre_refrain", "refrain"])
        pre, ref = s
        self.assertEqual((len(pre["occurrences"]), len(ref["occurrences"])), (2, 2))
        self.assertEqual([x["texte"] for x in ref["lignes"]], REFRAIN)
        self.assertEqual([x["texte"] for x in pre["lignes"]], PRE)
        self.assertEqual((pre["concordance"], ref["concordance"]), (1.0, 1.0))
        # les deux occurrences sont à la même distance pour les deux sections, et dans l'ordre du morceau
        self.assertAlmostEqual(ref["occurrences"][1][0] - ref["occurrences"][0][0], pre["occurrences"][1][0] - pre["occurrences"][0][0], delta=0.5)
        self.assertLess(pre["occurrences"][0][1], ref["occurrences"][0][0] + 0.01)

    def test_sans_titre_reconnu_on_n_affirme_pas_le_refrain(self):
        self.assertEqual({x["type"] for x in pr.sections(morceau(), "")}, {"section_repetee"})
        self.assertEqual({x["type"] for x in pr.sections(morceau(), "Autre chose")}, {"section_repetee"})

    def test_morceau_sans_repetition(self):
        seg = [{"a": k * 2.5, "b": k * 2.5 + 2, "t": x} for k, x in enumerate(COUPLET1 + COUPLET2)]
        self.assertEqual(pr.sections(seg, "Lampadaire"), [])
        self.assertEqual(pr.sections([], "x"), [])

    def test_ligne_divergente_garde_les_variantes_et_n_invente_rien(self):
        r2 = list(REFRAIN)
        r2[2] = "on refait le monde jusqu'à la mort"          # l'écoute de la 2e occurrence donne un autre mot
        ref = pr.sections(morceau(refrain2=r2), "Lampadaire")[-1]
        niveaux = [x["niveau"] for x in ref["lignes"]]
        self.assertEqual(niveaux.count("divergent"), 1)
        x = ref["lignes"][2]
        self.assertEqual([v["texte"] for v in x["variantes"]], [REFRAIN[2], r2[2]])
        self.assertEqual(x["consensus"], "on refait le monde jusqu'à")       # seulement les mots entendus les deux fois
        self.assertTrue(all(not y["variantes"] and y["consensus"] == y["texte"] for y in ref["lignes"] if y["niveau"] == "concordant"))
        self.assertEqual(ref["concordance"], round(5 / 6, 2))

    def test_meme_mot_ecrit_autrement_reste_concordant(self):
        r2 = list(REFRAIN)
        r2[0] = "sous le lampadaire je t attends encore"        # apostrophe perdue
        r2[5] = "j'garde ta voix dans ma mémoire"               # élision
        ref = pr.sections(morceau(refrain2=r2), "Lampadaire")[-1]
        self.assertEqual({x["niveau"] for x in ref["lignes"]}, {"concordant"})
        self.assertEqual(pr.jetons("Brrr"), pr.jetons("brr"))
        self.assertNotEqual(pr.jetons("le"), pr.jetons("les"))  # une vraie différence reste une différence

    def test_decoupage_different_des_lignes(self):
        """La 2e écoute colle deux lignes en une : l'alignement se fait mot à mot, pas ligne à ligne."""
        seg = morceau()
        k = next(i for i, s in enumerate(seg) if s["t"] == REFRAIN[0] and i > 15)
        seg[k] = {"a": seg[k]["a"], "b": seg[k + 1]["b"], "t": REFRAIN[0] + " " + REFRAIN[1], "p": -0.2}
        del seg[k + 1]
        ref = pr.sections(seg, "Lampadaire")[-1]
        self.assertEqual({x["niveau"] for x in ref["lignes"]}, {"concordant"})
        self.assertEqual(len(ref["lignes"]), 6)


class Question(unittest.TestCase):
    def test_seulement_les_lignes_divergentes(self):
        r2, p2 = list(REFRAIN), list(PRE)
        r2[3], p2[1] = "personne ne veut nous croire", "tout redevient sombre et clair"
        q = pr.question_unique(pr.sections(morceau(pre2=p2, refrain2=r2), "Lampadaire"))
        self.assertEqual((q["divergentes"], q["concordantes"], q["restantes"]), (2, 7, 0))
        self.assertEqual([x["section"] for x in q["lignes"]], ["pre_refrain", "refrain"])
        self.assertEqual(q["lignes"][1]["variantes"], [REFRAIN[3], r2[3]])
        self.assertEqual(len(q["lignes"][1]["minutages"]), 2)
        self.assertTrue(isinstance(q["question"], str) and q["question"])

    def test_rien_a_demander(self):
        self.assertIsNone(pr.question_unique(pr.sections(morceau(), "Lampadaire")))
        self.assertIsNone(pr.question_unique([]))

    def test_liste_courte(self):
        r2 = [x + " vraiment" for x in REFRAIN]
        q = pr.question_unique(pr.sections(morceau(refrain2=r2), "Lampadaire"), maximum=3)
        self.assertEqual((len(q["lignes"]), q["divergentes"], q["restantes"]), (3, 6, 3))


BOUCLE = [("je garde ta voix dans ma mémoire", -0.3), ("je garde ta voix dans ma mémoire", -0.3), ("je garde ta voix dans ma mémo", -1.9),
          ("je garde ta voix", -1.9), ("Sous-titrage FR ?", -0.4)]


class Fiabilite(unittest.TestCase):
    def test_boucle_bruit_et_confiance(self):
        seg = [{"a": 0, "b": 2, "t": "Musique", "p": -0.2}, {"a": 3, "b": 5, "t": "une vraie ligne de paroles ici", "p": -0.2},
               {"a": 5.2, "b": 7, "t": "une vraie ligne de paroles ici", "p": -0.2}, {"a": 8, "b": 10, "t": "ligne mal entendue du tout", "p": -1.5},
               {"a": 11, "b": 13, "t": "ligne sûre par probabilité", "p": 0.8}, {"a": 14, "b": 16, "t": "ligne faible par probabilité", "p": 0.2},
               {"a": 17, "b": 19, "t": "non non", "p": -0.2}, {"a": 19.2, "b": 21, "t": "non non", "p": -0.2}]
        self.assertEqual(pr.fiables(seg), [False, True, False, False, True, False, True, True])   # refrain court répété : gardé

    def test_lignes_depuis_mots(self):
        mots = [{"debut": 0.0, "fin": 0.4, "mot": "un", "proba": 0.9}, {"debut": 0.5, "fin": 0.9, "mot": "deux", "proba": 0.7},
                {"debut": 2.0, "fin": 2.4, "mot": "trois", "proba": 0.5}]
        self.assertEqual(pr.lignes_depuis_mots(mots), [{"a": 0.0, "b": 0.9, "t": "un deux", "p": 0.8}, {"a": 2.0, "b": 2.4, "t": "trois", "p": 0.5}])


class Choix(unittest.TestCase):
    def setUp(self):
        self.seg = morceau(queue=BOUCLE)
        self.secs = pr.sections(self.seg, "Lampadaire")
        self.r1, self.r2 = self.secs[-1]["occurrences"]

    def test_fin_sans_paroles_raccourcie_dans_les_bornes(self):
        fin_vraie = self.r2[1]                                   # fin de la dernière ligne fiable du 2e refrain
        x = pr.raccourcir(self.r2[0], fin_vraie + 14, self.seg, 10)
        self.assertTrue(x["raccourci"])
        self.assertAlmostEqual(x["fin"], fin_vraie, delta=0.01)
        # la durée minimale existante n'est jamais franchie : on s'arrête au minimum, pas en dessous
        x = pr.raccourcir(self.r2[0], fin_vraie + 14, self.seg, 20)
        self.assertEqual((x["raccourci"], x["fin"]), (True, self.r2[0] + 20))
        # déjà au minimum : inchangé, avec le motif
        x = pr.raccourcir(self.r2[0], self.r2[0] + 20.5, self.seg, 20)
        self.assertFalse(x["raccourci"])
        self.assertIn("minimum", x["motif"])

    def test_passage_couvert_inchange(self):
        x = pr.raccourcir(self.r1[0], self.r1[1] + 2, self.seg, 10)
        self.assertEqual((x["raccourci"], x["fin"], x["motif"]), (False, self.r1[1] + 2, ""))
        self.assertFalse(pr.raccourcir(500, 520, self.seg, 10)["raccourci"])

    def test_le_premier_refrain_passe_devant_le_second_qui_finit_sans_paroles(self):
        lot = pr.classer(self.secs, self.seg, 20, 30)
        self.assertEqual([x["occurrence"] for x in lot], [1, 2])
        un, deux = lot
        self.assertAlmostEqual(un["debut"], self.r1[0], delta=0.01)
        self.assertLessEqual(un["duree"], 30)
        self.assertGreater(un["criteres"]["duree"], deux["criteres"]["duree"])
        # 2e refrain : rien de fiable après lui, la durée est trouvée en remontant sur le pré-refrain, jamais dans la boucle
        self.assertAlmostEqual(deux["fin"], self.r2[1], delta=0.01)
        self.assertLess(deux["debut"], self.r2[0])
        self.assertGreaterEqual(deux["duree"], 20)
        self.assertEqual((un["ecarte"], deux["ecarte"]), ("", ""))
        self.assertTrue(all(x["criteres"]["brief"] == 1.0 for x in lot))

    def test_repetition_avec_les_videos_existantes(self):
        un = pr.classer(self.secs, self.seg, 20, 30)[0]
        lot = pr.classer(self.secs, self.seg, 20, 30, deja=[(un["debut"], un["fin"])])
        self.assertEqual(next(x for x in lot if x["occurrence"] == 1)["criteres"]["inedit"], 0.0)
        self.assertEqual(next(x for x in lot if x["occurrence"] == 2)["criteres"]["inedit"], 1.0)

    def test_energie_et_duree_insuffisante(self):
        lot = pr.classer(self.secs, self.seg, 20, 30, energie=lambda a, b: 1.0 if a > 60 else 0.0)
        self.assertEqual({x["occurrence"]: x["criteres"]["energie"] for x in lot}, {1: 0.0, 2: 1.0})
        court = pr.classer(self.secs, [s for s in self.seg if s["t"] in REFRAIN], 25, 30)       # refrains isolés : 13,5 s de paroles
        self.assertTrue(all(x["ecarte"] for x in court))

    def test_brief_refrain_sans_refrain_reconnu(self):
        secs = pr.sections(self.seg, "")
        self.assertTrue(pr.classer(secs, self.seg, 20, 30))                 # sections répétées proposées faute de refrain nommé
        self.assertEqual(pr.classer([], self.seg, 20, 30), [])


ANALYSE = {"beats": [k * 0.5 for k in range(400)], "energie": [0.5] * 400, "duree": 200.0, "mesures": [k * 2.0 for k in range(100)]}


class Branchement(unittest.TestCase):
    def mots(self):
        out = []
        for s in morceau(queue=BOUCLE):
            lot = s["t"].split()
            pas = (s["b"] - s["a"]) / len(lot)
            out += [{"debut": s["a"] + k * pas, "fin": s["a"] + (k + 0.9) * pas, "mot": m, "proba": 0.2 if s["p"] < -1 else 0.9} for k, m in enumerate(lot)]
        return out

    def test_coupe_par_defaut(self):
        c = [{"debut": 70.0, "fin": 100.0, "source_passage": "auto", "details": {}}]
        for cfg in ({}, {"choix_passage": None}, {"choix_passage": {"actif": "oui"}}, {"choix_passage": {"actif": 1}}, {"choix_passage": []}):
            self.assertIs(pr.ajuster_choisis(c, self.mots(), ANALYSE, cfg, "Lampadaire", 20, 30, log=lambda *a: None), c)
        self.assertFalse(pr.reglage({})["actif"])
        self.assertEqual(pr.reglage({"choix_passage": {"actif": True, "fin_sans_paroles_max": 99}})["fin_sans_paroles_max"], 4.0)

    def test_actif_deplace_sur_le_meilleur_refrain_et_jamais_un_passage_impose(self):
        from unittest import mock
        from musique import passages
        cfg = {"choix_passage": {"actif": True}}
        secs = pr.sections(morceau(queue=BOUCLE), "Lampadaire")
        r1, r2 = secs[-1]["occurrences"]
        with mock.patch.object(passages, "mesures", return_value=ANALYSE["mesures"]):
            auto = [{"debut": round(r2[0]), "fin": round(r2[0]) + 30.0, "source_passage": "auto", "details": {}, "type": "drop"}]
            out = pr.ajuster_choisis(auto, self.mots(), ANALYSE, cfg, "Lampadaire", 20, 30, log=lambda *a: None)
            self.assertEqual(out[0]["source_passage"], "refrain_compare")
            self.assertAlmostEqual(out[0]["debut"], r1[0], delta=2.0)
            self.assertTrue(20 <= out[0]["fin"] - out[0]["debut"] <= 30)
            self.assertEqual(auto[0]["source_passage"], "auto")             # l'entrée n'est pas modifiée
            for source in ("impose", "campagne", "tiktok"):
                fixe = [{"debut": round(r2[0]), "fin": round(r2[0]) + 30.0, "source_passage": source, "details": {}}]
                self.assertEqual(pr.ajuster_choisis(fixe, self.mots(), ANALYSE, cfg, "Lampadaire", 20, 30, log=lambda *a: None), fixe)
            self.assertEqual(pr.ajuster_choisis(auto, [], ANALYSE, cfg, "Lampadaire", 20, 30), auto)   # sans transcription : rien


if __name__ == "__main__":
    unittest.main()
