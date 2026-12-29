"""Écriture blanc / orange (@clipsgamebybon1) : A5 validée le 28/12 ne doit jamais changer en silence ;
A6 (essai) = A5 + les qualités du texte de référence M0176."""
import hashlib

from musique import neon

MOTS = [{"debut": 0.2 + i * 0.5, "fin": 0.6 + i * 0.5, "mot": m}
        for i, m in enumerate("des gestes avec tes potes pour m'enrichir dans la cité".split())]


def _s(v):
    return "\n".join(neon.evenements(MOTS, 6, {"variante": v}))


def test_a5_inchangee():
    assert hashlib.sha256(_s("A5").encode()).hexdigest() == \
        "7f757f4dffe27be5344fe218704c9f25e0fc26a9a8dd69ca2cf4986676d5f762"


def test_a6_qualites_reference():
    s = _s("A6")
    assert "\\fscx107\\fscy107\\t(0,80,\\fscx100\\fscy100)" in s       # apparition de tous les mots
    assert "\\bord10\\blur20" in s and "\\bord4\\blur4" in s            # grand halo + halo serré
    assert "\\bord1.6\\blur0" in s                                       # lettre nette
    tailles = [int(x.split("\\fs")[1].split("\\")[0]) for x in s.split("\n") if "\\fs" in x]
    assert max(tailles) > 97                                             # plus grand que A5
    assert neon._taille_mesuree("M'ENRICHIR", 140, 4, 860) <= 140


def test_a6_centre_exact():
    s = _s("A6")
    assert "\\pos(540," in s and "\\pos(485," not in s
    assert "\\pos(540," not in neon.evenements(MOTS, 6, {"variante": "A5"}, x=485)[0]
