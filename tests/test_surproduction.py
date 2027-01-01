"""01/01 : relancer le même morceau sur le même compte ne fait plus disparaître les vidéos en fabrication, et ce qui
reste à arriver est compté par piste (donc par compte), pas distribué dans l'ordre des pistes."""
from datetime import datetime, timedelta, timezone

from musique import agence, chef, production

T = datetime(2027, 1, 1, 17, 27, tzinfo=timezone.utc)
JOB = dict(campagne="X", nb=3, artiste="a", titre="Titre", compte="@A", projet=True, par_compte=True)


def arrivees(n, compte, quand=T + timedelta(minutes=43), depart=0):
    return [dict(code=f"M{depart + i}", artiste="a", titre_son="Titre", compte_cible=compte, traite_le=quand.isoformat())
            for i in range(n)]


def lot():
    ec = {}
    agence.noter_lancement(ec, dict(JOB, demande="d1"), T, 1)
    agence.noter_lancement(ec, dict(JOB, compte="@B", demande="d2"), T, 2)
    return ec


def test_relance_du_meme_morceau_sur_le_meme_compte_additionne():
    ec = lot()
    assert ec["X"]["nb"] == 6
    agence.noter_lancement(ec, dict(JOB, demande="d3"), T + timedelta(minutes=6), 3)
    p = ec["X"]["pistes"]["titre @A"]
    assert ec["X"]["nb"] == 9 and p["nb"] == 6                                   # avant : 6 et 3 (lancement écrasé)
    assert p["lance_le"] == T.isoformat(timespec="seconds")                      # le plus ancien est gardé
    assert p["run_ids"] == [1, 3] and p["demandes"] == ["d1", "d3"] and p["run_id"] == 3
    assert ec["X"]["pistes"]["titre @B"]["nb"] == 3 and "run_ids" not in ec["X"]["pistes"]["titre @B"]
    assert chef.en_production(ec, production.bilan_lancements(ec, []))[0] == {"@A": 6, "@B": 3}
    # les 3 premières vidéos de @A arrivent : 3 sont encore en fabrication pour @A (avant : 0)
    b = production.bilan_lancements(ec, arrivees(3, "@A"))
    assert (b["X"]["demande"], b["X"]["produit"], b["X"]["restant"]) == (9, 3, 6)
    assert chef.en_production(ec, b)[0] == {"@A": 3, "@B": 3}
    # la piste relancée reste comptée 3 h après son DERNIER lancement, pas après le premier
    actifs = agence.montages_actifs(ec, T + timedelta(hours=3, minutes=1))
    assert list(actifs["X"]["pistes"]) == ["titre @A"] and actifs["X"]["nb"] == 6
    assert agence.montages_actifs(ec, T + timedelta(hours=3, minutes=7)) == {}


def test_restant_par_piste_et_total_inchange():
    ec = lot()
    b = production.bilan_lancements(ec, arrivees(3, "@A"))
    assert (b["X"]["demande"], b["X"]["produit"], b["X"]["restant"]) == (6, 3, 3)    # total : anciens lecteurs intacts
    assert b["X"]["restant_pistes"] == {"titre @A": 0, "titre @B": 3}
    assert chef.en_production(ec, b)[0] == {"@A": 0, "@B": 3}                    # avant : {@A: 3, @B: 0}
    par_son = chef.en_production(ec, b)[1]
    assert sorted(par_son.values()) == [0, 3]
    # bilan sans détail par piste (anciens appelants, lancement sans piste) : même calcul qu'avant
    assert chef.en_production(ec, {"X": {"restant": 3}})[0] == {"@A": 3, "@B": 0}
    assert chef.en_production(ec, {})[0] == {"@A": 3, "@B": 3}
    simple = {"c": {"lance_le": T.isoformat(), "nb": 3, "artiste": "a", "titre": "Titre", "compte": "@A"}}
    assert production.bilan_lancements(simple, arrivees(1, "@A"))["c"] == {"demande": 3, "produit": 1, "restant": 2, "codes": ["M0"]}


def test_piste_relancee_attend_la_fin_de_tous_ses_passages():
    ec = lot()
    agence.noter_lancement(ec, dict(JOB), T + timedelta(minutes=6), 3)
    etats = {1: ("in_progress", None), 2: ("in_progress", None), 3: ("completed", "success")}
    assert agence.interrompus(ec, lambda r: etats[r], arrivees(3, "@A")) == []   # le 1er passage tourne encore : rien n'est retiré
    assert ec["X"]["pistes"]["titre @A"]["nb"] == 6
    etats[1] = ("completed", "failure")
    assert agence.interrompus(ec, lambda r: etats[r], arrivees(3, "@A")) == ["X/titre @A:failure"]
    assert list(ec["X"]["pistes"]) == ["titre @B"] and ec["X"]["nb"] == 3
