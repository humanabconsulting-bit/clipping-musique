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
    with pytest.raises(SystemExit): S.main(["appliquer", "--ecrire"])   # lien déjà au registre : lot refusé
    assert len(appels) == 1

def test_reponse_incertaine_jamais_soumise(base, monkeypatch):
    monkeypatch.setattr(subprocess, "run", action(base, "A_VERIFIER", []))
    S.main(["appliquer", "--ecrire"])
    assert "soumission_2424" not in lire(base, "decisions.json")["x"]
    assert lire(base, "soumissions_2424.json")["demande"]["statut"] == "SOUMISE_PARTIEL"

def test_refuse_hors_environnement_2424(base, monkeypatch):
    monkeypatch.delenv("SESSION_2424_RESEAU")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("envoi interdit"))
    with pytest.raises(SystemExit, match="ENVIRONNEMENT_2424"): S.main(["appliquer", "--ecrire"])
