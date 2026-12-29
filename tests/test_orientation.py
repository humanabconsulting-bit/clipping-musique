import unittest
from unittest.mock import patch
from datetime import date, datetime, timezone
from musique.orientation import plan
from musique.agence import cycle

JOUR=date(2030,1,1)
def fiche(**options):
    return dict(dict(id="f1",titre="Fictif - Aube",statut="REJOINTE",statut_site="en_cours",
                     brief="Promouvoir le single.",brief_complet=True,plateformes=["TikTok"],
                     budget_restant=150,date_fin="2030-02-01"),**options)

def lire(decision="PRODUIRE",jobs=(),**options):
    return plan({"f1":fiche(**options)},{"f1":{"decision":decision}},JOUR,jobs)["fiches"][0]

class Orientation(unittest.TestCase):
    def test_single_youtube(self):
        self.assertEqual(lire(brief="Promouvoir le single. Clip officiel sur YouTube.")["moteur"],"musique")
    def test_album(self):
        self.assertEqual(lire(titre="Fictif - Album test",brief="Choisir trois titres")["format"],"musique")
    def test_stream(self):
        self.assertEqual(lire(brief="Découper le gameplay du streamer sur Twitch")["format"],"streamer")
    def test_emission(self):
        self.assertEqual(lire(brief="Extraire la séquence radio de Planète Rap.")["format"],"emission")
    def test_youtube(self):
        self.assertEqual(lire(brief="Découper cette vidéo YouTube en extraits")["format"],"emission")
    def test_youtube_seul(self):
        self.assertEqual(lire(brief="Lien YouTube https://faux.invalid/react/streamer")["etat"],"examiner")
    def test_reaction(self):
        self.assertEqual(lire(brief="Montrer la réaction du streamer au match")["moteur"],"auto")
    def test_reaction_musicale(self):
        self.assertEqual(lire(brief="Réaction du streamer au nouveau single")["moteur"],"musique")
    def test_pas_fake_react(self):
        self.assertEqual(lire(brief="Promouvoir ce single. SAUF FAKE REACT.")["format"],"musique")
    def test_pas_de_reaction(self):
        self.assertEqual(lire(brief="Promouvoir le morceau sans réaction")["format"],"musique")
    def test_interdiction(self):
        self.assertNotEqual(lire(brief="Réactions interdites. Extraits du live Twitch")["format"],"reaction")
    def test_mixte(self):
        self.assertEqual(lire(brief="Interview et clip officiel")["etat"],"examiner")
    def test_budget(self):
        self.assertEqual(lire("PARTICIPER",statut="DECOUVERTE",statut_site="offre",budget_restant=49.99)["etat"],"offre")
        self.assertEqual(lire("PARTICIPER",statut="DECOUVERTE",statut_site="offre",budget_restant=50)["etat"],"offre")
        self.assertEqual(lire(budget_restant=45)["etat"],"orientation")
    def test_fermeture(self):
        self.assertEqual(lire(date_fin="2029-12-31")["etat"],"exclue")
        self.assertEqual(lire("ARRETER")["etat"],"exclue")
    def test_suspension(self):
        for opt in [dict(budget_restant=0),dict(budget_restant=None),dict(budget_a_confirmer=True),
                    dict(brief_complet=False),dict(statut_site="En attente de décision"),
                    dict(plateformes=[]),dict(date_fin=None),dict(id="autre")]:
            with self.subTest(opt=opt):
                self.assertEqual(lire(**opt)["etat"],"examiner")
    def test_deja_prevu(self):
        self.assertEqual(lire(jobs=[{"campagne":"f1"}])["etat"],"deja_prevue")
    def test_cle_stable(self):
        self.assertEqual(lire()["cle"],lire(budget_restant=101)["cle"])
        self.assertNotEqual(lire()["cle"],lire(brief="Clip officiel, paroles au centre")["cle"])
    def test_mauvaise_fiche_isolee(self):
        r=plan({"erreur":None,"f1":fiche()},{"f1":{"decision":"PRODUIRE"}},JOUR)
        self.assertEqual(r["totaux"],{"examiner":1,"orientation":1})
    def test_confidentialite(self):
        r=lire(brief="Single. https://faux.invalid/confidentiel")
        self.assertNotIn("confidentiel",str(r))
    def test_cycle_reel_sur_fiche_fictive(self):
        args=[{"f1":fiche()},[],{},{},[],datetime(2030,1,1,tzinfo=timezone.utc)]
        with patch("socket.socket.connect",side_effect=AssertionError),patch("subprocess.run",side_effect=AssertionError):
            precedent=cycle({},*args)
            nouveau=cycle({"agence":{"observer_orientation":True}},*args)
        self.assertEqual(nouveau.pop("orientation")["fiches"][0]["format"],"musique")
        self.assertEqual(nouveau,precedent)
    def test_suspensions(self):
        for param in ({"pause":True},{"suspendues":["f1"]}):
            r=plan({"f1":fiche()},{"f1":{"decision":"PRODUIRE"}},JOUR,**param)
            self.assertEqual(r["totaux"],{"pause":1})
            self.assertNotIn("cle",r["fiches"][0])
    def test_en_cours(self):
        r=plan({"f1":fiche()},{"f1":{"decision":"PRODUIRE"}},JOUR,actifs={"f1":{}})
        self.assertEqual(r["totaux"],{"deja_prevue":1})
    def test_bloque(self):
        r=plan({"f1":fiche()},{"f1":{"decision":"PRODUIRE","bloque":"vidéo manquante"}},JOUR)
        self.assertEqual(r["totaux"],{"examiner":1})
    def test_accord_en_attente(self):
        self.assertEqual(lire(participation_en_attente=True)["etat"],"examiner")
    def test_ensemble(self):
        textes=["Single officiel","Découper le gameplay","Planète Rap","Réaction du streamer","Ressource YouTube"]
        c={str(i):fiche(id=str(i),brief=t) for i,t in enumerate(textes)}
        resultat=plan(c,{k:{"decision":"PRODUIRE"} for k in c},JOUR)
        self.assertEqual([x["format"] for x in resultat["fiches"]],["musique","streamer","emission","reaction",None])
        self.assertEqual(len({x["cle"] for x in resultat["fiches"] if "cle" in x}),4)

from musique.agence import regl,evaluer
from musique.file_commune import synchroniser
import sqlite3
import tempfile
from pathlib import Path

class V6(unittest.TestCase):
    def decision(self,budget,**options):
        c=fiche(statut="DECOUVERTE",statut_site="offre",budget_restant=budget,
                remuneration={"type":"vues","montant":1,"pour_vues":1000},**options)
        return evaluer(c,regl({})["criteres"],{"fictif":{"nom":"Fictif","cle":"fictif","accord":True}},
                       datetime(2030,1,1,tzinfo=timezone.utc))["decision"]
    def test_frontiere(self):
        for brief in ("Nouveau single","Gameplay Twitch","Interview radio","Réaction du streamer"):
            with self.subTest(brief=brief):
                self.assertEqual(self.decision(49.99,brief=brief),"PARTICIPER")
                self.assertEqual(self.decision(50,brief=brief),"PARTICIPER")
                self.assertEqual(self.decision(80,brief=brief),"PARTICIPER")
    def test_conditions_maintenues(self):
        self.assertEqual(self.decision(50,plateformes=["autre"]),"IGNORER")
        self.assertEqual(self.decision(50,pourcentage_utilise=95),"PARTICIPER")
        self.assertEqual(self.decision(50,date_fin="2030-01-02"),"IGNORER")
        self.assertEqual(self.decision(50,brief_complet=False),"A_EXAMINER")
    def test_budget_inconnu(self):
        for b in (None,float('nan'),float('inf'),"50"):
            self.assertEqual(self.decision(b),"A_EXAMINER")
    def test_banks(self):
        self.assertEqual(lire(brief="Gameplay Twitch")["compte_suggere"],"@binkstom6clip")
        self.assertEqual(lire(brief="Interview radio")["compte_suggere"],"@binkstom6clip")
        self.assertEqual(lire(brief="Réaction au single")["activite"],"musique")
        self.assertEqual(lire(brief="Réaction au match")["activite"],"streamer")
    def test_reprise(self):
        def lot(**options):
            return plan({"f1":fiche(**options)},{"f1":{"decision":"PRODUIRE"}},JOUR)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'simulation.sqlite'
            db=sqlite3.connect(p)
            self.assertEqual(synchroniser(db,lot(),1),["f1"])
            db.close()
            db=sqlite3.connect(p)
            self.assertEqual(synchroniser(db,lot(budget_restant=49),2),[])
            self.assertEqual(synchroniser(db,lot(budget_restant=0),3),[])
            self.assertEqual(synchroniser(db,lot(),2),[])
            self.assertEqual(db.execute("SELECT actif FROM file_simulee").fetchone(),(0,))
            self.assertEqual(synchroniser(db,lot(),4),["f1"])
            self.assertEqual(synchroniser(db,lot(brief="Gameplay Twitch"),5),["f1"])
            self.assertEqual(db.execute("SELECT moteur,compte FROM file_simulee").fetchall(),[("auto","@binkstom6clip")])
            db.close()
    def test_source_et_doublons(self):
        db=sqlite3.connect(":memory:")
        a=lire()
        with self.assertRaises(ValueError):
            synchroniser(db,dict(simulation=False,fiches=[a]),1)
        with self.assertRaises(ValueError):
            synchroniser(db,dict(simulation=True,fiches=[a,a]),1)
        db.close()
    def test_lot_invalide_annule(self):
        db=sqlite3.connect(":memory:")
        a=lire()
        synchroniser(db,dict(simulation=True,fiches=[a]),1)
        with self.assertRaises(ValueError):
            synchroniser(db,dict(simulation=True,fiches=[lire(brief="Gameplay Twitch"),dict(a,campagne="f2",moteur="inconnu")]),2)
        self.assertEqual(db.execute("SELECT moteur,passage FROM file_simulee").fetchall(),[("musique",1)])
        db.close()

    def test_centime_tous_formats(self):
        for brief in ("Nouveau single","Gameplay Twitch","Interview radio","Réaction du streamer"):
            with self.subTest(brief=brief):
                self.assertEqual(self.decision(0.01,brief=brief,pourcentage_utilise=99.99),"PARTICIPER")
                self.assertEqual(lire("PARTICIPER",statut="DECOUVERTE",statut_site="offre",
                    budget_restant=0.01,pourcentage_utilise=99.99,brief=brief)["etat"],"offre")
    def test_epuise_ou_non_confirme(self):
        for budget in (0,-1,None,False,True):
            self.assertNotEqual(self.decision(budget),"PARTICIPER")
        self.assertNotEqual(self.decision(1,pourcentage_utilise=100),"PARTICIPER")
        self.assertNotEqual(self.decision(1,budget_a_confirmer=True),"PARTICIPER")
    def test_anciens_seuils_et_affichage(self):
        crit=regl({"agence":{"criteres":{"budget_restant_min":100,"pourcentage_utilise_max":90}}})["criteres"]
        c=fiche(statut="DECOUVERTE",statut_site="offre",budget_restant=0.01,pourcentage_utilise=99,
                remuneration={"type":"vues","montant":1,"pour_vues":1000})
        r=evaluer(c,crit,{"fictif":{"nom":"Fictif","cle":"fictif","accord":True}},datetime(2030,1,1,tzinfo=timezone.utc))
        self.assertEqual(r["decision"],"PARTICIPER")
        self.assertIn("0.01 €",r["motifs"][0])

    def test_binks_destination_provisoire(self):
        for brief,moteur in [("Réaction à un son de rap","musique"),("Réaction au single","musique"),
                             ("Clipper son passage à Planète Rap avec le morceau","auto"),
                             ("Gameplay Twitch","auto"),("Découper cette vidéo YouTube","auto")]:
            with self.subTest(brief=brief):
                r=lire(brief=brief)
                self.assertEqual((r["moteur"],r["compte_suggere"]),(moteur,"@binkstom6clip"))
        self.assertIsNone(lire(brief="Promouvoir le single sans réaction")["compte_suggere"])
    def test_file_binks(self):
        db=sqlite3.connect(":memory:")
        r=lire(brief="Réaction à un son de rap")
        synchroniser(db,dict(simulation=True,fiches=[r]),1)
        self.assertEqual(db.execute("SELECT moteur,compte FROM file_simulee").fetchone(),("musique","@binkstom6clip"))
        db.close()
