"""Circuit réel (données fictives, action JS remplacée) : résultat enregistré, jamais sans l'environnement 2424."""
import json, subprocess, pytest
from musique import agence, commun, soumissions as S

LIEN = "https://www.tiktok.com/@test/video/7000000000000000009"

@pytest.fixture
def base(tmp_path, monkeypatch):
    d = tmp_path; jour = S.jour_fr(); now = commun.maintenant()
    w = lambda n, x: (d / n).write_text(json.dumps(x))
    w("clips.json", [{"id": "x", "code": "M9999"}])
    w("decisions.json", {"x": {"statut": "publie", "chaine": "@test", "campagne": "c", "lien_tiktok": LIEN}})
    w("campagnes.json", {"campagnes": {"c": {"statut": "REJOINTE", "statut_site": "en_cours", "date_fin": jour}}})
    w("publications_2424.json", {"publications": {}})
    w("soumissions_2424.json", {"demande": S.construire_demande(
        [{"code": "M9999", "campagne": "c", "lien": LIEN, "date_fin": jour}], jour, now)})
    monkeypatch.setattr(commun, "DATA", d)
    monkeypatch.setattr(commun, "reglages", lambda: {"auto_2424": {"actif": True, "dry_run": False}})
    monkeypatch.setattr(agence, "charger_commandes", lambda: [{"id": "k", "source": "studio", "par": "proprietaire",
        "action": "soumettre_2424", "le": now, "codes": ["M9999"], "selection": {"M9999": ["c", LIEN]}}])
    monkeypatch.setenv("DRY_RUN", "false"); monkeypatch.setenv("SESSION_2424_RESEAU", "1")
    return d

def lire(d, n): return json.loads((d / n).read_text())

def action(d, statut, appels):
    def run(cmd, **k):
        appels.append(cmd)
        (d / "publications_2424.json").write_text(json.dumps({"publications": {LIEN: {"lien": LIEN, "campagne": "c", "statut": statut}}}))
        return subprocess.CompletedProcess(cmd, 0 if statut == "SOUMISE" else 1, "", "")
    return run

def test_succes_enregistre_et_jamais_rejoue(base, monkeypatch):
    appels = []; monkeypatch.setattr(subprocess, "run", action(base, "SOUMISE", appels))
    S.main(["appliquer", "--ecrire"])
    assert lire(base, "decisions.json")["x"]["soumission_2424"] == "SOUMISE"
    assert lire(base, "soumissions_2424.json")["demande"]["statut"] == "SOUMISE"
    assert S.main(["appliquer", "--ecrire"]) == 0          # lien déjà au registre : rien à soumettre, aucun nouvel envoi
    assert len(appels) == 1

def test_reponse_incertaine_jamais_soumise(base, monkeypatch):
    monkeypatch.setattr(subprocess, "run", action(base, "A_VERIFIER", []))
    S.main(["appliquer", "--ecrire"])
    assert "soumission_2424" not in lire(base, "decisions.json")["x"]
    f = lire(base, "soumissions_2424.json")
    assert f["demande"]["statut"] == "SOUMISE_PARTIEL"
    assert f["commandes_vues"] == ["k"]                     # clic peut-être fait : jamais de nouvel essai automatique


def test_echec_avant_envoi_reessaye_au_passage_suivant(base, monkeypatch):
    appels = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: appels.append(cmd) or subprocess.CompletedProcess(cmd, 1, "", "session expirée"))
    S.main(["appliquer", "--ecrire"])
    assert not lire(base, "soumissions_2424.json").get("commandes_vues")
    monkeypatch.setattr(subprocess, "run", action(base, "SOUMISE", appels))
    S.main(["appliquer", "--ecrire"])
    S.main(["appliquer", "--ecrire"])
    f = lire(base, "soumissions_2424.json")
    assert len(appels) == 2 and f["demande"]["statut"] == "SOUMISE" and f["commandes_vues"] == ["k"]


def test_lien_change_jamais_envoye(base, monkeypatch):
    d = lire(base, "decisions.json"); d["x"]["lien_tiktok"] = LIEN[:-1] + "8"
    (base / "decisions.json").write_text(json.dumps(d))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("envoi interdit"))
    assert S.main(["appliquer", "--ecrire"]) == 0


def lot2():
    jour, now = S.jour_fr(), commun.maintenant()
    items = [{"code": c, "campagne": "c", "lien": LIEN[:-1] + n, "date_fin": jour} for c, n in (("M1", "1"), ("M2", "2"))]
    camp = {"c": {"statut": "REJOINTE", "statut_site": "en_cours", "date_fin": jour}}
    cmd = lambda i, action, *codes: dict(id=i, source="studio", par="proprietaire", action=action, le=now, codes=list(codes),
                                         selection={x["code"]: ["c", x["lien"]] for x in items if x["code"] in codes})
    def passe(f, cmds, ok=True):
        envois = []
        r = S.appliquer(f, cmds, camp, jour, now, soumettre_un=lambda c, l: envois.append(l[-1]) or {"ok": ok})
        return r["fichier"], envois
    return {"demande": S.construire_demande(items, jour, now)}, cmd, passe


def test_decision_par_video():
    f, cmd, passe = lot2()
    un, deux = cmd("a", "soumettre_2424", "M1"), cmd("b", "soumettre_2424", "M2")
    r, envois = passe(f, [un, deux])                        # deux autorisations séparées : les deux partent
    assert envois == ["1", "2"] and r["demande"]["statut"] == "SOUMISE"
    assert passe(r, [un, deux])[1] == []
    r, envois = passe(f, [un, cmd("b", "refuser_soumission_2424", "M2")])      # refuser M2 ne touche pas M1
    assert envois == ["1"] and r["demande"]["statut"] == "SOUMISE_PARTIEL"
    r, envois = passe(f, [cmd("b", "refuser_soumission_2424", "M2")])          # M1 reste à décider
    assert envois == [] and r["demande"]["statut"] == "EN_ATTENTE"
    assert passe(r, [cmd("b", "refuser_soumission_2424", "M2"), un])[1] == ["1"]
    assert passe(f, [un, cmd("z", "refuser_soumission_2424", "M1")])[1] == []  # le refus postérieur l'emporte
    r, envois = passe(f, [cmd("t", "soumettre_2424", "M1", "M2")], ok=False)   # échec puis reprise de la même commande
    assert envois == ["1", "2"] and passe(r, [cmd("t", "soumettre_2424", "M1", "M2")])[1] == ["1", "2"]

def test_refuse_hors_environnement_2424(base, monkeypatch):
    monkeypatch.delenv("SESSION_2424_RESEAU")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("envoi interdit"))
    with pytest.raises(SystemExit, match="ENVIRONNEMENT_2424"): S.main(["appliquer", "--ecrire"])
