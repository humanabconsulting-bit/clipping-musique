"""Chantier 4 (31/12) : paroles, bibliothèque des morceaux, ouverture sur l'artiste, contrôle du fichier exporté.
Les 18 situations demandées par le propriétaire (la 18e, côté Studio, est dans clipping-studio). Paroles inventées."""
import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from musique import agence, artistes_sources, calage, controle_export, controles, morceaux, ouverture, paroles, recherche_paroles as rp, run
from musique import paroles_verifiees as pv

MUET = lambda *a, **k: None  # noqa: E731
MOTS = ("lune rouge sur la ville je marche seul vers demain le vent porte mon nom comme un tambour lointain "
        "sous les lampes jaunes on compte les pas perdus chacun garde son secret dans une poche trop petite").split()


def chant(mots, debut=0.0, pas=0.3, proba=0.9):
    return [{"debut": round(debut + k * pas, 3), "fin": round(debut + k * pas + pas * 0.8, 3), "mot": m, "proba": proba,
             "phrase": False} for k, m in enumerate(mots)]


def lignes(mots, par=6, debut=None, pas=0.3):
    return [{"debut": None if debut is None else round(debut + k * pas, 2), "texte": " ".join(mots[k:k + par])}
            for k in range(0, len(mots), par)]


class Paroles(unittest.TestCase):
    def test_01_fiables(self):
        e = chant(MOTS)
        m, r = calage.caler(lignes(MOTS, debut=0), e, 12, 0)
        self.assertEqual([w["mot"] for w in m], MOTS)
        self.assertGreater(r["accord"], 0.95)
        self.assertEqual(calage.controler(m, 12, e)["etat"], "ok")

    def test_02_quelques_mots_incertains(self):
        entendu = [("euh" if k % 9 == 4 else m) for k, m in enumerate(MOTS)]
        e = chant(entendu)
        m, _ = calage.caler(lignes(MOTS, debut=0), e, 12, 0)
        self.assertNotEqual(calage.controler(m, 12, e)["etat"], "defectueux")     # incertitude mineure : jamais bloquante
        self.assertEqual([w["mot"] for w in m if w["mot"] in MOTS][:5], MOTS[:5])

    def test_03_rap_tres_rapide(self):
        rapide = MOTS * 3
        e = chant(rapide, pas=0.125)                                              # 8 mots par seconde, réellement chantés
        m, _ = calage.caler(lignes(rapide, debut=0, pas=0.125), e, 13, 0)
        self.assertNotEqual(calage.controler(m, 13, e)["etat"], "defectueux")

    def test_04_refrain_repete(self):
        refrain = "on revient toujours plus fort oh oui".split()
        tout = refrain + MOTS[:18] + refrain + MOTS[18:] + refrain
        e = [w for w in chant(tout) if w["debut"] >= 7.4]                         # passage pris au milieu du morceau
        e = [dict(w, debut=w["debut"] - 7.4, fin=w["fin"] - 7.4) for w in e]
        for debut in (0, None):                                                   # avec et sans horaires
            m, _ = calage.caler(lignes(tout, debut=debut), e, 10, 7.4)
            c = calage.controler(m, 10, e)
            self.assertNotEqual(c["etat"], "defectueux", c)
            self.assertLessEqual(c["mesures"]["debit_max"], 5)

    def test_05_featuring(self):
        self.assertIn("NUIT BLEUE", rp.variantes_titre("Artiste", "NUIT BLEUE (feat. Autre)"))
        x = {"trackName": "Nuit bleue (feat. Autre)", "artistName": "Artiste, Autre", "plainLyrics": "a", "duration": 100}
        self.assertIsNotNone(rp.noter(x, "Artiste", "NUIT BLEUE", 100))
        self.assertIsNone(rp.noter(dict(x, artistName="Un Troisième"), "Artiste", "NUIT BLEUE", 100))
        self.assertIsNone(rp.noter(dict(x, trackName="Nuit bleue (sped up)"), "Artiste", "NUIT BLEUE", 100))

    def test_06_plusieurs_langues(self):
        mixte = "wallah je t'ai dit khoya no stress we run the city حبيبي ça va aller mon frère انا هنا tonight".split()
        e = chant(mixte)
        m, _ = calage.caler(lignes(mixte, debut=0), e, 7, 0)
        self.assertEqual([w["mot"] for w in m], mixte)
        self.assertEqual(calage.controler(m, 7, e)["etat"], "ok")

    def test_07_intro_instrumentale(self):
        e = chant(MOTS, debut=14)                                                 # 14 s de musique avant la voix
        m, _ = calage.caler(lignes(MOTS, debut=14), e, 26, 0)
        c = calage.controler(m, 26, e)
        self.assertEqual(c["etat"], "ok", c)
        self.assertGreaterEqual(m[0]["debut"], 13.5)

    def test_08_absence_anormale(self):
        e = chant(MOTS * 4)
        c = calage.controler([w for w in e if w["debut"] > 30], 45, e)
        self.assertEqual(c["etat"], "defectueux")
        self.assertIn("absence_chant", {x["genre"] for x in c["anomalies"]})

    def test_09_cent_mots_au_meme_instant(self):
        e = chant(MOTS * 4)
        tas = [dict(w, debut=30.4 + k * 0.004, fin=30.41 + k * 0.004) for k, w in enumerate(e[:100])]
        c = calage.controler(tas, 45, e)
        self.assertEqual(c["etat"], "defectueux")
        self.assertIn("concentration", {x["genre"] for x in c["anomalies"]})

    def test_10_changement_de_passage(self):
        c = {"code": "M9", "id": "M9", "debut": 10.0, "fin": 45.0, "mode": "son", "artiste": "a", "source_passage": "auto", "type": "drop"}
        neuf = {"debut": 60.0, "fin": 95.0, "score": 1, "type": "couplet", "details": {}}
        with mock.patch.object(run, "_registre", return_value=(None, [])), mock.patch.object(run.passages, "choisir", return_value=[neuf]):
            self.assertTrue(run._autre_passage(c, {"candidats": [c]}, {}, {}, [(10.0, 45.0)], MUET))
            self.assertEqual((c["debut"], c["fin"]), (60.0, 95.0))
            c.update(debut=10.0, fin=45.0, source_passage="impose")                # imposé par le brief : jamais déplacé
            self.assertFalse(run._autre_passage(c, {"candidats": [c]}, {}, {}, [(10.0, 45.0)], MUET))
            self.assertEqual(c["debut"], 10.0)

    def test_titres_symboles_et_sous_titres(self):
        srt = "1\n00:00:01,500 --> 00:00:03,000\nlune rouge\n\n2\n00:01:04,000 --> 00:01:05,000\n<i>sur la ville</i>\n"
        self.assertEqual(paroles.lignes_de(srt), [{"debut": 1.5, "texte": "lune rouge"}, {"debut": 64.0, "texte": "sur la ville"}])
        self.assertEqual(rp.du_brief("Postez 3 vidéos\nParoles :\nun\ndeux"), "")                        # trop court : pas des paroles
        self.assertEqual(len(rp.du_brief("Paroles :\n" + "\n".join("ligne %d" % i for i in range(8))).splitlines()), 8)


class Audit(unittest.TestCase):
    """Compléments de l'audit du 31/12 : écart nul par défaut, réécoute, mauvais passage, sources successives, reprise."""

    def test_debut_attend_la_voix(self):
        L = [{"debut": 21.58, "texte": "Quand les problèmes toquent à la porte l'amour passe par la fenêtre"}, {"debut": 26.69, "texte": "Y'a que maman"}]
        sans = calage.caler_sur_lignes(L, [], 40, 20.18, 0.0)
        avec = calage.caler_sur_lignes(L, [], 40, 20.18, 0.0, [[3.4, 30.0]])
        self.assertAlmostEqual(sans[0]["debut"], 1.4, delta=0.05)
        self.assertAlmostEqual(avec[0]["debut"], 3.2, delta=0.05)
        self.assertLess(avec[11]["debut"], 6.51)
        self.assertAlmostEqual(calage.caler_sur_lignes(L, [], 40, 20.18, 0.0, [[1.2, 30.0]])[0]["debut"], 1.4, delta=0.05)
        mots = [{"mot": f"m{k}", "debut": 0.2 + k * .4, "fin": 0.5 + k * .4} for k in range(12)]
        self.assertIn("sans_voix", [a["genre"] for a in calage.controler(mots, 6, [], [[3.4, 6.0]])["anomalies"]])

    def test_essai_ne_bloque_rien(self):
        from musique import variantes
        c = [{"code": "M1", "artiste": "a", "titre_son": "T", "essai": True}, {"code": "M2", "artiste": "a", "titre_son": "T"}]
        self.assertEqual([x["code"] for x in variantes.meme_son(c, "a", "T")], ["M2"])

    def test_images_neuves(self):
        """Correction avec d'autres images : aucun moment déjà montré ; banque trop petite → les plus anciennes d'abord."""
        from unittest import mock
        from musique import run
        vus = []

        def choisir(*a, reservees=None):
            vus.append(reservees)
            if reservees and len(reservees.get("p", [])) > 1:
                raise run.visuels.VisuelsRefuses("trop peu")
            return ["ok"]
        with mock.patch.object(run.visuels, "choisir_plans", choisir):
            r = run._choisir_libres([], [], {"id": "x"}, [], {}, {}, {}, [], None, MUET, False,
                                    [{"p": [(0, 1), (2, 3)]}, {"p": [(2, 3)]}, {}])
        self.assertEqual(r, ["ok"])
        self.assertEqual([len(v["p"]) for v in vus], [2, 1])

    def test_ouverture_de_face_et_seul(self):
        """M0214 s'ouvrait sur un profil sous capuche, M0209 et M0215 sur un groupe."""
        def a(taille, face, autour=1):
            vues = [[round(k * .25, 2), [960, 400, 200, taille * 1080], autour if k == 14 else 1, 500.0, 100.0, face] for k in range(40)]
            return {"version": ouverture.VERSION, "largeur": 1920, "hauteur": 1080, "duree": 10.0, "vues": vues}
        f = lambda *x: ouverture.fenetres(a(*x), 1.5)[0]  # noqa: E731
        self.assertTrue(f(0.3, 0.4)["net"] and f(0.3, 0.4)["seul"])
        self.assertFalse(f(0.3, 0.1)["net"])                       # profil
        self.assertFalse(f(0.3, None)["net"])                      # jamais mesuré de face
        loin = [x for x in ouverture.fenetres(a(0.15, 0.4, 3), 1.5) if 1 <= x["depart"] <= 5]
        self.assertTrue(loin and not any(x["seul"] for x in loin))    # d'autres personnes juste avant ou après

    def test_ecart_nul_prefere(self):
        lignes = [{"debut": 4.0 * k, "texte": f"alpha{k} bravo{k} charlie{k} delta{k}"} for k in range(6)]
        e = [{"debut": 4.0 * k + i, "fin": 4.0 * k + i + .3, "mot": f"{m}{k}"} for k in range(6) for i, m in enumerate(("alpha", "bravo", "charlie", "delta"))]
        self.assertEqual(calage.decalage_lignes(lignes, e, 0)["ecart"], 0.0)
        e[0]["debut"] = 23.0                                                   # un mot mal entendu ne décale pas tout
        self.assertEqual(calage.decalage_lignes(lignes, e, 0)["ecart"], 0.0)
        loin = [dict(w, debut=w["debut"] + 6) for w in e[1:]]                   # vraie autre intro : l'écart est retrouvé
        self.assertAlmostEqual(calage.decalage_lignes(lignes, loin, 0)["ecart"], 6.0, delta=1)   # le calage au mot près se fait ensuite

    def test_refrain_au_mauvais_passage(self):
        ici = [f"montagne{k}" for k in range(32)]
        ailleurs = [f"rivière{k}" for k in range(32)]
        e = [{"debut": .5 * k, "fin": .5 * k + .3, "mot": m} for k, m in enumerate(ici + ailleurs)]
        inverse = [{"debut": .5 * k, "fin": .5 * k + .3, "mot": m} for k, m in enumerate(ailleurs + ici)]
        genres = lambda m: {(x["genre"], x["gravite"]) for x in calage.controler(m, 32, e)["anomalies"]}
        self.assertIn(("mauvais_passage", "grave"), genres(inverse))
        self.assertFalse(any(g == "mauvais_passage" for g, _ in genres(e)))

    def test_ecoute_incomplete_jamais_verte(self):
        e = [{"debut": 30 + .4 * k, "fin": 30.3 + .4 * k, "mot": f"mot{k}"} for k in range(30)]
        m = [{"debut": .4 * k, "fin": .4 * k + .3, "mot": f"mot{k}"} for k in range(105)]
        self.assertIn("ecoute_incomplete", {x["genre"] for x in calage.controler(m, 44, e, [(2.0, 43.0)])["anomalies"]})

    def test_trou_reecoute_une_seule_fois(self):
        e, appels = [{"debut": 30 + .4 * k, "fin": 30.3 + .4 * k, "mot": f"m{k}"} for k in range(30)], []

        def ecoute(son, *a):
            appels.append(son)
            return [{"debut": .5 * k, "fin": .5 * k + .3, "mot": f"n{k}"} for k in range(28)], "fr"
        with mock.patch.object(paroles.montage, "extraire_audio", side_effect=lambda s, d, *a: d):
            r = paroles.completer_ecoute(e, Path("mixe.wav"), Path("voix.wav"), [(2.0, 43.0)], 44, {}, "fr", "", MUET, ecoute)
            self.assertGreater(sum(w["debut"] < 30 for w in r), 40)
            self.assertEqual(sum(w["debut"] >= 30.5 for w in r), sum(w["debut"] >= 30.5 for w in e))
            self.assertLessEqual(len(appels), 6)
            n = len(appels)
            self.assertEqual(paroles.completer_ecoute(r, Path("mixe.wav"), Path("voix.wav"), [(2.0, 43.0)], 44, {}, "fr", "", MUET, ecoute), r)
            self.assertEqual(len(appels), n)                                   # déjà entendu : rien n'est relancé


class Bibliotheque(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        p = Path(self.d.name)
        self.patchs = [mock.patch.object(morceaux, "FICHIER", p / "morceaux.json"), mock.patch.object(pv, "FICHIER", p / "pv.json")]
        [x.start() for x in self.patchs]

    def tearDown(self):
        [x.stop() for x in self.patchs]
        self.d.cleanup()

    def releve(self, code, debut, etat="ok", **k):
        return {"code": code, "artiste": "a", "titre": "T", "version": "a_t.mp3", "signature": {"duree": 100, "sha256": "x"},
                "textes": [], "moteur": "m1", "passages": [{"debut": debut, "fin": debut + 30, "code": code,
                "rapport": {"controle": {"etat": etat, "anomalies": []}, "entendus": []}}], **k}

    def test_sources_dans_l_ordre_et_reprise_apres_correction(self):
        b = {"morceaux": {}}
        f = morceaux.fiche(b, "a", "T")
        for s in ("lrclib", "2424", "proprietaire"):
            morceaux.ajouter_texte(f, s, [{"debut": None, "texte": f"texte {s} numéro {k}"} for k in range(4)])
        self.assertEqual([o for o, _ in morceaux.textes_classes(f, "a_t.mp3")], ["fichier_paroles", "paroles_2424", "bibliotheque"])
        morceaux.suspendre(f, "a_t.mp3", "paroles impossibles à caler", "m1")
        f["suspension"]["le"] = "2099-01-01T00:00:00+00:00"
        self.assertEqual([x["id"] for x in agence.suspendus_studio(b, "m1")], ["a|t"])
        self.assertEqual(agence.suspendus_studio(b, "m2"), [])                 # moteur corrigé : reprise
        morceaux.FICHIER.write_text(json.dumps(b))
        pv.FICHIER.write_text(json.dumps({"a|t|a_t.mp3": {"maj": "2099-01-02T00:00:00Z"}}))
        self.assertFalse(morceaux.suspendu(morceaux.lire_base()["morceaux"]["a|t"], "a_t.mp3", "m1"))

    def test_11_correction_sur_plusieurs_variantes(self):
        k = pv.cle("a", "T", "a_t.mp3")
        b = pv.corriger(k, 0, 30, [[1, "lune"], [2, "rouge"]], base={})
        for debut, fin in ((0, 30), (0.5, 20)):                                   # deux variantes, deux découpes
            self.assertEqual([w["mot"] for w in pv.mots_valides(k, debut, fin, b)], ["lune", "rouge"])
        self.assertIsNone(pv.mots_valides(k, 40, 60, b))                          # les autres passages ne sont pas touchés

    def test_12_correction_recue_pendant_un_montage(self):
        k = pv.cle("a", "T", "a_t.mp3")
        pv.corriger(k, 0, 30, [[1, "juste"]])                                     # le propriétaire corrige pendant le montage
        etat = {"prets": [{"paroles_auto": {"cle": k, "debut": 0, "origine": "whisper", "mots": chant(["faux", "faux"])}}]}
        run._garder_paroles(etat, MUET)
        self.assertEqual([m["mot"] for m in json.loads(pv.FICHIER.read_text())[k]["mots"]], ["juste"])

    def test_16_deux_montages_simultanes(self):
        for code, debut in (("M1", 0), ("M2", 50)):                               # chacun rejoue son relevé sur la base à jour
            run._garder_morceaux({"morceaux": [self.releve(code, debut)]}, MUET)
        f = morceaux.lire_base()["morceaux"]["a|t"]
        self.assertEqual(sorted(f["videos"]), ["M1", "M2"])
        self.assertEqual(len(f["passages"]), 2)

    def test_17_interruption_et_reprise(self):
        etat = {"morceaux": [self.releve("M1", 0)]}
        run._garder_morceaux(etat, MUET)
        avant = morceaux.lire_base()["morceaux"]["a|t"]
        run._garder_morceaux(copy.deepcopy(etat), MUET)                           # même passage rejoué après une coupure
        apres = morceaux.lire_base()["morceaux"]["a|t"]
        self.assertEqual((avant["videos"], len(avant["passages"])), (apres["videos"], len(apres["passages"])))
        morceaux.FICHIER.write_text("{abîmé")
        run._garder_morceaux(etat, MUET)                                          # fichier abîmé : jamais remplacé
        self.assertEqual(morceaux.FICHIER.read_text(), "{abîmé")

    def test_texte_du_proprietaire_jamais_remplace(self):
        f = morceaux.fiche({}, "a", "T")
        morceaux.ajouter_texte(f, "proprietaire", [{"debut": None, "texte": "le vrai texte"}])
        morceaux.ajouter_texte(f, "lrclib", [{"debut": 1.0, "texte": "autre texte"}])
        self.assertEqual(morceaux.meilleur_texte(f, "x")[1][0]["texte"], "le vrai texte")
        morceaux.ajouter_texte(f, "proprietaire", [{"debut": None, "texte": "corrigé"}])
        self.assertEqual(f["historique"][-1]["ancien"]["lignes"][0][1], "le vrai texte")            # version précédente gardée

    def test_fichier_de_paroles_fourni_par_la_campagne(self):
        m = {"medias": {"x": {"nom_fichier": "duo-nuit.lrc", "artiste": "duo", "titre": "Nuit claire"},
                        "y": {"nom_fichier": "autre.lrc", "artiste": "duo", "titre": "Autre"}}}
        internet = mock.Mock(return_value=None)
        base = {"morceaux": {}}
        n = morceaux.preparer(base, [("duo", "Nuit claire")], {}, internet, medias=m, telecharger=lambda x: "[00:01.00] lune rouge")
        self.assertEqual((n, internet.call_count), (1, 0))                            # ressource officielle avant Internet
        self.assertEqual(next(iter(base["morceaux"].values()))["textes"][0]["source"], "2424")
        casse = mock.Mock(side_effect=OSError)
        morceaux.preparer({"morceaux": {}}, [("duo", "Nuit claire")], {}, internet, medias=m, telecharger=casse)
        self.assertEqual(internet.call_count, 1)                                      # illisible : source suivante

    def test_paroles_collees_dans_studio(self):
        (morceaux.FICHIER.parent / "paroles_fournies.json").write_text(json.dumps({"a|t": {
            "artiste": "a", "titre": "T", "lignes": ["le vrai texte"], "le": "2026-12-31T10:00:00.000Z"}}))
        for _ in range(2):
            f = morceaux.lire_base()["morceaux"]["a|t"]
            self.assertEqual(morceaux.meilleur_texte(f, "x")[1][0]["texte"], "le vrai texte")
        self.assertEqual(f["historique"], [])

    def test_horaires_seulement_pour_la_meme_version(self):
        f = morceaux.fiche({}, "a", "T")
        f["versions"] = {"orig.mp3": {"sha256": "1", "duree": 180}, "vite.mp3": {"sha256": "2", "duree": 150}}
        morceaux.ajouter_texte(f, "lrclib", [{"debut": 12.0, "texte": "lune"}], version="orig.mp3")
        self.assertEqual(morceaux.meilleur_texte(f, "orig.mp3")[1][0]["debut"], 12.0)
        self.assertIsNone(morceaux.meilleur_texte(f, "vite.mp3")[1][0]["debut"])       # accéléré : le texte, pas les horaires

    def test_suspension_et_reprise_automatique(self):
        f = morceaux.fiche({}, "a", "T")
        morceaux.suspendre(f, "v", "paroles", "m1")
        self.assertTrue(morceaux.suspendu(f, "v", "m1"))
        self.assertFalse(morceaux.suspendu(f, "v", "m2"))                         # moteur corrigé
        self.assertFalse(morceaux.suspendu(f, "autre", "m1"))
        f["suspension"]["le"] = "2026-01-01T00:00:00+00:00"
        morceaux.ajouter_texte(f, "proprietaire", [{"debut": None, "texte": "x"}])
        self.assertFalse(morceaux.suspendu(f, "v", "m1"))                         # correction arrivée


def film(chemin, images, ips=25):
    import cv2
    w = cv2.VideoWriter(str(chemin), cv2.VideoWriter_fourcc(*"mp4v"), ips, (images[0].shape[1], images[0].shape[0]))
    for i in images:
        w.write(i)
    w.release()


class FauxDetecteur:
    """Voit un « visage » là où l'image contient un carré blanc quadrillé."""
    def visages(self, img):
        g = img.max(axis=2) > 200
        ys, xs = np.where(g)
        if len(ys) < 50:
            return []
        return [(float(xs.mean()), float(ys.mean()), float(np.ptp(xs)), float(np.ptp(ys)))]


def scene(visage=False, l=360, h=640):
    i = np.full((h, l, 3), 60, np.uint8)
    if visage:
        i[200:360, 120:240] = np.where((np.indices((160, 120)).sum(0) // 4 % 2)[..., None], 255, 90)
    return i


class Ouverture(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.p = Path(self.d.name)

    def tearDown(self):
        self.d.cleanup()

    def plan(self, nom, images, **k):
        film(self.p / nom, images)
        return {"nom": nom, "origine": "artiste", "duree": len(images) / 25, "largeur": 1080, "hauteur": 1920, **k}

    def choisir(self, plans, **k):
        an = {p["nom"]: ouverture.analyser(self.p / p["nom"], FauxDetecteur()) for p in plans}
        return ouverture.choisir(plans, 1.5, lambda p: self.p / p["nom"], an, log=MUET, **k)

    def test_14_ouverture_sur_un_paysage(self):
        paysage = self.plan("a_paysage.mp4", [scene()] * 100)
        self.assertIsNone(self.choisir([paysage]))                                # jamais acceptée
        mixte = self.plan("a_mixte.mp4", [scene()] * 60 + [scene(True)] * 100)    # l'artiste n'arrive qu'à 2,4 s
        r = self.choisir([paysage, mixte])
        self.assertEqual(r["nom"], "a_mixte.mp4")
        self.assertGreaterEqual(r["depart"], 2.3)

    def test_premiere_image_inedite_et_source_officielle(self):
        a, b = (self.plan(n, [scene(True)] * 100) for n in ("a_1.mp4", "a_2.mp4"))
        self.assertEqual(self.choisir([a, b], interdits={"a_1.mp4": [0]})["nom"], "a_2.mp4")
        self.assertEqual(self.choisir([a, dict(b, officiel=True)])["nom"], "a_2.mp4")
        self.assertIsNone(self.choisir([a], empreintes_interdites=["ff"], empreinte=lambda *x: "ff"))
        self.assertTrue(self.choisir([a], seul_artiste=lambda p, t: False)["ouverture"]["a_verifier"])

    def test_15_clip_montrant_un_autre_artiste(self):
        m = {"nuitduo": {"a", "autre"}}
        prof = artistes_sources.profil_fichier("a_nuitduo_01.mp4", "a", [], m, {})
        self.assertIn("autre", artistes_sources.exclu(prof, artistes_sources.autorises("a", "Solo", m)))
        self.assertEqual(artistes_sources.exclu(prof, artistes_sources.autorises("a", "Nuit Duo", m)), "")

    def test_ouverture_incertaine_jamais_publiee_seule(self):
        c = {"ouverture": {"a_verifier": True, "motif": "x"}}
        f = {"accord": True}
        self.assertTrue(any("ouverture" in x for x in controles.publiable(c, f, {"statut": "approuve", "approuve_par": "exception"})))
        self.assertFalse(any("ouverture" in x for x in controles.publiable(c, f, {"statut": "approuve"})))
        self.assertEqual(ouverture.confirmees([{"id": "1", "ouverture": {"source": "a.mp4"}}], {"1": {"statut": "approuve"}}), {"a.mp4": [(0.0, 1.5)]})
        self.assertEqual(ouverture.confirmees([{"id": "1", "ouverture": {"source": "a.mp4"}}],
                                              {"1": {"statut": "approuve", "approuve_par": "exception"}}), {})


class Export(unittest.TestCase):
    def test_13_synchro_perdue_apres_export(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            rng = np.random.default_rng(1)
            import wave
            son = (rng.normal(0, 1, 8000 * 10) * np.repeat(rng.random(100), 800) * 6000).astype(np.int16)

            def wav(f, x):
                with wave.open(str(f), "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(x.tobytes())  # noqa: E702
            wav(d / "p.wav", son)
            wav(d / "tard.wav", np.concatenate([np.zeros(4000, np.int16), son])[:80000])
            rose = np.zeros((1920, 1080, 3), np.uint8)
            rose[900:1000, 300:800] = (190, 140, 255)                              # BGR : rose de l'écriture
            noir = np.zeros_like(rose)
            film(d / "v.mp4", [rose if 25 <= k < 200 else noir for k in range(250)])
            for nom in ("p", "tard"):
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(d / "v.mp4"), "-i", str(d / f"{nom}.wav"), "-c:v", "copy",
                                str(d / f"{nom}.mp4")], check=True)
            c = {"texte": "tout", "identite": "calligraphie_rose", "duree": 10, "paroles_mots": [[t / 2, "x"] for t in range(3, 15)]}
            self.assertTrue(controle_export.controler(d / "p.mp4", c, d / "p.wav")["ok"])
            chante = [{"debut": t / 2, "fin": t / 2 + 0.3, "mot": "x"} for t in range(2, 16)]
            self.assertTrue(controle_export.controler(d / "p.mp4", c, d / "p.wav", entendus=chante)["ok"])
            tardif = [{"debut": t / 4, "fin": t / 4 + 0.2, "mot": "x"} for t in (*range(0, 3), *range(32, 38))]      # ça chante sans texte
            self.assertFalse(controle_export.controler(d / "p.mp4", c, d / "p.wav", entendus=tardif)["ok"])
            r = controle_export.controler(d / "tard.mp4", c, d / "p.wav")
            self.assertFalse(r["ok"])
            self.assertAlmostEqual(r["ecart_son"], 0.5, delta=0.05)
            vide = dict(c, paroles_mots=[[0.2, "x"], [0.4, "x"], [8.5, "x"], [9, "x"]])      # paroles prévues mais pas gravées
            r = controle_export.controler(d / "p.mp4", vide, d / "p.wav")
            self.assertFalse(r["ok"])
            self.assertIn("paroles", controles.avant_salle({"duree": 35, "controle_export": r})["motifs"][0])


class Chef(unittest.TestCase):
    def test_correction_et_ancienne_jamais_comptees_ensemble(self):
        from datetime import datetime, timezone
        from musique import exploitation as e
        now = datetime(2031, 2, 1, 7, tzinfo=timezone.utc)
        cfg = {"artistes": [{"cle": "a", "accord": True}], "agence": {"stock_strict": True},
               "chaines": [{"nom": "@demo", "actif": True, "par_jour": 3, "heures": ["15:30"], "buffer_id": "b", "buffer_cle": "k"}]}
        camps = {"c": {"statut": "REJOINTE", "statut_site": "en_cours", "budget_restant": 9.0, "date_fin": "2031-02-05"}}

        def lot(da, dn, **plus):
            clips = [{"id": i, "code": k, "artiste": "a", "titre_son": "t", "duree": 35, "video": {"type": "release", "nom": i + ".mp4", "tag": "t"}}
                     for i, k in (("i", "M1"), ("j", "M2"))]
            clips[1].update(corrige_de="M1", **plus)
            b = {"chaine_prevue": "@demo", "campagne": "c"}
            t = e.tableau(cfg, clips, {"i": {**b, **da}, "j": {**b, **dn}}, camps, {}, {"t": ["i.mp4", "j.mp4"]},
                          {"@demo": {"ok": True, "le": now.isoformat()}}, now)
            return t["videos"]["M1"], t["videos"]["M2"], t["comptes"]["@demo"]
        a, n, k = lot({}, {})
        self.assertEqual((a["etat"], a["corrigee_par"], n["etat"], k["examiner"]), ("corrigee", "M2", "examiner", 1))
        a, n, k = lot({"statut": "approuve"}, {"statut": "approuve"})
        self.assertEqual((a["etat"], n["etat"], k["stock"]), ("corrigee", "pret", 1))
        a, n, k = lot({}, {"statut": "rejete"})                      # correction refusée : l'ancienne revient
        self.assertEqual((a["etat"], k["examiner"]), ("examiner", 1))
        a, n, k = lot({}, {}, essai=True)                             # un essai ne remplace rien
        self.assertEqual((a["etat"], n["etat"]), ("examiner", "essai"))
        a, n, k = lot({"statut": "approuve", "prevu_le": "2031-02-02T14:30:00+00:00"}, {})     # programmée : pas touchée
        self.assertEqual((a["etat"], n.get("double"), k["examiner"]), ("planifie", True, 0))
        a, n, k = lot({"lien_tiktok": "https://tiktok.com/@demo/video/1"}, {})
        self.assertEqual(a["etat"], "publie")
        # paroles à relire sur l'une, l'autre ou les deux : toujours UNE seule vidéo comptée
        a, n, k = lot({}, {}, paroles_a_verifier=True)
        self.assertEqual((a["etat"], a["corrigee_par"], n["etat"], k["examiner"]), ("corrigee", "M2", "paroles", 0))
        a, n, k = lot({"statut": "approuve", "prevu_le": "2031-02-02T14:30:00+00:00"}, {}, paroles_a_verifier=True)
        self.assertEqual((a["etat"], n["etat"], n.get("double")), ("planifie", "paroles", True))

    def test_lignee_un_essai_intermediaire_ne_compte_jamais(self):
        """M0225 ← M0221 ← M0210 : une seule vidéo comptée, et la dernière version hérite de la campagne."""
        from datetime import datetime, timezone
        from musique import exploitation as e
        now = datetime(2031, 2, 1, 7, tzinfo=timezone.utc)
        cfg = {"artistes": [{"cle": "a", "accord": True}], "agence": {"stock_strict": True},
               "chaines": [{"nom": "@demo", "actif": True, "par_jour": 3, "heures": ["15:30"], "buffer_id": "b", "buffer_cle": "k"}]}
        camps = {"c": {"statut": "REJOINTE", "statut_site": "en_cours", "budget_restant": 9.0, "date_fin": "2031-02-05"}}
        for ecarte in ({}, {"remplacee_par": "M3"}):
            clips = [{"id": k, "code": k, "artiste": "a", "titre_son": "t", "duree": 35, "compte_cible": "@demo", "demande": k,
                      "video": {"type": "release", "nom": k + ".mp4", "tag": "t"}} for k in ("M1", "M2", "M3")]
            clips[1].update(corrige_de="M1", **ecarte)
            clips[2].update(corrige_de="M2")
            dec = {"M1": {"campagne": "c", "chaine_prevue": "@demo"}}
            inv = {"videos": {k: {"etat": "ecartee" if k == "M2" and ecarte else "campagne"} for k in ("M1", "M2", "M3")}}
            with mock.patch("musique.agence.clips_campagne", return_value=[]):
                agence.rattacher_v2({"c": {"decision": "PRODUIRE", "artiste": "a"}}, camps, clips, dec, {}, {}, {}, inv)
            self.assertEqual((dec["M3"]["campagne"], dec["M3"]["chaine_prevue"]), ("c", "@demo"))
            t = e.tableau(cfg, clips, dec, camps, {}, {"t": ["M1.mp4", "M2.mp4", "M3.mp4"]}, {"@demo": {"ok": True, "le": now.isoformat()}}, now)
            v = t["videos"]
            self.assertEqual((v["M1"]["etat"], v["M1"]["corrigee_par"], v["M3"]["etat"]), ("corrigee", "M3", "examiner"))
            self.assertEqual(v["M2"]["etat"], "ecartee" if ecarte else "corrigee")
            self.assertEqual(t["comptes"]["@demo"]["examiner"], 1)

    def test_defectueuse_ni_reserve_ni_a_examiner(self):
        from datetime import datetime, timezone
        from musique import exploitation as e
        now = datetime(2031, 2, 1, 7, tzinfo=timezone.utc)
        cfg = {"artistes": [{"cle": "a", "accord": True}], "agence": {"stock_strict": True},
               "chaines": [{"nom": "@demo", "actif": True, "par_jour": 3, "heures": ["15:30"], "buffer_id": "b", "buffer_cle": "k"}]}
        base = {"id": "i", "code": "M1", "artiste": "a", "titre_son": "t", "video": {"type": "release", "nom": "a.mp4", "tag": "t"}, "duree": 35}
        camps = {"c": {"statut": "REJOINTE", "statut_site": "en_cours", "budget_restant": 9.0, "date_fin": "2031-02-05"}}

        def etat(mots, **d):
            c = dict(base, paroles_mots=mots)
            t = e.tableau(cfg, [c], {"i": {"statut": "approuve", "chaine_prevue": "@demo", "campagne": "c", **d}}, camps, {}, {"t": ["a.mp4"]},
                          {"@demo": {"ok": True, "le": now.isoformat()}}, now)
            return t["videos"]["M1"], t["comptes"]["@demo"]["stock"]
        tas = [[30 + k * 0.004, "x"] for k in range(96)]
        self.assertEqual((etat(tas)[0]["etat"], etat(tas)[0]["categorie"], etat(tas)[1]), ("defectueuse", "bloquees", 0))
        cfg["agence"]["corrections_prevues"] = ["M1"]
        self.assertTrue(etat(tas)[0]["correction_prevue"])                             # le chef garde la place, sans refabriquer
        cfg["agence"].pop("corrections_prevues")
        self.assertEqual(etat(tas, paroles_ok=True)[0]["etat"], "pret")                # le propriétaire a relu et accepté
        self.assertEqual(etat([[k * 0.11, "x"] for k in range(300)])[0]["etat"], "pret")    # rap à 9 mots/s : normal
        self.assertEqual(etat(tas, lien_tiktok="https://tiktok.com/@demo/video/1")[0]["etat"], "publie")   # publiée : intouchée

    def test_morceau_suspendu_seul(self):
        from musique import agence
        f = morceaux.fiche(b := {}, "a", "T")
        morceaux.suspendre(f, "a_t.mp3", "9 s sans paroles", "m")
        jobs = [{"artiste": "a", "titre": t, "source": "a_%s.mp3" % t.lower(), "campagne": "c"} for t in ("T", "U")]
        ev = {"c": {}}
        self.assertEqual([j["titre"] for j in agence.retirer_suspendus(jobs, ev, b, "m")], ["U"])
        self.assertEqual(ev["c"]["statut_production"], "EN_ATTENTE_PAROLES")
        self.assertEqual(len(agence.retirer_suspendus(jobs, ev, b, "m2")), 2)          # moteur corrigé : reprise


class Publications(unittest.TestCase):
    """Un montage, deux comptes (cas M0078) : deux fiches, jamais de lien écrasé, jamais de nouvel envoi."""
    L1, L2 = "https://tiktok.com/@compte1/video/111", "https://tiktok.com/@compte2/video/222"

    def test_deux_comptes(self):
        from datetime import datetime, timezone
        from musique import publications, suivi, suivi2424
        d = {"i": {"campagne": "C", "statut": "publie", "lien_tiktok": self.L1, "soumission_2424": "A_SOUMETTRE",
                   "buffer": {"b2": {"post": "p2", "chaine": "@compte2"}, "b1": {"post": "p1", "chaine": "@compte1"}}}}
        posts = {"p1": {"status": "sent", "externalLink": self.L1}, "p2": {"status": "sent", "externalLink": self.L2 + "?utm=1"}}
        now = datetime(2026, 12, 31, tzinfo=timezone.utc)
        for _ in range(2):
            r = suivi.verifier(posts, [{"id": "i", "code": "M1"}], d, {"C": {"statut": "REJOINTE"}}, {}, now)
        self.assertEqual(d["i"]["lien_tiktok"], self.L1)
        self.assertEqual(d["i"]["publications"]["@compte2"]["lien"], self.L2)
        self.assertEqual([x["lien"] for x in r["a_soumettre"]], [self.L1])                  # la fiche ajoutée ne crée aucun envoi
        self.assertEqual(r["doublons"], [])
        reg = {"publications": {self.L2: {"campagne": "C", "statut": "SOUMISE", "soumise_le": "2026-12-20", "vues": 5}}}
        res = suivi2424.rapprocher([{"id": "i", "code": "M1"}], d, reg, {"C": {"statut": "REJOINTE"}}, None, now)
        self.assertEqual(reg["publications"][self.L2]["code"], "M1")
        self.assertNotIn("soumise_inconnue", {x["genre"] for x in res["divergences"]})
        self.assertEqual(d["i"]["soumission_2424"], "A_SOUMETTRE")                          # la publication principale garde son état
        f = {x["compte"]: x for x in publications.fiches("M1", d["i"], reg)}
        self.assertEqual((f["@compte2"]["soumission"], f["@compte2"]["vues"], f["@compte1"]["soumission"]), ("SOUMISE", 5, "A_SOUMETTRE"))
        self.assertEqual(publications.noter(d["i"], "@compte1", self.L2, "x", None, ""), "refuse")


if __name__ == "__main__":
    unittest.main()
