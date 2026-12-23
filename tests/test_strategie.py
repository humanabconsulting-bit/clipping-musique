"""Type de campagne, morceaux, volume, matière séparée son / images ; catalogue ; plans (noms fictifs)."""
from datetime import date

from musique import catalogue, sequences, strategie as s
from musique.agence import trouver_son

AUJ = date(2026, 12, 23)


def camp(titre, brief="", budget=500, fin="2027-01-15"):
    return {"titre": titre, "brief": brief, "budget_restant": budget, "date_fin": fin}


def test_types():
    assert s.type_campagne(camp("ARTISTEA - COLOMBE"))["type"] == "single"
    assert s.type_campagne(camp("ARTISTEA FT ARTISTEB - COLOMBE"))["type"] == "featuring"
    assert s.type_campagne(camp("ARTISTEA - SOLEIL RÉÉDITION"))["type"] == "album"
    assert s.type_campagne(camp("ARTISTEA - MINUIT EP"))["type"] == "ep"
    assert s.type_campagne(camp("ARTISTEA - PLANETE RAP"))["type"] == "interview"
    assert s.type_campagne(camp("ARTISTEA"))["type"] == "promo"
    assert s.type_campagne(camp("ARTISTEA - ETOILE", "Clippez les extraits de l'album, morceaux en PJ"))["type"] == "album"
    assert s.type_campagne(camp("ARTISTEA - ETOILE", "le single avant l'album"))["type"] == "single"


def test_titres_du_brief_sans_slogans():
    b = "Vous pouvez clipper le morceau Colombe\nAxe : « Le futur single de diamant est en approche bientôt »"
    assert s.titres_du_brief(b) == ["Colombe"]


def test_album_priorites_et_volume():
    c = camp("ARTISTEA - SOLEIL RÉÉDITION", "Clipper aussi le morceau Etoile", budget=1000, fin="2027-01-20")
    sons = ["artistea_colombe.mp3", "artistea_minuit.mp3", "artisteb_autre.mp3"]
    ms = s.morceaux(c, "artistea", sons, tracklist=lambda a, t: ["Colombe", "Lune"],
                    stats={"minuit": 9000, "colombe": 1000})
    assert [m["titre"] for m in ms] == ["Etoile", "minuit", "colombe", "Lune"]
    assert s.volume(c, len(ms), AUJ, "album") == 12
    rep = s.repartition(ms, 12, {"colombe": 2})
    nb = {m["titre"]: m["nb"] for m in rep}
    assert nb["Etoile"] == 3 and nb["minuit"] == 3 and "colombe" not in nb      # faible et déjà fait
    assert s.volume(camp("ARTISTEA - COLOMBE", budget=150), 1, AUJ, "single") == 2


def test_son_et_images_independants():
    banque = {"banque-artistea": {"vieux-clip.mp4": {}}, "banque-generale": {}}
    ok = s.matiere("artistea", "Colombe", ["artistea_colombe.mp3"], banque, trouver_son)
    assert ok["pret"] and ok["images_artiste"] == 1                       # pas de clip du morceau : pas bloqué
    sans_son = s.matiere("artistea", "Lune", ["artistea_colombe.mp3"], banque, trouver_son)
    assert not sans_son["pret"] and sans_son["manque"] == ["son"]
    lifestyle = s.matiere("artistea", "Colombe", ["artistea_colombe.mp3"],
                          {"banque-generale": {f"{i}.mp4": {} for i in range(6)}}, trouver_son)
    assert lifestyle["pret"]


def test_catalogue_index_par_titre():
    assets = {"sons": ["artistea_colombe.mp3"], "entrees": ["artistea_lune-clip-officiel.mp4", "artisteb_x.mp3"]}
    banque = {"banque-artistea": {"artistea_colombe_02.mp4": {"duree": 10, "largeur": 1920, "hauteur": 1080}}}
    seq = {"videos": {"banque-artistea/artistea_colombe_02.mp4": {"plans": [
        {"debut": 0, "fin": 2, "exploitable": True, "cadrage": "gros plan", "ambiance": "nuit", "performance": True,
         "utilisable_autre_morceau": False}], "utilisations": [{"debut": 0, "code": "M0001"}]}}}
    clips = [{"id": "M0001", "artiste": "artistea", "titre_son": "Colombe (feat. ArtisteB)"}]
    cat = catalogue.construire("artistea", assets=assets, banque=banque, medias={}, sequences=seq, clips=clips)
    r = catalogue.chercher(cat, "COLOMBE")
    assert r["son"] == "artistea_colombe.mp3" and r["videos"] == ["artistea_colombe_02.mp4"] and r["montages"] == ["M0001"]
    assert cat["plans"][0]["utilisations"] == 1
    assert catalogue.chercher(cat, "Lune")["videos"] == ["artistea_lune-clip-officiel.mp4"]
    assert catalogue.chercher(cat, "Lune")["plans_utilisables"] == 0   # gros plan d'un autre morceau exclu


def test_plans_categories_sans_identite():
    p = sequences.decrire({"debut": 0, "fin": 3, "nettete": 200, "lum": 0.25, "sat": 0.3, "mouvement": 0.2,
                           "visage_h": 0.35, "visages": 1})
    assert p["cadrage"] == "gros plan" and p["performance"] and not p["utilisable_autre_morceau"]
    assert "artiste" not in p and p["personne"] is True
    flou = sequences.decrire({"debut": 0, "fin": 3, "nettete": 10, "lum": 0.6, "sat": 0.6, "mouvement": 0, "visage_h": 0})
    assert not flou["exploitable"] and flou["cadrage"] == "sans personne"
    index = {"v.mp4": {"plans": [p, {**p, "debut": 5, "fin": 7, "cadrage": "plan moyen", "utilisable_autre_morceau": True}],
                       "utilisations": []}}
    assert [x["debut"] for x in sequences.choisir(index, meme_morceau=False)] == [5]
    sequences.noter_utilisation(index, "v.mp4", 0, "M0002", "2026-12-23")
    assert [x["debut"] for x in sequences.choisir(index, meme_morceau=True)] == [5, 0]   # moins utilisé d'abord
