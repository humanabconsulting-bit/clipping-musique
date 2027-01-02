"""Fiches stratégiques des campagnes (02/01) : chiffres lus, jamais inventés. Données fictives."""
from datetime import datetime, timezone

from musique import bilan_campagnes as b

NOW = datetime(2031, 3, 10, 12, tzinfo=timezone.utc)
CAMP = {"k": {"titre": "L X - T", "statut": "REJOINTE", "statut_site": "en_cours", "budget_restant": 500, "budget_total": 1000, "date_fin": "2031-03-30",
              "remuneration": {"type": "vues", "montant": 1, "pour_vues": 1000}, "decouverte_le": "2031-03-09T12:00:00Z",
              "derniere_verification": NOW.isoformat(), "plateformes": ["TikTok"]}}
CLIPS = [{"id": f"M{i}", "code": f"M{i}", "artiste": "lx", "titre_son": "T", "debut": d, "fin": d + 30, "compte_cible": "@c", "mode": "son",
          "traite_le": f"2031-03-0{9 + 0}T1{i}:00:00+00:00", "plans": [{"nom": "a.mp4", "origine": "artiste"}, {"nom": "v.mp4", "origine": "generale"}]}
         for i, d in ((4, 10), (5, 11), (6, 90))]
DEC = {c["id"]: {"campagne": "k"} for c in CLIPS}
TAB = {"videos": {"M4": {"etat": "buffer"}, "M5": {"etat": "pret"}, "M6": {"etat": "refusee"}}}


def fiche(**k):
    a = {"cfg": {"agence": {"strategie": {"actif": True}}}, "camps": CAMP, "clips": CLIPS, "decisions": DEC, "banque": {}, "medias": {}, "tableau": TAB,
         "perf": {}, "classement": [{"campagne": "k", "note": 70, "eligible": True}], "now": NOW, **k}
    return b.calculer(**a)["campagnes"].get("k")


def test_passages_regroupes_delais_et_note():
    f = fiche()
    assert f["videos"]["en_vie"] == 2 and f["videos"]["programmees_buffer"] == 1       # la vidéo refusée ne compte pas
    assert [p["videos"] for p in f["passages"]] == [["M4", "M5"]]
    assert f["delais_heures"]["detection_premier_montage"] == 2.0 and f["delais_heures"]["detection_premiere_publication"] is None
    assert f["note"] == 70 and f["compositions"] == {"B": 2} and f["compositions_deduites"] == 2


def test_mesure_absente_jamais_inventee():
    f = fiche(classement=None)
    assert f["note"] is None and f["potentiel"]["limites"]["budget"] is None and f["potentiel"]["limites"]["premieres_images"] is None
    assert f["potentiel"]["videos"] == 0 and f["potentiel"]["frein"] == "images"       # aucune image : zéro, pas une estimation


def test_campagne_finie_absente():
    assert fiche(camps={"k": dict(CAMP["k"], statut_site="terminee", date_fin="2031-03-01")}) is None


def test_composition_notee_prioritaire():
    assert b.composition({"composition": {"variante": "E"}, "plans": CLIPS[0]["plans"]}) == ("E", False)
    assert b.composition({"mode": "native"}) == ("native", False) and b.composition({}) == (None, True)
