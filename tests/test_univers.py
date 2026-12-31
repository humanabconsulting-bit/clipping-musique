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


SOMBRE = "la police a la frontière, c'est la guerre avec l'ennemi"
PLANS = [P("snow-fall-1.mp4", origine="generale", duree=18), P("harry-da-soza.mp4", origine="generale", duree=11),
         P("jetski.mp4", origine="generale", duree=9), P("lecrime_a.mp4", origine="artiste", duree=9)]


def fait(code, *noms, **k):
    return dict(code=code, artiste="lecrime", titre_son="RED FLAG (feat. X)", plans=[P(n) for n in noms], **k)


def cats(paroles, clips, force=""):
    v = u.choisir_variante(PLANS, "lecrime", "RED FLAG", paroles, clips, force)
    return v, {u.categorie(p) for p in u.appliquer_variante(PLANS, v)}


def test_une_seule_serie_et_jamais_celle_d_une_autre_variante():
    v, c = cats(SOMBRE, [])
    assert len([x for x in c if x.startswith("serie:")]) == 1 and {"lifestyle", "artiste"} <= c
    deux = [fait("M1", "snow-fall-1.mp4"), fait("M2", "jetski.mp4")]
    assert cats(SOMBRE, deux)[1] == {"serie:mobland", "lifestyle", "artiste"}
    tout = deux + [fait("M3", "harry-da-soza.mp4"), fait("M4", "jetski.mp4")]
    assert cats(SOMBRE, tout)[1] == {"lifestyle", "artiste"}      # jamais une série déjà prise


def test_series_seulement_si_les_paroles_collent():
    assert u.paroles_sombres("Dans son cœur son ennemi, elle va tomber love") == []      # un seul mot
    assert cats("Dans son cœur son ennemi, elle va tomber love", [])[1] == {"lifestyle", "artiste"}
    assert "frontiere" in u.paroles_sombres(SOMBRE)


def test_compositions_differentes_et_series_mises_en_avant():
    lots, clips = [], []
    for i in range(4):
        v, c = cats(SOMBRE, clips)
        lots.append(v["variante"])
        clips.append(fait(f"M{i}", *(["snow-fall-1.mp4"] if v["serie"] == "snowfall" else
                                   ["harry-da-soza.mp4"] if v["serie"] else ["jetski.mp4"])))
    assert lots == ["A", "B", "C", "E"]
    v, _ = cats(SOMBRE, [])
    assert [p["nom"] for p in u.appliquer_variante(PLANS, v) if p.get("vedette")] == ["harry-da-soza.mp4"]
    assert "lifestyle" not in cats(SOMBRE, [], "D")[1]
    assert cats("", [], "F")[1] == {"artiste"}


def test_serie_demandee_explicitement():
    v = u.choisir_variante(PLANS, "lecrime", "RED FLAG", "tomber love", [], demandee="snowfall")
    assert (v["serie"], v["variante"]) == ("snowfall", "A")
    v = u.choisir_variante(PLANS, "lecrime", "RED FLAG", "love", [fait("M1", "snow-fall-1.mp4")], demandee="snowfall")
    assert v["serie"] is None                        # déjà prise par une autre variante


def test_pas_de_serie_sans_artiste():
    sans = [p for p in PLANS if p["origine"] != "artiste"]
    assert u.choisir_variante(sans, "dakeez", "X", SOMBRE, [])["serie"] is None


def test_controle_avant_salle():
    c = {"code": "M0302", "artiste": "lecrime", "titre_son": "DAY-DATE",
         "plans": [P("lecrime_a.mp4", origine="artiste"), P("snow-fall-1.mp4", origine="generale")]}
    deja = [{"code": "M0300", "artiste": "lecrime", "titre_son": "DAY-DATE", "plans": [P("snow-fall-3.mp4")]}]
    assert "déjà utilisée pour ce morceau (M0300)" in u.controle(c, deja)[0]
    assert u.controle(c, []) == []


def test_serie_reconnue_sous_tous_ses_noms_et_dans_les_plans_enregistres():
    assert u.categorie(P("video-snow-fall-action.mp4#12.23-16.37", origine="generale")) == "serie:snowfall"
    assert u.categorie(P("extrait.mp4", origine="generale", univers="mobland")) == "serie:mobland"


def test_correction_des_paroles_jamais_ecartee_pour_une_serie():
    a, b = (fait(m, "snow-fall-1.mp4", "jetski.mp4", "lecrime_a.mp4") for m in ("M1", "M2"))
    for x in (a, b):
        x["plans"][0]["origine"] = x["plans"][1]["origine"] = "generale"
    assert u.controle(b, [a, b])
    assert u.controle(dict(b, corrige_de="M1"), [a, b]) == []


def test_mode_base_serie_demandee_sans_banque_d_artiste():
    sans = [p for p in PLANS if p["origine"] != "artiste"]
    choix = lambda base: u.choisir_variante(sans, "mousk", "GANDHI", "", [], demandee="snowfall", base=base)["serie"]  # noqa: E731
    assert choix(True) == "snowfall" and choix(False) is None
