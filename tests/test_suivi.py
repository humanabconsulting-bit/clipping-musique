"""Suivi après publication : lien TikTok, échec, doublon, lien manquant, file de soumission 2424."""
import unittest
from datetime import datetime, timezone

from musique import suivi

T = datetime(2026, 12, 23, 20, 0, tzinfo=timezone.utc)
L1 = "https://www.tiktok.com/@compte1/video/7451111111111111111"


def clip(code):
    return {"id": f"i{code}", "code": code}


class Suivi(unittest.TestCase):
    def test_cas(self):
        clips = [clip(x) for x in ("M1", "M2", "M3", "M4", "M5")]
        dec = {"iM1": {"campagne": "a", "buffer": {"b": {"post": "p1"}}},
               "iM2": {"campagne": "a", "buffer": {"b": {"post": "p2"}}},
               "iM3": {"buffer": {"b": {"post": "p3"}}},
               "iM4": {"campagne": "fermee", "buffer": {"b": {"post": "p4"}}},
               "iM5": {"buffer": {"b": {"post": "p5"}}}}
        posts = {"p1": {"status": "sent", "externalLink": L1, "sentAt": "2026-12-23T14:30:00Z"},
                 "p2": {"status": "error", "error": {"message": "TikTok a refusé la vidéo"}},
                 "p3": {"status": "sent", "externalLink": None, "sentAt": "2026-12-23T14:30:00Z"},
                 "p4": {"status": "sent", "externalLink": L1.replace("111", "222"), "sentAt": "2026-12-23T19:30:00Z"},
                 "p5": {"status": "scheduled"}}
        camps = {"a": {"statut": "REJOINTE"}, "fermee": {"statut": "TERMINEE"}}
        r = suivi.verifier(posts, clips, dec, camps, {}, T)
        self.assertEqual(r["publiees"], ["M1", "M4"])
        self.assertEqual(r["echecs"], ["M2"])
        self.assertEqual(r["sans_lien"], ["M3"])
        self.assertEqual(r["a_soumettre"], [{"code": "M1", "campagne": "a", "lien": L1}], "campagne close : pas soumise")
        self.assertEqual(dec["iM1"]["lien_tiktok"], L1)
        self.assertNotIn("lien_tiktok", dec["iM5"])
        # déjà soumis → plus dans la file ; second passage : rien de « nouveau »
        r = suivi.verifier(posts, clips, dec, camps, {L1: {}}, T)
        self.assertEqual((r["publiees"], r["a_soumettre"]), ([], []))

    def test_lien_sans_www_remis_en_forme(self):
        court = L1.replace("www.", "")
        dec = {"iM1": {"campagne": "a", "lien_tiktok": court, "buffer": {"b": {"post": "p1"}}}}
        posts = {"p1": {"status": "sent", "externalLink": court + "?utm_source=x", "sentAt": "2026-12-23T14:30:00Z"}}
        r = suivi.verifier(posts, [clip("M1")], dec, {"a": {"statut": "REJOINTE"}}, {}, T)
        self.assertEqual((dec["iM1"]["lien_tiktok"], r["a_soumettre"][0]["lien"]), (L1, L1))

    def test_doublons(self):
        clips = [clip("M1"), clip("M2")]
        dec = {"iM1": {"campagne": "a", "buffer": {"b": {"post": "p1"}}},
               "iM2": {"campagne": "a", "buffer": {"b": {"post": "p2"}}}}
        posts = {"p1": {"status": "sent", "externalLink": L1}, "p2": {"status": "sent", "externalLink": L1}}
        r = suivi.verifier(posts, clips, dec, {"a": {"statut": "REJOINTE"}}, {}, T)
        self.assertEqual(sorted(r["doublons"]), ["M1", "M2"])
        self.assertEqual(r["a_soumettre"], [], "un doublon n'est jamais soumis")

    def test_lien_invalide_refuse(self):
        clips = [clip("M1")]
        dec = {"iM1": {"buffer": {"b": {"post": "p1"}}}}
        suivi.verifier({"p1": {"status": "sent", "externalLink": "https://exemple.com/x"}}, clips, dec, {}, {}, T)
        self.assertNotIn("lien_tiktok", dec["iM1"])


if __name__ == "__main__":
    unittest.main()


class LienPropre(unittest.TestCase):
    def test_parametres_de_suivi_retires(self):
        from datetime import datetime, timezone
        from musique import suivi
        brut = "https://www.tiktok.com/@compte/video/7000000000000000001?utm_campaign=x&utm_source=y"
        dec = {"i": {"buffer": {"b": {"post": "p"}}, "campagne": "c"}}
        r = suivi.verifier({"p": {"status": "sent", "externalLink": brut}}, [{"id": "i", "code": "M1"}], dec,
                           {"c": {"statut": "REJOINTE"}}, {}, datetime(2026, 12, 24, tzinfo=timezone.utc))
        self.assertEqual(dec["i"]["lien_tiktok"], brut.split("?")[0])
        self.assertEqual(r["a_soumettre"][0]["lien"], brut.split("?")[0])
