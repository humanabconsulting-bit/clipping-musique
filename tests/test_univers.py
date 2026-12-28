from musique import univers as u

P = lambda nom, **k: dict(nom=nom, **k)


def test_categories_et_interdits():
    assert u.categorie(P("snow-fall-2.mp4#5.20-9.69", origine="generale")) == "serie:snowfall"
    assert u.categorie(P("harry-da-sonza.mp4", origine="generale")) == "serie:mobland"
    assert u.categorie(P("yamal_x.mp4#1-4", joueur="yamal")) == "football"
    assert u.categorie(P("lecrime_red-flag.mp4", origine="artiste")) == "artiste"
    assert u.categorie(P("video-jetski.mp4", origine="generale")) == "lifestyle"
    assert u.motifs({"artiste", "serie:snowfall", "serie:mobland"})[0].startswith("deux séries")
    assert "football mélangé avec du lifestyle" in u.motifs({"football", "lifestyle"})
    assert "football mélangé avec une série" in u.motifs({"artiste", "football", "serie:snowfall"})
    for ok in ({"artiste", "serie:snowfall", "lifestyle"}, {"artiste", "lifestyle"}, {"artiste", "serie:mobland"},
               {"artiste"}, {"artiste", "football"}, {"football"}):
        assert u.motifs(ok) == [], ok
    assert u.motifs({"serie:snowfall", "lifestyle"})  # pas d'artiste : composition non prévue


def test_filtrer_une_seule_serie_et_jamais_celle_d_une_autre_variante():
    plans = [P("snow-fall-1.mp4", origine="generale"), P("harry-da-soza.mp4", origine="generale"),
             P("jetski.mp4", origine="generale"), P("lecrime_a.mp4", origine="artiste")]
    out = u.filtrer(plans, "lecrime", "DAY-DATE", "x", clips=[], log=lambda *_: None)
    cats = {u.categorie(p) for p in out}
    assert len([c for c in cats if c.startswith("serie:")]) == 1 and {"lifestyle", "artiste"} <= cats
    deja = [{"code": "M0300", "artiste": "lecrime", "titre_son": "DAY-DATE (feat. X)", "plans": [P("snow-fall-1.mp4")]}]
    out = u.filtrer(plans, "lecrime", "DAY-DATE", "y", clips=deja, log=lambda *_: None)
    assert {u.categorie(p) for p in out} == {"serie:mobland", "lifestyle", "artiste"}
    deja.append({"code": "M0301", "artiste": "lecrime", "titre_son": "DAY-DATE", "plans": [P("harry-da-soza.mp4")]})
    out = u.filtrer(plans, "lecrime", "DAY-DATE", "z", clips=deja, log=lambda *_: None)
    assert {u.categorie(p) for p in out} == {"lifestyle", "artiste"}      # jamais une 2e série en complément


def test_controle_avant_salle():
    c = {"code": "M0302", "artiste": "lecrime", "titre_son": "DAY-DATE",
         "plans": [P("lecrime_a.mp4", origine="artiste"), P("snow-fall-1.mp4", origine="generale")]}
    deja = [{"code": "M0300", "artiste": "lecrime", "titre_son": "DAY-DATE", "plans": [P("snow-fall-3.mp4")]}]
    assert "déjà utilisée pour ce morceau (M0300)" in u.controle(c, deja)[0]
    assert u.controle(c, []) == []
