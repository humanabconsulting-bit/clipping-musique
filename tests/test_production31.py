"""31/12 — stabilisation de la production : les 9 points demandés par le propriétaire."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from musique import agence, controle_montage as cm, controles, paroles_verifiees as pv, publier, run, visuels
from tests.test_agence import MAINTENANT, campagne, cfg

RIEN = lambda *a, **k: None  # noqa: E731
BON4, BON1 = "@clipgamebybon4", "@clipsgamebybon1"


def plan(nom, duree=8.0, origine="generale", **k):
    return dict(nom=nom, duree=duree, origine=origine, largeur=1920, hauteur=1080, mouvement=0.5, **k)


def config(**agence_):
    c = cfg()
    c["chaines"] = [dict(nom=n, actif=True, par_jour=3, heures=["15:30", "18:30", "21:00"], buffer_id=n) for n in (BON4, BON1)]
    c["agence"] = {**(c.get("agence") or {}), **agence_}
    return c


def cycle(c, clips=(), dec=None, etat=None, **k):
    return agence.cycle(c, {"a": campagne("ARTISTEA - MINUIT", "ArtisteA", statut="REJOINTE")}, list(clips), dec or {},
                        etat if etat is not None else {}, ["artistea_minuit.mp3"], MAINTENANT, **k)


class RedFlag(unittest.TestCase):
    """1. L'ambiance n'a qu'un plan : la banque est élargie, le montage aboutit."""
    def choisir(self, banque, tags, faits=()):
        def plans_banque(cle, sources, t=None, invites=None, titre=""):
            return [dict(p) for p in banque if not t or set(t) & set(p.get("tags", []) + p.get("tags_auto", []))]
        c = dict(id="M1", code="M1", mode="son", artiste="lecrime", titre_son="RED FLAG", debut=30, fin=61, paroles="")
        segs = [(i * 1.93, (i + 1) * 1.93, 0.5) for i in range(16)]
        with patch.object(visuels, "plans_banque", plans_banque), patch.object(visuels, "invites_du_son", lambda *a: []), \
                patch.object(run, "_plans_recents", dict):
            x = run._choix_son(c, dict(tags=tags), {}, dict(cle="lecrime", nom="Lecrime"), segs, 720, [], list(faits), RIEN)
        return c, x

    def test_un_seul_plan_pluie(self):
        banque = [plan("pluie.mp4", 13, tags=["pluie"])] + [plan(f"v{i}.mp4") for i in range(20)] + [plan("lecrime_a.mp4", 9, "artiste")]
        c, choix = self.choisir(banque, "pluie,neon")
        self.assertEqual(len(choix), 16)
        self.assertIn("pluie.mp4", [x["nom"] for x in choix])        # l'ambiance reste préférée

    def test_ambiance_suffisante_respectee(self):
        banque = [plan(f"pluie{i}.mp4", 10, tags=["pluie"]) for i in range(12)] + [plan(f"v{i}.mp4") for i in range(20)]
        _, choix = self.choisir(banque, "pluie,neon")
        self.assertTrue(all(x["nom"].startswith("pluie") for x in choix))

    def test_artiste_present_meme_avec_un_seul_clip_deja_beaucoup_utilise(self):
        """Vraies données : le clip officiel (1 fichier de 140 s) servait déjà à 8 variantes et n'était plus jamais choisi."""
        banque = [plan("lecrime_clip.mp4", 140, "artiste")] + [plan(f"v{i}.mp4") for i in range(20)]
        faits = [dict(id=f"M{i}", code=f"M{i}", artiste="lecrime", titre_son="RED FLAG",
                      plans=[dict(nom="v0.mp4", origine="generale"), dict(nom="lecrime_clip.mp4", origine="artiste")]) for i in range(8)]
        _, choix = self.choisir(banque, "", faits)
        siens = [x["depart"] for x in choix if x["origine"] == "artiste"]
        self.assertGreaterEqual(len(siens), 5)
        self.assertEqual(len(set(siens)), len(siens))        # jamais deux fois le même moment

    def test_serie_forcee_par_son_nom_mais_pas_par_l_analyse_d_image(self):
        banque = [plan(f"v{i}.mp4") for i in range(20)] + [plan("lecrime_a.mp4", 60, "artiste")] + \
                 [plan("snow-fall-1.mp4", 18, tags=["snow", "fall"], tags_auto=["nuit"])]
        self.assertEqual(self.choisir(banque, "snow,fall")[0]["composition"]["serie"], "snowfall")
        self.assertIsNone(self.choisir(banque, "nuit")[0]["composition"]["serie"])

    def test_banque_vraiment_vide_echoue_encore(self):
        with self.assertRaises(visuels.VisuelsRefuses):
            self.choisir([plan("v.mp4", 5)], "pluie")

    def test_ouverture_toujours_inedite(self):
        banque = [plan(f"v{i}.mp4") for i in range(20)]
        faits = [dict(id="M0", code="M0", artiste="lecrime", titre_son="RED FLAG", plans=[dict(nom="v3.mp4", origine="generale")])]
        _, choix = self.choisir(banque, "", faits)
        self.assertNotEqual(choix[0]["nom"], "v3.mp4")

    def test_artiste_et_lifestyle_alternent_meme_apres_plusieurs_variantes(self):
        banque = [plan(f"lecrime_{i}.mp4", 40, "artiste") for i in range(2)] + [plan(f"v{i}.mp4") for i in range(20)]
        faits = [dict(id=f"M{i}", code=f"M{i}", artiste="lecrime", titre_son="RED FLAG",
                      plans=[dict(nom=f"v{j}.mp4", origine="generale") for j in range(20)]) for i in range(4)]
        _, choix = self.choisir(banque, "", faits)
        self.assertIn(sum(x["origine"] == "artiste" for x in choix), range(5, 10))

    def test_intro_artiste(self):
        plans = [plan(f"a{i}.mp4", 9, "artiste") for i in range(3)] + [plan(f"v{i}.mp4") for i in range(20)]
        choix = visuels.choisir_plans(plans, [(i * 2.0, i * 2.0 + 2, 0.5) for i in range(15)], "x", intro_artiste=True)
        self.assertEqual([x["origine"] for x in choix[:3]], ["artiste", "artiste", "generale"])
        self.assertEqual({x["origine"] for x in choix[2:]}, {"generale"})


class Echecs(unittest.TestCase):
    """2. Deux échecs identiques → arrêt ; correctif, nouvelles images ou réussite → reprise."""
    def p(self, h, msg="✘ échec : aucun extrait libre assez long au segment 9 (1.927 s)", **k):
        return dict(dict(fin=(MAINTENANT + timedelta(hours=h)).isoformat(), statut="echec", codes=[], moteur="m", matiere=5,
                    params=dict(artiste="artistea", titre="MINUIT"), journal=[dict(niveau="erreur", msg=msg)]), **k)

    def cause(self, *lot, moteur="m", images=5, clips=(), inter=()):
        return cm.echecs_repetes(list(lot), list(inter), list(clips), "artistea", "MINUIT", moteur, images)

    def test_regles(self):
        a, b = self.p(0), self.p(1, "✘ échec : aucun extrait libre assez long au segment 12 (2.1 s)")
        self.assertIn("aucun extrait libre", self.cause(a, b))
        self.assertEqual(self.cause(a), "")
        self.assertEqual(self.cause(a, self.p(1, "✘ échec : autre")), "")
        self.assertEqual(self.cause(a, b, moteur="corrigé"), "")
        self.assertEqual(self.cause(a, b, images=6), "")
        self.assertEqual(self.cause(a, b, self.p(2, codes=["M1"], statut="ok"), clips=[dict(code="M1")]), "")
        self.assertEqual(self.cause(a, dict(b, params=dict(artiste="artistea", titre="AUTRE"))), "")

    def test_ecartees_et_passages_arretes(self):
        clips = [dict(code=f"M{i}", ecartee=True, controle_qualite=dict(motifs=[f"trop proche de M010{i}"])) for i in (1, 2)]
        self.assertIn("trop proche", self.cause(*(self.p(i, codes=[f"M{i}"], statut="ok") for i in (1, 2)), clips=clips))
        x = [dict(artiste="artistea", titre="MINUIT", cause="passage GitHub arrêté (failure)", moteur="m", matiere=5,
                  fin=(MAINTENANT + timedelta(hours=i)).isoformat()) for i in (1, 2)]
        self.assertIn("GitHub", self.cause(inter=x))

    def test_un_passage_en_echec_n_est_pas_compte_deux_fois(self):
        a, b = self.p(0, id="11"), self.p(2, id="22")
        doubles = [dict(id=i, artiste="artistea", titre="MINUIT", cause="passage GitHub arrêté (failure)", moteur="m", matiere=5,
                        fin=(MAINTENANT + timedelta(hours=h)).isoformat()) for i, h in (("11", 1), ("22", 3))]
        self.assertIn("aucun extrait libre", self.cause(a, b, inter=doubles))
        self.assertEqual(self.cause(a, inter=doubles[:1]), "")

    def test_autre_son_et_panne_ancienne(self):
        p = lambda h, src: self.p(h, params=dict(artiste="artistea", titre="MINUIT", source=src))  # noqa: E731
        juge = lambda lot, inter=(), **k: cm.echecs_repetes(lot, list(inter), [], "artistea", "MINUIT", "m", 5, **k)  # noqa: E731
        lot = [p(0, "court.mp3"), p(1, "court.mp3")]
        self.assertTrue(juge(lot, source="court.mp3"))
        self.assertEqual(juge(lot, source="complet.wav"), "")          # nouveau master : le morceau repart
        x = [dict(id=str(i), artiste="artistea", titre="MINUIT", cause="passage GitHub arrêté (failure)", moteur="m", matiere=5,
                  fin=(MAINTENANT + timedelta(hours=i)).isoformat()) for i in (1, 2)]
        self.assertTrue(juge([], x, instant=MAINTENANT + timedelta(hours=3)))
        self.assertEqual(juge([], x, instant=MAINTENANT + timedelta(hours=25, minutes=30)), "")

    def test_echec_vu_plus_de_3_h_apres_le_lancement(self):
        etat = {"en_cours": {"a": dict(lance_le=(MAINTENANT - timedelta(hours=5)).isoformat(), nb=1, run_id=7,
                                       artiste="artistea", titre="MINUIT")}}
        c = config(actif=True, production_auto=True)
        with patch("musique.commun.lire", lambda f, d=None: d):
            cycle(c, etat=etat, ecrire=True, lancer_montage=lambda j: 1, statut_run=lambda i: ("completed", "failure"))
        self.assertEqual(len(etat["interruptions"]), 1)

    def test_un_morceau_arrete_ne_prend_pas_la_place_d_un_autre(self):
        m, i = cm.empreinte_moteur(), cm.matiere(Path("absent"), "artistea")
        lot = [self.p(-2, moteur=m, matiere=i), self.p(-1, moteur=m, matiere=i)]
        vrai = agence.besoins
        def besoins(ev, ca, cl, de, en, a, *x, **k):
            j = vrai(ev, ca, cl, de, en, a, *x, **k)
            return (j + [dict(j[0], titre="AUTRE")])[: a["montages_max_par_passage"]]
        with patch.object(cm, "matiere", lambda *a: i), patch.object(agence, "besoins", besoins):
            r = cycle(config(montages_max_par_passage=1), passages=lot)
        self.assertEqual([j["titre"] for j in r["montages"]], ["AUTRE"])

    def test_cycle_ne_relance_plus(self):
        m, i = cm.empreinte_moteur(), cm.matiere(Path("absent"), "artistea")
        lot = [self.p(-2, moteur=m, matiere=i), self.p(-1, moteur=m, matiere=i)]
        with patch.object(cm, "matiere", lambda *a: i):
            r = cycle(config(), passages=lot)
            self.assertEqual(r["montages"], [])
            self.assertIn("arrêté", r["evaluations"]["a"]["bloque"])
            self.assertEqual(len(cycle(config(), passages=lot[:1])["montages"]), 1)


class Comptes(unittest.TestCase):
    """3 et 4. Compte choisi avant le montage ; écriture du bon compte."""
    def test_compte_dans_la_commande(self):
        j = cycle(config())["montages"][0]
        self.assertEqual((j["compte"], j["nb"]), (BON4, 2))
        self.assertIn(f"--compte {BON4}", j["options"])

    def test_repartition_pause_et_compatibilite(self):
        clips = [dict(id=f"i{k}", code=f"M{k}", artiste="artistea", titre_son="MINUIT", compte_cible=BON4, duree=35,
                      video=dict(type="release")) for k in range(2)]
        self.assertEqual(cycle(config(), clips)["montages"][0]["compte"], BON1)
        self.assertEqual(cycle(config(comptes_en_pause=[BON4]))["montages"][0]["compte"], BON1)
        r = cycle(config(comptes_en_pause=[BON4, BON1]))
        self.assertEqual(r["montages"], [])
        self.assertIn("aucun compte", " ".join(r["evaluations"]["a"]["motifs"]))

    def test_ecriture(self):
        rose, orange = dict(identite="calligraphie_rose"), dict(identite="neon_rouge")
        ok = dict(accord=True)
        self.assertEqual(controles.publiable(rose, ok, dict(chaine_prevue=BON4)), [])
        self.assertTrue(controles.publiable(rose, ok, dict(chaine_prevue=BON1)))
        self.assertTrue(controles.publiable(orange, ok, dict(chaine_prevue=BON4)))
        self.assertEqual(controles.publiable({}, ok, dict(chaine_prevue=BON4)), [])      # anciennes vidéos
        base = {"@clipgamebybon4": dict(profil="calligraphie_rose", actif=True), "@clipsgamebybon1": dict(profil="neon_rouge", actif=True)}
        for nom, profil in ((BON4, "calligraphie_rose"), (BON1, "neon_rouge")):
            self.assertEqual(run.identite_du_compte(dict(identites=base), nom)["profil"], profil)


class BonCompte(unittest.TestCase):
    """Orange sur Bon1, rose sur Bon4 : aussi au planning et pour « publier maintenant »."""
    def setUp(self):
        self.c = config()
        self.c["artistes"] = [dict(cle="artistea", nom="ArtisteA", accord=True)]
        self.clip = dict(id="M1", code="M1", artiste="artistea", titre_son="X", identite="neon_rouge", duree=35, score=1,
                         video=dict(type="release", tag="t", nom="a.mp4"))

    def test_planning_sans_compte_prevu(self):
        dec = {"M1": dict(statut="approuve")}
        with patch.object(publier, "lire", lambda f, d=None: d):
            publier.planifier(self.c, [self.clip], dec, MAINTENANT)
        self.assertEqual(dec["M1"].get("chaine"), BON1)
        self.assertNotIn("bloque", dec["M1"])

    def test_maintenant_refuse_le_mauvais_compte(self):
        faux = lambda f, d=None: [self.clip] if f == publier.CLIPS else {"M1": dict(statut="approuve", chaine=BON1)}  # noqa: E731
        with patch.object(publier, "reglages", lambda: self.c), patch.object(publier, "lire", faux), \
                patch.object(publier.buffer, "programmer") as envoi, patch.object(publier.subprocess, "run") as sh:
            for x in ("M1", "M1@clipgamebybon4"):
                with self.assertRaises(SystemExit) as e:
                    publier.maintenant_code(x)
                self.assertIn("bloquée", str(e.exception))
        envoi.assert_not_called(); sh.assert_not_called()

    def test_validation_efface_l_ancien_blocage(self):
        dec = {"M1": dict(bloque=["paroles incertaines"])}
        agence.appliquer_commandes([dict(id="1", action="approuver", code="M1", cible="M1", le=MAINTENANT.isoformat(),
                                         raison=agence.PAROLES_RELUES)], [self.clip], dec, set())
        self.assertTrue(dec["M1"]["paroles_ok"])
        self.assertNotIn("bloque", dec["M1"])


class Paroles(unittest.TestCase):
    """6 et 8. Paroles incertaines bloquées ; corrections du propriétaire jamais perdues."""
    def test_blocage_et_case_cochee(self):
        c = dict(id="i", code="M1", paroles_a_verifier=True)
        d = {"i": dict(statut="en_attente")}
        self.assertTrue(controles.publiable(c, dict(accord=True), d["i"]))
        cmd = dict(id="1", action="approuver", cible="M1", le="2026-12-31T00:00:00Z", raison="")
        agence.appliquer_commandes([cmd], [c], d, set())
        self.assertTrue(controles.publiable(c, dict(accord=True), d["i"]))       # validée sans relire les paroles
        agence.appliquer_commandes([dict(cmd, id="2", raison="[paroles relues] ok")], [c], d, set())
        self.assertEqual(controles.publiable(c, dict(accord=True), d["i"]), [])

    def test_correction_pendant_le_montage(self):
        base = {}
        pv.corriger("k", 0, 10, [[1, "juste"]], base=base)
        ecrits = {}
        etat = dict(prets=[dict(paroles_auto=dict(cle="k", debut=5, origine="whisper", mots=[
            dict(debut=1, fin=2, mot="faux", confiance="moyenne"), dict(debut=8, fin=9, mot="suite", confiance="moyenne")]))])
        with patch.object(pv, "_lecture_stricte", lambda: json.loads(json.dumps(base))), \
                patch.object(run, "ecrire", lambda f, x: ecrits.update(x)):
            run._garder_paroles(etat, RIEN)
        self.assertEqual([(m["mot"], m["statut"]) for m in ecrits["k"]["mots"]], [("juste", "valide"), ("suite", "auto")])
        self.assertEqual(ecrits["k"]["zones_valides"], [[0, 10]])
        self.assertNotIn("paroles_auto", etat["prets"][0])


class Masters(unittest.TestCase):
    """7. Un master n'est supprimé que si la publication est prouvée."""
    def supprimes(self, d, statut):
        c = dict(id="i", code="M1", video=dict(type="release", tag="t", nom="a.mp4"))
        d = dict(dict(statut="publie", publie_le="2026-01-01T00:00:00Z", buffer={"b": dict(post="p", prevu="2026-01-01T00:00:00+00:00")}), **d)
        with patch.object(publier.subprocess, "run") as r, patch.object(publier.buffer, "organisations", return_value=[dict(id="o")]), \
                patch.object(publier.buffer, "posts", return_value=[dict(id="p", status=statut)]), \
                patch.object(publier, "lire", return_value={}), patch("builtins.print"):
            r.return_value.returncode = 0
            publier.nettoyer(config(), [c], {"i": d}, datetime(2026, 2, 1, tzinfo=timezone.utc))
        return c["video"]["type"] == "supprime"

    def test_preuves(self):
        self.assertTrue(self.supprimes({}, "sent"))
        self.assertFalse(self.supprimes({}, "error"))
        self.assertFalse(self.supprimes({}, "scheduled"))
        self.assertFalse(self.supprimes(dict(echec_publication="refusé", lien_tiktok="x"), "scheduled"))
        self.assertTrue(self.supprimes(dict(lien_tiktok="x"), "autre"))


class Pauses(unittest.TestCase):
    """9. Le chef d'agence obéit aux pauses de Studio, pas seulement à celles des réglages."""
    def test_pause_studio(self):
        lances = []
        c = config(actif=True, production_auto=True)
        def passe(cmds):
            lances.clear()
            cycle(c, ecrire=True, lancer_montage=lambda j: lances.append(j) or 1, commandes=cmds)
            return len(lances)
        with patch("musique.commun.lire", lambda f, d=None: d):
            self.assertEqual(passe([]), 1)
            self.assertEqual(passe([dict(action="pause")]), 0)
            self.assertEqual(passe([dict(action="pause"), dict(action="reprise")]), 1)
            self.assertEqual(passe([dict(action="pause_campagne", cible="a")]), 0)
            passe([dict(action="pause_compte", cible=BON4)])
            self.assertEqual(lances[0]["compte"], BON1)


if __name__ == "__main__":
    unittest.main()
