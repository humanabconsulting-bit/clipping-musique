"""Troisième compte et suivants : plus aucune liste de comptes dans le code, tout vient des réglages.
Les deux comptes en place gardent exactement leurs règles ; un compte sans identité active est bloqué ; l'écriture
bleue est une identité de compte comme l'orange. Comptes fictifs (@compte3…) pour tout ce qui est nouveau."""
import hashlib
import re
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from musique import bleu_a6, buffer, chef, comptes, comptes_regles, controle_export, controle_typo, controles, neon, run, suivi2424

RACINE = Path(__file__).resolve().parent.parent
ROSE, ORANGE, C3 = "@clipgamebybon4", "@clipsgamebybon1", "@compte3"
NOW = datetime(2031, 3, 10, 12, tzinfo=timezone.utc)
MOTS = [{"debut": 0.2 + i * 0.5, "fin": 0.6 + i * 0.5, "mot": m} for i, m in enumerate("lumière du matin sur la mer horizon".split())]


def reglages(n=2, actif3=False):
    """Même forme que les réglages réels des deux comptes en place, puis des comptes fictifs bleus."""
    c = {"chaines": [{"nom": ROSE, "service": "tiktok", "buffer_cle": "BUFFER_API_KEY_MUSIQUE", "buffer_id": "a", "actif": True},
                     {"nom": ORANGE, "service": "tiktok", "buffer_cle": "BUFFER_API_KEY_BON1", "buffer_id": "b", "actif": True}],
         "identites": {ROSE: {"profil": "calligraphie_rose", "actif": True, "reference_texte": "M0176"},
                       ORANGE: {"profil": "neon_rouge", "variante": "A6", "actif": True,
                                "ancien_orange_kinetic": {"profil": "orange_kinetic", "actif": False},
                                "ancienne_variante": {"variante": "A5"}}}}
    for i in range(3, n + 1):
        c["chaines"].append({"nom": f"@compte{i}", "service": "tiktok", "buffer_cle": f"BUFFER_API_KEY_COMPTE{i}", "buffer_id": f"c{i}",
                             "actif": actif3})
        c["identites"][f"@compte{i}"] = {"profil": f"style{i}" if i > 3 else "neon_bleu", "teinte": "BLEU_A6_ELECTRIQUE", "actif": True}
    return c


class ComptesEnPlaceIdentiques(unittest.TestCase):
    """Ce que disaient les listes écrites dans le code avant le 02/01, redonné par les réglages."""

    def test_listes_retrouvees_dans_les_reglages(self):
        for n in (2, 3, 5, 10):
            c = reglages(n)
            self.assertEqual(comptes_regles.comptes_musique(c)[:2], (ROSE, ORANGE))                       # COMPTES_MUSIQUE
            self.assertEqual(len(comptes_regles.comptes_musique(c)), n)
            s = comptes_regles.styles_des_comptes(c)
            self.assertEqual({k: s[k] for k in ("calligraphie_rose", "neon_rouge", "orange_kinetic")},       # COMPTES_DU_STYLE
                             {"calligraphie_rose": "clipgamebybon4", "neon_rouge": "clipsgamebybon1", "orange_kinetic": "clipsgamebybon1"})
            self.assertEqual([comptes_regles.reference_typo(c, x) for x in ("clipgamebybon4", "@ClipsGameBybon1")], ["M0176", "A6"])  # REFERENCES
            for nom, profil in ((ROSE, "calligraphie_rose"), (ORANGE, "neon_rouge")):
                self.assertEqual(run.identite_du_compte(c, nom)["profil"], profil)
            self.assertEqual(run.identite_du_compte(c, ORANGE)["variante"], "A6")

    def test_diagnostic_typo_des_deux_comptes(self):
        with tempfile.TemporaryDirectory() as d:
            m = Path(d) / "v.mp4"
            m.write_bytes(b"x")
            orange = {"reference": "A6", "coeur": "#FF4D00", "halos": 2, "animation": [107, 100, 80], "centre": True, "lettre_bord": 1.6}
            for c in (reglages(2), reglages(3), None):                      # None : réglages courants (modèle d'exemple ici)
                p, diag = controle_typo.controler_rendu("clipsgamebybon1", orange, m, 800, test_reference=True, rendu_verifie=True)
                self.assertEqual((diag, controle_typo.diagnostic("clipsgamebybon1", p, m, c)), ("CONTROLES_OK", "CONTROLES_OK"))
                self.assertEqual(controle_typo.diagnostic("clipgamebybon4", p, m, c), "A_VERIFIER")          # preuve orange sur le rose
                self.assertEqual(controle_typo.diagnostic("clipsgamebybon1", {**p, "couleur": "#FF0000"}, m, c), "A_REFAIRE")
                self.assertEqual(controle_typo.diagnostic("inconnu", p, m, c), "COMPTE_A_VERIFIER")

    def test_ecriture_d_un_compte_jamais_sur_un_autre(self):
        ok = {"accord": True}
        self.assertEqual(controles.publiable({"identite": "calligraphie_rose"}, ok, {"chaine_prevue": ROSE}), [])
        self.assertTrue(controles.publiable({"identite": "calligraphie_rose"}, ok, {"chaine_prevue": ORANGE}))
        self.assertTrue(controles.publiable({"identite": "orange_kinetic"}, ok, {"chaine_prevue": ROSE}))
        self.assertEqual(controles.compte_du_style({"identite": "neon_bleu"}, reglages(3)), "compte3")
        self.assertEqual(controles.compte_du_style({"identite": "neon_bleu"}, reglages(2)), "")
        self.assertEqual(controles.compte_du_style({"identite": "neon_rouge", "essai": True}, reglages(3)), "")

    def test_soumissions_seulement_pour_les_comptes_des_reglages(self):
        def lot(compte, cfg):
            lien = f"https://www.tiktok.com/{compte}/video/7000000000000000001"
            dec = dict(statut="publie", campagne="C", chaine=compte, publie_le="2031-03-01T10:00:00+00:00",
                       lien_verifie_le="2031-03-01T11:00:00+00:00", lien_tiktok=lien, soumission_2424="A_SOUMETTRE")
            d = dict(clips=[dict(code="M1", id="1")], decisions={"1": dec}, soumissions={}, reglages=cfg,
                     campagnes={"campagnes": {"C": dict(statut="REJOINTE", budget_restant=100, date_fin="2031-04-01", brief_complet=True)}})
            mode = dict(auto=True, source="studio", par="proprietaire", revision="R", le="2031-03-10T11:00:00+00:00", comptes_exclus=[])
            return suivi2424.candidats_auto(d, [dict(code="M1", campagne="C", lien=lien)], [], mode, NOW.isoformat())
        for n in (2, 3, 5, 10):
            self.assertEqual(lot(ROSE, reglages(n)), {"M1": "R"})
            self.assertEqual(lot(ORANGE, reglages(n)), {"M1": "R"})
        self.assertEqual(lot(C3, reglages(2)), {})                     # compte absent des réglages : jamais soumis
        self.assertEqual(lot(C3, reglages(3)), {"M1": "R"})
        self.assertEqual(lot(ROSE, {}), {})                            # réglages vides : rien (pas de liste de secours)
        self.assertNotIn("clipgamebybon", (RACINE / "musique/suivi2424.py").read_text())
        for f in ("musique/controles.py", "musique/controle_typo.py", "outils/2424/finale.js"):
            self.assertIsNone(re.search(r"=\s*[\[{(][^\n]*clips?gamebybon", (RACINE / f).read_text()), f)


class SansIdentitePasDeRose(unittest.TestCase):
    def test_compte_sans_identite_active_bloque(self):
        c = reglages(3)
        c["identites"][C3]["actif"] = False
        for cfg in (c, reglages(2), {}):
            r = run.identite_du_compte(cfg, C3)
            self.assertNotEqual(r.get("profil"), "calligraphie_rose")
            self.assertIn("sans identité visuelle active", r["bloque"])
            self.assertIn(C3, r["bloque"])
        self.assertFalse(chef.run_identite(c, C3))
        self.assertTrue(chef.run_identite(c, ROSE) and chef.run_identite(c, ORANGE))
        self.assertEqual(run.identite_du_compte(c, ""), {"profil": "calligraphie_rose"})      # aucun compte demandé : comme avant
        self.assertEqual(run.identite_du_compte(c, C3, "neon_rouge"), {"profil": "neon_rouge"})   # essai demandé exprès : comme avant

    def test_teinte_inconnue_bloquee(self):
        c = reglages(3)
        c["identites"][C3]["teinte"] = "BLEU_INCONNU"
        self.assertIn("teinte", run.identite_du_compte(c, C3)["bloque"])
        self.assertIsNone(comptes_regles.reference_typo(c, C3))
        c["identites"][C3]["teinte"] = "BLEU_A6_ROI"                    # teinte de démonstration, non retenue : refusée aussi
        self.assertIn("teinte", run.identite_du_compte(c, C3)["bloque"])


class IdentiteBleue(unittest.TestCase):
    def test_identite_et_reference(self):
        c = reglages(3)
        self.assertEqual(run.identite_du_compte(c, C3)["profil"], bleu_a6.PROFIL)
        self.assertEqual((bleu_a6.TEINTE_RETENUE, comptes_regles.reference_typo(c, C3)), ("BLEU_A6_ELECTRIQUE",) * 2)

    def test_reference_bleue_figee(self):
        """Comme tests/test_reference_orange.py : l'écriture retenue ne change jamais en silence."""
        s = "\n".join(neon.evenements(MOTS, 6, bleu_a6.identite("BLEU_A6_ELECTRIQUE")))
        o = "\n".join(neon.evenements(MOTS, 6, {"variante": "A6"}))
        c = re.compile(r"&H[0-9A-Fa-f]{6,8}&?")
        self.assertEqual(c.sub("", s), c.sub("", o))
        self.assertIn("\\pos(540,", s)
        self.assertEqual(hashlib.sha256(s.encode()).hexdigest(), REFERENCE_BLEUE)

    def test_controle_typographique_meme_exigence_que_l_orange(self):
        c = reglages(3)
        with tempfile.TemporaryDirectory() as d:
            m = Path(d) / "v.mp4"
            m.write_bytes(b"x")
            bleu = {"reference": "BLEU_A6_ELECTRIQUE", "coeur": "#1F9BFF", "halos": 2, "animation": [107, 100, 80], "centre": True, "lettre_bord": 1.6}
            p, _ = controle_typo.controler_rendu(C3, bleu, m, 800, test_reference=True, rendu_verifie=False)
            self.assertEqual(controle_typo.diagnostic(C3, p, m, c), "A_VERIFIER")                       # jamais conforme sur les seuls réglages
            self.assertEqual(controle_typo.diagnostic(C3, {**p, "rendu_verifie": True}, m, c), "CONTROLES_OK")
            for faux in ({"couleur": "#FF4D00"}, {"reference": "A6"}, {"halos": 1}, {"animation": [100, 100, 80]}, {"x": 500},
                         {"largeur_texte": 821}, {"bord": 2}):
                self.assertEqual(controle_typo.diagnostic(C3, {**p, "rendu_verifie": True, **faux}, m, c), "A_REFAIRE", faux)
            self.assertEqual(controle_typo.diagnostic(ORANGE, {**p, "rendu_verifie": True}, m, c), "A_REFAIRE")   # bleu sur l'orange
            self.assertEqual(controle_typo.diagnostic(C3, {**p, "rendu_verifie": True}, m, reglages(2)), "COMPTE_A_VERIFIER")

    def test_lettres_bleues_vues_dans_l_export(self):
        img = np.full((384, 540, 3), 25)
        self.assertFalse(controle_export.mot_visible(img, "neon_bleu"))
        bleu, orange = img.copy(), img.copy()
        bleu[170:200, 150:390] = (30, 154, 254)          # couleur mesurée dans la démonstration
        orange[170:200, 150:390] = (255, 75, 0)
        self.assertTrue(controle_export.mot_visible(bleu, "neon_bleu"))
        self.assertFalse(controle_export.mot_visible(orange, "neon_bleu"))
        self.assertFalse(controle_export.mot_visible(bleu, "neon_rouge"))
        self.assertTrue(controle_export.mot_visible(orange, "neon_rouge"))


class FauxBuffer:
    CLE = ""

    def __init__(self, orgs):
        self.orgs, self.appels = orgs, []

    def organisations(self):
        self.appels.append("organisations")
        return [{"id": o} for o in self.orgs.get(self.CLE, {})]

    def canaux(self, org):
        self.appels.append("canaux")
        return [{"id": i, "name": n, "service": "tiktok"} for i, n in self.orgs[self.CLE][org].items()]

    def etat_canal(self, i):
        return {"isDisconnected": False, "isLocked": False}


class Buffer(unittest.TestCase):
    def test_organisation_de_la_chaine(self):
        b = FauxBuffer({"K": {"o1": {"a": "x"}}})
        b.CLE = "K"
        self.assertEqual(buffer.organisation_de("a", b), "o1")
        self.assertEqual(b.appels, ["organisations"])                   # une organisation : exactement l'appel d'avant
        b = FauxBuffer({"K": {"o1": {"a": "x"}, "o2": {"z": "y"}}})
        b.CLE = "K"
        self.assertEqual((buffer.organisation_de("z", b), buffer.organisation_de("inconnu", b)), ("o2", "o1"))

    def test_compte_en_preparation_releve_prive(self):
        c = reglages(3)
        c["chaines"][2]["buffer_id"] = ""
        b = FauxBuffer({"BUFFER_API_KEY_COMPTE3": {"o": {"id-prive": "compte3", "autre": "ailleurs"}}})
        r = comptes.decouvrir(c, NOW, b)
        self.assertEqual(r, {C3: {"le": NOW.isoformat(timespec="seconds"), "etat": "trouve", "buffer_id": "id-prive", "chaines": 2,
                                  "deja_note": False, "connecte": True}})
        self.assertEqual(b.CLE, "")
        self.assertEqual(comptes.decouvrir(c, NOW, FauxBuffer({}))[C3]["etat"], "introuvable")
        vide = FauxBuffer({})
        self.assertEqual((comptes.decouvrir(reglages(2), NOW, vide), vide.appels), ({}, []))    # comptes en place : aucun appel
        c["chaines"][2]["actif"] = True
        self.assertEqual(comptes.decouvrir(c, NOW, b), {})
        source = (RACINE / "musique/publier.py").read_text()
        self.assertIn('ecrire(DATA / "comptes_a_connecter.json", prep)', source)
        self.assertIn('print(f"Comptes en préparation contrôlés : {len(prep)}', source)            # un nombre, jamais l'identifiant


class Workflows(unittest.TestCase):
    def test_secret_du_troisieme_compte_transmis_sans_affichage(self):
        for f in ("agence", "publier", "drive", "comptes-buffer", "buffer"):
            t = (RACINE / ".github/workflows" / f"{f}.yml").read_text()
            for nom in ("BUFFER_API_KEY_MUSIQUE", "BUFFER_API_KEY_BON1", "BUFFER_API_KEY_COMPTE3", "BUFFER_API_KEY_COMPTE10"):
                self.assertIn(f"{nom}: ${{{{ secrets.{nom} }}}}", t, f)
            for ligne in t.splitlines():                      # un secret n'apparaît que dans une ligne « NOM: ${{ secrets.NOM }} »
                if "secrets.BUFFER_API_KEY" in ligne:
                    self.assertRegex(ligne.strip(), r"^BUFFER_API_KEY_\w+: \$\{\{ secrets\.BUFFER_API_KEY_\w+ \}\}$")
                self.assertIsNone(re.search(r"(echo|print)[^\n]*\$\{?!?BUFFER_API_KEY|toJSON\(secrets\)", ligne), ligne)


REFERENCE_BLEUE = "d6fa87b2e12a783ab08393cb6a14db2acf54f84c296cff81f1d93b4b727c976e"

if __name__ == "__main__":
    unittest.main()


class NouveauCompteApresLesAutres(unittest.TestCase):
    """Un compte à la réserve vide ne doit rien retirer aux comptes en place (réglage `production_apres_les_autres`)."""

    def jobs(self, marque, besoins=None):
        from collections import Counter
        cfg = {"chaines": [{"nom": ROSE}, {"nom": ORANGE}, {"nom": C3, **({"production_apres_les_autres": True} if marque else {})}]}
        lot = [{"campagne": "K", "artiste": "a", "morceau": f"m{i}", "titre": f"t{i}", "source": f"s{i}", "secondes_artiste": 400} for i in range(6)]
        b = besoins or {ROSE: 1, ORANGE: 0, C3: 30}
        r = chef.repartir({n: {"a_produire": v} for n, v in b.items()}, lot, {"K": {"budget_restant": 1000}}, {"K": {"note": 50}}, Counter(), cfg)
        return Counter({n: sum(j["nb"] for j in r if j["compte"] == n) for n in b})

    def test_sans_reglage_le_gros_besoin_passe_devant_et_avec_il_attend(self):
        sans, avec = self.jobs(False), self.jobs(True)
        self.assertEqual(sans[ROSE], 0)                   # comportement d'avant : tout le passage au plus gros besoin
        self.assertEqual(avec[ROSE], 1)                   # servi d'abord
        self.assertGreater(avec[C3], 0)                   # le nouveau compte prend le reste du passage
        self.assertEqual(sum(avec.values()), sum(sans.values()))

    def test_deux_comptes_inchanges(self):
        for b in ({ROSE: 1, ORANGE: 0}, {ROSE: 4, ORANGE: 7}, {ROSE: 0, ORANGE: 0}):
            self.assertEqual(self.jobs(False, b), self.jobs(True, b))


class ChefSansIdentite(unittest.TestCase):
    def besoins(self, c):
        k = {"capacite": 3, "ok": True, "pause": False, "connexion": "ok"}
        t = {"comptes": {ROSE: dict(k), C3: dict(k)}, "videos": {}}
        return chef.besoins_comptes(c, t, {"lignes": []}, {}, NOW)

    def test_aucune_commande_pour_un_compte_sans_identite_active(self):
        c = reglages(3, actif3=True)
        avec = self.besoins(c)
        self.assertGreater(avec[C3]["a_produire"], 0)
        self.assertNotIn("identite_manquante", avec[C3])
        c["identites"][C3]["actif"] = False
        sans = self.besoins(c)
        self.assertEqual((sans[C3]["a_produire"], sans[C3]["identite_manquante"]), (0, True))
        self.assertEqual(sans[ROSE], avec[ROSE])                       # le compte en place : strictement pareil


def test_chef_sans_outils_de_montage():
    """Le passage du chef tourne sans numpy : lire l'identité d'un compte ne doit pas charger le module de montage."""
    import subprocess, sys
    code = ("import sys; sys.modules['numpy'] = None\n"
            "from musique import chef\n"
            "cfg = {'identites': {'@a': {'actif': True, 'profil': 'calligraphie_rose'}}}\n"
            "assert chef.run_identite(cfg, '@a') is True\n"
            "assert chef.run_identite(cfg, '@b') is False\n"
            "assert 'musique.run' not in sys.modules\n")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-400:]
