"""Chantier 2 : soumissions 2424 automatiques, rattrapage, rapprochement, performances (données fictives, aucun réseau)."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from musique import performances as pf
from musique import soumissions as s
from musique import suivi2424 as v
from outils import consolider_branches as cb

NOW = datetime(2031, 3, 10, 12, tzinfo=timezone.utc)
iso = lambda h: (NOW + timedelta(hours=h)).isoformat()  # noqa: E731
NUM = "7000000000000000001"


def lien(n=NUM, compte="clipgamebybon4", www="www."):
    return f"https://{www}tiktok.com/@{compte}/video/{n}"


class Base(unittest.TestCase):
    def setUp(self):
        self.mode = dict(auto=True, source="studio", par="proprietaire", revision="R", le=iso(-1), comptes_exclus=[])
        self.dec = dict(statut="publie", campagne="C", chaine="@clipgamebybon4", publie_le=iso(-500), lien_verifie_le=iso(-490),
                        lien_tiktok=lien(), soumission_2424="A_SOUMETTRE")
        self.camp = dict(statut="REJOINTE", statut_site="en_cours", budget_restant=100, date_fin="2031-04-01", brief_complet=True)
        self.d = dict(clips=[dict(code="M1", id="1")], decisions={"1": self.dec}, campagnes={"campagnes": {"C": self.camp}},
                      publications={"publications": {}}, soumissions={},
                      reglages={"chaines": [{"nom": "@clipgamebybon4", "service": "tiktok"}, {"nom": "@clipsgamebybon1"}]})
        self.lot = [dict(code="M1", campagne="C", lien=lien())]
        self.cmd = []

    def auto(self):
        return s.candidats_auto(self.d, self.lot, self.cmd, self.mode, NOW.isoformat())


class ModeAuto(Base):
    def test_ancienne_video_encore_eligible(self):
        self.assertEqual(self.auto(), {"M1": "R"})
        self.assertEqual(len(s.eligibles(self.d["clips"], self.d["decisions"], {"C": self.camp}, {}, "2031-03-10")), 1)

    def test_ancienne_deja_soumise_ou_a_verifier(self):
        for st in ("SOUMISE", "A_VERIFIER"):
            pubs = {"publications": {lien(www=""): dict(lien=lien(www=""), campagne="C", statut=st)}}
            self.assertEqual(s.eligibles(self.d["clips"], self.d["decisions"], {"C": self.camp}, pubs, "2031-03-10"), [])

    def test_off_absent_abime_exclu(self):
        for m in (None, {}, [], dict(self.mode, auto=False), dict(self.mode, auto="true"), dict(self.mode, source="mac"),
                  dict(self.mode, comptes_exclus="x"), dict(self.mode, comptes_exclus=["@ClipGameByBon4"]), dict(self.mode, le=iso(1))):
            self.mode = m
            self.assertEqual(self.auto(), {}, m)

    def test_veto_du_proprietaire(self):
        for c, permis in ((dict(action="refuser_soumission_2424", codes=["M1"]), False),
                          (dict(action="reporter_soumission_2424", codes=["M1"], jusqu_au=iso(3)), False),
                          (dict(action="reporter_soumission_2424", codes=["M1"], jusqu_au=iso(-3)), True),
                          (dict(action="refuser_soumission_2424", codes=["M2"]), True)):
            self.cmd = [c]
            self.assertEqual(bool(self.auto()), permis, c)
        self.dec["opposition"] = True
        self.cmd = []
        self.assertEqual(self.auto(), {})

    def test_mauvais_compte_lien_modifie_video_absente(self):
        self.lot[0]["lien"] = lien(compte="clipsgamebybon1")
        self.assertEqual(self.auto(), {})
        self.lot[0]["lien"] = lien()
        self.dec["indisponible_le"] = iso(-1)
        self.assertEqual(self.auto(), {})

    def test_campagne_fermee_terminee_non_acceptee_epuisee(self):
        for ch in (dict(statut_site="terminee"), dict(statut="TERMINEE"), dict(statut="EN_ATTENTE_PARTICIPATION"), dict(budget_restant=0),
                   dict(date_fin="2031-03-09")):
            r = s.eligibles(self.d["clips"], self.d["decisions"], {"C": dict(self.camp, **ch)}, {}, "2031-03-10")
            self.assertEqual(r, [], ch)

    def test_reprise_progressive_et_jamais_apres_un_clic(self):
        def t(h, **k):
            return dict(lien=lien(www=""), le=iso(h), ok=False, erreur="page illisible", **k)
        for tent, permis in (([t(-1)], True), ([t(-20), t(-11)], False), ([t(-20), t(-13)], True),
                             ([t(-60), t(-40), t(-20)], False), ([t(-90, incertain=True)], False)):
            self.d["soumissions"] = {"tentatives": tent}
            self.assertEqual(bool(self.auto()), permis, tent)
        self.camp["date_fin"] = "2031-03-11"                    # clôture proche : pas d'attente, sauf clic incertain
        self.d["soumissions"] = {"tentatives": [t(-60), t(-40), t(-1)]}
        self.assertTrue(self.auto())
        self.d["soumissions"] = {"tentatives": [t(-1, incertain=True)]}
        self.assertFalse(self.auto())

    def test_autorisation_manuelle_expiree_non_renouvelee(self):
        it = dict(self.lot[0])
        c = dict(id="a", action="soumettre_2424", source="studio", par="proprietaire", codes=["M1"], selection={"M1": ["C", lien()]}, le=iso(-49))
        self.assertEqual(s._commandes_soumission([c], [it], set(), NOW), {})
        self.assertEqual(list(s._commandes_soumission([dict(c, le=iso(-47))], [it], set(), NOW)), ["M1"])

    def test_historique_des_tentatives_garde_tout(self):
        f = {"demande": s.construire_demande(self.lot, "2031-03-10", NOW.isoformat())}
        for r in (dict(erreur="panne"), dict(ok=True)):
            f = s.appliquer(f, [], {"C": self.camp}, "2031-03-10", NOW.isoformat(), lambda c, li, a: r, {"M1"}, {"M1": "R"})["fichier"]  # noqa: B023
        self.assertEqual([x["ok"] for x in f["tentatives"]], [False, True])
        f = s.appliquer(f, [], {"C": self.camp}, "2031-03-10", NOW.isoformat(), lambda c, li, a: self.fail("renvoi"), {"M1"}, {"M1": "R"})
        self.assertEqual(f["soumissions"], [])


class Urgence(unittest.TestCase):
    def test_cloture_et_vitesse_du_budget(self):
        rel = [dict(le=iso(-24), restant=200), dict(le=iso(0), restant=100)]
        u = v.urgence(dict(date_fin="2031-04-01", budget_releves=rel), NOW)
        self.assertAlmostEqual(u["budget_h"], 24)
        self.assertTrue(u["urgent"])
        self.assertFalse(v.urgence(dict(date_fin="2031-04-01", budget_releves=rel[:1]), NOW)["urgent"])
        self.assertEqual(v.urgence({}, NOW), dict(fin_h=None, budget_h=None, reste_h=None, urgent=False))


class Rapprochement(Base):
    def passer(self, pubs, revenus=None):
        return v.rapprocher(self.d["clips"], self.d["decisions"], {"publications": pubs}, {"C": self.camp}, revenus, NOW)

    def test_recue_sur_2424_absente_de_nos_decisions(self):
        pubs = {lien(www=""): dict(lien=lien(www=""), campagne="C", code=None, compte=None, statut="SOUMISE", soumise_le="2031-03-01")}
        r = self.passer(pubs)
        x = pubs[lien(www="")]
        self.assertEqual((x["code"], x["compte"], self.dec["soumission_2424"], self.dec["soumise_le"]),
                         ("M1", "@clipgamebybon4", "SOUMISE", "2031-03-01"))
        self.assertEqual(len(r["corrections"]), 3)
        self.assertEqual(self.passer(pubs), dict(corrections=[], divergences=[]))      # 2e passage : rien de nouveau

    def test_refus_du_proprietaire_jamais_ecrase(self):
        self.dec["soumission_2424"] = "REFUSEE"
        self.passer({lien(): dict(lien=lien(), campagne="C", code=None, statut="SOUMISE")})
        self.assertEqual(self.dec["soumission_2424"], "REFUSEE")

    def test_gandhi_deux_soumissions_absentes_du_registre(self):
        t = datetime(2031, 3, 1, 18, 9, 32, tzinfo=timezone.utc)
        n2 = str(int(t.timestamp()) << 32)
        self.d["clips"].append(dict(code="M2", id="2"))
        self.d["decisions"]["2"] = dict(statut="publie", campagne="C", chaine="@clipgamebybon4", lien_tiktok=lien("7000000000000000009", "clipsgamebybon1"),
                                        publie_le=iso(-400), buffer={"b": dict(chaine="@clipgamebybon4", prevu="2031-03-01T18:09:36+00:00")})
        self.camp.update(statut="TERMINEE", statut_site="terminee")
        r = self.passer({}, {"campagnes": {"C": {"videos": {NUM: {}, n2: {}}}}})
        self.assertEqual([x["genre"] for x in r["divergences"]].count("absente_du_registre"), 2)
        pubs = {lien(): dict(lien=lien(), campagne="C", code=None, statut="SOUMISE"), lien(n2): dict(lien=lien(n2), campagne="C", code=None, statut="SOUMISE")}
        r = self.passer(pubs)
        self.assertEqual(pubs[lien()]["code"], "M1")
        self.assertIsNone(pubs[lien(n2)]["code"])                                       # proposé, jamais deviné
        self.assertEqual([x["propose"] for x in r["divergences"] if x["genre"] == "soumise_inconnue"], ["M2"])

    def test_oubliee_perdue_lien_manquant_compte_different(self):
        genres = lambda: {x["genre"] for x in self.passer({})["divergences"]}  # noqa: E731
        self.assertEqual(genres(), {"oubliee"})
        self.dec["chaine"] = "@clipsgamebybon1"
        self.assertIn("compte_different", genres())
        self.camp["statut"] = "TERMINEE"
        self.assertIn("perdue", genres())
        self.dec.pop("lien_tiktok")
        self.assertEqual(genres(), {"lien_manquant"})
        self.dec["statut"] = "programmee"                       # chantier 1 : pas encore publiée
        self.assertEqual(genres(), set())

    def test_fichier_ecrit_seulement_si_changement(self):
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "data").mkdir()
            w = lambda n, x: (Path(t) / "data" / f"{n}.json").write_text(json.dumps(x))  # noqa: E731
            w("clips", self.d["clips"]); w("decisions", self.d["decisions"]); w("campagnes", {"campagnes": {"C": self.camp}})
            w("publications_2424", {"publications": {}})
            v.passer(t, NOW)
            f = Path(t) / "data" / "rapprochement_2424.json"
            avant = f.read_text()
            v.passer(t, NOW + timedelta(hours=3))
            self.assertEqual(f.read_text(), avant)

    def test_liens_publics(self):
        r = v.controler_liens(self.d["clips"], self.d["decisions"], {"C": self.camp}, NOW, lambda u: (None, None))
        self.assertEqual((r["inconnues"], "indisponible_le" in self.dec), (["M1"], False))
        v.controler_liens(self.d["clips"], self.d["decisions"], {"C": self.camp}, NOW, lambda u: (404, None))
        self.assertNotIn("indisponible_le", self.dec)                                  # une seule réponse ne suffit pas
        v.controler_liens(self.d["clips"], self.d["decisions"], {"C": self.camp}, NOW + timedelta(hours=3), lambda u: (404, None))
        self.assertIn("indisponible_le", self.dec)
        v.controler_liens(self.d["clips"], self.d["decisions"], {"C": self.camp}, NOW, lambda u: (200, "clipgamebybon4"))
        self.assertNotIn("indisponible_le", self.dec)
        self.assertIn("lien_controle_le", self.dec)

    def test_lien_sans_www_controle_avec_www(self):
        """31/12, vu en réel : TikTok refuse (400) l'adresse sans « www » d'une vidéo pourtant en ligne."""
        import io
        from unittest import mock
        vues = []

        def ouvrir(q, timeout=0):
            vues.append(q.full_url)
            r = mock.MagicMock(status=200)
            r.__enter__.return_value = r
            r.read.return_value = io.BytesIO(b'{"author_unique_id": "clipgamebybon4"}').read()
            return r
        with mock.patch("urllib.request.urlopen", ouvrir):
            for hote in ("tiktok.com", "m.tiktok.com", "www.tiktok.com"):
                self.assertEqual(v._oembed(f"https://{hote}/@clipgamebybon4/video/7"), (200, "clipgamebybon4"))
        self.assertEqual(len(set(vues)), 1)
        self.assertIn("https%3A%2F%2Fwww.tiktok.com%2F", vues[0])


class Performances(unittest.TestCase):
    def test_vues_24h_48h_7j_sans_toucher_aux_horaires(self):
        def rel(www, hs):
            return {"releves": [dict(lien=lien(www=www), le=(NOW + timedelta(hours=h)).isoformat().replace("+00:00", "Z"), vues=h * 10) for h in hs]}
        tout = cb.stats(rel("", range(8, 100, 8)), [rel("www.", range(8, 200, 8)), rel("", [24])])
        self.assertEqual(len(tout["releves"]), 24)                                     # union, aucun doublon www / sans www
        clips = [dict(id="M1", code="M1", duree=40)]
        dec = {"M1": dict(lien_tiktok=lien(www=""), publie_le=NOW.isoformat(), chaine="@clipgamebybon4")}
        r = pf.calculer(clips, dec, tout, {"publications": {lien(): dict(campagne="C")}}, {})
        self.assertEqual([r["videos"]["M1"]["ages"][a]["vues"] for a in ("24h", "48h", "7j")], [240, 480, 1680])
        self.assertNotIn("heures", r["preferences"])

    def test_agence_ne_lit_plus_les_horaires_des_statistiques(self):
        self.assertNotIn('out["heures"]', Path(pf.__file__).read_text(encoding="utf-8"))


class Consolidation(unittest.TestCase):
    def test_publications_par_numero(self):
        a, b = lien(), lien(www="")
        base = {"publications": {a: dict(lien=a, campagne="C", code="M1", statut="A_VERIFIER", derniere_verification="1", historique=[{"le": "1"}])}}
        br = {"publications": {b: dict(lien=b, campagne="C", code=None, statut="SOUMISE", statut_site="Suivie", derniere_verification="2", historique=[{"le": "2"}])},
              "lectures": {"C": {"le": "2"}}}
        r = cb.publications(base, [br])
        self.assertEqual(list(r["publications"]), [a])
        x = r["publications"][a]
        self.assertEqual((x["statut"], x["code"], len(x["historique"]), r["lectures"]["C"]["le"]), ("SOUMISE", "M1", 2, "2"))
        self.assertEqual(cb.publications(r, [base])["publications"][a]["statut"], "SOUMISE")   # jamais de retour en arrière

    def test_gains_sans_double_comptage(self):
        x = {"maj": "2", "campagnes": {"C": {"lu_le": "2", "total": 9}}, "releves": [{"le": "1", "campagne": "C", "compte": "@a", "centimes": 12},
                                                                                       {"le": "2", "campagne": "C", "compte": "@a", "centimes": 9}]}
        r = cb.revenus(x, [x, x])
        self.assertEqual((r["campagnes"]["C"]["total"], [y["centimes"] for y in r["releves"]]), (9, [12, 9]))   # baisse gardée

    def test_stats_absentes_partout(self):
        self.assertIsNone(cb.stats(None, []))


if __name__ == "__main__":
    unittest.main()
