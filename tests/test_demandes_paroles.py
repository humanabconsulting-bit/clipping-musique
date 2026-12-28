from musique import demandes_paroles as dp


def test_preparer_memes_images_meme_passage():
    clips = [{"code": "M0200", "plans": [{"nom": "a"}], "source": "/x/lecrime_son.mp3", "mode": "son", "artiste": "lecrime",
              "titre_son": "DAY-DATE", "debut": 7.75, "fin": 52.27, "compte_cible": "@clipsgamebybon1"}]
    d = [{"code": "M0200", "fait": False}, {"code": "M0999", "fait": False}, {"code": "M0200", "fait": True}]
    out = dp.preparer(d, clips)
    assert out == [{"mode": "son", "source": "lecrime_son.mp3", "artiste": "lecrime", "titre": "DAY-DATE",
                    "options": "--refaire M0200 --debut 7.75 --fin 52.27 --compte @clipsgamebybon1"}]
    assert d[0]["fait"] and d[1]["resultat"].startswith("impossible")
