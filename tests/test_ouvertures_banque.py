"""Banque d'ouvertures par artiste (musique/ouvertures_banque.py) : niveaux d'identité, décisions du propriétaire qui
survivent aux fusions, analyse incrémentale, commande « candidats ». Données fictives : artiste « art », fichier « art_a.mp4 »."""
import json

import pytest

from musique import ouverture
from musique import ouvertures_banque as ob

E1 = {"taille": 1000, "duree": 30.0, "largeur": 1920, "hauteur": 1080}
E2 = {"taille": 2222, "duree": 31.5, "largeur": 1920, "hauteur": 1080}
OK = {"verdict": "valide", "motifs": [], "couvert": False, "mesures": {}}
COUVERT = {"verdict": "incertain", "motifs": ["visage partiellement couvert ou tourné (cagoule, masque, lunettes, capuche…)"], "couvert": True}
OBJET = {"verdict": "rejete", "motifs": ["non confirmé en gros plan (0 image(s) sur 5)"], "couvert": None}


def analyse(scenes, duree=30.0):
    """scenes : [(début, fin, x du visage, hauteur du visage)] ; une vue toutes les 0,25 s."""
    vues, t = [], 0.0
    while t < duree:
        s = next((s for s in scenes if s[0] <= t < s[1]), None)
        vues.append([round(t, 2), [float(s[2]), 500.0, s[3] * 0.8, float(s[3])], 1, 400.0, 120.0, 0.4] if s
                    else [round(t, 2), None, 0, 0.0, 60.0, 0.0])
        t += 0.25
    return {"version": ouverture.VERSION, "largeur": 1920, "hauteur": 1080, "duree": duree, "vues": vues}


A3 = analyse([(2.0, 6.0, 440, 300), (12.0, 16.0, 960, 320), (22.0, 26.0, 1300, 260)])


def trouves(verdicts=None, a=A3, **k):
    verdicts = verdicts or {}
    return ob.candidats("art_a.mp4", a, verifier=lambda v, t, attendu, d: verdicts.get(int(t), OK), **k)


def banque_pleine():
    b = ob.vide()
    ob.fusionner(b, "art", "art_a.mp4", E1, trouves()["candidats"], "2027-01-01T10:00:00+00:00")
    return b


# ---------------------------------------------------------------- candidats
def test_candidats_un_par_scene_avec_qualite_et_compatibilite_verticale():
    r = trouves()
    c = r["candidats"]
    assert len(c) == 3 and r["rejetes"] == [] and r["analyse"]["avec_visage"] == 48
    assert sorted(int(x["debut"]) for x in c) == [2, 12, 22]
    gauche = next(x for x in c if int(x["debut"]) == 2)
    assert gauche["vertical"] == {"centre": round(440 / 1920, 3), "visage_conserve": True, "perdu_au_centre": True}
    assert next(x for x in c if int(x["debut"]) == 12)["vertical"]["perdu_au_centre"] is False
    assert set(gauche["qualite"]) == {"nettete", "taille", "lumiere", "gros_plan", "de_face", "seul", "net", "note"}
    assert gauche["qualite"]["nettete"] == 400.0 and gauche["qualite"]["lumiere"] == 120.0 and gauche["fin"] == gauche["debut"] + ob.DUREE
    assert gauche["ecritures"] == {"presentes": None, "retirables": None}                 # analyse des écritures inconnue
    assert gauche["id"] == ob.identifiant("art_a.mp4", gauche["debut"])


def test_une_detection_seule_n_est_jamais_une_identite_confirmee():
    r = trouves({2: COUVERT, 12: OBJET})
    assert {x["identite"] for x in r["candidats"] + r["rejetes"]} == {"probable"}
    assert [int(x["debut"]) for x in r["rejetes"]] == [12] and "gros plan" in r["rejetes"][0]["detection"]["motifs"][0]
    couvert = next(x for x in r["candidats"] if int(x["debut"]) == 2)
    assert couvert["detection"]["verdict"] == "incertain" and couvert["detection"]["couvert"] is True and couvert["identite"] == "probable"


def test_ecritures_presentes_et_retirables():
    bas = {"a_exclure": [{"debut": 0.0, "fin": 8.0, "zones": [{"x": 0.1, "y": 0.91, "l": 0.8, "h": 0.03}]},
                         {"debut": 10.0, "fin": 18.0, "zones": [{"x": 0.3, "y": 0.8, "l": 0.5, "h": 0.03}]}], "hors_cadre": []}
    c = {int(x["debut"]): x for x in trouves(ecritures=bas)["candidats"]}
    assert c[2]["ecritures"] == {"presentes": True, "retirables": True}
    assert c[12]["ecritures"] == {"presentes": True, "retirables": False} and any("agrandir" in m for m in c[12]["detection"]["motifs"])
    assert c[22]["ecritures"] == {"presentes": False, "retirables": None}


def test_verification_impossible_jamais_valide():
    def casse(*a):
        raise RuntimeError("modèle absent")
    r = ob.candidats("art_a.mp4", A3, verifier=casse)
    assert all(x["detection"]["verdict"] == "incertain" for x in r["candidats"]) and len(r["candidats"]) == 3


# ---------------------------------------------------------------- fusion et décisions
def test_fusion_tout_est_probable_et_les_rejetes_n_entrent_pas():
    b = ob.vide()
    j = ob.fusionner(b, "art", "art_a.mp4", E1, trouves({12: OBJET})["candidats"] + trouves({12: OBJET})["rejetes"], "2027-01-01T10:00:00+00:00")
    assert len(j) == 2 and ob.decompte(b, "art") == {"confirme": 0, "probable": 2, "refuse": 0}
    e = ob.passages(b, "art")[0]
    assert e["source"] == "art_a.mp4" and e["empreinte"] == E1 and e["decisions"] == [] and e["utilisations"] == []
    assert b["artistes"]["art"]["sources"]["art_a.mp4"]["analyse"] == {"version": ob.version_analyse(), "le": "2027-01-01T10:00:00+00:00", "candidats": 2}


def test_seul_le_proprietaire_confirme_ou_refuse():
    b = banque_pleine()
    ids = {int(e["debut"]): e["id"] for e in ob.passages(b, "art")}
    j = ob.appliquer_decisions(b, "art", [{"id": ids[2], "choix": "confirme"}], "2027-01-01T11:00:00+00:00", par="auto")
    assert "seule une décision du propriétaire" in j[0] and ob.decompte(b, "art")["confirme"] == 0
    j = ob.appliquer_decisions(b, "art", [{"id": ids[2], "choix": "confirme"}, {"id": ids[12], "choix": "refuse", "motif": "ce n'est pas lui"},
                                          {"id": "inconnu", "choix": "confirme"}, {"id": ids[22], "choix": "peut-être"}],
                               "2027-01-01T11:00:00+00:00")
    assert len(j) == 4 and "introuvable" in j[2] and "inconnu" in j[3]
    assert ob.decompte(b, "art") == {"confirme": 1, "probable": 1, "refuse": 1}
    # la confirmation vaut pour CE passage : les autres passages du même fichier restent probables
    assert [int(e["debut"]) for e in ob.passages(b, "art", "probable")] == [22]
    assert ob.confirmes(b, "art") == {"art_a.mp4": [(2.0, 2.0 + ob.DUREE)]}
    assert ob.refuses(b, "art") == {"art_a.mp4": [(12.0 - ob.MARGE, 12.0 + ob.DUREE + ob.MARGE)]}
    # par (source, début) aussi, et la dernière décision compte, l'historique reste
    ob.appliquer_decisions(b, "art", [{"source": "art_a.mp4", "debut": 2.1, "choix": "refuse"}], "2027-01-02T09:00:00+00:00")
    e = next(e for e in ob.passages(b, "art") if int(e["debut"]) == 2)
    assert ob.niveau(e) == "refuse" and [d["choix"] for d in e["decisions"]] == ["confirme", "refuse"] and e["identite"] == "refuse"


def test_une_mesure_ne_donne_jamais_confirme():
    b = banque_pleine()
    e = ob.passages(b, "art")[0]
    e["identite"] = "confirme"                                  # valeur écrite sans décision : ignorée
    assert ob.niveau(e) == "probable"
    e["decisions"] = [{"choix": "confirme", "le": "x", "par": "auto"}]
    assert ob.niveau(e) == "probable" and ob.reutilisables(b, "art") == []
    ob.fusionner(b, "art", "art_a.mp4", E1, trouves()["candidats"], "2027-01-03T10:00:00+00:00")
    assert e["identite"] == "probable"                          # remis d'aplomb à la fusion


def test_la_fusion_n_ecrase_jamais_une_decision_ni_les_utilisations():
    b = banque_pleine()
    ids = {int(e["debut"]): e["id"] for e in ob.passages(b, "art")}
    ob.appliquer_decisions(b, "art", [{"id": ids[2], "choix": "confirme"}, {"id": ids[12], "choix": "refuse"}], "2027-01-01T11:00:00+00:00")
    assert ob.noter_utilisation(b, "art", ids[2], "@compte_a", "2027-01-02", "M0001")
    # nouvelle synchronisation : mêmes passages remesurés (verdict différent), un passage de moins, même fichier
    neufs = trouves({2: COUVERT}, analyse([(2.0, 6.0, 440, 300), (12.0, 16.0, 960, 320)]))["candidats"]
    j = ob.fusionner(b, "art", "art_a.mp4", E1, neufs, "2027-01-05T10:00:00+00:00")
    assert j == []
    assert ob.decompte(b, "art") == {"confirme": 1, "probable": 1, "refuse": 1}
    e = next(e for e in ob.passages(b, "art") if int(e["debut"]) == 2)
    assert e["identite"] == "confirme" and len(e["decisions"]) == 1 and e["utilisations"] == [{"compte": "@compte_a", "le": "2027-01-02", "code": "M0001"}]
    assert e["detection"]["verdict"] == "incertain" and e["vu_le"] == "2027-01-05T10:00:00+00:00"      # seules les mesures changent
    assert len(ob.passages(b, "art")) == 3                       # le passage non retrouvé n'est pas retiré


def test_fichier_change_la_decision_est_a_reconfirmer():
    b = banque_pleine()
    ids = {int(e["debut"]): e["id"] for e in ob.passages(b, "art")}
    ob.appliquer_decisions(b, "art", [{"id": ids[2], "choix": "confirme"}, {"id": ids[12], "choix": "refuse"}], "2027-01-01T11:00:00+00:00")
    j = ob.fusionner(b, "art", "art_a.mp4", E2, trouves()["candidats"], "2027-01-09T10:00:00+00:00")
    assert sum("à reconfirmer" in x for x in j) == 2
    assert ob.decompte(b, "art") == {"confirme": 0, "probable": 3, "refuse": 0} and ob.reutilisables(b, "art") == [] and ob.refuses(b, "art") == {}
    e = next(e for e in ob.passages(b, "art") if int(e["debut"]) == 2)
    assert e["a_reconfirmer"] and [d["choix"] for d in e["decisions"]] == ["confirme"]              # l'historique reste
    assert ob.a_valider(b, "art")[0]["a_reconfirmer"]            # proposés en premier
    ob.appliquer_decisions(b, "art", [{"id": e["id"], "choix": "confirme"}], "2027-01-10T10:00:00+00:00")
    assert ob.niveau(e) == "confirme" and e["empreinte"] == E2 and "a_reconfirmer" not in e
    # un simple candidat de l'ancien fichier (jamais décidé) n'est plus proposé, mais reste dans le fichier
    assert sum(1 for x in b["artistes"]["art"]["passages"] if x.get("perime")) == 1


def test_analyse_incrementale():
    b = ob.vide()
    assert ob.a_analyser(b, "art", "art_a.mp4", E1)
    ob.fusionner(b, "art", "art_a.mp4", E1, trouves()["candidats"], "2027-01-01T10:00:00+00:00")
    assert not ob.a_analyser(b, "art", "art_a.mp4", dict(E1))    # même empreinte, même version : rien à refaire
    assert ob.a_analyser(b, "art", "art_a.mp4", E2)              # fichier changé
    assert ob.a_analyser(b, "art", "art_b.mp4", E1) and ob.a_analyser(b, "autre", "art_a.mp4", E1)
    b["artistes"]["art"]["sources"]["art_a.mp4"]["analyse"]["version"] = "0.0.0"
    assert ob.a_analyser(b, "art", "art_a.mp4", E1)              # règle d'analyse changée


def test_utilisations_et_reutilisation_des_passages_confirmes():
    b = banque_pleine()
    ids = {int(e["debut"]): e["id"] for e in ob.passages(b, "art")}
    ob.appliquer_decisions(b, "art", [{"id": ids[2], "choix": "confirme"}, {"id": ids[12], "choix": "confirme"}], "2027-01-01T11:00:00+00:00")
    assert not ob.noter_utilisation(b, "art", "inconnu", "@compte_a", "2027-01-02", "M0001")
    ob.noter_utilisation(b, "art", ids[2], "@compte_a", "2027-01-02", "M0001")
    ob.noter_utilisation(b, "art", ids[2], "@compte_a", "2027-01-02", "M0001")             # même vidéo : une seule fois
    ob.noter_utilisation(b, "art", ids[12], "@compte_b", "2027-01-03", "M0002")
    assert [len(e["utilisations"]) for e in ob.passages(b, "art", "confirme")] == [1, 1]
    assert [int(e["debut"]) for e in ob.reutilisables(b, "art", "@compte_a")] == [12, 2]      # le moins vu par ce compte d'abord
    assert [int(e["debut"]) for e in ob.reutilisables(b, "art", "@compte_b")] == [2, 12]
    assert [int(e["debut"]) for e in ob.a_valider(b, "art")] == [22]


def test_fichier_durable_absent_ou_abime(tmp_path):
    assert ob.lire_banque(tmp_path / "absent.json") == ob.vide()
    (tmp_path / "abime.json").write_text("{", encoding="utf-8")
    assert ob.lire_banque(tmp_path / "abime.json") == ob.vide()
    b = banque_pleine()
    (tmp_path / "b.json").write_text(json.dumps(b), encoding="utf-8")
    assert ob.decompte(ob.lire_banque(tmp_path / "b.json"), "art")["probable"] == 3


# ---------------------------------------------------------------- planche et commande
@pytest.fixture()
def video(tmp_path):
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    f = tmp_path / "art_a.mp4"
    w = cv2.VideoWriter(str(f), cv2.VideoWriter_fourcc(*"mp4v"), 10, (640, 360))
    for k in range(300):
        img = np.full((360, 640, 3), 50 + (k // 50) * 20, np.uint8)
        w.write(img)
    w.release()
    return f


def test_planche_et_apercus(video, tmp_path):
    cv2 = pytest.importorskip("cv2")
    r = ob.candidats(video, A3, verifier=lambda v, t, attendu, d: OBJET if int(t) == 12 else COUVERT if int(t) == 22 else OK)
    f = ob.planche(video, r, tmp_path / "s" / "planche.jpg", dossier_apercus=tmp_path / "s" / "apercus")
    img = cv2.imread(str(f))
    assert img is not None and img.shape[1] == 6 * 270 and img.shape[0] == 480 + 96
    for c in r["candidats"] + r["rejetes"]:
        assert c["apercu"] == f"apercus/{c['id']}.jpg" and (tmp_path / "s" / c["apercu"]).exists()
    assert cv2.imread(str(tmp_path / "s" / r["candidats"][0]["apercu"])).shape[:2] == (480, 270)
    assert ob.planche(video, {"candidats": [], "rejetes": []}, tmp_path / "vide.jpg") is None


def test_commande_candidats_puis_decider(video, tmp_path, monkeypatch, capsys):
    from musique import visage_verifie
    monkeypatch.setattr(ob, "FICHIER", tmp_path / "data" / "ouvertures_banque.json")
    monkeypatch.setattr(visage_verifie, "verifier", lambda v, t, attendu=None, verificateur=None, duree=1.0, images=5: OBJET if int(t) == 12 else OK)
    (tmp_path / "a.json").write_text(json.dumps(A3), encoding="utf-8")
    args = ["candidats", str(video), "--artiste", "art", "--sortie", str(tmp_path / "s"), "--analyse", str(tmp_path / "a.json")]
    assert ob.main(args) == 0
    r = json.loads((tmp_path / "s" / "candidats.json").read_text(encoding="utf-8"))
    assert len(r["candidats"]) == 2 and len(r["rejetes"]) == 1 and r["artiste"] == "art" and r["source"] == "art_a.mp4"
    assert (tmp_path / "s" / "planche.jpg").exists() and not ob.FICHIER.exists()                 # rien d'enregistré sans --enregistrer
    sortie = capsys.readouterr().out
    assert "2 probable(s)" in sortie and "1 rejetée(s)" in sortie and "art_a" not in sortie      # ni nom ni chemin dans le journal
    assert ob.main(args + ["--enregistrer"]) == 0
    b = ob.lire_banque()
    assert ob.decompte(b, "art") == {"confirme": 0, "probable": 2, "refuse": 0}
    assert ob.main(args + ["--enregistrer"]) == 0 and "rien à refaire" in capsys.readouterr().out       # analyse incrémentale
    lot = [{"id": e["id"], "choix": "confirme" if int(e["debut"]) == 2 else "refuse"} for e in ob.passages(b, "art")]
    (tmp_path / "lot.json").write_text(json.dumps(lot), encoding="utf-8")
    assert ob.main(["decider", str(tmp_path / "lot.json"), "--artiste", "art"]) == 0
    assert ob.decompte(ob.lire_banque(), "art") == {"confirme": 1, "probable": 0, "refuse": 1}
