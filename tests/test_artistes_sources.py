

def test_annotations_par_passage():
    from musique import artistes_sources as a
    ann = {"lecrime_red-flag.mp4": {"artistes": ["Lecrime", "Gims"], "titre": "RED FLAG", "passages": [
        {"debut": 0, "fin": 6, "artistes": ["Lecrime"]}, {"debut": 6, "fin": 12, "artistes": ["Gims"]},
        {"debut": 12, "fin": 20, "artistes": ["Lecrime", "Gims"]}, {"debut": 20, "fin": 25, "artistes": []},
        {"debut": 25, "fin": 30, "artistes": ["Lecrime"], "exclure": True}]}}
    prof = a.profil_fichier("lecrime_red-flag.mp4", "lecrime", [], {}, ann)
    assert a.passages_permis(prof, {"lecrime"}) == [(0.0, 6.0), (20.0, 25.0)]          # DAY-DATE : jamais Gims
    assert a.passages_permis(prof, {"lecrime", "gims"}) == [(0.0, 6.0), (6.0, 12.0), (12.0, 20.0), (20.0, 25.0)]
    assert a.exclu(prof, {"lecrime"}) == ""
    assert a.exclu(a.profil_fichier("x.mp4", "lecrime", [], {}, {"x.mp4": {"artistes": ["Gims"], "passages": [
        {"debut": 0, "fin": 5, "artistes": ["Gims"]}]}}), {"lecrime"})


def test_prefixe_artiste_normalise():
    from musique.commun import est_de_artiste
    assert est_de_artiste("mous-k_img_9834.mov", "mousk") and est_de_artiste("mousk_gandhi.m4a", "mousk")
    assert not est_de_artiste("mousky_x.mp4", "mousk") and not est_de_artiste("genezio_la-cite_01.mp4", "mousk")


def test_lifestyle_seul_interdit():
    from musique import production
    inv = production.inventaire("mousk", "GANDHI", assets={"sons": ["mousk_gandhi.m4a"]},
                                banque={"banque-mousk": {}, "banque-generale": {f"l{i}.mp4": {} for i in range(40)}})
    assert inv["statut"] == production.EN_ATTENTE_VISUEL_ARTISTE and inv["possibles"] == 0


def test_format_b2_et_b1():
    from musique import formats
    segs = [(i * 2.0, i * 2.0 + 2.0, 0.7 if i % 5 == 0 else 0.3) for i in range(18)]
    plans = [{"nom": f"a{i}", "origine": "artiste", "duree": 10} for i in range(3)] + \
            [{"nom": f"l{i}", "origine": "generale", "duree": 10} for i in range(30)]
    choix = [{"nom": f"l{i}", "plan": plans[3 + i], "depart": 0, "duree": 2, "origine": "generale"} for i in range(18)]
    b2 = formats.appliquer("B2", choix, plans, segs, "x", lambda *a: None)
    org = [x["origine"] for x in b2]
    assert org[0] == "artiste" and "artiste" not in org[2:] and sum(o == "artiste" for o in org) == 2
    b1 = formats.appliquer("B1", choix, plans, segs, "x", lambda *a: None)
    org = [x["origine"] for x in b1]
    assert org[0] == "artiste" and sum(o == "artiste" for o in org[1:]) >= 2
    import pytest
    with pytest.raises(formats.VisuelArtisteManquant):
        formats.appliquer("B1", choix, plans[3:], segs, "x", lambda *a: None)


def test_b1_jamais_deux_artistes_colles():
    from musique import formats
    segs = [(i * 1.0, i * 1.0 + 1.0, 0.5) for i in range(30)]
    plans = [{"nom": f"a{i}", "origine": "artiste", "duree": 20} for i in range(4)] + \
            [{"nom": f"l{i}", "origine": "generale", "duree": 10} for i in range(40)]
    choix = [{"nom": p["nom"], "plan": p, "depart": 0, "duree": 1, "origine": p["origine"]}
             for p in (plans[:4] + plans[4:30])[:30]]
    out = formats.appliquer("B1", choix, plans, segs, "y", lambda *a: None)
    for k in range(1, len(out)):
        assert not (out[k]["origine"] == "artiste" == out[k - 1]["origine"] and not out[k].get("continu"))


def test_ouverture_jamais_reprise():
    from musique import formats
    segs = [(i * 2.0, i * 2.0 + 2.0, 0.3) for i in range(10)]
    plans = [{"nom": f"a{i}", "origine": "artiste", "duree": 20} for i in range(3)] + \
            [{"nom": f"l{i}", "origine": "generale", "duree": 10} for i in range(20)]
    choix = [{"nom": f"l{i}", "plan": plans[3 + i], "depart": 0, "duree": 2, "origine": "generale"} for i in range(10)]
    for g in ("x", "y", "z"):
        out = formats.appliquer("B2", choix, plans, segs, g, lambda *a: None, ouvertures_prises={"a0": [0], "a1": [0]})
        assert out[0]["nom"] == "a2"
