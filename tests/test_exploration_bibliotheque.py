"""Exploration progressive d'une bibliothèque de clips : faux inventaire, aucun réseau, aucun téléchargement."""
import unittest
from datetime import datetime, timedelta, timezone

import numpy as np

from musique import exploration_bibliotheque as x

T0 = datetime(2030, 1, 1, 8, 0, tzinfo=timezone.utc)
CID = "campagne-fictive"
ACTIF = {"exploration_bibliotheque": {"actif": True, "analyses_par_passage": 6, "telechargements_par_passage": 2,
                                      "heures_entre_passages": 12, "octets_max_par_campagne": 100_000_000,
                                      "octets_estimes_par_video": 30_000_000}}


def faux_inventaire(onglets=(("Ambiance", 40), ("Simples", 12), ("Paroles", 8))):
    out = []
    for onglet, n in onglets:
        for i in range(n):
            for version in ("avec", "sans"):
                out.append({"onglet": onglet, "nom": f"{onglet.lower()}_{i:03d}.mp4", "version": version, "position": i,
                            "apercu_sha256": f"{onglet}-{i}-{version}"})
    return out


def memoire_pleine():
    m = {}
    x.memoriser(m, CID, x.regrouper(faux_inventaire()), T0.isoformat())
    return m


class Reglage(unittest.TestCase):
    def test_coupe_par_defaut(self):
        for cfg in (None, {}, {"exploration_bibliotheque": {}}, {"exploration_bibliotheque": {"actif": "true"}},
                    {"exploration_bibliotheque": []}, {"exploration_bibliotheque": {"actif": 1}}):
            self.assertFalse(x.reglage(cfg)["actif"])
            p = x.planifier(cfg, memoire_pleine(), CID, T0)
            self.assertEqual((p["a_analyser"], p["a_telecharger"]), ([], []))
            self.assertIn("coupée", p["motif"])

    def test_valeurs_invalides_ramenees_au_defaut(self):
        r = x.reglage({"exploration_bibliotheque": {"actif": True, "telechargements_par_passage": -3,
                                                    "octets_max_par_campagne": "beaucoup", "heures_entre_passages": True}})
        self.assertEqual(r["telechargements_par_passage"], x.DEFAUT["telechargements_par_passage"])
        self.assertEqual(r["octets_max_par_campagne"], x.DEFAUT["octets_max_par_campagne"])
        self.assertEqual(r["heures_entre_passages"], x.DEFAUT["heures_entre_passages"])


class Versions(unittest.TestCase):
    def test_avec_et_sans_regroupees(self):
        g = x.regrouper(faux_inventaire((("Ambiance", 3),)))
        self.assertEqual(len(g), 3)
        self.assertEqual(set(g[0]["versions"]), {"avec", "sans"})

    def test_doublons_de_nom_et_d_apercu(self):
        inv = [{"onglet": "A", "nom": "clip_001.mp4", "version": "sans", "apercu_sha256": "h1"},
               {"onglet": "A", "nom": "clip_001 (1).mp4", "version": "sans", "apercu_sha256": "h1"},
               {"onglet": "A", "nom": "clip_001_sub.mp4", "version": "avec", "apercu_sha256": "h1bis"},
               {"onglet": "B", "nom": "autre_nom.mp4", "version": "sans", "apercu_sha256": "h1"},     # même image ailleurs
               {"onglet": "B", "nom": "clip_002.mp4", "version": "sans", "apercu_sha256": "h2"}]
        g = x.regrouper(inv)
        self.assertEqual([y["cle"] for y in g], ["a/clip_001", "b/clip_002"])
        self.assertEqual(set(g[0]["versions"]), {"avec", "sans"})
        self.assertEqual(g[0]["doublons"], ["a/clip_001 (1).mp4", "b/autre_nom"])

    def test_nom_de_base(self):
        for nom in ("Clip_012.mp4", "clip_012 (2).mp4", "clip_012_sub.MP4", "clip_012-sans.mov", "clip_012 copy.mp4"):
            self.assertEqual(x.nom_de_base(nom), "clip_012", nom)
        self.assertNotEqual(x.nom_de_base("clip_012.mp4"), x.nom_de_base("clip_013.mp4"))

    def test_choix_selon_l_usage(self):
        self.assertEqual(x.version_pour("montage")["version"], "sans")
        self.assertEqual(x.version_pour("publication_directe", "autorisee"), {"version": "avec", "publiable": True,
                                                                             "motif": "brief : publication directe autorisée"})
        for etat in ("inconnue", "interdite", ""):
            c = x.version_pour("publication_directe", etat)
            self.assertEqual((c["version"], c["publiable"], c["repli"]), ("sans", False, "montage"), etat)
        ref = x.version_pour("reference_paroles", "interdite")
        self.assertEqual((ref["version"], ref["publiable"]), ("avec", False))
        self.assertEqual(x.usage_du_compte("bibliotheque_native"), "publication_directe")
        self.assertEqual(x.usage_du_compte("montage_personnalise"), "montage")
        self.assertEqual(x.usage_du_compte(""), "montage")


class Empreinte(unittest.TestCase):
    def image(self, graine=1):
        rng = np.random.default_rng(graine)
        base = rng.integers(0, 255, (16, 9)).astype("float32")
        return np.kron(base, np.ones((40, 40), dtype="float32"))          # 640 × 360

    def test_memes_images_malgre_le_texte(self):
        sans = self.image()
        avec = sans.copy()
        avec[320:400, 40:320] = 255                       # bande de sous-titres au milieu
        avec += np.random.default_rng(2).normal(0, 2, avec.shape)      # bruit de compression
        r = x.comparer_images(avec, sans)
        self.assertTrue(r["memes_images"])
        self.assertEqual(r["lignes_differentes"], [8, 9])
        self.assertTrue(x.comparer_images(sans, sans)["memes_images"])
        self.assertEqual(x.comparer_images(sans, sans)["part_identique"], 1.0)

    def test_images_differentes(self):
        r = x.comparer_images(self.image(1), self.image(7))
        self.assertFalse(r["memes_images"])

    def test_taille_differente_meme_image(self):
        sans = self.image()
        self.assertTrue(x.comparer_images(sans[::2, ::2], sans)["memes_images"])

    def test_versions(self):
        a, b = self.image(1), self.image(2)
        self.assertEqual(x.comparer_versions([a, b], [a, b])["verdict"], "identiques")
        self.assertEqual(x.comparer_versions([a, b], [a, a])["verdict"], "differentes")
        self.assertEqual(x.comparer_versions([], [])["verdict"], "non_verifie")


class Memoire(unittest.TestCase):
    def test_vue_puis_progression_sans_retour(self):
        m = memoire_pleine()
        k = "ambiance/ambiance_000"
        self.assertEqual(m["campagnes"][CID]["videos"][k]["etat"], "vue")
        x.marquer(m, CID, k, "analysee", "t1", texte={"anime": True, "position": "milieu", "couleur": "bleu"})
        x.noter_telechargement(m, CID, k, "sans", 20_000_000, "t2", sha256="abc")
        x.marquer(m, CID, k, "analysee", "t3")                      # ne recule pas
        v = m["campagnes"][CID]["videos"][k]
        self.assertEqual((v["etat"], v["versions"]["sans"]["telecharge"], v["versions"]["sans"]["sha256"]), ("telechargee", True, "abc"))
        self.assertEqual(x.octets_pris(m, CID), 20_000_000)
        x.marquer(m, CID, k, "utilisee", "t4")
        x.marquer(m, CID, k, "ecartee", "t5", motif="trop tard")    # une vidéo utilisée le reste
        self.assertEqual(v["etat"], "utilisee")

    def test_ecart_avec_motif_obligatoire_et_durable(self):
        m = memoire_pleine()
        k = "simples/simples_003"
        with self.assertRaises(ValueError):
            x.marquer(m, CID, k, "ecartee", "t1")
        x.marquer(m, CID, k, "ecartee", "t1", motif="versions avec et sans différentes")
        x.marquer(m, CID, k, "analysee", "t2")
        self.assertEqual(m["campagnes"][CID]["videos"][k]["etat"], "ecartee")
        self.assertEqual(x.bilan(m, CID)["motifs_d_ecart"], {"versions avec et sans différentes": 1})
        with self.assertRaises(ValueError):
            x.marquer(m, CID, k, "supprimee", "t3")

    def test_relecture_n_oublie_ni_ne_retrograde(self):
        m = memoire_pleine()
        x.marquer(m, CID, "paroles/paroles_001", "analysee", "t1")
        bilan = x.memoriser(m, CID, x.regrouper(faux_inventaire((("Paroles", 2), ("Nouveau", 1)))), "t2")   # lecture partielle
        self.assertEqual((bilan["nouvelles"], bilan["en_memoire"]), (1, 61))
        self.assertEqual(m["campagnes"][CID]["videos"]["paroles/paroles_001"]["etat"], "analysee")
        self.assertIn("ambiance/ambiance_039", m["campagnes"][CID]["videos"])


class Parcours(unittest.TestCase):
    def test_apercus_avant_tout_telechargement(self):
        m = memoire_pleine()
        p = x.planifier(ACTIF, m, CID, T0)
        self.assertEqual(len(p["a_analyser"]), 6)
        self.assertEqual(p["a_telecharger"], [], "rien n'est téléchargé avant l'analyse d'un aperçu")

    def test_diversifie_entre_onglets_et_dans_l_onglet(self):
        m = memoire_pleine()
        p = x.planifier(ACTIF, m, CID, T0)
        onglets = [k.split("/")[0] for k in p["a_analyser"]]
        self.assertEqual({o: onglets.count(o) for o in set(onglets)}, {"ambiance": 2, "simples": 2, "paroles": 2})
        pos = sorted(m["campagnes"][CID]["videos"][k]["position"] for k in p["a_analyser"] if k.startswith("ambiance"))
        self.assertGreaterEqual(pos[1] - pos[0], 2, "pas les deux premières de l'onglet")
        self.assertNotEqual(sorted(p["a_analyser"]), sorted(k for k in m["campagnes"][CID]["videos"])[:6])
        self.assertEqual(p, x.planifier(ACTIF, m, CID, T0), "déterministe pour un passage donné")

    def test_etale_dans_le_temps_et_jamais_deux_fois(self):
        m = memoire_pleine()
        vus, t = set(), T0
        for passage in range(4):
            p = x.planifier(ACTIF, m, CID, t)
            self.assertFalse(vus & set(p["a_analyser"]), "une vidéo analysée n'est jamais reproposée")
            vus |= set(p["a_analyser"])
            for k in p["a_analyser"]:
                x.marquer(m, CID, k, "analysee", t.isoformat())
            for d in p["a_telecharger"]:
                x.noter_telechargement(m, CID, d["cle"], d["version"], 30_000_000, t.isoformat())
            x.cloturer_passage(m, CID, t.isoformat())
            tot = x.planifier(ACTIF, m, CID, t + timedelta(hours=11))
            self.assertEqual((tot["a_analyser"], tot["a_telecharger"], tot["motif"]), ([], [], "passage trop récent"))
            self.assertEqual(tot["prochain_passage"], (t + timedelta(hours=12)).isoformat(timespec="seconds"))
            t += timedelta(hours=12)
        self.assertEqual(len(vus), 24)
        b = x.bilan(m, CID)
        self.assertEqual(b["passages"], 4)
        self.assertLessEqual(b["octets"], 100_000_000)

    def test_plafond_d_octets_jamais_depasse(self):
        m = memoire_pleine()
        for k in list(m["campagnes"][CID]["videos"]):
            x.marquer(m, CID, k, "analysee", "t")
        total, t = 0, T0
        for _ in range(6):
            p = x.planifier(ACTIF, m, CID, t)
            self.assertLessEqual(len(p["a_telecharger"]), 2)
            for d in p["a_telecharger"]:
                x.noter_telechargement(m, CID, d["cle"], d["version"], d["octets_prevus"], t.isoformat())
                total += d["octets_prevus"]
            x.cloturer_passage(m, CID, t.isoformat())
            t += timedelta(hours=13)
        self.assertEqual(total, 90_000_000)               # 3 × 30 Mo : la 4e dépasserait 100 Mo
        self.assertEqual(x.planifier(ACTIF, m, CID, t)["motif"], "plafond d'octets de la campagne atteint")
        self.assertEqual(x.bilan(m, CID)["etats"]["telechargee"], 3)

    def test_taille_connue_utilisee_pour_le_plafond(self):
        m = {}
        inv = [{"onglet": "A", "nom": "gros.mp4", "version": "sans", "octets": 150_000_000},
               {"onglet": "A", "nom": "petit.mp4", "version": "sans", "octets": 10_000_000}]
        x.memoriser(m, CID, x.regrouper(inv), "t")
        for k in ("a/gros", "a/petit"):
            x.marquer(m, CID, k, "analysee", "t")
        p = x.planifier(ACTIF, m, CID, T0)
        self.assertEqual([d["cle"] for d in p["a_telecharger"]], ["a/petit"])

    def test_version_selon_l_usage_et_ecartees_ignorees(self):
        m = memoire_pleine()
        for k in ("ambiance/ambiance_001", "ambiance/ambiance_002", "simples/simples_001"):
            x.marquer(m, CID, k, "analysee", "t")
        x.marquer(m, CID, "ambiance/ambiance_002", "ecartee", "t", motif="image sensible")
        for usage, directe, version in (("montage", "inconnue", "sans"), ("publication_directe", "autorisee", "avec"),
                                        ("publication_directe", "inconnue", "sans"), ("reference_paroles", "interdite", "avec")):
            p = x.planifier(ACTIF, m, CID, T0, usage=usage, publication_directe=directe)
            self.assertEqual({d["version"] for d in p["a_telecharger"]}, {version}, usage)
            self.assertEqual(sorted(d["cle"] for d in p["a_telecharger"]), ["ambiance/ambiance_001", "simples/simples_001"])
        self.assertEqual(x.planifier(ACTIF, m, CID, T0, besoin=0)["a_telecharger"], [])
        self.assertEqual(x.planifier(ACTIF, m, CID, T0, usage="autre")["motif"], "usage inconnu")

    def test_version_absente_jamais_demandee(self):
        m = {}
        x.memoriser(m, CID, x.regrouper([{"onglet": "A", "nom": "seule.mp4", "version": "sans"}]), "t")
        x.marquer(m, CID, "a/seule", "analysee", "t")
        self.assertEqual(x.planifier(ACTIF, m, CID, T0, usage="reference_paroles")["a_telecharger"], [])
        self.assertEqual(len(x.planifier(ACTIF, m, CID, T0)["a_telecharger"]), 1)

    def test_inventaire_pas_lu_ou_date_illisible(self):
        self.assertEqual(x.planifier(ACTIF, {}, CID, T0)["motif"], "inventaire pas encore lu")
        m = memoire_pleine()
        m["campagnes"][CID]["dernier_passage"] = "hier soir"
        p = x.planifier(ACTIF, m, CID, T0)
        self.assertEqual((p["a_analyser"], p["a_telecharger"]), ([], []))
        self.assertIn("illisible", p["motif"])


class PontNatif(unittest.TestCase):
    def test_format_lu_par_la_strategie_native(self):
        m = memoire_pleine()
        k = "simples/simples_002"
        x.marquer(m, CID, k, "analysee", "t", texte={"anime": True, "position": "milieu", "couleur": "bleu"}, morceau="morceau-fictif")
        x.noter_telechargement(m, CID, k, "avec", 25_000_000, "t", sha256="f00")
        x.marquer(m, CID, "simples/simples_004", "ecartee", "t", motif="doublon")
        inv = x.inventaire_natif(m, CID)
        self.assertEqual(len(inv), 59)
        e = next(i for i in inv if i["nom"] == "simples_002.mp4")
        self.assertEqual(e, {"onglet": "Simples", "nom": "simples_002.mp4", "version": "avec", "telecharge": True, "sha256": "f00",
                             "texte": {"anime": True, "position": "milieu", "couleur": "bleu"}, "morceau": "morceau-fictif"})
        autre = next(i for i in inv if i["nom"] == "simples_005.mp4")
        self.assertEqual(x.cle_video(autre["onglet"], autre["nom"]), "simples/simples_005.mp4")
        self.assertNotIn("largeur", autre)               # inconnu = absent, jamais deviné
        self.assertEqual((x.MONTAGE, x.NATIVE), ("montage_personnalise", "bibliotheque_native"))


if __name__ == "__main__":
    unittest.main()
