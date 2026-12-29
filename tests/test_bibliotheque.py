import unittest

from musique import bibliotheque as b


class Bibliotheque(unittest.TestCase):
    def test_classement(self):
        hd = {"video": {"largeur": 1080, "hauteur": 1920}, "audio": {"codec": "aac"}, "duree": 29}
        self.assertEqual(b.classer(hd, "Ambiance"), "a_habiller")
        self.assertEqual(b.classer(hd, "Speed up"), "matiere")
        self.assertEqual(b.classer(hd, "Slowed"), "matiere")
        self.assertEqual(b.classer({**hd, "audio": None}, "Ambiance"), "inutilisable")
        self.assertEqual(b.classer({**hd, "video": {"largeur": 360, "hauteur": 640}}, "Ambiance"), "inutilisable")

    def test_campagnes_a_visiter(self):
        camp = {"a": {"statut": "REJOINTE", "budget_restant": 700}, "b": {"statut": "REJOINTE", "budget_restant": 50},
                "c": {"statut": "TERMINEE", "budget_restant": 700}, "d": {"statut": "REJOINTE", "budget_restant": 900}}
        ev = {k: {"decision": "PRODUIRE"} for k in camp}
        ev["d"]["statut_production"] = "EN_ATTENTE_BUDGET"
        reg = {"medias": {}}
        self.assertEqual(b.a_visiter(camp, ev, reg, {}, "2026-12-25T18:00:00"), ["a", "b"])   # 29/12 : budget > 0 €
        camp["b"]["budget_restant"] = 700
        # réserve pleine → plus de connexion
        reg["medias"] = {str(i): {"campagnes": ["a", "b"], "type": "bibliotheque_2424", "classe_bibliotheque": "a_habiller"}
                         for i in range(b.SEUIL)}
        self.assertEqual(b.a_visiter(camp, ev, reg, {}, "2026-12-25T18:00:00"), [])
        # pas de bibliothèque constatée aujourd'hui → pas de nouvelle connexion avant demain
        reg["medias"] = {}
        etat = {"campagnes": {"a": {"absente_le": "2026-12-25T09:00:00"}, "b": {"absente_le": "2026-12-25T09:00:00"}}}
        self.assertEqual(b.a_visiter(camp, ev, reg, etat, "2026-12-25T18:00:00"), [])
        self.assertEqual(b.a_visiter(camp, ev, reg, etat, "2026-12-26T06:00:00"), ["a", "b"])

    def test_fichier_pousse_dans_a_deposer(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = d / "ambiance_1.mp4"
            src.write_bytes(b"x")
            fiche = {"id": "MD1", "a_deposer": {"release": "banque-x", "nom": "x_ambiance_1.mp4"}}
            hd = {"video": {"largeur": 1080, "hauteur": 1920}, "audio": {"codec": "aac"}, "duree": 29}
            with mock.patch.object(b, "sonde", return_value=hd), \
                    mock.patch("musique.acquisition.acquerir", return_value=[{"statut": "QUALITE_VERIFIEE", "fiche": fiche}]), \
                    mock.patch("musique.deposer.release_existe", return_value=False):
                st = b.importer({"campagne": "c", "telecharges": [{"onglet": "Ambiance", "nom": src.name, "fichier": str(src)}]},
                                {"c": {"titre": "T"}}, {"medias": {}}, a_deposer=d / "a-deposer")
            self.assertEqual(st["a_habiller"], 1)
            self.assertTrue((d / "a-deposer" / "entrees" / "x_ambiance_1.mp4").exists())
            self.assertEqual(fiche["a_deposer"]["release"], "entrees")
            self.assertEqual(fiche["classe_bibliotheque"], "a_habiller")

    def test_base_bibliotheque_seulement_a_habiller(self):
        from musique import agence
        qc = {"ok": True, "audio": {"codec": "aac"}, "video": {"largeur": 1080}}
        def fiche(nom, classe, duree=40):
            return {"campagnes": ["c"], "artiste": "x", "type": "bibliotheque_2424", "qualite": qc, "titre": "T",
                    "classe_bibliotheque": classe, "statut": "QUALITE_VERIFIEE", "autorisation": b.AUTORISATION,
                    "duree": duree, "emplacements": [f"release:entrees/{nom}"]}
        reg = {"medias": {"1": fiche("x_speedup_1.mp4", "matiere")}}
        self.assertEqual(agence.video_de_campagne(reg, "c", "x", types={"bibliotheque_2424"}), "")
        reg["medias"]["2"] = fiche("x_ambiance_2.mp4", "a_habiller")
        self.assertEqual(agence.video_de_campagne(reg, "c", "x", types={"bibliotheque_2424"}), "x_ambiance_2.mp4")
        reg["medias"] = {"3": fiche("x_ambiance_3.mp4", "a_habiller", duree=29)}   # rallongée au montage
        self.assertEqual(agence.video_de_campagne(reg, "c", "x", types={"bibliotheque_2424"}), "x_ambiance_3.mp4")
        reg["medias"]["5"] = fiche("x_ambiance_5.mp4", "a_habiller", duree=29)
        self.assertEqual(agence.video_de_campagne(reg, "c", "x", types={"bibliotheque_2424"},
                                                  deja={"x_ambiance_3.mp4": 2}), "x_ambiance_5.mp4")   # la moins utilisée
        reg["medias"] = {"4": fiche("x_ambiance_4.mp4", "a_habiller", duree=15)}   # trop court : son complet demandé
        self.assertEqual(agence.video_de_campagne(reg, "c", "x", types={"bibliotheque_2424"}), "")


if __name__ == "__main__":
    unittest.main()
