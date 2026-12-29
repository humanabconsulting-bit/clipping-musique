import unittest, tempfile, hashlib
from pathlib import Path
from musique import audit_typo, controles, controle_typo, neon


def clip(code, **kw): return dict(code=code, id=code.lower(), artiste="x", **kw)


class Tests(unittest.TestCase):
    def fiches(self, clips, decisions, pub=None, master=None):
        return {f["code"]: f for f in audit_typo.auditer(clips, decisions, pub or {}, master)}

    def test_publiee_jamais_touchee(self):
        f = self.fiches([clip("M1")], {"m1": {"statut": "publie", "publie_le": "2026-12-20"}})
        self.assertEqual(f["M1"]["categorie"], "EXCLUE_DEJA_PUBLIEE")
        self.assertEqual(f["M1"]["intervention"], "AUCUNE")

    def test_soumise_jamais_touchee(self):
        f = self.fiches([clip("M2")], {"m2": {"statut": "approuve", "soumission_2424": "SOUMISE"}})
        self.assertEqual(f["M2"]["categorie"], "EXCLUE_DEJA_SOUMISE")

    def test_reference_protegee(self):
        f = self.fiches([clip("M3", essai=True)], {"m3": {"statut": "en_attente"}})
        self.assertEqual(f["M3"]["categorie"], "REFERENCE_PROTEGEE")

    def test_m0146_jamais_touchee(self):
        f = self.fiches([clip("M0146")], {"m0146": {"statut": "planifie", "prevu_le": "2026-12-29T20:00:00+00:00"}})
        self.assertEqual(f["M0146"]["intervention"], "AUCUNE")

    def test_remplacee_hors_perimetre(self):
        f = self.fiches([clip("M4", remplacee_par="M5")], {"m4": {"statut": "approuve"}})
        self.assertEqual(f["M4"]["categorie"], "HORS_PERIMETRE")

    def test_active_sans_preuve_a_verifier(self):
        f = self.fiches([clip("M6")], {"m6": {"statut": "approuve", "chaine": "@clipgamebybon4"}})
        self.assertEqual(f["M6"]["categorie"], "TYPO_A_VERIFIER")
        self.assertEqual(f["M6"]["intervention"], "VERIFIER")

    def test_active_conforme_avec_preuve(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        master = Path(t.name) / "M7.mp4"; master.write_bytes(b"master-A6")
        preuve = controle_typo.preuve_depuis_reglage(
            dict(neon.VARIANTES["A6"], reference="A6"), master, 800,
            test_reference=True, rendu_verifie=True)
        f = self.fiches([clip("M7")], {"m7": {"statut": "approuve", "chaine": "@clipsgamebybon1",
                                              "preuve_typo": preuve}},
                        master=lambda code: str(master))
        self.assertEqual(f["M7"]["categorie"], "TYPO_CONFORME")
        self.assertEqual(f["M7"]["intervention"], "CONSERVER")

    def test_porte_publiable_bloque_a_refaire(self):
        pb = controles.publiable(clip("M8"), {"accord": True}, {}, typo_diag="A_REFAIRE")
        self.assertTrue(any("typographie" in x for x in pb))

    def test_porte_publiable_laisse_passer_sans_diag(self):
        pb = controles.publiable(clip("M9"), {"accord": True}, {})
        self.assertEqual(pb, [])

    def test_controler_rendu_bon_style_non_certifie(self):
        # Bon style orange sur @clipsgamebybon1, mais rendu non vérifié -> jamais conforme sur params seuls.
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        m = Path(t.name) / "v.mp4"; m.write_bytes(b"x")
        reglage = {"reference": "A6", "coeur": "#FF4D00", "halos": 2, "animation": [107, 100, 80],
                   "centre": True, "lettre_bord": 1.6}
        _, diag = controle_typo.controler_rendu("clipsgamebybon1", reglage, m, 800,
                                                test_reference=True, rendu_verifie=False)
        self.assertEqual(diag, "A_VERIFIER")

    def test_controler_rendu_mauvais_style_sur_compte(self):
        # Style rose rendu sur un compte @clipsgamebybon1 (réf A6) -> non conforme.
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        m = Path(t.name) / "v.mp4"; m.write_bytes(b"x")
        reglage = {"reference": "A6", "police": "Monsieur La Doulaise", "couleur": "#FFB6D5",
                   "halo": "#DA76A2", "mots": 1, "centre": True, "lettre_bord": 1.6}
        _, diag = controle_typo.controler_rendu("clipsgamebybon1", reglage, m, 600,
                                                test_reference=True, rendu_verifie=True)
        self.assertEqual(diag, "A_REFAIRE")

    def test_m0050_reference_protegee(self):
        f = self.fiches([clip("M0050")], {"m0050": {"statut": "approuve", "chaine": "@clipgamebybon4"}})
        self.assertEqual(f["M0050"]["categorie"], "REFERENCE_PROTEGEE")

    def test_resume_invariants_zero(self):
        r = audit_typo.resume(audit_typo.auditer([clip("M1")], {"m1": {"statut": "publie"}}, {}))
        self.assertEqual(r["publiees_modifiees"], 0)
        self.assertEqual(r["soumises_modifiees"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
