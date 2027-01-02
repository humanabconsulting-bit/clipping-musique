"""25/12 : contrôle qualité avant la salle, paliers de qualité lifestyle, file GitHub sans annulation."""
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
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
        camps = {"fin": {"titre": "Leto", "statut": "TERMINEE", "derniere_verification": T.isoformat()}, "ok": {"statut": "REJOINTE", "statut_site": "en_cours"}}
        out = agence.buffer_fin_campagne(clips, dec, camps, T)
        self.assertEqual([(x["code"], x["certain"]) for x in out], [("M1", True)])
        self.assertEqual(agence.buffer_a_annuler(clips, dec, camps, T), [])     # certain → pas de question
        camps["fin"] = {"titre": "Leto", "statut": "IGNOREE", "derniere_verification": T.isoformat()}
        self.assertEqual(len(agence.buffer_a_annuler(clips, dec, camps, T)), 1)  # doute → signalé

    def test_annulation_auto_jamais_post_parti(self):
        from musique import publier
        clips = [{"id": "M1", "code": "M1"}]
        dec = {"M1": {"campagne": "fin", "buffer": {
            "b1": {"post": "p1", "prevu": "2026-12-26T14:30:00+00:00"},
            "b2": {"post": "p2", "prevu": (T + __import__("datetime").timedelta(minutes=5)).isoformat()}}}}
        camps = {"fin": {"titre": "Leto", "statut_site": "terminee", "derniere_verification": T.isoformat()}}
        sup = []
        cfg = {"annulation_auto_campagnes_finies": True, "chaines": []}
        faits = publier.annuler_fins_de_campagne(cfg, clips, dec, camps, T, supprimer=sup.append)
        self.assertEqual(sup, ["p1"])          # le post imminent n'est pas touché
        self.assertEqual(faits, [])             # donc la vidéo n'est pas déclarée annulée
        self.assertIn("b2", dec["M1"]["buffer"])
        self.assertEqual(publier.annuler_fins_de_campagne({"chaines": []}, clips, dec, camps, T, supprimer=sup.append), [])

    def test_budget_epuise_deux_lectures(self):
        from datetime import timedelta
        from musique import publier
        clips = [{"id": "M1", "code": "M1"}, {"id": "M2", "code": "M2"}]
        dec = {"M1": {"campagne": "c", "chaine": "@a", "buffer": {"b": {"post": "p1", "prevu": "2026-12-26T14:30:00+00:00"}}},
               "M2": {"campagne": "autre", "statut": "approuve"}}
        l1 = (T - timedelta(hours=3)).isoformat()
        camps = {"c": {"titre": "Leto", "statut": "REJOINTE", "statut_site": "en_cours", "budget_restant": 0,
                       "derniere_verification": l1}, "autre": {"statut": "REJOINTE", "budget_restant": 300,
                       "derniere_verification": T.isoformat()}}
        etat = {}
        cfg = {"annulation_auto_campagnes_finies": True, "chaines": []}
        sup = []
        agence.noter_lectures(etat, camps)
        # une seule lecture à 0 → doute, rien annulé
        self.assertEqual(publier.annuler_fins_de_campagne(cfg, clips, dec, camps, T, supprimer=sup.append,
                                                          lectures=etat["lectures_budget"]), [])
        self.assertEqual(sup, [])
        # la même lecture relue (pas de nouveau passage) ne compte pas deux fois
        agence.noter_lectures(etat, camps)
        self.assertEqual(len(etat["lectures_budget"]["c"]), 1)
        # 2e lecture réussie à 0 → confirmé, annulé avec motif
        camps["c"]["derniere_verification"] = T.isoformat()
        agence.noter_lectures(etat, camps)
        faits = publier.annuler_fins_de_campagne(cfg, clips, dec, camps, T, supprimer=sup.append,
                                                 lectures=etat["lectures_budget"])
        self.assertEqual((faits, sup), (["M1"], ["p1"]))
        self.assertIn("2 lectures", dec["M1"]["annule_motif"])
        texte = agence.alertes(clips, dec, camps, {"lectures_budget": etat["lectures_budget"]}, T)
        self.assertIn("M1 annulée", texte)
        self.assertIn("motif : budget épuisé", texte)
        self.assertIn("M2 proposée", texte)                     # créneau libéré → autre vidéo validée
        self.assertNotIn("M1 annulée", agence.alertes(clips, dec, camps, {}, T))  # signalé une seule fois

    def test_jamais_sur_erreur_de_lecture(self):
        from datetime import timedelta
        from musique import publier
        clips = [{"id": "M1", "code": "M1"}]
        dec = {"M1": {"campagne": "c", "buffer": {"b": {"post": "p1", "prevu": "2026-12-26T14:30:00+00:00"}}}}
        cfg = {"annulation_auto_campagnes_finies": True, "chaines": []}
        for camp in ({"statut_site": "terminee"},                                                     # jamais lue
                     {"statut_site": "terminee", "derniere_verification": "illisible"},
                     {"statut_site": "terminee", "derniere_verification": (T - timedelta(hours=20)).isoformat()}):
            sup = []
            self.assertEqual(publier.annuler_fins_de_campagne(cfg, clips, dec, {"c": camp}, T, supprimer=sup.append), [])
            self.assertEqual(sup, [])
            self.assertIn("lecture", agence.buffer_fin_campagne(clips, dec, {"c": camp}, T)[0]["motif"])
        # vidéo déjà publiée : jamais touchée
        dec["M1"]["publie_le"] = T.isoformat()
        self.assertEqual(agence.buffer_fin_campagne(clips, dec, {"c": {"statut_site": "terminee",
                                                                      "derniere_verification": T.isoformat()}}, T), [])

    def test_studio_refaire_et_approuver(self):
        clips = [{"id": "a", "code": "M0108"}, {"id": "b", "code": "M0109"}, {"id": "c", "code": "M0110"}]
        dec = {"c": {"buffer": {"x": {"post": "p"}}}}
        cmds = [{"id": "s1", "action": "refaire", "cible": "M0108", "le": "t", "raison": "paroles trop petites"},
                {"id": "s2", "action": "approuver", "cible": "M0109", "le": "t"},
                {"id": "s3", "action": "refuser", "cible": "M0110", "le": "t", "raison": "non"}]
        deja = set()
        self.assertEqual(agence.appliquer_sans_buffer(cmds, clips, dec, deja), 2)
        self.assertEqual(dec["a"]["statut"], "rejete")
        self.assertEqual(agence.a_refaire(clips, dec), [{"code": "M0108", "consignes": "paroles trop petites"}])
        self.assertEqual(dec["b"]["statut"], "approuve")
        self.assertNotIn("s3", deja)           # vidéo programmée dans Buffer : laissée à la publication
        self.assertEqual(agence.appliquer_sans_buffer(cmds, clips, dec, deja), 0)   # jamais deux fois

    def test_album_titres_prioritaires(self):
        from musique import production
        camp = {"titre": "G - LDDB", "brief": "Mettez en avant le single Ratata et Visionnaire.", "ressources": []}
        titres = ["EVERYDAY", "VISIONNAIRE", "RATATA", "OG", "BOBO", "22"]
        ordre = production.prioriser_titres(camp, titres, {"BOBO": 5000})
        self.assertEqual(ordre[:3], ["RATATA", "VISIONNAIRE", "BOBO"])
        invs = [{"titre": t, "demande": 1, "manque": ["audio"]} for t in titres]
        d = production.demande_ressources(camp, "g", invs, ressources=[], dossier_drive="Clipping Musique/Campagnes/G/LDDB/")
        self.assertLessEqual(len(d["audio"]), production.TITRES_PRIORITAIRES)
        self.assertIn("RATATA", d["audio"])
        self.assertIn("Google Drive", d["texte"])
        invs[0]["manque"] = []                  # un titre déjà exploitable : 3 demandés au plus
        d = production.demande_ressources(camp, "g", invs, ressources=[])
        self.assertLessEqual(len(d["audio"]), 3)

    def test_resume_court(self):
        txt = agence.resume_demandes([
            {"campagne": "a", "titre": "DAY-DATE", "audio": ["DAY-DATE"], "images": [], "dossier": "X/", "bloquant": True,
             "liens": [("Deezer", "https://deezer.com/t")]},
            {"campagne": "b", "titre": "Gandhi", "audio": [], "images": [], "dossier": "Y/", "bloquant": False}])
        self.assertIn("DAY-DATE", txt)
        self.assertNotIn("Gandhi", txt)
        self.assertLess(len(txt.splitlines()), 5)


class Statistiques(unittest.TestCase):
    def test_ages_et_preferences(self):
        from musique import performances as pf
        clips, dec, rel = [], {}, []
        for i in range(8):
            code = f"M{i}"
            h = "21:00" if i % 2 else "15:30"
            heure_utc = "20:00" if i % 2 else "14:30"
            clips.append({"id": code, "code": code, "artiste": "a", "titre_son": "T", "duree": 41 if i % 2 else 32,
                          "tags": "nuit,ville" if i % 2 else "soleil,plage", "mode": "son"})
            pub = f"2026-12-0{1 + i % 5}T{heure_utc}:00+00:00"
            dec[code] = {"chaine": "@b4", "publie_le": pub, "lien_tiktok": f"L{i}"}
            vues = 9000 if i % 2 else 1000
            t0 = __import__("datetime").datetime.fromisoformat(pub)
            for hh, f in ((24, .5), (48, .8), (168, 1)):
                rel.append({"lien": f"L{i}", "le": (t0 + timedelta(hours=hh)).isoformat(), "vues": int(vues * f)})
        res = pf.calculer(clips, dec, {"releves": rel}, {}, {})
        v = res["videos"]["M1"]
        self.assertEqual(v["ages"]["24h"]["vues"], 4500)
        self.assertEqual(v["ages"]["7j"]["vues"], 9000)
        self.assertEqual(res["preferences"]["horaires_observes"]["@b4"][0], "21:00")
        self.assertNotIn("heures", res["preferences"])        # 31/12 : les statistiques ne changent jamais les horaires
        self.assertEqual(res["preferences"]["ambiances"][0], "nuit,ville")
        self.assertEqual(res["preferences"]["duree"], "40-45")
        # la production en tient compte, sans sortir de 30–45 s
        agence.PREFS.clear(); agence.PREFS.update(res["preferences"])
        try:
            self.assertEqual(agence.duree_cible(), "39-45")
            self.assertEqual(agence.ambiance(0), "nuit,ville")
            self.assertNotEqual(agence.ambiance(1), "nuit,ville")
        finally:
            agence.PREFS.clear()

    def test_sans_donnees_rien_ne_change(self):
        from musique import performances as pf
        self.assertEqual(pf.calculer([], {}, {"releves": []}, {}, {})["preferences"], {})
        self.assertEqual(agence.duree_cible(), "30-45")


class Identite(unittest.TestCase):
    def test_profil_du_compte_et_essai(self):
        from musique import controles, run, kinetique
        cfg = {"identites": {"@clipgamebybon4": {"profil": "calligraphie_rose", "actif": True},
                             "@clipsgamebybon1": {"profil": "orange_kinetic", "actif": False}}}
        # 02/01 (décision du propriétaire) : identité pas activée → montage REFUSÉ, plus de rose par défaut
        self.assertIn("sans identité visuelle active", run.identite_du_compte(cfg, "@clipsgamebybon1")["bloque"])
        self.assertNotEqual(run.identite_du_compte(cfg, "@clipsgamebybon1")["profil"], "calligraphie_rose")
        self.assertEqual(run.identite_du_compte(cfg, "")["profil"], "calligraphie_rose")                  # aucun compte demandé
        self.assertEqual(run.identite_du_compte(cfg, "@clipgamebybon4")["profil"], "calligraphie_rose")
        self.assertEqual(run.identite_du_compte(cfg, "@clipsgamebybon1", "orange_kinetic")["profil"], "orange_kinetic")
        cfg["identites"]["@clipsgamebybon1"]["actif"] = True
        self.assertEqual(run.identite_du_compte(cfg, "@clipsgamebybon1")["profil"], "orange_kinetic")
        self.assertTrue(controles.publiable({"essai": True}, {"accord": True}, {}))
        self.assertEqual(agence.etat_clip({"id": "x", "essai": True}, {}), "essai")
        mots = [{"debut": i * 0.5, "fin": i * 0.5 + 0.4, "mot": m} for i, m in
                enumerate("Je viens de très loin Le daron m'a montré les valeurs".split())]
        ev = kinetique.evenements(mots, 10)
        self.assertTrue(any("KinFort" in e for e in ev) and any("KinNormal" in e for e in ev))
        self.assertFalse(any(f in kinetique.choisir_forts(mots) for f in (0, 2)))   # jamais « je », « de »
