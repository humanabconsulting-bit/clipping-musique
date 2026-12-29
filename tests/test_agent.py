"""Agent local Mac : file SQLite, reprise, politique du navigateur, interface et CYCLE COMPLET en bac à sable
(tâche → récupération → contrôle qualité → registre → stockage privé → montage → salle). Sans réseau."""
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from agent import base as agent_base
from agent import navigateur, taches
from agent.__main__ import tour


def video(chemin: Path):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=3",
                    "-f", "lavfi", "-i", "sine=r=48000:d=3", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(chemin)], check=True)


class Agent(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.base = agent_base.Base(self.d / "agent.db")
        (self.d / "donnees" / "data").mkdir(parents=True)
        (self.d / "donnees" / "data" / "campagnes.json").write_text('{"campagnes": {}}')
        self.cfg = {"mode": "reel", "depot_code": str(Path(__file__).resolve().parent.parent),
                    "depot_donnees": str(self.d / "donnees"), "dossier_import": str(self.d / "a-importer"),
                    "intervalle_synchro_min": 30, "essais_max": 3, "recuperer_ressources": False,
                    "pause_entre_taches_s": 0}
        self.releases, self.journal = self.d / "releases", []
        ctx = taches.Contexte(self.cfg, self.base)

        def ranger(f, tag, artiste):
            (self.releases / tag).mkdir(parents=True, exist_ok=True)
            shutil.copy(f, self.releases / tag / f"{artiste}_{f.name}")
            return f"release:{tag}/{artiste}_{f.name}"
        ctx.ranger = ranger
        ctx.sauver_donnees = lambda m: self.journal.append(("sauver", m))
        ctx.mettre_a_jour = lambda d, depot: False      # jamais de vraie synchro pendant les tests
        ctx.lancer_indexation = lambda b: self.journal.append(("indexer", b)) or f"indexation {b}"
        ctx.lancer_montage = lambda p: self.journal.append(("monter", p["source"])) or {"codes": ["M9999"]}
        self.ctx = ctx

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_cycle_complet(self):
        video(self.d / "a-importer" / "genezio" / "clip-test.mp4")
        tour(self.ctx, force_synchro=True)
        faites = {t["type"]: t for t in self.base.liste("faite")}
        self.assertIn("importer", faites)
        r = json.loads(faites["importer"]["resultat"])
        self.assertEqual(r["statuts"], ["QUALITE_VERIFIEE"])
        self.assertIn("1080p", r["qualite"][0])
        reg = json.loads((self.d / "donnees" / "data" / "medias.json").read_text())
        fiche = next(iter(reg["medias"].values()))
        self.assertEqual(fiche["emplacements"], ["release:banque-genezio/genezio_clip-test.mp4"])
        self.assertTrue((self.releases / "banque-genezio" / "genezio_clip-test.mp4").exists(), "stockage privé")
        self.assertTrue((self.d / "importes" / "genezio" / "clip-test.mp4").exists(), "fichier rangé après import")
        self.assertIn(("indexer", "banque-genezio"), self.journal)
        # montage puis salle
        self.base.ajouter("monter", "monter:test", {"mode": "son", "source": "genezio_oh-mama.wav", "artiste": "genezio"})
        tour(self.ctx)
        faites = {t["type"]: t for t in self.base.liste("faite")}
        self.assertIn("monter", faites)
        self.assertIn("M9999", json.loads(faites["salle"]["resultat"])["message"])
        # même fichier redéposé : pas de doublon au registre
        shutil.copy(self.d / "importes" / "genezio" / "clip-test.mp4", self.d / "a-importer" / "genezio" / "copie.mp4")
        tour(self.ctx, force_synchro=True)
        reg = json.loads((self.d / "donnees" / "data" / "medias.json").read_text())
        types = sorted(m["type"] for m in reg["medias"].values())
        self.assertEqual(types, ["audio", "autre"], "1 clip (sans doublon) + son extrait automatiquement")

    def test_simulation_ne_touche_a_rien(self):
        self.cfg["mode"] = "simulation"
        ctx = taches.Contexte(self.cfg, self.base)
        video(self.d / "a-importer" / "genezio" / "clip.mp4")
        tour(ctx, force_synchro=True)
        self.assertTrue((self.d / "a-importer" / "genezio" / "clip.mp4").exists())
        self.assertFalse((self.d / "donnees" / "data" / "medias.json").exists())

    def test_fichier_abime_et_reprise(self):
        p = self.d / "a-importer" / "genezio" / "abime.mp4"
        p.parent.mkdir(parents=True)
        p.write_bytes(b"pas une video")
        tour(self.ctx, force_synchro=True)
        t = next(t for t in self.base.liste() if t["type"] == "importer")
        self.assertEqual(t["statut"], "attente")
        self.assertTrue(t["erreur"])
        # tâche interrompue (coupure) → reprise au démarrage
        self.base.ajouter("indexer", "indexer:x", {"banque": "banque-x"})
        t2 = self.base.prochaine()
        self.assertEqual(self.base.reprendre_interrompues(), 1)
        self.assertEqual(next(x for x in self.base.liste() if x["id"] == t2["id"])["statut"], "attente")
        for _ in range(3):
            self.base.echouer(t["id"], "x", 3)
        self.assertEqual(next(x for x in self.base.liste() if x["id"] == t["id"])["statut"], "abandon")

    def test_pause(self):
        self.base.ajouter("indexer", "indexer:y", {"banque": "banque-y"})
        self.base.ecrire_etat("pause", "1")
        self.assertEqual(tour(self.ctx), 0)
        self.base.ecrire_etat("pause", "0")
        self.assertGreaterEqual(tour(self.ctx), 1)

    def test_navigateur_politique(self):
        self.assertFalse(navigateur.politique("https://en.loader.to/4/")[0])
        self.assertIn("conditions de YouTube", navigateur.politique("https://loader.to/x")[1])
        self.assertFalse(navigateur.politique("https://youtu.be/abc")[0])
        self.assertTrue(navigateur.politique("https://www.swisstransfer.com/d/x")[0])
        self.assertTrue(navigateur.politique("https://f.io/x")[0])
        self.assertFalse(navigateur.politique("https://exemple.com/x")[0])
        with self.assertRaises(RuntimeError):
            navigateur.telecharger("https://en.loader.to/4/", self.d)

    def test_interface(self):
        from agent.interface import serveur
        srv = serveur(self.base, {"port_interface": 0, "mode": "simulation"})
        port = srv.server_port
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            page = urllib.request.urlopen(f"http://127.0.0.1:{port}/").read().decode()
            self.assertIn("Agent Clipping Musique", page)
            req = urllib.request.Request(f"http://127.0.0.1:{port}/pause", method="POST", data=b"",
                                         headers={"Origin": f"http://127.0.0.1:{port}"})
            urllib.request.urlopen(req)
            self.assertTrue(self.base.en_pause)
            mauvais = urllib.request.Request(f"http://127.0.0.1:{port}/reprise", method="POST", data=b"",
                                             headers={"Origin": "http://site-malveillant.example"})
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(mauvais)
            self.assertTrue(self.base.en_pause)
        finally:
            srv.shutdown()
            srv.server_close()


class FauxGitHub:
    """Imite les 3 appels gh de l'agent : dernier commit, archive du dépôt, envoi d'un fichier (avec sha)."""

    def __init__(self, fichiers: dict):
        self.fichiers, self.version, self.envois = dict(fichiers), 1, []

    def gh(self, *args, entree=None):
        import base64
        import subprocess as sp
        if args[:2] == ("api", "-X"):
            chemin = args[3].split("/contents/")[1]
            corps = json.loads(entree)
            if "sha" not in corps:                                  # création : refusée si le fichier existe
                if chemin in self.fichiers:
                    raise sp.CalledProcessError(1, "gh", stderr="HTTP 422: sha wasn't supplied")
            elif chemin not in self.fichiers or corps["sha"] != taches.blob_sha(self.fichiers[chemin]):
                raise sp.CalledProcessError(1, "gh", stderr="HTTP 409: sha does not match")
            self.fichiers[chemin] = base64.b64decode(corps["content"])
            self.version += 1
            self.envois.append(chemin)
            return taches.blob_sha(self.fichiers[chemin]) + "\n"
        return f"v{self.version}\n"                               # commits/main --jq .sha

    def gh_octets(self, *args):
        import io
        import tarfile as tf
        tampon = io.BytesIO()
        with tf.open(fileobj=tampon, mode="w:gz") as t:
            for chemin, contenu in self.fichiers.items():
                info = tf.TarInfo(f"depot-v{self.version}/{chemin}")
                info.size = len(contenu)
                t.addfile(info, io.BytesIO(contenu))
        return tampon.getvalue()


class SynchroSansGit(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.cfg = {"mode": "reel", "depot_code": str(self.d / "code"), "depot_donnees": str(self.d / "donnees"),
                    "dossier_import": str(self.d / "a-importer"), "intervalle_synchro_min": 30,
                    "github_code": "x/code", "github_donnees": "x/donnees"}
        self.base = agent_base.Base(self.d / "agent.db")
        self.ctx = taches.Contexte(self.cfg, self.base)
        self.gh = FauxGitHub({"data/medias.json": b'{"medias": {}}', "data/acquisitions.json": b"{}",
                              "data/campagnes.json": b'{"campagnes": {}}'})
        self.ctx.gh, self.ctx.gh_octets = self.gh.gh, self.gh.gh_octets

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_maj_envoi_et_conflit(self):
        donnees = self.d / "donnees"
        self.assertTrue(self.ctx.mettre_a_jour(donnees, "x/donnees"))
        self.assertFalse(self.ctx.mettre_a_jour(donnees, "x/donnees"), "rien de neuf : pas de téléchargement")
        self.ctx.sauver_donnees("rien")
        self.assertEqual(self.gh.envois, [], "rien de changé ici : rien envoyé")
        (donnees / "data/medias.json").write_text('{"medias": {"MD1": {}}}')
        self.ctx.sauver_donnees("import")
        self.assertEqual(self.gh.envois, ["data/medias.json"])
        self.assertIn(b"MD1", self.gh.fichiers["data/medias.json"])
        # le cloud change le fichier, puis l'agent aussi : GitHub refuse, rien n'est écrasé
        self.gh.fichiers["data/medias.json"] = b'{"medias": {"MD1": {}, "CLOUD": {}}}'
        self.gh.version += 1
        (donnees / "data/medias.json").write_text('{"medias": {"MD1": {}, "MAC": {}}}')
        with self.assertRaises(RuntimeError) as e:
            self.ctx.sauver_donnees("import 2")
        self.assertIn("conflit", str(e.exception))
        self.assertIn(b"CLOUD", self.gh.fichiers["data/medias.json"])
        # la synchro garde la version locale non envoyée (pas perdue)
        self.assertTrue(self.ctx.mettre_a_jour(donnees, "x/donnees"))
        self.assertIn("MAC", (donnees / "data/medias.json").read_text())

    def test_ordres_du_centre_crees_puis_mis_a_jour(self):
        from agent import centre
        donnees = self.d / "donnees"
        self.ctx.mettre_a_jour(donnees, "x/donnees")
        centre.ajouter_commande(donnees, "pause_compte", "@compte1")
        self.ctx.sauver_donnees("ordre")
        self.assertEqual(self.gh.envois, ["data/commandes.json"], "fichier absent de GitHub : créé")
        centre.ajouter_commande(donnees, "refuser", "M0090", "paroles fausses")
        self.assertTrue(self.ctx.mettre_a_jour(donnees, "x/donnees"))      # ordre pas encore envoyé : gardé
        self.ctx.sauver_donnees("ordre 2")
        self.assertEqual(self.gh.envois[-1], "data/commandes.json")
        cmds = json.loads(self.gh.fichiers["data/commandes.json"])["commandes"]
        self.assertEqual([c["action"] for c in cmds], ["pause_compte", "refuser"])
        with self.assertRaises(ValueError):
            centre.ajouter_commande(donnees, "publier", "M1")

    def test_copie_ancienne_jamais_envoyee(self):
        donnees = self.d / "donnees"
        (donnees / "data").mkdir(parents=True)
        (donnees / "data/medias.json").write_text('{"medias": {"ANCIEN": {}}}')
        self.ctx.sauver_donnees("x")              # aucune version de référence : rien n'est envoyé
        self.assertEqual(self.gh.envois, [])
        self.ctx.mettre_a_jour(donnees, "x/donnees")
        self.assertNotIn("ANCIEN", (donnees / "data/medias.json").read_text(), "remplacée par celle de GitHub")

    def test_copie_git_jamais_remplacee(self):
        (self.d / "code" / ".git").mkdir(parents=True)
        with self.assertRaises(RuntimeError):
            self.ctx.mettre_a_jour(self.d / "code", "x/code")
        self.assertTrue((self.d / "code" / ".git").exists())


if __name__ == "__main__":
    unittest.main()


class FichiersDuMac(Agent):
    """Morceau sans son, mais clip déjà sur le Mac : copié (original intact), son extrait et rangé dans « sons »."""

    def test_clip_local_devient_son(self):
        from musique import agence
        (self.d / "donnees" / "config").mkdir(parents=True)
        (self.d / "donnees" / "config" / "reglages.json").write_text(json.dumps(
            {"artistes": [{"cle": "artistea", "nom": "ArtisteA", "accord": True}]}))
        (self.d / "donnees" / "data" / "campagnes.json").write_text(json.dumps({"campagnes": {"c1": {
            "titre": "ARTISTEA - COLOMBE", "statut": "REJOINTE", "date_fin": "2099-01-01",
            "budget_restant": 300}}}))   # 29/12 : budget inconnu → attente de confirmation
        clip = self.d / "Telechargements" / "ArtisteA - Colombe (Clip Officiel).mp4"
        clip.parent.mkdir(parents=True)
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=5:d=80",
                        "-f", "lavfi", "-i", "sine=r=44100:d=80", "-c:v", "libx264", "-preset", "ultrafast",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(clip)], check=True)
        avant = agence.releases_assets
        agence.releases_assets = lambda: {"sons": []}
        try:
            besoins = taches.besoins_locaux(self.ctx, dossiers=[self.d / "Telechargements"])
        finally:
            agence.releases_assets = avant
        self.assertEqual([(b["artiste"], b["titre"]) for b in besoins], [("artistea", "COLOMBE")])
        interview = {"campagnes": {"c2": {"titre": "Planète Rap ArtisteA", "statut": "REJOINTE",
                                          "date_fin": "2099-01-01", "brief": "émission radio"}}}
        (self.d / "donnees" / "data" / "campagnes.json").write_text(json.dumps(interview))
        agence.releases_assets = lambda: {"sons": []}
        try:
            self.assertEqual(taches.besoins_locaux(self.ctx, dossiers=[self.d / "Telechargements"]), [])
        finally:
            agence.releases_assets = avant
        r = taches.local(self.ctx, besoins[0])
        self.assertTrue(clip.exists())                                    # l'original n'a pas bougé
        self.assertIn("QUALITE_VERIFIEE", r["statuts"])
        self.assertTrue((self.releases / "sons").exists())                # son tiré du clip et rangé
