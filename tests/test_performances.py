"""Performances : dernier relevé, regroupements, revenus, conseils, branchement sur la stratégie (fictif)."""
from musique import performances as p, strategie

CLIPS = [{"id": f"M{i}", "artiste": "artistea", "titre_son": t, "debut": d, "fin": d + 30, "tags": st, "visuels": "banque"}
         for i, (t, d, st) in enumerate([("Colombe", 60, "nuit,ville"), ("Colombe", 61, "luxe,voiture"),
                                         ("Minuit (feat. ArtisteB)", 10, "nuit,ville"), ("Minuit", 40, "nuit,ville"),
                                         ("Etoile", 0, "studio,scene")])]
VUES = [10000, 8000, 1000, 600, 500]


def donnees():
    stats = {"releves": [{"le": "2026-12-20", "lien": "L0", "vues": 1}]}
    stats["releves"] += [{"le": "2026-12-22", "lien": f"L{i}", "vues": v, "likes": v // 10, "commentaires": 2,
                          "partages": 1} for i, v in enumerate(VUES)]
    pubs = {"publications": {f"L{i}": {"code": f"M{i}", "campagne": "c1"} for i in range(4)}}
    decisions = {"M4": {"lien_tiktok": "L4", "stats": {"retention": 0.4}}}
    camps = {"c1": {"remuneration": {"type": "vues", "montant": 0.5, "pour_vues": 1000}}}
    return CLIPS, decisions, stats, pubs, camps


def test_calcul_et_conseils():
    r = p.calculer(*donnees(), maintenant="x")
    assert r["videos"]["M0"]["vues"] == 10000 and r["videos"]["M0"]["revenu_estime"] == 5.0   # dernier relevé
    assert r["videos"]["M4"]["retention"] == 0.4 and r["videos"]["M4"]["revenu_estime"] == 0.0
    assert r["par_morceau"]["artistea/colombe"] == {"videos": 2, "vues_moyennes": 9000, "engagement_moyen": r["par_morceau"]["artistea/colombe"]["engagement_moyen"], "revenus": 9.0}
    assert r["par_morceau"]["artistea/minuit"]["videos"] == 2            # « (feat. …) » regroupé
    assert r["par_passage"]["artistea/minuit @ 10-40"]["videos"] == 1
    assert r["par_style"]["nuit,ville"]["videos"] == 3
    assert r["stats_titres"] == {"artistea": {"colombe": 9000, "minuit": 800}}
    assert r["conseils"]["artistea/colombe"].startswith("augmenter")
    assert r["conseils"]["artistea/minuit"].startswith("autre montage")  # deux passages déjà essayés
    assert r["conseils"]["artistea/etoile"].startswith("attendre")


def test_strategie_suit_les_performances():
    r = p.calculer(*donnees(), maintenant="x")
    ms = [{"titre": "colombe", "priorite": 60, "vues_moyennes": 9000}, {"titre": "minuit", "priorite": 60, "vues_moyennes": 800},
          {"titre": "lune", "priorite": 60, "vues_moyennes": 4900}]
    nb = {m["titre"]: m["nb"] for m in strategie.repartition(ms, 20, {})}
    assert nb["colombe"] == 4 and nb["minuit"] == 1 and r["stats_titres"]
