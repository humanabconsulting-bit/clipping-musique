"""Chantier 3 — autonomie : arrêts d'urgence, aucun double envoi, relevés, remontages, conservation.
Les numéros renvoient aux 20 tests demandés. Rien n'est publié, soumis ni supprimé."""
import base64
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from musique import agence, conservation, controle_montage, envois, publier, releves, remontage, soumissions, suspensions

NOW = datetime(2027, 1, 20, 12, tzinfo=timezone.utc)
Q = NOW + timedelta(hours=3)


def iso(j=0, h=0):
    return (NOW - timedelta(days=j, hours=h)).isoformat()


class Arrets(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.d = Path(self.t.name)
        self.addCleanup(self.t.cleanup)

    def poser(self, **c):
        (self.d / "suspensions.json").write_text(json.dumps({"composants": {k: {"suspendu": v} for k, v in c.items()}}))

    def test_absent_illisible_ensemble(self):
        self.assertEqual(suspensions.charger(self.d), set())
        self.poser(publications=True, production=False)
        self.assertEqual(suspensions.charger(self.d), {"publications"})
        self.poser(ensemble=True)
        self.assertEqual(suspensions.charger(self.d), set(suspensions.COMPOSANTS))
        (self.d / "suspensions.json").write_text("{cassé")
        self.assertEqual(suspensions.charger(self.d), set(suspensions.COMPOSANTS))

    def test_13_14_composants_independants(self):
        self.poser(production=True)
        a = agence.regl({"agence": {"actif": True, "production_auto": True, "participation_auto": True}}, suspensions.commandes(self.d))
        self.assertEqual((a["production_auto"], a["participation_auto"], a["pause"]), (False, True, False))
        self.poser(participation=True)
        a = agence.regl({"agence": {"production_auto": True, "participation_auto": True}}, suspensions.commandes(self.d))
        self.assertEqual((a["production_auto"], a["participation_auto"]), (True, False))

    def test_14_publication_et_programmation_arretees(self):
        for comp, f in (("publications", publier.programmer), ("programmation", publier.planifier)):
            self.poser(**{comp: True})
            with patch.object(agence, "charger_commandes", lambda: suspensions.commandes(self.d)), patch("builtins.print"), \
                    patch.object(publier.buffer, "programmer", side_effect=AssertionError("envoi interdit")):
                self.assertEqual(f({"chaines": []}, {}, {}, NOW), 0)

    def test_14_montage_direct_arrete(self):
        self.poser(production=True)
        env = {"DONNEES": str(self.d.parent), "GITHUB_OUTPUT": str(self.d / "out"), "I_SOURCE": "a.mp3", "I_ARTISTE": "x"}
        with patch.object(suspensions, "charger", return_value={"production"}), redirect_stdout(io.StringIO()):
            controle_montage.executer("verifier", env, NOW)
        self.assertEqual((self.d / "out").read_text().strip(), "monter=non")

    def test_soumissions_arretees(self):
        self.poser(soumissions=True)
        with patch.object(soumissions, "_charger", return_value={"DATA": self.d}), patch("builtins.print") as p, \
                patch.object(soumissions, "appliquer", side_effect=AssertionError("envoi interdit")):
            self.assertEqual(soumissions.main(["appliquer", "--ecrire"]), 0)
        self.assertIn("suspendues", str(p.call_args_list))


class Buffer:
    """Faux Buffer : garde les posts acceptés, peut perdre une réponse ou tomber en panne."""
    def __init__(self):
        self.posts, self.crees, self.perdre, self.illisible = [], 0, False, False

    def lire(self):
        if self.illisible:
            raise TimeoutError
        return list(self.posts)

    def creer(self):
        self.crees += 1
        self.posts.append({"id": f"p{self.crees}", "channelId": "k", "dueAt": Q.isoformat(), "text": "légende  #a", "status": "scheduled"})
        if self.perdre:
            raise TimeoutError("réponse perdue")
        return f"p{self.crees}"


class Envois(unittest.TestCase):
    def setUp(self):
        self.b, self.mem, self.n = Buffer(), {}, 0

    def go(self, maintenant=NOW, sauver=None, creer=None, texte="légende #a"):
        def ok():
            self.n += 1
        return envois.envoyer(code="M1", chaine="@a", canal="k", texte=texte, quand=Q, maintenant=maintenant, lire_posts=self.b.lire,
                              creer=creer or self.b.creer, intentions=self.mem, sauver=sauver or ok)

    def test_intention_avant_appel(self):
        def creer():
            self.assertEqual((self.n, list(self.mem.values())[0]["etat"]), (1, "en_cours"))
            return self.b.creer()
        self.assertEqual(self.go(creer=creer), ("p1", False))
        self.assertEqual(list(self.mem.values())[0]["etat"], "confirmee")

    def test_03_arret_avant_enregistrement_final(self):
        self.go()                                             # accepté, puis tout le passage est perdu, intentions comprises
        self.mem.clear()
        self.assertEqual(self.go(), ("p1", True))
        self.assertEqual(self.b.crees, 1)

    def test_04_buffer_accepte_reponse_perdue(self):
        self.b.perdre = True
        self.assertEqual(self.go()[0], "p1")                  # relu tout de suite
        self.assertEqual(self.go(), ("p1", True))
        self.assertEqual(self.b.crees, 1)

    def test_04_reponse_perdue_et_buffer_illisible(self):
        def creer():
            self.b.illisible = True
            return self.b.creer() and (_ for _ in ()).throw(TimeoutError())
        with self.assertRaises(TimeoutError):
            self.go(creer=creer)
        with self.assertRaises(envois.Attendre):
            self.go(NOW + timedelta(hours=1))                 # Buffer illisible : rien n'est tenté
        self.b.illisible = False
        self.assertEqual(self.go(NOW + timedelta(hours=1)), ("p1", True))
        self.assertEqual(self.b.crees, 1)

    def test_deux_essais_au_plus(self):
        essais = []

        def refus():
            essais.append(1)
            raise ConnectionError
        for h in (0, 1):
            with self.assertRaises(ConnectionError):
                self.go(NOW + timedelta(hours=h), creer=refus)
        with self.assertRaises(envois.AVerifier):
            self.go(NOW + timedelta(hours=2), creer=refus)
        self.assertEqual(len(essais), 2)

    def test_sans_trace_durable_rien(self):
        def refuser():
            raise OSError
        with self.assertRaises(envois.Attendre):
            self.go(sauver=refuser)
        self.assertEqual((self.b.crees, self.mem), (0, {}))

    def test_creneau_occupe_ou_retire_a_la_main(self):
        self.b.creer()
        with self.assertRaises(envois.AVerifier):
            self.go(texte="autre vidéo")
        self.b.posts.clear()
        self.mem[envois.cle("M1", "@a", Q)] = {"etat": "confirmee", "post": "p1", "le": iso(1)}
        with self.assertRaises(envois.AVerifier):
            self.go()


class FauxGh:
    """Branche `releves` simulée, avec refus si le sha n'est plus le bon."""
    def __init__(self):
        self.f, self.v, self.avant_put, self.panne = {}, 0, None, False

    def __call__(self, *a, corps=None):
        if self.panne:
            return 1, "HTTP 502"
        chemin = a[-1]
        nom = chemin.split("/contents/")[-1].split("?")[0]
        if "PUT" in a:
            if self.avant_put:
                f, self.avant_put = self.avant_put, None
                f()
            if corps.get("sha") != (self.f.get(nom) or (None, None))[1]:
                return 1, "HTTP 409"
            self.v += 1
            self.f[nom] = (corps["content"], str(self.v))
            return 0, "{}"
        if "/contents/" in chemin:
            return (0, json.dumps({"content": self.f[nom][0], "sha": self.f[nom][1]})) if nom in self.f else (1, "HTTP 404")
        return 0, '{"sha":"x"}'

    def doc(self, nom):
        return json.loads(base64.b64decode(self.f[nom][0]))


class Releves(unittest.TestCase):
    CFG = {"publication_auto": True, "chaines": [{"nom": "@a", "actif": True}, {"nom": "@b", "actif": True}]}

    def test_06_un_seul_compte_deconnecte(self):
        s = releves.services(self.CFG, {"comptes_buffer": {"@a": {"ok": False, "erreur": "clé refusée", "le": iso()}, "@b": {"ok": True, "le": iso()}}}, NOW)
        self.assertEqual((s["buffer:@a"]["etat"], s["buffer:@b"]["etat"]), ("panne", "ok"))
        self.assertIn("ce compte seulement", s["buffer:@a"]["consequence"])

    def test_absence_de_releve_jamais_ok(self):
        s = releves.services(self.CFG, {}, NOW)
        for k in ("buffer:@a", "2424", "chef", "montage", "drive", "soumissions", "consolidation"):
            self.assertEqual(s[k]["etat"], "inconnu", k)
        self.assertEqual(s["paroles"]["etat"], "panne")

    def test_succes_technique_sans_operation(self):
        d = {"clips": [{"id": "i", "code": "M1"}], "decisions": {"i": {"statut": "approuve", "prevu_le": (NOW + timedelta(hours=2)).isoformat()}}}
        ok, t = releves.effet("publication", self.CFG, d, NOW, NOW)
        self.assertFalse(ok)
        self.assertIn("1 validée(s) non envoyée(s)", t)
        doc = releves.noter({}, "publication", cfg=self.CFG, d=d, now=NOW, debut=NOW, technique="success", passage="1", declencheur="schedule")
        self.assertNotIn("derniere_reussie", doc["taches"]["publication"])

    def test_12_envoi_incertain_affiche(self):
        d = {"clips": [{"id": "i", "code": "M1"}], "decisions": {"i": {"envoi_a_verifier": {"motif": "x"}}}}
        self.assertEqual(releves.services(self.CFG, d, NOW)["publications"]["etat"], "panne")

    def test_ecritures_simultanees_et_rejeu(self):
        gh = FauxGh()
        ecrire = lambda t, p: releves.modifier("etat.json", lambda x: releves.noter(                                    # noqa: E731
            x, t, cfg=self.CFG, d={}, now=NOW, debut=NOW, technique="success", passage=p, declencheur="schedule"), "m", gh, pause=lambda s: None)
        ecrire("chef", "1")
        gh.avant_put = lambda: ecrire("drive", "2")           # un autre passage écrit entre la lecture et l'écriture
        ecrire("buffer", "3")
        ecrire("buffer", "3")
        t = gh.doc("etat.json")["taches"]
        self.assertEqual({k: len(v["passages"]) for k, v in t.items()}, {"chef": 1, "drive": 1, "buffer": 1})

    def test_intentions_illisibles_bloquent(self):
        gh = FauxGh()
        gh.panne = True
        with patch.object(releves, "sur_github", return_value=True):
            _, sauver = releves.intentions(NOW, gh)
        with self.assertRaises(releves.Illisible):
            sauver()

    def test_chiffres_du_jour(self):
        self.assertNotIn("produites", releves.chiffres({}, NOW))                     # rien lu : aucun zéro inventé
        d = {"clips": [{"id": "i", "code": "M1", "traite_le": iso(h=1)}, {"id": "j", "code": "M2", "traite_le": iso(1)}],
             "decisions": {"i": {"buffer": {"c": {"post": "p", "prevu": (NOW + timedelta(days=1)).isoformat()}}}, "j": {"publie_le": iso(h=2)}},
             "revenus_2424": {"maj": iso(), "campagnes": {"z": {"en_attente": 9, "recu": 4}, "y": {"en_attente": None}}}}
        c = releves.chiffres(d, NOW)
        self.assertEqual((c["produites"], c["publiees"], [x["code"] for x in c["demain"]], c["gains"]["en_attente"], c["gains"]["recu"]), (["M1"], ["M2"], ["M1"], 9, 4))
        self.assertNotIn("soumises", c)

    def test_19_cloudflare_muet_signale_une_fois(self):
        m = {}
        self.assertEqual(releves.surveiller(None, m, NOW), ("jamais_vu", False))
        self.assertEqual(releves.surveiller({"le": iso(h=1)}, m, NOW), ("ok", False))
        self.assertEqual(releves.surveiller({"le": iso(h=6)}, m, NOW), ("arrete", True))
        self.assertEqual(releves.surveiller({"le": iso(h=6)}, m, NOW), ("arrete", False))
        self.assertEqual(releves.surveiller({"le": iso()}, m, NOW), ("ok", False))
        self.assertEqual(m, {})


class Remontages(unittest.TestCase):
    def cas(self, consignes, **plus):
        c = {"id": "i", "code": "M0001", "source": "x/s.mp3", "artiste": "a", "titre_son": "t", "debut": 10, "fin": 40, "plans": [1],
             "compte_cible": "@a", "paroles_cle": "k", **plus}
        d = {"i": {"statut": "rejete", "a_refaire": {"consignes": consignes, "demande_le": "2027-01-19", "fait": False}}}
        return [c], d

    def go(self, c, d, bib=None, actif=True, mem=None, lancer=None):
        self.lances = getattr(self, "lances", [])
        return remontage.traiter(c, d, bib or {}, actif=actif, maintenant="2027-01-20T12:00:00+00:00", lancer=lancer or self.lances.append,
                                 intentions=mem if mem is not None else {}, sauver=lambda: None)

    def test_coupe_par_defaut(self):
        self.assertFalse(agence.regl({})["remontage_auto"])
        c, d = self.cas("Changer les extraits Lifestyle")
        self.assertEqual(self.go(c, d, actif=False)[0]["etat"], "simulation")
        self.assertEqual((self.lances, "lance_le" in d["i"]["a_refaire"]), ([], False))

    def test_cases_et_texte_libre(self):
        for t, etat in (("Changer les extraits Lifestyle", "lance"), ("Changer la première image", "lance"), ("Changer le passage musical · 0:34 à 1:12", "lance"),
                        ("Changer le passage musical", "intervention"), ("Corriger les paroles", "intervention"), ("Ajuster la luminosité", "claude"),
                        ("Changer la première image · mets plutôt le lac", "claude")):
            self.assertEqual(self.go(*self.cas(t))[0]["etat"], etat, t)
        opts = [x["options"] for x in self.lances]
        self.assertIn("--images-neuves", opts[0])
        self.assertIn("--ouverture-artiste", opts[1])
        self.assertIn("--debut 34 --fin 72", opts[2])
        self.assertNotIn("--refaire", opts[2])

    def test_08_correction_de_paroles_deja_en_bibliotheque(self):
        c, d = self.cas("Corriger les paroles")
        self.assertEqual(self.go(c, d, {"k": {"zones_valides": [[5, 60]]}})[0]["etat"], "lance")
        self.assertNotIn("--images-neuves", self.lances[0]["options"])

    def test_07_redemarrage_ne_relance_pas(self):
        c, d = self.cas("Changer la première image")
        mem = {}
        self.go(c, d, mem=mem)
        d["i"]["a_refaire"].pop("lance_le")                    # passage interrompu avant l'enregistrement
        self.assertEqual(self.go(c, d, mem=mem)[0]["etat"], "lance")
        self.assertEqual(len(self.lances), 1)
        c.append({"id": "n", "code": "M0002", "demande": remontage.identifiant("M0001", "2027-01-19")})
        self.assertEqual(self.go(c, d, mem=mem), [])
        self.assertEqual((d["i"]["a_refaire"]["nouvelle_version"], d["n"]["refait_depuis"]), ("M0002", "M0001"))

    def test_lancement_incertain_jamais_repete(self):
        def perdu(j):
            self.lances.append(j)
            raise TimeoutError
        c, d = self.cas("Changer la première image")
        mem = {}
        self.assertEqual(self.go(c, d, mem=mem, lancer=perdu)[0]["etat"], "intervention")
        self.go(c, d, mem=mem, lancer=perdu)
        self.assertEqual(len(self.lances), 1)


class Conserver(unittest.TestCase):
    LIEN = "https://tiktok.com/@a/video/123"

    def monde(self, c=None, d=None, vues=100, etat=None, stats_le=None, copies=1, **k):
        c = {"id": "i", "code": "M0001", "video": {"tag": "clips-2027-01", "nom": "a.mp4"}, **(c or {})}
        d = {"statut": "publie", "publie_le": iso(20), "lien_tiktok": self.LIEN, "lien_verifie_le": iso(20), "lien_controle_le": iso(1),
             "campagne": "z", "soumission_2424": "SOUMISE", **(d or {})}
        a = [{"tag": "clips-2027-01", "nom": "a.mp4", "taille": 40, "digest": "h", "cree": iso(20)}] * min(copies, 1) + \
            [{"tag": "autre", "nom": "b.mp4", "taille": 40, "digest": "h", "cree": iso(20)}] * (copies - 1)
        st = {"releves": [{"lien": self.LIEN, "vues": vues, "le": stats_le or iso(1)}]} if vues is not None else {}
        return conservation.contexte(NOW, [c], {"i": d}, {"z": {"statut": "TERMINEE", "date_fin": iso(40)[:10]}}, {}, st, etat or {}, {}, a)

    def raisons(self, **k):
        return conservation.juger_code("M0001", self.monde(**k))[1]

    def test_eligible_puis_chaque_protection(self):
        self.assertEqual(conservation.juger_code("M0001", self.monde())[:2], ("publiee", []))
        for nom, k in {"13 jours": {"d": {"publie_le": iso(13)}}, "12 pas confirmée": {"d": {"lien_tiktok": None}}, "lien ancien": {"d": {"lien_controle_le": iso(9)}},
                       "soumission": {"d": {"soumission_2424": "A_SOUMETTRE"}}, "stats absentes": {"vues": None}, "stats anciennes": {"stats_le": iso(9)},
                       "10 vues": {"vues": 50_000}, "9 protégée": {"etat": {"proteges": {"M0001": {}}}}, "gardée": {"etat": {"gardes": {"M0001": {}}}},
                       "programmée": {"d": {"buffer": {"b": {"prevu": (NOW + timedelta(hours=1)).isoformat()}}}}, "seuil réglé": {"vues": 600, "etat": {"seuil_vues": 500}},
                       "référence": {"c": {"reference": True}}, "introuvable": {"copies": 0}, "litige": {"d": {"litige": True}}}.items():
            self.assertTrue(self.raisons(**k), nom)

    def ordre(self, **k):
        return {"id": "o1", "le": iso(), "liste_du": iso(1), "codes": ["M0001"], "par": "proprietaire", "derniere_copie_ok": True, **k}

    def test_09_10_recontrole_a_la_confirmation(self):
        self.assertEqual(conservation.recontroler(self.ordre(), self.monde(), set())["permis"], ["M0001"])
        r = conservation.recontroler(self.ordre(), self.monde(vues=51_000), set())
        self.assertEqual((r["permis"], r["bloques"]), ([], {"M0001": ["51000 vues"]}))
        self.assertEqual(conservation.recontroler(self.ordre(), self.monde(etat={"proteges": {"M0001": {}}}), set())["permis"], [])

    def test_11_derniere_copie(self):
        r = conservation.recontroler(self.ordre(derniere_copie_ok=False), self.monde(), set())
        self.assertIn("dernière copie", r["bloques"]["M0001"][0])
        self.assertEqual(conservation.recontroler(self.ordre(derniere_copie_ok=False), self.monde(copies=2), set())["permis"], ["M0001"])

    def test_20_ordre_rejoue_ou_ancien(self):
        x = self.monde()
        for k, deja in (({}, {"o1"}), ({"le": iso(2)}, set()), ({"liste_du": iso(8)}, set()), ({"par": "claude"}, set()), ({"le": None}, set())):
            r = conservation.recontroler(self.ordre(**k), x, deja)
            self.assertTrue(r["refus"])
            self.assertEqual(r["permis"], [])

    def test_15_saturation(self):
        G = 1024 ** 3
        self.assertEqual([conservation.occupation(p * G // 10, 10 * G)["niveau"] for p in (60, 70, 85, 95)], ["normal", "anticipation", "nettoyage", "critique"])
        r = conservation.occupation(10 * G, None, G, NOW)
        self.assertNotIn("pourcent", r)                       # capacité inconnue : jamais de pourcentage inventé
        self.assertEqual(conservation.occupation(5 * G, 10 * G, G, NOW)["saturation_le"], "2027-01-25")

    def test_refusee_7_jours_et_fiche_gardee(self):
        for j, ok in ((6, False), (8, True)):
            x = self.monde(d={"statut": "rejete", "publie_le": None, "lien_tiktok": None, "maj": iso(j)})
            self.assertEqual(not conservation.juger_code("M0001", x)[1], ok)
        f = conservation.fiche_permanente({"code": "M0001", "plans": [1]}, {"lien_tiktok": self.LIEN}, {})
        self.assertEqual((f["master"], f["lien_tiktok"], f["plans"]), ("supprimé", self.LIEN, [1]))

    def test_ressources_de_campagne(self):
        x = self.monde()
        x["ou"]["r.mov"] = [{"tag": "entrees", "nom": "r.mov", "taille": 9}]
        x["ou"]["l.mov"] = [{"tag": "banque-generale", "nom": "l.mov", "taille": 9}]
        x["ou"]["p.mov"] = [{"tag": "entrees", "nom": "p.mov", "taille": 9}]
        m = {"medias": {n: {"campagnes": c, "emplacements": [f"release:t/{n}"]} for n, c in
                        (("r.mov", ["z"]), ("l.mov", ["z"]), ("p.mov", ["z", "y"]))}}
        self.assertEqual([r["nom"] for r in conservation.ressources_finies(m, x["campagnes"], x)], ["r.mov"])

    def test_aucun_code_de_suppression(self):
        t = Path(conservation.__file__).read_text()
        for mot in ("DELETE", "delete", "unlink", "rmtree", "os.remove"):
            self.assertNotIn(mot, t)


if __name__ == "__main__":
    unittest.main()
