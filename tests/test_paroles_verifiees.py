from musique import paroles_verifiees as pv


def test_auto_jamais_reutilise_puis_correction_reutilisee():
    b = {}
    k = pv.cle("lecrime", "DAY-DATE (feat. Niaks)", "son.mp3")
    mots = [{"debut": 1.0 + i, "fin": 1.5 + i, "mot": m} for i, m in enumerate("j'ai la dé date".split())]
    pv.enregistrer_auto(k, 10.0, mots, "whisper", base=b)
    assert pv.mots_valides(k, 10.0, 20.0, base=b) is None              # transcription seule : jamais « vérifiée »
    pv.corriger(k, 10.0, 20.0, [[1.0, "J'ai"], [2.0, "la"], [3.0, "Day-Date"]], base=b)
    v = pv.mots_valides(k, 10.0, 20.0, base=b)
    assert [w["mot"] for w in v] == ["J'ai", "la", "Day-Date"] and v[0]["debut"] == 1.0
    assert pv.mots_valides(k, 10.0, 30.0, base=b) is None              # passage plus long que la zone vérifiée
    pv.enregistrer_auto(k, 10.0, mots, "whisper", base=b)               # une nouvelle transcription n'écrase rien
    assert [w["mot"] for w in pv.mots_valides(k, 10.0, 20.0, base=b)] == ["J'ai", "la", "Day-Date"]
    assert b[k]["historique"][-1]["apres"] == "J'ai la Day-Date"


def test_cle_ignore_le_feat():
    assert pv.cle("Lecrime", "RED FLAG (feat. Gims)", "a.m4a") == pv.cle("lecrime", "RED FLAG", "a.m4a")
