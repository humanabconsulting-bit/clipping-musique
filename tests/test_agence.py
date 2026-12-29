"""Chef d'agence : décisions sur les campagnes, file de production, comptes, validation par exception, pauses et
commandes du centre de contrôle. Données fictives, aucun réseau, rien de lancé."""
import copy
import unittest
from datetime import datetime, timedelta, timezone

from musique import agence

MAINTENANT = datetime(2026, 12, 23, 18, 0, tzinfo=timezone.utc)
ARTISTES = [{"cle": "artistea", "nom": "ArtisteA", "accord": True}, {"cle": "artisteb", "nom": "ArtisteB", "accord": True},
            {"cle": "sansaccord", "nom": "Sans Accord", "accord": False}]


def campagne(titre, artiste, **k):
    c = {"titre": titre, "artiste_ou_streamer": artiste, "statut": "DECOUVERTE", "brief": "", "brief_complet": True,
         "plateformes": ["TikTok"], "remuneration": {"type": "vues", "montant": 0.5, "pour_vues": 1000},
         "budget_restant": 800, "pourcentage_utilise": 20, "date_fin": "2027-01-10"}
    c.update(k)
    return c


def cfg(**agence_):
    return {"fuseau": "Europe/Paris", "artistes": copy.deepcopy(ARTISTES), "agence": agence_,
            "chaines": [{"nom": "@compte1", "actif": True, "par_jour": 4}, {"nom": "@compte2", "actif": True, "par_jour": 4}]}


def clip(code, artiste="artistea", titre="Minuit", **k):
    c = {"id": f"id{code}", "code": code, "artiste": artiste, "titre_son": titre, "duree": 25,
         "video": {"type": "release"}}
    c.update(k)
    return c


class Campagnes(unittest.TestCase):
    def ev(self, c):
        return agence.evaluer(c, agence.regl({})["criteres"], {a["cle"]: a for a in ARTISTES}, MAINTENANT)

    def test_decisions(self):
        self.assertEqual(self.ev(campagne("ARTISTEA FT INVITE - MINUIT", "ArtisteA ft Invite",
                                          brief="Clipping libre mais fake react interdit."))["decision"], "PARTICIPER")
        self.assertEqual(self.ev(campagne("X", "ArtisteA", date_fin="2026-12-01"))["decision"], "ARRETER")
        self.assertEqual(self.ev(campagne("X", "ArtisteA", budget_restant=0))["decision"], "ARRETER")
        self.assertEqual(self.ev(campagne("X", "ArtisteA", statut_site="Terminée"))["decision"], "ARRETER")
        # 29/12 : budget restant strictement positif suffit (plus de seuil 50 / 100 €, ni plafond 90 %)
        self.assertEqual(self.ev(campagne("X", "ArtisteA", budget_restant=50))["decision"], "PARTICIPER")
        self.assertEqual(self.ev(campagne("X", "ArtisteA", budget_restant=0.5))["decision"], "PARTICIPER")
        self.assertEqual(self.ev(campagne("X", "ArtisteA", plateformes=["YouTube"]))["decision"], "IGNORER")
        self.assertEqual(self.ev(campagne("X", "ArtisteA", brief="Exclusivité de 6 mois exigée"))["decision"], "IGNORER")
        self.assertEqual(self.ev(campagne("X", "Inconnu"))["decision"], "A_EXAMINER")
        self.assertEqual(self.ev(campagne("X", "Sans Accord"))["decision"], "A_EXAMINER")
        self.assertEqual(self.ev(campagne("X", "ArtisteA", brief="Faites un challenge danse"))["decision"], "A_EXAMINER")
        self.assertEqual(self.ev(campagne("X", "ArtisteA", brief_complet=False))["decision"], "A_EXAMINER")
        self.assertEqual(self.ev(campagne("X", "ArtisteA", remuneration={}))["decision"], "A_EXAMINER")
        self.assertEqual(self.ev(campagne("X", "ArtisteB ft Invite", statut="REJOINTE"))["decision"], "PRODUIRE")

    def test_interdit_est_une_contrainte(self):
        ev = self.ev(campagne("X", "ArtisteA", brief="Pas de fake react. Propos dégradants interdits."))
        self.assertEqual(ev["decision"], "PARTICIPER")
        self.assertTrue(ev["contraintes"])

    def test_ancienne_campagne_jamais_abandonnee(self):
        """Une nouvelle offre mieux payée ne retire pas la production d'une campagne déjà rejointe."""
        camps = {"ancienne": campagne("ARTISTEB - COLOMBE", "ArtisteB", statut="REJOINTE", budget_restant=200),
                 "nouvelle": campagne("ARTISTEA - ETOILE", "ArtisteA", statut="REJOINTE", budget_restant=5000,
                                      remuneration={"type": "vues", "montant": 2, "pour_vues": 1000})}
        res = agence.cycle(cfg(), camps, [], {}, {}, ["artisteb_colombe.mp3", "artistea_etoile.mp3"], MAINTENANT)
        self.assertEqual({j["campagne"] for j in res["montages"]}, {"ancienne", "nouvelle"})
        self.assertEqual(res["montages"][0]["campagne"], "nouvelle", "la mieux payée passe d'abord")


class Production(unittest.TestCase):
    def test_variantes_stock_et_son_manquant(self):
        camps = {"a": campagne("ARTISTEA - MINUIT", "ArtisteA", statut="REJOINTE"),
                 "b": campagne("ARTISTEB - COLOMBE", "ArtisteB", statut="REJOINTE")}
        # a : 4 variantes au départ ; b : son absent → signalée, sans bloquer a
        res = agence.cycle(cfg(), camps, [], {}, {}, ["artistea_minuit.mp3"], MAINTENANT)
        self.assertEqual([(j["campagne"], j["nb"]) for j in res["montages"]], [("a", 4)])
        self.assertEqual(res["evaluations"]["b"]["bloque"], "son manquant")
        # 4 faites dont 3 publiées → stock prêt de 1 < 2 → 1 de plus
        clips = [clip(f"M{i}") for i in range(4)]
        dec = {f"idM{i}": {"statut": "publie", "buffer": {"x": {}}} for i in range(3)}
        res = agence.cycle(cfg(), camps, clips, dec, {}, ["artistea_minuit.mp3"], MAINTENANT)
        self.assertEqual([(j["campagne"], j["nb"]) for j in res["montages"]], [("a", 1)])
        # une vidéo refusée ne compte pas comme variante
        dec2 = {"idM0": {"statut": "rejete"}}
        res = agence.cycle(cfg(), camps, clips, dec2, {}, ["artistea_minuit.mp3"], MAINTENANT)
        self.assertEqual(res["montages"][0]["nb"], 1)
        # titre avec invité : « Colombe (feat. Invite) » = « COLOMBE »
        self.assertEqual(agence.trouver_son(["artisteb_colombe-feat-invite.mp4", "artisteb_colombe.mp3"], "artisteb", "COLOMBE"),
                         "artisteb_colombe.mp3")

    def test_montages_differents(self):
        self.assertNotEqual(agence.options_variantes(0, []), agence.options_variantes(1, []))

    def test_montage_rate_ne_bloque_pas(self):
        camps = {"a": campagne("ARTISTEA - MINUIT", "ArtisteA", statut="REJOINTE"),
                 "b": campagne("ARTISTEB - COLOMBE", "ArtisteB", statut="REJOINTE")}
        lances = []

        def lancer(j):
            if j["campagne"] == "a":
                raise RuntimeError("workflow en panne")
            lances.append(j["campagne"])
        etat = {}
        res = agence.cycle(cfg(actif=True, production_auto=True), camps, [], {}, etat,
                           ["artistea_minuit.mp3", "artisteb_colombe.mp3"], MAINTENANT, ecrire=True, lancer_montage=lancer)
        self.assertEqual(lances, ["b"])
        self.assertTrue(any("montage a" in e for e in res["erreurs"]))
        self.assertIn("b", etat["en_cours"])
        self.assertNotIn("a", etat["en_cours"], "relancé au prochain passage")
        # au passage suivant (moins de 3 h), b n'est pas relancée en double
        res = agence.cycle(cfg(), camps, [], {}, etat, ["artistea_minuit.mp3", "artisteb_colombe.mp3"],
                           MAINTENANT + timedelta(hours=1))
        self.assertEqual([j["campagne"] for j in res["montages"]], ["a"])


class Comptes(unittest.TestCase):
    def test_capacite_et_diversite(self):
        a = agence.regl({})
        tz = agence.ZoneInfo("Europe/Paris")
        jour = MAINTENANT.date()
        quand = MAINTENANT.isoformat()
        chaines = cfg()["chaines"]
        dec = {f"x{i}": {"chaine": "@compte1", "prevu_le": quand, "son": f"autre/{i}"} for i in range(4)}
        self.assertEqual(agence.choisir_compte(clip("M1"), chaines, dec, "a", jour, tz, a), "@compte2", "compte1 plein")
        dec = {"x": {"chaine": "@compte2", "prevu_le": quand, "son": "artistea/Minuit"}}
        self.assertEqual(agence.choisir_compte(clip("M1"), chaines, dec, "a", jour, tz, a), "@compte1",
                         "jamais deux fois le même son le même jour sur un compte")
        a["comptes_en_pause"] = ["@compte1"]
        self.assertIsNone(agence.choisir_compte(clip("M1"), chaines, dec, "a", jour, tz, a))


class ValidationParException(unittest.TestCase):
    def setUp(self):
        self.clips = [clip("M1"), clip("M2"), clip("M3", artiste="sansaccord"), clip("M4", nudite_doute=True)]
        self.dec = {c["id"]: {"notifie_le": (MAINTENANT - timedelta(hours=3)).isoformat()} for c in self.clips}

    def test_desactivee_par_defaut(self):
        self.assertEqual(agence.approuver_par_exception(self.clips, self.dec, cfg(), MAINTENANT), [])

    def test_regles(self):
        c = cfg(validation_par_exception={"actif": True, "delai_opposition_heures": 2})
        self.dec["idM2"]["opposition"] = True
        ok = agence.approuver_par_exception(self.clips, self.dec, c, MAINTENANT)
        self.assertEqual(ok, ["M1"], "M2 refusée, M3 sans accord, M4 nudité à vérifier → bloquées")
        self.assertEqual(self.dec["idM1"]["approuve_par"], "exception")
        self.assertTrue(self.dec["idM3"]["bloque"])

    def test_delai_et_notification(self):
        c = cfg(validation_par_exception={"actif": True, "delai_opposition_heures": 2})
        self.dec["idM1"]["notifie_le"] = (MAINTENANT - timedelta(minutes=90)).isoformat()
        del self.dec["idM2"]["notifie_le"]          # notification non délivrée
        self.assertEqual(agence.approuver_par_exception(self.clips, self.dec, c, MAINTENANT), [])

    def test_pause_generale(self):
        c = cfg(validation_par_exception={"actif": True})
        cmds = [{"id": "1", "action": "pause"}]
        c["agence"]["pause"] = agence.regl(c, cmds)["pause"]
        self.assertEqual(agence.approuver_par_exception(self.clips, self.dec, c, MAINTENANT), [])

    def test_notification(self):
        dec = {}
        txt = agence.notification(self.clips, dec, cfg(), {}, {})
        self.assertIn("M1", txt)
        self.assertIn("restera bloquée", txt)
        self.assertEqual(agence.noter_notifiees(["M1", "M2"], self.clips, dec, MAINTENANT.isoformat()), 2)
        self.assertNotIn("M1", agence.notification(self.clips, dec, cfg(), {}, {}))


class Commandes(unittest.TestCase):
    def test_pauses(self):
        cmds = [{"action": "pause"}, {"action": "pause_campagne", "cible": "a"}, {"action": "pause_compte", "cible": "@c"},
                {"action": "reprise"}, {"action": "reprise_campagne", "cible": "a"}]
        p = agence.pauses(cmds)
        self.assertEqual((p["generale"], p["campagnes"], p["comptes"]), (False, set(), {"@c"}))
        self.assertEqual(agence.regl({}, cmds)["comptes_en_pause"], ["@c"])

    def test_refus_annulation_une_seule_fois(self):
        clips = [clip("M1"), clip("M2"), clip("M3")]
        dec = {"idM1": {"buffer": {"b": {"post": "p1"}}}, "idM3": {"statut": "rejete"}}
        cmds = [{"id": "c1", "action": "refuser", "cible": "M1", "raison": "paroles fausses"},
                {"id": "c2", "action": "approuver", "cible": "M2"},
                {"id": "c3", "action": "approuver", "cible": "M3"}]
        deja = set()
        self.assertEqual(agence.appliquer_commandes(cmds, clips, dec, deja), ["M1"])
        self.assertEqual((dec["idM1"]["statut"], dec["idM2"]["statut"], dec["idM3"]["statut"]),
                         ("rejete", "approuve", "rejete"))
        self.assertEqual(agence.appliquer_commandes(cmds, clips, dec, deja), [], "jamais appliquées deux fois")


class Cycle(unittest.TestCase):
    def test_simulation_n_ecrit_rien(self):
        camps = {"n": campagne("ARTISTEA - ETOILE", "ArtisteA")}
        avant = copy.deepcopy(camps)
        etat, dec = {}, {}
        res = agence.cycle(cfg(actif=True, participation_auto=True), camps, [], dec, etat, [], MAINTENANT)
        self.assertEqual(res["participer"], ["n"])
        self.assertEqual((camps, etat, dec), (avant, {}, {}))

    def test_participation_auto_couverte(self):
        camps = {"n": campagne("ARTISTEA - ETOILE", "ArtisteA"), "m": campagne("X", "Inconnu")}
        agence.cycle(cfg(actif=True, participation_auto=True), camps, [], {}, {}, [], MAINTENANT, ecrire=True)
        self.assertEqual(camps["n"]["statut"], "EN_ATTENTE_PARTICIPATION")
        self.assertEqual(camps["n"]["autorisation_participation"]["par"], "proprietaire")
        self.assertEqual(camps["m"]["statut"], "DECOUVERTE", "cas ambigu : jamais rejoint seul")
        # interrupteur coupé → rien
        camps = {"n": campagne("ARTISTEA - ETOILE", "ArtisteA")}
        agence.cycle(cfg(actif=True), camps, [], {}, {}, [], MAINTENANT, ecrire=True)
        self.assertEqual(camps["n"]["statut"], "DECOUVERTE")

    def test_participation_auto_limite_par_jour(self):
        camps = {k: campagne(f"ARTISTEA - TITRE{k}", "ArtisteA", budget_restant=200 + i * 100)
                 for i, k in enumerate("abc")}
        # 2 comptes x 4 = 8 places, 0 campagne en production → les 3 candidates passent
        r = agence.cycle(cfg(actif=True, participation_auto=True), camps, [], {}, {}, [], MAINTENANT, ecrire=True)
        self.assertEqual(r["limite_participations"]["limite"], 3)
        # comptes presque pleins : 1 compte x 2 publications, 2 campagnes rejointes qui produisent → 0 place
        c2 = cfg(actif=True, participation_auto=True)
        c2["chaines"] = [{"nom": "@compte1", "actif": True, "par_jour": 2}]
        camps = {k: campagne(f"ARTISTEA - TITRE{k}", "ArtisteA", budget_restant=200 + i * 100)
                 for i, k in enumerate("abc")}
        camps.update({f"r{i}": campagne(f"ARTISTEA - EN COURS{i}", "ArtisteA", statut="REJOINTE", budget_restant=5000,
                                        remuneration={"type": "vues", "montant": 2, "pour_vues": 1000}) for i in (1, 2)})
        r = agence.cycle(c2, camps, [], {}, {}, ["artistea_en-cours1.mp3", "artistea_en-cours2.mp3"], MAINTENANT,
                         ecrire=True)
        self.assertEqual(r["limite_participations"]["limite"], 0)
        self.assertEqual(camps["c"]["statut"], "DECOUVERTE", "comptes pleins : on attend")

    def test_campagne_illisible_ne_bloque_pas(self):
        camps = {"casse": {"titre": None, "remuneration": "n'importe quoi", "date_fin": 12},
                 "ok": campagne("ARTISTEA - MINUIT", "ArtisteA", statut="REJOINTE")}
        res = agence.cycle(cfg(), camps, [], {}, {}, ["artistea_minuit.mp3"], MAINTENANT)
        self.assertIn("casse", res["a_examiner"])
        self.assertEqual([j["campagne"] for j in res["montages"]], ["ok"])


class ArtisteAuto(unittest.TestCase):
    def test_accord_general(self):
        from musique import agence as ag
        c = {"titre": "ARTISTEA FT INVITEB - COLOMBE"}
        self.assertIsNone(ag.artiste_auto(c, {}))
        a = ag.artiste_auto(c, {"tous": True})
        self.assertEqual((a["cle"], a["nom"], a["accord"]), ("artistea", "Artistea", True))


class AlbumStock(unittest.TestCase):
    def test_volume_atteint_stock_entretenu(self):
        """Album dont le volume initial est atteint : un montage est relancé quand le stock de prêtes est bas."""
        from musique import agence as ag
        from unittest import mock
        c = campagne("ARTISTEA - ALBUM COLOMBE", "ArtisteA", statut="REJOINTE")
        c["type"] = "album"
        c["brief"] = "Promotion de l'album Colombe."
        clips = [{"id": f"x{i}", "code": f"M{i}", "artiste": "artistea", "titre_son": "minuit"} for i in range(30)]
        dec = {f"x{i}": {"statut": "publie"} for i in range(30)}
        with mock.patch.object(ag.strategie, "type_campagne", return_value={"type": "album", "indice": "t", "featuring": False}):
            res = ag.cycle(cfg(), {"c": c}, clips, dec, {}, ["artistea_minuit.mp3"], MAINTENANT,
                           tracklist=lambda *_: ["Minuit"], banque={"banque-artistea": {f"v{i}.mp4": {"largeur": 1080, "hauteur": 1920} for i in range(3)}})
        self.assertTrue(res["montages"], res["evaluations"]["c"] if "evaluations" in res else res)
        self.assertEqual(res["montages"][0]["nb"], 2)


class VideoDeBase(unittest.TestCase):
    def test_plus_longue_puis_moins_utilisee(self):
        from musique import agence as ag
        med = {"medias": {
            "a": {"campagnes": ["c"], "artiste": "x", "type": "tiktok", "duree": 10, "emplacements": ["release:entrees/x_court.mp4"]},
            "b": {"campagnes": ["c"], "artiste": "x", "type": "tiktok", "duree": 18, "emplacements": ["release:entrees/x_long.mp4"]},
            "i": {"campagnes": ["c"], "artiste": "x", "type": "interview", "duree": 40, "emplacements": ["release:entrees/x_itw.mp4"]}}}
        self.assertFalse(ag.video_de_campagne(med, "c", "x"))
        for fiche in med["medias"].values():
            fiche.update(qualite={"audio": True, "video": True, "ok": True},
                         statut="QUALITE_VERIFIEE", autorisation="campagne")
        self.assertEqual(ag.video_de_campagne(med, "c", "x"), "x_long.mp4")
        self.assertEqual(ag.video_de_campagne(med, "c", "x", deja={"x_long.mp4": 1}), "x_court.mp4")
        # une source dont une vidéo a été bloquée (nudité) n'est plus reprise, même si elle est la moins utilisée
        self.assertEqual(ag.video_de_campagne(med, "c", "x", exclues={"x_long.mp4"}), "x_court.mp4")
        self.assertFalse(ag.video_de_campagne(med, "c", "x", exclues={"x_long.mp4", "x_court.mp4"}))


class SansFichier(unittest.TestCase):
    def test_pretes_sans_fichier_ne_comptent_pas(self):
        from musique import agence as ag
        self.assertEqual(ag.etat_clip({"id": "a", "fichier": "a.mp4", "video": None}, {}), "sans_fichier")
        self.assertEqual(ag.etat_clip({"id": "a", "video": {"type": "release"}}, {}), "prete")
        self.assertEqual(ag.etat_clip({"id": "a", "fichier": "a.mp4"}, {"a": {"statut": "manuel"}}), "publiee")
        self.assertEqual(ag.etat_clip({"id": "a"}, {}), "prete")       # anciens tests sans champ video


if __name__ == "__main__":
    unittest.main()


def test_identifiant_demande_unique_par_variante():
    from musique import agence
    j = {"campagne": "c1", "titre": "DAY-DATE", "compte": "@a", "deja": 0, "nb": 1, "options": "--tags nuit,ville"}
    a = agence.identifiant_demande(j)
    assert a == agence.identifiant_demande(dict(j))                       # demande identique : même identifiant
    assert a != agence.identifiant_demande(dict(j, deja=1))               # autre variante
    assert a != agence.identifiant_demande(dict(j, compte="@b"))          # autre compte
    assert a != agence.identifiant_demande(dict(j, version=2))            # nouvelle version
    assert agence.identifiant_demande(dict(j, nb=3)).startswith("v1-3-")
