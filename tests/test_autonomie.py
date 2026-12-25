"""Scénarios A–G de l'autonomie de production (25/12) — données fictives, aucun réseau, rien de publié."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from musique import agence, production, run

MAINTENANT = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)
TIKTOK = "lecrime_tiktok-7718487370718399777.mp4"


def campagne(titre="LECRIME FEAT GIMS - RED FLAG", **kw):
    return {"c": {"id": "c", "titre": titre, "artiste_ou_streamer": "LECRIME FEAT GIMS", "brief_complet": True,
                  "brief": "Clipping autour du dernier TikTok de Lecrime", "statut": "REJOINTE",
                  "statut_site": "en_cours", "date_fin": "2099-01-01", "budget_restant": 763.55,
                  "ressources": [{"nom": "Red flag", "url": "https://vm.tiktok.com/ZGd4bUbDA/"}], **kw}}


def registre(avec_tiktok=True):
    if not avec_tiktok:
        return {"medias": {}}
    return {"medias": {"t1": {"campagnes": ["c"], "artiste": "lecrime", "type": "tiktok", "titre": "RED FLAG",
                              "duree": 16.0, "statut": "QUALITE_VERIFIEE", "autorisation": "ressource campagne",
                              "qualite": {"ok": True, "audio": True, "video": True},
                              "emplacements": [f"release:banque-lecrime/{TIKTOK}"]}}}


def cfg():
    return {"agence": {"actif": True, "variantes_initiales": 3},
            "artistes": [{"cle": "lecrime", "nom": "Lecrime", "accord": True}]}


class Base(unittest.TestCase):
    def setUp(self):
        reseau = patch("socket.socket.connect", side_effect=AssertionError("réseau interdit"))
        reseau.start()
        self.addCleanup(reseau.stop)

    def passage(self, *, sons=(), banque=None, assets=None, medias=None, clips=None, etat=None, camp=None,
                tracklist=None):
        camp = camp or campagne()
        assets = assets if assets is not None else {"sons": list(sons), "entrees": [], "banque-lecrime": []}
        assets.setdefault("sons", list(sons))
        evs = {"c": {"decision": "PRODUIRE", "artiste": "lecrime", "priorite": 1}}
        with patch.object(agence, "evaluer", lambda c, *a: dict(evs[c.get("id", "c")])):
            return agence.cycle(cfg(), camp, clips or [], {}, etat if etat is not None else {}, list(sons),
                                MAINTENANT, ecrire=False, reg=medias or registre(), assets=assets,
                                banque=banque if banque is not None else {}, tracklist=tracklist,
                                resoudre=lambda a, t: None)


class Scenarios(Base):
    def test_A_son_dispo_images_manquantes(self):
        res = self.passage(sons=["lecrime_red-flag.mp3"], medias=registre(False),
                           banque={"banque-lecrime": {}, "banque-generale": {}})
        self.assertEqual(res["montages"], [])
        self.assertEqual(res["statuts"]["c"], production.EN_ATTENTE_VIDEO_ARTISTE)
        (d,) = res["demandes"]
        self.assertIn("des vidéos de l'artiste pour « RED FLAG »", d["texte"])
        self.assertIn("🔴 Indispensable pour commencer", d["texte"])
        self.assertNotIn("❌ Son complet", d["texte"])          # jamais une ressource déjà là
        self.assertIn("✅ Son complet « RED FLAG » disponible", d["texte"])

    def test_B_images_dispo_son_manquant(self):
        res = self.passage(banque={"banque-lecrime": {TIKTOK: {}, "lecrime_clip.mp4": {}},
                                   "banque-generale": {f"l{i}.mp4": {} for i in range(12)}})
        self.assertEqual(res["montages"], [])                   # plus de montage raccourci sur le TikTok de 16 s
        self.assertEqual(res["statuts"]["c"], production.EN_ATTENTE_AUDIO_COMPLET)
        (d,) = res["demandes"]
        self.assertIn("le morceau complet « RED FLAG »", d["texte"])
        self.assertIn("Vidéo courte disponible", d["texte"])
        self.assertIn("✅ Images de l'artiste disponibles", d["texte"])
        self.assertIn("https://vm.tiktok.com/ZGd4bUbDA/", d["texte"])
        self.assertIn("a-importer/lecrime/lecrime-feat-gims-red-flag", d["texte"])
        self.assertIn("Budget restant : 764 €", d["texte"])

    def test_C_son_et_images_manquants(self):
        res = self.passage(medias=registre(False), banque={"banque-lecrime": {}, "banque-generale": {}})
        self.assertEqual(res["statuts"]["c"], production.EN_ATTENTE_AUDIO_ET_VIDEO)
        (d,) = res["demandes"]                                  # UN seul message pour les deux besoins
        self.assertIn("• des vidéos de l'artiste pour « RED FLAG »", d["texte"])
        self.assertEqual((d["audio"], d["images"]), (["RED FLAG"], ["RED FLAG"]))

    def test_D_tiktok_court_et_son_complet(self):
        res = self.passage(sons=["lecrime_red-flag.mp3"],
                           banque={"banque-lecrime": {TIKTOK: {}}, "banque-generale": {f"l{i}.mp4": {} for i in range(12)}})
        (j,) = res["montages"]
        self.assertEqual((j["mode"], j["source"], j["nb"], j["duree"]), ("son", "lecrime_red-flag.mp3", 3, "30-45"))
        self.assertIn(f"--reference {TIKTOK}", j["options"])  # passage du TikTok retrouvé dans le morceau
        self.assertEqual(res["statuts"]["c"], production.PRET_PRODUCTION)
        self.assertEqual(res["demandes"], [])
        # clip officiel long avec le son : le clip devient la base du montage
        res = self.passage(sons=["lecrime_red-flag.mp4"], banque={"banque-lecrime": {TIKTOK: {}}})
        self.assertEqual(res["montages"][0]["mode"], "base")
        # le moteur de montage refuse toute durée raccourcie, sauf vidéo déjà montée
        self.assertIsNone(run.bornes_duree(16, 30, 45))
        self.assertEqual(run.bornes_duree(140, 30, 45), (30, 45))
        self.assertEqual(run.bornes_duree(16, 30, 45, libre=True), (11.5, 15.5))

    def test_E_album_15_titres_5_disponibles(self):
        titres = [f"Titre {i}" for i in range(1, 16)]
        sons = [f"azur_titre-{i}.mp3" for i in range(1, 6)]
        camp = {"c": {"id": "c", "titre": "AZUR - ALBUM SOLEIL", "artiste_ou_streamer": "AZUR", "brief": "",
                      "brief_complet": True, "statut": "REJOINTE", "statut_site": "en_cours",
                      "date_fin": "2099-01-01", "budget_restant": 1500, "ressources": []}}
        evs = {"c": {"decision": "PRODUIRE", "artiste": "azur", "priorite": 1}}
        with patch.object(agence, "evaluer", lambda c, *a: dict(evs["c"])):
            res = agence.cycle({"agence": {"actif": True, "montages_max_par_passage": 20},
                                "artistes": [{"cle": "azur", "nom": "Azur", "accord": True}]}, camp, [], {}, {},
                               sons, MAINTENANT, reg={"medias": {}}, assets={"sons": sons},
                               banque={"banque-azur": {"azur_promo.mp4": {}}, "banque-generale": {}},
                               tracklist=lambda *a: titres, resoudre=lambda a, t: None)
        lances = {j["titre"] for j in res["montages"]}
        self.assertTrue(lances and lances <= set(titres[:5]))   # les titres prêts partent sans attendre
        (d,) = res["demandes"]                                  # les 10 manquants regroupés en UN message
        self.assertEqual(len(d["audio"]), 10)
        self.assertIn("5 morceau(x) sur 15 prêt(s)", d["texte"])

    def test_F_trois_demandees_une_produite(self):
        lance = (MAINTENANT - timedelta(minutes=50)).isoformat(timespec="seconds")
        etat = {"en_cours": {"c": {"lance_le": lance, "nb": 3, "artiste": "lecrime", "titre": "RED FLAG"}}}
        clip = {"id": "M0101", "code": "M0101", "artiste": "lecrime", "titre_son": "RED FLAG",
                "traite_le": MAINTENANT.isoformat(timespec="seconds"), "video": {"type": "release"}}
        bilan = production.bilan_lancements(etat["en_cours"], [clip])
        self.assertEqual(bilan["c"], {"demande": 3, "produit": 1, "restant": 2, "codes": ["M0101"]})
        # lancement terminé (3 h) : seules les 2 variantes manquantes sont relancées, sans doublon
        etat["en_cours"]["c"]["lance_le"] = (MAINTENANT - timedelta(hours=4)).isoformat(timespec="seconds")
        res = self.passage(sons=["lecrime_red-flag.mp3"], clips=[clip], etat=etat,
                           banque={"banque-lecrime": {TIKTOK: {}, "lecrime_clip.mp4": {}},
                                   "banque-generale": {f"l{i}.mp4": {} for i in range(12)}})
        self.assertEqual([j["nb"] for j in res["montages"]], [2])
        # le moteur produit le nombre demandé même avec un seul passage possible
        self.assertEqual(len(run.completer_variantes([{"debut": 1.0, "fin": 40.0}], 3)), 3)

    def test_G_arrivee_du_fichier_et_reprise(self):
        banque = {"banque-lecrime": {TIKTOK: {}}, "banque-generale": {f"l{i}.mp4": {} for i in range(12)}}
        etat = {}
        res = self.passage(banque=banque, etat=etat)
        (d,) = res["demandes"]
        etat["demandes_notifiees"] = {d["campagne"]: d["empreinte"]}
        res = self.passage(banque=banque, etat=etat)            # même besoin : pas de nouvelle notification
        self.assertEqual(res["demandes"], [])
        res = self.passage(sons=["lecrime_red-flag.mp3"], banque=banque, etat=etat)   # le son arrive
        self.assertEqual(res["statuts"]["c"], production.PRET_PRODUCTION)
        self.assertEqual(len(res["montages"]), 1)
        self.assertEqual(res["demandes"], [])

    def test_partielle(self):
        # un seul visuel d'artiste et pas de lifestyle : 1 vidéo faite, le reste demandé plus tard
        res = self.passage(sons=["lecrime_red-flag.mp3"], medias=registre(False),
                           banque={"banque-lecrime": {"lecrime_clip.mp4": {}}, "banque-generale": {}})
        self.assertEqual([j["nb"] for j in res["montages"]], [1])
        self.assertEqual(res["statuts"]["c"], production.PRODUCTION_PARTIELLE)


if __name__ == "__main__":
    unittest.main()


class DossiersMac(unittest.TestCase):
    """G (côté Mac) : dossier créé par campagne, fichier déposé repris tout seul et rattaché à SA campagne."""
    def setUp(self):
        import json
        import tempfile
        import wave
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import Mock

        from agent.base import Base
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        (d / "data").mkdir()
        (d / "data" / "campagnes.json").write_text(json.dumps({"campagnes": campagne()}), encoding="utf-8")
        dem = production.demande_ressources({**campagne()["c"]}, "lecrime", [production.inventaire(
            "lecrime", "RED FLAG", assets={"sons": []}, banque={"banque-lecrime": {TIKTOK: {}}},
            campagne_videos=[TIKTOK], demande=3)])
        (d / "data" / "agence.json").write_text(json.dumps({"demandes_en_attente": [dem]}), encoding="utf-8")
        self.base = Base(d / "t.db")
        self.addCleanup(self.base.c.close)
        self.ctx = SimpleNamespace(base=self.base, cfg={"github_code": "c", "github_donnees": "d"}, reel=True,
                                   donnees=d, code=d, medias=d / "data" / "medias.json", import_=d / "a-importer",
                                   mettre_a_jour=Mock(return_value=False))
        self.wave, self.Path = wave, Path

    def test_dossier_puis_reprise(self):
        from agent import taches
        with patch.object(taches, "besoins_locaux", return_value=[]):
            r = taches.synchroniser(self.ctx, {})
        rep = self.ctx.import_ / "lecrime" / "lecrime-feat-gims-red-flag"
        self.assertEqual(r["dossiers_campagnes"], 1)
        self.assertEqual(taches.lire_fiche_campagne(rep)["morceaux_manquants"], ["RED FLAG"])
        f = rep / "le son.wav"                                  # le propriétaire dépose, sans rien dire
        with self.wave.open(str(f), "wb") as w:
            w.setparams((1, 2, 44100, 0, "NONE", "NONE"))
            w.writeframes(bytes(44100 * 2))
        with patch.object(taches, "besoins_locaux", return_value=[]):
            r = taches.synchroniser(self.ctx, {})
        self.assertEqual((r["import"], r["dossiers_campagnes"]), (1, 0))
        import json
        job = self.base.prochaine()
        p = json.loads(job["params"])
        self.assertEqual((job["type"], p["artiste"], p["titre"], p["campagne_id"]),
                         ("importer", "lecrime", "RED FLAG", "c"))
        # sous-dossier inconnu (sans fiche) : jamais deviné
        autre = self.ctx.import_ / "lecrime" / "divers"
        autre.mkdir()
        (autre / "x.wav").write_bytes((rep / "le son.wav").read_bytes())
        with patch.object(taches, "besoins_locaux", return_value=[]):
            self.assertEqual(taches.synchroniser(self.ctx, {})["import"], 0)
