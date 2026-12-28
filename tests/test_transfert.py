import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from musique import bibliotheque, transfert as t
from outils import consolider_branches as cb


def git(d, *a):
    return subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True,
                          capture_output=True, text=True).stdout


def fiche(nom, contenu, ident="MD00002", cid="c"):
    return {"id": ident, "type": "bibliotheque_2424", "campagnes": [cid], "sha256": hashlib.sha256(contenu).hexdigest(),
            "urls": [f"bibliotheque-2424://{cid}/Ambiance/{nom}"], "emplacements": [], "statut": "QUALITE_VERIFIEE",
            "classe_bibliotheque": "a_habiller", "a_deposer": {"release": "entrees", "nom": f"x_{nom}"}}


class Release:
    """Fausse Release : garde ce qui est envoyé."""
    def __init__(self, casse=False):
        self.a, self.envois, self.casse = {}, 0, casse

    def lister(self, _rel):
        return dict(self.a)

    def envoyer(self, f, _rel):
        self.envois += 1
        if not self.casse:
            d = Path(f).read_bytes()
            self.a[Path(f).name] = {"state": "uploaded", "size": len(d), "digest": "sha256:" + hashlib.sha256(d).hexdigest()}


class Transfert(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        r = Path(tmp.name)
        self.distant, self.dep, self.autre = r / "distant.git", r / "dep", r / "autre"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.distant)], check=True)
        git(r, "clone", "-q", str(self.distant), str(self.autre))
        git(self.autre, "checkout", "-q", "-b", "main")
        self.ecrire(self.autre, {"MD00001": {"id": "MD00001", "type": "audio", "sha256": "z", "emplacements": ["release:sons/z.mp3"]}})
        for f in ("journal_2424", "assets_artifact", "decisions", "campagnes", "agence"):
            (self.autre / f"data/{f}.json").write_text({"journal_2424": '{"entrees":[]}', "campagnes": '{"campagnes":{}}'}.get(f, "{}"))
        self.commit(self.autre, "main")
        git(r, "clone", "-q", str(self.distant), str(self.dep))
        for k, v in (("user.name", "t"), ("user.email", "t@t")):
            git(self.dep, "config", k, v)

    def ecrire(self, d, reg, tel=()):
        (d / "data").mkdir(exist_ok=True)
        (d / "data/medias.json").write_text(json.dumps({"version": 1, "medias": reg}))
        (d / "data/bibliotheque_2424.json").write_text(json.dumps({"campagnes": {"c": {"telecharges": list(tel)}}}))

    def commit(self, d, branche):
        git(d, "add", "-A")
        git(d, "commit", "-q", "-m", "x")
        git(d, "push", "-q", "origin", f"HEAD:{branche}")
        return git(d, "rev-parse", "HEAD").strip()

    def branche(self, nom, fichiers, ident="MD00002"):
        git(self.autre, "checkout", "-q", "-B", nom, "origin/main")
        reg = json.loads((self.autre / "data/medias.json").read_text())["medias"]
        (self.autre / "a-deposer/entrees").mkdir(parents=True, exist_ok=True)
        for i, (n, c) in enumerate(fichiers.items()):
            f = fiche(n, c, f"MD{int(ident[2:]) + i:05d}")
            reg[f["id"]] = f
            (self.autre / "a-deposer/entrees" / f"x_{n}").write_bytes(c)
        self.ecrire(self.autre, reg, [f"Ambiance/{n}" for n in fichiers])
        return self.commit(self.autre, nom)

    def main(self, f):
        git(self.dep, "fetch", "-q", "origin")
        return json.loads(git(self.dep, "show", f"origin/main:data/{f}.json"))

    def test_deux_branches_meme_identifiant_et_doublon(self):
        self.branche("claude/a", {"a.mp4": b"aaa", "b.mp4": b"bbb"})
        self.branche("claude/b", {"b.mp4": b"bbb", "c.mp4": b"ccc"})        # mêmes MD00002/3, « b » en double
        rel = Release()
        r = t.ranger(self.dep, lister=rel.lister, envoi=rel.envoyer)
        self.assertEqual((r["nouveau"], r["bloques"], rel.envois), (3, 0, 3))
        m = self.main("medias")["medias"]
        self.assertEqual(m["MD00001"]["type"], "audio")                       # l'existant est intact
        self.assertEqual(len(m), 4)
        self.assertEqual({e for x in m.values() for e in x["emplacements"]},
                         {"release:sons/z.mp3", "release:entrees/x_a.mp4", "release:entrees/x_b.mp4", "release:entrees/x_c.mp4"})
        self.assertFalse(any("a_deposer" in x for x in m.values()))
        self.assertEqual(set(self.main("bibliotheque_2424")["campagnes"]["c"]["telecharges"]),
                         {"Ambiance/a.mp4", "Ambiance/b.mp4", "Ambiance/c.mp4"})
        avant = git(self.dep, "rev-parse", "origin/main")                     # 2e passage : rien
        self.assertEqual(t.ranger(self.dep, lister=rel.lister, envoi=rel.envoyer)["nouveau"], 0)
        self.assertEqual((rel.envois, git(self.dep, "rev-parse", "origin/main")), (3, avant))

    def test_commit_retire_de_la_branche_repris(self):
        c = self.branche("claude/a", {"a.mp4": b"aaa"})
        git(self.autre, "revert", "--no-edit", c)
        git(self.autre, "push", "-q", "origin", "HEAD:claude/a")
        rel = Release()
        self.assertEqual(t.ranger(self.dep, lister=rel.lister, envoi=rel.envoyer)["nouveau"], 0)
        self.assertEqual(t.ranger(self.dep, [c], lister=rel.lister, envoi=rel.envoyer)["nouveau"], 1)
        with self.assertRaises(ValueError):
            t.ranger(self.dep, ["--upload-pack=x"], lister=rel.lister, envoi=rel.envoyer)

    def test_main_modifie_pendant_le_transfert(self):
        self.branche("claude/a", {"a.mp4": b"aaa"})
        rel = Release()

        def envoi(f, r):                                                       # un autre workflow écrit pendant l'envoi
            rel.envoyer(f, r)
            git(self.autre, "checkout", "-q", "-B", "main", "origin/main")
            reg = json.loads((self.autre / "data/medias.json").read_text())["medias"]
            reg["MD00002"] = {"id": "MD00002", "type": "audio", "sha256": "y", "emplacements": ["release:sons/y.mp3"]}
            self.ecrire(self.autre, reg)
            self.commit(self.autre, "main")
        with mock.patch.object(t.time, "sleep"):
            self.assertEqual(t.ranger(self.dep, lister=rel.lister, envoi=envoi)["nouveau"], 1)
        m = self.main("medias")["medias"]
        self.assertEqual((m["MD00002"]["sha256"], m["MD00003"]["emplacements"]), ("y", ["release:entrees/x_a.mp4"]))

    def test_non_verifie_jamais_inscrit_et_signale_une_fois(self):
        self.branche("claude/a", {"a.mp4": b"aaa"})
        casse, bon = Release(casse=True), Release()
        r1 = t.ranger(self.dep, lister=casse.lister, envoi=casse.envoyer)
        r2 = t.ranger(self.dep, lister=casse.lister, envoi=casse.envoyer)
        self.assertEqual((r1["codes"], r1["a_signaler"], r2["bloques"], r2["a_signaler"]), (["VERIFICATION_ECHOUEE"], 1, 1, 0))
        self.assertEqual(len(self.main("medias")["medias"]), 1)
        self.assertEqual(t.ranger(self.dep, lister=bon.lister, envoi=bon.envoyer)["nouveau"], 1)   # cause résolue
        self.assertTrue(all(x["resolu_le"] for x in self.main("blocages")["blocages"].values()))

    def test_meme_nom_autre_contenu_jamais_ecrase(self):
        self.branche("claude/a", {"a.mp4": b"aaa"})
        rel = Release()
        rel.a["x_a.mp4"] = {"state": "uploaded", "size": 9, "digest": "sha256:autre"}
        t.ranger(self.dep, lister=rel.lister, envoi=rel.envoyer)
        self.assertEqual(rel.a["x_a.mp4"]["digest"], "sha256:autre")
        self.assertEqual(len(rel.a), 2)

    def test_empreinte_fausse_refusee(self):
        self.branche("claude/a", {"a.mp4": b"aaa"})
        (self.autre / "a-deposer/entrees/x_a.mp4").write_bytes(b"abime")
        self.commit(self.autre, "claude/a")
        rel = Release()
        r = t.ranger(self.dep, lister=rel.lister, envoi=rel.envoyer)
        self.assertEqual((r["codes"], rel.envois), (["EMPREINTE_DIFFERENTE"], 0))

    def test_consolidation_accepte_la_bibliotheque_pas_le_reste(self):
        self.branche("claude/a", {"a.mp4": b"aaa"})
        r = cb.consolider(self.dep, ecrire=True)
        self.assertEqual(r["autres_fichiers"], [])
        etat = json.loads((self.dep / "data/bibliotheque_2424.json").read_text())
        self.assertEqual(etat["campagnes"]["c"]["telecharges"], [])            # pas rangé = pas noté téléchargé
        reg = json.loads((self.autre / "data/medias.json").read_text())["medias"]
        reg["MD00001"]["type"] = "autre"
        self.ecrire(self.autre, reg)
        (self.autre / "a-deposer/entrees/lien.txt").write_text("x")
        self.commit(self.autre, "claude/a")
        self.assertEqual(len(cb.consolider(self.dep)["autres_fichiers"]), 2)

    def test_pas_de_nouveau_telechargement_tant_que_pas_range(self):
        self.branche("claude/a", {"a.mp4": b"aaa"})
        git(self.dep, "fetch", "-q", "origin")
        d = self.dep / "data"
        (d / "campagnes.json").write_text(json.dumps({"campagnes": {"c": {"statut": "REJOINTE", "budget_restant": 700}}}))
        (d / "agence.json").write_text(json.dumps({"evaluations": {"c": {"decision": "PRODUIRE"}}}))
        from musique import medias
        charger = medias.charger
        with mock.patch.object(bibliotheque, "DATA", d), mock.patch.object(medias, "sauver"), \
                mock.patch.object(medias, "charger", lambda: charger(d / "medias.json")):
            b = bibliotheque.passage(connecteur=lambda _c: self.fail("aucune connexion attendue"))
        self.assertIn("rangement en attente", b["c"])


if __name__ == "__main__":
    unittest.main()
