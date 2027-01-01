"""Recherche de paroles approfondie et tracée (02/01/2027) : ordre des sources, variantes, historique, fichiers déposés,
statut « écoute seule ». Réseau simulé ; artiste, titre et paroles inventés."""
import tempfile
import unittest
from pathlib import Path

from musique import morceaux, recherche_paroles as rp

TEXTE = ["je marche seul dans la ville endormie", "les vitrines brillent comme des bijoux", "personne ne connait mon histoire",
         "je compte les pas jusqu'au matin", "la pluie efface toutes mes traces", "un taxi passe sans me regarder"]
T0, T1 = "2027-01-02T10:00:00+00:00", "2027-01-02T15:00:00+00:00"


def lignes(lot=TEXTE, horaires=False):
    return [{"debut": 10.0 + 3 * k if horaires else None, "texte": x} for k, x in enumerate(lot)]


class Reponse:
    def __init__(self, donnees, ok=True):
        self.ok, self._d = ok, donnees

    def json(self):
        return self._d


class FauxHttp:
    """LRCLIB ne connaît le morceau que sous `artiste` ; lyrics.ovh ne connaît rien (ou `ovh`)."""

    def __init__(self, artiste="Jean Marc Dupont", ovh=None, panne=False):
        self.artiste, self.ovh, self.panne, self.appels = artiste, ovh, panne, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.appels.append((url, dict(params or {})))
        if self.panne:
            raise ConnectionError("réseau simulé en panne")
        if "lrclib" in url:
            if params["artist_name"] == self.artiste:
                return Reponse([{"id": 7, "trackName": "Lampadaire", "artistName": self.artiste, "albumName": "Album", "duration": 180,
                                 "plainLyrics": "\n".join(TEXTE), "syncedLyrics": None}])
            return Reponse([])
        return Reponse({"lyrics": self.ovh} if self.ovh else {}, ok=bool(self.ovh))


class Variantes(unittest.TestCase):
    def test_nom_d_artiste(self):
        v = rp.variantes_artiste("Jean-Marc Dûpont feat. Autre")
        self.assertEqual(v[0], "Jean-Marc Dûpont feat. Autre")
        for attendu in ("Jean-Marc Dûpont", "Jean-Marc Dupont", "Jean Marc Dûpont"):
            self.assertIn(attendu, v)
        self.assertEqual(rp.variantes_artiste("Solo"), ["Solo"])
        self.assertIn("Alias Connu", rp.variantes_artiste("Solo", alias=["Alias Connu", "solo"]))
        self.assertEqual(rp.variantes_artiste(""), [])

    def test_requete_normalisee(self):
        self.assertEqual(rp.requete_normalisee("Jean-Marc Dûpont", "L'Été (Remix) feat. X"), rp.requete_normalisee("jean marc dupont", "l ete"))


class Historique(unittest.TestCase):
    def test_pas_de_requete_repetee_avant_le_delai(self):
        hist, http = {}, FauxHttp(artiste="Inconnu")
        r, trace = rp.en_ligne_tracee("Jean-Marc Dupont", "Lampadaire", 180, http, hist, T0, 24)
        self.assertIsNone(r)
        n = len(http.appels)
        self.assertGreater(n, 1)                                       # plusieurs écritures essayées, sur les deux sources
        self.assertTrue(all(t["reponse"] == "rien" for t in trace))
        self.assertEqual({t["source"] for t in trace}, {"lrclib", "lyrics.ovh"})
        self.assertTrue(all(set(x) >= {"source", "requete", "reponse", "le"} for x in hist["recherches"].values()))
        r, trace = rp.en_ligne_tracee("Jean-Marc Dupont", "Lampadaire", 180, http, hist, T1, 24)      # 5 h après
        self.assertEqual(len(http.appels), n)                           # aucune nouvelle requête
        self.assertTrue(trace and all(t.get("deja_cherche_le") == T0 for t in trace))
        rp.en_ligne_tracee("Jean-Marc Dupont", "Lampadaire", 180, http, hist, "2027-01-03T10:00:01+00:00", 24)   # délai passé
        self.assertEqual(len(http.appels), 2 * n)

    def test_delai_reglable_et_reglage_abime(self):
        self.assertEqual(rp.reglage_recherche({})["delai_heures"], 24)
        self.assertEqual(rp.reglage_recherche({"paroles_recherche": {"delai_heures": 72}})["delai_heures"], 72)
        for abime in (None, [], {"delai_heures": "x"}, {"delai_heures": 0}, {"delai_heures": True}):
            self.assertEqual(rp.reglage_recherche({"paroles_recherche": abime})["delai_heures"], 24)
        hist = {}
        rp.noter_recherche(hist, "lrclib", "a|b", "rien", T0)
        self.assertIsNotNone(rp.deja_cherche(hist, "lrclib", "a|b", T1, 6))
        self.assertIsNone(rp.deja_cherche(hist, "lrclib", "a|b", T1, 4))
        self.assertIsNone(rp.deja_cherche(hist, "lyrics.ovh", "a|b", T1, 24))
        self.assertIsNone(rp.deja_cherche({"recherches": {"lrclib|a|b": {"le": "pas une date"}}}, "lrclib", "a|b", T1, 24))

    def test_panne_retentee_au_bout_d_une_heure(self):
        hist, http = {}, FauxHttp(panne=True)
        r, trace = rp.en_ligne_tracee("Solo", "Lampadaire", None, http, hist, T0, 24)
        self.assertIsNone(r)
        self.assertTrue(all(t["reponse"] == "erreur" for t in trace))
        n = len(http.appels)
        rp.en_ligne_tracee("Solo", "Lampadaire", None, http, hist, "2027-01-02T10:30:00+00:00", 24)
        self.assertEqual(len(http.appels), n)
        rp.en_ligne_tracee("Solo", "Lampadaire", None, http, hist, "2027-01-02T11:30:00+00:00", 24)
        self.assertGreater(len(http.appels), n)

    def test_trouve_grace_a_une_autre_ecriture_du_nom(self):
        http, hist = FauxHttp(artiste="Jean Marc Dupont"), {}
        r, trace = rp.en_ligne_tracee("Jean-Marc Dupont", "Lampadaire", 180, http, hist, T0)
        self.assertEqual((r["source"], r["reference"], r["meme_duree"]), ("lrclib", 7, True))
        self.assertEqual(trace[-1]["reponse"], "trouve")
        self.assertTrue(all("lyrics.ovh" not in u for u, _ in http.appels))          # trouvé : la source suivante n'est pas interrogée
        self.assertNotIn(TEXTE[0], str(hist))                                         # l'historique ne garde jamais les paroles

    def test_seules_les_sources_autorisees_sont_interrogees(self):
        http = FauxHttp(artiste="Inconnu")
        rp.en_ligne_tracee("Solo", "Lampadaire", None, http, {}, T0)
        self.assertTrue(all(u.startswith(("https://lrclib.net/api/", "https://api.lyrics.ovh/v1/")) for u, _ in http.appels))
        self.assertEqual({k for k, v in rp.SITES.items() if v["utilise"]}, {"lrclib", "lyrics.ovh"})
        for site in ("genius", "musixmatch", "paroles.net", "paroles2chansons"):
            self.assertFalse(rp.SITES[site]["utilise"])
            self.assertTrue(rp.SITES[site]["motif"])


class FichiersDeposes(unittest.TestCase):
    MOTS = " ".join(TEXTE).split()

    def lrc(self, depart=20.0):
        return [{"debut": round(depart + 0.4 * k, 2), "texte": m} for k, m in enumerate(self.MOTS)]

    def passage(self, depart=20.0, mots=None):
        mots = mots if mots is not None else self.MOTS
        return {"version": "solo_lampadaire.mp3", "debut": 18.0, "fin": 48.0,
                "entendus": [[round(depart - 18.0 + 0.4 * k, 2), round(depart - 18.0 + 0.4 * k + 0.3, 2), m, 0.9] for k, m in enumerate(mots)]}

    def test_autre_morceau_jamais_utilise(self):
        for nom in ("solo_autre-titre.lrc", "autre_lampadaire.lrc", "solo_lampadaire.srt", "notes.txt"):
            self.assertEqual(rp.verifier_fichier_local(nom, self.lrc(), "solo", "Lampadaire")["etat"], "autre_morceau", nom)

    def test_version_verifiee_par_l_ecoute_gardee(self):
        v = rp.verifier_fichier_local("solo_lampadaire.lrc", self.lrc(), "solo", "Lampadaire", {"solo_lampadaire.mp3": {"duree": 180}}, [self.passage()])
        self.assertEqual((v["etat"], v["version"]), ("version_verifiee", "solo_lampadaire.mp3"))
        self.assertGreaterEqual(v["accord"], 0.9)

    def test_horaires_d_une_autre_version_texte_seul(self):
        v = rp.verifier_fichier_local("solo_lampadaire.lrc", self.lrc(depart=60.0), "solo", "Lampadaire", {}, [self.passage()])
        self.assertEqual((v["etat"], v["version"]), ("version_non_verifiee", None))
        v = rp.verifier_fichier_local("solo_lampadaire.lrc", self.lrc(), "solo", "Lampadaire", {"solo_lampadaire.mp3": {"duree": 180}}, [])
        self.assertEqual(v["etat"], "version_non_verifiee")
        self.assertIn("aucune écoute", v["motif"])
        v = rp.verifier_fichier_local("solo_lampadaire.lrc", self.lrc(depart=400.0), "solo", "Lampadaire", {"solo_lampadaire.mp3": {"duree": 180}}, [])
        self.assertIn("plus longs", v["motif"])

    def test_regrouper_un_fichier_mot_par_mot(self):
        lot = self.lrc()
        lot[7]["debut"] += 2.0                                   # respiration : nouvelle ligne
        for x in lot[8:]:
            x["debut"] += 2.0
        groupes = rp.regrouper_mots(lot)
        self.assertEqual(groupes[0], {"debut": 20.0, "texte": " ".join(self.MOTS[:7])})
        self.assertEqual(" ".join(x["texte"] for x in groupes), " ".join(self.MOTS))
        self.assertTrue(all(len(x["texte"].split()) <= 10 for x in groupes))
        deja = lignes(horaires=True)
        self.assertIs(rp.regrouper_mots(deja), deja)             # déjà en lignes : inchangé

    def base(self, passages=()):
        b = {"version": 1, "morceaux": {}}
        f = morceaux.fiche(b, "solo", "Lampadaire")
        f["versions"]["solo_lampadaire.mp3"] = {"duree": 180.0}
        f["passages"] = list(passages)
        return b, f

    def test_branchement_sur_la_bibliotheque(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "solo_lampadaire.lrc").write_text("\n".join(f"[00:{x['debut']:05.2f}]{x['texte']}" for x in self.lrc()), encoding="utf-8")
            (d / "solo_inconnu.lrc").write_text("[00:01.00]rien", encoding="utf-8")
            (d / "image.jpg").write_bytes(b"x")
            b, f = self.base([self.passage()])
            trace = rp.integrer_fichiers_locaux(b, d)
            self.assertEqual({x["fichier"]: (x["etat"], x["ajoute"]) for x in trace},
                             {"solo_lampadaire.lrc": ("version_verifiee", True), "solo_inconnu.lrc": ("autre_morceau", False)})
            t = f["textes"][0]
            self.assertEqual((t["source"], t["version"], t["synchronise"]), ("fichier_local", "solo_lampadaire.mp3", True))
            self.assertNotIn(self.MOTS[0], str(trace))                                  # trace sans paroles
            self.assertEqual([x["ajoute"] for x in rp.integrer_fichiers_locaux(b, d)], [False, False])   # pas de doublon
            self.assertEqual(morceaux.textes_classes(f, "solo_lampadaire.mp3")[0][0], "bibliotheque")
            # version non vérifiée : texte seul, horaires jamais appliqués
            b2, f2 = self.base()
            rp.integrer_fichiers_locaux(b2, d)
            t2 = f2["textes"][0]
            self.assertEqual((t2["version"], t2["synchronise"]), ("non_verifiee", False))
            self.assertTrue(all(x["debut"] is None for x in morceaux.textes_classes(f2, "solo_lampadaire.mp3")[0][1]))
            self.assertEqual(rp.integrer_fichiers_locaux(b2, d / "absent"), [])

    def test_le_texte_du_proprietaire_reste_devant(self):
        b, f = self.base()
        morceaux.ajouter_texte(f, "lrclib", lignes())
        morceaux.ajouter_texte(f, "fichier_local", lignes(), version="non_verifiee")
        morceaux.ajouter_texte(f, "proprietaire", lignes())
        self.assertEqual([t["source"] for t in sorted(f["textes"], key=lambda t: morceaux.RANG[t["source"]])], ["proprietaire", "fichier_local", "lrclib"])


class Rapprochement(unittest.TestCase):
    def test_ecoute_seule_jamais_verifiee(self):
        r = rp.rapprocher([], ecoute=lignes())
        self.assertEqual((r["statut"], r["verifie"], r["source"]), ("ecoute_seule", False, "ecoute"))
        self.assertEqual(rp.rapprocher([], None)["statut"], "absentes")
        self.assertEqual(rp.VERIFIES, ("proprietaire",))

    def test_statuts(self):
        ref = {"source": "lrclib", "lignes": lignes()}
        self.assertEqual(rp.rapprocher([ref])["statut"], "reference_seule")
        self.assertEqual(rp.rapprocher([ref], ecoute=lignes())["statut"], "reference_concordante")
        self.assertEqual(rp.rapprocher([ref], ecoute=lignes(["rien à voir du tout avec ce texte"]))["statut"], "reference_seule")
        self.assertEqual(rp.rapprocher([ref, {"source": "lyrics.ovh", "lignes": lignes()}])["statut"], "reference_concordante")
        r = rp.rapprocher([{"source": "proprietaire", "lignes": lignes(), "proprietaire": True}, ref])
        self.assertEqual((r["statut"], r["verifie"]), ("proprietaire", True))
        self.assertFalse(any(rp.rapprocher([ref], ecoute=lignes())[k] is True for k in ("verifie",)))   # concordant ≠ vérifié

    def test_traduction_simple_indice(self):
        autre_langue = lignes(["i walk alone in the sleeping city", "shop windows shine like jewels", "nobody knows my story",
                               "i count the steps until morning", "the rain erases all my tracks", "a taxi passes without looking at me"])
        r = rp.rapprocher([], ecoute=lignes(), traduction=autre_langue)
        self.assertEqual((r["statut"], r["verifie"]), ("ecoute_seule", False))            # la traduction ne change pas le statut
        self.assertEqual(r["lignes"], lignes())                                           # ni le texte
        self.assertEqual((r["indices"][0]["genre"], r["indices"][0]["coherent"]), ("traduction", True))
        self.assertEqual(rp.rapprocher([], None, traduction=autre_langue)["statut"], "absentes")


class Ordre(unittest.TestCase):
    def fiche(self, *sources):
        b = {"morceaux": {}}
        f = morceaux.fiche(b, "solo", "Lampadaire")
        for s in sources:
            morceaux.ajouter_texte(f, s, lignes())
        return f

    def test_ordre_des_etapes_et_trace(self):
        http = FauxHttp(artiste="Solo")
        r = rp.rechercher("Solo", "Lampadaire", fiche=self.fiche(), http=http, hist={}, maintenant=T0, ecoute=lignes())
        self.assertEqual([t["etape"] for t in r["trace"]], sorted(t["etape"] for t in r["trace"]))
        self.assertEqual({t["etape"] for t in r["trace"]}, {1, 2, 3, 4, 5, 6})
        self.assertEqual((r["statut"], r["source"], r["nouveau"]["source"]), ("reference_concordante", "lrclib", "lrclib"))

    def test_le_proprietaire_d_abord_et_pas_de_reseau_inutile(self):
        http = FauxHttp(artiste="Solo")
        r = rp.rechercher("Solo", "Lampadaire", fiche=self.fiche("lrclib", "proprietaire", "2424"), http=http, hist={}, maintenant=T0)
        self.assertEqual((r["statut"], r["verifie"], r["source"]), ("proprietaire", True, "proprietaire"))
        self.assertEqual(http.appels, [])
        r = rp.rechercher("Solo", "Lampadaire", fiche=self.fiche("lrclib", "2424"), http=http, hist={}, maintenant=T0)
        self.assertEqual((r["source"], http.appels), ("2424", []))                         # campagne avant bibliothèque, sans réseau

    def test_fichier_depose_avant_internet(self):
        http = FauxHttp(artiste="Solo")
        r = rp.rechercher("Solo", "Lampadaire", fiche=self.fiche(), fichiers=[{"nom": "solo_lampadaire.lrc", "etat": "version_non_verifiee", "lignes": lignes()},
                                                                             {"nom": "solo_autre.lrc", "etat": "autre_morceau", "lignes": lignes(["x"])}],
                          http=http, hist={}, maintenant=T0)
        self.assertEqual((r["source"], r["statut"], http.appels), ("fichier_local", "reference_seule", []))

    def test_rien_nulle_part_ecoute_seule(self):
        http, hist = FauxHttp(artiste="Inconnu"), {}
        r = rp.rechercher("Solo", "Lampadaire", fiche=self.fiche(), http=http, hist=hist, maintenant=T0, ecoute=lignes())
        self.assertEqual((r["statut"], r["verifie"], r["nouveau"]), ("ecoute_seule", False, None))
        self.assertTrue(hist["recherches"])
        non = next(t for t in r["trace"] if t["source"] == "sites_non_interroges")["detail"]
        self.assertEqual(non, ["genius", "musixmatch", "paroles.net", "paroles2chansons"])
        r = rp.rechercher("Solo", "Lampadaire", fiche=None, http=None, ecoute=None)
        self.assertEqual(r["statut"], "absentes")
        self.assertIn("non_interroge", [t.get("reponse") for t in r["trace"]])


if __name__ == "__main__":
    unittest.main()
