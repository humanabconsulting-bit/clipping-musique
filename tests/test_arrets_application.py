"""02/01 : arrêts demandés dans l'application (compte, campagne, programme), remplacement et publication incertaine. Données fictives,
aucun réseau, aucun envoi : ce que le moteur applique VRAIMENT, et la preuve qu'il écrit."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from musique import agence, chef, exploitation, publier, suspensions
from outils import consolider_branches as cb
from tests.test_chantier1 import A, B, T, camp, cfg, clip, monde, passage
from tests.test_production31 import BON1, BON4, MAINTENANT, config, cycle


def cmd(action, cible, le="2031-02-01T06:00:00+00:00", **k):
    return {"id": f"studio-{action}-{cible}-{le}", "action": action, "cible": cible, "le": le, "source": "studio", **k}


def avec(c, *commandes):
    return agence.avec_arrets(c, agence.regl(c, list(commandes)))


class Production(unittest.TestCase):
    def test_compte_en_pause_depuis_l_application(self):
        """Avant : le compte n'était plus envoyé, mais les montages continuaient de lui être commandés."""
        c = avec(cfg(), cmd("pause_compte", A))
        r, _ = passage([], c=c)
        self.assertNotIn(A, {j["compte"] for j in r["jobs"]})
        self.assertIn(B, {j["compte"] for j in r["jobs"]})
        self.assertIn(A, {j["compte"] for j in passage([], c=avec(cfg(), cmd("pause_compte", A), cmd("reprise_compte", A)))[0]["jobs"]})

    def test_campagne_en_pause_depuis_l_application(self):
        r, _ = passage([], c=avec(cfg(), cmd("pause_campagne", "c")))
        self.assertEqual(r["jobs"], [])
        self.assertIn("campagne suspendue", str(r))

    def test_le_cycle_complet_et_sa_preuve(self):
        etat = {}
        r = cycle(config(actif=True), etat=etat, ecrire=True, commandes=[cmd("pause_compte", BON4), cmd("pause_compte", BON1)])
        self.assertEqual(r["montages"], [])
        self.assertEqual((etat["arrets"]["comptes"], etat["arrets"]["par"]), (sorted([BON4, BON1]), "production"))
        self.assertEqual(datetime.fromisoformat(etat["arrets"]["le"]), MAINTENANT)
        etat = {}
        cycle(config(actif=True), etat=etat, commandes=[cmd("pause", "")])          # simulation : aucune preuve écrite
        self.assertNotIn("arrets", etat)

    def test_le_chef_d_agence_recoit_les_pauses(self):
        """Le chef (V2) et l'inventaire ne lisent que `cfg` : c'est là que la pause demandée dans l'application se perdait."""
        class Vu(Exception):
            pass
        with patch.object(chef, "passage", side_effect=Vu) as f, self.assertRaises(Vu):
            cycle(config(actif=True, chef_v2=True), assets={"clips": ["x.mp4"]}, commandes=[cmd("pause_compte", BON4), cmd("pause_campagne", "a")])
        a = f.call_args[0][0]["agence"]
        self.assertEqual((a["comptes_en_pause"], a["campagnes_en_pause"]), ([BON4], ["a"]))

    def test_les_reglages_ne_sont_jamais_modifies(self):
        c = cfg(comptes_en_pause=[B])
        a = avec(c, cmd("pause_compte", A), cmd("reprise_compte", B))
        self.assertEqual(a["agence"]["comptes_en_pause"], sorted([A, B]))           # une pause des RÉGLAGES ne se lève pas par commande
        self.assertEqual(c["agence"]["comptes_en_pause"], [B])


class Planning(unittest.TestCase):
    def planifier(self, *commandes):
        clips = [clip(1, A), clip(2, B)]
        c, camps, dec, t, reg = monde(clips, c=avec(cfg(), *commandes))
        with patch.object(exploitation, "vue", lambda *a: {"camps": camps, "tableau": t, "registre": reg, "scores": {}}), \
                patch.object(agence, "charger_commandes", lambda: list(commandes)), patch("builtins.print"):
            publier.planifier(c, clips, dec, T)
        return {k: bool(d.get("prevu_le")) for k, d in dec.items()}

    def test_planning(self):
        self.assertEqual(self.planifier(), {"M0001": True, "M0002": True})
        self.assertEqual(self.planifier(cmd("pause_compte", A)), {"M0001": False, "M0002": True})
        self.assertEqual(self.planifier(cmd("pause_campagne", "c")), {"M0001": False, "M0002": False})


class PassageDePublication(unittest.TestCase):
    """`publier.main` sur un vrai dossier de données : commandes et arrêts tels que l'application les écrit."""
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name) / "data"
        self.d.mkdir()
        self.now = datetime.now(timezone.utc)
        self.quand = (self.now + timedelta(hours=3)).isoformat(timespec="seconds")
        self.ecrire("campagnes", {"campagnes": {"c": camp(date_fin=(self.now + timedelta(days=20)).date().isoformat())}})
        self.ecrire("clips", [clip(1, A), clip(2, A, 60), clip(3, B)])
        self.ecrire("decisions", {
            "M0001": {"statut": "approuve", "campagne": "c", "chaine": A, "chaine_prevue": A, "prevu_le": self.quand},
            "M0002": {"statut": "approuve", "campagne": "c", "chaine_prevue": A},
            "M0003": {"statut": "approuve", "campagne": "c", "chaine": B, "chaine_prevue": B, "prevu_le": self.quand}})
        self.envois = []

    def ecrire(self, nom, x):
        (self.d / f"{nom}.json").write_text(json.dumps(x), encoding="utf-8")

    def lire(self, nom):
        return json.loads((self.d / f"{nom}.json").read_text(encoding="utf-8"))

    def passer(self, *commandes, **composants):
        self.ecrire("commandes_studio", {"commandes": list(commandes)})
        self.ecrire("suspensions", {"composants": {k: {"suspendu": v} for k, v in composants.items()}})
        D, c = self.d, {**cfg(), "publication_auto": False}
        with patch("musique.commun.DATA", D), patch.object(publier, "DATA", D), patch.object(publier, "CLIPS", D / "clips.json"), \
                patch.object(publier, "DECISIONS", D / "decisions.json"), patch.object(publier, "reglages", lambda: c), \
                patch.object(publier, "verifier_comptes", lambda *a: None), patch.object(publier, "planifier", lambda *a: 0), \
                patch.object(publier, "annuler_fins_de_campagne", lambda *a, **k: []), \
                patch.object(publier.buffer, "programmer", side_effect=AssertionError("envoi interdit")), \
                patch.object(publier.buffer, "supprimer", side_effect=AssertionError("retrait interdit")), patch("builtins.print"):
            publier.main()
        return self.lire("decisions"), self.lire("agence")

    def test_preuve_des_arrets(self):
        _, e = self.passer(cmd("pause_compte", A), cmd("pause_campagne", "c"))
        self.assertEqual({k: e["arrets"][k] for k in ("pause", "comptes", "campagnes", "composants", "par")},
                         {"pause": False, "comptes": [A], "campagnes": ["c"], "composants": [], "par": "publication"})
        self.assertGreaterEqual(datetime.fromisoformat(e["arrets"]["le"]), self.now - timedelta(seconds=2))
        _, e = self.passer(ensemble=True)
        self.assertEqual(e["arrets"]["composants"], sorted(suspensions.COMPOSANTS))
        _, e = self.passer(cmd("pause_compte", A), cmd("reprise_compte", A, "2031-02-01T07:00:00+00:00"))
        self.assertEqual((e["arrets"]["comptes"], e["arrets"]["composants"]), ([], []))

    def test_remplacement(self):
        d, e = self.passer(cmd("remplacer", "M0001", remplacant="M0002"))
        self.assertEqual((d["M0001"]["statut"], d["M0001"]["remplacee_par"]), ("remplace", "M0002"))
        self.assertEqual((d["M0002"]["remplace"], d["M0002"]["horaire_propose"], d["M0002"]["chaine_prevue"]), ("M0001", self.quand, A))
        self.assertIn("remplacer", str(e["commandes_appliquees"]))

    def test_remplacement_impossible_note_quand_meme_son_identifiant(self):
        """L'identifiant seul ne prouve donc rien : l'application relit la décision elle-même."""
        d, e = self.passer(cmd("remplacer", "M0001", remplacant="M0003"))             # M0003 a déjà son créneau
        self.assertEqual(d["M0001"]["statut"], "approuve")
        self.assertIn("remplacer", str(e["commandes_appliquees"]))

    def test_le_remplacant_garde_le_creneau_au_planning(self):
        clips = [clip(2, A, 60)]
        q = (T + timedelta(hours=7, minutes=30)).isoformat()                          # 15 h 30 à Paris
        c, camps, dec, t, reg = monde(clips, {"M0002": {"remplace": "M0001", "horaire_propose": q}})
        pl = chef.planning(c, t, clips, dec, camps, reg, T, 72, False, {})
        self.assertEqual([x["quand"] for x in pl["lignes"] if x["code"] == "M0002"], [datetime.fromisoformat(q)])

    def test_publication_incertaine_mise_de_cote(self):
        """« Elle n'y est pas, ne la renvoie pas » : la vidéo est retenue AVANT que le doute soit levé."""
        dec = self.lire("decisions")
        dec["M0001"]["envoi_a_verifier"] = {"le": "2031-01-31T10:00:00+00:00", "chaine": A, "prevu": self.quand}
        self.ecrire("decisions", dec)
        d, _ = self.passer(cmd("annuler_publication", "M0001"), cmd("buffer_absente", "M0001"))
        self.assertTrue(d["M0001"]["opposition"])
        self.assertNotIn("prevu_le", d["M0001"])
        self.assertEqual(d["M0001"]["statut"], "rejete")


class Fusion(unittest.TestCase):
    def test_la_preuve_la_plus_recente_est_gardee(self):
        x, y = {"arrets": {"le": "2031-02-01T10:00:00+00:00", "comptes": []}}, {"arrets": {"le": "2031-02-01T11:00:00+00:00", "comptes": [A]}}
        self.assertEqual(cb.agence(x, [y])["arrets"]["comptes"], [A])
        self.assertEqual(cb.agence(y, [x])["arrets"]["comptes"], [A])
        self.assertNotIn("arrets", cb.agence({"version": 1}, [{}]))


if __name__ == "__main__":
    unittest.main()
