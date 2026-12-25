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
        self.assertEqual(b.a_visiter(camp, ev, reg, {}, "2026-12-25T18:00:00"), ["a"])
        # réserve pleine → plus de connexion
        reg["medias"] = {str(i): {"campagnes": ["a"], "type": "bibliotheque_2424", "classe_bibliotheque": "a_habiller"}
                         for i in range(b.SEUIL)}
        self.assertEqual(b.a_visiter(camp, ev, reg, {}, "2026-12-25T18:00:00"), [])
        # pas de bibliothèque constatée aujourd'hui → pas de nouvelle connexion avant demain
        reg["medias"] = {}
        etat = {"campagnes": {"a": {"absente_le": "2026-12-25T09:00:00"}}}
        self.assertEqual(b.a_visiter(camp, ev, reg, etat, "2026-12-25T18:00:00"), [])
        self.assertEqual(b.a_visiter(camp, ev, reg, etat, "2026-12-26T06:00:00"), ["a"])


if __name__ == "__main__":
    unittest.main()
