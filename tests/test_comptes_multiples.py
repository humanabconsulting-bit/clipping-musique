"""Chantier 6 (complément « comptes ») : fiche de compte déclarative et protections entre TOUS les comptes.
Comptes, artistes et morceaux entièrement fictifs. Essais à 2, 3, 5 et 10 comptes."""
import copy
import json
import re
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from musique import agence, chef, comptes, exploitation as ex, fiches_comptes as fc, registre

T = datetime(2031, 2, 1, 7, tzinfo=timezone.utc)          # 8 h à Paris
TAILLES = (2, 3, 5, 10)
RACINE = Path(__file__).resolve().parent.parent


def noms(n):
    return [f"@compte{i + 1}" for i in range(n)]


def cfg(n, partage=None, **plus):
    ch = [{"nom": nom, "actif": True, "service": "tiktok", "par_jour": 3, "heures": ["15:30", "18:30", "21:00"],
           "buffer_id": f"id{i + 1}", "buffer_cle": f"BUFFER_API_KEY_K{i + 1}"} for i, nom in enumerate(noms(n))]
    for a, b in partage or []:
        ch[b]["buffer_cle"] = ch[a]["buffer_cle"]
    return {"fuseau": "Europe/Paris", "artistes": [{"cle": "a", "nom": "Artiste", "accord": True}], "chaines": ch,
            "agence": {"chef_v2": True}, **plus}


def plans(src, t0=0.0, k=6):
    return [{"nom": src, "debut_source": t0 + 5 * i, "duree": 4.0, "origine": "artiste" if i % 2 else "generale"} for i in range(k)]


def clip(n, compte, debut=0.0, src=None, titre="Morceau", **k):
    code = f"M{n:04d}"
    return {"id": code, "code": code, "artiste": "a", "titre_son": titre, "compte_cible": compte, "duree": 35, "mode": "son",
            "source": f"a_{titre.lower()}.mp3", "debut": debut, "fin": debut + 35, "plans": plans(src or f"src{n}.mp4"),
            "video": {"type": "release", "tag": "clips", "nom": f"{code}.mp4"}, **k}


def camp(**k):
    return {"titre": "ARTISTE - MORCEAU", "artiste_ou_streamer": "Artiste", "statut": "REJOINTE", "statut_site": "en_cours",
            "budget_restant": 500, "budget_total": 1000, "pourcentage_utilise": 50, "date_fin": "2031-02-20",
            "brief": "Clipping libre", "plateformes": ["tiktok"], "remuneration": {"type": "vues", "montant": 1, "pour_vues": 1000}, **k}


def monde(c, clips):
    camps = {"c": camp()}
    dec = {x["id"]: {"statut": "approuve", "campagne": "c", "chaine_prevue": x["compte_cible"]} for x in clips}
    con = {ch["nom"]: {"ok": True, "etat": "ok", "le": T.isoformat()} for ch in c["chaines"]}
    t = ex.tableau(c, clips, dec, camps, {}, {"clips": [x["video"]["nom"] for x in clips] or ["x"]}, con, T)
    return camps, dec, t, registre.construire(clips, dec, None, t["videos"])


class FauxBuffer:
    """Chaque secret ouvre les canaux qu'on lui donne. Aucun appel réseau."""
    CLE = ""

    def __init__(self, ouvre, noms_canaux):
        self.ouvre, self.noms = ouvre, noms_canaux

    def organisations(self):
        return [{"id": "org" + self.CLE}]

    def canaux(self, org):
        return [{"id": i, "name": self.noms[i], "service": "tiktok"} for i in self.ouvre.get(self.CLE, [])]

    def etat_canal(self, i):
        return {"isDisconnected": False, "isLocked": False}


def faux_buffer(c):
    ouvre = {}
    for ch in c["chaines"]:
        ouvre.setdefault(ch["buffer_cle"], []).append(ch["buffer_id"])
    return FauxBuffer(ouvre, {ch["buffer_id"]: ch["nom"].lstrip("@") for ch in c["chaines"]})


class Fiches(unittest.TestCase):
    def test_reglage_ancien_donne_le_comportement_actuel(self):
        """Aucun champ nouveau : montage personnalisé, pas de stratégie secondaire, interrupteurs coupés."""
        c = cfg(2)
        for f in fc.lire(c):
            self.assertEqual(f["strategie"], {"principale": fc.MONTAGE, "secondaire": None})
            self.assertIsNone(f["couleur_preferee"])
            self.assertEqual((f["etat"], f["frequence"]["par_jour"], f["frequence"]["creneaux_semaine"]), ("actif", 3, 21))
            self.assertTrue(f["direction"]["par_defaut"])
        self.assertEqual(fc.reglage(c), {"cle_partagee": False})
        self.assertEqual(fc.reglage({"comptes": "oui"}), {"cle_partagee": False})
        self.assertEqual(fc.reglage({"comptes": {"cle_partagee": "true"}}), {"cle_partagee": False})
        self.assertEqual(fc.strategie(c, "@inconnu"), (fc.MONTAGE, None))

    def test_lecture_des_reglages_existants(self):
        c = cfg(3, identites={"@compte2": {"profil": "neon_rouge", "variante": "A6", "actif": True},
                              "@compte3": {"profil": "orange_kinetic", "actif": False}})
        c["chaines"][2].update(strategie={"principale": fc.NATIVE, "secondaire": fc.MONTAGE}, couleur_preferee="bleu",
                               reserve_jours=7, clipping={"2424": {"associe": True}})
        c["agence"]["comptes_en_pause"] = ["@compte1"]
        f1, f2, f3 = fc.lire(c)
        self.assertEqual(f1["etat"], "suspendu")
        self.assertEqual(f2["direction"], {"profil": "neon_rouge", "variante": "A6", "par_defaut": False})
        self.assertEqual(f3["direction"]["profil"], fc.PROFIL_DEFAUT)        # identité inactive : aucune écriture (montage refusé)
        self.assertEqual(fc.strategie(c, "@compte3"), (fc.NATIVE, fc.MONTAGE))
        self.assertEqual((f3["reserve"]["jours"], f3["couleur_preferee"]), (7, "bleu"))
        self.assertEqual(f3["connexions"]["clipping"], {"2424": {"associe": True}})

    def test_jamais_de_cle_ni_d_identifiant(self):
        c = cfg(10)
        for f in fc.lire(c):
            texte = json.dumps([f, fc.parcours(f, c)], ensure_ascii=False)
            self.assertTrue(fc.sans_secret(f))
            self.assertIsNone(re.search(r'"id\d+"', texte))                 # aucun identifiant de canal
            self.assertRegex(f["connexions"]["buffer"]["secret"], r"^BUFFER_API_KEY_")
        f = fc.lire(c)[0]
        f["connexions"]["buffer"]["secret"] = "1/abcDEF0123456789abcdef"     # une clé collée à la place du nom
        self.assertIn("jamais la clé", " ".join(fc.valider(f, c)))
        self.assertFalse(fc.sans_secret({"x": [{"buffer_id": "id1"}]}))

    def test_validation(self):
        c = cfg(2)
        f = fc.lire(c)[0]
        self.assertEqual(fc.valider(f, c), [])
        mauvais = copy.deepcopy(f)
        mauvais.update(strategie={"principale": "autre", "secondaire": "autre"},
                       frequence={"par_jour": 4, "heures": ["15:30", "25:00"]}, reserve={"jours": 99})
        self.assertEqual(len(fc.valider(mauvais, c)), 5)
        self.assertIn("@nom", " ".join(fc.valider({**f, "nom": "compte sans arobase"}, c)))
        meme = copy.deepcopy(f)
        meme["strategie"] = {"principale": fc.MONTAGE, "secondaire": fc.MONTAGE}
        self.assertTrue(fc.valider(meme, c))

    def test_dupliquer_sans_identifiants_ni_historique(self):
        c = cfg(2, identites={"@compte1": {"profil": "neon_rouge", "variante": "A6", "actif": True, "note": "historique privé"}})
        c["chaines"][0].update(url="https://exemple.invalid/@compte1", note="historique", themes=["nuit"],
                               strategie={"principale": fc.NATIVE, "secondaire": fc.MONTAGE}, couleur_preferee="bleu")
        source = fc.lire(c)[0]
        n = fc.dupliquer(source, "@nouveau")
        self.assertEqual((n["direction"], n["strategie"], n["frequence"], n["themes"], n["couleur_preferee"]),
                         (source["direction"], source["strategie"], source["frequence"], ["nuit"], "bleu"))
        self.assertEqual(n["connexions"], {"buffer": {"secret": "", "canal_configure": False}, "clipping": {}})
        self.assertEqual((n["identite"]["url"], n["etat"]), ("", "suspendu"))
        texte = json.dumps(n, ensure_ascii=False)
        for interdit in ("BUFFER_API_KEY", "id1", "historique", "exemple.invalid"):
            self.assertNotIn(interdit, texte)
        n["frequence"]["heures"].append("23:00")                            # copie indépendante
        self.assertEqual(len(source["frequence"]["heures"]), 3)

    def test_ajout_toujours_suspendu_et_comptes_existants_intacts(self):
        for n in TAILLES:
            c = cfg(n, identites={"@compte1": {"profil": "neon_rouge", "variante": "A6", "actif": True}})
            avant = json.dumps(c, sort_keys=True)
            f = fc.dupliquer(fc.lire(c)[0], "@nouveau")
            f["connexions"]["buffer"]["secret"] = "BUFFER_API_KEY_NOUVEAU"
            apres = fc.ajouter(c, f)
            self.assertEqual(json.dumps(c, sort_keys=True), avant)           # réglages d'origine non modifiés
            self.assertEqual(apres["chaines"][:n], c["chaines"])            # comptes existants à l'identique
            self.assertEqual(apres["identites"]["@compte1"], c["identites"]["@compte1"])
            nouveau = apres["chaines"][-1]
            self.assertEqual((nouveau["nom"], nouveau["actif"], "buffer_id" in nouveau), ("@nouveau", False, False))
            self.assertIs(apres["identites"]["@nouveau"]["actif"], False)    # identité notée, pas encore appliquée
            self.assertEqual(fc.trouver(apres, "@nouveau")["etat"], "suspendu")
            with self.assertRaises(ValueError):
                fc.ajouter(apres, f)                                        # déjà présent
            with self.assertRaises(ValueError):
                fc.activer(apres, "@nouveau")                               # pas de canal Buffer : pas d'activation
            apres["chaines"][-1]["buffer_id"] = "idN"
            actif = fc.activer(apres, "@nouveau")
            self.assertEqual([ch["actif"] for ch in actif["chaines"]], [True] * (n + 1))
            coupe = fc.suspendre(actif, "@compte1")
            self.assertEqual([ch["actif"] for ch in coupe["chaines"]], [False] + [True] * n)   # un seul compte bouge

    def test_parcours_d_ajout(self):
        c = cfg(2)
        f = fc.dupliquer(fc.lire(c)[0], "@nouveau")
        p = {e["cle"]: e for e in fc.parcours(f, c, secrets_workflows={"BUFFER_API_KEY_K1"})}
        self.assertEqual([k for k, e in p.items() if not e["fait"]],
                         ["photo", "buffer_canal", "buffer_secret", "buffer_verifie", "clipping", "direction", "reserve", "activation"])
        self.assertIs(p["activation"]["possible"], False)
        self.assertTrue(p["buffer_canal"]["lien"].startswith("https://"))
        c["chaines"].append({"nom": "@nouveau", "actif": False, "buffer_id": "idN", "buffer_cle": "BUFFER_API_KEY_K1",
                             "par_jour": 3, "heures": ["15:30", "18:30", "21:00"], "reserve_jours": 7,
                             "clipping": {"2424": {"associe": True}}})
        c["identites"] = {"@nouveau": {"profil": "neon_rouge", "actif": True}}
        p = {e["cle"]: e for e in fc.parcours(fc.trouver(c, "@nouveau"), c, {"ok": True}, {"BUFFER_API_KEY_K1"})}
        self.assertEqual([k for k, e in p.items() if not e["fait"]], ["photo", "activation"])
        self.assertIs(p["activation"]["possible"], True)                    # reste l'autorisation du propriétaire

    def test_secrets_lus_dans_les_workflows(self):
        textes = [f.read_text() for f in sorted((RACINE / ".github" / "workflows").glob("*.yml"))]
        connus = fc.secrets_des_workflows(textes)
        self.assertIn("BUFFER_API_KEY_MUSIQUE", connus)
        self.assertNotIn("BUFFER_API_KEY_INEXISTANT", connus)


class CleBuffer(unittest.TestCase):
    def test_sans_reglage_une_cle_commune_reste_refusee(self):
        """Comportement actuel conservé : deux comptes actifs sur le même secret sont tous deux refusés."""
        for n in TAILLES:
            c = cfg(n, partage=[(0, 1)])
            r = comptes.verifier(c, {}, T, faux_buffer(c))
            self.assertEqual([r[x]["ok"] for x in noms(n)], [False, False] + [True] * (n - 2))
            self.assertEqual(r["@compte1"]["etat"], "mauvais_compte")
        for coupe in ({"comptes": {}}, {"comptes": {"cle_partagee": False}}, {"comptes": {"cle_partagee": "oui"}}, {"comptes": 1}):
            c = cfg(2, partage=[(0, 1)], **coupe)
            self.assertEqual([v["ok"] for v in comptes.verifier(c, {}, T, faux_buffer(c)).values()], [False, False])

    def test_un_compte_buffer_deux_canaux_avec_le_reglage(self):
        for n in TAILLES:
            c = cfg(n, partage=[(0, n - 1)], comptes={"cle_partagee": True})
            r = comptes.verifier(c, {}, T, faux_buffer(c))
            self.assertTrue(all(r[x]["ok"] for x in noms(n)), r)
            self.assertNotIn("id1", str(r))

    def test_reglage_actif_mais_meme_canal_ou_mauvais_compte(self):
        c = cfg(3, partage=[(0, 1)], comptes={"cle_partagee": True})
        c["chaines"][1]["buffer_id"] = "id1"                                # deux comptes sur le MÊME canal : refusé
        r = comptes.verifier(c, {}, T, faux_buffer(c))
        self.assertEqual([r[x]["ok"] for x in noms(3)], [False, False, True])
        c = cfg(3, partage=[(0, 1)], comptes={"cle_partagee": True})
        f = faux_buffer(c)
        f.ouvre["BUFFER_API_KEY_K1"] = ["id1"]                              # le compte Buffer ne porte pas le 2e canal
        r = comptes.verifier(c, {}, T, f)
        self.assertEqual([r[x]["ok"] for x in noms(3)], [True, False, True])
        self.assertEqual(r["@compte2"]["etat"], "mauvais_compte")

    def test_fiche_refuse_le_secret_commun_sans_reglage(self):
        c = cfg(2, partage=[(0, 1)])
        self.assertIn("cle_partagee", " ".join(fc.valider(fc.lire(c)[0], c)))
        c["comptes"] = {"cle_partagee": True}
        self.assertEqual(fc.valider(fc.lire(c)[0], c), [])


class Protections(unittest.TestCase):
    """Les règles existantes du registre et du planning tiennent pour n'importe quel nombre de comptes."""

    def test_meme_extrait_jamais_le_meme_jour_sur_deux_comptes(self):
        for n in TAILLES:
            c = cfg(n)
            # chaque compte a une vidéo du MÊME morceau, MÊME passage (0–35 s), images différentes
            clips = [clip(i + 1, nom, debut=0.0) for i, nom in enumerate(noms(n))]
            camps, dec, t, reg = monde(c, clips)
            p = chef.planning(c, t, clips, dec, camps, reg, T, horizon=24 * (n + 1))
            jours = {}
            for x in p["lignes"]:
                jours.setdefault(x["quand"].date(), []).append(x["code"])
            self.assertEqual(sorted(x["code"] for x in p["lignes"]), sorted(x["code"] for x in clips), n)
            self.assertTrue(all(len(v) == 1 for v in jours.values()), (n, jours))    # un seul compte par jour pour cet extrait

    def test_meme_morceau_extraits_differents_le_meme_jour(self):
        for n in TAILLES:
            c = cfg(n)
            clips = [clip(i + 1, nom, debut=40.0 * i) for i, nom in enumerate(noms(n))]   # passages tous distincts
            camps, dec, t, reg = monde(c, clips)
            p = chef.planning(c, t, clips, dec, camps, reg, T, horizon=24)
            self.assertEqual(len({x["quand"].date() for x in p["lignes"]}), 1)
            self.assertEqual(len(p["lignes"]), n)                           # même morceau autorisé partout le même jour
            self.assertEqual(len({x["compte"] for x in p["lignes"]}), n)

    def test_memes_images_jamais_sur_deux_comptes_le_meme_jour(self):
        for n in TAILLES:
            c = cfg(n)
            clips = [clip(i + 1, nom, debut=40.0 * i, src="commun.mp4") for i, nom in enumerate(noms(n))]
            camps, dec, t, reg = monde(c, clips)
            p = chef.planning(c, t, clips, dec, camps, reg, T, horizon=24 * (n + 1))
            parjour = {}
            for x in p["lignes"]:
                parjour[x["quand"].date()] = parjour.get(x["quand"].date(), 0) + 1
            self.assertEqual(set(parjour.values()), {1}, n)

    def test_une_video_un_seul_compte(self):
        for n in TAILLES:
            c = cfg(n)
            clips = [clip(i + 1, noms(n)[i % n], debut=40.0 * i, titre=f"Titre{i}") for i in range(3 * n)]
            camps, dec, t, reg = monde(c, clips)
            p = chef.planning(c, t, clips, dec, camps, reg, T, horizon=72)
            codes = [x["code"] for x in p["lignes"]]
            self.assertEqual(len(codes), len(set(codes)))                   # jamais la même vidéo deux fois
            for x in p["lignes"]:
                self.assertEqual(x["compte"], reg[x["code"]]["compte"])     # jamais sur un autre compte que le sien

    def test_concurrentes_tous_comptes(self):
        for n in TAILLES:
            c = cfg(n)
            clips = [clip(i + 1, nom, debut=40.0 * i) for i, nom in enumerate(noms(n))]
            _, _, _, reg = monde(c, clips)
            autres = registre.concurrentes(reg, "@compte1", "a", "Morceau", "a_morceau.mp3", "2031-02-01")
            self.assertEqual(sorted(f["compte"] for f in autres), sorted(noms(n)[1:]))
            self.assertEqual(len(registre.passages_pris(autres)), n - 1)    # passages à éviter AVANT le montage

    def test_reservations_avant_production(self):
        for n in TAILLES:
            c = cfg(n)
            clips = [clip(1, "@compte1", debut=0.0)]
            resas = [{"code": f"R{i}", "artiste": "a", "morceau": reg_morceau(), "titre": "Morceau", "son": "a_morceau.mp3",
                      "compte": nom, "debut": 40.0 * i, "fin": 40.0 * i + 35, "extraits": [], "le": T.isoformat()}
                     for i, nom in enumerate(noms(n)[1:], start=1)]
            dec = {"M0001": {"statut": "approuve", "chaine_prevue": "@compte1"}}
            reg = registre.construire(clips, dec, None, None, resas, T + timedelta(hours=1))
            self.assertEqual(sum(1 for f in reg.values() if f["statut"] == "reservee"), n - 1)
            pris = registre.passages_pris(registre.concurrentes(reg, "@compte1", "a", "Morceau", "a_morceau.mp3", "2031-02-01"))
            self.assertEqual(len(pris), n - 1)
            vieux = registre.construire(clips, dec, None, None, resas, T + timedelta(hours=registre.RESERVATION_H + 1))
            self.assertEqual(sum(1 for f in vieux.values() if f["statut"] == "reservee"), 0)

    def test_choix_du_compte_et_capacite(self):
        for n in TAILLES:
            c = cfg(n)
            a = agence.regl(c)
            jour = (T + timedelta(days=1)).date()
            from zoneinfo import ZoneInfo
            tz = ZoneInfo("Europe/Paris")
            dec, comptes_choisis = {}, []
            for i in range(3 * n + 2):
                nom = agence.choisir_compte({"artiste": "a", "titre_son": f"Titre{i}"}, c["chaines"], dec, "c", jour, tz, a)
                if nom is None:
                    break
                comptes_choisis.append(nom)
                dec[f"v{i}"] = {"chaine": nom, "son": f"a/Titre{i}", "campagne": "c",
                                "prevu_le": datetime(jour.year, jour.month, jour.day, 15 + i % 3, 0, tzinfo=tz).isoformat()}
            self.assertEqual(len(comptes_choisis), 3 * n)                   # 3 par jour et par compte, pas plus
            self.assertEqual({comptes_choisis.count(x) for x in noms(n)}, {3})      # charge répartie
            self.assertEqual(agence.limite_participations(a, c, {}, {}, [], [], [])["limite"], 0)

    def test_compte_suspendu_hors_du_choix(self):
        c = cfg(5)
        c["agence"]["comptes_en_pause"] = ["@compte2"]
        c["chaines"][3]["actif"] = False
        a = agence.regl(c)
        from zoneinfo import ZoneInfo
        vus = set()
        dec = {}
        for i in range(9):
            nom = agence.choisir_compte({"artiste": "a", "titre_son": f"T{i}"}, c["chaines"], dec, "c", T.date(), ZoneInfo("Europe/Paris"), a)
            vus.add(nom)
            dec[i] = {"chaine": nom, "son": f"a/T{i}", "prevu_le": T.isoformat()}
        self.assertEqual(vus, {"@compte1", "@compte3", "@compte5"})


def reg_morceau():
    from musique import albums
    return albums.cle_titre("Morceau", "a")


if __name__ == "__main__":
    unittest.main()
