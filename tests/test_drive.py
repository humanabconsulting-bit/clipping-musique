import unittest

from musique import drive


class FauxDrive(drive.Drive):
    def __init__(self):
        self.f = {"R": {"name": "Clipping Musique", "mimeType": drive.DOSSIER, "parents": []}}
        self.n = 0

    def enfants(self, parent):
        return [{"id": k, **v} for k, v in self.f.items() if parent in v["parents"]]

    def creer_dossier(self, nom, parent):
        self.n += 1
        k = f"D{self.n}"
        self.f[k] = {"name": nom, "mimeType": drive.DOSSIER, "parents": [parent]}
        return k

    def deplacer(self, fid, ancien, nouveau):
        self.f[fid]["parents"] = [nouveau]


CAMP = {"a": {"titre": "LECRIME FT NIAKS - DAY-DATE", "statut": "REJOINTE"},
        "b": {"titre": "LA2S - LETO", "statut": "TERMINEE"}}


ART = [{"cle": "lecrime", "nom": "Lecrime", "accord": True}, {"cle": "mousk", "nom": "Mous-K", "accord": True},
       {"cle": "demo", "nom": "Démo", "accord": False}]


class BanqueArtiste(unittest.TestCase):
    def test_dossiers_artistes_et_invite(self):
        api, etat = FauxDrive(), {}
        drive.preparer(api, "R", {}, {}, etat, ART)
        self.assertEqual(sorted(etat["artistes"]), ["lecrime", "mousk"])
        # le propriétaire crée lui-même « Niaks » (invité du featuring) : repris au passage suivant
        api.creer_dossier("Niaks", etat["base"]["Artistes"])
        drive.preparer(api, "R", {}, {}, etat, ART)
        self.assertEqual(sorted(etat["artistes"]), ["lecrime", "mousk", "niaks"])
        self.assertEqual(drive.cle_artiste("Mous-K", ART), "mousk")

    def test_invites_du_featuring(self):
        from musique import visuels
        self.assertEqual(visuels.noms_invites("LECRIME FT NIAKS - DAY-DATE"), ["niaks"])
        self.assertEqual(visuels.noms_invites("DAY-DATE"), [])
        visuels.bq.lire_index, ancien = (lambda: {"banque-lecrime": {}, "banque-niaks": {}}), visuels.bq.lire_index
        try:
            camp = {"a": {"titre": "LECRIME FT NIAKS - DAY-DATE"}, "b": {"titre": "LECRIME FT ZZZ - AUTRE"}}
            self.assertEqual(visuels.invites_du_son("lecrime", "DAY-DATE", camp), ["niaks"])
        finally:
            visuels.bq.lire_index = ancien


class Depot(unittest.TestCase):
    def test_dossiers_et_archive(self):
        api, etat = FauxDrive(), {}
        r = drive.preparer(api, "R", CAMP, {"a": {"decision": "PRODUIRE"}}, etat)
        self.assertEqual(r["crees"], 1)
        d = etat["campagnes"]["a"]
        self.assertEqual(d["chemin"], "Clipping Musique/Campagnes/Lecrime/DAY-DATE")
        self.assertEqual(sorted(api.f[x]["name"] for x in d["sous"].values()), ["Audio", "Clips", "Rushs"])
        # deuxième passage : rien de recréé
        self.assertEqual(drive.preparer(api, "R", CAMP, {"a": {"decision": "PRODUIRE"}}, etat)["crees"], 0)
        # la campagne se termine : dossier déplacé dans Archives (jamais effacé)
        camp = {"a": {**CAMP["a"], "statut": "TERMINEE"}}
        self.assertEqual(drive.preparer(api, "R", camp, {}, etat)["archives"], 1)
        self.assertEqual(api.f[d["id"]]["parents"], [etat["base"]["Archives"]])

    def test_nouveaux_fichiers_une_fois(self):
        api, etat = FauxDrive(), {}
        drive.preparer(api, "R", CAMP, {"a": {"decision": "PRODUIRE"}}, etat)
        audio = etat["campagnes"]["a"]["sous"]["Audio"]
        api.f["F1"] = {"name": "day date.mp3", "mimeType": "audio/mpeg", "parents": [audio], "md5Checksum": "x"}
        api.f["F2"] = {"name": "Notes", "mimeType": "application/vnd.google-apps.document", "parents": [audio]}
        n = drive.nouveaux(api, etat)
        self.assertEqual([(f["id"], f["sous"], f["campagne"]) for f in n], [("F1", "Audio", "a")])
        etat["importes"]["F1"] = "x"
        self.assertEqual(drive.nouveaux(api, etat), [])

    def test_nom_vide_garde_extension(self):
        self.assertEqual(drive.nom_fichier({"id": "1kUERUo_HAMAK3", "name": " .mp3"}), "depot-1kUERUo_HA.mp3")
        self.assertEqual(drive.nom_fichier({"id": "x", "name": "Ratata.WAV"}), "Ratata.WAV")

    def test_titre_du_fichier(self):
        c = {"titre": "GENEZIO - LDDB REEDITION", "brief": "album"}
        self.assertEqual(drive.titre_depot("02 - Ratata (master).wav", c, ["VISIONNAIRE", "RATATA"]), "RATATA")
        self.assertEqual(drive.titre_depot("son.mp3", {"titre": "LECRIME - RED FLAG"}, []), "RED FLAG")


if __name__ == "__main__":
    unittest.main()
