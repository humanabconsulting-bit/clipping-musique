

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
