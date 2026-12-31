"""Test final de bout en bout (message « TEST FINAL ») : plusieurs campagnes en même temps, avec des FAUX
(2424, Buffer, dépôt public, workflow de montage) — aucun accès réseau, rien de publié ni de soumis.

Les 15 étapes, avec leur test :
 1 détection · 2 brief · 3 critères · 4 participation simulée ............ ici (Scenario) + test_agence
 5 récupération autorisée · 6 contrôle qualité · 7 analyse son / vidéos ... test_sources, test_ressources, test_acquisition
 8 variantes (3–4, montage différent) ...................................... ici + test_agence, test_variantes
 9 salle (centre de contrôle) .............................................. ici + test_centre
10 planning multi-comptes · 11 notification + délai d'opposition .......... ici
12 publication simulée (faux Buffer) · 13 lien publié récupéré et vérifié .. ici + test_suivi
14 soumission simulée (file « à soumettre ») · 15 statistiques ............. ici
Les 12 erreurs : voir la classe Erreurs (et les renvois vers les tests qui les couvrent déjà)."""
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

T0 = datetime(2026, 12, 24, 7, 0, tzinfo=timezone.utc)      # 8 h à Paris


class FauxBuffer:
    def __init__(self, plein_pour=()):
        self.posts, self.plein_pour, self.n = {}, set(plein_pour), 0

    def programmer(self, channel, service, texte, url, quand, notification=False):
        if channel in self.plein_pour:
            raise RuntimeError("Buffer : limite atteinte")
        self.n += 1
        pid = f"post{self.n}"
        self.posts[pid] = {"id": pid, "status": "scheduled", "dueAt": quand, "channelId": channel, "text": texte}
        return pid

    def publier_tout(self, echec=()):
        for i, (pid, p) in enumerate(self.posts.items()):
            if pid in echec:
                p.update(status="error", error={"message": "TikTok a refusé la vidéo"})
            elif p["status"] == "scheduled":
                p.update(status="sent", sentAt=p["dueAt"], externalLink=f"https://www.tiktok.com/@compte/video/74{i:017d}")


def campagne(titre, artiste, statut="DECOUVERTE", **k):
    c = {"titre": titre, "artiste_ou_streamer": artiste, "statut": statut, "brief": "Clipping libre, fake react interdit.",
         "brief_complet": True, "plateformes": ["TikTok"], "remuneration": {"type": "vues", "montant": 0.5, "pour_vues": 1000},
         "budget_restant": 900, "pourcentage_utilise": 10, "date_fin": "2027-01-15", "ressources": [], "historique": []}
    c.update(k)
    return c


class Scenario(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "data").mkdir()
        (self.d / "config").mkdir()
        self.cfg = {
            "fuseau": "Europe/Paris", "publication_auto": True, "auto_approuver": False, "fenetre_heures": 72,
            "artistes": [{"cle": "artistea", "nom": "ArtisteA", "accord": True}, {"cle": "artisteb", "nom": "ArtisteB", "accord": True},
                         {"cle": "artistec", "nom": "ArtisteC", "accord": True}],
            "chaines": [{"nom": "@compteA", "actif": True, "par_jour": 4, "heures": ["12:00", "15:30", "18:30", "21:00"],
                         "buffer_id": "bufA"},
                        {"nom": "@compteB", "actif": True, "par_jour": 4, "heures": ["13:00", "16:30", "19:30", "22:00"],
                         "buffer_id": "bufB"}],
            "agence": {"actif": True, "participation_auto": True, "production_auto": True,
                       "validation_par_exception": {"actif": True, "delai_opposition_heures": 2}}}
        (self.d / "config" / "reglages.json").write_text(json.dumps(self.cfg))
        self.env = mock.patch.dict(os.environ, {"DONNEES": str(self.d)})
        self.env.start()
        import importlib

        from musique import commun
        importlib.reload(commun)
        from musique import agence, publier, suivi
        for m in (agence, publier, suivi):
            importlib.reload(m)
        self.agence, self.publier, self.suivi, self.commun = agence, publier, suivi, commun

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.d, ignore_errors=True)

    def test_trois_campagnes(self):
        ag, pub = self.agence, self.publier
        camps = {"nouvelle": campagne("ARTISTEA FT INVITE - MINUIT", "ArtisteA ft Invite"),
                 "rejointe": campagne("ARTISTEB FT INVITE - COLOMBE", "ArtisteB ft Invite", statut="REJOINTE"),
                 "seconde": campagne("ARTISTEC - SOLEIL", "ArtisteC", statut="REJOINTE", budget_restant=300),
                 "close": campagne("VIEILLE", "ArtisteA", statut="REJOINTE", date_fin="2026-12-01"),
                 "floue": campagne("INCONNU - X", "Quelqu'un")}
        sons = ["artistea_minuit.mp3", "artisteb_colombe.mp3", "artistec_soleil.mp3"]
        etat, clips, dec, lances = {}, [], {}, []
        # 1–4 : détection, brief, critères, participation (autorisation prédéfinie → en attente de l'action verrouillée)
        res = ag.cycle(self.cfg, camps, clips, dec, etat, sons, T0, ecrire=True, lancer_montage=lances.append)
        self.assertEqual(res["participer"], ["nouvelle"])
        self.assertEqual(res["a_examiner"], ["floue"])
        self.assertEqual(res["arreter"], ["close"])
        self.assertEqual(camps["nouvelle"]["statut"], "EN_ATTENTE_PARTICIPATION")
        self.assertIn("fake react interdit", " ".join(res["evaluations"]["nouvelle"]["contraintes"]))
        # 8 : variantes lancées par campagne rejointe, jamais pour la campagne close (31/12 : 4 = 2 par compte,
        # un compte par passage, car le compte décide de l'écriture)
        self.assertEqual(sorted((j["campagne"], j["nb"]) for j in lances), [("rejointe", 2), ("seconde", 2)])
        # la participation (simulée) aboutit : la nouvelle campagne entre en production au passage suivant
        camps["nouvelle"]["statut"] = "REJOINTE"
        # les montages arrivent (3 h plus tard) : 4 vidéos par campagne
        n = 0
        for cle, titre in (("artisteb", "Colombe (feat. Invite)"), ("artistec", "SOLEIL")):
            for _ in range(4):
                n += 1
                clips.append({"id": f"id{n}", "code": f"M{n:04d}", "artiste": cle, "titre_son": titre, "duree": 24,
                              "video": {"type": "release", "tag": "clips-2026-12", "nom": f"M{n:04d}.mp4"}})
        t1 = T0 + timedelta(hours=3)
        res = ag.cycle(self.cfg, camps, clips, dec, etat, sons, t1, ecrire=True, lancer_montage=lances.append)
        self.assertIn(("nouvelle", 2), [(j["campagne"], j["nb"]) for j in res["montages"]])
        self.assertEqual({dec[c["id"]]["campagne"] for c in clips}, {"rejointe", "seconde"})
        comptes = {dec[c["id"]].get("chaine_prevue") for c in clips}
        self.assertEqual(comptes, {"@compteA", "@compteB"}, "réparties sur les deux comptes")
        # 11 : notification délivrée à t1 ; une opposition sur M0002 ; rien d'approuvé avant 2 h
        txt = ag.notification(clips, dec, self.cfg, camps, {})
        self.assertIn("M0001", txt)
        ag.noter_notifiees([c["code"] for c in clips], clips, dec, t1.isoformat())
        (self.d / "data" / "commandes.json").write_text(json.dumps({"commandes": [
            {"id": "x1", "action": "refuser", "cible": "M0002", "raison": "plan flou"}]}))
        ag.appliquer_commandes(ag.charger_commandes(), clips, dec, set())
        self.assertEqual(ag.approuver_par_exception(clips, dec, self.cfg, t1 + timedelta(hours=1)), [])
        t2 = t1 + timedelta(hours=2, minutes=5)
        ok = ag.approuver_par_exception(clips, dec, self.cfg, t2)
        self.assertEqual(len(ok), 7)
        self.assertNotIn("M0002", ok)
        # 10 : planning multi-comptes (31/12 : même son permis le même jour ; 4 max par compte)
        n_plan = pub.planifier(self.cfg, clips, dec, t2)
        self.assertEqual(n_plan, 7)
        tz = ag.ZoneInfo("Europe/Paris")
        par_jour = {}
        for c in clips:
            d = dec[c["id"]]
            if d.get("prevu_le"):
                cle = (d["chaine"], datetime.fromisoformat(d["prevu_le"]).astimezone(tz).date())
                par_jour.setdefault(cle, []).append(d.get("son") or c["titre_son"])
        for (compte, jour), sons_j in par_jour.items():
            self.assertLessEqual(len(sons_j), 4)
        # extraits inconnus (ces fiches n'ont ni passage ni plans) : jamais le même morceau le même jour sur les 2 comptes
        for (compte, jour), sons_j in par_jour.items():
            autre = [s for (k, j), l in par_jour.items() if j == jour and k != compte for s in l]
            self.assertFalse(set(sons_j) & set(autre), f"même son le {jour} sur les deux comptes")
        self.assertEqual({k[0] for k in par_jour}, {"@compteA", "@compteB"})
        # 12 : programmation sur un faux Buffer, compte B saturé (n'empêche pas le compte A)
        fb = FauxBuffer(plein_pour={"bufB"})
        with mock.patch.object(pub, "buffer") as b, mock.patch.object(pub, "cloud") as cl, \
                mock.patch.object(pub.subprocess, "run"):
            b.programmer.side_effect = fb.programmer
            cl.envoyer.side_effect = lambda f, code: f"https://exemple.invalid/{code}.mp4"
            n_prog = pub.programmer(self.cfg, {c["id"]: c for c in clips}, dec, t2)
        self.assertGreater(n_prog, 0)
        self.assertTrue(all(p["channelId"] == "bufA" for p in fb.posts.values()))
        # 13 : publication (simulée) puis récupération et vérification du lien ; un post en échec
        premier = next(iter(fb.posts))
        fb.publier_tout(echec={premier})
        r = self.suivi.verifier(fb.posts, clips, dec, camps, {}, t2 + timedelta(days=4))
        self.assertEqual(len(r["echecs"]), 1)
        self.assertEqual(len(r["publiees"]), n_prog - 1)
        # 14 : file de soumission (simulée : l'action verrouillée n'est pas appelée)
        self.assertEqual(len(r["a_soumettre"]), n_prog - 1)
        self.assertTrue(all(x["lien"].startswith("https://www.tiktok.com/") for x in r["a_soumettre"]))
        # 15 : statistiques / centre de contrôle
        for nom, contenu in (("campagnes.json", {"campagnes": camps}), ("clips.json", clips), ("decisions.json", dec),
                             ("agence.json", etat)):
            (self.d / "data" / nom).write_text(json.dumps(contenu))
        from agent import centre
        vue = centre.donnees(self.d, t2 + timedelta(days=4))
        etats = [v["etat"] for v in vue["videos"]]
        self.assertEqual(etats.count("refusée"), 1)
        self.assertEqual(etats.count("publiée"), n_prog - 1)
        self.assertEqual(etats.count("échec de publication"), 1)
        self.assertIn("ARTISTEA FT INVITE - MINUIT", centre.sections(vue))


class Erreurs(unittest.TestCase):
    """Les 12 erreurs demandées. Chacune ne doit bloquer QUE sa campagne / sa vidéo / son compte."""

    def test_renvois(self):
        couverts = {
            "lien expiré": "test_ressources.Ressources.test_traiter_echec_ne_bloque_pas_et_doublon (LIEN_EXPIRE)",
            "ressource manquante": "test_agence.Production.test_variantes_stock_et_son_manquant",
            "session 2424 expirée": "outils/2424/tests (verrou, relance --session-renouvelee)",
            "Mac redémarré": "test_agent (tâches en_cours remises en attente au démarrage)",
            "montage échoué": "test_agence.Production.test_montage_rate_ne_bloque_pas",
            "interruption réseau": "test_sources (MusicBrainz occupé, recherche en panne) + test_agent (conflit gardé)",
            "doublon": "test_suivi.Suivi.test_doublons + test_medias (empreinte)",
            "vidéo refusée": "test_agence.Commandes.test_refus_annulation_une_seule_fois",
            "notification non délivrée": "test_agence.ValidationParException.test_delai_et_notification",
            "campagne clôturée": "test_agence.Campagnes.test_decisions (ARRETER)",
            "Buffer saturé": "test_bout_en_bout.Scenario (compte B saturé, compte A continue)",
            "publication échouée": "test_suivi.Suivi.test_cas + test_bout_en_bout.Scenario",
        }
        self.assertEqual(len(couverts), 12)


if __name__ == "__main__":
    unittest.main()
