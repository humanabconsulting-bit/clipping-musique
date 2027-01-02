"""Version « avec » sous-titres : passage progressif branché sur le passage planifié, coupé par défaut.
Faux connecteur, inventaire fictif : aucune connexion, aucun téléchargement réel."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from musique import bibliotheque_avec as ba, exploration_bibliotheque as ex

CID = "campagnefictive01"
T0 = "2031-03-10T12:00:00+00:00"


def K(nom):
    return ex.cle_video("Ambiance", ex.nom_de_base(nom))


def cfg(inventaire=None, telechargement=None, exploration=None):
    r = {}
    if inventaire is not None:
        r["inventaire_avec"] = inventaire
    if telechargement is not None:
        r["telechargement_avec"] = telechargement
    c = {"comptes": {"bibliotheque_native": r}}
    if exploration is not None:
        c["exploration_bibliotheque"] = {"actif": exploration, "telechargements_par_passage": 2, "analyses_par_passage": 4}
    return c


def camps(directe=None):
    c = {"statut": "REJOINTE", "budget_restant": 500}
    if directe is not None:
        c["bibliotheque"] = {"publication_directe": directe}
    return {CID: c, "autre": {"statut": "DECOUVERTE", "budget_restant": 900}}


def inventaire(n=4, onglet="Ambiance"):
    out = []
    for i in range(1, n + 1):
        for v in ("avec", "sans"):
            out.append({"onglet": onglet, "nom": f"v{i:03d}.mp4", "version": v, "legende": "Titre fictif #essai", "position": i - 1,
                        "apercu_sha256": f"{i:02d}" * 32 if i % 2 == 0 else f"{i:02d}{v[0]}".ljust(64, "0")})
    return out


class Connecteur:
    def __init__(self, refuse=False):
        self.appels, self.refuse = [], refuse

    def __call__(self, cmd):
        self.appels.append(cmd[2:])
        if "--inventaire-avec" in cmd:
            return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({"bibliotheque": True, "inventaire": inventaire()}))
        if self.refuse:
            return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({"bibliotheque": True, "erreur": "refus"}))
        nom = cmd[cmd.index("--telecharger-avec") + 1]
        return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(
            {"bibliotheque": True, "telecharge_avec": {"nom": nom, "octets": 20_000_000, "fichier": "/x/" + nom}}))


def donnees(d):
    data = Path(d) / "data"
    data.mkdir()
    (data / "bibliotheque_2424.json").write_text(json.dumps({"campagnes": {CID: {"onglets": [{"nom": "Ambiance", "total": 90}]}}}))
    return data


class Reglages(unittest.TestCase):
    def test_coupe_par_defaut(self):
        for c in ({}, {"comptes": {}}, cfg(), cfg(inventaire="oui"), cfg(inventaire=1), cfg(telechargement=True)):
            self.assertEqual(ba.reglage(c), {"inventaire": False, "telechargement": False})
        self.assertEqual(ba.reglage(cfg(True)), {"inventaire": True, "telechargement": False})
        self.assertEqual(ba.reglage(cfg(True, True)), {"inventaire": True, "telechargement": True})

    def test_coupe_aucun_appel(self):
        with tempfile.TemporaryDirectory() as d:
            k = Connecteur()
            self.assertEqual(ba.passage(cfg(), camps(True), donnees(d), k, T0, Path(d) / "v"), {})
            self.assertEqual(k.appels, [])
            self.assertFalse((Path(d) / "data" / ba.MEMOIRE).exists())

    def test_campagnes_a_lire(self):
        etat = {"campagnes": {CID: {"onglets": [{"nom": "A", "total": 3}]}, "autre": {"onglets": [{"nom": "A", "total": 3}]}}}
        self.assertEqual(ba.a_lire(camps(), etat), [CID])                       # rejointe + bibliothèque déjà vue
        self.assertEqual(ba.a_lire(camps(), {"campagnes": {CID: {"absente_le": T0}}}), [])
        self.assertEqual(ba.a_lire({CID: {"statut": "REJOINTE", "budget_restant": 50}}, etat), [])


class Passage(unittest.TestCase):
    def test_inventaire_seul_ne_telecharge_rien(self):
        with tempfile.TemporaryDirectory() as d:
            data, k = donnees(d), Connecteur()
            b = ba.passage(cfg(True, exploration=True), camps(True), data, k, T0, Path(d) / "v")
            self.assertEqual(len(k.appels), 1)
            self.assertEqual(k.appels[0][:3], [CID, "--inventaire-avec", "4"])
            self.assertEqual(b[CID]["telechargees"], [])
            m = json.loads((data / ba.MEMOIRE).read_text())["campagnes"][CID]
            self.assertEqual(len(m["videos"]), 4)
            self.assertTrue(all(v["etat"] == "analysee" and set(v["versions"]) == {"avec", "sans"} for v in m["videos"].values()))
            self.assertEqual(m["videos"][K("v002.mp4")]["memes_images"]["verdict"], "identiques")
            self.assertEqual(m["videos"][K("v001.mp4")]["memes_images"]["verdict"], "non_verifie")   # jamais supposé
            self.assertEqual(m["passages"], 1)

    def test_telechargement_seulement_si_tout_est_ouvert_et_autorise(self):
        for reglages, directe, attendu in (
                (cfg(True, True, exploration=True), True, 2),
                (cfg(True, True, exploration=True), None, 0),         # publication directe inconnue : jamais supposée
                (cfg(True, True, exploration=True), False, 0),
                (cfg(True, True, exploration=False), True, 0),        # exploration coupée
                (cfg(True, True), True, 0),
                (cfg(True, False, exploration=True), True, 0)):
            with tempfile.TemporaryDirectory() as d:
                data, k = donnees(d), Connecteur()
                b = ba.passage(reglages, camps(directe), data, k, T0, Path(d) / "v")
                pris = [a for a in k.appels if "--telecharger-avec" in a]
                self.assertEqual(len(pris), attendu, (directe, reglages))
                self.assertEqual(len(b[CID]["telechargees"]), attendu)
                self.assertTrue(all("--telecharger" not in a for a in k.appels))      # jamais le téléchargement par lot
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(ba.passage(cfg(True, True, exploration=True), camps(True), donnees(d), Connecteur(), T0, None)[CID]["telechargees"], [])

    def test_memoire_plafond_et_etalement(self):
        with tempfile.TemporaryDirectory() as d:
            data, k = donnees(d), Connecteur()
            c = cfg(True, True, exploration=True)
            c["exploration_bibliotheque"]["octets_max_par_campagne"] = 50_000_000
            b1 = ba.passage(c, camps(True), data, k, T0, Path(d) / "v")
            self.assertEqual(len(b1[CID]["telechargees"]), 1)                    # 45 Mo supposés : une seule tient
            m = json.loads((data / ba.MEMOIRE).read_text())["campagnes"][CID]
            self.assertEqual(m["octets"], 20_000_000)
            prise = b1[CID]["telechargees"][0]["cle"]
            self.assertEqual(m["videos"][prise]["etat"], "telechargee")
            n = len(k.appels)
            b2 = ba.passage(c, camps(True), data, k, "2031-03-10T15:00:00+00:00", Path(d) / "v")     # 3 h après : trop tôt
            self.assertEqual((b2[CID], len(k.appels)), ({"motif": "passage trop récent"}, n))
            b3 = ba.passage(c, camps(True), data, k, "2031-03-11T12:00:00+00:00", Path(d) / "v")
            self.assertNotIn(prise, [t["cle"] for t in b3[CID]["telechargees"]])    # jamais deux fois la même
            self.assertLessEqual(ex.octets_pris(json.loads((data / ba.MEMOIRE).read_text()), CID), 50_000_000)   # plafond tenu

    def test_premier_refus_arrete(self):
        with tempfile.TemporaryDirectory() as d:
            data, k = donnees(d), Connecteur(refuse=True)
            b = ba.passage(cfg(True, True, exploration=True), camps(True), data, k, T0, Path(d) / "v")
            self.assertEqual(len([a for a in k.appels if "--telecharger-avec" in a]), 1)
            self.assertEqual(b[CID]["telechargees"], [])
            self.assertIn("erreur", b[CID])

    def test_doublon_jamais_propose(self):
        m = {}
        lus = inventaire(2) + [{"onglet": "Ambiance", "nom": "copie.mp4", "version": "sans", "apercu_sha256": "02" * 32},
                               {"onglet": "Ambiance", "nom": "copie.mp4", "version": "avec", "apercu_sha256": "02" * 32}]
        ba.integrer(m, CID, lus, T0)
        v = m["campagnes"][CID]["videos"]
        self.assertNotIn(K("copie.mp4"), v)
        self.assertEqual(v[K("v002.mp4")]["doublons"], [K("copie.mp4")])


if __name__ == "__main__":
    unittest.main()
