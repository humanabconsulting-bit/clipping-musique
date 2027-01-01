"""Contrôle préalable en trois niveaux avant tout montage (02/01/2027). Données inventées ; aucun réseau, aucun montage."""
import unittest
from datetime import datetime, timezone

from musique import agence, avant_montage as am, morceaux, validation

R = validation.reglage({}, None, {})
NOW = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
PISTE = {"campagne": "c1", "compte": "@un", "artiste": "solo", "titre": "Lampadaire", "texte": "tout"}


def faits(**remplace):
    f = {"audio": {"present": True, "duree": 180.0}, "visuels": {"extraits": 40}, "ouverture": {"exigee": True, "restantes": 5},
         "brief": {"exige": "refrain", "couvre": True}, "paroles": {"statut": "proprietaire", "cherchees": True},
         "synchro": {"accord": 0.9}, "repetitions": {}, "campagne": {"budget_restant": 500.0, "fin_dans_heures": 400}}
    f.update(remplace)
    return f


class TroisNiveaux(unittest.TestCase):
    def test_vert(self):
        c = am.controle_prealable(PISTE, faits(), R)
        self.assertEqual((c["niveau"], c["motifs"], c["incertitudes"], c["resolutions"], c["cause"]), ("vert", [], [], [], ""))
        self.assertEqual([x["nom"] for x in c["controles"]],
                         ["audio", "visuels", "ouverture", "passage", "paroles", "synchronisation", "repetitions", "campagne"])
        self.assertTrue(all(x["etat"] == am.OK for x in c["controles"]))
        self.assertEqual(c["piste"], {"campagne": "c1", "compte": "@un", "artiste": "solo", "titre": "Lampadaire"})

    def test_rouges(self):
        cas = {
            "audio": [{"audio": {"present": False}}, {"audio": {"present": True, "duree": 0}}, {"audio": {"present": True, "lisible": False}}],
            "visuels": [{"visuels": {"extraits": 2}}, {"visuels": {"extraits": 9, "minimum": 10}}],
            "ouverture": [{"ouverture": {"exigee": True, "restantes": 0}}],
            "passage": [{"brief": {"exige": "refrain", "couvre": False}}],
            "paroles": [{"paroles": {"statut": "ecoute_seule"}}, {"paroles": {"statut": "absentes", "cherchees": True}},
                        {"paroles": {"statut": "proprietaire", "suspendu": True, "motif": "x"}}],
            "synchronisation": [{"synchro": {"accord": R["accord_min"] - 0.01}}],
            "repetitions": [{"repetitions": {"meme_jour_autre_compte": True}}],
            "campagne": [{"campagne": {"terminee": True, "motif": "budget épuisé"}}, {"campagne": {"fin_dans_heures": -3}}],
        }
        for nom, lot in cas.items():
            for x in lot:
                piste = dict(PISTE, passage={"impose": True}) if nom == "repetitions" else PISTE
                c = am.controle_prealable(piste, faits(**x), R)
                self.assertEqual(c["niveau"], "rouge", x)
                self.assertEqual([k["nom"] for k in c["controles"] if k["etat"] == am.MANQUANT], [nom], x)
                self.assertTrue(c["motifs"] and c["resolutions"] and c["cause"], x)
                self.assertEqual(c["portee"], "piste")

    def test_oranges(self):
        for x in ({"paroles": {"statut": "reference_seule", "cherchees": True}}, {"brief": {"passage_doute": True}},
                  {"paroles": {"statut": "absentes", "cherchees": False}},            # jamais cherchées : chercher d'abord, pas un refus
                  {"synchro": {"accord": 0.9, "fin_sans_paroles": 14}}, {"repetitions": {"meme_jour_autre_compte": True}},
                  {"repetitions": {"reserve": True}}, {"campagne": {"doute": True, "motif": "budget à confirmer"}},
                  {"campagne": {"fin_dans_heures": 20}}):
            c = am.controle_prealable(PISTE, faits(**x), R)
            self.assertEqual((c["niveau"], c["motifs"]), ("orange", []), x)
            self.assertEqual(len(c["incertitudes"]), 1, x)

    def test_non_mesure_n_est_ni_bon_ni_mauvais(self):
        c = am.controle_prealable(PISTE, {"audio": {"present": True}, "paroles": {"statut": "reference_concordante"}}, R)
        self.assertEqual(c["niveau"], "vert")
        self.assertEqual(c["non_mesures"], ["visuels", "ouverture", "synchronisation", "campagne"])
        self.assertEqual(am.controle_prealable(PISTE, {}, R)["non_mesures"][0], "audio")
        c = am.controle_prealable(PISTE, faits(brief={"exige": "refrain", "couvre": None}), R)
        self.assertEqual((c["niveau"], c["non_mesures"]), ("vert", ["passage"]))

    def test_seuil_de_synchronisation_jamais_abaisse(self):
        strict = validation.reglage({"validation_auto": {"comptes": {"@strict": {"accord_min": 0.9}}}}, "@strict", {})
        self.assertEqual(am.controle_prealable(PISTE, faits(synchro={"accord": 0.8}), R)["niveau"], "vert")
        self.assertEqual(am.controle_prealable(PISTE, faits(synchro={"accord": 0.8}), strict)["niveau"], "rouge")
        self.assertEqual(am.controle_prealable(PISTE, faits(synchro={"accord": R["accord_min"]}), R)["niveau"], "vert")

    def test_resolutions_dans_l_ordre(self):
        c = am.controle_prealable(PISTE, faits(paroles={"statut": "ecoute_seule"}, brief={"exige": "refrain", "couvre": False},
                                               audio={"present": False}, synchro={"accord": 0.1}), R)
        actions = [x["action"] for x in c["resolutions"]]
        self.assertEqual(actions, ["autre_passage", "autre_source_paroles", "recalage", "autre_ressource", "question_proprietaire", "attendre"])
        self.assertEqual(actions, [k for k in am.RESOLUTIONS if k in actions])
        self.assertEqual(len(c["motifs"]), 4)
        self.assertEqual(am.controle_prealable(PISTE, faits(paroles={"statut": "ecoute_seule"}), R)["cause"], "sans_texte")

    def test_video_sans_paroles_affichees(self):
        c = am.controle_prealable(dict(PISTE, texte="aucun"), faits(paroles={"statut": "absentes"}), R)
        self.assertEqual(c["niveau"], "vert")

    def test_hors_campagne(self):
        self.assertEqual(am.controle_prealable(PISTE, faits(campagne={"hors_campagne": True}), R)["niveau"], "vert")

    def test_reglage(self):
        for cfg in ({}, {"controle_avant_montage": None}, {"controle_avant_montage": {"actif": "oui"}}, {"controle_avant_montage": {"prealable": True}}):
            self.assertFalse(am.reglage(cfg)["prealable"], cfg)
        self.assertTrue(am.reglage({"controle_avant_montage": {"actif": True}})["prealable"])
        self.assertFalse(am.reglage({"controle_avant_montage": {"actif": True, "prealable": False}})["prealable"])


class Compteur(unittest.TestCase):
    def test_persistant_une_fois_par_jour_et_par_cause(self):
        etat = {}
        self.assertTrue(am.noter_evite(etat, PISTE, "sans_texte", "2027-01-02T09:00:00+00:00"))
        self.assertFalse(am.noter_evite(etat, PISTE, "sans_texte", "2027-01-02T12:00:00+00:00"))      # même jour, même cause
        self.assertTrue(am.noter_evite(etat, dict(PISTE, compte="@deux"), "sans_texte", "2027-01-02T12:00:00+00:00"))
        self.assertTrue(am.noter_evite(etat, PISTE, "audio", "2027-01-02T12:00:00+00:00"))
        self.assertTrue(am.noter_evite(etat, PISTE, "sans_texte", "2027-01-03T09:00:00+00:00"))       # lendemain
        m = etat["montages_evites"]
        self.assertEqual((m["total"], m["par_cause"]), (4, {"sans_texte": 3, "audio": 1}))
        self.assertEqual(len(m["recents"]), 4)
        self.assertEqual(m["recents"][-1]["cause"], "sans_texte")
        self.assertEqual(set(m["vus"].values()), {"2027-01-03"})                                       # jours passés oubliés
        import json
        self.assertEqual(json.loads(json.dumps(etat)), etat)


def base(*sources, cherche=True, passages=()):
    b = {"version": 1, "morceaux": {}}
    for titre, lot in (("Lampadaire", sources), ("Autre", ("proprietaire",))):
        f = morceaux.fiche(b, "solo", titre)
        for s in lot:
            morceaux.ajouter_texte(f, s, [{"debut": None, "texte": f"une ligne de paroles inventée numéro {k}"} for k in range(8)])
        if cherche:
            f["cherche_le"] = "2027-01-01T10:00:00+00:00"
        f["passages"] = list(passages) if titre == "Lampadaire" else []
    return b


def job(titre="Lampadaire", compte=None, campagne="c1", **plus):
    j = {"campagne": campagne, "artiste": "solo", "titre": titre, "source": f"solo_{titre.lower()}.mp3", "nb": 1, **plus}
    return dict(j, compte=compte) if compte else j


CAMPS = {"c1": {"statut_site": "en_cours", "budget_restant": 800.0, "date_fin": "2027-02-01", "brief": "Utiliser le refrain du morceau",
                "derniere_verification": "2027-01-02T11:00:00+00:00"},
         "c2": {"statut_site": "terminee", "budget_restant": 0, "derniere_verification": "2027-01-02T11:00:00+00:00"}}
ACTIF = {"controle_avant_montage": {"actif": True}}


class Branchement(unittest.TestCase):
    def contexte(self, b, **plus):
        return dict(campagnes=CAMPS, base=b, moteur="m1", banque={"banque-solo": {str(k): {} for k in range(20)}},
                    sons=["solo_lampadaire.mp3", "solo_autre.mp3"], registre_extraits={}, lectures={}, ouvertures=lambda cle, t: 3, **plus)

    def test_coupe_par_defaut_rien_ne_change(self):
        jobs, evals, etat = [job(), job("Autre")], {"c1": {}}, {}
        for cfg in ({}, {"controle_avant_montage": {"actif": False}}, {"controle_avant_montage": {"actif": "true"}}):
            self.assertIs(agence.retirer_prealable(jobs, evals, cfg, etat, NOW, compter=True, **self.contexte(base())), jobs)
        self.assertEqual((evals, etat), ({"c1": {}}, {}))

    def test_un_morceau_rouge_n_arrete_que_lui(self):
        jobs, evals, etat, bilans = [job(), job("Autre")], {"c1": {}}, {}, []
        out = agence.retirer_prealable(jobs, evals, ACTIF, etat, NOW, compter=True, bilans=bilans, **self.contexte(base()))
        self.assertEqual([j["titre"] for j in out], ["Autre"])                       # l'autre morceau du même artiste continue
        self.assertEqual(evals["c1"]["statut_production"], "SUSPENDU_AVANT_MONTAGE")
        self.assertIn("Lampadaire", evals["c1"]["motifs"][0])
        self.assertEqual((etat["montages_evites"]["total"], etat["montages_evites"]["par_cause"]), (1, {"sans_texte": 1}))
        self.assertEqual([b["niveau"] for b in bilans], ["rouge", "vert"])
        self.assertEqual([x["action"] for x in bilans[0]["resolutions"]], ["autre_source_paroles", "question_proprietaire", "attendre"])
        agence.retirer_prealable(jobs, evals, ACTIF, etat, NOW, compter=True, **self.contexte(base()))
        self.assertEqual(etat["montages_evites"]["total"], 1)                        # passage suivant du chef : pas recompté
        agence.retirer_prealable(jobs, evals, ACTIF, {}, NOW, compter=False, **self.contexte(base()))

    def test_simulation_ne_compte_pas(self):
        etat = {}
        agence.retirer_prealable([job()], {"c1": {}}, ACTIF, etat, NOW, compter=False, **self.contexte(base()))
        self.assertEqual(etat, {})

    def test_paroles_jamais_cherchees_puis_reference(self):
        f = lambda b: agence.faits_prealables(job(), maintenant_utc=NOW, **self.contexte(b))["paroles"]  # noqa: E731
        self.assertEqual((f(base(cherche=False))["statut"], f(base(cherche=False))["cherchees"]), ("absentes", False))
        self.assertEqual(f(base("lrclib"))["statut"], "reference_seule")
        self.assertEqual(f(base("lrclib", "lyrics.ovh"))["statut"], "reference_concordante")
        self.assertEqual(f(base("proprietaire"))["statut"], "proprietaire")
        tenu = [{"version": "solo_lampadaire.mp3", "debut": 10, "fin": 40, "accord": 0.8, "source": "lrclib", "etat": "ok"}]
        self.assertEqual(f(base("lrclib", passages=tenu))["statut"], "reference_concordante")
        ecoute = [{"version": "solo_lampadaire.mp3", "debut": 10, "fin": 40, "accord": 0.9, "source": "whisper", "etat": "ok"}]
        self.assertEqual(f(base("lrclib", passages=ecoute))["statut"], "reference_seule")     # l'écoute ne se confirme pas elle-même
        v = {"solo|lampadaire|solo_lampadaire.mp3": {"zones_valides": [[10, 40]], "mots": []}}
        self.assertEqual(agence.faits_prealables(job(), maintenant_utc=NOW, **self.contexte(base(), verifiees=v))["paroles"]["statut"], "proprietaire")

    def test_faits_releves(self):
        f = agence.faits_prealables(job(), maintenant_utc=NOW, **self.contexte(base("proprietaire")))
        self.assertEqual(f["audio"]["present"], True)
        self.assertEqual(f["visuels"], {"extraits": 20, "minimum": am.EXTRAITS_MIN})
        self.assertEqual(f["ouverture"], {"exigee": True, "restantes": 3})
        self.assertEqual(f["brief"], {"exige": "refrain", "couvre": None})
        self.assertEqual((f["campagne"]["terminee"], f["campagne"]["doute"]), (False, False))
        self.assertGreater(f["campagne"]["fin_dans_heures"], 24 * 29)
        self.assertEqual(f["synchro"], {})                                            # jamais déduite d'un autre passage
        self.assertNotIn("repetitions", f)                                            # compte pas encore choisi : non mesuré
        self.assertFalse(agence.faits_prealables(job(source=""), maintenant_utc=NOW, **self.contexte(base()))["audio"]["present"])
        self.assertTrue(agence.faits_prealables(job(campagne="c2"), maintenant_utc=NOW, **self.contexte(base()))["campagne"]["terminee"])
        self.assertEqual(agence.faits_prealables(job(campagne="x"), maintenant_utc=NOW, **self.contexte(base()))["campagne"], {"hors_campagne": True})

    def test_bibliotheque_des_ouvertures_illisible_ne_bloque_pas(self):
        def casse(cle, titre):
            raise OSError("illisible")
        ctx = dict(self.contexte(base("proprietaire")), ouvertures=casse)
        self.assertIsNone(agence.faits_prealables(job(), maintenant_utc=NOW, **ctx)["ouverture"]["restantes"])
        self.assertEqual(len(agence.retirer_prealable([job()], {"c1": {}}, ACTIF, {}, NOW, **ctx)), 1)

    def test_meme_morceau_meme_jour_sur_l_autre_compte(self):
        reg = {"M1": {"compte": "@deux", "artiste": "solo", "morceau": "lampadaire", "son": "solo_lampadaire.mp3", "statut": "approuve",
                      "publie": "2027-01-02T18:00:00+00:00"}}
        from unittest import mock
        with mock.patch.object(agence, "ZoneInfo", side_effect=lambda n: timezone.utc):
            ctx = dict(self.contexte(base("proprietaire")), registre_extraits=reg)
            f = agence.faits_prealables(job(compte="@un"), maintenant_utc=NOW, **ctx)
            self.assertEqual(f["repetitions"], {"meme_jour_autre_compte": True})
            self.assertEqual(agence.faits_prealables(job(compte="@deux"), maintenant_utc=NOW, **ctx)["repetitions"], {"meme_jour_autre_compte": False})
            bilans = []
            out = agence.retirer_prealable([job(compte="@un"), job(compte="@deux")], {"c1": {}}, ACTIF, {}, NOW, bilans=bilans, **ctx)
            self.assertEqual(len(out), 2)                                         # orange : commandé, un autre extrait sera exigé
            self.assertEqual([b["niveau"] for b in bilans], ["orange", "vert"])

    def test_controle_defectueux_comportement_d_avant(self):
        ctx = dict(self.contexte(base()), campagnes=None)                             # contexte abîmé
        bilans = []
        out = agence.retirer_prealable([job()], {"c1": {}}, ACTIF, {}, NOW, bilans=bilans, **ctx)
        self.assertEqual((len(out), bilans[0]["niveau"]), (1, "vert"))
        self.assertIn("indisponible", bilans[0]["incertitudes"][0])


if __name__ == "__main__":
    unittest.main()
