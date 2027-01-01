"""Contrôle des paroles AVANT le montage (01/01/2027) : mêmes définitions que la validation, ordre des sources, recalage,
autre passage, attente de paroles avec sa cause, et garantie « aucune correction manuelle écrasée ». Paroles inventées."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from musique import agence, avant_montage as am, calage, morceaux, paroles, run, validation
from musique import paroles_verifiees as pv

MUET = lambda *a, **k: None  # noqa: E731
MOTS = ("lune rouge sur la ville je marche seul vers demain le vent porte mon nom comme un tambour lointain "
        "sous les lampes jaunes on compte les pas perdus chacun garde son secret dans une poche trop petite").split()
AUTRES = ("pierre bleue dans ma main gauche elle brille quand tu passes devant la porte du jardin ferme "
          "personne ne sait pourquoi le chien aboie toujours vers midi quand sonne la cloche du village").split()
R = validation.reglage({}, None, {})                     # seuils par défaut : 0,70 / 0,70 / 0,85


def chant(mots, debut=0.0, pas=0.4, proba=0.9):
    return [{"debut": round(debut + k * pas, 3), "fin": round(debut + k * pas + pas * 0.8, 3), "mot": m, "proba": proba,
             "phrase": False} for k, m in enumerate(mots)]


def lignes(mots, par=6, debut=None, pas=0.4):
    return [{"debut": None if debut is None else round(debut + k * pas, 2), "texte": " ".join(mots[k:k + par])}
            for k in range(0, len(mots), par)]


def fiche(accord=0.8, source="bibliotheque", caches=0, **plus):
    """Ce que le montage sait d'une vidéo juste avant le rendu."""
    c = {"id": "v1", "code": "M0900", "artiste": "art", "titre_son": "T", "source": "art_t.mp3", "debut": 10.0, "fin": 24.0,
         "duree": 14.0, "texte": "paroles", "mode": "son", "source_passage": "auto", "type": "drop",
         "paroles_source": source, "paroles_a_verifier": bool(caches),
         "paroles_niveaux": {"elevee": 30, "moyenne": 2, "faible": caches, "incomprehensible": 0},
         "paroles_mots": [[w["debut"], w["mot"]] for w in chant(MOTS)],
         "controle_paroles": {"etat": "ok", "anomalies": [], "mesures": {"accord": accord}}}
    c.update(plus)
    return c


class Reglage(unittest.TestCase):
    def test_coupe_par_defaut(self):
        self.assertFalse(am.reglage({})["actif"])
        for abime in ("oui", 1, {"actif": "true"}, {"actif": 1}, [True], None):
            self.assertFalse(am.reglage({"controle_avant_montage": abime})["actif"], abime)
        self.assertTrue(am.reglage({"controle_avant_montage": {"actif": True}})["actif"])

    def test_nombre_de_passages_borne(self):
        f = lambda n: am.reglage({"controle_avant_montage": {"actif": True, "passages_max": n}})["passages_max"]  # noqa: E731
        self.assertEqual([f(0), f(2), f(99), f("4"), f(True)], [1, 2, 5, 3, 3])


class Prevision(unittest.TestCase):
    def test_memes_definitions_que_la_validation(self):
        """Pour la même fiche, les motifs de paroles prévus sont exactement ceux que `validation.niveau` donnera."""
        cas = [fiche(), fiche(accord=0.69), fiche(accord=0.55), fiche(source="whisper+voix_separee", accord=0.95),
               fiche(caches=4), fiche(accord=None), fiche(controle_paroles=None), fiche(source="paroles_verifiees", accord=None),
               fiche(source="paroles_2424", accord=0.9), fiche(source="paroles_en_ligne", accord=0.7)]
        for c in cas:
            p = am.prevoir(c, R, entendus=chant(MOTS))
            complet = validation.niveau(c, {}, {}, None, None, R)["motifs"]
            attendus = [m for m in complet if m in validation.motifs_paroles(c, {}, R)[0]]
            self.assertEqual(p["motifs"], attendus, c["paroles_source"])
            self.assertEqual(p["ok"], not attendus)

    def test_seuil_jamais_abaisse(self):
        self.assertFalse(am.prevoir(fiche(accord=0.69), R, entendus=chant(MOTS))["ok"])
        self.assertTrue(am.prevoir(fiche(accord=0.70), R, entendus=chant(MOTS))["ok"])
        # un réglage qui voudrait 30 % est ramené au plancher de la validation ; le contrôle n'a aucun seuil à lui
        bas = validation.reglage({"validation_auto": {"accord_min": 0.3, "chant_visible_min": 0.1}}, None, {})
        self.assertEqual((bas["accord_min"], bas["chant_visible_min"]), (0.5, 0.5))
        self.assertFalse(am.prevoir(fiche(accord=0.49), bas, entendus=chant(MOTS))["ok"])
        strict = dict(R, accord_min=0.9)
        p = am.prevoir(fiche(accord=0.8), strict, entendus=chant(MOTS))
        self.assertEqual((p["ok"], p["cause"], p["mesures"]["accord_min"]), (False, "synchronisation", 0.9))
        self.assertFalse(hasattr(am, "ACCORD_MIN"))

    def test_causes(self):
        e = chant(MOTS)
        p = am.prevoir(fiche(source="whisper+voix_separee", accord=0.95, caches=3), R, entendus=e)
        self.assertEqual((p["cause"], p["du_morceau"]), ("sans_texte", True))            # aucun texte : tout le morceau
        p = am.prevoir(fiche(accord=0.6), R, entendus=e)
        self.assertEqual((p["cause"], p["du_morceau"]), ("synchronisation", False))
        p = am.prevoir(fiche(caches=5), R, entendus=e)
        self.assertEqual((p["cause"], p["du_morceau"]), ("mots_caches", False))
        self.assertEqual(am.prevoir(fiche(), R, entendus=e)["cause"], "")
        p = am.prevoir(fiche(source="whisper+voix_separee", accord=0.95), R, entendus=e, texte_connu=True)
        self.assertEqual((p["cause"], p["du_morceau"]), ("texte_hors_passage", False))   # un texte existe : défaut du passage

    def test_texte_valide_par_le_proprietaire(self):
        p = am.prevoir(fiche(source="paroles_verifiees", accord=None, paroles_a_verifier=False), R, entendus=chant(MOTS))
        self.assertTrue(p["ok"])                                                  # seul le rendu compte, comme dans la validation

    def test_document_2424_est_un_texte_de_reference(self):
        p = am.prevoir(fiche(source="paroles_2424", accord=0.9), R, entendus=chant(MOTS))
        self.assertTrue(p["ok"], p["motifs"])
        w = {"mot": "lune", "entendu": False}
        self.assertEqual(paroles.niveau(w, "paroles_2424", {}), "moyenne")         # mot du document non entendu : jamais « sûr »
        self.assertEqual(paroles.niveau(dict(w, entendu=True), "paroles_2424", {}), "elevee")

    def test_passage_incertain_ne_suspend_rien(self):
        p = am.prevoir(fiche(passage_doute=True), R, entendus=chant(MOTS))
        self.assertTrue(p["ok"] and p["passage_a_confirmer"])
        self.assertIn(am.PASSAGE_INCERTAIN, p["avertissements"])
        self.assertIn(am.PASSAGE_INCERTAIN, validation.motifs_paroles(fiche(passage_doute=True), {}, R)[0])   # validation inchangée

    def test_chant_sans_paroles_prevu(self):
        e = chant(MOTS, pas=0.4)                                                  # 36 mots chantés sur 14,4 s
        moitie = [w for w in e if w["debut"] < 7.0]                               # les paroles s'arrêtent au milieu
        c = fiche(paroles_mots=[[w["debut"], w["mot"]] for w in moitie], duree=15.0)
        p = am.prevoir(c, R, moitie, e)
        self.assertEqual(p["cause"], "chant_sans_paroles")
        self.assertLess(p["mesures"]["chant"][0], 9)
        self.assertEqual(p["mesures"]["chant"][1], 14)
        self.assertTrue(am.prevoir(fiche(duree=15.0), R, e, e)["ok"])             # paroles partout : rien à signaler
        # écoute trop pauvre (moins de 8 mots) : non mesurable, comme le contrôle du fichier exporté
        self.assertEqual(am.chant_prevu(moitie, e[:5], 15.0)["regardes"], 0)

    def test_marge_de_la_prevision(self):
        """Un seul instant manquant de plus que le seuil ne refuse pas (la prévision n'est pas une lecture d'images)."""
        e = chant(MOTS, pas=0.4)
        vus = {}
        for n in range(len(e), 0, -1):                                            # paroles arrêtées de plus en plus tôt
            p = am.prevoir(fiche(duree=15.0), R, e[:n], e)
            vus.setdefault(p["mesures"]["chant"][0], p["ok"])
        self.assertEqual(R["chant_visible_min"], 0.85)                            # 12 instants sur 14 exigés sur le fichier exporté
        self.assertEqual([vus[k] for k in (14, 13, 12, 11, 10, 9)], [True, True, True, True, False, False])

    def test_affichage_un_mot_a_la_fois(self):
        mots = [{"debut": 0.0, "fin": 0.3, "mot": "a"}, {"debut": 0.5, "fin": 0.8, "mot": "b"}, {"debut": 5.0, "fin": 5.2, "mot": "c"}]
        self.assertEqual(am.affichage(mots, 10.0), [(0.0, 0.5), (0.5, 1.15), (5.0, 5.55)])


class Recalage(unittest.TestCase):
    """Étape 4 : un calage correct mais sous le seuil de la validation est refait autrement, le meilleur est gardé."""

    def setUp(self):
        self.e = chant(MOTS)
        self.un_sur_deux = [dict(w, entendu=True) for w in self.e[::2]]           # 50 % des mots entendus affichés
        self.complet = [dict(w, entendu=True) for w in self.e]

    def faux_calage(self, lot, entendus, duree, debut, voix):
        avec_horaires = any(x["debut"] is not None for x in lot)
        m = self.un_sur_deux if avec_horaires else self.complet
        return [dict(w) for w in m], {"methode": "horaires_lignes" if avec_horaires else "texte_entendu", "ecart": 0.0,
                                      "accord": calage.accord(m, entendus)}

    def test_sous_le_seuil_recale(self):
        L = lignes(MOTS, debut=0)
        with mock.patch.object(paroles.calage, "caler", side_effect=self.faux_calage):
            _, avant = paroles._caler_et_controler(L, self.e, 15, 0, None, MUET)
            m, info = paroles._caler_et_controler(L, self.e, 15, 0, None, MUET, 0.70, lambda x: calage.accord(x, self.e))
        self.assertEqual((avant["methode"], avant["recale"]), ("horaires_lignes", False))      # sans seuil visé : comme avant
        self.assertNotIn("accord_prevu", avant)
        self.assertEqual((info["methode"], info["recale"], info["accord_prevu"]), ("texte_entendu", True, 1.0))
        self.assertEqual(len(m), len(MOTS))

    def test_recalage_moins_bon_jamais_garde(self):
        L = lignes(MOTS, debut=0)

        def inverse(lot, entendus, duree, debut, voix):                          # ici ce sont les horaires qui sont les meilleurs
            avec = any(x["debut"] is not None for x in lot)
            m = [w for k, w in enumerate(self.e) if k % 3] if avec else self.e[::2]
            return [dict(w, entendu=True) for w in m], {"methode": "horaires_lignes" if avec else "texte_entendu", "ecart": 0.0,
                                                        "accord": calage.accord(m, entendus)}
        with mock.patch.object(paroles.calage, "caler", side_effect=inverse):
            _, info = paroles._caler_et_controler(L, self.e, 15, 0, None, MUET, 0.70, lambda x: calage.accord(x, self.e))
        self.assertEqual((info["methode"], info["recale"]), ("horaires_lignes", False))        # le meilleur des deux est gardé
        self.assertTrue(0.5 < info["accord_prevu"] < 0.70)                                     # sous le seuil : rien n'est arrondi


class Sources(unittest.TestCase):
    """Étapes 1 à 3 : ordre des sources dans `paroles_passage`, avec le seuil visé."""

    def passage(self, connues, vise, en_ligne=None, entendus=None):
        # la fin du passage est mal entendue (probabilité faible) : ce que le texte ne couvre pas reste caché, jamais inventé
        e = entendus or chant(MOTS[:20]) + chant(MOTS[20:], debut=8.0, proba=0.2)
        rapport = {}
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(paroles.montage, "duree_video", return_value=15.0), \
                mock.patch.object(paroles, "separer_voix", return_value=None), \
                mock.patch.object(paroles.montage, "transcrire", return_value=([dict(w) for w in e], "fr")), \
                mock.patch.object(paroles, "chercher_en_ligne", return_value=en_ligne) as net:
            mots, _, origine = paroles.paroles_passage(Path(d) / "p.wav", Path(d), {}, None, 0.0, log=MUET, rapport=rapport,
                                                       lignes_connues=connues, accord_vise=vise)
        return mots, origine, rapport, net

    def test_premiere_source_suffisante(self):
        _, origine, rapport, _ = self.passage([("paroles_2424", lignes(MOTS)), ("bibliotheque", lignes(AUTRES))], 0.70)
        self.assertEqual((origine, rapport["source"]), ("paroles_2424", "bibliotheque"))

    def test_source_suivante_si_sous_le_seuil(self):
        melange = MOTS[:20] + AUTRES[:16]                                         # document incomplet : 55 % seulement
        connues = [("paroles_2424", lignes(melange)), ("bibliotheque", lignes(MOTS))]
        _, origine, rapport, _ = self.passage(connues, 0.70)
        self.assertEqual(origine, "bibliotheque")
        self.assertGreaterEqual(rapport["accord_prevu"], 0.70)
        _, origine, rapport, _ = self.passage(connues, None)                      # contrôle coupé : comportement d'avant
        self.assertEqual(origine, "paroles_2424")
        self.assertNotIn("accord_prevu", rapport)

    def test_texte_du_proprietaire_jamais_remplace(self):
        """Le texte donné par le propriétaire reste la source, même si un texte moins sûr colle mieux à l'écoute."""
        du_proprietaire = MOTS[:20] + AUTRES[:16]
        connues = [("fichier_paroles", lignes(du_proprietaire)), ("bibliotheque", lignes(MOTS))]
        mots, origine, rapport, net = self.passage(connues, 0.70)
        self.assertEqual(origine, "fichier_paroles")
        self.assertLess(rapport["accord_prevu"], 0.70)                            # sous le seuil : le contrôle avant montage décidera
        self.assertIn("pierre", [w["mot"] for w in mots])

    def test_aucune_source_au_seuil(self):
        """La meilleure source est rendue telle quelle (jamais la reconnaissance seule, jamais un seuil abaissé)."""
        connues = [("paroles_2424", lignes(MOTS[:14] + AUTRES[:22])), ("bibliotheque", lignes(MOTS[:20] + AUTRES[:16]))]
        _, origine, rapport, _ = self.passage(connues, 0.70)
        self.assertEqual(origine, "bibliotheque")
        self.assertLess(rapport["accord_prevu"], 0.70)

    def test_internet_apres_la_bibliotheque(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "paroles_lrclib.txt"
            f.write_text("\n".join(x["texte"] for x in lignes(MOTS)), encoding="utf-8")
            _, origine, _, net = self.passage([("bibliotheque", lignes(MOTS))], 0.70, en_ligne=f)
            self.assertEqual((origine, net.call_count), ("bibliotheque", 0))      # texte connu suffisant : aucune recherche
            _, origine, rapport, net = self.passage([("bibliotheque", lignes(MOTS[:20] + AUTRES[:16]))], 0.70, en_ligne=f)
            self.assertEqual((origine, rapport["source"], net.call_count), ("paroles_en_ligne", "lrclib", 1))

    def test_sans_aucun_texte(self):
        mots, origine, rapport, _ = self.passage([], 0.70)
        self.assertEqual((origine, rapport["methode"]), ("whisper", "reconnaissance"))


class Suite(unittest.TestCase):
    def test_autre_passage_puis_attente(self):
        p = am.prevoir(fiche(accord=0.6), R, entendus=chant(MOTS))
        r = am.reglage({"controle_avant_montage": {"actif": True}})
        e = [am.essai(fiche(accord=0.6), p)]
        self.assertEqual(am.suite(p, e, r, True), "autre_passage")
        self.assertEqual(am.suite(p, e, r, False), "attendre")                    # passage imposé par le brief
        self.assertEqual(am.suite(p, e * 3, r, True), "attendre")                 # plafond de passages essayés
        sans = am.prevoir(fiche(source="whisper", accord=0.9), R, entendus=chant(MOTS))
        self.assertEqual(am.suite(sans, [am.essai(fiche(), sans)], r, True), "attendre")      # défaut du morceau : inutile ailleurs

    def test_motif_lisible(self):
        p = am.prevoir(fiche(accord=0.6), R, entendus=chant(MOTS))
        q = am.prevoir(fiche(accord=0.66), R, entendus=chant(MOTS))
        m = am.motif_attente([am.essai(fiche(), p), am.essai(fiche(), q)])
        self.assertIn("2 passage(s) essayé(s)", m)
        self.assertIn("66 %", m)
        sans = am.prevoir(fiche(source="whisper", accord=0.9), R, entendus=chant(MOTS))
        self.assertIn("aucun texte de référence", am.motif_attente([am.essai(fiche(), sans)]))
        self.assertEqual(am.motif_attente([]), "")


class Refus(unittest.TestCase):
    """Étapes 5 et 6 dans le moteur : autre passage, sinon le morceau attend des paroles avec sa cause."""

    def etat(self, c):
        return {"candidats": [c], "prets": [], "morceaux": [{"code": c["code"], "artiste": "art", "titre": "T", "version": "art_t.mp3",
                "signature": None, "textes": [], "moteur": "m1",
                "passages": [{"debut": c["debut"], "fin": c["fin"], "code": c["code"],
                              "rapport": {"methode": "horaires_lignes", "source": "bibliotheque", "ecart": 0.0, "accord": 0.6,
                                          "controle": {"etat": "ok", "anomalies": []}, "entendus": []}}]}]}

    def refuser(self, c, etat, prevision, params=None, essais=None, deplace=True):
        cfg = {"controle_avant_montage": {"actif": True}}

        def ailleurs(c_, *a):
            c_.update(debut=60.0, fin=74.0)
            return True
        with mock.patch.object(run, "_autre_passage", side_effect=ailleurs if deplace else (lambda *a: False)) as autre:
            return run._refus_avant_montage(c, etat, params or {}, cfg, prevision, essais if essais is not None else [], MUET), autre

    def test_autre_passage(self):
        c = fiche(accord=0.6)
        etat = self.etat(c)
        ok, autre = self.refuser(c, etat, am.prevoir(c, R, entendus=chant(MOTS)))
        self.assertTrue(ok)
        self.assertEqual((c["debut"], autre.call_args[0][4]), (60.0, [(10.0, 24.0)]))          # le passage refusé n'est jamais repris
        r = etat["morceaux"][0]
        self.assertEqual(r["passages"][0]["rapport"]["refus"]["cause"], "synchronisation")
        self.assertNotIn("suspendre", r)
        self.assertNotIn("paroles_en_attente", etat)

    def test_aucun_autre_passage_le_morceau_attend(self):
        c = fiche(accord=0.6)
        etat = self.etat(c)
        ok, _ = self.refuser(c, etat, am.prevoir(c, R, entendus=chant(MOTS)), deplace=False)
        self.assertFalse(ok)
        r = etat["morceaux"][0]
        self.assertEqual(r["cause"], "synchronisation")
        self.assertIn("1 passage(s) essayé(s)", r["suspendre"])
        self.assertEqual(etat["paroles_en_attente"]["du_morceau"], False)

    def test_sans_texte_aucune_recherche_ailleurs(self):
        c = fiche(source="whisper+voix_separee", accord=0.95, caches=3)
        etat = self.etat(c)
        ok, autre = self.refuser(c, etat, am.prevoir(c, R, entendus=chant(MOTS)))
        self.assertFalse(ok)
        autre.assert_not_called()
        self.assertEqual((etat["morceaux"][0]["cause"], etat["paroles_en_attente"]["du_morceau"]), ("sans_texte", True))

    def test_morceau_deja_en_attente_un_seul_passage(self):
        c = fiche(accord=0.6)
        etat = dict(self.etat(c), paroles_en_attente={"cause": "synchronisation", "du_morceau": False, "motif": "x"})
        ok, autre = self.refuser(c, etat, am.prevoir(c, R, entendus=chant(MOTS)))
        self.assertFalse(ok)
        autre.assert_not_called()

    def test_reprise_ou_reussite_ne_suspend_pas(self):
        c = fiche(accord=0.6)
        etat = self.etat(c)
        self.refuser(c, etat, am.prevoir(c, R, entendus=chant(MOTS)), params={"refaire": "M0800"}, deplace=False)
        self.assertNotIn("suspendre", etat["morceaux"][0])                        # reprise d'une vidéo : le morceau n'est pas arrêté
        etat = self.etat(c)
        etat["prets"] = [{"source": "art_t.mp3", "texte": "paroles"}]             # un autre passage vient de réussir
        self.refuser(c, etat, am.prevoir(c, R, entendus=chant(MOTS)), deplace=False)
        self.assertNotIn("suspendre", etat["morceaux"][0])
        self.assertNotIn("paroles_en_attente", etat)


class Bibliotheque(unittest.TestCase):
    """Le refus est gardé avec le morceau : le chef d'agence ne recommande plus ce morceau, les autres continuent."""

    def releve(self, cause="synchronisation", refus=True):
        e = {"debut": 10.0, "fin": 24.0, "cause": cause, "motifs": ["synchronisation incertaine"], "accord": 0.6, "source": "bibliotheque"}
        rapport = {"methode": "horaires_lignes", "source": "bibliotheque", "ecart": 0.0, "accord": 0.6,
                   "controle": {"etat": "ok", "anomalies": []}, "entendus": [], **({"refus": e} if refus else {})}
        return {"code": "M0900", "artiste": "art", "titre": "T", "version": "art_t.mp3", "signature": None, "textes": [], "moteur": "m1",
                "passages": [{"debut": 10.0, "fin": 24.0, "code": "M0900", "rapport": rapport}],
                **({"suspendre": "contrôle avant montage, 1 passage(s) essayé(s) : texte à vérifier", "cause": cause} if refus else {})}

    def test_refus_garde_et_morceau_suspendu(self):
        b = {"morceaux": {}}
        morceaux.fusionner(b, self.releve())
        f = b["morceaux"]["art|t"]
        self.assertEqual(f["videos"], [])                                         # aucune vidéo n'a été montée
        self.assertEqual(f["passages"][0]["refus"]["cause"], "synchronisation")
        self.assertEqual(f["suspension"]["cause"], "synchronisation")
        self.assertTrue(morceaux.suspendu(f, "art_t.mp3", "m1"))

    def test_chef_ne_commande_plus_ce_morceau_seulement(self):
        b = {"morceaux": {}}
        morceaux.fusionner(b, self.releve("sans_texte"))
        jobs = [{"campagne": "k1", "artiste": "art", "titre": "T", "source": "art_t.mp3"},
                {"campagne": "k1", "artiste": "art", "titre": "Autre", "source": "art_autre.mp3"}]
        evals = {"k1": {}}
        restants = agence.retirer_suspendus(jobs, evals, b, "m1")
        self.assertEqual([j["titre"] for j in restants], ["Autre"])
        self.assertEqual(evals["k1"]["statut_production"], "EN_ATTENTE_PAROLES")
        self.assertIn("contrôle avant montage", evals["k1"]["motifs"][0])
        self.assertEqual(agence.suspendus_studio(b, "m1")[0]["cause"], "sans_texte")

    def test_reprise_des_qu_un_texte_arrive(self):
        b = {"morceaux": {}}
        morceaux.fusionner(b, self.releve("sans_texte"))
        f = b["morceaux"]["art|t"]
        f["suspension"]["le"] = "2027-01-01T10:00:00+00:00"
        self.assertTrue(morceaux.suspendu(f, "art_t.mp3", "m1"))
        morceaux.ajouter_texte(f, "proprietaire", lignes(MOTS))                   # paroles collées dans Studio
        self.assertFalse(morceaux.suspendu(f, "art_t.mp3", "m1"))

    def test_passage_reussi_leve_la_suspension_pas_un_refus(self):
        b = {"morceaux": {}}
        morceaux.fusionner(b, self.releve())
        autre = self.releve()
        autre.pop("suspendre")
        morceaux.fusionner(b, autre)                                              # encore un refus : toujours suspendu
        self.assertIn("suspension", b["morceaux"]["art|t"])
        morceaux.fusionner(b, self.releve(refus=False))                           # un passage conforme : le morceau repart
        self.assertNotIn("suspension", b["morceaux"]["art|t"])
        self.assertEqual(b["morceaux"]["art|t"]["videos"], ["M0900"])

    def test_suspension_sans_cause_inchangee(self):
        f = {"textes": []}
        morceaux.suspendre(f, "v", "paroles impossibles à caler", "m1")
        self.assertNotIn("cause", f["suspension"])


class Arret(Exception):
    """Le montage a atteint l'étape du rendu (tout ce qui suit coûte du calcul)."""


class Moteur(unittest.TestCase):
    """Chemin réel de `run.monter_un`, arrêté juste avant le rendu."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fichier = Path(self.tmp.name) / "paroles_verifiees.json"
        self.cle = pv.cle("art", "T", "art_t.mp3")
        self.entendus = chant(MOTS)

    def clip(self, **plus):
        c = {"id": "v1", "code": "M0900", "artiste": "art", "artiste_nom": "Art", "titre_son": "T", "source": "art_t.mp3",
             "source_fichier": str(Path(self.tmp.name) / "art_t.mp3"), "debut": 10.0, "fin": 25.0, "duree": 15.0, "texte": "paroles",
             "mode": "son", "source_passage": "auto", "type": "drop"}
        c.update(plus)
        return c

    def monter(self, c, cfg, ecoutes, params=None, autre=None, etat=None, connues=None):
        """`ecoutes` : une réponse de `paroles_passage` par passage essayé (mots, origine, accord annoncé)."""
        appels = []

        def faux_passage(audio, d, cfg_, f, debut, **k):
            mots, origine = ecoutes[len(appels)]
            appels.append({"debut": debut, "vise": k.get("accord_vise")})
            k["rapport"].update(methode="texte_entendu", source="bibliotheque", ecart=None, accord=1.0,
                                controle={"etat": "ok", "anomalies": []}, entendus=[dict(w) for w in self.entendus], voix=[])
            return paroles.filtrer_confiance([dict(w) for w in mots], origine, cfg_, MUET), "fr", origine
        etat = etat if etat is not None else {"candidats": [c], "prets": []}
        with mock.patch.object(pv, "FICHIER", self.fichier), \
                mock.patch.object(run, "TRAVAIL", Path(self.tmp.name)), \
                mock.patch.object(run.montage, "extraire_audio", side_effect=lambda s, d, *a: d), \
                mock.patch.object(run.paroles, "paroles_passage", side_effect=faux_passage), \
                mock.patch.object(run, "_paroles_connues", connues or mock.Mock(return_value=[])), \
                mock.patch.object(run, "_autre_passage", side_effect=autre or (lambda *a: False)), \
                mock.patch.object(validation, "studio", return_value={}), \
                mock.patch.object(run, "identite_du_compte", side_effect=Arret):
            try:
                run.monter_un(c, params or {}, cfg, etat, MUET)
            except Arret:
                return "rendu", appels, etat
            except RuntimeError as e:
                return str(e), appels, etat
        return "fini", appels, etat

    # ---- garantie : aucune correction manuelle écrasée
    def test_paroles_corrigees_a_la_main_prises_telles_quelles(self):
        corrige = [[round(0.4 * k, 2), m] for k, m in enumerate(AUTRES)]           # le propriétaire a tout réécrit
        base = pv.corriger(self.cle, 10.0, 25.0, corrige, base={})
        self.fichier.write_text(json.dumps(base), encoding="utf-8")
        avant = json.loads(self.fichier.read_text(encoding="utf-8"))
        for actif in (False, True):
            c = self.clip()
            fin, appels, _ = self.monter(c, {"controle_avant_montage": {"actif": actif}}, [(self.entendus, "bibliotheque")])
            self.assertEqual((fin, appels), ("rendu", []))                         # ni écoute ni autre source : son texte, tel quel
            self.assertEqual(c["paroles_source"], "paroles_verifiees")
            self.assertEqual([m for _, m in c["paroles_mots"]], AUTRES)
            self.assertNotIn("prevision_paroles", c)                               # jamais refusé par le contrôle avant montage
            self.assertEqual(json.loads(self.fichier.read_text(encoding="utf-8")), avant)      # bibliothèque intacte

    def test_zone_corrigee_gardee_dans_un_passage_plus_long(self):
        """Correction sur 10–16 s, nouveau passage 10–25 s : les mots du propriétaire restent, le moteur ne complète qu'autour."""
        du_proprietaire = [("ROUSSE" if m == "rouge" else "CITÉ" if m == "ville" else m) for m in MOTS[:15]]   # deux mots mal entendus
        corrige = [[round(0.4 * k, 2), m] for k, m in enumerate(du_proprietaire)]
        base = pv.corriger(self.cle, 10.0, 16.0, corrige, base={})
        self.fichier.write_text(json.dumps(base), encoding="utf-8")
        valides = [m for m in base[self.cle]["mots"] if m["statut"] == "valide"]
        for actif in (False, True):
            c = self.clip()
            fin, appels, _ = self.monter(c, {"controle_avant_montage": {"actif": actif}}, [(self.entendus, "bibliotheque")])
            self.assertEqual(fin, "rendu")
            affiches = [m for t, m in c["paroles_mots"] if t < 6.0]
            self.assertEqual(affiches, du_proprietaire)                            # sa correction s'affiche, pas l'écoute
            self.assertTrue(all(m in MOTS for t, m in c["paroles_mots"] if t >= 6.0))
            apres = json.loads(self.fichier.read_text(encoding="utf-8"))[self.cle]
            self.assertEqual([m for m in apres["mots"] if m["statut"] == "valide"], valides)   # aucun mot validé touché
            self.assertEqual(apres["zones_valides"], [[10.0, 16.0]])
            self.assertFalse(any(m["statut"] == "auto" and 10.0 <= m["t"] < 16.0 for m in apres["mots"]))

    def test_corrections_par_artiste_appliquees_avant_la_mesure(self):
        """Les corrections notées dans les réglages (générales et par artiste) restent appliquées : la mesure visée porte sur le
        texte corrigé, jamais sur le texte brut."""
        cfg = {"corrections": {"lune rouge": "lune rousse"}}
        mots = paroles.corriger([dict(w) for w in self.entendus], cfg["corrections"])
        self.assertEqual([w["mot"] for w in mots[:2]], ["lune", "rousse"])
        self.assertTrue(mots[1]["corrige"])
        self.assertEqual(paroles.niveau(mots[1], "whisper", {}), "elevee")

    # ---- contrôle avant montage
    def test_coupe_rien_ne_change(self):
        c = self.clip()
        fin, appels, etat = self.monter(c, {}, [(self.entendus[::2], "bibliotheque")])          # 50 % seulement
        self.assertEqual(fin, "rendu")                                             # comme avant : montée, puis jugée par la validation
        self.assertEqual(appels[0]["vise"], None)
        self.assertNotIn("prevision_paroles", c)
        self.assertNotIn("paroles_en_attente", etat)

    def test_conforme_montee(self):
        c = self.clip()
        fin, appels, etat = self.monter(c, {"controle_avant_montage": {"actif": True}}, [(self.entendus, "bibliotheque")])
        self.assertEqual(fin, "rendu")
        self.assertEqual(appels[0]["vise"], 0.70)                                  # seuil de la validation, transmis au calage
        self.assertTrue(c["prevision_paroles"]["ok"])

    def test_seuil_du_compte_de_destination(self):
        cfg = {"controle_avant_montage": {"actif": True}, "validation_auto": {"comptes": {"@strict": {"accord_min": 0.9}}}}
        _, appels, _ = self.monter(self.clip(), cfg, [(self.entendus, "bibliotheque")], params={"compte": "@strict"})
        self.assertEqual(appels[0]["vise"], 0.9)

    def test_sous_le_seuil_autre_passage_puis_montage(self):
        c = self.clip()

        def ailleurs(c_, etat, params, cfg, refuses, log):
            self.assertEqual(refuses, [(10.0, 25.0)])
            c_.update(debut=60.0, fin=75.0, duree=15.0)
            return True
        fin, appels, etat = self.monter(c, {"controle_avant_montage": {"actif": True}},
                                        [(self.entendus[::2], "bibliotheque"), (self.entendus, "bibliotheque")], autre=ailleurs)
        self.assertEqual(fin, "rendu")
        self.assertEqual([a["debut"] for a in appels], [10.0, 60.0])
        self.assertEqual((c["debut"], c["prevision_paroles"]["ok"]), (60.0, True))
        refus = [p["rapport"].get("refus") for p in etat["morceaux"][0]["passages"]]
        self.assertEqual((refus[0]["cause"], refus[1]), ("synchronisation", None))
        self.assertNotIn("suspendre", etat["morceaux"][0])

    def test_rien_ne_passe_aucun_montage(self):
        c = self.clip()
        fin, appels, etat = self.monter(c, {"controle_avant_montage": {"actif": True}}, [(self.entendus[::2], "bibliotheque")])
        self.assertIn("vidéo non montée", fin)
        self.assertIn("1 passage(s) essayé(s)", fin)
        self.assertEqual(etat["morceaux"][0]["cause"], "synchronisation")
        self.assertEqual(etat["paroles_en_attente"]["cause"], "synchronisation")

    def test_plafond_de_passages(self):
        c = self.clip()

        def ailleurs(c_, *a):
            c_.update(debut=c_["debut"] + 50.0, fin=c_["fin"] + 50.0)
            return True
        cfg = {"controle_avant_montage": {"actif": True, "passages_max": 2}}
        fin, appels, etat = self.monter(c, cfg, [(self.entendus[::2], "bibliotheque")] * 5, autre=ailleurs)
        self.assertIn("2 passage(s) essayé(s)", fin)
        self.assertEqual(len(appels), 2)

    def test_sans_texte_de_reference_aucun_montage(self):
        c = self.clip()
        appele = []
        fin, appels, etat = self.monter(c, {"controle_avant_montage": {"actif": True}}, [(self.entendus, "whisper+voix_separee")],
                                        autre=lambda *a: appele.append(1) or True)
        self.assertIn("aucun texte de référence", fin)
        self.assertEqual((len(appels), appele), (1, []))                           # pas d'autre passage : le défaut est celui du morceau
        self.assertTrue(etat["paroles_en_attente"]["du_morceau"])

    def test_texte_connu_mais_pas_pour_ce_passage(self):
        """Un texte existe (bibliothèque, fichier du propriétaire) mais ne couvre pas ce passage : on cherche AILLEURS dans le
        morceau au lieu de déclarer le morceau sans paroles."""
        c = self.clip()

        def ailleurs(c_, *a):
            c_.update(debut=60.0, fin=75.0, duree=15.0)
            return True
        essais = [(self.entendus, "whisper+voix_separee"), (self.entendus, "fichier_paroles")]
        connues = mock.Mock(return_value=[("fichier_paroles", lignes(AUTRES))])
        fin, appels, etat = self.monter(c, {"controle_avant_montage": {"actif": True}}, essais, autre=ailleurs, connues=connues)
        self.assertEqual((fin, len(appels), c["debut"]), ("rendu", 2, 60.0))
        self.assertEqual(etat["morceaux"][0]["passages"][0]["rapport"]["refus"]["cause"], "texte_hors_passage")
        self.assertNotIn("paroles_en_attente", etat)

    def test_essai_jamais_controle(self):
        fin, appels, _ = self.monter(self.clip(), {"controle_avant_montage": {"actif": True}},
                                     [(self.entendus[::2], "bibliotheque")], params={"essai": True})
        self.assertEqual((fin, appels[0]["vise"]), ("rendu", None))

    def test_variantes_suivantes_non_fabriquees(self):
        """Dans le même passage de montage, les variantes suivantes d'un morceau sans texte ne sont ni écoutées ni montées."""
        etat = {"id": "p1", "etape": "montage", "params": {}, "prets": [], "erreurs": 0, "journal": [],
                "candidats": [self.clip(code=f"M090{k}", id=f"v{k}") for k in range(3)],
                "paroles_en_attente": {"cause": "sans_texte", "du_morceau": True, "motif": "aucun texte de référence"}}
        with mock.patch.object(run, "charger_etat", return_value=etat), mock.patch.object(run, "sauver_etat"), \
                mock.patch.object(run, "reglages", return_value={"controle_avant_montage": {"actif": True}}), \
                mock.patch.object(run, "reserver_passages"), mock.patch.object(run, "Journal", return_value=MUET), \
                mock.patch.object(run, "monter_un") as monter:
            run.etape_montage()
        monter.assert_not_called()
        self.assertEqual((etat["erreurs"], etat["prets"]), (3, []))


class Simulation(unittest.TestCase):
    def test_rejoue_les_videos_deja_montees(self):
        e = [[w["debut"], w["fin"], w["mot"], 0.9] for w in chant(MOTS)]
        base = {"morceaux": {"art|t": {"passages": [{"version": "art_t.mp3", "debut": 10.0, "fin": 24.0, "code": "M0901", "entendus": e}]}}}
        cle = pv.cle("art", "T", "art_t.mp3")
        clips = [fiche(code="M0901", id="a", accord=0.6, paroles_cle=cle), fiche(code="M0902", id="b", accord=0.8, paroles_cle=cle),
                 fiche(code="M0903", id="c", source="whisper", accord=0.9, paroles_cle=cle, debut=60.0, fin=74.0),
                 fiche(code="M0904", id="d", source="paroles_verifiees", accord=None, paroles_cle=cle),
                 fiche(code="M0905", id="e", accord=0.2, essai=True, paroles_cle=cle)]
        avant = copy.deepcopy((clips, base))
        r = {x["code"]: x for x in am.simuler(clips, {"a": {"controle_auto": {"niveau": "rouge"}}}, base, {})}
        self.assertEqual(sorted(r), ["M0901", "M0902", "M0903", "M0904"])             # les essais ne sont jamais concernés
        self.assertEqual((r["M0901"]["monte"], r["M0901"]["cause"], r["M0901"]["niveau"], r["M0901"]["ecoute"]),
                         (False, "synchronisation", "rouge", "propre"))
        self.assertEqual((r["M0902"]["monte"], r["M0902"]["ecoute"]), (True, "partagee"))
        self.assertEqual((r["M0903"]["cause"], r["M0903"]["ecoute"]), ("sans_texte", "absente"))
        self.assertTrue(r["M0904"]["monte"])                                       # texte validé à la main : hors contrôle
        self.assertEqual((clips, base), avant)                                     # lecture seule


class ValidationInchangee(unittest.TestCase):
    def test_niveau_identique_apres_extraction(self):
        """`motifs_paroles` est l'ancien bloc « paroles » de `niveau`, déplacé : mêmes motifs, même ordre, mêmes preuves."""
        c = fiche(accord=0.55, caches=2, source="whisper", passage_doute=True,
                  controle_paroles={"etat": "avertissement", "mesures": {"accord": 0.55},
                                    "anomalies": [{"genre": "repetition", "gravite": "legere", "detail": "phrase répétée"}]})
        n = validation.niveau(c, {}, {}, None, None, R)
        attendus = ["passage du morceau incertain", "2 mot(s) trop incertain(s), cachés à l'écran",
                    "paroles transcrites à l'écoute, sans texte de référence",
                    "synchronisation incertaine (55 % des mots au bon moment, 70 % exigés)"]
        self.assertEqual(n["motifs"][-4:], attendus)
        self.assertEqual(n["avertissements"][-2:], ["2 mot(s) à confiance moyenne sur 34, 55 % des mots au bon moment", "phrase répétée"])
        self.assertEqual(n["preuves"]["accord"], 0.55)
        ok = validation.niveau(copy.deepcopy(c), {"paroles_ok": True}, {}, None, None, R)      # relue par le propriétaire
        self.assertFalse(any(m in ok["motifs"] for m in attendus))


if __name__ == "__main__":
    unittest.main()
