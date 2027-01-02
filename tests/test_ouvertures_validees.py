"""Ouvertures (01/01/2027) : bibliothèque des passages validés par le propriétaire, autre ouverture cherchée avant de le
solliciter, matière épuisée signalée, nombre d'ouvertures propres restantes. Données fictives : « art », « autre »."""
import json

import pytest

from musique import ouverture, ouvertures_validees as ov

H = "ffffffffffffffff"
Z = "0000000000000000"


def analyse(visages=1, hauteur=300, duree=10.0, face=0.4, nettete=400.0, trous=()):
    """Source 1920×1080 : un visage de `hauteur` px au milieu, toutes les 0,25 s (sauf pendant les `trous`)."""
    vues, t = [], 0.0
    while t < duree:
        vide = any(a <= t < b for a, b in trous)
        vues.append([round(t, 2), None, 0, 0.0, 60.0, 0.0] if vide else [round(t, 2), [960.0, 540.0, hauteur * 0.8, float(hauteur)], visages, nettete, 120.0, face])
        t += 0.25
    return {"version": ouverture.VERSION, "largeur": 1920, "hauteur": 1080, "duree": duree, "vues": vues}


def plan(nom, **k):
    return {"nom": nom, "origine": "artiste", "duree": 10.0, "largeur": 1920, "hauteur": 1080, **k}


def clip(code, source="art_a.mp4", t=2.0, **k):
    return {"id": code, "code": code, "artiste": "art", "titre_son": "T", "ouverture": {"exigee": True, "source": source, "visage": 0.3, "seul": True},
            "plans": [{"nom": source, "depart": t, "debut_source": t, "duree": 1.0}], "empreinte": {"debut": H}, **k}


def choisir(plans, an, **k):
    return ouverture.choisir(plans, 1.5, lambda p: p["nom"], an, log=lambda *a: None, **k)


# ---------------------------------------------------------------- autre ouverture avant de solliciter le propriétaire
def test_une_ouverture_propre_est_cherchee_partout_avant_une_incertaine():
    an = {"art_a.mp4": analyse(), "art_b.mp4": analyse(visages=2), "art_c.mp4": analyse()}
    prise = lambda f, t, c: H if f == "art_a.mp4" else Z  # noqa: E731 - toutes les images de A ressemblent à une vidéo déjà faite
    k = {"empreintes_interdites": [H], "empreinte": prise}
    # C a déjà ouvert une vidéo de ce son (autre moment) : relue quand les sources neuves n'ont rien de propre ET d'inédit
    r = choisir([plan("art_a.mp4"), plan("art_b.mp4"), plan("art_c.mp4")], an, interdits={"art_c.mp4": [0]}, **k)
    assert r["nom"] == "art_c.mp4" and r["ouverture"]["seul"] and "epuisee" not in r["ouverture"]
    assert r["ouverture"]["identite"] == "a_confirmer"            # propre, mais personne n'a dit que c'est l'artiste
    # rien de propre nulle part : la moins incertaine est rendue, et la fiche le DIT
    r = choisir([plan("art_a.mp4"), plan("art_b.mp4")], an, **k)
    o = r["ouverture"]
    assert r["nom"] == "art_b.mp4" and o["epuisee"] is True and o["a_verifier"] and not o["seul"]
    assert o["motif"].startswith("plus aucune ouverture propre et inédite")
    assert choisir([plan("art_a.mp4")], an, **k) is None           # première image toujours différente : jamais contournée


def test_toute_la_matiere_est_lue_quand_les_premieres_sources_sont_prises():
    noms = [f"art_{i:02d}.mp4" for i in range(9)]
    an = {n: analyse() for n in noms[:8]}                  # 8 sources propres déjà analysées, toutes déjà vues ailleurs
    lus = []

    def chemin(p):
        lus.append(p["nom"])
        return p["nom"]
    import musique.ouverture as o
    vrai, o.analyser = o.analyser, lambda f: analyse()
    try:
        r = o.choisir([plan(n) for n in noms], 1.5, chemin, an, empreintes_interdites=[H], log=lambda *a: None,
                      empreinte=lambda f, t, c: Z if f == "art_08.mp4" else H)
    finally:
        o.analyser = vrai
    assert r["nom"] == "art_08.mp4" and "epuisee" not in r["ouverture"]      # avant : jamais lue (6 sources suffisaient)


def test_passage_corrige_jamais_repris_et_passage_confirme_en_premier():
    an = {"art_a.mp4": analyse(), "art_b.mp4": analyse(hauteur=250)}
    plans = [plan("art_a.mp4"), plan("art_b.mp4")]
    assert choisir(plans, an)["nom"] == "art_a.mp4"
    assert choisir(plans, an, exclus={"art_a.mp4": [(-2.0, 12.0)]})["nom"] == "art_b.mp4"
    r = choisir(plans, an, seul_artiste=lambda p, t: p["nom"] == "art_b.mp4" and 4 <= t <= 6)
    assert r["nom"] == "art_b.mp4" and 4 <= r["depart"] <= 6
    assert r["ouverture"]["identite"] == "confirmee" and not r["ouverture"]["a_verifier"]
    # confirmé ne dispense pas de la règle « première image différente » (empreintes)
    r = choisir(plans, an, seul_artiste=lambda p, t: p["nom"] == "art_b.mp4", empreintes_interdites=[H],
                empreinte=lambda f, t, c: H if f == "art_b.mp4" else Z)
    assert r["nom"] == "art_a.mp4" and r["ouverture"]["identite"] == "a_confirmer"


def test_visage_trop_petit_passe_apres_un_visage_assez_grand():
    an = {"art_clip.mp4": analyse(hauteur=150), "art_b.mp4": analyse(hauteur=300)}       # 0,14 et 0,28 de la hauteur
    plans = [plan("art_clip.mp4", officiel=True), plan("art_b.mp4")]
    assert choisir(plans, an)["nom"] == "art_b.mp4"                 # le clip officiel ne suffit pas : visage trop petit
    seul = choisir(plans[:1], an)
    assert seul["ouverture"]["epuisee"] is True and seul["ouverture"]["visage"] < 0.2


def test_remesurer_une_fiche_ancienne():
    a = analyse(trous=[(0, 3)])
    assert ouverture.remesurer(a, 5.0, 1.0) == {"visage": 0.278, "gros_plan": True, "seul": True, "net": True, "de_face": True}
    assert ouverture.remesurer(analyse(face=0.1), 5.0, 1.0)["net"] is False           # de profil
    assert ouverture.remesurer(analyse(visages=2), 5.0, 1.0)["seul"] is False
    assert ouverture.remesurer(a, 1.0, 1.0) is None                                   # aucun visage à cet instant
    assert ouverture.remesurer(analyse(nettete=20.0), 5.0, 1.0) is None               # flou : jamais une ouverture
    assert ouverture.remesurer(dict(a, version=0), 5.0, 1.0) is None                  # analyse du détecteur de secours


def test_controle_export_mesure_la_premiere_image(tmp_path):
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")

    class Detecteur:
        def visages(self, img):
            self.faces = {}
            ys, xs = np.where(img.max(axis=2) > 200)
            if len(ys) < 50:
                return []
            v = (float(xs.mean()), float(ys.mean()), float(np.ptp(xs)), float(np.ptp(ys)))
            self.faces[v] = 0.4
            return [v]
    img = np.full((640, 360, 3), 40, np.uint8)
    img[200:360, 120:240] = 255
    w = cv2.VideoWriter(str(tmp_path / "v.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 25, (360, 640))
    for _ in range(60):
        w.write(img)
    w.release()
    r = ouverture.controler_export(tmp_path / "v.mp4", Detecteur())
    assert r["visage_debut"] and r["premiere"]["visages"] == 1 and r["premiere"]["de_face"] is True
    assert r["premiere"]["taille"] == r["tailles"][0] >= 0.2


def test_completer_une_fiche_ancienne_depuis_l_analyse_gardee():
    an = {"art_a.mp4": analyse(), "art_p.mp4": analyse(face=0.1)}
    c = clip("M1", t=5.0)
    c["ouverture"].update(visage=0.278)
    assert ouverture.completer(c, an) and c["ouverture"]["net"] is True and c["ouverture"]["net_relu"] == ouverture.VERSION
    assert not ouverture.completer(c, an)                                            # déjà notée : jamais réécrite
    profil = clip("M2", "art_p.mp4", 5.0)
    profil["ouverture"].update(visage=0.278)
    assert ouverture.completer(profil, an) and profil["ouverture"]["net"] is False   # de profil : reste refusée
    for autre in (clip("M3", t=5.0), clip("M4", "art_x.mp4", 5.0),                   # taille différente ; source jamais analysée
                  dict(clip("M5", t=5.0), ouverture_corrigee={"depuis_plan": 2})):   # miniature remplacée
        assert not ouverture.completer(autre, an) and "net" not in autre["ouverture"]


# ---------------------------------------------------------------- bibliothèque des passages validés
def test_seules_les_decisions_personnelles_entrent_dans_la_bibliotheque():
    clips = [clip("M1"), clip("M2", t=20.0), clip("M3", t=40.0), clip("M4", t=60.0), clip("M5", t=80.0), clip("M6", t=90.0)]
    dec = {"M1": {"statut": "approuve", "approuve_par": "proprietaire", "maj": "j1"},
           "M2": {"statut": "approuve", "approuve_par": "auto"},            # validation automatique : jamais une confirmation
           "M3": {"statut": "approuve", "approuve_par": "exception"},
           "M4": {"statut": "publie", "approuve_par": "auto"},
           "M5": {"ouverture_ok": True},
           "M6": {"statut": "publie"}}                                       # validée à la main puis publiée
    b = ov.vide()
    journal = ov.mettre_a_jour(b, clips, dec, "t1")
    assert len(journal) == 3 and ov.confirmes(b, "art") == {"art_a.mp4": [(2.0, 3.0), (80.0, 81.0), (90.0, 91.0)]}
    assert ov.mettre_a_jour(b, clips, dec, "t2") == []                       # rien de neuf : rien n'est réécrit
    assert b["artistes"]["art"]["passages"][0]["empreinte"] == H
    # DURABLE : la vidéo d'origine supprimée, remplacée, ou sa décision effacée → le passage reste confirmé
    assert ov.mettre_a_jour(b, [dict(clips[0], remplacee_par="M9")], {}, "t3") == []
    assert ov.mettre_a_jour(b, [], {}, "t3") == [] and len(ov.confirmes(b, "art")["art_a.mp4"]) == 3
    assert ov.etat_passage(b, "art", "art_a.mp4#2", 3.5) == "valide" and ov.etat_passage(b, "art", "art_a.mp4", 30.0) == ""
    assert ov.confirmes(b, "autre") == {}


def test_corrections_du_proprietaire():
    oui, non = ov.correction, lambda d: ov.correction(d) == ""  # noqa: E731
    assert oui({"statut": "rejete", "raison_texte": "Ce n'est pas l'artiste sur la première image"})
    assert oui({"opposition": True, "raison_texte": "le debut de la video doit commence avec un extrait ou on voit l’artiste"})
    assert oui({"statut": "rejete", "raison_tags": ["Mauvaise personne"]})
    assert oui({"a_refaire": {"consignes": "L'artiste n'est pas au début", "par": "proprietaire"}})
    assert oui({"ouverture_refusee": True}) == "première image refusée"
    assert non({"statut": "rejete", "raison_texte": "Paroles fausses"})
    assert non({"statut": "rejete", "raison_tags": ["Image floue", "Rythme des coupes"]})
    assert non({"a_refaire": {"consignes": "ce n'est pas l'artiste", "par": "auto"}})       # demande du moteur, pas du propriétaire
    assert non({"raison_texte": "ce n'est pas l'artiste"})                                  # texte sans refus : pas une décision
    assert non({}) and non(None)


def test_une_correction_passe_avant_une_validation():
    b = ov.vide()
    ov.mettre_a_jour(b, [clip("M1")], {"M1": {"statut": "approuve", "approuve_par": "proprietaire"}}, "t1")
    # le même passage (autre vidéo, 1 s plus loin) est refusé : « ce n'est pas l'artiste »
    refus = {"M2": {"statut": "rejete", "raison_texte": "ce n'est pas l'artiste"}}
    assert ov.mettre_a_jour(b, [clip("M1"), clip("M2", t=3.0)], refus, "t2") == ["M2 : passage exclu"]
    assert ov.confirmes(b, "art") == {} and ov.etat_passage(b, "art", "art_a.mp4", 2.5) == "exclu"
    assert ov.exclus(b, "art") == {"art_a.mp4": [(1.0, 6.0)]}
    # la vidéo d'abord validée puis corrigée : le passage change d'état, l'ancien reste dans l'historique
    b = ov.vide()
    ov.mettre_a_jour(b, [clip("M1")], {"M1": {"statut": "approuve"}}, "t1")
    ov.mettre_a_jour(b, [clip("M1")], {"M1": {"statut": "rejete", "raison_texte": "pas l'artiste"}}, "t2")
    e = b["artistes"]["art"]["passages"][0]
    assert e["etat"] == "exclu" and e["historique"] == [{"etat": "valide", "le": "t1", "motif": ""}]
    # une simple validation ne lève pas une correction ; une confirmation explicite de l'ouverture, oui
    ov.mettre_a_jour(b, [clip("M1")], {"M1": {"statut": "approuve"}}, "t3")
    assert e["etat"] == "exclu"
    ov.mettre_a_jour(b, [clip("M1")], {"M1": {"ouverture_ok": True}}, "t4")
    assert e["etat"] == "valide" and len(e["historique"]) == 2


def test_fiche_qui_ne_dit_pas_surement_la_premiere_image():
    assert ov.passage(clip("M1")) == ("art_a.mp4", 2.0, 3.0)
    assert ov.passage(clip("M1", ouverture_corrigee={"depuis_plan": 2})) is None        # miniature remplacée après coup
    assert ov.passage({"ouverture": {"source": "art_a.mp4"}, "plans": [{"nom": "art_b.mp4", "depart": 1}]}) is None
    assert ov.passage({"plans": [{"nom": "art_b.mp4"}]}) is None
    b = ov.vide()
    assert ov.mettre_a_jour(b, [clip("M1", ouverture_corrigee={"depuis_plan": 2})], {"M1": {"statut": "approuve"}}, "t") == []


def test_fichier_durable_et_fichier_abime(tmp_path, monkeypatch):
    monkeypatch.setattr(ov, "DATA", tmp_path)
    (tmp_path / "clips.json").write_text(json.dumps([clip("M1")]))
    (tmp_path / "decisions.json").write_text(json.dumps({"M1": {"statut": "approuve", "approuve_par": "proprietaire"}}))
    f = tmp_path / "ouvertures_validees.json"
    assert ov.synchroniser("t1", f) == ["M1 : passage valide"] and ov.synchroniser("t2", f) == []
    (tmp_path / "clips.json").write_text("[]")                               # vidéo supprimée : le passage reste
    assert ov.synchroniser("t3", f) == [] and ov.confirmes(ov.lire_biblio(f), "art") == {"art_a.mp4": [(2.0, 3.0)]}
    f.write_text("{ abîmé")
    assert ov.lire_biblio(f) == ov.vide()
    f.write_text("[1, 2]")
    assert ov.lire_biblio(f) == ov.vide()


# ---------------------------------------------------------------- ouvertures propres encore disponibles
def test_nombre_d_ouvertures_propres_restantes():
    an = {"art_a.mp4": analyse(), "art_b.mp4": analyse(visages=2), "art_petit.mp4": analyse(hauteur=150),
          "art_profil.mp4": analyse(face=0.1), "ar-t_c.mp4": analyse(duree=20.0), "autre_a.mp4": analyse(),
          "artiste_x.mp4": analyse(), "art_vieux.mp4": dict(analyse(), version=0)}
    r = ov.propres("art", an, [])
    assert r["sources"] == {"art_a.mp4": 2, "ar-t_c.mp4": 3} and r["propres"] == 5 and r["confirmees"] == 0
    assert r["analysees"] == 5 and r["ecartees"] == {"art_vieux.mp4": "analyse ancienne"}
    # une vidéo en vie s'ouvre déjà à 1 s sur A : la même scène (−2 s / +5 s) ne compte plus ; une vidéo écartée ne prend rien
    assert ov.propres("art", an, [clip("M1", t=1.0)])["sources"]["art_a.mp4"] == 1
    assert ov.propres("art", an, [clip("M1", t=1.0, ecartee=True)])["sources"]["art_a.mp4"] == 2
    assert ov.propres("art", an, [dict(clip("M1", t=1.0), artiste="autre")])["sources"]["art_a.mp4"] == 2
    b = ov.vide()
    ov.mettre_a_jour(b, [clip("M1", t=1.0)], {"M1": {"statut": "rejete", "raison_texte": "pas l'artiste"}}, "t")
    assert ov.propres("art", an, [], b)["sources"] == {"ar-t_c.mp4": 3, "art_a.mp4": 1}          # passage corrigé : retiré
    b = ov.vide()
    ov.mettre_a_jour(b, [clip("M1", t=0.0, remplacee_par="M2")], {"M1": {"statut": "approuve"}}, "t")
    assert ov.propres("art", an, [], b)["confirmees"] == 1                   # passage validé, vidéo d'origine remplacée : réutilisable
    # fichier où un autre artiste est connu (clip avec invité), seuil plus dur, qualité minimale
    prof = lambda nom: {"artistes": {"art", "autre"}} if nom == "art_a.mp4" else {"artistes": set()}  # noqa: E731
    r = ov.propres("art", an, [], profil=prof)
    assert "art_a.mp4" not in r["sources"] and r["ecartees"]["art_a.mp4"].startswith("autre artiste")
    assert ov.propres("art", an, [], visage_min=0.3)["propres"] == 0
    assert ov.propres("art", an, [], qmin=1440)["propres"] == 0
    assert ov.propres("autre", an, [])["propres"] == 2


def test_restantes_pour_le_chef_d_agence(tmp_path, monkeypatch):
    from musique import artistes_sources as src
    monkeypatch.setattr(ov, "DATA", tmp_path)
    monkeypatch.setattr(ov, "FICHIER", tmp_path / "ouvertures_validees.json")
    monkeypatch.setattr(src, "contexte", lambda *a, **k: (set(), {}, [clip("M1", t=1.0)], {}))
    assert ov.restantes("art") is None                                       # aucune analyse gardée : inconnu, pas « zéro »
    (tmp_path / "ouvertures_analyse.json").write_text(json.dumps({"art_a.mp4": analyse(), "art_b.mp4": analyse(visages=2)}))
    assert ov.restantes("art", "T", {"qualite_min_px": 720}) == 1
    assert ov.restantes("autre") is None
