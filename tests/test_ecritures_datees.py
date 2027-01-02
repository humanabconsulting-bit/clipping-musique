"""02/01 : un texte central vu une fois ne compte plus pour tout l'intervalle des sous-titres qui l'entourent."""
from musique import cadrage_intelligent as ci, ecritures

BAS, MILIEU = {"x": 0.35, "y": 0.91, "l": 0.3, "h": 0.03}, {"x": 0.3, "y": 0.45, "l": 0.3, "h": 0.05}


def ecrit(zone, debut, fin, type_):
    return {"zone": zone, "debut": debut, "fin": fin, "type": type_, "gene": True, "confiance": 0.9, "stabilite": "fixe"}


def analyse():
    lot = [ecrit(BAS, 10.0, 14.0, "sous_titres"), ecrit(MILIEU, 13.0, 15.0, "zone"), ecrit(BAS, 14.2, 30.0, "sous_titres")]
    return ecritures.intervalles(lot, 40.0, (0.34, 0.0, 0.32, 1.0), 1920, 1080, None, ecritures.reglage({}))


def test_chaque_zone_garde_son_horaire():
    a = analyse()
    assert len(a["a_exclure"]) == 1                                         # un seul long intervalle, comme avant
    loin, dedans = ci.textes_relatifs(a, 25.0, 2.0), ci.textes_relatifs(a, 13.5, 1.0)
    assert [z["y"] for e in loin for z in e["zones"]] == [0.91]              # sous-titre seul : plus de texte central fantôme
    assert 0.45 in [z["y"] for e in dedans for z in e["zones"]]              # le vrai texte central reste signalé


def test_texte_central_au_dela_de_la_quatrieme_zone_reste_vu():
    lot = [ecrit(BAS, 10.0 + 2 * k, 12.0 + 2 * k, "sous_titres") for k in range(6)] + [ecrit(MILIEU, 20.0, 21.5, "zone")]
    a = ecritures.intervalles(lot, 40.0, (0.34, 0.0, 0.32, 1.0), 1920, 1080, None, ecritures.reglage({}))
    assert 0.45 in [z["y"] for e in ci.textes_relatifs(a, 20.2, 1.0) for z in e["zones"]]


def test_analyse_ancienne_sans_horaires_inchangee():
    a = {"a_exclure": [{"debut": 10.0, "fin": 30.0, "zones": [BAS, MILIEU]}]}
    assert ci.textes_relatifs(a, 25.0, 2.0) == [{"debut": 0.0, "fin": 2.0, "zones": [BAS, MILIEU]}]
