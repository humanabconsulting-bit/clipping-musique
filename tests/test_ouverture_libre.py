"""Mode base : ouverture indépendante du passage (run._ouverture_libre, réglage cadrage_intelligent.ouverture_libre) et
préparation du suivi (run._suivi_cadrage). Analyses factices, aucun fichier vidéo lu. Fichier fictif : « art_clip.mp4 »."""
from musique import ouverture, run

NOM = "art_clip.mp4"
OK = {"verdict": "valide", "motifs": [], "couvert": False, "mesures": {"bouche": [0.01, 0.02]}}


def analyse(scenes, duree=60.0):
    """scenes : [(début, fin, x, hauteur du visage, de face)] ; une vue toutes les 0,25 s."""
    vues, t = [], 0.0
    while t < duree:
        s = next((s for s in scenes if s[0] <= t < s[1]), None)
        vues.append([round(t, 2), [float(s[2]), 500.0, s[3] * 0.8, float(s[3])], 1, 400.0, 120.0, s[4]] if s
                    else [round(t, 2), None, 0, 0.0, 60.0, 0.0])
        t += 0.25
    return {"version": ouverture.VERSION, "largeur": 1920, "hauteur": 1080, "duree": duree, "vues": vues}


def choix_base(debut=30.0):
    p = {"nom": NOM, "chemin": "/inexistant/" + NOM, "origine": "base", "duree": 60.0}
    return [{"nom": NOM, "plan": p, "depart": debut + a, "duree": 2.0, "origine": "base"} for a in (0.0, 2.0, 4.0)]


def libre(a, c=None, verifier=None, dedans=None, corriges=None, debut=30.0):
    c = c if c is not None else {}
    journal = []
    r = run._ouverture_libre(c, choix_base(debut), 2.0, {NOM: a}, dedans or {}, corriges or {}, lambda p, t: False, [], [], verifier, 0.2,
                             lambda m, n="info": journal.append(m))
    return r, c, journal


def test_visage_absent_au_debut_du_passage_le_premier_plan_vient_d_ailleurs():
    a = analyse([(10.0, 16.0, 440, 320, 0.4)])                     # l'artiste se voit bien à 10 s ; rien au début du passage (30 s)
    r, c, journal = libre(a, verifier=lambda p, f: OK)
    assert r[0]["origine"] == "base" and r[0]["ouverture_libre"] and 10.0 <= r[0]["depart"] <= 14.0 and r[0]["duree"] == 2.0
    assert r[0]["plan"]["centre_visage"] == round(440 / 1920, 3)   # cadré sur le visage, à gauche
    assert [x["depart"] for x in r[1:]] == [32.0, 34.0]            # le montage rejoint ensuite les images du passage
    o = c["ouverture"]
    assert o["libre"] == "autre_moment" and o["source"] == NOM and o["exigee"] and o["identite"] == "a_confirmer"
    assert o["verification"]["verdict"] == "valide" and any("1er plan pris à" in m for m in journal)


def test_jamais_un_moment_deja_montre_ni_refuse():
    a = analyse([(31.0, 36.0, 960, 320, 0.4)])                     # le seul visage est DANS le passage, montré plus loin
    r, c, _ = libre(a, verifier=lambda p, f: OK)
    assert r is None and "ouverture" not in c
    a = analyse([(10.0, 16.0, 440, 320, 0.4), (45.0, 50.0, 960, 320, 0.4)])
    r, _, _ = libre(a, verifier=lambda p, f: OK, corriges={NOM: [(8.0, 18.0)]})          # passage refusé par le propriétaire
    assert 45.0 <= r[0]["depart"] <= 48.0
    r, _, _ = libre(a, verifier=lambda p, f: OK, dedans={NOM: [(40.0, 55.0)]})           # déjà la 1re image d'une autre vidéo
    assert 10.0 <= r[0]["depart"] <= 14.0


def test_faux_visage_ecarte():
    a = analyse([(10.0, 16.0, 440, 320, 0.4), (45.0, 50.0, 960, 320, 0.4)])
    objet = {"verdict": "rejete", "motifs": ["non confirmé en gros plan"]}
    r, c, _ = libre(a, verifier=lambda p, f: objet if f["depart"] < 20 else OK)
    assert 45.0 <= r[0]["depart"] <= 48.0 and c["ouverture"]["visages_rejetes"] >= 1


def test_debut_du_passage_garde_quand_le_visage_y_est_deja_propre():
    a = analyse([(10.0, 16.0, 440, 400, 0.4), (29.5, 36.0, 500, 320, 0.4)])
    r, c, journal = libre(a, verifier=lambda p, f: OK)
    assert r[0]["depart"] == 30.0 and "ouverture_libre" not in r[0] and r[0]["plan"]["centre_visage"] == round(500 / 1920, 3)
    assert c["ouverture"]["libre"] == "gardee_propre" and c["ouverture"]["identite"] == "fournie" and not c["ouverture"]["a_verifier"]
    assert any("visage déjà propre" in m for m in journal)


def test_debut_du_passage_garde_quand_l_artiste_chante_a_l_image():
    """Visage cadrable mais de profil (pas une ouverture « propre ») : gardé SEULEMENT si sa bouche bouge (synchro des lèvres)."""
    a = analyse([(10.0, 16.0, 440, 400, 0.4), (29.5, 36.0, 500, 320, 0.1)])
    chante = {"verdict": "valide", "motifs": [], "couvert": False, "mesures": {"bouche": [0.02, 0.3]}}
    r, c, journal = libre(a, verifier=lambda p, f: chante)
    assert r[0]["depart"] == 30.0 and c["ouverture"]["libre"] == "gardee_chant" and c["ouverture"]["a_verifier"]
    assert any("chante à l'image" in m for m in journal)
    # même visage, bouche immobile : une autre ouverture est prise
    r, c, _ = libre(a, verifier=lambda p, f: OK)
    assert 10.0 <= r[0]["depart"] <= 14.0 and c["ouverture"]["libre"] == "autre_moment"
    # bouche couverte (cagoule) : mouvement non mesurable → pas de synchro visible
    couvert = {"verdict": "incertain", "motifs": ["visage partiellement couvert"], "couvert": True, "mesures": {"bouche": None}}
    r, c, _ = libre(a, verifier=lambda p, f: couvert if f["depart"] >= 29 else OK)
    assert c["ouverture"]["libre"] == "autre_moment"
    # paroles minutées connues : personne ne chante pendant les 1,5 premières secondes → la bouche qui bouge ne suffit pas
    r, c, _ = libre(a, c={"paroles_mots": [[4.0, "mot"]]}, verifier=lambda p, f: chante if f["depart"] >= 29 else OK)
    assert c["ouverture"]["libre"] == "autre_moment"
    r, c, _ = libre(a, c={"paroles_mots": [[0.4, "mot"]]}, verifier=lambda p, f: chante)
    assert c["ouverture"]["libre"] == "gardee_chant"


def test_rien_de_mieux_dans_le_clip_suite_habituelle():
    r, c, journal = libre(analyse([]), verifier=lambda p, f: OK)
    assert r is None and c == {} and any("recherche habituelle" in m for m in journal)


def test_suivi_prepare_seulement_si_le_reglage_est_actif(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "DATA", tmp_path)
    choix = choix_base() + [{"nom": "x.mp4", "plan": {"nom": "x.mp4", "chemin": "/inexistant/x.mp4"}, "depart": 0, "duree": 2, "origine": "lifestyle",
                             "cadre": {"x": 0.1, "y": 0, "l": 0.3, "h": 0.9}}]
    assert run._suivi_cadrage(choix, {}, print) is None and all("suivi" not in x for x in choix)           # coupé : rien ne change
    assert run._suivi_cadrage(choix, {"cadrage_intelligent": {"actif": False, "ecritures": True}}, print) is None
    s = run._suivi_cadrage(choix, {"cadrage_intelligent": {"actif": True}}, print)
    assert s["reglage"]["actif"] and s["journal"] == [] and s["ecritures"] == {NOM: None, "x.mp4": None}
    assert all(x["suivi"] is s for x in choix[:3]) and "suivi" not in choix[3]                             # cadre déjà imposé : pas de suivi
    c = {}
    run._bilan_cadrage(c, None, print)
    assert c == {}
    s["journal"] += [{"source": NOM, "depart": 30.0, "duree": 4.0, "plans": 2, "suivis": 1, "part_visage": 0.5, "visage_conserve": 1.0,
                      "visage_conserve_centre": 0.0, "zoom_max": 1.12, "a_ecarter": [[1.0, 2.0, "texte incrusté : le retirer couperait le visage"]]},
                     {"source": "x.mp4", "depart": 0.0, "duree": 4.0, "plans": 1, "suivis": 0, "part_visage": 0.0, "visage_conserve": None,
                      "visage_conserve_centre": None, "zoom_max": 1.0, "a_ecarter": []},
                     {"source": "y.mp4", "depart": 0.0, "erreur": "ValueError: illisible"}]
    run._bilan_cadrage(c, s, lambda *a: None)
    assert c["cadrage_intelligent"] == {"segments": 2, "erreurs": 1, "part_visage": 0.25, "visage_conserve": 1.0, "visage_conserve_centre": 0.0,
                                        "zoom_max": 1.12, "a_ecarter": [{"source": NOM, "debut": 31.0, "fin": 32.0,
                                                                         "motif": "texte incrusté : le retirer couperait le visage"}]}
