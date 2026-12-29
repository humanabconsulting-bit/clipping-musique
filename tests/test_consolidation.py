import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "outils"))
import consolider_branches as c  # noqa: E402


def fusion(main, *branches):
    r = {"conflits": [], "sensibles": [], "repris": []}
    return c.decisions(main, list(branches), r), r


def test_decision_recente_de_la_salle_reprise():
    res, r = fusion({"M1": {"statut": "en_attente", "maj_page": "2026-12-28T10:00Z"}},
                    {"M1": {"statut": "approuve", "maj_page": "2026-12-29T01:00Z", "raison_tags": []}})
    assert res["M1"]["statut"] == "approuve" and r["repris"]


def test_ancienne_validation_ne_change_rien():
    main = {"M1": {"statut": "publie", "maj_page": "2026-12-25T00:00Z"},
            "M2": {"statut": "remplace"}, "M3": {"statut": "rejete", "maj_page": "2026-12-28T00:00Z"}}
    res, r = fusion(main, {"M1": {"statut": "approuve", "maj_page": "2026-12-20T00:00Z"},
                           "M2": {"statut": "approuve"}, "M3": {"statut": "approuve", "maj_page": "2026-12-27T00:00Z"}})
    assert [res[k]["statut"] for k in ("M1", "M2", "M3")] == ["publie", "remplace", "rejete"]
    assert not r["sensibles"]


def test_refus_jamais_reactive():
    res, r = fusion({"M1": {"statut": "rejete", "maj_page": "2026-12-28T00:00Z"}},
                    {"M1": {"statut": "approuve", "maj_page": "2026-12-29T00:00Z"}})
    assert res["M1"]["statut"] == "rejete" and r["sensibles"] and res["M1"]["verification_requise"]
    from musique.publier import suspendue
    assert suspendue(res["M1"]) == "décision à vérifier"


def test_modification_suspend_la_version():
    from musique.publier import suspendue
    assert suspendue({"statut": "approuve", "a_refaire": {"fait": False}}) == "modification demandée"
    assert suspendue({"statut": "approuve", "a_refaire": {"fait": True}}) == ""


def test_publiee_et_opposition_figees():
    res, _ = fusion({"M1": {"statut": "publie"}, "M2": {"statut": "en_attente", "opposition": True}},
                    {"M1": {"statut": "rejete", "maj_page": "2027"}, "M2": {"statut": "approuve", "maj_page": "2027"}})
    assert res["M1"]["statut"] == "publie" and res["M2"]["statut"] == "en_attente"


def test_nouvelle_version_jamais_refaite():
    a = {"demande_le": "x", "fait": False, "consignes": "c"}
    res, _ = fusion({"M1": {"a_refaire": a}}, {"M1": {"a_refaire": {**a, "fait": True, "nouvelle_version": "M9"}}})
    assert res["M1"]["a_refaire"]["fait"] is True and res["M1"]["a_refaire"]["nouvelle_version"] == "M9"
    res, _ = fusion({"M1": {"a_refaire": {**a, "fait": True}}}, {"M1": {"a_refaire": a}})
    assert res["M1"]["a_refaire"]["fait"] is True


def test_soumission_et_lien_avancent_seulement():
    res, _ = fusion({"M1": {"soumission_2424": "SOUMISE", "lien_tiktok": "b", "lien_verifie_le": "2026-12-28"}},
                    {"M1": {"soumission_2424": "A_SOUMETTRE", "lien_tiktok": "a", "lien_verifie_le": "2026-12-24"}})
    assert res["M1"]["soumission_2424"] == "SOUMISE" and res["M1"]["lien_tiktok"] == "b"


def test_apercus_archives_pas_remis():
    main = {"M1": {"supprimes_29_12": {"video": "x"}}, "M2": {"video": "v2"}}
    res = c.union_dict(main, [{"M1": {"video": "x", "affiche": "y"}, "M3": {"video": "z"}}], [], "assets")
    assert "video" not in res["M1"] and "affiche" not in res["M1"] and res["M3"] == {"video": "z"}
    assert main["M2"] == {"video": "v2"}                  # main jamais modifié en mémoire


def test_commandes_du_studio_jamais_rejouees():
    res = c.agence({"commandes_appliquees": ["a"]}, [{"commandes_appliquees": ["b"]}])
    assert res["commandes_appliquees"] == ["a", "b"]


def test_jamais_refaite_deux_fois():
    from musique import agence
    clips = [{"id": "a", "code": "M1"}, {"id": "b", "code": "M2"}]
    dec = {"a": {"a_refaire": {"fait": False}}, "b": {"refait_depuis": "M1"}}
    assert agence.a_refaire(clips, dec) == []
    assert agence.a_refaire(clips, {"a": {"a_refaire": {"fait": False, "consignes": "x"}}}) == [{"code": "M1", "consignes": "x"}]
