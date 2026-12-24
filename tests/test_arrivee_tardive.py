"""Aucun accès réseau. Son silencieux et métadonnées fictives."""
from pathlib import Path
from types import SimpleNamespace
import json
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from agent import bibliotheques as b, taches, base
from musique import agence, recuperation as r


class Arrivee(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.label = self.root / "label"
        self.label.mkdir()
        for d in ("data", "config"):
            (self.root/d).mkdir()
        self.cfg = {"bibliotheques_autorisees":{"azur":[str(self.label)]},
                    "chercher_sur_mac":True, "github_code":"code", "github_donnees":"data"}
        self.a = {"cle":"azur","nom":"Azur","accord":True}
        (self.root/"config/reglages.json").write_text(json.dumps({"artistes":[self.a]}))
        (self.root/"data/campagnes.json").write_text(json.dumps({"campagnes":{"c":{
            "titre":"Azur - Ciel", "statut":"REJOINTE","ressources":[]}}}))
        db = base.Base(self.root/"db.sqlite")
        self.addCleanup(db.c.close)
        self.ctx = SimpleNamespace(donnees=self.root, code=self.root, cfg=self.cfg, reel=True,
            base=db, import_=self.root/"a-importer",mettre_a_jour=lambda *_:False)
        self.rep = {"trouve":True,"isrc":"FR-XYZ-26-00001","duree_s":100}
        for mod, nom, resultat in ((agence,"releases_assets",{}),(agence,"evaluer",{"decision":"PRODUIRE"}),
                                   (agence,"trouver_artiste",self.a),(r,"DOSSIERS_MAC",[])):
            p=patch.object(mod,nom,resultat) if nom=="DOSSIERS_MAC" else patch.object(mod,nom,return_value=resultat)
            p.start()
            self.addCleanup(p.stop)
        p=patch.object(r,"identite_deezer",return_value=self.rep)
        self.lookup=p.start()
        self.addCleanup(p.stop)

    def ajouter(self, nom="piste.flac", code="FRXYZ2600001", duree=100):
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","anullsrc=r=8000:cl=mono",
                        "-t",str(duree),"-metadata","ISRC="+code,str(self.label/nom)],check=True)

    def passage(self):
        return taches.synchroniser(self.ctx,{}).get("locaux",0)

    def test_arrivee(self):
        self.assertEqual(self.passage(),0)
        self.lookup.assert_not_called()
        self.ajouter()
        self.assertEqual(self.passage(),1)
        self.assertEqual(self.passage(),0)
        self.lookup.assert_called_once_with("Azur","Ciel")
        ticket=json.loads(self.ctx.base.prochaine()["params"])
        self.assertEqual((ticket["campagne_id"],ticket["preuve"],ticket["titre"]),("c","ISRC","Ciel"))

    def test_code_different(self):
        self.ajouter(code="FRXYZ2600002")
        self.assertEqual(self.passage(),0)
        self.lookup.assert_called_once()

    def test_extrait_incomplet(self):
        self.ajouter(duree=76)
        self.assertEqual(self.passage(),0)
        self.lookup.assert_called_once()

    def test_indisponible(self):
        self.ajouter()
        self.lookup.side_effect=TimeoutError()
        self.assertEqual(self.passage(),0)
        self.lookup.side_effect=None
        self.assertEqual(self.passage(),1)

    def test_sans_accord(self):
        self.ajouter()
        self.cfg["bibliotheques_autorisees"]={}
        self.assertEqual(self.passage(),0)
        self.lookup.assert_not_called()

    def test_doublons(self):
        self.ajouter()
        self.ajouter("copie.flac")
        self.assertEqual(self.passage(),0)
        self.lookup.assert_called_once()

    def test_pas_de_repli_par_nom_sur_isrc_incorrect(self):
        self.ajouter("azur_ciel.flac", code="FRXYZ2600002")
        with patch.object(r, "DOSSIERS_MAC", [str(self.root)]):
            self.assertEqual(self.passage(),0)

    def test_import_generique_interdit(self):
        self.ctx.import_=self.root/"a-importer"
        self.label=self.ctx.import_/"azur"
        self.label.mkdir(parents=True)
        self.cfg["bibliotheques_autorisees"]["azur"]=[str(self.label)]
        self.ajouter("azur_ciel.flac", code="FRXYZ2600002")
        self.passage()
        self.assertIsNone(self.ctx.base.prochaine())
