import unittest
from musique import stockage as S


class Tests(unittest.TestCase):
    def test_taille(self):
        self.assertEqual(S.taille_lisible(0), "0 o")
        self.assertEqual(S.taille_lisible(1536), "1.5 Ko")
        self.assertTrue(S.taille_lisible(5*1024**3).endswith("Go"))

    def test_conservation(self):
        self.assertEqual(S.conservation("publiee"), "protégée")
        self.assertEqual(S.conservation("refusee"), "archivage après 7 jours")
        self.assertEqual(S.conservation("reference"), "permanente")

    def test_doublons_par_empreinte_confirme(self):
        a = [{"nom": "x.mp4", "taille": 10, "digest": "sha256:aa"},
             {"nom": "y.mp4", "taille": 99, "digest": "sha256:aa"}]
        d = S.doublons_candidats(a)
        self.assertEqual(len(d), 1)
        self.assertEqual(d[0]["certitude"], "confirmé")
        self.assertEqual(d[0]["recuperable"], 99)

    def test_doublons_taille_seule_jamais_certain(self):
        # même nom+taille mais sans empreinte -> JAMAIS déclaré identique
        a = [{"nom": "x.mp4", "taille": 10}, {"nom": "x.mp4", "taille": 10}]
        d = S.doublons_candidats(a)
        self.assertEqual(d[0]["certitude"], "à confirmer par empreinte")

    def test_doublons_tailles_differentes_pas_doublon(self):
        a = [{"nom": "x.mp4", "taille": 10}, {"nom": "x.mp4", "taille": 11}]
        self.assertEqual(S.doublons_candidats(a), [])

    def test_croissance(self):
        clips = [{"cree_le": "2026-12-01"}, {"cree_le": "2026-12-31"}, {"cree_le": "2026-12-16"}]
        r = S.croissance_mensuelle(clips)
        self.assertGreater(r["videos_par_mois"], 0)
        self.assertEqual(r["fenetre_jours"], 30)


    # ---- P6 : gestion évolutive (simulation) ----
    def test_classer_protege_publie_et_soumis(self):
        self.assertEqual(S.classer({"code": "M1"}, {"statut": "publie"}), "publiee")
        self.assertEqual(S.classer({"code": "M2"}, {"soumise_le": "2026-12-29"}), "soumise")
        self.assertEqual(S.classer({"code": "M3", "reference": True}, {}), "reference")
        self.assertEqual(S.classer({"code": "M4"}, {"statut": "approuve"}), "validee")
        self.assertEqual(S.classer({"code": "M5"}, {}), "a_examiner")

    def test_plan_menage_ne_touche_pas_les_proteges(self):
        clips = [
            {"code": "A", "id": "A", "taille_mo": 40},   # publiee -> garder
            {"code": "B", "id": "B", "taille_mo": 40},   # refusee -> archiver
            {"code": "C", "id": "C", "taille_mo": 40, "essai": True},  # test -> nettoyer
        ]
        dec = {"A": {"statut": "publie"}, "B": {"statut": "refuse"}, "C": {}}
        p = S.plan_menage(clips, dec)
        actions = {l["code"]: l["action"] for l in p["lignes"]}
        self.assertEqual(actions["A"], "garder")
        self.assertEqual(actions["B"], "archiver")
        self.assertEqual(actions["C"], "nettoyer_apres_verification")
        # récupérable = archivables + nettoyables, jamais les protégées
        self.assertEqual(p["recuperable_octets"], int(40e6) * 2)

    def test_registre_historique_garde_tout(self):
        clips = [{"code": "M1", "id": "M1", "artiste": "lecrime", "titre": "x", "sha256": "aa"}]
        h = S.registre_historique(clips, {"M1": {"statut": "publie"}})
        self.assertEqual(h[0]["code"], "M1")
        self.assertEqual(h[0]["empreinte"], "aa")
        self.assertIsNone(h[0]["archive"])  # champ prêt pour l'archivage externe

    def test_integrite_detecte_manquant_et_corrompu(self):
        manifest = [{"code": "A", "empreinte": "aa"}, {"code": "B", "empreinte": "bb"}]
        r = S.integrite(manifest, {"A": "aa"})            # B manquant
        self.assertEqual(r["manquants"], ["B"])
        self.assertFalse(r["fiable"])
        r2 = S.integrite(manifest, {"A": "aa", "B": "zz"})  # B corrompu
        self.assertEqual(r2["corrompus"], ["B"])
        r3 = S.integrite(manifest, {"A": "aa", "B": "bb"})  # ok
        self.assertTrue(r3["fiable"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
