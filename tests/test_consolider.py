import unittest

from outils import consolider_branches as cb


class Consolider(unittest.TestCase):
    def test_journal_union_sans_doublon(self):
        a = {"version": 1, "entrees": [{"t": "1", "e": "x"}]}
        b = {"entrees": [{"t": "1", "e": "x"}, {"t": "2", "e": "y"}]}
        self.assertEqual([e["t"] for e in cb.journal(a, [b, b])["entrees"]], ["1", "2"])

    def test_decisions_main_fait_foi(self):
        conflits = []
        r = cb.union_dict({"M1": {"statut": "approuve", "lien": "x"}}, [{"M1": {"statut": "approuve"}, "M2": {}}],
                          conflits, "decisions")
        self.assertEqual(r["M1"], {"statut": "approuve", "lien": "x"})
        self.assertIn("M2", r)
        self.assertEqual(conflits, [])            # rien de différent : rien à signaler
        conflits = []
        r = cb.union_dict({"M1": {"statut": "approuve"}},
                          [{"M1": {"statut": "rejete", "notifie_le": "t"}}], conflits, "decisions")
        self.assertEqual(r["M1"], {"statut": "approuve", "notifie_le": "t"})   # ajouté, jamais écrasé
        self.assertEqual(len(conflits), 1)

    def test_soumissions_d_une_branche(self):
        self.assertIn("data/soumissions_2424.json", cb.FICHIERS)
        it = [{"code": "M1", "lien": "a"}, {"code": "M2", "lien": "b"}]
        main = {"commandes_vues": ["x"], "demande": {"id": "j", "statut": "EN_ATTENTE", "items": it, "resultats": []}}
        br = {"commandes_vues": ["y"], "demande": {"id": "j", "statut": "SOUMISE_PARTIEL", "items": it,
                                                 "resultats": [{"lien": "a", "ok": True}]}}
        r = cb.soumissions(main, [br, {"demande": {"id": "j", "resultats": [{"lien": "a", "ok": False}, {"lien": "b", "ok": True}]}}])
        self.assertEqual(r["commandes_vues"], ["x", "y"])
        self.assertEqual(r["demande"]["statut"], "SOUMISE")
        self.assertEqual(cb.soumissions(main, [dict(br, demande=dict(br["demande"], id="hier"))])["demande"], main["demande"])
        self.assertEqual(cb.soumissions(None, [None]), {})
        p = cb.publications({"publications": {"a": {"statut": "A_VERIFIER"}, "b": {"statut": "SOUMISE"}}},
                            [{"publications": {"a": {"statut": "SOUMISE"}, "b": {"statut": "A_VERIFIER"}}}])["publications"]
        self.assertEqual([p["a"]["statut"], p["b"]["statut"]], ["SOUMISE", "SOUMISE"])

    def test_agence_demandes_notifiees_reportees(self):
        r = cb.agence({"demandes_en_attente": [{"campagne": "c", "empreinte": "e"}]},
                      [{"demandes_notifiees": {"c": "e"}}])
        self.assertEqual(r["demandes_notifiees"], {"c": "e"})
        self.assertEqual(r["demandes_en_attente"], [])

    def test_campagne_champs_site_recents_agence_conserve(self):
        base = {"campagnes": {"c": {"id": "c", "titre": "JKSN", "statut": "DECOUVERTE", "statut_site": "offre",
                                    "budget_restant": 100, "derniere_verification": "2026-12-24T10",
                                    "autorisation_participation": {"mode": "auto"}, "historique": [{"t": "1"}]}}}
        br = {"campagnes": {"c": {"id": "c", "titre": "En attente de décision", "statut": "REJOINTE",
                                  "statut_site": "inconnu", "budget_restant": 80,
                                  "derniere_verification": "2026-12-24T12", "historique": [{"t": "2"}]}}}
        conflits = []
        r = cb.campagnes(base, [br], conflits)["campagnes"]["c"]
        self.assertEqual(r["titre"], "JKSN")
        self.assertEqual(r["statut_site"], "offre")
        self.assertEqual(r["budget_restant"], 80)
        self.assertEqual(r["statut"], "REJOINTE")
        self.assertEqual(r["autorisation_participation"], {"mode": "auto"})
        self.assertEqual([e["t"] for e in r["historique"]], ["1", "2"])

    def test_lecture_ancienne_ne_remplace_pas(self):
        base = {"campagnes": [{"id": "c", "budget_restant": 50, "derniere_verification": "2026-12-24T20"}]}
        br = {"campagnes": [{"id": "c", "budget_restant": 90, "derniere_verification": "2026-12-24T08"}]}
        self.assertEqual(cb.campagnes(base, [br], [])["campagnes"][0]["budget_restant"], 50)


if __name__ == "__main__":
    unittest.main()
