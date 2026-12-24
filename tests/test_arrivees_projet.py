"""Banques fictives. Aucun service distant, aucune musique."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from agent import clips_2424, taches
from tests import test_clips_2424 as fixtures


class Arrivees(unittest.TestCase):
    setUp = fixtures.Bibliotheque.setUp
    sauver = fixtures.Bibliotheque.sauver
    etat = fixtures.Bibliotheque.etat
    source = fixtures.Bibliotheque.source

    def album(self, absente=False):
        self.camp.update(titre="Azur - Album Soleil", artiste_ou_streamer="Azur", brief="")
        self.sauver()
        (self.r/"config").mkdir()
        (self.r/"config"/"reglages.json").write_text(json.dumps({
            "artistes":[{"cle":"azur","nom":"Azur","accord":True}]}))
        titres = ["Piste "+str(i) for i in range(1,8)]
        sons, registre = [], {}
        for i, titre in enumerate(titres[:-1]):
            nom = "azur_source-" + str(i)*64 + ".flac"
            sons.append(nom)
            registre[str(i)] = dict(campagnes=[self.cid], artiste="azur", titre=titre,
                type="master_audio", qualite=dict(ok=True, audio={"codec":"flac"}),
                autorisation="fictive", statut="QUALITE_VERIFIEE", emplacements=["release:sons/"+nom])
        (self.r/"data"/"medias.json").write_text(json.dumps({"medias":registre}))
        if absente:
            sons.pop()
        with patch("musique.agence.releases_assets", return_value={"sons":sons}), \
             patch("musique.recuperation.tracklist_deezer", return_value=titres), \
             patch("agent.bibliotheques.chercher", return_value=[{"chemin":"fictif"}]):
            return [x["titre"] for x in taches.besoins_locaux(self.ctx, dossiers=[])]

    def test_septieme(self):
        self.assertEqual(self.album(), ["Piste 7"])

    def test_master_disparu(self):
        self.assertCountEqual(self.album(True), ["Piste 6","Piste 7"])

    def test_dossiers(self):
        for dossier in ["Sans sous-titres/Piste A", "Avec sous-titres/Piste A",
                        "Avec sous-titres/Piste B", "Sans sous-titres/.cache"]:
            rep = self.rep/dossier
            rep.mkdir(parents=True)
            (rep/"plan.mp4").write_bytes(b"fictif")
        (self.rep/"Sans sous-titres"/"ailleurs").symlink_to(self.r)
        (self.r/"prive.mp4").write_bytes(b"fictif")
        fichiers = {str(f.relative_to(self.rep)) for f in clips_2424.candidats(self.rep) if f.is_file()}
        self.assertEqual(fichiers, {"Sans sous-titres/Piste A/plan.mp4", "Avec sous-titres/Piste B/plan.mp4"})

    def test_arrivee_tardive(self):
        self.source()
        rep = self.rep/"Sans sous-titres"/"Album"/"Piste"
        rep.mkdir(parents=True)
        fichier = self.f.rename(rep/"plan.mp4")
        with patch.object(clips_2424, "ocr", return_value="aucun texte repéré"):
            clips_2424.synchroniser(self.ctx)
            self.assertEqual([x["sha"] for x in self.etat()["clips"]], [clips_2424.empreinte(fichier)])
            with patch.object(clips_2424, "rendu", side_effect=AssertionError("double rendu")):
                clips_2424.synchroniser(self.ctx)

    def test_sans_sous_titres_corrompu(self):
        self.source()
        sans, avec = [self.rep/nom/"Piste" for nom in ("Sans sous-titres", "Avec sous-titres")]
        for dossier in (sans, avec):
            dossier.mkdir(parents=True)
        fichier = self.f.rename(avec/"plan.mp4")
        (sans/"plan.mp4").write_bytes(b"fichier incomplet")
        with patch.object(clips_2424, "ocr", return_value="texte"):
            clips_2424.synchroniser(self.ctx)
        self.assertEqual(self.etat()["erreurs"], 1)
        clip, = self.etat()["clips"]
        self.assertEqual(clip["sha"], clips_2424.empreinte(fichier))
        self.assertEqual(clip["style"], "original à examiner")
