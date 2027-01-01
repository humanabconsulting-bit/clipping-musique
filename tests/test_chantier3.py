"""Chantier 3 — autonomie : arrêts d'urgence, aucun double envoi, relevés, remontages, conservation.
Les numéros renvoient aux 20 tests demandés. Rien n'est publié, soumis ni supprimé."""
import base64
import io
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from musique import agence, buffer, conservation, controle_montage, envois, publier, registre, releves, remontage, soumissions, suspensions

NOW = datetime(2027, 1, 20, 12, tzinfo=timezone.utc)
Q = NOW + timedelta(hours=3)


def iso(j=0, h=0):
    return (NOW - timedelta(days=j, hours=h)).isoformat()


class Arrets(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.d = Path(self.t.name)
        self.addCleanup(self.t.cleanup)

    def poser(self, **c):
        (self.d / "suspensions.json").write_text(json.dumps({"composants": {k: {"suspendu": v} for k, v in c.items()}}))

    def test_absent_illisible_ensemble(self):
        self.assertEqual(suspensions.charger(self.d), set())
        self.poser(publications=True, production=False)
        self.assertEqual(suspensions.charger(self.d), {"publications"})
        self.poser(ensemble=True)
        self.assertEqual(suspensions.charger(self.d), set(suspensions.COMPOSANTS))
        (self.d / "suspensions.json").write_text("{cassé")
        self.assertEqual(suspensions.charger(self.d), set(suspensions.COMPOSANTS))

    def test_disparu_apres_initialisation(self):
        data = self.d / "data"
        (self.d / "config").mkdir()
        data.mkdir()
        cfg = self.d / "config" / "reglages.json"
        cfg.write_text("{}")
        self.assertEqual(suspensions.charger(data), set())                       # jamais initialisé
        cfg.write_text('{"suspensions_initialisees": true}')
        self.assertEqual(suspensions.charger(data), set(suspensions.COMPOSANTS))   # disparu : tout attend
        (data / "suspensions.json").write_text('{"composants": {}}')
        self.assertEqual(suspensions.charger(data), set())
        (data / "suspensions.json").unlink()
        cfg.write_text("{cassé")
        self.assertEqual(suspensions.charger(data), set(suspensions.COMPOSANTS))
        s = releves.services({"publication_auto": True, "chaines": []}, {"DATA": data}, NOW)  # la surveillance continue
        self.assertIn("chef", s)

    def test_13_14_composants_independants(self):
        self.poser(production=True)
        a = agence.regl({"agence": {"actif": True, "production_auto": True, "participation_auto": True}}, suspensions.commandes(self.d))
        self.assertEqual((a["production_auto"], a["participation_auto"], a["pause"]), (False, True, False))
        self.poser(participation=True)
        a = agence.regl({"agence": {"production_auto": True, "participation_auto": True}}, suspensions.commandes(self.d))
        self.assertEqual((a["production_auto"], a["participation_auto"]), (True, False))

    def test_14_publication_et_programmation_arretees(self):
        for comp, f in (("publications", publier.programmer), ("programmation", publier.planifier)):
            self.poser(**{comp: True})
            with patch.object(agence, "charger_commandes", lambda: suspensions.commandes(self.d)), patch("builtins.print"), \
                    patch.object(publier.buffer, "programmer", side_effect=AssertionError("envoi interdit")):
                self.assertEqual(f({"chaines": []}, {}, {}, NOW), 0)

    def test_14_montage_direct_arrete(self):
        self.poser(production=True)
        env = {"DONNEES": str(self.d.parent), "GITHUB_OUTPUT": str(self.d / "out"), "I_SOURCE": "a.mp3", "I_ARTISTE": "x"}
        with patch.object(suspensions, "charger", return_value={"production"}), redirect_stdout(io.StringIO()):
            controle_montage.executer("verifier", env, NOW)
        self.assertEqual((self.d / "out").read_text().strip(), "monter=non")

    def test_soumissions_arretees(self):
        self.poser(soumissions=True)
        with patch.object(soumissions, "_charger", return_value={"DATA": self.d}), patch("builtins.print") as p, \
                patch.object(soumissions, "appliquer", side_effect=AssertionError("envoi interdit")):
            self.assertEqual(soumissions.main(["appliquer", "--ecrire"]), 0)
        self.assertIn("suspendues", str(p.call_args_list))


class FauxGh:
    """Branche `releves` simulée, avec refus si le sha n'est plus le bon."""
    def __init__(self):
        self.f, self.v, self.avant_put, self.panne = {}, 0, None, False

    def __call__(self, *a, corps=None):
        if self.panne:
            return 1, "HTTP 502"
        chemin = a[-1]
        nom = chemin.split("/contents/")[-1].split("?")[0]
        if "PUT" in a:
            if self.avant_put:
                f, self.avant_put = self.avant_put, None
                f()
            if corps.get("sha") != (self.f.get(nom) or (None, None))[1]:
                return 1, "HTTP 409"
            self.v += 1
            self.f[nom] = (corps["content"], str(self.v))
            return 0, "{}"
        if "/contents/" in chemin:
            return (0, json.dumps({"content": self.f[nom][0], "sha": self.f[nom][1]})) if nom in self.f else (1, "HTTP 404")
        return 0, '{"sha":"x"}'

    def doc(self, nom):
        return json.loads(base64.b64decode(self.f[nom][0]))


class Buffer:
    """Faux Buffer : garde les posts acceptés, peut perdre une réponse, cacher un post ou tomber en panne."""
    def __init__(self):
        self.posts, self.crees, self.perdre, self.cacher, self.illisible = [], 0, False, False, False

    def lire(self):
        if self.illisible:
            raise TimeoutError
        return [] if self.cacher else list(self.posts)

    def creer(self, **plus):
        self.crees += 1
        self.posts.append({"id": f"p{self.crees}", "channelId": "k", "dueAt": Q.isoformat(), "text": "légende  #a", "status": "scheduled", **plus})
        if self.perdre:
            raise TimeoutError("réponse perdue")
        return f"p{self.crees}"


class Envois(unittest.TestCase):
    def setUp(self):
        self.b, self.gh = Buffer(), FauxGh()
        self.mem = self.passage()
        self.k = envois.cle("M1", "@a")

    def passage(self):
        """Un autre passage GitHub : sa propre mémoire vive, la même branche."""
        return releves.Intentions(self.gh, True, lambda s: None)

    def go(self, h=0, creer=None, texte="légende #a", mem=None, quand=Q, unique=True, **plus):
        return envois.envoyer(code="M1", chaine="@a", canal="k", texte=texte, quand=quand, maintenant=NOW + timedelta(hours=h),
                              lire_posts=self.b.lire, creer=creer or self.b.creer, memoire=mem or self.mem, legende_unique=unique, **plus)

    def etat(self):
        return self.gh.doc("intentions.json")["envois"][self.k]["etat"]

    def test_publication_a_verifier_dans_le_programme(self):
        """La boucle de publication réelle : doute gardé, jamais recréé, levé par la preuve ou par le propriétaire."""
        clips = {"i": {"id": "i", "code": "M1", "legende": "légende #a"}}
        cfg = {"chaines": [{"nom": "@a", "buffer_id": "k", "actif": True}]}
        self.b.perdre = self.b.cacher = True
        with self.assertRaises(envois.AVerifier):
            self.go()

        def lever(d, ordres=(), h=1):
            connus, legendes = publier.envois_connus(clips, d)
            with patch.object(buffer, "posts", lambda *a: self.b.lire()), patch.object(buffer, "organisations", lambda: [{"id": "o"}]), \
                    patch.object(buffer, "programmer", side_effect=AssertionError("création interdite")), patch("builtins.print"):
                publier.lever_doutes(cfg, clips, d, self.passage(), list(ordres), connus, legendes, NOW + timedelta(hours=h))
            return d["i"]
        frais = lambda: {"i": {"chaine": "@a", "statut": "approuve", "prevu_le": Q.isoformat(),
                               "envoi_a_verifier": {"le": NOW.isoformat(), "chaine": "@a", "prevu": Q.isoformat()}}}
        for h in (1, 48):
            self.assertIn("envoi_a_verifier", lever(frais(), h=h))
        absente = {"action": "buffer_absente", "cible": "M1", "source": "studio", "le": (NOW + timedelta(hours=1)).isoformat()}
        d = lever(frais(), [absente], h=48)
        self.assertNotIn("envoi_a_verifier", d)
        self.assertNotIn("prevu_le", d)                       # créneau passé : seulement replacée au planning
        self.b.cacher = False
        d = lever(frais(), h=1)
        self.assertEqual((d["statut"], d["buffer"]["k"]["post"]), ("publie", "p1"))
        self.assertEqual(self.b.crees, 1)

    def test_reservation_ecrite_avant_appel(self):
        def creer():
            self.assertEqual(self.etat(), "en_cours")
            return self.b.creer()
        self.assertEqual(self.go(creer=creer), ("p1", False))
        self.assertEqual(self.etat(), "confirmee")

    def test_03_arret_avant_enregistrement_final(self):
        self.go()                                             # accepté, puis décisions perdues
        self.assertEqual(self.go(mem=self.passage()), ("p1", True))
        self.assertEqual(self.b.crees, 1)

    def test_04_reponse_perdue_post_visible(self):
        self.b.perdre = True
        self.assertEqual(self.go()[0], "p1")                  # relu tout de suite
        self.assertEqual((self.go()[0], self.b.crees), ("p1", 1))

    def test_accepte_mais_invisible_jamais_recree(self):
        """Constat de Codex : dix minutes, une heure ou trois jours sans voir le post ne prouvent pas son absence."""
        self.b.perdre = self.b.cacher = True
        with self.assertRaises(envois.AVerifier):
            self.go()
        for h in (0.2, 1, 2, 72):
            with self.assertRaises(envois.AVerifier):
                self.go(h, mem=self.passage())
            with self.assertRaises(envois.AVerifier):         # changer le créneau ne contourne rien
                self.go(h, mem=self.passage(), quand=Q + timedelta(days=5))
        self.assertEqual((self.b.crees, self.etat()), (1, "incertaine"))
        self.b.cacher = False
        r = dict(code="M1", chaine="@a", canal="k", texte="légende #a", lire_posts=self.b.lire, memoire=self.passage(), maintenant=NOW)
        self.assertEqual(envois.resoudre(**r, reponse="", legende_unique=True), ("confirmee", "p1"))
        self.assertEqual(self.b.crees, 1)

    def test_deux_passages_simultanes_un_seul_post(self):
        """Les deux lisent un état vide ; le second réserve pendant que le premier écrit sa réservation."""
        autre = []
        self.gh.avant_put = lambda: autre.append(self.go(mem=self.passage()))
        with self.assertRaises(envois.Attendre):
            self.go()
        self.assertEqual((autre, self.b.crees), ([("p1", False)], 1))

    def test_deux_passages_reels_en_parallele(self):
        verrou, vus, sorties = threading.Lock(), threading.Barrier(2), []
        brut = self.gh

        def gh(*a, corps=None):
            with verrou:
                return brut(*a, corps=corps)

        def lire_posts():
            vus.wait(5)                                       # les deux ont lu une file vide avant de réserver
            return []

        def passe():
            try:
                sorties.append(envois.envoyer(code="M1", chaine="@a", canal="k", texte="x", quand=Q, maintenant=NOW, lire_posts=lire_posts,
                                              creer=self.b.creer, memoire=releves.Intentions(gh, True, lambda s: None))[0])
            except envois.Attendre:
                sorties.append("attend")
        fils = [threading.Thread(target=passe) for _ in range(2)]
        [f.start() for f in fils]
        [f.join() for f in fils]
        self.assertEqual((sorted(sorties), self.b.crees), (["attend", "p1"], 1))

    def test_reservation_ecrite_mais_reponse_github_perdue(self):
        brut, n = self.gh, []

        def gh(*a, corps=None):
            r = brut(*a, corps=corps)
            if "PUT" in a and not n:
                n.append(1)
                return 1, "HTTP 502"
            return r
        self.assertEqual(self.go(mem=releves.Intentions(gh, True, lambda s: None)), ("p1", False))
        self.assertEqual(self.b.crees, 1)

    def test_legende_identique_ambigue(self):
        self.b.creer()
        with self.assertRaises(envois.AVerifier):             # même légende sur plusieurs de nos vidéos : pas une preuve
            self.go(unique=False)
        self.b.posts.append(dict(self.b.posts[0], id="p9"))
        with self.assertRaises(envois.AVerifier):             # deux posts identiques à la même heure
            self.go()
        self.assertEqual(self.b.crees, 1)

    def test_media_et_identifiant_font_foi(self):
        self.b.creer(media="M1", text="légende changée")
        self.assertEqual(self.go(unique=False), ("p1", True))
        self.b.posts[0]["media"] = "M2"                       # même légende, même heure, autre vidéo
        self.gh.f.clear()
        with self.assertRaises(envois.AVerifier):
            self.go(texte="légende changée")
        self.b.posts = [{"id": "p1", "channelId": "k", "dueAt": Q.isoformat(), "text": "légende #a", "status": "scheduled"}]
        with self.assertRaises(envois.AVerifier):             # post déjà rattaché à une autre vidéo
            self.go(connus={"p1": "M2"})
        self.b.posts[0].update(media="M1", dueAt=(Q + timedelta(days=1)).isoformat())
        with self.assertRaises(envois.AVerifier):             # la même vidéo à une autre heure
            self.go()
        self.assertEqual(self.b.crees, 1)

    def test_refus_explicite_deux_essais_au_plus(self):
        essais = []

        def refus():
            essais.append(1)
            raise envois.Refus("limite")
        for h in (0, 1):
            with self.assertRaises(envois.Refus):
                self.go(h, creer=refus)
        with self.assertRaises(envois.AVerifier):
            self.go(2, creer=refus)
        self.assertEqual(len(essais), 2)

    def test_reponse_du_proprietaire(self):
        self.b.perdre = self.b.cacher = True
        with self.assertRaises(envois.AVerifier):
            self.go()
        ordres = [{"action": "buffer_absente", "cible": "M1", "source": "studio", "le": iso(h=1)},
                  {"action": "buffer_absente", "cible": "M1", "source": "autre", "le": iso(h=-1)}]
        self.assertEqual(envois.ordre(ordres, "M1", iso()), "")          # trop vieux, ou pas venu de Studio
        ordres.append({"action": "buffer_absente", "cible": "M1", "source": "studio", "le": iso(h=-1)})
        self.assertEqual(envois.ordre(ordres, "M1", iso()), "absente")
        r = dict(code="M1", chaine="@a", canal="k", texte="légende #a", lire_posts=self.b.lire, memoire=self.mem, maintenant=NOW)
        self.assertEqual(envois.resoudre(**r, reponse="")[0], "a_verifier")
        self.b.cacher = False                                 # dit « absente », mais Buffer la montre : jamais libérée
        self.assertEqual(envois.resoudre(**r, reponse="absente")[0], "a_verifier")
        self.b.posts.clear()
        self.assertEqual(envois.resoudre(**r, reponse="absente")[0], "libre")
        self.b.perdre = False
        self.assertEqual((self.go()[0], self.b.crees), ("p2", 2))

    def test_sans_trace_durable_rien(self):
        self.gh.panne = True
        with self.assertRaises(envois.Attendre):
            self.go()
        self.assertEqual(self.b.crees, 0)

    def test_memoire_disparue_apres_initialisation(self):
        with patch.object(releves, "initialise", return_value=True), self.assertRaises(envois.Attendre):
            self.go()
        self.assertEqual(self.b.crees, 0)

    def test_buffer_illisible(self):
        self.b.illisible = True
        with self.assertRaises(envois.Attendre):
            self.go()
        self.assertEqual((self.b.crees, self.gh.f), (0, {}))

    def test_retire_de_buffer_a_la_main(self):
        self.go()
        self.b.posts.clear()
        with self.assertRaises(envois.AVerifier):
            self.go(mem=self.passage())
        self.mem.noter(self.k, etat="annulee")                # annulée par nous : l'absence est certaine
        self.assertEqual(self.go(mem=self.passage())[0], "p2")

    def test_publication_immediate_meme_protection(self):
        self.b.perdre = self.b.cacher = True
        for _ in range(2):
            with self.assertRaises(envois.AVerifier):
                self.go(immediat=True)
        self.assertEqual(self.b.crees, 1)

    def test_erreurs_buffer_certaines_ou_non(self):
        class R:
            headers = {}

            def __init__(self, s, j=None):
                self.status_code, self.j = s, j

            def json(self):
                return self.j

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise RuntimeError(self.status_code)
        refus = lambda t: R(200, {"data": {"createPost": {"__typename": t, "message": "x"}}})     # noqa: E731
        cas = [(R(429), True), (R(401), True), (R(502), False), (refus("InvalidInputError"), True), (refus("LimitReachedError"), True),
               (refus("UnexpectedError"), False), (R(200, {"errors": [{"message": "x"}]}), False)]
        for r, certain in cas:
            with patch.dict("os.environ", {buffer.CLE: "x"}), patch.object(buffer.requests, "post", return_value=r), \
                    self.assertRaises(RuntimeError) as e:
                buffer.programmer("k", "tiktok", "t", "u", None)
            self.assertEqual(isinstance(e.exception, envois.Refus), certain, r.status_code)

    def test_media_lu_ou_lecture_habituelle(self):
        n = {"id": "p", "assets": [{"source": "https://x/musique-M0123.mp4?s=1"}]}
        ok = lambda q, v: {"posts": {"edges": [{"node": dict(n)}]}}                      # noqa: E731
        with patch.object(buffer, "AVEC_MEDIA", True), patch.object(buffer, "gql", side_effect=ok):
            self.assertEqual(buffer.posts("o", ["k"])[0]["media"], "M0123")

        def ancien(q, v):
            if "assets" in q:
                raise envois.Refus("champ inconnu")
            return {"posts": {"edges": [{"node": {"id": "p"}}]}}
        with patch.object(buffer, "AVEC_MEDIA", True), patch.object(buffer, "gql", side_effect=ancien):
            self.assertEqual(buffer.posts("o", ["k"]), [{"id": "p"}])
            self.assertFalse(buffer.AVEC_MEDIA)


class Conflits(unittest.TestCase):
    def test_remplacant_permis(self):
        """01/01 (M0234, M0235) : pas de série sans image de l'artiste ; ouverture jamais reprise d'une vidéo du même morceau."""
        B = {"banque-generale": {n: {"duree": 9, "largeur": 1080, "hauteur": 1920, **x} for n, x in
                                 {"snow-fall-3.mp4": {"serie": "Snowfall"}, "villa.mp4": {}, "yacht.mp4": {}}.items()}}
        f = {"code": "M2", "artiste": "a", "morceau": "t", "compte": "@a", "extraits": [], "statut": "attente"}
        g = {**f, "code": "M1", "extraits": [{"i": 0, "source": registre.source("villa.mp4", {}), "a": 0, "b": 1}]}
        plans = [{"nom": "snow-fall-1.mp4", "depart": 0, "duree": 2, "origine": "generale"}] * 2
        B["banque-generale"]["snow-fall-1.mp4"] = {"duree": 2, "largeur": 1080, "hauteur": 1920, "serie": "Snowfall"}
        r = registre.remplacements(plans, [1, 2], f, {"M1": g, "M2": f}, B, {})
        self.assertEqual([x["nom"] for x in r], ["yacht.mp4", "villa.mp4"])

    def test_sans_outils_de_montage(self):
        """Panne du 31/12 : le serveur du chef et de la publication n'a ni numpy ni OpenCV. Même calcul sans eux."""
        code = """import sys
for m in ('numpy','cv2','librosa','mediapipe','scenedetect','PIL','torch','faster_whisper','nudenet'): sys.modules[m]=None
from musique import agence, chef, exploitation, publier, registre, releves, remontage, soumissions
f={'code':'M2','artiste':'a','compte':'@a','titre':'t','extraits':[],'statut':'approuve'}
r=registre.remplacements([{'nom':'x.mp4','depart':0,'duree':2}],[1],f,{'M2':f},{'banque-generale':{'y.mp4':{'duree':9,'largeur':1080,'hauteur':1920}}},{},agence.visuels_regles())
assert r[0]['nom']=='y.mp4', r"""
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(__file__).parents[1])
        self.assertEqual(r.returncode, 0, r.stderr[-600:])

    """M0192 / M0198 / M0199 : même morceau, même compte, presque les mêmes extraits."""
    def clip(self, code, noms, **plus):
        return {"id": code, "code": code, "artiste": "a", "titre_son": "t", "compte_cible": "@a", "debut": 0, "fin": 30,
                "plans": [{"nom": n, "depart": 0, "duree": 2, "origine": "generale"} for n in noms], **plus}

    def reg(self, *clips):
        return registre.construire(list(clips), {}, None)

    def test_une_seule_garde_sa_place(self):
        r = self.reg(self.clip("M1", "abcd"), self.clip("M2", "abce"), self.clip("M3", "abfg"), self.clip("M4", "hijk"))
        c = registre.conflits(["M1", "M2", "M3", "M4"], r)
        self.assertEqual((sorted(c), c["M2"]["plans"], c["M2"]["avec"], c["M2"]["minimum"], c["M3"]["minimum"]), (["M2", "M3"], [1, 2, 3], ["M1"], 2, 1))

    def test_ressemblance_autre_moment_autre_compte_autre_morceau(self):
        a = self.clip("M1", "abcd", empreinte={"images": ["0" * 16] * 8})
        moment = self.clip("M2", "abcd", empreinte={"images": ["0" * 16] * 8})
        for p in moment["plans"]:
            p["depart"] = 8                                   # même fichier, autre moment : pas un doublon exact
        r = self.reg(a, moment, self.clip("M3", "abcd", compte_cible="@b"), self.clip("M4", "abcd", titre_son="u"))
        self.assertEqual(registre.conflits(["M1", "M2", "M3", "M4"], r), {})

    def test_accepte_par_le_proprietaire(self):
        r = self.reg(self.clip("M1", "abcd"), self.clip("M2", "abcd"))
        self.assertEqual(registre.conflits(["M1", "M2"], r, {"M2": ["M1"]}), {})
        clips, dec = [self.clip("M1", "abcd"), self.clip("M2", "abcd")], {}
        agence.appliquer_commandes([{"id": "1", "action": "garder_extraits", "cible": "M2", "avec": ["M1", "M999"], "le": iso()}], clips, dec, set())
        self.assertEqual(dec["M2"]["extraits_acceptes"], ["M1"])

    def test_remplacements_sans_toucher_au_reste(self):
        banque = {"banque-generale": {n: {"duree": 5, "tags": ["auto"], "luminosite": .3} for n in "abcdxyz"},
                  "banque-autre": {"interdit": {"duree": 9, "tags": ["auto"]}}}
        m1, m2 = self.clip("M1", "abcd"), self.clip("M2", "abce")
        r = self.reg(m1, m2)
        n = registre.conflits(["M1", "M2"], r)["M2"]["plans"]
        out = registre.remplacements(m2["plans"], n, r["M2"], r, banque)
        self.assertEqual([x["plan"] for x in out], [1, 2, 3])
        neuf = [dict(p) for p in m2["plans"]]
        for x in out:
            neuf[x["plan"] - 1].update(nom=x["nom"], depart=x["depart"])
        self.assertNotIn("interdit", [p["nom"] for p in neuf])
        r["M2"] = registre.fiche(dict(m2, plans=neuf))
        self.assertEqual((registre.conflits(["M1", "M2"], r), registre.plans_communs(r["M2"], r["M1"]), neuf[3]), ({}, [], m2["plans"][3]))

    def test_consigne_studio(self):
        c = {"code": "M0009", "id": "x", "source": "sons/a.mp3", "compte_cible": "@a", "debut": 7.5, "fin": 40, "artiste": "a",
             "plans": [{}] * 8}
        d = {"a_refaire": {"consignes": "Remplacer les extraits 1, 3, 7", "demande_le": "2027-01-01T10:00:00Z"}}
        o = remontage.options_exactes(c, d, {})
        self.assertTrue(o.startswith("--refaire M0009 --remplacer-plans 1,3,7 --debut 7.5 --fin 40 --compte @a --demande remontage-M0009-"))
        self.assertEqual(remontage.options_exactes(c, {"a_refaire": {"consignes": "Corriger les paroles"}}, {}), "")
        self.assertEqual(remontage.options_exactes(c, {"a_refaire": {"consignes": "Remplacer les extraits 1, 9"}}, {}), "")
        self.assertEqual(remontage.options_exactes(c, {"a_refaire": {"consignes": "Remplacer les extraits 1 · plus sombre"}}, {}), "")
        q = remontage.lire_demande("Remplacer les extraits 1, 3, 7")
        self.assertEqual((q["plans"], q["libre"]), ([1, 3, 7], ""))
        self.assertTrue(remontage.lire_demande("Remplacer les extraits du début")["libre"])


class Releves(unittest.TestCase):
    CFG = {"publication_auto": True, "chaines": [{"nom": "@a", "actif": True}, {"nom": "@b", "actif": True}]}

    def test_06_un_seul_compte_deconnecte(self):
        s = releves.services(self.CFG, {"comptes_buffer": {"@a": {"ok": False, "erreur": "clé refusée", "le": iso()}, "@b": {"ok": True, "le": iso()}}}, NOW)
        self.assertEqual((s["buffer:@a"]["etat"], s["buffer:@b"]["etat"]), ("panne", "ok"))
        self.assertIn("ce compte seulement", s["buffer:@a"]["consequence"])

    def test_absence_de_releve_jamais_ok(self):
        s = releves.services(self.CFG, {}, NOW)
        for k in ("buffer:@a", "2424", "chef", "montage", "drive", "soumissions", "consolidation"):
            self.assertEqual(s[k]["etat"], "inconnu", k)
        self.assertEqual(s["paroles"]["etat"], "panne")

    def test_succes_technique_sans_operation(self):
        d = {"clips": [{"id": "i", "code": "M1"}], "decisions": {"i": {"statut": "approuve", "prevu_le": (NOW + timedelta(hours=2)).isoformat()}}}
        ok, t = releves.effet("publication", self.CFG, d, NOW, NOW)
        self.assertFalse(ok)
        self.assertIn("1 validée(s) non envoyée(s)", t)
        doc = releves.noter({}, "publication", cfg=self.CFG, d=d, now=NOW, debut=NOW, technique="success", passage="1", declencheur="schedule")
        self.assertNotIn("derniere_reussie", doc["taches"]["publication"])

    def test_12_envoi_incertain_affiche(self):
        d = {"clips": [{"id": "i", "code": "M1"}], "decisions": {"i": {"envoi_a_verifier": {"motif": "x"}}}}
        self.assertEqual(releves.services(self.CFG, d, NOW)["publications"]["etat"], "panne")

    def test_ecritures_simultanees_et_rejeu(self):
        gh = FauxGh()
        ecrire = lambda t, p: releves.modifier("etat.json", lambda x: releves.noter(                                    # noqa: E731
            x, t, cfg=self.CFG, d={}, now=NOW, debut=NOW, technique="success", passage=p, declencheur="schedule"), "m", gh, pause=lambda s: None)
        ecrire("chef", "1")
        gh.avant_put = lambda: ecrire("drive", "2")           # un autre passage écrit entre la lecture et l'écriture
        ecrire("buffer", "3")
        ecrire("buffer", "3")
        t = gh.doc("etat.json")["taches"]
        self.assertEqual({k: len(v["passages"]) for k, v in t.items()}, {"chef": 1, "drive": 1, "buffer": 1})

    def test_intentions_illisibles_bloquent(self):
        gh = FauxGh()
        gh.panne = True
        with patch.object(releves, "sur_github", return_value=True):
            _, sauver = releves.intentions(NOW, gh)
        with self.assertRaises(releves.Illisible):
            sauver()

    def test_chiffres_du_jour(self):
        self.assertNotIn("produites", releves.chiffres({}, NOW))                     # rien lu : aucun zéro inventé
        d = {"clips": [{"id": "i", "code": "M1", "traite_le": iso(h=1)}, {"id": "j", "code": "M2", "traite_le": iso(1)}],
             "decisions": {"i": {"buffer": {"c": {"post": "p", "prevu": (NOW + timedelta(days=1)).isoformat()}}}, "j": {"publie_le": iso(h=2)}},
             "revenus_2424": {"maj": iso(), "campagnes": {"z": {"en_attente": 9, "recu": 4}, "y": {"en_attente": None}}}}
        c = releves.chiffres(d, NOW)
        self.assertEqual((c["produites"], c["publiees"], [x["code"] for x in c["demain"]], c["gains"]["en_attente"], c["gains"]["recu"]), (["M1"], ["M2"], ["M1"], 9, 4))
        self.assertNotIn("soumises", c)

    def test_19_cloudflare_muet_signale_une_fois(self):
        m = {}
        self.assertEqual(releves.surveiller(None, m, NOW), ("jamais_vu", False))
        self.assertEqual(releves.surveiller({"le": iso(h=1)}, m, NOW), ("ok", False))
        self.assertEqual(releves.surveiller({"le": iso(h=6)}, m, NOW), ("arrete", True))
        self.assertEqual(releves.surveiller({"le": iso(h=6)}, m, NOW), ("arrete", False))
        self.assertEqual(releves.surveiller({"le": iso()}, m, NOW), ("ok", False))
        self.assertEqual(m, {})


class Remontages(unittest.TestCase):
    def cas(self, consignes, **plus):
        c = {"id": "i", "code": "M0001", "source": "x/s.mp3", "artiste": "a", "titre_son": "t", "debut": 10, "fin": 40, "plans": [1],
             "compte_cible": "@a", "paroles_cle": "k", **plus}
        d = {"i": {"statut": "rejete", "a_refaire": {"consignes": consignes, "demande_le": "2027-01-19", "fait": False}}}
        return [c], d

    def go(self, c, d, bib=None, actif=True, mem=None, lancer=None):
        self.lances = getattr(self, "lances", [])
        return remontage.traiter(c, d, bib or {}, actif=actif, maintenant="2027-01-20T12:00:00+00:00", lancer=lancer or self.lances.append,
                                 intentions=mem if mem is not None else {}, sauver=lambda: None)

    def test_coupe_par_defaut(self):
        self.assertFalse(agence.regl({})["remontage_auto"])
        c, d = self.cas("Changer les extraits Lifestyle")
        self.assertEqual(self.go(c, d, actif=False)[0]["etat"], "simulation")
        self.assertEqual((self.lances, "lance_le" in d["i"]["a_refaire"]), ([], False))

    def test_cases_et_texte_libre(self):
        for t, etat in (("Changer les extraits Lifestyle", "lance"), ("Changer la première image", "lance"), ("Changer le passage musical · 0:34 à 1:12", "lance"),
                        ("Changer le passage musical", "intervention"), ("Corriger les paroles", "intervention"), ("Ajuster la luminosité", "claude"),
                        ("Changer la première image · mets plutôt le lac", "claude")):
            self.assertEqual(self.go(*self.cas(t))[0]["etat"], etat, t)
        opts = [x["options"] for x in self.lances]
        self.assertIn("--images-neuves", opts[0])
        self.assertIn("--ouverture-artiste", opts[1])
        self.assertIn("--debut 34 --fin 72", opts[2])
        self.assertNotIn("--refaire", opts[2])

    def test_08_correction_de_paroles_deja_en_bibliotheque(self):
        c, d = self.cas("Corriger les paroles")
        self.assertEqual(self.go(c, d, {"k": {"zones_valides": [[5, 60]]}})[0]["etat"], "lance")
        self.assertNotIn("--images-neuves", self.lances[0]["options"])

    def test_07_redemarrage_ne_relance_pas(self):
        c, d = self.cas("Changer la première image")
        mem = {}
        self.go(c, d, mem=mem)
        d["i"]["a_refaire"].pop("lance_le")                    # passage interrompu avant l'enregistrement
        self.assertEqual(self.go(c, d, mem=mem)[0]["etat"], "lance")
        self.assertEqual(len(self.lances), 1)
        c.append({"id": "n", "code": "M0002", "demande": remontage.identifiant("M0001", "2027-01-19")})
        self.assertEqual(self.go(c, d, mem=mem), [])
        self.assertEqual((d["i"]["a_refaire"]["nouvelle_version"], d["n"]["refait_depuis"]), ("M0002", "M0001"))

    def test_lancement_incertain_jamais_repete(self):
        def perdu(j):
            self.lances.append(j)
            raise TimeoutError
        c, d = self.cas("Changer la première image")
        mem = {}
        self.assertEqual(self.go(c, d, mem=mem, lancer=perdu)[0]["etat"], "intervention")
        self.go(c, d, mem=mem, lancer=perdu)
        self.assertEqual(len(self.lances), 1)


class Conserver(unittest.TestCase):
    LIEN = "https://tiktok.com/@a/video/123"

    def monde(self, c=None, d=None, vues=100, etat=None, stats_le=None, copies=1, **k):
        c = {"id": "i", "code": "M0001", "video": {"tag": "clips-2027-01", "nom": "a.mp4"}, **(c or {})}
        d = {"statut": "publie", "publie_le": iso(20), "lien_tiktok": self.LIEN, "lien_verifie_le": iso(20), "lien_controle_le": iso(1),
             "campagne": "z", "soumission_2424": "SOUMISE", **(d or {})}
        a = [{"tag": "clips-2027-01", "nom": "a.mp4", "taille": 40, "digest": "h", "cree": iso(20)}] * min(copies, 1) + \
            [{"tag": "autre", "nom": "b.mp4", "taille": 40, "digest": "h", "cree": iso(20)}] * (copies - 1)
        st = {"releves": [{"lien": self.LIEN, "vues": vues, "le": stats_le or iso(1)}]} if vues is not None else {}
        return conservation.contexte(NOW, [c], {"i": d}, {"z": {"statut": "TERMINEE", "date_fin": iso(40)[:10]}}, {}, st, etat or {}, {}, a)

    def raisons(self, **k):
        return conservation.juger_code("M0001", self.monde(**k))[1]

    def test_eligible_puis_chaque_protection(self):
        self.assertEqual(conservation.juger_code("M0001", self.monde())[:2], ("publiee", []))
        for nom, k in {"13 jours": {"d": {"publie_le": iso(13)}}, "12 pas confirmée": {"d": {"lien_tiktok": None}}, "lien ancien": {"d": {"lien_controle_le": iso(9)}},
                       "soumission": {"d": {"soumission_2424": "A_SOUMETTRE"}}, "stats absentes": {"vues": None}, "stats anciennes": {"stats_le": iso(9)},
                       "10 vues": {"vues": 50_000}, "9 protégée": {"etat": {"proteges": {"M0001": {}}}}, "gardée": {"etat": {"gardes": {"M0001": {}}}},
                       "programmée": {"d": {"buffer": {"b": {"prevu": (NOW + timedelta(hours=1)).isoformat()}}}}, "seuil réglé": {"vues": 600, "etat": {"seuil_vues": 500}},
                       "référence": {"c": {"reference": True}}, "introuvable": {"copies": 0}, "litige": {"d": {"litige": True}}}.items():
            self.assertTrue(self.raisons(**k), nom)

    def ordre(self, **k):
        return {"id": "o1", "le": iso(), "liste_du": iso(1), "codes": ["M0001"], "par": "proprietaire", "derniere_copie_ok": True, **k}

    def test_09_10_recontrole_a_la_confirmation(self):
        self.assertEqual(conservation.recontroler(self.ordre(), self.monde(), set())["permis"], ["M0001"])
        r = conservation.recontroler(self.ordre(), self.monde(vues=51_000), set())
        self.assertEqual((r["permis"], r["bloques"]), ([], {"M0001": ["51000 vues"]}))
        self.assertEqual(conservation.recontroler(self.ordre(), self.monde(etat={"proteges": {"M0001": {}}}), set())["permis"], [])

    def test_11_derniere_copie(self):
        r = conservation.recontroler(self.ordre(derniere_copie_ok=False), self.monde(), set())
        self.assertIn("dernière copie", r["bloques"]["M0001"][0])
        self.assertEqual(conservation.recontroler(self.ordre(derniere_copie_ok=False), self.monde(copies=2), set())["permis"], ["M0001"])

    def test_20_ordre_rejoue_ou_ancien(self):
        x = self.monde()
        for k, deja in (({}, {"o1"}), ({"le": iso(2)}, set()), ({"liste_du": iso(8)}, set()), ({"par": "claude"}, set()), ({"le": None}, set())):
            r = conservation.recontroler(self.ordre(**k), x, deja)
            self.assertTrue(r["refus"])
            self.assertEqual(r["permis"], [])

    def test_15_saturation(self):
        G = 1024 ** 3
        self.assertEqual([conservation.occupation(p * G // 10, 10 * G)["niveau"] for p in (60, 70, 85, 95)], ["normal", "anticipation", "nettoyage", "critique"])
        r = conservation.occupation(10 * G, None, G, NOW)
        self.assertNotIn("pourcent", r)                       # capacité inconnue : jamais de pourcentage inventé
        self.assertEqual(conservation.occupation(5 * G, 10 * G, G, NOW)["saturation_le"], "2027-01-25")

    def test_refusee_7_jours_et_fiche_gardee(self):
        for j, ok in ((6, False), (8, True)):
            x = self.monde(d={"statut": "rejete", "publie_le": None, "lien_tiktok": None, "maj": iso(j)})
            self.assertEqual(not conservation.juger_code("M0001", x)[1], ok)
        f = conservation.fiche_permanente({"code": "M0001", "plans": [1]}, {"lien_tiktok": self.LIEN}, {})
        self.assertEqual((f["master"], f["lien_tiktok"], f["plans"]), ("supprimé", self.LIEN, [1]))

    def test_ressources_de_campagne(self):
        # règle unique (bibliotheque.py) : éphémère, dernière campagne officiellement finie depuis 5 jours, fichier prouvé
        x = self.monde()
        lot = (("r.mov", ["z"], "entrees", "rushs"), ("l.mov", ["z"], "banque-generale", "lifestyle"), ("p.mov", ["z", "y"], "entrees", "rushs"))
        for n, _, tag, _ in lot:
            x["ou"][n] = [{"tag": tag, "nom": n, "taille": 9, "digest": "sha256:" + n}]
        m = {"medias": {n: {"id": n, "type": t, "sha256": n, "nom_fichier": n, "campagnes": c, "emplacements": [f"release:{tag}/{n}"]}
                        for n, c, tag, t in lot}}
        self.assertEqual([r["nom"] for r in conservation.ressources_finies(m, x["campagnes"], x)], ["r.mov"])

    def test_aucun_code_de_suppression(self):
        t = Path(conservation.__file__).read_text()
        for mot in ("DELETE", "delete", "unlink", "rmtree", "os.remove"):
            self.assertNotIn(mot, t)


if __name__ == "__main__":
    unittest.main()
