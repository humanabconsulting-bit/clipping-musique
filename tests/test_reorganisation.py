"""Planning dynamique (P03, 02/01/2027) : remplaçante prête d'abord, retrait prouvé, historique, jamais d'échange aveugle."""
from datetime import datetime, timedelta, timezone

import pytest

from musique import publier as P, strategie_prod

NOW = datetime(2027, 1, 2, 12, tzinfo=timezone.utc)
CAMPS = {"v": {"budget_restant": 300, "budget_total": 1000, "decouverte_le": "2026-12-01T00:00:00+00:00", "date_fin": "2027-02-01"},
         "n": {"budget_restant": 900, "budget_total": 1000, "decouverte_le": "2027-01-02T08:00:00+00:00", "date_fin": "2027-02-01"}}


@pytest.fixture
def monde(monkeypatch):
    q = NOW + timedelta(hours=30)
    clips = [{"code": "M1", "id": "a", "artiste": "x"}, {"code": "M2", "id": "b", "artiste": "x"}]
    dec = {"a": {"campagne": "v", "statut": "approuve", "chaine": "@a", "prevu_le": q.isoformat()}, "b": {"campagne": "n", "statut": "approuve"}}
    fichiers = {}
    vue = {"camps": CAMPS, "registre": {"M1": {}, "M2": {}}, "tableau": {
        "comptes": {"@a": {"ok": True, "pause": False}},
        "videos": {"M1": {"etat": "planifie", "compte": "@a"}, "M2": {"etat": "pret", "compte": "@a"}}}}
    monkeypatch.setattr(P.exploitation, "vue", lambda *a: vue)
    monkeypatch.setattr(P.exploitation, "creneaux", lambda k, now, h: [q + timedelta(hours=i) for i in (0, 24, 48)])
    monkeypatch.setattr(P.chef, "actif", lambda c: True)
    monkeypatch.setattr(P.agence, "regl", lambda *a: {"pause": False, "suspendus": []})
    monkeypatch.setattr(P.agence, "charger_commandes", lambda: [])
    monkeypatch.setattr(P.validation, "refus_envoi", lambda *a, **k: [])
    monkeypatch.setattr(P.controles, "publiable", lambda *a, **k: [])
    monkeypatch.setattr(P.registre, "du_jour", lambda *a, **k: [])
    monkeypatch.setattr(P, "artiste", lambda *a: {})
    monkeypatch.setattr(P, "lire", lambda f, v=None: {k: dict(x) for k, x in dec.items()} if f == P.DECISIONS else fichiers.get(f.name, v))
    monkeypatch.setattr(P, "ecrire", lambda f, x: fichiers.__setitem__(f.name, x))
    return clips, dec, vue, q, fichiers, monkeypatch


def cfg(mode, **k):
    return {"agence": {"strategie": {"actif": True, "reorganisation": mode, **k}}}


def test_coupe_ou_propose_ne_modifie_rien(monde):
    clips, dec, _, q, f, _mp = monde
    avant = {k: dict(x) for k, x in dec.items()}
    assert P.reorganiser(cfg("non"), clips, dec, NOW) == ([], False) and not f
    for _ in range(2):
        P.reorganiser(cfg("proposer"), clips, dec, NOW)
    assert dec == avant
    h = f["deplacements.json"]["historique"]
    assert len(h) == 1 and h[0]["etat"] == "propose" and "nouvelle campagne" in h[0]["motif"]      # pas répétée


def test_auto_planning_echange_et_compte_le_report(monde):
    clips, dec, _, q, f, _mp = monde
    P.reorganiser(cfg("auto"), clips, dec, NOW)
    assert datetime.fromisoformat(dec["b"]["prevu_le"]) == q and datetime.fromisoformat(dec["a"]["prevu_le"]) == q + timedelta(days=1)
    assert dec["a"]["deplacee"] == 1 and dec["a"]["campagne"] == "v" and dec["a"]["statut"] == "approuve"


def test_auto_buffer_passe_par_le_retrait_prouve(monde):
    clips, dec, vue, q, f, _mp = monde
    vue["tableau"]["videos"]["M1"]["etat"] = "buffer"
    appels = []

    def refuse(n, a):
        appels.append((n, a))
        raise SystemExit("retrait non prouvé")
    avant = {k: dict(x) for k, x in dec.items()}
    faits, reecrit = P.reorganiser(cfg("auto"), clips, dec, NOW, refuse)
    assert appels == [("M2", "M1")] and reecrit and faits[0]["etat"] == "refuse" and "non prouvé" in faits[0]["detail"] and dec == avant


def test_remplacante_non_conforme_jamais_proposee(monde):
    clips, dec, _, _q, f, mp = monde
    mp.setattr(P.controles, "publiable", lambda *a, **k: ["défaut"])
    assert P.reorganiser(cfg("auto"), clips, dec, NOW) == ([], False) and not f


@pytest.mark.parametrize("ag", [{"pause": True, "suspendus": []}, {"pause": False, "suspendus": ["publications"]}])
def test_arret_d_urgence(monde, ag):
    clips, dec, _, _q, f, mp = monde
    mp.setattr(P.agence, "regl", lambda *a: ag)
    assert P.reorganiser(cfg("auto"), clips, dec, NOW) == ([], False) and not f


def test_preferences_de_l_application():
    o = [{"action": "campagne_prioritaire", "cible": "c1", "valeur": True, "le": "1"}, {"action": "campagne_prioritaire", "cible": "c0", "valeur": False, "le": "2"},
         {"action": "verrouiller_creneau", "cible": "@a", "creneau": "2027-01-03T15:30", "valeur": True, "le": "3"},
         {"action": "verrouiller_creneau", "cible": "@a", "creneau": "demain", "valeur": True, "le": "4"}, {"action": "campagne_prioritaire", "cible": "c2", "valeur": "oui"}]
    assert strategie_prod.preferences(o, ["c0"], []) == (["c1"], ["@a|2027-01-03T15:30"])
    assert strategie_prod.preferences(o + [{"action": "campagne_prioritaire", "cible": "c1", "valeur": False, "le": "9"}], ["c0"], [])[0] == []
