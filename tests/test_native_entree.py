"""Entrée d'une vidéo native (version « avec » d'une bibliothèque) dans la chaîne : contrôles, numéro, compte, légende,
validation. Données fictives : aucun fichier, aucune connexion, rien n'est envoyé."""
import copy
import unittest

from musique import fiches_comptes as fc, native_entree as ne, validation

C3, ROSE = "@compte3", "@compte1"
CID, NOW, JOUR = "campagnefictive01", "2031-03-10T12:00:00+00:00", "2031-03-10"


def cfg(actif=True, auto=None, accord=True, **artiste):
    ch = [{"nom": ROSE, "actif": True, "par_jour": 3}, {"nom": "@compte2", "actif": True, "par_jour": 3},
          {"nom": C3, "actif": True, "par_jour": 3, "strategie": {"principale": fc.NATIVE, "secondaire": fc.MONTAGE}}]
    r = {"actif": actif}
    if auto is not None:
        r["validation_auto"] = auto
    return {"chaines": ch, "comptes": {"bibliotheque_native": r}, "hashtags": "#essai",
            "artistes": [{"cle": "artistea", "nom": "Artiste A", "accord": accord, **artiste}]}


def camp(directe=True, **k):
    c = {"statut": "REJOINTE", "statut_site": "en_cours", "budget_restant": 500, "date_fin": "2031-04-01",
         "titre": "ARTISTE A - MORCEAU UN", "artiste_ou_streamer": "ARTISTE A", "brief": "clipping libre", **k}
    if directe is not None:
        c["bibliotheque"] = {"publication_directe": directe}
    return c


def video(nom="v001.mp4", sha="a" * 64, **k):
    return {"onglet": "Ambiance", "nom": nom, "version": "avec", "sha256": sha, "legende": "Artiste A - Morceau Un #essai",
            "morceau": "artistea|morceau un", "texte": {"couleur": "bleu"}, **k}


def info(duree=24.0, l=1080, h=1920, audio=True, **k):
    return {"video": {"largeur": l, "hauteur": h}, "audio": audio, "duree": duree, "octets": 20_000_000, **k}


def prep(c=None, g=None, v=None, i=None, clips=None, reg=None, compte=C3, **k):
    return ne.preparer(c or cfg(), compte, CID, g or camp(), v or video(), i or info(), clips if clips is not None else [],
                       reg if reg is not None else {}, NOW, JOUR, **k)


class Controles(unittest.TestCase):
    def test_tout_bon(self):
        p = prep(clips=[{"code": "M0041"}, {"code": "M0007"}], son={"trouve": True, "correlation": 0.9, "debut": 40.0})
        self.assertTrue(p["ok"])
        c = p["clip"]
        self.assertEqual((c["code"], c["mode"], c["compte_cible"], c["artiste"], c["titre_son"]), ("M0042", "native", C3, "artistea", "MORCEAU UN"))
        self.assertEqual((c["debut"], c["fin"], c["format"], c["duree_libre"]), (40.0, 64.0, "1080x1920", True))
        self.assertEqual(c["version_maitre"], {"sha256": "a" * 64, "reencodee": False})       # fichier d'origine, jamais réencodé
        self.assertEqual(p["decision"], {"campagne": CID, "chaine_prevue": C3, "legende": c["legende"], "native": True})
        self.assertNotIn("statut", p["decision"])                                            # jamais validée d'office

    def test_coupe_par_defaut(self):
        for c in (cfg(actif=False), {**cfg(), "comptes": {}}, {**cfg(), "comptes": {"bibliotheque_native": {"actif": "oui"}}}):
            self.assertIn("stratégie « bibliothèque native » coupée ou compte à montage personnalisé", prep(c)["motifs"])
        self.assertFalse(prep(compte=ROSE)["ok"])                                            # compte au montage

    def test_publication_directe_jamais_supposee(self):
        for d in (None, False, "oui"):
            self.assertIn("publication directe non autorisée explicitement par la campagne", prep(g=camp(d))["motifs"])
        self.assertIn("campagne non rejointe", prep(g=camp(statut="DECOUVERTE"))["motifs"])

    def test_fichier(self):
        cas = ((info(l=720, h=1280), "format 720x1280"), (info(l=1920, h=1080), "format 1920x1080"), (info(duree=75), "durée 75 s"),
               (info(duree=3), "durée 3 s"), (info(audio=False), "qualité insuffisante"), (info(nudite=True), "nudité certaine"),
               (info(silence_max=9), "passage muet"))
        for i, motif in cas:
            m = prep(i=i).get("motifs") or []
            self.assertTrue(any(motif in x for x in m), (motif, m))
        self.assertTrue(any("durée" in x for x in prep(g=camp(limites={"duree_max": 20}))["motifs"]))   # limite du brief
        self.assertTrue(prep(i=info(duree=50), g=camp(limites={"duree_max": 60}))["ok"])
        self.assertIn("ce n'est pas la version « avec » sous-titres", prep(v=video(version="sans"))["motifs"])
        self.assertFalse(prep(v={**video(), "onglet": "Speed up"})["ok"])                     # son modifié

    def test_son_impose_et_accord(self):
        self.assertIn("le son de la vidéo n'est pas retrouvé dans le morceau de la campagne",
                      prep(son={"trouve": False, "correlation": 0.2, "debut": 3.0})["motifs"])
        self.assertTrue(any("accord" in m for m in prep(cfg(accord=False))["motifs"]))
        self.assertTrue(any("accord" in m for m in prep(g=camp(titre="INCONNU - X", artiste_ou_streamer="INCONNU"))["motifs"]))

    def test_meme_video_jamais_deux_fois(self):
        clips, dec, reg = [], {}, {}
        p = prep(clips=clips, reg=reg)
        code = ne.enregistrer(p, clips, dec, reg, {"type": "release", "tag": "clips", "nom": "x.mp4"})
        self.assertEqual((code, clips[0]["video"]["nom"], dec[code]["chaine_prevue"], reg["videos"]["a" * 64]["code"]), ("M0001", "x.mp4", C3, "M0001"))
        m = prep(clips=clips, reg=reg)["motifs"]                                              # même fichier
        self.assertIn("même vidéo déjà enregistrée (M0001)", m)
        self.assertIn("vidéo déjà prise", prep(clips=[], reg=reg)["motifs"])                  # registre seul
        self.assertIn("empreinte du fichier absente : doublon non vérifiable", prep(v=video(sha=""))["motifs"])
        p2 = prep(clips=clips, reg=reg, v=video("v002.mp4", "b" * 64))
        self.assertEqual(p2["clip"]["code"], "M0002")
        self.assertEqual(prep(v=video("v003.mp4", "c" * 64), en_cours=["M0009"])["clip"]["code"], "M0010")

    def test_meme_morceau_meme_jour_autre_compte(self):
        autre = [{"compte": ROSE, "morceau": "artistea|morceau un", "jour": JOUR, "debut": 30.0, "fin": 60.0}]
        self.assertIn("même morceau le même jour sur un autre compte (extrait non distinct)", prep(autres_sorties=autre)["motifs"])
        self.assertIn("même morceau le même jour sur un autre compte (extrait non distinct)",
                      prep(v=video(passage=[50.0, 70.0]), autres_sorties=autre)["motifs"])
        self.assertTrue(prep(v=video(passage=[90.0, 110.0]), autres_sorties=autre)["ok"])     # passages prouvés distincts

    def test_limites_de_campagne(self):
        reg = {"videos": {"x" * 64: {"compte": C3, "campagne": CID, "etat": "publiee"}}}
        self.assertIn("limite de la campagne atteinte", prep(g=camp(limites={"videos_par_compte": 1}), reg=reg)["motifs"])
        self.assertTrue(prep(g=camp(limites={"videos_par_compte": 2}), reg=reg)["ok"])

    def test_rien_n_est_modifie(self):
        clips, reg, c = [{"code": "M0003"}], {"videos": {}}, cfg()
        avant = copy.deepcopy((clips, reg, c))
        prep(c, clips=clips, reg=reg)
        self.assertEqual((clips, reg, c), avant)


class Legende(unittest.TestCase):
    def test_legende_de_la_campagne_gardee(self):
        self.assertEqual((prep()["clip"]["legende"], prep()["clip"]["legende_origine"]), ("Artiste A - Morceau Un #essai", "bibliotheque"))
        p = prep(cfg(tiktok="artistea"))
        self.assertEqual(p["clip"]["legende"], "Artiste A - Morceau Un #essai @artistea")       # mention ajoutée, rien d'autre
        self.assertTrue(prep(cfg(contenu_de_marque=True))["clip"]["legende"].startswith("Publicité · "))

    def test_sans_legende_fournie(self):
        c = prep(v=video(legende=""))["clip"]
        self.assertEqual(c["legende_origine"], "moteur")
        self.assertIn("#ArtisteA", c["legende"])


class Validation(unittest.TestCase):
    def niveau(self, c=None, d=None, g=None, **k):
        p = prep(c)
        clip = {**p["clip"], **k}
        return validation.niveau(clip, {**p["decision"], **(d or {})}, c or cfg(), g or camp(), C3, jour=JOUR)

    def test_attend_le_proprietaire_par_defaut(self):
        n = self.niveau()
        self.assertEqual(n["niveau"], "rouge")
        self.assertTrue(any("validation par le propriétaire" in m for m in n["motifs"]))

    def test_auto_ouverte_jamais_verte(self):
        n = self.niveau(cfg(auto=True))
        self.assertEqual((n["niveau"], n["motifs"]), ("orange", []))
        self.assertTrue(n["avertissements"])

    def test_blocages(self):
        c = cfg(auto=True)
        for k, d, g, motif in (({"controle_natif": {"ok": False}}, None, None, "contrôle de la vidéo native"),
                               ({"version_maitre": {"sha256": "z", "reencodee": False}}, None, None, "version d'origine"),
                               ({"version_maitre": {"sha256": "a" * 64, "reencodee": True}}, None, None, "version d'origine"),
                               ({"format": "720x1280"}, None, None, "format 720x1280"),
                               ({"nudite": True}, None, None, "nudité"),
                               ({}, {"opposition": True}, None, "refusée par le propriétaire"),
                               ({}, {"son_tiktok": "x"}, None, "son TikTok imposé"),
                               ({}, {"chaine_prevue": ROSE}, None, "compte à confirmer"),
                               ({}, None, camp(None), "publication directe non autorisée"),
                               ({}, None, camp(budget_restant=0), "campagne terminée")):
            n = self.niveau(c, d, g, **k)
            self.assertEqual(n["niveau"], "rouge", motif)
            self.assertTrue(any(motif in m for m in n["motifs"]), (motif, n["motifs"]))

    def test_montages_inchanges(self):
        """Une vidéo montée ne passe jamais par le chemin natif."""
        n = validation.niveau({"code": "M0001", "mode": "son", "artiste": "artistea"}, {}, cfg(auto=True), camp(), C3, jour=JOUR)
        self.assertIn("contrôle qualité absent ou en échec", n["motifs"])



class ToleranceParoles(unittest.TestCase):
    """Règle du 02/01 (portée de 20 à 25 % le jour même par le propriétaire) : jusqu'à 25 % d'erreurs sur les mots affichés, la vidéo native reste acceptable."""

    def test_seuil(self):
        c = cfg(auto=True)
        self.assertEqual(ne.erreurs_paroles_max(c), 0.25)
        self.assertTrue(prep(c, v=video(paroles_controle={"mots": 40, "erreurs": 10}))["ok"])           # 25 % : accepté
        m = prep(c, v=video(paroles_controle={"mots": 40, "erreurs": 11}))["motifs"]                    # 27,5 %
        self.assertTrue(any("27 % d'erreurs" in x or "28 % d'erreurs" in x for x in m), m)
        self.assertTrue(prep(c, v=video(paroles_controle={"mots": 40, "erreurs": 11}, paroles_ok=True))["ok"])   # validée par lui
        self.assertTrue(prep(c, v=video())["ok"])                                                        # non comparées : pas de refus ici

    def test_sens_change_toujours_soumis(self):
        m = prep(v=video(paroles_controle={"mots": 40, "erreurs": 1, "sens_change": True}))["motifs"]
        self.assertTrue(any("change gravement le sens" in x for x in m))
        self.assertTrue(prep(v=video(paroles_controle={"mots": 40, "erreurs": 1, "sens_change": True}, paroles_ok=True))["ok"])

    def test_seuil_modifiable_et_valeurs_invalides(self):
        c = cfg()
        c["comptes"]["bibliotheque_native"]["erreurs_paroles_max"] = 0.1
        self.assertFalse(prep(c, v=video(paroles_controle={"mots": 40, "erreurs": 6}))["ok"])
        for x in ("beaucoup", True, -1, 3):
            c["comptes"]["bibliotheque_native"]["erreurs_paroles_max"] = x
            self.assertEqual(ne.erreurs_paroles_max(c), 0.25)
        self.assertFalse(prep(v=video(paroles_controle={"mots": 0, "erreurs": 0}))["ok"])
        self.assertFalse(prep(v=video(paroles_controle={"mots": "x"}))["ok"])

    def test_validation_relit_le_controle(self):
        c = cfg(auto=True)
        p = prep(c, v=video(paroles_controle={"mots": 40, "erreurs": 4}))
        n = validation.niveau(p["clip"], p["decision"], c, camp(), C3, jour=JOUR)
        self.assertEqual(n["niveau"], "orange")
        self.assertTrue(any("4 erreur(s) sur 40" in a for a in n["avertissements"]))
        clip = {**p["clip"], "controle_natif": {**p["clip"]["controle_natif"], "paroles": {"mots": 40, "erreurs": 20}}}
        self.assertEqual(validation.niveau(clip, p["decision"], c, camp(), C3, jour=JOUR)["niveau"], "rouge")
        self.assertEqual(validation.niveau(clip, {**p["decision"], "paroles_ok": True}, c, camp(), C3, jour=JOUR)["niveau"], "orange")


class BoucleTikTok(unittest.TestCase):
    """Règle du 02/01 : une boucle seulement proposée ne bloque pas ; une obligation explicite renvoie à la main."""

    def niveau(self, d=None, g=None, c=None):
        c = c or cfg(auto=True)
        p = prep(c)
        return validation.niveau(p["clip"], {**p["decision"], **(d or {})}, c, g or camp(), C3, jour=JOUR)

    def test_boucle_proposee_publication_automatique(self):
        g = camp(ressources=[{"nom": "BOUCLE TIKTOK A UTILISER", "url": "https://exemple.invalid/son"}])
        self.assertEqual(self.niveau(g=g)["niveau"], "orange")
        self.assertEqual(self.niveau({"son_tiktok": "https://exemple.invalid/son", "son_tiktok_obligatoire": False}, g)["niveau"], "orange")

    def test_obligation_explicite(self):
        self.assertEqual(self.niveau(g=camp(son_tiktok_obligatoire=True))["niveau"], "rouge")
        self.assertEqual(self.niveau({"son_tiktok_ok": True}, camp(son_tiktok_obligatoire=True))["niveau"], "orange")
        self.assertEqual(self.niveau({"son_tiktok": "x"})["niveau"], "rouge")
        self.assertEqual(self.niveau(c={**cfg(auto=True), "son_tiktok_obligatoire": True})["niveau"], "rouge")


if __name__ == "__main__":
    unittest.main()
