"""25/12 : contrôle qualité avant la salle, paliers de qualité lifestyle, file GitHub sans annulation."""
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from musique import agence, controle_montage, controles, visuels

T = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)


class AvantSalle(unittest.TestCase):
    def test_conforme(self):
        self.assertTrue(controles.avant_salle({"duree": 38, "format": "1080x1920"})["ok"])

    def test_trop_court_et_doublons(self):
        r = controles.avant_salle({"duree": 22, "format": "1080x1920", "meme_debut": "M0101",
                                   "quasi_doublon": "M0103", "ressemblance": 1.0})
        self.assertFalse(r["ok"])
        self.assertEqual(len(r["motifs"]), 3)

    def test_base_sans_extrait(self):
        c = {"duree": 35, "mode": "base", "plans": [{"origine": "base"}, {"origine": "base"}]}
        self.assertIn("aucun extrait ajouté (vidéo de base seule)", controles.avant_salle(c)["motifs"])
        c["plans"].append({"origine": "banque"})
        self.assertTrue(controles.avant_salle(c)["ok"])

    def test_duree_libre(self):
        self.assertTrue(controles.avant_salle({"duree": 16, "duree_libre": True})["ok"])

    def test_ecartee_non_comptee_et_non_programmee(self):
        self.assertEqual(agence.etat_clip({"id": "M1", "ecartee": True}, {}), "refusee")


class Paliers(unittest.TestCase):
    def test_paliers(self):
        r = visuels.QUALITE_DEFAUT
        self.assertEqual(visuels.palier({"largeur": 2160, "hauteur": 3840}, r), "hd")
        self.assertEqual(visuels.palier({"largeur": 720, "hauteur": 1280}, r), "normal")
        self.assertEqual(visuels.palier({"largeur": 576, "hauteur": 1024, "nettete": 60}, r), "reduit")
        self.assertEqual(visuels.palier({"largeur": 576, "hauteur": 1024, "nettete": 3}, r), "refuse")
        self.assertEqual(visuels.palier({"nom": "a", "largeur": 360, "hauteur": 640}, r), "refuse")
        self.assertEqual(visuels.palier({"nom": "a", "largeur": 360, "hauteur": 640}, dict(r, manuels=["a"])), "manuel")

    def test_seuil_configurable(self):
        plans = [{"nom": "a", "largeur": 576, "hauteur": 1024, "nettete": 50},
                 {"nom": "b", "largeur": 1080, "hauteur": 1920}]
        bons = visuels.filtrer_qualite(plans, 720, lambda *a: None, {"hd_px": 720, "min_px": 720})
        self.assertEqual([p["nom"] for p in bons], ["b"])
        bons = visuels.filtrer_qualite(plans, 720, lambda *a: None, visuels.QUALITE_DEFAUT)
        self.assertEqual(len(bons), 2)

    def test_ancien_seuil_strict(self):
        plans = [{"nom": "a", "largeur": 576, "hauteur": 1024}, {"nom": "b", "largeur": 1080, "hauteur": 1920}]
        self.assertEqual(len(visuels.filtrer_qualite(plans, 720, lambda *a: None)), 1)


class Interrompus(unittest.TestCase):
    def test_annule_relance(self):
        actifs = {"c1": {"lance_le": "2026-12-25T10:00:00+00:00", "nb": 3, "run_id": 5, "artiste": "a", "titre": "t"},
                  "c2": {"lance_le": "2026-12-25T10:00:00+00:00", "nb": 3, "run_id": 6, "artiste": "a", "titre": "u"}}
        st = {5: ("completed", "cancelled"), 6: ("in_progress", "")}
        out = agence.interrompus(actifs, lambda r: st[r], [])
        self.assertEqual(out, ["c1:cancelled"])
        self.assertEqual(list(actifs), ["c2"])

    def test_succes_incomplet(self):
        actifs = {"c1": {"lance_le": "2026-12-25T10:00:00+00:00", "nb": 3, "run_id": 5, "artiste": "a", "titre": "t"}}
        clips = [{"code": f"M{i}", "artiste": "a", "titre_son": "t", "traite_le": "2026-12-25T11:00:00+00:00"}
                 for i in range(3)]
        clips[2]["ecartee"] = True
        out = agence.interrompus(actifs, lambda r: ("completed", "success"), clips)
        self.assertEqual(out, ["c1:success (incomplet)"])

    def test_succes_complet_garde(self):
        actifs = {"c1": {"lance_le": "2026-12-25T10:00:00+00:00", "nb": 1, "run_id": 5, "artiste": "a", "titre": "t"}}
        clips = [{"code": "M1", "artiste": "a", "titre_son": "t", "traite_le": "2026-12-25T11:00:00+00:00"}]
        self.assertEqual(agence.interrompus(actifs, lambda r: ("completed", "success"), clips), [])
        self.assertIn("c1", actifs)

    def test_github_injoignable(self):
        actifs = {"c1": {"lance_le": "x", "nb": 1, "run_id": 5}}
        def boom(r):
            raise OSError
        self.assertEqual(agence.interrompus(actifs, boom, []), [])


class Reservation(unittest.TestCase):
    def test_deux_montages_jamais_le_meme_numero(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            distant = d / "distant.git"
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(distant)], check=True)
            src = d / "src"
            subprocess.run(["git", "clone", "-q", str(distant), str(src)], check=True, capture_output=True)
            (src / "data").mkdir()
            (src / "data/clips.json").write_text(json.dumps([{"code": "M0100"}]))
            for a in (["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i"],
                      ["push", "-q", "origin", "HEAD:main"]):
                subprocess.run(["git", "-C", str(src), *a], check=True, capture_output=True)
            codes = []
            for n in ("A", "B"):
                dep = d / n
                subprocess.run(["git", "clone", "-q", str(distant), str(dep)], check=True, capture_output=True)
                for k, v in (("user.name", "t"), ("user.email", "t@t")):
                    subprocess.run(["git", "-C", str(dep), "config", k, v], check=True)
                etat = d / f"etat{n}.json"
                etat.write_text(json.dumps({"candidats": [{"id": "M0101", "code": "M0101"},
                                                          {"id": "M0102", "code": "M0102"}]}))
                codes += controle_montage.reserver({"DONNEES": str(dep), "ETAT_MONTAGE": str(etat),
                                                    "GITHUB_RUN_ID": n}, T)
            self.assertEqual(codes, ["M0101", "M0102", "M0103", "M0104"])
            self.assertEqual([c["code"] for c in json.loads((d / "etatB.json").read_text())["candidats"]],
                             ["M0103", "M0104"])


if __name__ == "__main__":
    unittest.main()


class Tracklist(unittest.TestCase):
    def test_reessaie_puis_garde_la_liste(self):
        appels = []
        def src(a, p):
            appels.append(1)
            if len(appels) < 3:
                raise OSError("injoignable")
            return ["A", "B"]
        mem = {}
        t = agence.TracklistFiable(src, mem, T, pause=lambda s: None)
        t.cid = "c"
        self.assertEqual(t("x", "y"), ["A", "B"])
        self.assertEqual(len(appels), 3)
        t2 = agence.TracklistFiable(lambda a, p: (_ for _ in ()).throw(OSError("panne")), mem, T, pause=lambda s: None)
        t2.cid = "c"
        self.assertEqual(t2("x", "y"), ["A", "B"])        # dernière liste connue
        self.assertFalse(t2.attendre("c"))

    def test_pas_de_demande_avant_trois_passages(self):
        mem = {}
        def panne(a, p):
            raise OSError("panne")
        from datetime import timedelta
        for k in range(3):
            t = agence.TracklistFiable(panne, mem, T + timedelta(hours=3 * k), pause=lambda s: None)
            t.cid = "c"
            with self.assertRaises(LookupError):
                t("x", "y")
            t("x", "y") if False else None
            self.assertEqual(t.attendre("c"), k < 2)
        self.assertEqual(mem["c"]["echecs"], 3)


class Horaire(unittest.TestCase):
    def test_prochain_creneau_libre_sans_meme_son(self):
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("Europe/Paris")
        ch = {"nom": "@a", "heures": ["15:30", "18:30", "21:00"]}
        dec = {"X": {"chaine_prevue": "@a", "horaire_propose": "2026-12-25T17:30:00+00:00", "son": "a/t"}}
        c = {"artiste": "a", "titre_son": "t"}
        h = agence.proposer_horaire(c, ch, dec, T, tz)          # 13 h Paris : même son le 25 → le 26 à 15 h 30
        self.assertEqual(h, "2026-12-26T14:30:00+00:00")
        h = agence.proposer_horaire({"artiste": "b", "titre_son": "u"}, ch, dec, T, tz)
        self.assertEqual(h, "2026-12-25T14:30:00+00:00")       # autre son : 15 h 30 le jour même (≥ 2 h après)


class Budget(unittest.TestCase):
    def test_zero_soudain_a_confirmer_puis_confirme(self):
        mem = {"c": [{"lu": "2026-12-25T12:51:00Z", "restant": 348.93, "pct": 0.3}]}
        c = {"budget_total": 350, "budget_restant": 0, "pourcentage_utilise": 100, "statut_site": "en_cours",
             "derniere_verification": "2026-12-25T14:27:20Z"}
        r = agence.budget_confirme(c, "c", mem, T)
        self.assertIsNone(r["budget_restant"])
        self.assertIn("à confirmer", r["budget_a_confirmer"])
        c2 = dict(c, derniere_verification="2026-12-25T17:30:00Z")   # 2e lecture : toujours 0 → confirmé
        self.assertEqual(agence.budget_confirme(c2, "c", mem, T)["budget_restant"], 0)

    def test_baisse_normale(self):
        c = {"budget_total": 350, "budget_restant": 0, "statut_site": "en_cours", "derniere_verification": "x"}
        self.assertEqual(agence.budget_confirme(c, "c", {}, T)["budget_restant"], 0)


class Regles2512(unittest.TestCase):
    def test_une_ressource_suffit_liens_et_chemin(self):
        from musique import production
        camp = {"id": "j", "titre": "JKSN", "brief": "libre", "ressources": [
            {"nom": "Clip Düsseldorf", "url": "https://youtu.be/a"}, {"nom": "Booska P", "url": "https://we.tl/b"}]}
        inv = {"titre": "JKSN", "demande": 3, "manque": ["audio", "images"], "video_avec_son": True}
        r = production.etat_ressources(camp, "j", {"medias": {}})
        d = production.demande_ressources(camp, "jksn", [inv], ressources=r)
        self.assertIn("UNE SEULE de ces vidéos", d["texte"])
        self.assertIn("[Clip Düsseldorf](https://youtu.be/a)", d["texte"])
        self.assertIn("/Users/macbookair/ClippingMusique/a-importer/jksn/jksn/", d["texte"])
        # le clip arrive : il est « disponible », le reste devient facultatif
        med = {"medias": {"M1": {"campagnes": ["j"], "urls": ["https://youtu.be/a"], "qualite": {"ok": True}}}}
        r = production.etat_ressources(camp, "j", med)
        d = production.demande_ressources(camp, "jksn", [dict(inv, manque=[])], ressources=r)
        self.assertIn("🟢 Déjà disponible", d["texte"])
        self.assertIn("🟡 Facultatif", d["texte"])
        self.assertFalse(d["bloquant"])

    def test_compte_buffer_refuse_hors_capacite(self):
        from unittest.mock import patch
        cfg = {"chaines": [{"nom": "@a", "actif": True}, {"nom": "@b", "actif": True}]}
        with patch("musique.commun.lire", return_value={"@b": {"ok": False, "erreur": "401"}}):
            out = agence.comptes_utilisables(cfg)
        self.assertEqual([c["actif"] for c in out["chaines"]], [True, False])

    def test_buffer_a_annuler(self):
        clips = [{"id": "M1", "code": "M1"}, {"id": "M2", "code": "M2"}]
        dec = {"M1": {"campagne": "fin", "buffer": {"x": {"post": "p", "prevu": "2026-12-26T14:30:00+00:00", "chaine": "@a"}}},
               "M2": {"campagne": "ok", "buffer": {"x": {"post": "p", "prevu": "2026-12-26T14:30:00+00:00"}}}}
        camps = {"fin": {"titre": "Leto", "statut": "TERMINEE"}, "ok": {"statut": "REJOINTE", "statut_site": "en_cours"}}
        out = agence.buffer_a_annuler(clips, dec, camps, T)
        self.assertEqual(len(out), 1)
        self.assertIn("M1", out[0])
