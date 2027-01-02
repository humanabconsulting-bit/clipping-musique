"""02/01 — une vidéo native (un seul long plan) est comparée en temps commun, pas en nombre de plans."""
from musique import registre, strategie_prod


def f(*plans):
    return {"extraits": [{"i": i, "source": s, "a": a, "b": b} for i, (s, a, b) in enumerate(plans)]}


NATIVE = f(("clip", 43.0, 60.2))


def test_part_en_temps_et_jamais_plus_de_100():
    deux = f(("clip", 55.5, 57.3), ("clip", 59.2, 60.2), ("vie", 0, 2), ("vie", 5, 7))
    assert abs(registre.images_communes(deux, NATIVE) - 2.8 / 6.8) < 1e-6       # rapporté à la plus courte des deux
    assert registre.images_communes(NATIVE, NATIVE) == 1.0


def test_native_reprise_en_entier_toujours_bloquee():
    tout = f(*[("clip", 43 + 2 * k, 45 + 2 * k) for k in range(8)], *[("vie", 3 * k, 3 * k + 2) for k in range(8)])
    assert registre.images_communes(tout, NATIVE) > strategie_prod.part_commune_max()


def test_montages_ordinaires_inchanges():
    a = f(("clip", 0, 2), ("clip", 10, 12), ("vie", 0, 2), ("vie", 4, 6))
    b = f(("clip", 0, 2), ("x", 10, 12), ("y", 0, 2), ("z", 4, 6))
    assert registre.images_communes(a, b) == 0.25
