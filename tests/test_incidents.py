"""Incidents du chef d'agence : écrits pour Studio, notifiés une fois (apparition, relance, résolution). Coupé par défaut."""
from datetime import timedelta

from musique import agence, chef, incidents
from test_chantier1 import A, B, T, camp, cfg, clip, passage

ON = {"chef": {"incidents": {"actif": True}}}
ROUGE = {"statut": None, "controle_auto": {"niveau": "rouge", "motifs": ["paroles transcrites à l'écoute, sans texte de référence"]}}
CHAMPS = {"type", "titre", "cause", "depuis", "consequences", "solutions", "gravite", "campagne", "codes"}


def monde(clips=(), dec=None, camps=None, c=None, sons=("a_morceau.mp3",)):
    c = c or cfg(**ON)
    camps = camps or {"c": camp()}
    p, d = passage(list(clips), dec or {}, camps, c=c, sons=sons)
    return c, p, camps, list(clips), d


def calc(m, suivi=None, now=T):
    c, p, camps, clips, d = m
    return incidents.calculer(c, p, camps, clips, d, suivi or {}, now)


def types(incs):
    return sorted(x["type"] for x in incs)


def test_coupe_par_defaut_rien_n_est_ecrit_ni_notifie():
    assert chef.regles(cfg())["incidents"]["actif"] is False
    c, p, camps, clips, d = monde(c=cfg(agence_pause=False, campagnes_en_pause=["c"]))
    etat = {"chef": {"maj": "x"}}
    assert incidents.appliquer(c, etat, p, camps, clips, d, T) is None
    assert etat == {"chef": {"maj": "x"}}
    assert incidents.lignes(c, {"incidents_suivi": {"k": {"resolu_le": T.isoformat(), "notifie": "urgent"}}}, T) == []


def test_format_lu_par_studio():
    incs, _ = calc(monde(c=cfg(campagnes_en_pause=["c"], **ON)))
    for x in incs:
        assert CHAMPS <= set(x) and x["gravite"] in ("urgent", "a_faire") and isinstance(x["solutions"], list) and x["solutions"]
        assert "compte" in x or "comptes" in x or x["campagne"]


def test_campagne_active_suspendue_avec_sa_date():
    c = cfg(campagnes_en_pause=["c"], campagnes_en_pause_depuis={"c": "2031-01-31T06:00:00+00:00"}, **ON)
    incs, suivi = calc(monde(c=c))
    x = next(i for i in incs if i["type"] == "campagne_suspendue")
    assert x["campagne"] == "c" and x["depuis"] == "2031-01-31T06:00:00+00:00" and x["gravite"] == "urgent"      # 25 h de pause
    assert "campagne_sans_publication" not in types(incs)                    # pas deux incidents pour la même campagne
    sans_date, _ = calc(monde(c=cfg(campagnes_en_pause=["c"], **ON)))
    y = next(i for i in sans_date if i["type"] == "campagne_suspendue")
    assert y["depuis"] == T.isoformat(timespec="seconds") and y["gravite"] == "a_faire"
    finie, _ = calc(monde(c=cfg(campagnes_en_pause=["c"], **ON), camps={"c": camp(statut="TERMINEE")}))
    assert "campagne_suspendue" not in types(finie)                          # une campagne terminée n'est pas un incident


def test_ressources_manquantes_et_fin_proche():
    incs, _ = calc(monde(sons=()))
    x = next(i for i in incs if i["type"] == "ressources_manquantes")
    assert x["campagne"] == "c" and "son" in x["cause"] and x["gravite"] == "a_faire"
    proche, _ = calc(monde(sons=(), camps={"c": camp(date_fin="2031-02-03")}))
    assert next(i for i in proche if i["type"] == "ressources_manquantes")["gravite"] == "urgent"


def test_paroles_par_morceau_avec_les_codes():
    clips = [clip(i + 1, A, debut=40.0 * i, paroles_a_verifier=True) for i in range(2)]
    incs, _ = calc(monde(clips, {x["id"]: dict(ROUGE) for x in clips}, c={**cfg(**ON), "validation_auto": {"actif": True}}))
    x = next(i for i in incs if i["type"] == "paroles_manquantes")
    assert x["codes"] == ["M0001", "M0002"] and x["comptes"] == [A] and x["campagne"] == "c"


def test_campagne_active_sans_publication_prevue():
    camps = {"c": camp(), "d": camp("ARTISTE - AUTRE")}
    m = monde([clip(1, A)], camps=camps, sons=("a_morceau.mp3", "a_autre.mp3"))
    incs, _ = calc(m)
    assert [i["campagne"] for i in incs if i["type"] == "campagne_sans_publication"] == ["d"]      # « c » a une vidéo au planning


def test_blocage_general_puis_compte_incapable():
    incs, _ = calc(monde(sons=()))                                            # aucun son : personne ne peut produire
    x = next(i for i in incs if i["type"] == "blocage_production")
    assert x["comptes"] == [A, B] and x["gravite"] == "urgent" and "compte_incapable" not in types(incs)
    c, p, camps, clips, d = monde()
    assert {j["compte"] for j in p["jobs"]} == {A, B}
    p["jobs"] = [j for j in p["jobs"] if j["compte"] == A]                    # B a un besoin, aucune commande, A produit
    incs, _ = incidents.calculer(c, p, camps, clips, d, {}, T)
    y = next(i for i in incs if i["type"] == "compte_incapable")
    assert y["compte"] == B and "blocage_production" not in types(incs)
    p["besoins"][B]["en_production"] = 2                                       # un montage tourne : pas un incident
    assert "compte_incapable" not in types(incidents.calculer(c, p, camps, clips, d, {}, T)[0])


def test_deficit_de_reserve_seulement_s_il_dure_avec_sa_duree():
    m = monde()
    incs, suivi = calc(m)
    assert "deficit_reserve" not in types(incs) and suivi[f"deficit_reserve:{A}"]["latent"] is True
    incs, suivi = calc(m, suivi, T + timedelta(hours=7))
    x = next(i for i in incs if i["type"] == "deficit_reserve" and i["compte"] == A)
    assert x["depuis"] == T.isoformat(timespec="seconds") and x["duree_heures"] == 7 and "depuis 7 h" in x["titre"]
    incs, _ = calc(m, suivi, T + timedelta(hours=60))
    assert "depuis 2 jours" in next(i for i in incs if i["type"] == "deficit_reserve" and i["compte"] == A)["titre"]


def test_notification_apparition_relance_resolution_sans_repetition():
    c = cfg(campagnes_en_pause=["c"], **ON)
    m = monde(c=c)
    etat = {}
    incidents.appliquer(c, etat, m[1], m[2], m[3], m[4], T)
    assert [x["type"] for x in etat["chef"]["incidents"]].count("campagne_suspendue") == 1
    l1 = incidents.lignes(c, etat, T)
    pause = [x for x in l1 if "en pause" in x]
    assert len(pause) == 1 and pause[0].startswith("🟠 À faire") and all(k in pause[0] for k in ("cause :", "depuis :", "conséquences :", "solutions :"))
    assert incidents.lignes(c, etat, T) == []                                  # rien de répété
    incidents.appliquer(c, etat, m[1], m[2], m[3], m[4], T + timedelta(hours=3))
    assert [x for x in incidents.lignes(c, etat, T + timedelta(hours=3)) if "en pause" in x] == []      # même gravité : silence
    incidents.appliquer(c, etat, m[1], m[2], m[3], m[4], T + timedelta(hours=25))
    l3 = [x for x in incidents.lignes(c, etat, T + timedelta(hours=25)) if "en pause" in x]
    assert len(l3) == 1 and l3[0].startswith("🔴 RELANCE")                     # l'urgence a augmenté : une relance
    assert incidents.lignes(c, etat, T + timedelta(hours=26)) == []
    c2 = cfg(**ON)
    m2 = monde(c=c2)
    incidents.appliquer(c2, etat, m2[1], m2[2], m2[3], m2[4], T + timedelta(hours=30))      # pause levée
    assert "campagne_suspendue" not in types(etat["chef"]["incidents"])
    l4 = [x for x in incidents.lignes(c2, etat, T + timedelta(hours=30)) if "en pause" in x]
    assert len(l4) == 1 and l4[0].startswith("✅ Résolu") and "30 h" in l4[0]
    assert not [x for x in incidents.lignes(c2, etat, T + timedelta(hours=31)) if "en pause" in x]
    assert "campagne_suspendue:c" not in etat["incidents_suivi"]


def test_incident_jamais_annonce_puis_disparu_aucune_confirmation():
    c = cfg(campagnes_en_pause=["c"], **ON)
    m, etat = monde(c=c), {}
    incidents.appliquer(c, etat, m[1], m[2], m[3], m[4], T)
    m2 = monde(c=cfg(**ON))
    incidents.appliquer(cfg(**ON), etat, m2[1], m2[2], m2[3], m2[4], T + timedelta(hours=1))
    assert not [x for x in incidents.lignes(cfg(**ON), etat, T + timedelta(hours=1)) if "en pause" in x]


def test_incident_revenu_apres_resolution_est_un_nouvel_incident():
    c = cfg(campagnes_en_pause=["c"], **ON)
    m = monde(c=c)
    suivi = {"campagne_suspendue:c": {"depuis": "2031-01-01T00:00:00+00:00", "notifie": "urgent", "resolu_le": "2031-01-20T00:00:00+00:00"}}
    incs, suivi = calc(m, suivi)
    x = next(i for i in incs if i["type"] == "campagne_suspendue")
    assert x["depuis"] == T.isoformat(timespec="seconds") and suivi["campagne_suspendue:c"]["notifie"] is None


def test_une_erreur_de_calcul_n_arrete_pas_le_chef(capsys):
    etat = {}
    assert incidents.appliquer(cfg(**ON), etat, {"besoins": None, "jobs": 3}, {"c": camp()}, [], {}, T) is None
    assert etat == {}


def test_branche_dans_la_notification_existante(monkeypatch):
    c = cfg(campagnes_en_pause=["c"], **ON)
    m, etat = monde(c=c), {}
    incidents.appliquer(c, etat, m[1], m[2], m[3], m[4], T)
    from musique import commun
    monkeypatch.setattr(commun, "reglages", lambda: c)
    monkeypatch.setattr(commun, "lire", lambda f, d=None: d)
    texte = agence.alertes([], {}, m[2], etat, T)
    assert "campagne active en pause" in texte
    assert "campagne active en pause" not in agence.alertes([], {}, m[2], etat, T)       # une seule fois
    monkeypatch.setattr(commun, "reglages", lambda: cfg())
    etat2 = {}
    assert agence.alertes([], {}, m[2], etat2, T) == "" and "incidents_suivi" not in etat2      # coupé : notification inchangée
