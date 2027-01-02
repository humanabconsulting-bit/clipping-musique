"""Vérification fine des visages candidats à l'ouverture (musique/visage_verifie.py) : objets pris pour un visage, visages
cachés par une main, visages couverts. Mesures factices et vidéo de synthèse : aucun modèle téléchargé, aucune vidéo réelle."""
import pytest

from musique import ouverture
from musique import visage_verifie as vv

BOITE = (500.0, 300.0, 200.0, 200.0)


def m(zoom=0.8, main=0.0, reperes=True, geometrie=True, bouche=0.02):
    return {"zoom": zoom, "geometrie": geometrie, "main": main, "reperes": reperes, "bouche": bouche if reperes else None}


def test_visage_net_valide():
    v = vv.verdict([m()] * 5, [BOITE] * 5)
    assert v["verdict"] == "valide" and v["motifs"] == [] and v["couvert"] is False
    assert v["mesures"] == {"gros_plan": "5/5", "mains": "0/5", "reperes": "5/5", "bouche": [0.02, 0.02]}


def test_objet_pris_pour_un_visage_rejete():
    """La chaussure : le détecteur rapide la voit « de face », le gros plan ne la retrouve presque jamais."""
    v = vv.verdict([m(zoom=0.0, reperes=False, geometrie=None)] * 4 + [m(zoom=0.55, reperes=False)], [BOITE] * 5)
    assert v["verdict"] == "rejete" and any("non confirmé en gros plan (1 image(s) sur 5)" in x for x in v["motifs"])


def test_visage_cache_par_une_main_rejete():
    v = vv.verdict([m(main=0.6)] * 5, [BOITE] * 5)
    assert v["verdict"] == "rejete" and v["motifs"][0] == "visage caché par une main (5 image(s) sur 5)"
    assert vv.verdict([m(main=0.6)] * 2 + [m()] * 3, [BOITE] * 5)["verdict"] == "rejete"            # 2 sur 5 = 40 %
    un = vv.verdict([m(main=0.6)] + [m()] * 4, [BOITE] * 5)
    assert un["verdict"] == "incertain" and "main devant le visage sur 1 image(s) sur 5" in un["motifs"]
    assert vv.verdict([m(main=0.1)] * 5, [BOITE] * 5)["verdict"] == "valide"                       # main à côté du visage


def test_visage_couvert_incertain_jamais_valide():
    """Cagoule, masque : le visage est confirmé en gros plan mais ses repères complets sont introuvables."""
    v = vv.verdict([m(reperes=False)] * 5, [BOITE] * 5)
    assert v["verdict"] == "incertain" and v["couvert"] is True and "cagoule" in v["motifs"][0]
    assert vv.verdict([m()] * 3 + [m(reperes=False)] * 2, [BOITE] * 5)["verdict"] == "valide"      # 3 sur 5 suffisent


def test_stabilite_sur_plusieurs_images():
    assert vv.verdict([m()] * 2, [BOITE] * 2, 5)["verdict"] == "rejete"                            # 2 images sur 5
    assert "2 image(s) sur 5" in vv.verdict([m()] * 2, [BOITE] * 2, 5)["motifs"][0]
    saut = [BOITE, BOITE, (1400.0, 300.0, 200.0, 200.0), (1400.0, 300.0, 200.0, 200.0)]
    v = vv.verdict([m()] * 4, saut)
    assert v["verdict"] == "incertain" and "change de place" in v["motifs"][0]
    bouge = [(500.0 + 60 * i, 300.0, 200.0, 200.0) for i in range(5)]                              # il bouge : même visage
    assert vv.verdict([m()] * 5, bouge)["verdict"] == "valide"
    assert not vv.stable([BOITE, (500.0, 300.0, 450.0, 450.0)])                                    # taille qui double


def test_mesure_impossible_jamais_valide():
    sans = {"zoom": None, "geometrie": None, "main": None, "reperes": None, "bouche": None}
    v = vv.verdict([sans] * 5, [BOITE] * 5)
    assert v["verdict"] == "incertain" and "vérification incomplète" in v["motifs"][0] and v["couvert"] is None
    v = vv.verdict([dict(m(), main=None)] * 5, [BOITE] * 5)                                        # modèle des mains absent
    assert v["verdict"] == "incertain" and "détection des mains non mesuré" in v["motifs"][0]
    assert vv.verdict([], [], 5)["verdict"] == "rejete"


def test_geometrie_des_reperes():
    boite = (100.0, 100.0, 100.0, 100.0)
    assert vv.geometrie([(80, 85), (120, 85), (100, 105), (100, 125)], boite) is True
    assert vv.geometrie([(80, 85), (120, 85), (100, 105), (100, 125), (60, 90), (140, 90)], boite) is True
    assert vv.geometrie([(80, 85), (120, 85), (100, 70), (100, 125)], boite) is False              # nez au-dessus des yeux
    assert vv.geometrie([(80, 85), (120, 85), (100, 105), (100, 100)], boite) is False             # bouche au-dessus du nez
    assert vv.geometrie([(98, 85), (102, 85), (100, 105), (100, 125)], boite) is False             # yeux collés
    assert vv.geometrie([(80, 60), (110, 130), (100, 105), (100, 125)], boite) is False            # ligne des yeux verticale
    assert vv.geometrie([(80, 85), (120, 85), (100, 105), (100, 190)], boite) is False             # bouche hors du visage
    assert vv.geometrie([], boite) is None
    penche = [(82, 80), (118, 95), (96, 108), (90, 126)]                                           # tête penchée de 20° : plausible
    assert vv.geometrie(penche, boite) is True


def test_bouche_qui_bouge():
    chante = vv.verdict([m(bouche=b) for b in (0.02, 0.2, 0.05, 0.25, 0.1)], [BOITE] * 5)
    assert vv.bouche_bouge(chante) is True
    assert vv.bouche_bouge(vv.verdict([m()] * 5, [BOITE] * 5)) is False
    assert vv.bouche_bouge(vv.verdict([m(reperes=False)] * 5, [BOITE] * 5)) is None               # bouche couverte : non mesurable
    assert vv.bouche_bouge(None) is None


# ---------------------------------------------------------------- mesures d'une image, puis d'une vidéo (détecteur factice)
class Detecteur:
    """« Visage » = carré presque blanc ; en GROS PLAN il n'est confirmé que s'il porte deux « yeux » sombres."""
    mp = True

    def __init__(self):
        self.faces, self.scores, self.reperes = {}, {}, {}

    def visages(self, img):
        import numpy as np
        self.faces, self.scores, self.reperes = {}, {}, {}
        ys, xs = np.where(img.min(axis=2) > 200)
        if len(ys) < 40:
            return []
        x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
        v = (float(x0 + x1) / 2, float(y0 + y1) / 2, float(x1 - x0 + 1), float(y1 - y0 + 1))
        dedans = img[y0:y1 + 1, x0:x1 + 1].max(axis=2) < 60
        if v[2] >= 100 and dedans.sum() < 20:                  # gros plan sans yeux : ce n'est pas un visage
            return []
        w, h = v[2], v[3]
        self.scores[v] = 0.8
        self.reperes[v] = [(v[0] - 0.2 * w, v[1] - 0.15 * h), (v[0] + 0.2 * w, v[1] - 0.15 * h), (v[0], v[1] + 0.05 * h), (v[0], v[1] + 0.25 * h)]
        return [v]


def image(yeux=True, x=300):
    import numpy as np
    img = np.full((360, 640, 3), 90, np.uint8)
    img[130:190, x - 30:x + 30] = 255
    if yeux:
        img[145:153, x - 18:x - 8] = 0
        img[145:153, x + 8:x + 18] = 0
    return img


def test_examiner_gros_plan_mains_reperes():
    pytest.importorskip("cv2")
    v = Detecteur().visages(image())[0]
    ver = vv.Verificateur(Detecteur(), mains=lambda z: [], reperes=lambda z: 0.1)
    r = ver.examiner(image(), v)
    assert r["zoom"] == 0.8 and r["geometrie"] is True and r["main"] == 0.0 and r["reperes"] is True and r["bouche"] == 0.1
    assert ver.examiner(image(yeux=False), v)["zoom"] == 0.0                                      # l'objet : rien en gros plan
    # une main sur la moitié basse du visage (le visage occupe le centre du gros plan)
    ver = vv.Verificateur(Detecteur(), mains=lambda z: [(0.2, 0.5, 0.8, 0.9)], reperes=lambda z: None)
    r = ver.examiner(image(), v)
    assert 0.4 <= r["main"] <= 0.6 and r["reperes"] is False and r["bouche"] is None
    ver = vv.Verificateur(Detecteur(), mains=None, reperes=None)                                   # modèles absents : non mesuré
    r = ver.examiner(image(), v)
    assert r["main"] is None and r["reperes"] is None and r["zoom"] == 0.8


def _video(chemin, images):
    cv2 = pytest.importorskip("cv2")
    w = cv2.VideoWriter(str(chemin), cv2.VideoWriter_fourcc(*"mp4v"), 25, (640, 360))
    for img in images:
        w.write(img)
    w.release()
    return chemin


def test_verifier_sur_une_video(tmp_path):
    ver = vv.Verificateur(Detecteur(), mains=lambda z: [], reperes=lambda z: 0.05)
    vrai = _video(tmp_path / "vrai.mp4", [image()] * 50)
    assert vv.verifier(vrai, 0.2, verificateur=ver)["verdict"] == "valide"
    objet = _video(tmp_path / "objet.mp4", [image(yeux=False)] * 50)
    r = vv.verifier(objet, 0.2, verificateur=ver)
    assert r["verdict"] == "rejete" and "non confirmé en gros plan (0 image(s) sur 5)" in r["motifs"][0]
    main = vv.Verificateur(Detecteur(), mains=lambda z: [(0.25, 0.3, 0.75, 0.8)], reperes=lambda z: None)
    r = vv.verifier(vrai, 0.2, verificateur=main)
    assert r["verdict"] == "rejete" and r["motifs"][0].startswith("visage caché par une main")
    court = _video(tmp_path / "court.mp4", [image()] * 8 + [image()[:, :, :] * 0 + 90] * 42)      # le visage disparaît après 0,3 s
    assert vv.verifier(court, 0.0, verificateur=ver)["verdict"] == "rejete"
    # le visage attendu est ailleurs dans l'image : ce candidat n'est pas confirmé
    assert vv.verifier(vrai, 0.2, attendu=1800.0, verificateur=ver)["verdict"] == "rejete"


# ---------------------------------------------------------------- dans le choix de l'ouverture
def analyse(duree=10.0, hauteur=300):
    vues, t = [], 0.0
    while t < duree:
        vues.append([round(t, 2), [960.0, 540.0, hauteur * 0.8, float(hauteur)], 1, 400.0, 120.0, 0.4])
        t += 0.25
    return {"version": ouverture.VERSION, "largeur": 1920, "hauteur": 1080, "duree": duree, "vues": vues}


def plan(nom):
    return {"nom": nom, "origine": "artiste", "duree": 10.0, "largeur": 1920, "hauteur": 1080}


def choisir(noms, verifier=None):
    return ouverture.choisir([plan(n) for n in noms], 1.5, lambda p: p["nom"], {n: analyse() for n in noms}, log=lambda *a: None,
                             verifier=verifier)


def test_choisir_ecarte_les_faux_visages():
    sans = choisir(["art_a.mp4", "art_b.mp4"])
    assert sans["nom"] == "art_a.mp4" and "verification" not in sans["ouverture"]                  # sans vérification : comme avant
    verdicts = {"art_a.mp4": {"verdict": "rejete", "motifs": ["non confirmé en gros plan"]}, "art_b.mp4": {"verdict": "valide", "motifs": []}}
    r = choisir(["art_a.mp4", "art_b.mp4"], lambda p, f: verdicts[p["nom"]])
    assert r["nom"] == "art_b.mp4" and r["ouverture"]["verification"]["verdict"] == "valide" and not r["ouverture"]["a_verifier"]
    assert r["ouverture"]["visages_rejetes"] >= 1
    assert choisir(["art_a.mp4"], lambda p, f: verdicts["art_a.mp4"]) is None                      # que des faux visages : aucune ouverture


def test_choisir_un_visage_incertain_n_est_jamais_une_ouverture_propre():
    inc = {"verdict": "incertain", "motifs": ["visage partiellement couvert"], "couvert": True}
    ok = {"verdict": "valide", "motifs": []}
    r = choisir(["art_a.mp4", "art_b.mp4"], lambda p, f: inc if p["nom"] == "art_a.mp4" else ok)
    assert r["nom"] == "art_b.mp4"                                                                  # le visage net passe devant
    r = choisir(["art_a.mp4"], lambda p, f: inc)
    o = r["ouverture"]
    assert o["a_verifier"] and o["epuisee"] and o["motif"].startswith("visage à confirmer : visage partiellement couvert")
    assert o["verification"]["couvert"] is True and o["identite"] == "a_confirmer"

    def casse(p, f):
        raise RuntimeError("modèle absent")
    r = choisir(["art_a.mp4"], casse)                                                               # vérification impossible : jamais « propre »
    assert r["ouverture"]["a_verifier"] and "impossible" in r["ouverture"]["motif"]
