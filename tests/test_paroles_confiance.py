"""Tests de l'étape 4 (confiance des paroles). Lancer : python3 -m unittest tests/test_paroles_confiance.py
Mots fictifs uniquement."""
import unittest

from musique import paroles

CFG = {"masquer_mots_douteux": True}


def m(mot, proba=1.0, t=0.0, **k):
    return dict({"debut": t, "fin": t + 0.3, "mot": mot, "proba": proba, "phrase": False}, **k)


class Niveaux(unittest.TestCase):
    def test_whisper(self):
        mots = [m("sûr", 0.9), m("moyen", 0.5, 1), m("faible", 0.2, 2), m("bruit", 0.05, 3), m("...", 0.9, 4)]
        res = paroles.filtrer_confiance(mots, "whisper", CFG, log=lambda *a: None)
        self.assertEqual([w["confiance"] for w in res], ["elevee", "moyenne", "faible", "incomprehensible",
                                                         "incomprehensible"])
        self.assertEqual([w["mot"] for w in paroles.affiches(res)], ["sûr", "moyen"])

    def test_jamais_de_mot_incertain_affiche(self):
        res = paroles.filtrer_confiance([m("x", 0.3), m("y", 0.1)], "whisper", CFG, log=lambda *a: None)
        self.assertEqual(paroles.affiches(res), [])
        b = paroles.bilan(res)
        self.assertTrue(b["a_verifier"])
        self.assertEqual(len(b["mots_douteux"]), 2)            # gardés comme propositions, non affichés
        self.assertFalse(any(x[3] for x in b["mots_douteux"]))

    def test_moyens_caches_si_demande(self):
        cfg = dict(CFG, paroles_afficher_moyennes=False)
        res = paroles.filtrer_confiance([m("a", 0.5)], "whisper", cfg, log=lambda *a: None)
        self.assertEqual(paroles.affiches(res), [])

    def test_sources_sures_et_corrections(self):
        res = paroles.filtrer_confiance([m("a", 0.1)], "fichier_paroles", CFG, log=lambda *a: None)
        self.assertEqual(res[0]["confiance"], "elevee")
        res = paroles.filtrer_confiance([m("a", 0.1, corrige=True)], "whisper", CFG, log=lambda *a: None)
        self.assertTrue(res[0]["affiche"])

    def test_paroles_en_ligne(self):
        res = paroles.filtrer_confiance([m("a", entendu=True), m("b", entendu=False)], "paroles_en_ligne", CFG,
                                        log=lambda *a: None)
        self.assertEqual([w["confiance"] for w in res], ["elevee", "moyenne"])

    def test_aligner_marque_les_mots_entendus(self):
        lignes = [{"debut": None, "texte": "un deux trois quatre"}]
        reconnus = [m("un", t=0.0), m("trois", t=1.0), m("quatre", t=1.5)]
        al = paroles.aligner(lignes, reconnus, 5.0)
        self.assertEqual([(w["mot"], w["entendu"]) for w in al],
                         [("un", True), ("deux", False), ("trois", True), ("quatre", True)])

    def test_bilan_score(self):
        res = paroles.filtrer_confiance([m("a"), m("b"), m("c", 0.5), m("d", 0.5)], "whisper", CFG,
                                        log=lambda *a: None)
        b = paroles.bilan(res)
        self.assertEqual(b["score"], 75)
        self.assertTrue(b["a_verifier"])                       # 50 % de mots moyens affichés > 15 %
        self.assertEqual(b["niveaux"]["moyenne"], 2)


if __name__ == "__main__":
    unittest.main()
