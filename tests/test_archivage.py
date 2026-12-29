from datetime import datetime, timezone

from musique import archivage as a

N = datetime(2026, 12, 29, tzinfo=timezone.utc)
CFG = {}


def m(c, d=None, man=None):
    return a.motif(c, d or {}, CFG, man or {}, N)


def test_regles():
    assert m({"code": "M0900"}, {"statut": "publie", "lien_tiktok": "x"}) == "publication confirmée"
    assert m({"code": "M0900"}, {"statut": "publie"}) == ""            # pas encore confirmée
    assert m({"code": "M0900", "remplacee_par": "M0901"}) == "remplacée"
    assert m({"code": "M0900"}, {"statut": "rejete"}) == "refusée"
    assert m({"code": "M0900"}, {"statut": "approuve"}) == ""          # en attente de publication : gardée
    assert m({"code": "M0900"}, {"statut": "en_attente"}) == ""
    assert m({"code": "M0900", "essai": True, "traite_le": "2026-12-28T10:00:00+00:00"}) == ""
    assert m({"code": "M0900", "essai": True, "traite_le": "2026-12-10T10:00:00+00:00"}) == "démonstration terminée"


def test_protegees_et_manuel():
    assert m({"code": "M0176", "ecartee": True}) == ""                # référence protégée
    assert m({"code": "M0183", "essai": True, "traite_le": "2026-11-01"}) == ""
    assert m({"code": "M0900"}, {}, {"archiver": {"M0900": "obsolète"}}) == "obsolète"
    assert m({"code": "M0900"}, {"statut": "rejete"}, {"garder": ["M0900"]}) == ""
