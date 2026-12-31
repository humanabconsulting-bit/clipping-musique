from musique import controles
F = {"accord": True}
def test_compte_different_bloque():
    pb = controles.publiable({"compte_cible": "@b"}, F, {"chaine_prevue": "@a"})
    assert pb and "compte à confirmer" in pb[0]
def test_meme_compte_ou_sans_cible_ok():
    assert controles.publiable({"compte_cible": "@B"}, F, {"chaine_prevue": "@b"}) == []
    assert controles.publiable({}, F, {"chaine_prevue": "@a"}) == []
    assert controles.publiable({"compte_cible": "@b"}, F, {}) == []

def test_choix_automatique_respecte_la_cible():
    from datetime import date
    from zoneinfo import ZoneInfo
    from musique import agence
    ch = [{"nom": "@a", "actif": True}, {"nom": "@b", "actif": True}]
    a = {"comptes_en_pause": [], "par_compte_par_jour": 3}
    choix = lambda cible: agence.choisir_compte({"artiste": "x", "compte_cible": cible}, ch, {}, "c", date(2031, 1, 1), ZoneInfo("Europe/Paris"), a)
    assert choix("@b") == "@b" and choix("") == "@a"
