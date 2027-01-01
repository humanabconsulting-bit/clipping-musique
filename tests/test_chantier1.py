"""Chantier 1 (31/12) : les 14 scénarios exigés par le propriétaire. Données fictives, aucun réseau, aucun envoi."""
import copy
import subprocess
import tempfile
import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from musique import agence, albums, buffer, chef, comptes, exploitation as ex, publier, registre, visuels

T = datetime(2031, 2, 1, 7, tzinfo=timezone.utc)          # 8 h à Paris
A, B = "@un", "@deux"
PLANS = lambda src, t0=0.0, n=6: [{"nom": src, "debut_source": t0 + 5 * i, "duree": 4.0, "origine": "artiste" if i % 2 else "generale"}  # noqa: E731
                                  for i in range(n)]


def cfg(**agence_):
    ch = lambda n, i, k: {"nom": n, "actif": True, "service": "tiktok", "par_jour": 3, "heures": ["15:30", "18:30", "21:00"],  # noqa: E731
                          "buffer_id": i, "buffer_cle": k}
    return {"fuseau": "Europe/Paris", "artistes": [{"cle": "a", "nom": "Artiste", "accord": True}], "chaines": [ch(A, "id1", "K1"), ch(B, "id2", "K2")],
            "agence": {"chef_v2": True, **agence_}}


def camp(titre="ARTISTE - MORCEAU", **k):
    return {"titre": titre, "artiste_ou_streamer": "Artiste", "statut": "REJOINTE", "statut_site": "en_cours", "budget_restant": 500,
            "budget_total": 1000, "pourcentage_utilise": 50, "date_fin": "2031-02-20", "brief": "Clipping libre", "plateformes": ["tiktok"],
            "remuneration": {"type": "vues", "montant": 1, "pour_vues": 1000}, **k}


def clip(n, compte, debut=0.0, src=None, titre="Morceau", **k):
    code = f"M{n:04d}"
    return {"id": code, "code": code, "artiste": "a", "titre_son": titre, "compte_cible": compte, "duree": 35, "mode": "son",
            "source": f"a_{titre.lower()}.mp3", "debut": debut, "fin": debut + 35, "plans": PLANS(src or f"src{n}.mp4"),
            "video": {"type": "release", "tag": "clips", "nom": f"{code}.mp4"}, **k}


def monde(clips, decisions=None, camps=None, connexions=None, c=None, now=T, **k):
    c = c or cfg()
    camps = camps or {"c": camp()}
    dec = {x["id"]: {"statut": "approuve", "campagne": "c", "chaine_prevue": x["compte_cible"], **(decisions or {}).get(x["id"], {})} for x in clips}
    con = connexions or {n: {"ok": True, "etat": "ok", "le": now.isoformat()} for n in (A, B)}
    t = ex.tableau(c, clips, dec, camps, {}, {"clips": [x["video"]["nom"] for x in clips] or ["x"]}, con, now, **k)
    return c, camps, dec, t, registre.construire(clips, dec, k.pop("empreintes", None), t["videos"])


def passage(clips=(), decisions=None, camps=None, connexions=None, c=None, sons=("a_morceau.mp3",), listes=None, etat=None, en_cours=None, bilan=None):
    c, camps, dec, t, reg = monde(list(clips), decisions, camps, connexions, c)
    evals = {k: {"decision": "PRODUIRE", "artiste": "a", "contraintes": []} for k in camps}
    banque = {"banque-a": {f"v{i}.mp4": {"duree": 100} for i in range(5)}}
    return chef.passage(c, camps, evals, list(clips), dec, etat or {}, t, reg, list(sons), banque, listes or {}, T, en_cours=en_cours, bilan=bilan), dec


class FauxBuffer:
    """Deux clés ; `ouvre` dit quelles chaînes chaque clé ouvre réellement."""
    CLE = ""
    CANAUX = {"id1": {"id": "id1", "name": "un", "service": "tiktok"}, "id2": {"id": "id2", "name": "deux", "service": "tiktok"}}

    def __init__(self, ouvre, etat=None, refuse=()):
        self.ouvre, self.etat, self.refuse = ouvre, etat or {}, refuse

    def organisations(self):
        if self.CLE in self.refuse:
            raise RuntimeError("Buffer 401")
        return [{"id": "org" + self.CLE}]

    def canaux(self, org):
        return [self.CANAUX[i] for i in self.ouvre[self.CLE]]

    def etat_canal(self, i):
        return self.etat.get(i, {"isDisconnected": False, "isLocked": False})

    def posts(self, org, ids):
        return [{"id": "p1", "status": "scheduled", "dueAt": (T + timedelta(hours=7, minutes=30)).isoformat(), "channelId": ids[0], "text": "légende privée"}]


class Comptes(unittest.TestCase):
    def test_01_deux_cles_valides_meme_compte(self):
        f = FauxBuffer({"K1": ["id2"], "K2": ["id2"]})
        r = comptes.verifier(cfg(), {}, T, f)
        self.assertEqual((r[A]["ok"], r[A]["etat"], r[A]["ouvre"]), (False, "mauvais_compte", B))
        self.assertIn(B, r[A]["erreur"])
        self.assertTrue(r[B]["ok"])
        self.assertNotIn("id2", str(r))                                    # aucun identifiant enregistré
        r2 = comptes.verifier(cfg(), r, T + timedelta(hours=1), f)
        self.assertEqual(r2[A]["depuis"], r[A]["depuis"])                   # même panne = une seule alerte
        clips = [clip(1, A), clip(2, B)]
        t = monde(clips, connexions=r)[3]
        self.assertEqual((t["videos"]["M0001"]["etat"], t["videos"]["M0001"]["attend_buffer"]), ("pret", "refuse"))
        self.assertEqual(t["videos"]["M0002"]["etat"], "pret")
        self.assertEqual(f.CLE, "")                                        # clé d'origine remise

    def test_01b_ancien_faux_vert_corrige(self):
        with tempfile.TemporaryDirectory() as d, patch.object(publier, "DATA", Path(d)):
            r = publier.verifier_comptes(cfg(), T, FauxBuffer({"K1": ["id2"], "K2": ["id2"]}))
            self.assertEqual(r["nouvelles_pannes"], [A])
            self.assertEqual(publier.verifier_comptes(cfg(), T, FauxBuffer({"K1": ["id2"], "K2": ["id2"]}))["nouvelles_pannes"], [])
            self.assertEqual(publier.verifier_comptes(cfg(), T, FauxBuffer({"K1": ["id1"], "K2": ["id2"]}))["reparés"], [A])

    def test_02_deux_comptes_corrects(self):
        r = comptes.verifier(cfg(), {}, T, FauxBuffer({"K1": ["id1"], "K2": ["id2"]}))
        self.assertEqual([r[A]["ok"], r[B]["ok"]], [True, True])

    def test_02b_deconnecte_verrouille_refuse(self):
        r = comptes.verifier(cfg(), {}, T, FauxBuffer({"K1": ["id1"], "K2": ["id2"]}, {"id1": {"isDisconnected": True}, "id2": {"isLocked": True}}))
        self.assertEqual([r[A]["etat"], r[B]["etat"]], ["deconnecte", "verrouille"])
        r = comptes.verifier(cfg(), {}, T, FauxBuffer({"K1": ["id1"], "K2": ["id2"]}, refuse=("K1",)))
        self.assertEqual([r[A]["etat"], r[B]["ok"]], ["cle_refusee", True])

    def test_02c_meme_cle_configuree_deux_fois(self):
        c = cfg()
        c["chaines"][1]["buffer_cle"] = "K1"
        r = comptes.verifier(c, {}, T, FauxBuffer({"K1": ["id1", "id2"]}))
        self.assertEqual([r[A]["ok"], r[B]["ok"]], [False, False])

    def test_file_reelle_sans_donnee_sensible(self):
        c = clip(1, A)
        dec = {"M0001": {"chaine": A, "prevu_le": (T + timedelta(hours=7, minutes=30)).isoformat(),
                         "buffer": {"id1": {"post": "p1", "chaine": A, "prevu": (T + timedelta(hours=7, minutes=30)).isoformat()}}}}
        r = ex.relire_file(cfg(), [c], dec, T, FauxBuffer({"K1": ["id1"], "K2": ["id2"]}))
        self.assertEqual(r["comptes"][A]["lignes"][0]["code"], "M0001")
        self.assertEqual(r["ecarts"], [{"compte": B, "type": "inconnue_du_registre", "nombre": 1}] if r["comptes"][B]["lignes"][0]["code"] is None else [])
        for x in ("légende", "p1", "K1", "id1"):
            self.assertNotIn(x, str(r))


class Stock(unittest.TestCase):
    def test_05_stock_uniquement_inutilisable(self):
        clips = [clip(1, A), clip(2, A), clip(3, A, paroles_a_verifier=True), clip(4, A), clip(5, "", identite=""), clip(6, A), clip(7, A), clip(8, A, mode="react")]
        dec = {"M0001": {"opposition": True}, "M0002": {"campagne": "finie"}, "M0004": {"a_refaire": {"consignes": "x"}},
               "M0006": {"approuve_par": "exception"}, "M0007": {"statut": None}}
        camps = {"c": camp(brief="ouvert à tout sauf fake react"), "finie": camp(statut="TERMINEE")}
        t = monde(clips, dec, camps)[3]
        self.assertEqual({k: v["etat"] for k, v in t["videos"].items()}, {
            "M0001": "opposition", "M0002": "campagne", "M0003": "paroles", "M0004": "suspendue", "M0005": "sans_compte",
            "M0006": "examiner", "M0007": "examiner", "M0008": "brief"})
        self.assertEqual(t["comptes"][A]["stock"], 0)
        r, _ = passage(clips, dec, camps)
        self.assertGreater(sum(j["nb"] for j in r["jobs"]), 0)               # un stock inutilisable ne bloque pas la production
        self.assertEqual(sum(t["categories"].values()), len(clips))          # une seule catégorie par vidéo

    def test_envoi_futur_nest_pas_publie(self):
        q = (T + timedelta(hours=7, minutes=30)).isoformat()
        d = {"M0001": {"statut": "publie", "publie_le": q, "prevu_le": q, "chaine": A, "buffer": {"id1": {"post": "p", "chaine": A, "prevu": q}}}}
        t = monde([clip(1, A)], d)[3]
        self.assertEqual((t["videos"]["M0001"]["etat"], t["videos"]["M0001"]["categorie"]), ("buffer", "programmees"))
        self.assertEqual(monde([clip(1, A)], d, now=T + timedelta(days=1))[3]["videos"]["M0001"]["etat"], "a_confirmer")
        d["M0001"]["lien_tiktok"] = "https://x"
        self.assertEqual(monde([clip(1, A)], d)[3]["videos"]["M0001"]["etat"], "publie")

    def test_file_relue_confirme_ou_dement(self):
        q = (T + timedelta(hours=7, minutes=30)).isoformat()
        d = {"M0001": {"statut": "publie", "publie_le": q, "prevu_le": q, "chaine": A, "buffer": {"id1": {"post": "p", "chaine": A, "prevu": q}}}}
        f = {"maj": T.isoformat(), "comptes": {A: {"etat": "lue", "lignes": [{"heure": q, "statut": "scheduled", "code": "M0001", "erreur": False}]}}}
        t = monde([clip(1, A)], d, file_buffer=f)[3]
        self.assertEqual((t["comptes"][A]["confirmees"], t["comptes"][A]["manque72"]), (1, 8))
        f["comptes"][A]["lignes"] = []
        self.assertEqual(monde([clip(1, A)], d, file_buffer=f)[3]["videos"]["M0001"]["etat"], "a_verifier")

    def test_une_video_un_seul_creneau(self):
        t = monde([clip(1, A), dict(clip(2, A), video={"type": "release", "tag": "clips", "nom": "M0001.mp4"})])[3]
        self.assertEqual(sorted(v["etat"] for v in t["videos"].values()), ["doublon", "pret"])
        self.assertEqual(t["comptes"][A]["manque72"], 8)


class Albums(unittest.TestCase):
    L = ["TAMBOUR", "OH SOLEIL", "PULL UP", "22"]
    G = camp("ARTISTE - PROJET RÉÉDITION", brief="Clippez l'album. Vous pouvez aussi clipper le morceau avec Invité X")

    def test_03_album_plusieurs_morceaux(self):
        sons = ["a_a-tambour-feat-untel.mp3", "a_oh-soleil.mp3", "a_la-ruelle.mp3", "a_pull-up-remix.mp3"]
        b = albums.bilan(self.G, "a", self.L, sons)
        self.assertEqual(set(b["avec_son"]), {"TAMBOUR", "OH SOLEIL"})
        self.assertEqual(b["sans_son"], ["PULL UP", "22"])
        self.assertIn("a_la-ruelle.mp3", b["hors_album"])
        r, _ = passage([], None, {"c": dict(self.G)}, sons=sons, listes={"c": self.L})
        self.assertEqual({j["titre"] for j in r["jobs"]}, {"TAMBOUR", "OH SOLEIL"})
        self.assertEqual(sum(j["nb"] for j in r["jobs"]), 12)                 # limite d'un passage

    def test_03b_correspondance_incertaine(self):
        f = lambda t, **k: albums.rapprocher({"artiste": "a", "titre_son": t}, {}, self.G, "c", self.L, **k)["niveau"]  # noqa: E731
        self.assertEqual([f("Tambour (feat. Untel)"), f("Oh Soleil"), f("La Ruelle (feat. Invité X)"), f("Soleil"), f("Tambour remix")],
                         ["certain", "certain", "incertain", "incertain", "incertain"])
        self.assertEqual(albums.rapprocher({"artiste": "a", "titre_son": "TAMBOUR"}, {"campagne": "autre"}, self.G, "c", self.L)["niveau"], "exclu")
        self.assertEqual(albums.rapprocher({"artiste": "b", "titre_son": "TAMBOUR"}, {}, self.G, "c", self.L)["niveau"], "exclu")

    def test_03c_stock_album_incertain_jamais_compte(self):
        clips = [clip(1, A, titre="Tambour"), clip(2, A, titre="La Ruelle")]
        t = monde(clips, camps={"c": dict(self.G)}, albums={"c": self.L})[3]
        self.assertEqual([t["videos"][k]["etat"] for k in ("M0001", "M0002")], ["pret", "album"])


class Chef(unittest.TestCase):
    def test_04_budget_tres_faible(self):
        r, _ = passage([], None, {"c": camp(budget_restant=4)})
        self.assertTrue(0 < sum(j["nb"] for j in r["jobs"]) <= 4)              # étudié et produit, mais à la mesure du budget
        for budget, statut in ((0, "en_cours"), (None, "en_cours"), (500, "epuisee")):
            r, _ = passage([], None, {"c": camp(budget_restant=budget, statut_site=statut)})
            self.assertEqual(r["jobs"], [])
            self.assertTrue(any(x["type"] == "production" for x in r["alertes"]))

    def test_11_reserve_insuffisante(self):
        clips = [clip(i, A, debut=40.0 * i, titre="Autre") for i in range(1, 5)]
        r, _ = passage(clips)
        self.assertEqual((r["besoins"][A]["validees"], r["besoins"][A]["a_produire"], r["besoins"][B]["a_produire"]), (4, 5, 9))
        self.assertEqual(r["besoins"][A]["a_valider"], 2)
        self.assertEqual({x["type"] for x in r["alertes"]}, {"validation", "production"})

    def test_12_reserve_complete_aucune_production(self):
        clips = [clip(i, A if i < 9 else B, debut=40.0 * i, titre="Autre") for i in range(18)]
        r, _ = passage(clips)
        self.assertEqual((r["jobs"], r["alertes"]), ([], []))
        self.assertEqual(len(r["planning"]["lignes"]), 18)

    def test_12b_six_validees_trois_a_examiner(self):
        clips = [clip(i, A if i < 9 else B, debut=40.0 * i, titre="Autre") for i in range(18)]
        r, _ = passage(clips, {f"M{i:04d}": {"statut": "attente"} for i in (0, 1, 2, 9, 10, 11)})
        self.assertEqual((r["jobs"], r["alertes"]), ([], []))

    def test_13_compte_indisponible(self):
        con = {A: {"ok": True, "etat": "ok", "le": T.isoformat()}, B: {"ok": False, "etat": "mauvais_compte", "le": T.isoformat()}}
        r, _ = passage([clip(1, B)], connexions=con)
        self.assertEqual({j["compte"] for j in r["jobs"]}, {A})
        self.assertEqual(r["besoins"][B]["a_produire"], 0)
        self.assertTrue(any(x["type"] == "compte" and x["compte"] == B for x in r["alertes"]))
        self.assertFalse(any(x["compte"] == B for x in r["planning"]["lignes"]))

    def test_14_campagne_terminee_pendant_production(self):
        en_cours = {"c": {"lance_le": T.isoformat(), "nb": 3, "artiste": "a", "titre": "MORCEAU", "compte": A}}
        r, _ = passage([clip(1, A)], camps={"c": camp(statut="TERMINEE", statut_site="terminee")}, en_cours=en_cours, bilan={"c": {"restant": 3}})
        self.assertEqual(r["jobs"], [])
        self.assertEqual(r["planning"]["lignes"], [])                        # vidéo arrivée après la fin : jamais planifiée
        r2, _ = passage([], camps={"c": camp()}, en_cours=en_cours, bilan={"c": {"restant": 3}})
        self.assertEqual((r2["besoins"][A]["en_production"], r2["besoins"][A]["a_produire"]), (3, 6))

    def test_variantes_dynamiques_et_decouverte(self):
        camps = {"forte": camp("ARTISTE - UN", budget_restant=900), "faible": camp("ARTISTE - DEUX", budget_restant=30, remuneration={"type": "vues", "montant": .2, "pour_vues": 1000})}
        etat = {"budgets": {"forte": [{"lu": (T - timedelta(days=1)).isoformat(), "restant": 1000}, {"lu": T.isoformat(), "restant": 900}],
                            "faible": [{"lu": (T - timedelta(days=1)).isoformat(), "restant": 30.5}, {"lu": T.isoformat(), "restant": 30}]}}
        r, _ = passage([], None, camps, sons=("a_un.mp3", "a_deux.mp3"), etat=etat, c=cfg(chef={"variantes_max_par_morceau": 12}))
        n = Counter()
        for j in r["jobs"]:
            n[j["campagne"]] += j["nb"]
        self.assertGreater(n["forte"], n["faible"])
        self.assertGreater(r["classement"]["forte"]["note"], r["classement"]["faible"]["note"])
        self.assertIn("historique", r["classement"]["forte"]["inconnus"])     # jamais inventé : neutre + incertitude
        self.assertEqual(r["classement"]["forte"]["detail"]["historique"], 5.0)
        self.assertGreater(r["classement"]["forte"]["incertitude"], 0)

    def test_petit_budget_etudie_jamais_rejoint(self):
        c = camp("ARTISTE - UN", statut="DECOUVERTE", budget_restant=9, pourcentage_utilise=96, brief_complet=True)
        art = {"a": {"cle": "a", "nom": "Artiste", "accord": True}}
        crit = agence.regl({})["criteres"]
        self.assertEqual(agence.evaluer(c, crit, art, T)["decision"], "IGNORER")
        self.assertEqual(agence.evaluer(c, crit, art, T, True)["decision"], "A_EXAMINER")

    def test_poids_configurables(self):
        self.assertEqual(sum(chef.DEFAUT["poids"].values()), 100)
        self.assertEqual(chef.regles({"agence": {"chef": {"poids": {"budget": 30}}}})["poids"]["budget"], 30)
        self.assertFalse(chef.actif({"agence": {}}))


class Collisions(unittest.TestCase):
    def test_06_neuf_videos_meme_morceau(self):
        clips = [clip(i, A, debut=40.0 * i) for i in range(9)]
        r, _ = passage(clips)
        self.assertEqual(sum(1 for x in r["planning"]["lignes"] if x["compte"] == A), 9)     # aucune limite « 1 par jour »
        deux = clips + [clip(20 + i, B, debut=40.0 * (i + 9)) for i in range(9)]
        r, _ = passage(deux)
        self.assertEqual(len(r["planning"]["lignes"]), 18)

    def test_08_memes_extraits_noms_differents(self):
        a, b = clip(1, A, src="clip.mp4"), clip(2, B, debut=60, src="copie-renommee.mp4")
        noms, contenu = {}, {"clip.mp4": "f" * 64, "copie-renommee.mp4": "f" * 64}
        self.assertEqual(registre.collisions(registre.fiche(a, {}, noms), registre.fiche(b, {}, noms)), [])
        c = registre.collisions(registre.fiche(a, {}, contenu), registre.fiche(b, {}, contenu))
        self.assertIn("images", {x["type"] for x in c})
        self.assertEqual(registre.correction(c), "remplacer_plans")
        # musique identique sous un autre titre de fichier, paroles identiques à un autre endroit, 1re image, réencodage
        mots = [[i, w] for i, w in enumerate("je reviens de loin et je repars encore ce soir".split())]
        x, y = registre.fiche(clip(3, A, paroles_mots=mots)), registre.fiche(clip(4, B, debut=80, paroles_mots=mots))
        self.assertEqual([z["type"] for z in registre.collisions(x, y)], ["paroles"])
        e1, e2 = {"debut": "0" * 16, "images": ["0" * 16] * 8}, {"debut": "0" * 15 + "1", "images": ["f" * 16] * 8}
        x, y = registre.fiche(clip(5, A, empreinte=e1)), registre.fiche(clip(6, B, debut=80, empreinte=e2))
        cc = registre.collisions(x, y)
        self.assertEqual(([z["type"] for z in cc], registre.correction(cc)), (["premiere_image"], "remplacer_ouverture"))
        y["images"] = e1["images"]
        self.assertIn("enchainement", {z["type"] for z in registre.collisions(x, y)})
        self.assertEqual(registre.collisions(x, registre.fiche(clip(7, B, titre="Autre", debut=0))), [])   # autre morceau

    def test_decoupes_ramenees_au_fichier(self):
        e = registre.extraits([{"nom": "x.mp4#10.48-15.62", "depart": 1.0, "duree": 2.0}])
        self.assertEqual((e[0]["source"], e[0]["a"], e[0]["b"]), ("x.mp4", 11.48, 13.48))

    def test_08b_planning_les_separe(self):
        clips = [clip(1, A, debut=0), clip(2, B, debut=10)]
        r, _ = passage(clips)
        jours = {x["code"]: x["quand"].date() for x in r["planning"]["lignes"]}
        self.assertEqual(len(jours), 2)
        self.assertNotEqual(jours["M0001"], jours["M0002"])

    def test_extraits_inconnus_dans_le_doute_autre_jour(self):
        clips = [clip(1, A, debut=0), dict(clip(2, B, debut=60), plans=[])]
        r, _ = passage(clips)
        self.assertEqual(len({x["quand"].date() for x in r["planning"]["lignes"]}), 2)

    def test_09_changement_de_planning(self):
        q = datetime(2031, 2, 2, 14, 30, tzinfo=timezone.utc)
        clips = [clip(1, A, debut=0), clip(2, B, debut=10), clip(3, B, debut=60)]
        dec = {"M0001": {"statut": "approuve", "chaine": A, "prevu_le": q.isoformat()}, "M0002": {"statut": "approuve", "chaine_prevue": B}, "M0003": {"statut": "approuve", "chaine_prevue": B}}
        h = (q + timedelta(hours=3)).isoformat()
        with patch("musique.commun.lire", side_effect=lambda f, d: d):
            agence.appliquer_commandes([{"id": "1", "action": "reporter", "cible": "M0002", "horaire": h}, {"id": "2", "action": "reporter", "cible": "M0003", "horaire": h}], clips, dec, set())
        self.assertEqual((dec["M0002"]["collision"]["avec"], "horaire_propose" in dec["M0002"]), ("M0001", False))
        self.assertEqual(dec["M0003"]["horaire_propose"], h)                  # extraits différents : accepté

    def test_09b_dernier_controle_avant_envoi(self):
        q = (T + timedelta(hours=7, minutes=30)).isoformat()
        clips = [clip(1, A, debut=0), clip(2, B, debut=10)]
        dec = {"M0001": {"statut": "publie", "campagne": "c", "chaine": A, "prevu_le": q, "publie_le": q, "buffer": {"id1": {"post": "p", "chaine": A, "prevu": q}}},
               "M0002": {"statut": "approuve", "campagne": "c", "chaine": B, "chaine_prevue": B, "prevu_le": q}}
        with tempfile.TemporaryDirectory() as d, patch.object(publier, "DATA", Path(d)), patch.object(ex, "contexte", return_value=None), \
                patch.object(buffer, "programmer", side_effect=AssertionError("envoi interdit")), patch.object(publier.cloud, "envoyer", side_effect=AssertionError("envoi interdit")):
            self.assertEqual(publier.programmer(cfg(), {c["id"]: c for c in clips}, dec, T + timedelta(hours=3)), 0)
        self.assertEqual(dec["M0002"]["collision"]["avec"], "M0001")
        self.assertNotIn("prevu_le", dec["M0002"])
        self.assertEqual(dec["M0001"]["prevu_le"], q)                          # la publication programmée n'est pas touchée

    def test_10_passage_unique_impose(self):
        clips = [clip(1, A, debut=23, source_passage="campagne"), clip(2, B, debut=23, source_passage="campagne")]
        r, _ = passage(clips)
        j = {x["code"]: x["quand"].date() for x in r["planning"]["lignes"]}
        self.assertNotEqual(j["M0001"], j["M0002"])
        c = cfg()
        c["chaines"] = [dict(x, heures=["15:30"], par_jour=1) for x in c["chaines"]]
        camps = {"c": camp(date_fin="2031-02-01")}                              # une seule journée possible
        r, _ = passage(clips, camps=camps, c=c)
        self.assertEqual(len(r["planning"]["lignes"]), 1)
        a = [x for x in r["alertes"] if x["type"] == "collision"]
        self.assertEqual(len(a), 1)
        x = next(iter(r["planning"]["collisions"].values()))[0]
        self.assertEqual(x["correction"], "autre_jour")

    def test_choix_des_images_evite_les_moments_reserves(self):
        plans = [{"nom": f"p{i}.mp4", "duree": 12.0, "origine": "generale", "mouvement": .5} for i in range(4)]
        autres = [registre.fiche(dict(clip(1, A), plans=[{"nom": f"p{i}.mp4", "debut_source": 0, "duree": 6} for i in range(4)]))]
        pris = registre.fenetres_prises(plans, autres, {})
        choix = visuels.choisir_plans(plans, [(i * 3.0, i * 3.0 + 3, .5) for i in range(4)], "g", reservees=pris)
        self.assertTrue(all(x["depart"] >= 6 for x in choix))


class Simultanes(unittest.TestCase):
    """Scénario 7 : deux montages réels en parallèle, vrai Git, un seul gagne le passage."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        r = Path(self.t.name)
        g = lambda *a, cwd=r: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)  # noqa: E731
        g("init", "-q", "--bare", "-b", "main", "depot.git")
        for n in ("un", "deux"):
            g("clone", "-q", "depot.git", n)
            g("config", "user.name", "t", cwd=r / n)
            g("config", "user.email", "t@t", cwd=r / n)
            if n == "un":
                g("checkout", "-q", "-B", "main", cwd=r / n)
                (r / n / "data").mkdir()
                (r / n / "data" / "clips.json").write_text("[]")
                g("add", ".", cwd=r / n)
                g("commit", "-q", "-m", "base", cwd=r / n)
                g("push", "-q", "origin", "main", cwd=r / n)
        self.r = r

    def tearDown(self):
        self.t.cleanup()

    def test_07b_deux_remplacements_simultanes(self):
        """01/01 : même compte, même morceau, même extrait neuf → le second est prévenu ; autre extrait → les deux passent."""
        def resa(code, depart, i=3):
            return {"code": code, "compte": "@a", "artiste": "x", "morceau": "m", "run": code, "le": T.isoformat(), "neufs": [i],
                    "extraits": [{"i": 0, "source": "commun", "a": 0, "b": 2}, {"i": i, "source": "villa", "a": depart, "b": depart + 2}]}

        def tenter(n, r):
            v = registre.Verrou(self.r / n)
            try:
                return [x["code"] for x in registre.reserver(v.dossier, [r], T, v.git)]
            finally:
                v.fermer()
        self.assertEqual(tenter("un", resa("M1", 0)), [])
        self.assertEqual(tenter("deux", resa("M2", 1)), ["M1"])            # même moment : refusé, à rechoisir
        self.assertEqual(tenter("deux", resa("M2", 5)), [])                # autre moment du même fichier
        self.assertEqual(tenter("un", {**resa("M3", 9), "morceau": "autre", "son": "s2"}), [])
        self.assertTrue(registre.meme_choix({**resa("M4", 9, 0)}, {**resa("M5", 0, 0)}))     # même fichier en miniature

    def test_07_deux_montages_simultanes(self):
        from concurrent.futures import ThreadPoolExecutor
        import time
        fiches = {"un": registre.fiche(clip(1, A, debut=10)), "deux": registre.fiche(clip(2, B, debut=20))}
        (self.r / "un" / "data" / "en_cours_de_travail.txt").write_text("montage")

        def tenter(n):
            v = registre.Verrou(self.r / n)
            try:
                return registre.reserver(v.dossier, [registre.reservation(fiches[n], n, T)], T, v.git, pause=lambda s: time.sleep(.05))
            finally:
                v.fermer()
        with ThreadPoolExecutor(2) as p:
            res = dict(zip(("un", "deux"), p.map(tenter, ("un", "deux"))))
        self.assertEqual(sorted(len(x) for x in res.values()), [0, 1])         # l'un réserve, l'autre est prévenu
        perdant = next(n for n, x in res.items() if x)
        fiches[perdant].update(debut=70, fin=105, extraits=[])
        self.assertEqual(tenter(perdant), [])                                   # autre passage : accepté
        self.assertTrue((self.r / "un" / "data" / "en_cours_de_travail.txt").exists())
        subprocess.run(["git", "pull", "-q"], cwd=self.r / "un", check=True)
        import json
        self.assertEqual({x["code"] for x in json.loads((self.r / "un/data/reservations_extraits.json").read_text())}, {"M0001", "M0002"})

    def test_reservation_expire_et_meme_compte_libre(self):
        vieux = registre.reservation(registre.fiche(clip(1, A)), "r", T - timedelta(hours=7))
        self.assertEqual(registre.actives([vieux], T), [])
        reg = registre.construire([], {}, {}, None, [registre.reservation(registre.fiche(clip(1, A)), "r", T)], T)
        self.assertEqual(len(registre.concurrentes(reg, B, "a", "Morceau", "", registre.jour(T))), 1)
        self.assertEqual(registre.concurrentes(reg, A, "a", "Morceau", "", registre.jour(T)), [])


class Coupe(unittest.TestCase):
    def test_installation_legere(self):
        """Publication, contrôle Buffer et chef d'agence tournent sur GitHub avec `requests` seul (sans numpy ni outils vidéo)."""
        import sys
        code = ("import sys\nfor m in ('numpy','cv2','librosa','mediapipe','faster_whisper','torch','scenedetect','nudenet'): sys.modules[m]=None\n"
                "import musique.publier, musique.agence, musique.decider, musique.drive, musique.rapport, musique.ressources, "
                "musique.demandes_paroles, musique.chef, musique.registre, musique.comptes\n"
                "from musique import registre\n"
                "a={'code':'A','artiste':'a','morceau':'m','debut':0,'fin':9,'mots':[],'extraits':[],'ouverture':{'image':'0'*16},'images':['0'*16]*8}\n"
                "print(len(registre.collisions(a, dict(a, code='B'))))")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(__file__).parent.parent)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])

    def test_interrupteur_coupe_par_defaut(self):
        c = cfg()
        del c["agence"]["chef_v2"]
        self.assertFalse(ex.unifie(c))
        self.assertIsNone(ex.contexte(c, [], {}, T))

    def test_en_cours_par_compte(self):
        e = {}
        for n in (A, B):
            agence.noter_lancement(e, {"campagne": "c", "nb": 2, "artiste": "a", "titre": "X", "compte": n, "projet": True, "par_compte": True}, T)
        self.assertEqual((e["c"]["nb"], len(e["c"]["pistes"])), (4, 2))
        self.assertEqual(chef.en_production(e, {})[0], {A: 2, B: 2})


if __name__ == "__main__":
    unittest.main()
