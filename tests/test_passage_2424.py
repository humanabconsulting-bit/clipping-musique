import importlib.util
import unittest
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location("passage_2424", Path(__file__).parents[1] / "outils/2424/passage.py")
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)


def sig(cle, code, ev="blocage_signale"):
    return {"evenement": ev, "details": {"cle": cle, "code": code}}


class Passage2424(unittest.TestCase):
    def test_un_blocage_annonce_une_seule_fois(self):
        nouveaux, _ = p.trier_blocages({}, {"a": "X"}, set())
        self.assertEqual(nouveaux, {"a": "X"})
        connus = p.deja_signales([sig("a", "X")])
        self.assertEqual(p.trier_blocages(connus, {"a": "X"}, set()), ({}, []))
        self.assertEqual(p.trier_blocages(connus, {"a": "Y"}, set())[0], {"a": "Y"})      # cause différente
        self.assertEqual(p.trier_blocages(connus, {}, set()), ({}, []))                    # pas revérifié : pas « résolu »
        self.assertEqual(p.trier_blocages(connus, {}, {"a"}), ({}, ["a"]))
        self.assertEqual(p.deja_signales([sig("a", "X"), sig("a", None, "blocage_resolu")]), {})

    def test_campagnes_a_lire(self):
        c = {"n": {}, "ok": {"brief_complet": True}, "fin": {"statut": "TERMINEE"}, "x": {"statut": "DECOUVERTE"}}
        self.assertEqual(p.a_lire(c, {"ok", "fin", "x"}), ["n", "x"])

    def test_journal_de_publication(self):
        r = p.lire_publication("z Planning : 2 nouvelle(s)\nz ✔ M0144 programmée sur @x\nz Suivi a_soumettre : M0078, M0082\n")
        self.assertEqual((r["planifiees"], r["programmees"], r["a_soumettre"]), (2, ["M0144"], "M0078, M0082"))

    def test_jamais_de_soumission(self):
        source = Path(p.__file__).read_text(encoding="utf-8")
        for interdit in ("soumettre-auto", "soumettre-video", "session-renouvelee"):
            self.assertNotIn(interdit, source)

    def test_passage_calme_puis_passage_bloque(self):
        """Déroulé complet simulé : aucune commande réelle."""
        journal = {"entrees": []}

        def lancer(echec):
            x = p.Passage(Path("/tmp"))
            appels = []
            with mock.patch.multiple(x, recaler=lambda: None, pousser=lambda *a: None,
                                     json=lambda f: journal if "journal" in f else {"campagnes": {}},
                                     node=lambda s, *a, **k: [{"evenement": "participations", "details": {}}],
                                     workflow=lambda n, *a, **k: (appels.append(n) or not (echec and n == "agence.yml"), "")), \
                    mock.patch.object(p.subprocess, "run", return_value=mock.Mock(stdout="", returncode=0)), \
                    mock.patch.object(p.Path, "write_text"):
                x.lancer()
            return x, appels
        x, appels = lancer(False)
        self.assertEqual((x.lignes, x.nouveaute, appels), ([], False, ["agence.yml", "publier.yml"]))
        x, _ = lancer(True)
        self.assertTrue(x.nouveaute)
        x, _ = lancer(True)                      # même panne au passage suivant : silence
        self.assertEqual((x.lignes, x.nouveaute), ([], False))
        x, _ = lancer(False)
        self.assertEqual(x.lignes, ["Résolu : agence.yml"])


if __name__ == "__main__":
    unittest.main()
