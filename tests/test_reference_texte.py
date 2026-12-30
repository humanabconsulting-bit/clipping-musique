"""Référence du TEXTE pour @clipgamebybon4 (28/12) : M0176 (Mous-K · GANDHI), validée par le propriétaire.
Ces tests échouent si un réglage du rendu des paroles change : police, taille, couleurs, halo, animation,
position, super-échantillonnage ×2, encodage maître. Toute modification doit être validée par le propriétaire,
puis l'empreinte ci-dessous mise à jour volontairement."""
import hashlib
from pathlib import Path

from musique import montage, texte

RACINE = Path(__file__).resolve().parent.parent
EMPREINTE_EVENEMENTS = "1cff5812c640a57020735876c7963b7b5e0c16c5d4c18a16641064a8ec05ee21"
EMPREINTE_POLICE = "dd3e04fbe661a7a70ff87b56b446e57a2605de5659c84d35ef58f4606ee68fad"


def _evenements():
    ancien = texte.INTENSITE
    texte.INTENSITE = "calligraphie"
    try:
        mots = [{"debut": 0.2 + i * 0.45, "fin": 0.6 + i * 0.45, "mot": m}
                for i, m in enumerate("J't'expliquais les choses comme un frère de la cité".split())]
        return texte._neon(mots, 6.0, ("#FFFFFF", "#81D8D0"), texte.Y_NEON)
    finally:
        texte.INTENSITE = ancien


def test_police_calligraphie_inchangee():
    f = RACINE / "polices" / "MonsieurLaDoulaise-Regular.ttf"
    assert hashlib.sha256(f.read_bytes()).hexdigest() == EMPREINTE_POLICE


def test_evenements_texte_identiques_a_la_reference():
    ev = _evenements()
    s = "\n".join(ev)
    assert "Monsieur La Doulaise" in s and "\\bord1.6" in s          # police et lettres un peu épaissies
    assert "&H00BF80FF&" in s and "&H00A276DA&" in s                    # rose #FF80BF (MASTER validé 30/12) + halo #DA76A2 (ASS = BGR)
    assert "\\pos(540," in s and "\\an5" in s                            # un mot à la fois, au centre
    assert hashlib.sha256(s.encode()).hexdigest() == EMPREINTE_EVENEMENTS


def test_rendu_super_echantillonne_et_encodage_maitre():
    assert montage.TEXTE_FACTEUR == 2
    f = montage.sous_titres(Path("/tmp/x.ass"), "sombre")
    assert "scale=iw*2:ih*2:flags=neighbor" in f and "scale=iw/2:ih/2:flags=area" in f   # texte dessiné en 4K
    assert f.index("eq=") < f.index("subtitles=")          # l'assombrissement ne touche jamais les lettres
    o = montage.options_encodage(30)
    assert o[o.index("-crf") + 1] == "17" and o[o.index("-preset") + 1] == "slow" and "film" in o
    assert montage.OPTIONS_INTERMEDIAIRES[montage.OPTIONS_INTERMEDIAIRES.index("-qp") + 1] == "0"  # sans perte
