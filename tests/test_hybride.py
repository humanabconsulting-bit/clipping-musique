"""Stratégie hybride (02/01) : natives d'abord, montage en secours, réserve par compte, campagnes récentes d'abord.
Comptes, campagnes et inventaires fictifs : aucune connexion, aucun téléchargement, aucune programmation."""
import copy
import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone
from unittest import mock

from musique import bibliotheque_native as bn, chef, fiches_comptes as fc, hybride

NOW = datetime(2031, 3, 10, 12, tzinfo=timezone.utc)
ROSE, ORANGE, C3 = "@compte1", "@compte2", "@compte3"
HEURES = ["15:30", "18:30", "21:00"]


def reglages(n=3, natif=True, interrupteur=None, **plus):
    """n comptes ; le 3e (s'il existe) a la stratégie hybride et passe après les autres."""
    ch = [{"nom": f"@compte{i + 1}", "actif": True, "par_jour": 3, "heures": list(HEURES)} for i in range(n)]
    if n >= 3 and natif:
        ch[2].update({"strategie": {"principale": fc.NATIVE, "secondaire": fc.MONTAGE}, "production_apres_les_autres": True, **plus})
    c = {"chaines": ch}
    if interrupteur is not None:
        c["comptes"] = {"bibliotheque_native": {"actif": interrupteur}}
    return c


def video(nom, couleur="blanc", **k):
    return {"nom": nom, "onglet": "Ambiance", "version": "avec", "largeur": 1080, "hauteur": 1920, "duree": 24, "audio": True,
            "texte": {"couleur": couleur, "position": "milieu", "anime": True}, "morceau": "a|" + nom, **k}


def camp(directe=None, jours=30, **k):
    c = {"statut": "REJOINTE", "statut_site": "en_cours", "budget_restant": 500,
         "decouverte_le": (NOW - timedelta(days=jours)).isoformat(), **k}
    if directe is not None:
        c["bibliotheque"] = {"publication_directe": directe}
    return c


def ouvert():
    return mock.patch.object(bn, "CONNECTEUR_AVEC", True)


class PasOperationnelle(unittest.TestCase):
    def test_motifs(self):
        self.assertEqual(hybride.operationnelle(reglages(), C3), (False, "bibliotheque_native_coupee"))
        self.assertEqual(hybride.operationnelle(reglages(interrupteur=False), C3), (False, "bibliotheque_native_coupee"))
        self.assertEqual(hybride.operationnelle(reglages(interrupteur=True), C3), (False, "connecteur_sans_version_avec"))
        with ouvert():
            self.assertEqual(hybride.operationnelle(reglages(interrupteur=True), C3), (True, ""))
            self.assertEqual(hybride.operationnelle(reglages(interrupteur=True), ROSE)[0], False)     # compte au montage

    def test_connecteur_pas_encore_capable(self):
        """Garde-fou : ce drapeau ne passe à True qu'avec la lecture de la version « avec » par le connecteur."""
        self.assertIs(bn.CONNECTEUR_AVEC, False)

    def test_aucun_montage_commande_et_motif_lisible(self):
        for c in (reglages(), reglages(interrupteur=False), reglages(interrupteur=True)):
            b = {ROSE: {"a_produire": 2}, ORANGE: {"a_produire": 0}, C3: {"a_produire": 21}}
            avant = copy.deepcopy(b)
            secours = hybride.appliquer(c, b, {"K": camp()}, lambda nom: ["K"], NOW, {}, {})
            self.assertEqual((b[C3]["a_produire"], b[C3]["besoin_total"], secours), (0, 21, {C3: set()}))
            self.assertIn("aucun montage commandé", b[C3]["strategie"]["motif"])
            self.assertEqual((b[ROSE], b[ORANGE]), (avant[ROSE], avant[ORANGE]))

    def test_secours_permis_sans_natives_par_reglage_du_compte(self):
        """02/01 : compte en service, natives pas encore lisibles → montages permis seulement si le compte le demande."""
        b = {C3: {"a_produire": 21}}
        secours = hybride.appliquer(reglages(secours_sans_natives=True), b, {"K": camp()}, lambda nom: ["K"], NOW, {}, {})
        self.assertEqual((b[C3]["a_produire"], secours), (21, {C3: {"K"}}))
        b = {C3: {"a_produire": 21}}
        hybride.appliquer(reglages(secours_sans_natives="oui"), b, {"K": camp()}, lambda nom: ["K"], NOW, {}, {})
        self.assertEqual(b[C3]["a_produire"], 0)

    def test_comptes_au_montage_jamais_touches(self):
        for n in (2, 3, 5, 10):
            c = reglages(n, natif=False, interrupteur=True)
            b = {ch["nom"]: {"a_produire": 5} for ch in c["chaines"]}
            avant = copy.deepcopy(b)
            self.assertEqual(hybride.appliquer(c, b, {}, lambda nom: [], NOW, {}, {}), {})
            self.assertEqual(b, avant)

    def test_besoin_calcule_par_le_chef_puis_remis_a_zero(self):
        k = {"capacite": 3, "ok": True, "pause": False, "connexion": "ok"}
        t = {"comptes": {ROSE: dict(k), C3: dict(k)}, "videos": {}}
        b = chef.besoins_comptes(reglages(), t, {"lignes": []}, {}, NOW)
        self.assertGreater(b[C3]["a_produire"], 0)
        hybride.appliquer(reglages(), b, {}, lambda nom: [], NOW, {}, {})
        self.assertEqual(b[C3]["a_produire"], 0)


class Operationnelle(unittest.TestCase):
    def plan(self, camps, biblios, besoin=6, c=None, reg=None):
        with ouvert():
            return hybride.plan_compte(c or reglages(interrupteur=True), C3, besoin, camps, list(camps), biblios, reg or {}, NOW)

    def test_natives_d_abord_aucun_montage(self):
        p = self.plan({"K": camp(True)}, {"K": {"inventaire_avec": [video("v1.mp4"), video("v2.mp4")]}}, besoin=2)
        self.assertEqual((p["natives"], p["montages"], p["campagnes_secours"], p["questions"]), (2, 0, [], []))

    def test_secours_campagne_par_campagne(self):
        camps = {"A": camp(True), "B": camp(True), "C": camp(False), "D": camp(True), "E": camp(True)}
        biblios = {"A": {"inventaire_avec": [video("v1.mp4")]},          # exploitable
                   "B": {"absente_le": "2031-03-01T00:00:00+00:00"},      # absente
                   "C": {"inventaire_avec": [video("v2.mp4")]},          # publication directe interdite
                   "D": {"inventaire_avec": []},                          # vide
                   "E": {"inventaire_avec": [video("petite.mp4", largeur=480, hauteur=854)]}}    # rien d'exploitable
        p = self.plan(camps, biblios, besoin=6)
        self.assertEqual(p["natives"], 1)
        self.assertEqual(p["campagnes_secours"], ["B", "C", "D", "E"])
        self.assertEqual(p["montages"], 5)                               # le reste du besoin, sur ces campagnes seulement
        self.assertEqual(p["detail"]["A"]["mode"], fc.NATIVE)

    def test_inaccessible_durable_bascule_passagere_attend(self):
        vieux = (NOW - timedelta(hours=30)).isoformat()
        p = self.plan({"A": camp(True), "B": camp(True)},
                      {"A": {"etat": "inaccessible", "echecs": 1, "inaccessible_depuis": NOW.isoformat()},
                       "B": {"etat": "inaccessible", "echecs": 5, "inaccessible_depuis": vieux}})
        self.assertEqual((p["attentes"], p["campagnes_secours"]), (["A"], ["B"]))

    def test_publication_directe_inconnue_bloquee_question_sans_bascule(self):
        p = self.plan({"K": camp(None)}, {"K": {"inventaire_avec": [video("v1.mp4")]}})
        self.assertEqual((p["natives"], p["montages"], p["campagnes_secours"], p["questions"]), (0, 0, [], ["K"]))

    def test_version_avec_jamais_inventoriee_on_attend(self):
        """L'inventaire par onglet d'aujourd'hui (version « sans ») ne prouve rien : ni native, ni bascule."""
        p = self.plan({"K": camp(True)}, {"K": {"inventaire": [{"onglet": "Ambiance", "vus": 40}], "versions": ["sans", "avec"]}})
        self.assertEqual((p["natives"], p["montages"], p["attentes"]), (0, 0, ["K"]))
        self.assertEqual(p["detail"]["K"]["motif"], "version_avec_non_inventoriee")

    def test_bleu_prefere_a_qualite_egale_jamais_bloquant(self):
        b = {"K": {"inventaire_avec": [video("j.mp4", "jaune"), video("b.mp4", "bleu"), video("r.mp4", "rose")]}}
        self.assertEqual(self.plan({"K": camp(True)}, b, besoin=1)["detail"]["K"]["couleurs"], ["bleu"])
        self.assertEqual(self.plan({"K": camp(True)}, b, besoin=3)["natives"], 3)           # les autres couleurs passent aussi
        sans_bleu = {"K": {"inventaire_avec": [video("j.mp4", "jaune")]}}
        self.assertEqual(self.plan({"K": camp(True)}, sans_bleu, besoin=1)["natives"], 1)

    def test_le_chef_ne_monte_que_sur_les_campagnes_de_secours(self):
        c = reglages(interrupteur=True)
        lot = [{"campagne": k, "artiste": "a", "morceau": f"m{k}{i}", "titre": f"t{k}{i}", "source": "s", "secondes_artiste": 400}
               for k in ("A", "B") for i in range(3)]
        camps, scores = {"A": camp(True), "B": camp(True)}, {"A": {"note": 80}, "B": {"note": 40}}
        besoins = {ROSE: {"a_produire": 2}, C3: {"a_produire": 4}}
        r = chef.repartir(besoins, lot, camps, scores, Counter(), c, None, None, {C3: {"B"}}, NOW)
        self.assertEqual({j["campagne"] for j in r if j["compte"] == C3}, {"B"})             # jamais la campagne couverte en natif
        self.assertEqual({j["campagne"] for j in r if j["compte"] == ROSE}, {"A"})           # compte au montage : libre
        self.assertEqual([j["compte"] for j in r][-1], C3)                                   # rang : après les comptes en place


class ReserveParCompte(unittest.TestCase):
    def besoins(self, c, noms, capacite=3):
        k = {"capacite": capacite, "ok": True, "pause": False, "connexion": "ok"}
        return chef.besoins_comptes(c, {"comptes": {n: dict(k) for n in noms}, "videos": {}}, {"lignes": []}, {}, NOW)

    def test_sept_jours_trois_par_jour_vingt_et_un_creneaux(self):
        c = reglages(natif=False)
        c["chaines"][2]["reserve_jours"] = 7
        b = self.besoins(c, [ROSE, C3])
        self.assertEqual((b[C3]["objectif_72h"], b[C3]["a_produire"]), (21, 21))
        self.assertEqual(b[ROSE]["objectif_72h"], 9)                     # objectif commun (72 h par défaut) : inchangé
        c["chaines"][2]["reserve_jours"] = 2
        self.assertEqual(self.besoins(c, [ROSE, C3])[C3]["objectif_72h"], 6)
        self.assertEqual(self.besoins(c, [ROSE, C3], capacite=2)[C3]["objectif_72h"], 4)     # suit la fréquence du compte

    def test_absente_ou_invalide_objectif_commun(self):
        base = self.besoins(reglages(natif=False), [ROSE, C3])
        for v in (None, 0, -3, "7", True):
            c = reglages(natif=False)
            c["chaines"][2]["reserve_jours"] = v
            self.assertEqual(self.besoins(c, [ROSE, C3]), base)

    def test_frequence_et_horaires_propres(self):
        c = reglages(natif=False)
        c["chaines"][2].update({"par_jour": 2, "heures": ["12:00", "20:00"]})
        f = {x["nom"]: x["frequence"] for x in fc.lire(c)}
        self.assertEqual((f[C3]["par_jour"], f[C3]["heures"], f[C3]["creneaux_semaine"]), (2, ["12:00", "20:00"], 14))
        self.assertEqual((f[ROSE]["par_jour"], f[ROSE]["heures"], f[ROSE]["creneaux_semaine"]), (3, HEURES, 21))


class AjouterUnCompteNeRetireRien(unittest.TestCase):
    """Même passage, avec puis sans comptes ajoutés : commandes, nombre et rang des comptes en place identiques."""
    LOT = [{"campagne": k, "artiste": "a", "morceau": f"m{k}{i}", "titre": f"t{k}{i}", "source": "s", "secondes_artiste": 400}
           for k in ("A", "B") for i in range(4)]
    CAMPS = {"A": camp(jours=20), "B": camp(jours=1)}
    SCORES = {"A": {"note": 70}, "B": {"note": 55}}

    def jobs(self, n, besoins_places, besoin_nouveaux=30, secours=None):
        c = reglages(max(n, 2), natif=False)
        for ch in c["chaines"][2:]:
            ch.update({"production_apres_les_autres": True, "reserve_jours": 7,
                       "priorite_nouvelles_campagnes": {"jours": 7, "bonus": 0.5}})
        b = {ROSE: {"a_produire": besoins_places[0]}, ORANGE: {"a_produire": besoins_places[1]}}
        b.update({ch["nom"]: {"a_produire": besoin_nouveaux} for ch in c["chaines"][2:]})
        r = chef.repartir(b, self.LOT, self.CAMPS, self.SCORES, Counter(), c, None, None, secours, NOW)
        return [{k: j[k] for k in ("compte", "campagne", "titre", "nb", "note") if k in j} | {"decouverte": j.get("decouverte", False)}
                for j in r]

    def test_commandes_et_rang_des_comptes_en_place(self):
        for places in ((1, 0), (2, 3), (4, 4), (0, 0), (6, 1), (12, 12)):
            base = self.jobs(2, places)
            for n in (3, 5, 10):
                avec = self.jobs(n, places)
                self.assertEqual(avec[: len(base)], base, (places, n))                     # mêmes commandes, même rang, en tête
                self.assertTrue(all(j["compte"] not in (ROSE, ORANGE) for j in avec[len(base):]))

    def test_compte_inactif_ou_sans_besoin(self):
        for places in ((1, 0), (4, 4)):
            self.assertEqual(self.jobs(3, places, besoin_nouveaux=0), self.jobs(2, places))

    def test_besoins_des_comptes_en_place(self):
        k = {"capacite": 3, "ok": True, "pause": False, "connexion": "ok"}
        deux = chef.besoins_comptes(reglages(2), {"comptes": {ROSE: dict(k), ORANGE: dict(k)}, "videos": {}}, {"lignes": []}, {}, NOW)
        for n in (3, 5, 10):
            c = reglages(n, natif=False)
            for ch in c["chaines"][2:]:
                ch["reserve_jours"] = 7
            tous = chef.besoins_comptes(c, {"comptes": {ch["nom"]: dict(k) for ch in c["chaines"]}, "videos": {}}, {"lignes": []}, {}, NOW)
            self.assertEqual({x: tous[x] for x in (ROSE, ORANGE)}, deux)


class NouvellesCampagnes(unittest.TestCase):
    def test_bonus_mesurable_et_reglable(self):
        c = reglages(natif=False)
        self.assertEqual(hybride.bonus_nouveaute(c, C3, camp(jours=0), NOW), 1.0)           # réglage absent : rien
        c["chaines"][2]["priorite_nouvelles_campagnes"] = {"jours": 10, "bonus": 0.5}
        self.assertAlmostEqual(hybride.bonus_nouveaute(c, C3, camp(jours=0), NOW), 1.5)
        self.assertAlmostEqual(hybride.bonus_nouveaute(c, C3, camp(jours=5), NOW), 1.25)
        self.assertEqual(hybride.bonus_nouveaute(c, C3, camp(jours=10), NOW), 1.0)
        self.assertEqual(hybride.bonus_nouveaute(c, C3, camp(jours=40), NOW), 1.0)          # ancienne : note entière, jamais écartée
        self.assertEqual(hybride.bonus_nouveaute(c, ROSE, camp(jours=0), NOW), 1.0)         # les autres comptes : rien
        self.assertEqual(hybride.bonus_nouveaute(c, C3, {"decouverte_le": "?"}, NOW), 1.0)  # date inconnue : jamais supposée récente
        for v in (None, [], {"jours": 0, "bonus": 1}, {"jours": "7", "bonus": 1}, {"jours": 7, "bonus": -1}, {"jours": True, "bonus": True}):
            c["chaines"][2]["priorite_nouvelles_campagnes"] = v
            self.assertEqual(hybride.bonus_nouveaute(c, C3, camp(jours=0), NOW), 1.0)

    def repartir(self, reglage, besoin):
        c = reglages(natif=False)
        if reglage:
            c["chaines"][2]["priorite_nouvelles_campagnes"] = reglage
        lot = [{"campagne": k, "artiste": "a" + k, "morceau": f"m{k}{i}", "titre": f"t{k}{i}", "source": "s", "secondes_artiste": 400}
               for k in ("VIEILLE", "NEUVE") for i in range(3)]
        camps = {"VIEILLE": camp(jours=20), "NEUVE": camp(jours=1)}
        r = chef.repartir({C3: {"a_produire": besoin}}, lot, camps, {"VIEILLE": {"note": 70}, "NEUVE": {"note": 55}}, Counter(), c,
                          None, None, None, NOW)
        return Counter({k: sum(j["nb"] for j in r if j["campagne"] == k) for k in camps})

    def test_la_campagne_recente_passe_devant_sans_abandonner_l_ancienne(self):
        self.assertEqual(self.repartir(None, 1), Counter({"VIEILLE": 1, "NEUVE": 0}))       # aujourd'hui : la meilleure note
        self.assertEqual(self.repartir({"jours": 7, "bonus": 0.5}, 1), Counter({"VIEILLE": 0, "NEUVE": 1}))
        large = self.repartir({"jours": 7, "bonus": 0.5}, 8)
        self.assertGreater(large["NEUVE"], 0)
        self.assertGreater(large["VIEILLE"], 0)                                             # l'ancienne reste servie

    def test_ordre_des_campagnes_du_plan_natif(self):
        c = reglages(interrupteur=True, priorite_nouvelles_campagnes={"jours": 7, "bonus": 0.5})
        camps = {"VIEILLE": camp(True, jours=20), "NEUVE": camp(True, jours=1)}
        b = {k: {"inventaire_avec": [video(k + ".mp4")]} for k in camps}
        with ouvert():
            p = hybride.plan_compte(c, C3, 1, camps, list(camps), b, {}, NOW)
        self.assertEqual((p["detail"]["NEUVE"]["natives"], p["detail"]["VIEILLE"]["natives"]), (1, 0))


class PiloteBleuJamaisPublie(unittest.TestCase):
    """Une vidéo fabriquée avec `--identite neon_bleu` porte `essai` : ni planifiée, ni envoyée à Buffer, ni rattachée."""

    def test_le_montage_force_pose_le_drapeau(self):
        import inspect

        from musique import run
        src = inspect.getsource(run)
        self.assertEqual(src.count('if params.get("essai") or params.get("identite"):'), 2)
        self.assertIn('"neon_bleu"', src)

    def test_garanties(self):
        from musique import agence, controles
        c = {"id": "x", "code": "M9001", "identite": "neon_bleu", "style_paroles": "neon_bleu", "essai": True}
        fiche = {"nom": "Artiste", "accord": True}
        for decision in ({}, {"statut": "approuve"}, {"statut": "approuve", "chaine": C3}):
            self.assertIn("vidéo d'essai (identité visuelle) : jamais publiée", controles.publiable(c, fiche, decision))
        self.assertEqual(agence.etat_clip(c, {"x": {"statut": "approuve"}}), "essai")
        cfg = {"chaines": [{"nom": C3, "service": "tiktok"}], "identites": {C3: {"profil": "neon_bleu", "actif": True}}}
        self.assertEqual(controles.compte_du_style(c, cfg), "")                            # rattachée à aucun compte
        self.assertEqual(controles.compte_du_style({**c, "essai": False}, cfg), C3.lstrip("@"))


if __name__ == "__main__":
    unittest.main()
