"""Les images suivent l'interprète (02/01). Artistes, morceaux et fichiers fictifs ; aucune donnée réelle, aucun réseau."""
import unittest
from unittest import mock

from musique import controles, interprete, run

A, B = "alpha", "beta"            # artiste principal, invité


def plan(nom, banque, origine="artiste"):
    return {"nom": nom, "banque": banque, "origine": origine, "duree": 12, "largeur": 1080, "hauteur": 1920}


PLANS = [plan("alpha_1.mp4", "banque-alpha"), plan("beta_1.mp4", "banque-beta"), plan("beta_2.mp4", "banque-beta"),
         plan("ville.mp4", "banque-generale", "generale"), plan("route.mp4", "banque-generale", "generale")]


def fiche(*segs):
    return {"interpretes": [{"debut": a, "fin": b, "artistes": list(qui)} for a, b, qui in segs]}


class Reglage(unittest.TestCase):
    def test_coupe_par_defaut(self):
        for cfg in ({}, None, {"images_interprete": None}, {"images_interprete": True}, {"images_interprete": {"actif": "oui"}},
                    {"images_interprete": {"actif": 1}}, {"images_interprete": {}}):
            self.assertFalse(interprete.actif(cfg))
        self.assertTrue(interprete.actif({"images_interprete": {"actif": True}}))

    def test_coupe_le_montage_ne_change_rien(self):
        c, journal = {"debut": 10, "fin": 50, "source": "s.mp3"}, []
        for cfg in ({}, {"images_interprete": {"actif": False}}):
            self.assertIs(run._images_interprete(c, PLANS, {"cle": A}, [B], "TITRE", cfg, journal.append), PLANS)
        self.assertNotIn("interprete", c)
        self.assertEqual(journal, [])
        self.assertEqual(run._banque_du_plan(c, {"plan": PLANS[0]}), {})          # aucun champ ajouté aux vidéos
        self.assertEqual(interprete.ouverture(None, A), A)                       # ouverture : l'artiste principal, comme avant
        self.assertEqual(interprete.controle({"plans": PLANS}), [])


class QuiChante(unittest.TestCase):
    def test_morceau_sans_invite(self):
        r = interprete.du_passage(A, "TITRE", 10, 50, None, [])
        self.assertEqual((r["etat"], r["interpretes"], r["debut"], r["source"]), ("certain", [A], A, "morceau_sans_invite"))

    def test_featuring_sans_indication_incertain_jamais_invente(self):
        r = interprete.du_passage(A, "TITRE", 10, 50, {"interpretes": []}, [B])
        self.assertEqual((r["etat"], r["interpretes"], r["debut"]), ("incertain", [], None))
        self.assertIn("non renseigné", r["motif"])

    def test_analyse_de_voix_citee_pas_appliquee(self):
        analyse = {"segments": [{"debut": 12, "fin": 20, "voix": "Alpha"}, {"debut": 20, "fin": 30, "voix": "—"}]}
        r = interprete.du_passage(A, "TITRE", 10, 50, None, [B], analyse)
        self.assertEqual(r["etat"], "incertain")
        self.assertIn("non prouvée", r["motif"])

    def test_fiche_du_morceau(self):
        f = fiche((0, 60, [A]), (60, 100, [B]), (100, 130, [A, B]))
        seul = interprete.du_passage(A, "TITRE", 8, 52, f, [B])
        self.assertEqual((seul["etat"], seul["interpretes"], seul["debut"]), ("certain", [A], A))
        invite = interprete.du_passage(A, "TITRE", 62, 98, f, [B])
        self.assertEqual((invite["interpretes"], invite["debut"]), ([B], B))
        deux = interprete.du_passage(A, "TITRE", 40, 80, f, [B])
        self.assertEqual((deux["interpretes"], deux["debut"], len(deux["segments"])), ([A, B], A, 2))
        ensemble = interprete.du_passage(A, "TITRE", 100, 130, f, [B])
        self.assertEqual((ensemble["interpretes"], ensemble["debut"]), ([A, B], None))    # début à deux : pas d'interprète unique

    def test_fiche_incomplete_ou_douteuse_incertain(self):
        self.assertEqual(interprete.du_passage(A, "T", 0, 40, fiche((20, 40, [A])), [B])["etat"], "incertain")     # début non renseigné
        self.assertEqual(interprete.du_passage(A, "T", 0, 40, fiche((0, 10, [A])), [B])["etat"], "incertain")      # trop peu couvert
        self.assertEqual(interprete.du_passage(A, "T", 0, 40, fiche((0, 40, ["gamma"])), [B])["etat"], "incertain")  # nom inconnu
        self.assertEqual(interprete.du_passage(A, "T", 0, 40, fiche((0, 40, [])), [B])["etat"], "incertain")
        self.assertEqual(interprete.du_passage(A, "T", 0, 40, {"interpretes": [{"debut": "x"}]}, [B])["etat"], "incertain")


class Images(unittest.TestCase):
    def test_jamais_un_autre_artiste_pendant_que_l_interprete_chante(self):
        info = interprete.du_passage(A, "T", 8, 52, fiche((0, 60, [A])), [B])
        gardes, r = interprete.appliquer(PLANS, info)
        self.assertEqual([p["nom"] for p in gardes], ["alpha_1.mp4", "ville.mp4", "route.mp4"])      # lifestyle intact
        self.assertEqual((r["retires"], r["manque"]), ({B: 2}, ""))

    def test_passage_de_l_invite_ses_images_dans_sa_banque_sans_copie(self):
        info = interprete.du_passage(A, "T", 62, 98, fiche((60, 100, [B])), [B])
        gardes, r = interprete.appliquer(PLANS, info)
        self.assertEqual([(p["nom"], p["banque"]) for p in gardes if p["origine"] == "artiste"],
                         [("beta_1.mp4", "banque-beta"), ("beta_2.mp4", "banque-beta")])
        self.assertEqual(r["retires"], {A: 1})
        self.assertEqual(interprete.ouverture(info, A), B)                       # ouverture sur l'interprète du début

    def test_changement_d_interprete_les_deux_gardes(self):
        info = interprete.du_passage(A, "T", 40, 80, fiche((0, 60, [A]), (60, 100, [B])), [B])
        gardes, r = interprete.appliquer(PLANS, info)
        self.assertEqual((len(gardes), r["retires"]), (5, {}))
        self.assertEqual(interprete.ouverture(info, A), A)

    def test_incertain_rien_n_est_modifie_mais_c_est_signale(self):
        info = interprete.du_passage(A, "T", 8, 52, None, [B])
        gardes, r = interprete.appliquer(PLANS, info)
        self.assertIs(gardes, PLANS)
        self.assertIn("incertain", interprete.signalement(r))
        self.assertEqual(interprete.ouverture(r, A), A)
        self.assertEqual(interprete.controle({"interprete": r, "plans": PLANS}), [])

    def test_manque_signale_avec_motif_personne_a_sa_place(self):
        info = interprete.du_passage(A, "T", 8, 52, fiche((0, 60, [A])), [B])
        sans = [p for p in PLANS if p["banque"] != "banque-alpha"]
        detail = lambda a: {"fichiers": 2, "utilisables": 0, "ecartes": {"montre gamma (source « autre »)": 2}}  # noqa: E731
        gardes, r = interprete.appliquer(sans, info, detail)
        self.assertEqual([p["origine"] for p in gardes], ["generale", "generale"])
        self.assertEqual(r["manque"], "aucune image utilisable de alpha pour ce passage (2 fichier(s) dans sa banque ; "
                                      "2 écarté(s) : montre gamma (source « autre »))")
        self.assertEqual(interprete.signalement(r), r["manque"])

    def test_ressources_comptees_avec_les_motifs(self):
        index = {"banque-alpha": {"a1.mp4": {"duree": 20}, "a2.mp4": {"duree": 30}, "a3.mp4": {"duree": 1.0},
                                  "a4.mp4": {"duree": 9, "doublon_de": "a1.mp4"}},
                 "banque-generale": {"ville.mp4": {"duree": 9}}}
        clips = [{"mode": "base", "source": "a2.mp4", "artiste": A, "titre_son": "AUTRE (feat. Gamma)"}]
        ctx = ({A, B}, {"autre": {A, "gamma"}}, clips, {})
        r = interprete.ressources(A, A, "T", [B], index, ctx)
        self.assertEqual((r["fichiers"], r["utilisables"]), (3, 1))
        self.assertEqual(r["ecartes"], {"montre gamma (source « autre »)": 1, "trop court": 1})
        self.assertEqual(interprete.ressources(B, A, "T", [B], index, ctx), {"fichiers": 0, "utilisables": 0, "ecartes": {}})


class Montage(unittest.TestCase):
    def test_reglage_ouvert_le_montage_note_et_signale(self):
        c, journal = {"debut": 8, "fin": 52, "source": "son.mp3"}, []
        base = {"morceaux": {"alpha|t": fiche((0, 60, [A]))}}
        with mock.patch("musique.morceaux.lire_base", return_value=base), \
                mock.patch("musique.morceaux.identifiant", return_value="alpha|t"), \
                mock.patch.object(interprete, "ressources", return_value={"fichiers": 0, "utilisables": 0, "ecartes": {}}):
            gardes = run._images_interprete(c, PLANS, {"cle": A}, [B], "T", {"images_interprete": {"actif": True}},
                                            lambda t, *a: journal.append(t))
        self.assertEqual([p["nom"] for p in gardes], ["alpha_1.mp4", "ville.mp4", "route.mp4"])
        self.assertEqual((c["interprete"]["etat"], c["interprete"]["interpretes"], c["interprete"]["retires"]), ("certain", [A], {B: 2}))
        self.assertTrue(any("ne chante pas ce passage" in t for t in journal))
        self.assertEqual(run._banque_du_plan(c, {"plan": PLANS[0]}), {"banque": "banque-alpha"})

    def test_controle_avant_la_salle(self):
        info = {"etat": "certain", "interpretes": [A]}
        bon = {"interprete": info, "plans": [PLANS[0], PLANS[3]]}
        mauvais = {"interprete": info, "plans": PLANS}
        self.assertEqual(interprete.controle(bon), [])
        self.assertEqual(interprete.controle(mauvais), ["images de beta alors qu'il ne chante pas ce passage"])
        self.assertIn("images de beta alors qu'il ne chante pas ce passage", controles.avant_salle(mauvais)["motifs"])
        sans = {k: v for k, v in mauvais.items() if k != "interprete"}
        self.assertEqual(set(controles.avant_salle(sans)["motifs"]), set(controles.avant_salle(mauvais)["motifs"])
                         - {"images de beta alors qu'il ne chante pas ce passage"})


if __name__ == "__main__":
    unittest.main()
