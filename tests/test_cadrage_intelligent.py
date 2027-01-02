"""Recadrage vertical intelligent (musique/cadrage_intelligent.py) : vidéos de synthèse (un carré clair = « le visage »,
une bande jaune = « des sous-titres incrustés »), détecteur factice. Aucune vidéo réelle, aucun modèle téléchargé."""
import unittest

import pytest

from musique import cadrage_intelligent as ci

W, H = 1920, 1080
L = H * 9 / 16


def mesure(positions, duree=None, coupes=(), pas=1 / 6, taille=200.0, y=400.0):
    """positions : centre x du visage à chaque mesure (None = pas de visage)."""
    n = len(positions)
    return {"largeur": W, "hauteur": H, "duree": duree or n * pas, "temps": [round(i * pas, 3) for i in range(n)],
            "visages": [None if x is None else (float(x), y, taille, taille) for x in positions], "coupes": list(coupes)}


def dedans(plan, m):
    """Le visage mesuré est entier dans la fenêtre à chaque mesure."""
    for t, v in zip(m["temps"], m["visages"]):
        if v is None:
            continue
        x, p = ci.position(plan, t)
        if not (x <= v[0] - v[2] / 2 + 0.5 and v[0] + v[2] / 2 <= x + p["l"] + 0.5):
            return False
    return True


# ---------------------------------------------------------------- réglage
def test_coupe_par_defaut_et_reglage_invalide():
    assert ci.reglage({})["actif"] is False
    assert ci.reglage({"cadrage_intelligent": {"actif": "oui"}})["actif"] is False           # invalide = coupé
    r = ci.reglage({"cadrage_intelligent": {"ouverture_libre": True, "visage_strict": True}})
    assert not r["actif"] and not r["ouverture_libre"] and not r["visage_strict"] and not r["ecritures"]    # rien sans l'interrupteur
    r = ci.reglage({"cadrage_intelligent": {"actif": True, "zoom_max": 1.1, "inconnu": 3}})
    assert r["actif"] and r["ouverture_libre"] and r["visage_strict"] and r["zoom_max"] == 1.1 and "inconnu" not in r


def test_reglages_exemple_coupe():
    import json
    from pathlib import Path
    cfg = json.loads((Path(__file__).resolve().parent.parent / "config" / "reglages.exemple.json").read_text(encoding="utf-8"))
    assert cfg["cadrage_intelligent"]["actif"] is False
    assert {k for k in cfg["cadrage_intelligent"] if k != "note"} == set(ci.DEFAUT)
    assert all(cfg["cadrage_intelligent"][k] == v for k, v in ci.DEFAUT.items())


# ---------------------------------------------------------------- position : sujet suivi, sans tremblement
def test_visage_a_gauche_garde_dans_le_cadre_alors_que_le_centre_le_perd():
    m = mesure([440 + (3 if i % 2 else -3) for i in range(24)])           # 23 % de la largeur, léger tremblement du détecteur
    p = ci.planifier(m)
    assert ci.conserve_centre(m) == 0.0 and p["visage_conserve"] == 1.0 and dedans(p, m)
    xs = p["plans"][0]["x"]
    assert max(xs) - min(xs) == 0                      # zone morte : le tremblement de la mesure ne bouge pas la fenêtre
    assert abs(xs[0] + L / 2 - 440) < 10               # fenêtre centrée sur le visage dès la 1re image


def test_mouvement_lent_suivi_sans_a_coups():
    m = mesure([500 + 30 * i for i in range(36)])      # 180 px/s : sous la vitesse maximale (0,2 × 1920 = 384 px/s)
    p = ci.planifier(m)
    xs, ts = p["plans"][0]["x"], p["plans"][0]["temps"]
    pas = [b - a for a, b in zip(xs, xs[1:])]
    assert all(d >= -1e-6 for d in pas)                # jamais d'aller-retour
    assert max(pas) <= 0.2 * W * (ts[1] - ts[0]) + 1   # vitesse maximale respectée
    assert xs[-1] - xs[0] > 500 and dedans(p, m)       # le sujet est bien suivi


def test_sujet_rapide_le_visage_reste_dans_le_cadre():
    m = mesure([300 + 110 * i for i in range(14)])     # 660 px/s : plus vite que la vitesse maximale
    assert dedans(ci.planifier(m), m)                  # garder le visage passe avant la vitesse maximale


def test_reinitialisation_a_chaque_changement_de_plan():
    m = mesure([300] * 12 + [1500] * 12, coupes=[2.0])
    p = ci.planifier(m)
    assert len(p["plans"]) == 2 and dedans(p, m)
    avant, apres = ci.position(p, 1.999)[0], ci.position(p, 2.0)[0]
    assert abs(avant - (300 - L / 2)) < 5 and abs(apres - (1500 - L / 2)) < 5          # saut net, rien d'interpolé entre les plans
    assert ci.position(p, 1.9)[0] == avant and ci.position(p, 2.1)[0] == apres


def test_sans_visage_centre_ou_centre_connu():
    m = mesure([None] * 12)
    assert ci.planifier(m)["plans"][0]["x"][0] == round((W - L) / 2, 2)
    assert abs(ci.planifier(m, centre_defaut=0.25)["plans"][0]["x"][0] - (0.25 * W - L / 2)) < 0.01
    assert ci.planifier(m)["visage_conserve"] is None and ci.planifier(m)["part_visage"] == 0.0


def test_detection_isolee_ignoree():
    lots = [[(1600.0, 400.0, 150.0, 150.0)] if i == 5 else [] for i in range(12)]
    temps = [round(i / 6, 3) for i in range(12)]
    assert ci._suivre(temps, lots, [], 3) == [None] * 12
    tous = [[(1600.0, 400.0, 150.0, 150.0)]] * 12
    assert all(v is not None for v in ci._suivre(temps, tous, [], 3))
    # plan très court (2 mesures) : ses 2 mesures suffisent
    assert ci._suivre([0.0, 0.17, 0.33, 0.5], [tous[0]] * 2 + [[]] * 2, [0.3], 3)[:2] == [tous[0][0]] * 2


def test_visage_suivi_par_continuite_quand_plusieurs_personnes():
    a, b = (400.0, 400.0, 180.0, 180.0), (1500.0, 400.0, 200.0, 200.0)
    lots = [[a]] * 3 + [[a, b]] * 6                    # une 2e personne plus grande entre dans le champ : on reste sur la 1re
    assert ci._suivre([i / 6 for i in range(9)], lots, [], 3) == [a] * 9


def test_changements_de_plan_par_difference_d_images():
    diffs = [(i / 24, 2.0) for i in range(1, 48)]
    diffs[23] = (1.0, 60.0)
    assert ci.coupes_simples(diffs) == [1.0]
    assert ci.coupes_simples([(i / 24, 9.0) for i in range(1, 48)]) == []            # mouvement régulier : pas une coupe


# ---------------------------------------------------------------- écritures connues
SOUS_TITRES = [{"debut": 0.0, "fin": 4.0, "zones": [{"x": 0.35, "y": 0.91, "l": 0.3, "h": 0.03}]}]


def test_sous_titres_sortis_du_cadre_quand_le_visage_tient():
    m = mesure([900] * 12)
    p = ci.planifier(m, textes=SOUS_TITRES)["plans"][0]
    assert not p["a_ecarter"] and p["y"] == 0 and abs(p["h"] - 0.89 * H) < 1 and 1.0 < p["zoom"] <= 1.15
    assert abs(p["l"] - p["h"] * 9 / 16) < 0.01
    assert p["y"] + p["h"] < 0.91 * H                  # le texte est sous le cadre
    assert ci.planifier(m, {"ecritures": False}, SOUS_TITRES)["plans"][0]["h"] == H          # sous-réglage coupé : cadre entier


def test_jamais_le_visage_coupe_pour_enlever_un_texte():
    m = mesure([900] * 12, y=900.0)                    # visage en bas de l'image, sur la ligne des sous-titres
    p = ci.planifier(m, textes=SOUS_TITRES)
    assert p["plans"][0]["a_ecarter"] and "couperait le visage" in p["plans"][0]["motif"]
    assert p["plans"][0]["h"] == H and p["a_ecarter"][0][:2] == [0.0, 2.0]             # cadre entier gardé, passage signalé
    gros = mesure([900] * 12, taille=580.0)            # visage plus large que le cadre resserré
    assert ci.planifier(gros, textes=SOUS_TITRES)["plans"][0]["a_ecarter"]


def test_jamais_au_dela_du_zoom_maximal_ni_sous_la_definition_minimale():
    m = mesure([900] * 12)
    for y in (0.95, 0.9, 0.85, 0.8, 0.75, 0.72):
        for zmax in (1.05, 1.15, 1.3):
            p = ci.planifier(m, {"zoom_max": zmax}, [{"debut": 0, "fin": 2, "zones": [{"x": 0.4, "y": y, "l": 0.2, "h": 0.03}]}])["plans"][0]
            assert p["zoom"] <= zmax + 1e-9 and (p["a_ecarter"] or p["zoom"] > 1)
    p = ci.planifier(m, textes=[{"debut": 0, "fin": 2, "zones": [{"x": 0.4, "y": 0.78, "l": 0.2, "h": 0.03}]}])["plans"][0]
    assert p["a_ecarter"] and "agrandir" in p["motif"] and p["zoom"] == 1.0
    petit = dict(m, largeur=1280, hauteur=720, visages=[(600.0, 260.0, 130.0, 130.0)] * 12)
    p = ci.planifier(petit, textes=SOUS_TITRES)["plans"][0]
    assert p["a_ecarter"] and "px de haut" in p["motif"] and p["h"] == 720
    assert not ci.planifier(petit, {"hauteur_min_px": 600}, SOUS_TITRES)["plans"][0]["a_ecarter"]      # le minimum est réglable


def test_texte_hors_cadre_ignore_texte_au_milieu_signale_texte_sur_le_sujet_ignore():
    m = mesure([400] * 12)                             # fenêtre à gauche : 96 → 704 px
    loin = [{"debut": 0, "fin": 2, "zones": [{"x": 0.6, "y": 0.91, "l": 0.3, "h": 0.03}]}]
    assert ci.planifier(m, textes=loin)["plans"][0]["h"] == H and not ci.planifier(m, textes=loin)["a_ecarter"]
    milieu = [{"debut": 0, "fin": 2, "zones": [{"x": 0.1, "y": 0.7, "l": 0.2, "h": 0.04}]}]
    p = ci.planifier(m, textes=milieu)["plans"][0]
    assert p["a_ecarter"] and "milieu" in p["motif"]
    sur_lui = [{"debut": 0, "fin": 2, "zones": [{"x": 0.18, "y": 0.3, "l": 0.06, "h": 0.05}]}]       # logo sur le bonnet
    assert not ci.planifier(m, textes=sur_lui)["a_ecarter"]
    plus_tard = [{"debut": 5.0, "fin": 9.0, "zones": SOUS_TITRES[0]["zones"]}]
    assert ci.planifier(mesure([900] * 12), textes=plus_tard)["plans"][0]["h"] == H


def test_ecritures_gardees_mises_en_temps_relatifs():
    a = {"a_exclure": [{"debut": 10.0, "fin": 14.0, "zones": [{"x": 0.3, "y": 0.9, "l": 0.3, "h": 0.03}]},
                       {"debut": 30.0, "fin": 31.0, "zones": [{"x": 0.3, "y": 0.9, "l": 0.3, "h": 0.03}]}]}
    assert ci.textes_relatifs(a, 12.0, 5.0) == [{"debut": 0.0, "fin": 2.0, "zones": a["a_exclure"][0]["zones"]}]
    assert ci.textes_relatifs(None, 0, 5) == []


def test_une_taille_de_fenetre_par_suite_d_images():
    m = mesure([900] * 12 + [900] * 12, coupes=[2.0], y=400.0)
    m["visages"][12:] = [(900.0, 900.0, 200.0, 200.0)] * 12          # 2e plan : le texte ne peut pas sortir
    p = ci.planifier(m, textes=SOUS_TITRES)
    parts = ci.morceaux(p, 120, 30)
    assert [(a, b) for a, b, _ in parts] == [(0, 60), (60, 120)] and parts[0][2]["zoom"] > 1 and parts[1][2]["zoom"] == 1.0
    assert [(a, b) for a, b, _ in ci.morceaux(ci.planifier(m), 120, 30)] == [(0, 120)]              # même taille : un seul rendu


def test_plan_plus_long_que_la_source_pas_de_suivi(synth):
    """Le rendu reboucle une source trop courte : le suivi ne s'applique pas (recadrage habituel)."""
    assert ci.pour_segment(synth, 3.0, 3.0, _suivi(), None, 9 / 16, 640, 360) is None
    assert ci.pour_segment(synth, 0.0, 3.0, _suivi(), None, 9 / 16, 640, 360) is not None


# ---------------------------------------------------------------- rendu réel (ffmpeg) sur une vidéo de synthèse
class Detecteur:
    """Le « visage » est le carré presque blanc de l'image."""
    mp = True

    def visages(self, img):
        np = pytest.importorskip("numpy")
        self.faces = {}
        clair = img.min(axis=2) > 215
        clair[int(0.85 * img.shape[0]):] = False           # le bord des sous-titres, éclairci par le contrôle, n'est pas un visage
        ys, xs = np.where(clair)
        if len(ys) < 30:
            return []
        v = (float(xs.mean()), float(ys.mean()), float(np.ptp(xs) + 1), float(np.ptp(ys) + 1))
        self.faces[v] = 0.4
        return [v]


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    """640×360, 4 s à 24 i/s : plan 1 (fond bleu) visage À GAUCHE ; plan 2 (fond vert, à 2 s) visage à droite qui glisse.
    Sous-titres jaunes incrustés en bas pendant tout le plan 1."""
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    f = tmp_path_factory.mktemp("synth") / "source.mp4"
    w = cv2.VideoWriter(str(f), cv2.VideoWriter_fourcc(*"mp4v"), 24, (640, 360))
    for k in range(96):
        img = np.zeros((360, 640, 3), np.uint8)
        if k < 48:
            img[:] = (120, 60, 30)
            x = 110
            img[326:338, 100:410] = (0, 220, 255)                  # sous-titres (jaune), y ≈ 0,91
        else:
            img[:] = (40, 110, 40)
            x = 470 + (k - 48)
        img[120:180, x - 30:x + 30] = 255
        w.write(img)
    w.release()
    return f


def _images(video):
    cv2 = pytest.importorskip("cv2")
    cap, out = cv2.VideoCapture(str(video)), []
    while True:
        ok, img = cap.read()
        if not ok:
            break
        out.append(img)
    cap.release()
    return out


def _carre(img):
    """(x0, x1) du carré blanc dans l'image, None s'il n'y est pas."""
    import numpy as np
    ys, xs = np.where(img.min(axis=2) > 200)
    return (int(xs.min()), int(xs.max())) if len(xs) > 50 else None


def _jaune(img):
    import numpy as np
    b, g, r = img[..., 0].astype(int), img[..., 1].astype(int), img[..., 2].astype(int)
    return int(np.count_nonzero((r > 180) & (g > 150) & (b < 90)))


def _suivi(textes=None, **regl):
    return {"reglage": ci.reglage({"cadrage_intelligent": {"actif": True, "hauteur_min_px": 300, **regl}}), "detecteur": Detecteur(),
            "ecritures": {"source.mp4": textes}, "journal": []}


def test_rendu_le_visage_reste_dans_l_image_et_le_texte_sort(synth, tmp_path):
    from musique import montage_beat
    ecr = {"a_exclure": [{"debut": 0.0, "fin": 2.0, "zones": [{"x": 0.15, "y": 0.905, "l": 0.5, "h": 0.035}]}]}
    s = _suivi(ecr)
    f = montage_beat.rendre_segment(synth, 0.0, 96, tmp_path / "suivi.mp4", False, 1, None, 270, 480, suivi=s)
    imgs = _images(f)
    assert len(imgs) == 96 and imgs[0].shape[:2] == (480, 270)
    carres = [_carre(i) for i in imgs]
    assert all(c and c[0] > 2 and c[1] < 267 for c in carres)                   # visage entier sur TOUTES les images, dans les 2 plans
    assert max(_jaune(i) for i in imgs[:58]) == 0                               # sous-titres sortis du cadre, rien de masqué
    j = s["journal"][0]
    assert j["plans"] == 2 and j["visage_conserve"] == 1.0 and j["visage_conserve_centre"] == 0.0 and 1.0 < j["zoom_max"] <= 1.15
    assert j["a_ecarter"] == []
    # pas de tremblement : dans le plan 1 (visage immobile) le carré ne bouge pas d'un pixel
    assert len({c for c in carres[2:56]}) == 1
    # plan 2 : glissement continu (jamais plus de quelques pixels d'une image à la suivante, jamais de retour en arrière brusque)
    x2 = [c[0] for c in carres[62:]]
    assert max(abs(b - a) for a, b in zip(x2, x2[1:])) <= 6


def test_rendu_sans_suivi_inchange_le_visage_a_gauche_est_perdu(synth, tmp_path, monkeypatch):
    from musique import montage_beat
    f = montage_beat.rendre_segment(synth, 0.0, 60, tmp_path / "centre.mp4", False, 1, None, 270, 480)
    imgs = _images(f)
    assert len(imgs) == 60 and all(_carre(i) is None for i in imgs[:45])          # recadrage centré : visage hors de l'image
    assert max(_jaune(i) for i in imgs[:45]) > 0                                 # et les sous-titres restent
    # la commande ffmpeg d'avant, au caractère près, quand `suivi` est absent
    vus = []
    monkeypatch.setattr(montage_beat, "executer", lambda cmd: vus.append(cmd))
    montage_beat.rendre_segment(synth, 1.5, 30, tmp_path / "x.mp4", False, 1, 0.3, 270, 480)
    vf = vus[0][vus[0].index("-vf") + 1]
    assert vf == ("hqdn3d=1.5:1.5:4:4,scale=270:480:force_original_aspect_ratio=increase:flags=lanczos,"
                  "crop=270:480:'min(max(iw*0.300-135,0),iw-270)':'(ih-480)/2',unsharp=5:5:0.7:5:5:0.0,setsar=1,fps=30")
    vus.clear()
    coupe = {"reglage": ci.reglage({}), "journal": []}                           # réglage coupé : même commande
    montage_beat.rendre_segment(synth, 1.5, 30, tmp_path / "x.mp4", False, 1, 0.3, 270, 480, suivi=coupe)
    assert vus[0][vus[0].index("-vf") + 1] == vf and coupe["journal"] == []


def test_rendu_texte_impossible_a_sortir_signale_jamais_masque(synth, tmp_path):
    from musique import montage_beat
    ecr = {"a_exclure": [{"debut": 0.0, "fin": 2.0, "zones": [{"x": 0.15, "y": 0.905, "l": 0.5, "h": 0.035}]}]}
    s = _suivi(ecr, zoom_max=1.05)                                               # plafond trop bas pour sortir le texte
    f = montage_beat.rendre_segment(synth, 0.0, 48, tmp_path / "signale.mp4", False, 1, None, 270, 480, suivi=s)
    j = s["journal"][0]
    assert j["zoom_max"] == 1.0 and j["a_ecarter"] and "agrandir" in j["a_ecarter"][0][2]
    assert all(_carre(i) for i in _images(f))                                    # le visage est gardé, le cadre reste entier


def test_source_deja_verticale_ou_cadre_impose_pas_de_suivi(synth, tmp_path, monkeypatch):
    from musique import montage_beat
    assert ci.pour_segment(synth, 0, 1, _suivi(), None, 9 / 16, 360, 640) is None
    vus = []
    monkeypatch.setattr(montage_beat, "executer", lambda cmd: vus.append(cmd))
    s = _suivi()
    montage_beat.rendre_segment(synth, 0, 30, tmp_path / "c.mp4", False, 1, None, 270, 480,
                                cadre={"x": 0.1, "y": 0.0, "l": 0.5, "h": 0.89}, suivi=s)
    assert "sendcmd" not in vus[0][vus[0].index("-vf") + 1] and s["journal"] == []


def test_controle_du_fichier_final(synth, tmp_path):
    from musique import montage_beat
    s = _suivi()
    bon = montage_beat.rendre_segment(synth, 0.0, 96, tmp_path / "bon.mp4", False, 1, None, 270, 480, suivi=s)
    centre = montage_beat.rendre_segment(synth, 0.0, 96, tmp_path / "centre.mp4", False, 1, None, 270, 480)
    attendu = s["journal"][0]["part_visage"]
    assert attendu == 1.0
    a = ci.controler_export(bon, Detecteur(), attendu=attendu)
    b = ci.controler_export(centre, Detecteur(), attendu=attendu)
    assert a["ok"] and a["part_visage_entier"] == 1.0 and a["images"] >= 12
    assert not b["ok"] and b["part_visage_entier"] < 0.6                         # le recadrage centré perd le visage du plan 1
    assert "ok" not in ci.controler_export(bon, Detecteur())                     # sans attendu : mesure seule


def test_controle_export_general_avertit_si_visages_perdus(synth, tmp_path):
    from musique import controle_export, montage_beat
    centre = montage_beat.rendre_segment(synth, 0.0, 96, tmp_path / "centre.mp4", False, 1, None, 270, 480)
    r = controle_export.controler(centre, {"duree": 3.2, "cadrage_intelligent": {"part_visage": 1.0}}, detecteur=Detecteur())
    assert r["ok"] and r["cadrage"]["ok"] is False and any("visages perdus" in m for m in r["avertissements"])
    assert "cadrage" not in controle_export.controler(centre, {"duree": 3.2}, detecteur=Detecteur())      # réglage coupé : rien de plus


class PlansDeLaBaseATexte(unittest.TestCase):
    """Mode base : les plans dont le texte incrusté ne peut pas sortir du cadre reçoivent un extrait en priorité."""

    def test_reglage_coupe_aucun_plan(self):
        from pathlib import Path
        from musique import run
        for cfg in ({}, {"cadrage_intelligent": {"actif": False, "ecritures": True}}, {"cadrage_intelligent": {"actif": True}}):
            self.assertEqual(run._plans_base_a_texte({"debut": 0.0}, Path("absent.mp4"), [(0, 1, 1.0), (1, 2, 1.0)], cfg, lambda *a: None), set())

    def test_plans_signales_hors_premier(self):
        from pathlib import Path
        from unittest import mock
        from musique import cadrage_intelligent, run
        cfg = {"cadrage_intelligent": {"actif": True, "ecritures": True}}
        segs = [(0.0, 1.0, 1.0), (1.0, 2.0, 0.2), (2.0, 3.0, 0.9), (3.0, 4.0, 0.1)]
        vus = []

        def faux(source, depart, duree, suivi, centre, ratio, l, h):
            vus.append(depart)
            return {"a_ecarter": [[0, duree, "texte"]]} if depart in (10.0, 11.0, 13.0) else {"a_ecarter": []}
        with mock.patch.object(run, "_ecritures_base", return_value={"a_exclure": [{"debut": 0, "fin": 99, "zones": []}]}), \
                mock.patch.object(run.montage, "infos_video", return_value={"largeur": 1920, "hauteur": 1080}), \
                mock.patch.object(cadrage_intelligent, "pour_segment", side_effect=faux):
            self.assertEqual(run._plans_base_a_texte({"debut": 10.0}, Path("base.mp4"), segs, cfg, lambda *a: None), {1, 3})
        self.assertNotIn(10.0, vus)                     # le 1er plan relève de l'ouverture, pas de cette règle

    def test_mesure_impossible_montage_habituel(self):
        from pathlib import Path
        from unittest import mock
        from musique import run
        cfg = {"cadrage_intelligent": {"actif": True, "ecritures": True}}
        with mock.patch.object(run, "_ecritures_base", side_effect=OSError("x")):
            self.assertEqual(run._plans_base_a_texte({"debut": 0.0}, Path("base.mp4"), [(0, 1, 1.0), (1, 2, 1.0)], cfg, lambda *a: None), set())


class TexteDuBasAutorise(unittest.TestCase):
    """Autorisation du propriétaire, source par source : le texte incrusté du BAS reste, celui du milieu est toujours traité."""
    BAS = {"debut": 0.0, "fin": 2.0, "zones": [{"x": 0.35, "y": 0.91, "l": 0.3, "h": 0.03}]}
    MILIEU = {"debut": 0.0, "fin": 2.0, "zones": [{"x": 0.35, "y": 0.45, "l": 0.3, "h": 0.05}]}
    MIXTE = {"debut": 0.0, "fin": 2.0, "zones": [{"x": 0.35, "y": 0.91, "l": 0.3, "h": 0.03}, {"x": 0.2, "y": 0.4, "l": 0.2, "h": 0.1}]}

    def test_coupe_par_defaut(self):
        self.assertEqual(ci.reglage({"cadrage_intelligent": {"actif": True}})["textes_bas_autorises"], [])
        for regl in (None, {}, ci.reglage({}), {"textes_bas_autorises": "a.mp4"}, {"textes_bas_autorises": ["autre.mp4"]}):
            self.assertEqual(ci.textes_genants(regl, "a.mp4", [self.BAS, self.MILIEU]), [self.BAS, self.MILIEU])

    def test_source_autorisee_bas_garde_milieu_traite(self):
        regl = {"textes_bas_autorises": ["a.mp4"], "zone_basse": 0.75}
        self.assertEqual(ci.textes_genants(regl, "a.mp4", [self.BAS]), [])
        self.assertEqual(ci.textes_genants(regl, "a.mp4", [self.MILIEU]), [self.MILIEU])
        reste = ci.textes_genants(regl, "a.mp4", [self.MIXTE])
        self.assertEqual([z["y"] for z in reste[0]["zones"]], [0.4])

    def test_zone_basse_jamais_au_dessus_du_milieu(self):
        regl = {"textes_bas_autorises": ["a.mp4"], "zone_basse": 0.1}
        self.assertEqual(ci.textes_genants(regl, "a.mp4", [self.MILIEU]), [self.MILIEU])
        self.assertEqual(ci.textes_genants({"textes_bas_autorises": ["a.mp4"], "zone_basse": "x"}, "a.mp4", [self.BAS]), [self.BAS])
