"""02/01 — Une lecture du site qui échoue (page illisible, panne, session expirée, offre disparue de la liste) ne
provoque AUCUNE décision automatique : ni arrêt de campagne, ni annulation dans Buffer, ni participation, ni
changement de statut ou de budget. Après un échec, le fichier des campagnes reste tel qu'à la dernière lecture
réussie (prouvé côté lecture par outils/2424/tests/lecture-echouee.test.js) : ces tests partent de cet état figé.
Données fictives, aucun réseau."""
import copy
import unittest
from datetime import datetime, timedelta, timezone

from musique import agence

T = datetime(2027, 1, 2, 1, 0, tzinfo=timezone.utc)
ARTISTES = {"artistea": {"cle": "artistea", "nom": "ArtisteA", "accord": True}}


def iso(heures_avant: float) -> str:
    return (T - timedelta(hours=heures_avant)).isoformat(timespec="seconds")


def camp(**k):
    c = {"titre": "ARTISTEA - MINUIT", "artiste_ou_streamer": "ArtisteA", "statut": "DECOUVERTE", "statut_site": "offre",
         "brief": "Clipping libre.", "brief_complet": True, "plateformes": ["TikTok"],
         "remuneration": {"type": "vues", "montant": 0.5, "pour_vues": 1000}, "budget_total": 1000,
         "budget_restant": 800, "pourcentage_utilise": 20, "date_fin": "2027-01-20", "derniere_verification": iso(0.2)}
    c.update(k)
    return c


def cfg(**a):
    return {"fuseau": "Europe/Paris", "artistes": [copy.deepcopy(ARTISTES["artistea"])], "agence": a,
            "chaines": [{"nom": "@compte1", "actif": True, "par_jour": 4}]}


def ev(c, **crit):
    return agence.evaluer(c, {**agence.regl({})["criteres"], **crit}, ARTISTES, T)


def programmee(cid="c"):
    clips = [{"id": "id1", "code": "M9001", "artiste": "artistea", "titre_son": "Minuit", "duree": 25}]
    dec = {"id1": {"statut": "approuve", "campagne": cid, "compte": "@compte1",
                   "buffer": {"b1": {"post": "p1", "prevu": (T + timedelta(hours=5)).isoformat()}}}}
    return clips, dec


class OffreJamaisLueEnDetail(unittest.TestCase):
    """Cas réel du 02/01 : offre « payée à la vidéo » dont le détail échoue à chaque passage (PAGE_CHANGEE)."""

    FICHE = dict(statut="DECOUVERTE", brief="", brief_complet=None, plateformes=[], budget_restant=202,
                 budget_total=300, pourcentage_utilise=33, remuneration={"type": "video", "montant": 1, "seuil_vues": 500})

    def test_reste_a_examiner(self):
        e = ev(camp(**self.FICHE))
        self.assertEqual(e["decision"], "A_EXAMINER")
        self.assertIn("brief pas encore lu en entier", e["motifs"])

    def test_meme_lue_en_entier_une_offre_a_la_video_n_est_pas_rejointe_seule(self):
        e = ev(camp(**{**self.FICHE, "brief": "Clipping libre.", "brief_complet": True, "plateformes": ["TikTok"]}))
        self.assertEqual(e["decision"], "A_EXAMINER")
        self.assertIn("rémunération illisible", e["motifs"])

    def test_cycle_complet_aucune_ecriture_sur_la_fiche(self):
        camps = {"o": camp(**self.FICHE)}
        avant = copy.deepcopy(camps)
        res = agence.cycle(cfg(actif=True, participation_auto=True, production_auto=True), camps, [], {}, {}, [], T,
                           ecrire=True)
        self.assertEqual(camps, avant, "ni statut, ni autorisation, ni budget modifiés")
        self.assertEqual((res["participer"], res["arreter"], res["produire"]), ([], [], []))
        self.assertEqual(res["a_examiner"], ["o"])


class LectureEnPanne(unittest.TestCase):
    """Les lectures s'arrêtent (page changée, panne, session expirée) : les fiches gardent leurs dernières valeurs."""

    def test_campagne_rejointe_jamais_arretee_par_une_lecture_ancienne(self):
        for h in (0.2, 9, 30, 24 * 10):
            c = camp(statut="REJOINTE", statut_site="en_cours", derniere_verification=iso(h))
            self.assertEqual(ev(c)["decision"], "PRODUIRE", f"lecture vieille de {h} h")
            self.assertEqual(agence.fin_campagne(c, None, T), ("", ""))
        for brut in (None, "", "pas une date"):
            c = camp(statut="REJOINTE", statut_site="en_cours", derniere_verification=brut)
            self.assertEqual(ev(c)["decision"], "PRODUIRE")
            self.assertEqual(agence.fin_campagne(c, None, T), ("", ""))

    def test_valeurs_non_lues_ne_sont_ni_zero_ni_une_fin(self):
        # page coupée : budget, pourcentage, statut du site ou date absents (null / « inconnu »)
        for manque in (dict(budget_restant=None), dict(pourcentage_utilise=None), dict(statut_site="inconnu"),
                       dict(statut_site=None), dict(date_fin=None), dict(budget_restant=None, pourcentage_utilise=None,
                                                                            statut_site="inconnu", date_fin=None)):
            c = camp(statut="REJOINTE", **manque)
            self.assertEqual(ev(c)["decision"], "PRODUIRE", manque)
            self.assertEqual(agence.fin_campagne(c, [], T), ("", ""), manque)
            o = camp(**manque)
            self.assertNotIn(ev(o)["decision"], ("ARRETER", "IGNORER"), manque)

    def test_aucune_annulation_buffer_sans_lecture_fraiche_et_reussie(self):
        clips, dec = programmee()
        # campagne en cours, lecture en panne depuis des jours : rien à annuler, rien à signaler
        c = camp(statut="REJOINTE", statut_site="en_cours", derniere_verification=iso(72))
        self.assertEqual(agence.buffer_fin_campagne(clips, dec, {"c": c}, T, {}), [])
        self.assertEqual(agence.buffer_a_annuler(clips, dec, {"c": c}, T, {}), [])
        # budget lu à 0 une seule fois, puis plus aucune lecture réussie : un doute signalé, jamais « certain »
        for h in (0.2, 9, 72):
            z = camp(statut="REJOINTE", statut_site="en_cours", budget_restant=0, pourcentage_utilise=100,
                     derniere_verification=iso(h))
            lectures = {"c": [{"le": iso(20), "budget": 300, "site": "en_cours"}, {"le": z["derniere_verification"], "budget": 0, "site": "en_cours"}]}
            out = agence.buffer_fin_campagne(clips, dec, {"c": z}, T, lectures)
            self.assertEqual([x["certain"] for x in out], [False], f"lecture vieille de {h} h")
        # fin « officielle » mais lecture trop ancienne ou illisible : doute seulement
        for brut in (iso(agence.LECTURE_MAX_H + 1), None, "pas une date"):
            t = camp(statut="TERMINEE", statut_site="terminee", derniere_verification=brut)
            self.assertEqual(agence.fin_campagne(t, None, T)[0], "doute")
            self.assertEqual([x["certain"] for x in agence.buffer_fin_campagne(clips, dec, {"c": t}, T, {})], [False])

    def test_campagne_inconnue_ou_fiche_vide_aucune_annulation(self):
        clips, dec = programmee("absente")
        self.assertEqual(agence.buffer_fin_campagne(clips, dec, {}, T, {}), [])
        self.assertEqual(agence.buffer_fin_campagne(clips, dec, {"absente": {}}, T, {}), [])

    def test_budget_a_zero_apres_un_budget_plein_attend_une_confirmation(self):
        memoire = {}
        plein = camp(statut="REJOINTE", statut_site="en_cours", derniere_verification=iso(8))
        agence.budget_confirme(plein, "c", memoire, T)
        zero = camp(statut="REJOINTE", statut_site="en_cours", budget_restant=0, pourcentage_utilise=100)
        c2 = agence.budget_confirme(zero, "c", memoire, T)
        self.assertIsNone(c2["budget_restant"])
        self.assertIn("à confirmer", c2["budget_a_confirmer"])
        self.assertNotEqual(ev(c2)["decision"], "ARRETER")


class ParticipationSurLectureAncienne(unittest.TestCase):
    """Offre qui remplissait tous les critères, mais que le site n'a plus confirmée (panne ou disparue de la liste)."""

    def test_offre_fraiche_rejointe_offre_figee_mise_de_cote(self):
        self.assertEqual(ev(camp())["decision"], "PARTICIPER")
        self.assertEqual(ev(camp(derniere_verification=iso(11)))["decision"], "PARTICIPER")
        for brut in (iso(13), iso(24 * 6), "pas une date", ""):
            e = ev(camp(derniere_verification=brut))
            self.assertEqual(e["decision"], "A_EXAMINER", brut)
            self.assertTrue(any("lecture" in m for m in e["motifs"]), e["motifs"])

    def test_seuil_reglable_et_fiche_sans_champ_non_concernee(self):
        self.assertEqual(ev(camp(derniere_verification=iso(7)), lecture_max_heures=6)["decision"], "A_EXAMINER")
        sans = camp()
        del sans["derniere_verification"]
        self.assertEqual(agence.lecture_ancienne(sans, {}, T), "")

    def test_cycle_aucune_autorisation_ecrite_pour_une_offre_figee(self):
        camps = {"fraiche": camp(), "figee": camp(derniere_verification=iso(40))}
        agence.cycle(cfg(actif=True, participation_auto=True), camps, [], {}, {}, [], T, ecrire=True)
        self.assertEqual(camps["fraiche"]["statut"], "EN_ATTENTE_PARTICIPATION")
        self.assertEqual(camps["figee"]["statut"], "DECOUVERTE")
        self.assertIsNone(camps["figee"].get("autorisation_participation"))


if __name__ == "__main__":
    unittest.main()
