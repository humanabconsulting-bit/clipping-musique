"""Chantier 6 (complément « comptes ») : stratégie « bibliothèque native ». Faux inventaire, rien de réel :
aucune connexion, aucun téléchargement, aucune programmation."""
import json
import unittest
from datetime import datetime, timedelta, timezone

from musique import bibliotheque, bibliotheque_native as bn, fiches_comptes as fc

T = datetime(2031, 2, 1, 7, tzinfo=timezone.utc)
JOUR = "2031-02-01"


def cfg(n=3, actif=True, natifs=None, **natif):
    ch = [{"nom": f"@compte{i + 1}", "actif": True, "par_jour": 3, "heures": ["15:30", "18:30", "21:00"],
           "buffer_id": f"id{i + 1}", "buffer_cle": f"BUFFER_API_KEY_K{i + 1}"} for i in range(n)]
    for i in (natifs if natifs is not None else [n - 1]):
        ch[i]["strategie"] = {"principale": fc.NATIVE, "secondaire": fc.MONTAGE}
    c = {"artistes": [{"cle": "a", "nom": "Artiste", "accord": True}], "chaines": ch}
    if actif is not None:
        c["comptes"] = {"bibliotheque_native": {"actif": actif, **natif}}
    return c


def video(nom, version="avec", l=1080, h=1920, couleur="blanc", position="milieu", anime=True, onglet="Ambiance", **k):
    return {"nom": nom, "onglet": onglet, "version": version, "largeur": l, "hauteur": h, "duree": 24, "audio": True,
            "texte": {"couleur": couleur, "position": position, "anime": anime}, "morceau": "a|morceau", **k}


def camp(directe=True, **k):
    c = {"statut": "REJOINTE", "statut_site": "en_cours", "budget_restant": 500, **k}
    if directe is not None:
        c["bibliotheque"] = {"publication_directe": directe}
    return c


def biblio(*videos):
    return {"etat": "presente", "inventaire": list(videos)}


NATIF = "@compte3"


def decider(c=None, campagne=None, b=None, reg=None, besoin=2, compte=NATIF, jour=None, **k):
    return bn.decider(c or cfg(), compte, "c", campagne if campagne is not None else camp(),
                      b if b is not None else biblio(video("v1.mp4"), video("v2.mp4")), reg if reg is not None else {},
                      besoin, T, jour, **k)


class Interrupteur(unittest.TestCase):
    def test_reglage_absent_ou_invalide_coupe(self):
        for c in ({}, {"comptes": None}, {"comptes": {"bibliotheque_native": {"actif": "true"}}},
                  {"comptes": {"bibliotheque_native": {"actif": 1}}}, {"comptes": {"bibliotheque_native": []}}):
            self.assertIs(bn.reglage(c)["actif"], False)
        self.assertEqual(bn.reglage({})["couleur_preferee"], "bleu")
        self.assertEqual(bn.reglage({"comptes": {"bibliotheque_native": {"actif": True, "echecs_avant_bascule": -2}}})["echecs_avant_bascule"], 3)

    def test_coupe_comportement_actuel(self):
        """Réglage absent : même avec une bibliothèque parfaite et une stratégie native notée, on reste au montage."""
        for c in (cfg(actif=None), cfg(actif=False)):
            r = decider(c)
            self.assertEqual((r["mode"], r["videos"], r["a_telecharger"]), (fc.MONTAGE, [], []))
            self.assertFalse(bn.active(c, NATIF))

    def test_comptes_au_montage_jamais_concernes(self):
        c = cfg()
        for compte in ("@compte1", "@compte2", "@inconnu"):
            r = decider(c, compte=compte)
            self.assertEqual((r["mode"], r["motif"], r["videos"]), (fc.MONTAGE, "strategie_du_compte", []))
        self.assertTrue(bn.active(c, NATIF))


class PublicationDirecte(unittest.TestCase):
    def test_inconnue_bloquee_jamais_supposee(self):
        base = camp(directe=None)
        for campagne in (base, {**base, "bibliotheque": "oui"}, {**base, "bibliotheque": {"publication_directe": "true"}},
                         {**base, "bibliotheque": {"publication_directe": 1}}, {**base, "bibliotheque": {}},
                         {**base, "brief": "publication directe autorisée"}, {}):
            self.assertEqual(bn.publication_directe(campagne), "inconnue")
            r = decider(campagne=campagne)
            self.assertEqual((r["mode"], r["motif"], r["videos"], r["a_telecharger"], r["a_confirmer"]),
                             (None, "publication_directe_inconnue", [], [], True))      # 02/01 : bloquée + question, aucune bascule

    def test_interdite(self):
        r = decider(campagne=camp(directe=False))
        self.assertEqual((r["mode"], r["motif"], r["a_confirmer"], r["videos"]), (fc.MONTAGE, "publication_directe_interdite", False, []))

    def test_autorisee_explicitement(self):
        r = decider()
        self.assertEqual((r["mode"], r["motif"], len(r["videos"])), (fc.NATIVE, "bibliotheque_exploitable", 2))
        self.assertTrue(all(v["etat"] == "prevue" and v["ecriture"] == "origine" and v["remontage"] is False for v in r["videos"]))


class Choix(unittest.TestCase):
    def test_seulement_avec_sous_titres(self):
        r = decider(b=biblio(video("sans.mp4", version="sans"), video("avec.mp4"), video("marque.mp4", sous_titres=False)))
        self.assertEqual([v["nom"] for v in r["videos"]], ["avec.mp4"])
        self.assertEqual(sorted(e["nom"] for e in r["ecartees"]), ["marque.mp4", "sans.mp4"])

    def test_memes_seuils_techniques_que_le_connecteur(self):
        petite, muette, speed = video("petite.mp4", l=360, h=640), video("muette.mp4", audio=False), video("vite.mp4", onglet="Speed up")
        r = decider(b=biblio(petite, muette, speed, video("bonne.mp4")))
        self.assertEqual([v["nom"] for v in r["videos"]], ["bonne.mp4"])
        hd = {"video": {"largeur": 1080, "hauteur": 1920}, "audio": True, "duree": 24}
        self.assertEqual(bibliotheque.classer({**hd, "video": {"largeur": 360, "hauteur": 640}}, "Ambiance"), "inutilisable")
        self.assertEqual(bibliotheque.classer(hd, "Speed up"), "matiere")
        r = decider(cfg(sons_modifies=True), b=biblio(speed))
        self.assertEqual([v["nom"] for v in r["videos"]], ["vite.mp4"])

    def test_paroles_animees_au_milieu_preferees(self):
        r = decider(b=biblio(video("bas.mp4", position="bas"), video("fixe.mp4", anime=False), video("milieu.mp4")), besoin=1)
        self.assertEqual([v["nom"] for v in r["videos"]], ["milieu.mp4"])

    def test_bleu_favorise_a_qualite_egale_seulement(self):
        jaune, bleu, blanc = video("a_jaune.mp4", couleur="jaune"), video("z_bleu.mp4", couleur="Blue"), video("b_blanc.mp4")
        self.assertEqual([v["nom"] for v in bn.classer([jaune, bleu, blanc])], ["z_bleu.mp4", "a_jaune.mp4", "b_blanc.mp4"])
        # qualité supérieure ou paroles au milieu passent AVANT la couleur
        bleu_720 = video("bleu720.mp4", couleur="bleu", l=720, h=1280)
        bleu_bas = video("bleubas.mp4", couleur="bleu", position="bas")
        self.assertEqual([v["nom"] for v in bn.classer([bleu_720, bleu_bas, jaune])], ["a_jaune.mp4", "bleubas.mp4", "bleu720.mp4"])

    def test_couleur_jamais_bloquante(self):
        """Aucune vidéo bleue : les autres couleurs sortent quand même, au même nombre, sans attente."""
        sans_bleu = biblio(video("jaune.mp4", couleur="jaune"), video("blanc.mp4"), video("rose.mp4", couleur="rose", morceau="a|autre"))
        r = decider(b=sans_bleu, besoin=3)
        self.assertEqual((r["mode"], len(r["videos"]), r["attendre"]), (fc.NATIVE, 3, False))
        self.assertEqual(r["ecartees"], [])

    def test_preference_modifiable(self):
        v = [video("jaune.mp4", couleur="jaune"), video("bleu.mp4", couleur="bleu")]
        self.assertEqual(decider(b=biblio(*v), besoin=1)["videos"][0]["nom"], "bleu.mp4")
        self.assertEqual(decider(cfg(couleur_preferee="jaune"), b=biblio(*v), besoin=1)["videos"][0]["nom"], "jaune.mp4")
        c = cfg()
        c["chaines"][2]["couleur_preferee"] = "jaune"                       # préférence de la fiche du compte
        self.assertEqual(decider(c, b=biblio(*v), besoin=1)["videos"][0]["nom"], "jaune.mp4")
        sans = decider(cfg(couleur_preferee=""), b=biblio(*v), besoin=1)
        self.assertEqual(sans["videos"][0]["nom"], "bleu.mp4")              # aucune préférence : ordre stable (nom)

    def test_telecharger_seulement_le_necessaire(self):
        inventaire = [video(f"v{i:02d}.mp4", morceau=f"a|m{i}") for i in range(12)]
        inventaire[0]["telecharge"] = True
        r = decider(b=biblio(*inventaire), besoin=3)
        self.assertEqual(len(r["videos"]), 3)
        self.assertEqual(len(r["a_telecharger"]), 2)                        # la 1re est déjà là
        r = decider(b=biblio(*inventaire), besoin=9)
        self.assertEqual(len(r["a_telecharger"]), bn.DEFAUT["par_passage"])  # plafond par passage du connecteur
        self.assertEqual(decider(b=biblio(*inventaire), besoin=0)["a_telecharger"], [])

    def test_sortie_sans_lien_ni_code(self):
        r = decider(b=biblio(video("v1.mp4", lien="https://exemple.invalid/f/secret", code_acces="0000")))
        self.assertNotIn("exemple.invalid", json.dumps(r))
        self.assertNotIn("0000", json.dumps(r))


class Bascule(unittest.TestCase):
    def test_absente_vide_ou_sans_video_exploitable(self):
        cas = [(None, "bibliotheque_absente"), ({"absente_le": "2031-02-01T06:00:00+00:00"}, "bibliotheque_absente"),
               ({"etat": "presente", "inventaire": []}, "bibliotheque_vide"),
               (biblio(video("sans.mp4", version="sans"), video("petite.mp4", l=360, h=640)), "aucune_video_exploitable")]
        for b, motif in cas:
            r = bn.decider(cfg(), NATIF, "c", camp(), b, {}, 2, T)
            self.assertEqual((r["mode"], r["motif"], r.get("bascule"), r["videos"]), (fc.MONTAGE, motif, True, []))

    def test_inaccessible_passagere_puis_durable(self):
        une_fois = {"etat": "inaccessible", "echecs": 1, "inaccessible_depuis": (T - timedelta(hours=3)).isoformat()}
        r = decider(b=une_fois)
        self.assertEqual((r["mode"], r["attendre"], r["videos"]), (fc.NATIVE, True, []))        # on réessaie, rien n'est supposé
        for durable in ({"etat": "inaccessible", "echecs": 3}, {"etat": "inaccessible", "echecs": 1,
                                                                "inaccessible_depuis": (T - timedelta(hours=25)).isoformat()}):
            r = decider(b=durable)
            self.assertEqual((r["mode"], r["motif"]), (fc.MONTAGE, "bibliotheque_inaccessible_durable"))
        r = decider(cfg(echecs_avant_bascule=5), b={"etat": "inaccessible", "echecs": 3})
        self.assertTrue(r["attendre"])

    def test_sans_strategie_secondaire_rien_n_est_lance(self):
        c = cfg()
        c["chaines"][2]["strategie"] = {"principale": fc.NATIVE}
        r = bn.decider(c, NATIF, "c", camp(), None, {}, 2, T)
        self.assertEqual((r["mode"], r["motif"]), (None, "bibliotheque_absente"))


class EntreComptes(unittest.TestCase):
    def test_jamais_la_meme_video_sur_deux_comptes(self):
        for n in (2, 3, 5, 10):
            c = cfg(n, natifs=range(n))
            reg, inventaire = {}, biblio(*[video(f"v{i:02d}.mp4", morceau=f"a|m{i}") for i in range(2 * n)])
            prises = []
            for i in range(n):
                compte = f"@compte{i + 1}"
                r = bn.decider(c, compte, "c", camp(), inventaire, reg, 2, T)
                for v, brut in ((v, next(x for x in inventaire["inventaire"] if bn.cle_video(x) == v["cle"])) for v in r["videos"]):
                    self.assertIsNone(bn.reserver(reg, brut, compte, "c", T.isoformat()))
                    prises.append(v["cle"])
            self.assertEqual((len(prises), len(set(prises))), (2 * n, 2 * n), n)
            r = bn.decider(c, "@compte1", "c", camp(), inventaire, reg, 2, T)
            self.assertEqual((r["mode"], r["motif"]), (fc.MONTAGE, "aucune_video_exploitable"))     # tout est pris : bascule
            bloque = bn.reserver(reg, inventaire["inventaire"][0], "@compte2", "c", T.isoformat())
            self.assertEqual(bloque["compte"], "@compte1")                  # la réservation de l'autre compte bloque

    def test_identite_par_contenu(self):
        reg = {}
        a, b = video("nom1.mp4", sha256="abc"), video("autre_nom.mp4", sha256="abc", onglet="Autre")
        self.assertIsNone(bn.reserver(reg, a, "@compte1", "c", T.isoformat()))
        self.assertEqual(bn.reserver(reg, b, "@compte2", "c", T.isoformat())["compte"], "@compte1")

    def test_meme_morceau_le_meme_jour_entre_comptes(self):
        c = cfg(3, natifs=[1, 2])
        reg = {}
        a, b = video("a.mp4"), video("b.mp4")                               # même morceau, passages inconnus
        self.assertIsNone(bn.reserver(reg, a, "@compte2", "c", T.isoformat(), JOUR))
        r = bn.decider(c, "@compte3", "c", camp(), biblio(a, b), reg, 1, T, JOUR)
        self.assertEqual(r["motif"], "aucune_video_exploitable")            # extrait non distinct prouvé : pas ce jour-là
        r = bn.decider(c, "@compte3", "c", camp(), biblio(a, b), reg, 1, T, "2031-02-02")
        self.assertEqual([v["nom"] for v in r["videos"]], ["b.mp4"])        # le même morceau reste autorisé un autre jour
        # passages connus et distincts : autorisé le même jour ; passages qui se recouvrent : refusé
        reg = {}
        bn.reserver(reg, video("a.mp4", passage=(0, 20)), "@compte2", "c", T.isoformat(), JOUR)
        reg["videos"]["ambiance/a.mp4"]["passage"] = (0, 20)
        self.assertEqual(bn.meme_morceau_meme_jour(reg, video("b.mp4", passage=(30, 50)), "@compte3", JOUR), [])
        self.assertEqual(bn.meme_morceau_meme_jour(reg, video("b.mp4", passage=(10, 30)), "@compte3", JOUR)[0]["motif"], "meme_extrait")
        # montage personnalisé d'un autre compte, même jour, même morceau
        sortie = [{"compte": "@compte1", "morceau": "a|morceau", "jour": JOUR, "debut": 0.0, "fin": 35.0}]
        self.assertEqual(bn.meme_morceau_meme_jour({}, video("b.mp4"), "@compte3", JOUR, sortie)[0]["motif"], "non_verifiable")
        self.assertEqual(bn.meme_morceau_meme_jour({}, video("b.mp4", passage=(40, 60)), "@compte3", JOUR, sortie), [])
        self.assertEqual(bn.meme_morceau_meme_jour({}, video("b.mp4"), "@compte1", JOUR, sortie), [])   # son propre compte

    def test_limites_de_campagne(self):
        inventaire = biblio(*[video(f"v{i}.mp4", morceau=f"a|m{i}") for i in range(6)])
        reg = {}
        campagne = camp(limites={"videos_par_compte": 2, "videos_total": 3})
        r = bn.decider(cfg(3, natifs=[1, 2]), "@compte2", "c", campagne, inventaire, reg, 5, T)
        self.assertEqual(len(r["videos"]), 2)
        for v in inventaire["inventaire"][:2]:
            bn.reserver(reg, v, "@compte2", "c", T.isoformat())
        self.assertEqual(bn.decider(cfg(3, natifs=[1, 2]), "@compte2", "c", campagne, inventaire, reg, 5, T)["motif"], "limite_de_campagne_atteinte")
        self.assertEqual(len(bn.decider(cfg(3, natifs=[1, 2]), "@compte3", "c", campagne, inventaire, reg, 5, T)["videos"]), 1)
        self.assertEqual(len(bn.decider(cfg(3, natifs=[1, 2]), "@compte3", "autre", camp(), inventaire, reg, 5, T)["videos"]), 4)


class ControlesEtEtats(unittest.TestCase):
    INFO = {"video": {"largeur": 1080, "hauteur": 1920}, "audio": {"codec": "aac"}, "duree": 24}
    ARTISTE = {"cle": "a", "nom": "Artiste", "accord": True}

    def test_controles_existants_appliques(self):
        v = video("v.mp4")
        self.assertEqual(bn.controler(v, self.INFO, camp(), self.ARTISTE, cfg()), [])
        cas = [(dict(self.INFO, audio=None), camp(), self.ARTISTE, "qualité"),
               (self.INFO, camp(directe=None), self.ARTISTE, "publication directe"),
               (self.INFO, camp(statut="DECOUVERTE"), self.ARTISTE, "non rejointe"),
               (self.INFO, camp(), dict(self.ARTISTE, accord=False), "accord"),
               (dict(self.INFO, nudite=True), camp(), self.ARTISTE, "nudité"),
               (dict(self.INFO, nudite_doute=True), camp(), self.ARTISTE, "nudité possible"),
               (dict(self.INFO, silence_max=9), camp(), self.ARTISTE, "muet"),
               (self.INFO, camp(limites={"duree_max": 20}), self.ARTISTE, "durée"),
               (self.INFO, camp(limites={"duree_min": 30}), self.ARTISTE, "durée")]
        for info, campagne, artiste, mot in cas:
            self.assertIn(mot, " ".join(bn.controler(v, info, campagne, artiste, cfg())))

    def test_etats_distincts(self):
        d = {}
        etapes = [({}, "prevue"), ({"statut": "approuve"}, "validee"),
                  ({"statut": "publie", "buffer": {"id": {"post": "p"}}}, "programmee_buffer"),      # « publie » seul ne prouve rien
                  ({"lien_tiktok": "https://exemple.invalid/v/1"}, "publiee"), ({"soumission_2424": "SOUMISE"}, "soumise")]
        vus = []
        for plus, attendu in etapes:
            d.update(plus)
            vus.append(bn.etat_video(d))
            self.assertEqual(vus[-1], attendu)
        self.assertEqual(tuple(vus), bn.ETATS)
        self.assertEqual(bn.etat_video({"statut": "publie"}), "prevue")     # envoi non prouvé : jamais « programmée »
        self.assertEqual(bn.etat_video({"soumission_2424": "A_SOUMETTRE", "lien_tiktok": "x"}), "publiee")
        self.assertIsNone(bn.etat_video({"statut": "rejete"}))

    def test_refus_libere_la_video_publication_jamais(self):
        reg = {}
        v = video("v.mp4")
        bn.reserver(reg, v, "@compte3", "c", T.isoformat())
        k = bn.cle_video(v)
        self.assertEqual(bn.avancer(reg, k, {"statut": "approuve"}), "validee")
        self.assertEqual(bn.avancer(reg, k, {}), "validee")                 # ne recule jamais
        self.assertEqual(bn.avancer(reg, k, {"statut": "rejete"}), "liberee")
        self.assertIsNone(bn.reserver(reg, v, "@compte2", "c", T.isoformat()))      # reprise possible après un refus
        bn.avancer(reg, k, {"lien_tiktok": "x"})
        self.assertEqual(bn.avancer(reg, k, {"statut": "rejete"}), "publiee")
        self.assertEqual(bn.reserver(reg, v, "@compte1", "c", T.isoformat())["compte"], "@compte2")


class ConnecteurInchange(unittest.TestCase):
    def test_le_connecteur_existant_lit_toujours_la_version_sans(self):
        """Constat écrit dans le test : le connecteur n'est pas modifié par cette branche (il choisit « sans »)."""
        from pathlib import Path
        js = (Path(__file__).resolve().parent.parent / "outils/2424/bibliotheque/connecteur.js").read_text()
        self.assertIn("afficherOnglet(p, o.nom, 'sans'", js)
        self.assertIn("afficherOnglet(p, f.onglet, 'sans', 40)", js)
        self.assertEqual((bibliotheque.SEUIL, bibliotheque.PAR_PASSAGE), (6, 4))


if __name__ == "__main__":
    unittest.main()
