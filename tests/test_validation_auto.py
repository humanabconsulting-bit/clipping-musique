"""Validation automatique (01/01/2027) : niveaux vert / orange / rouge, interrupteurs, priorité des décisions manuelles."""
import copy
from datetime import datetime, timezone

from musique import exploitation, validation

NOW = datetime(2027, 1, 2, 9, 0, tzinfo=timezone.utc)
CAMP = {"k1": {"statut_site": "en_cours", "statut": "REJOINTE", "date_fin": "2027-01-20", "budget_restant": 300.0}}
CFG = {"artistes": [{"cle": "art", "nom": "Art", "accord": True}], "agence": {"chef_v2": True},
       "chaines": [{"nom": "@a", "actif": True, "par_jour": 3, "heures": ["15:30", "18:30", "21:00"]}]}
ON = {**CFG, "validation_auto": {"actif": True}}


def clip(code="M0900", **plus):
    c = {"id": code, "code": code, "artiste": "art", "titre_son": "T", "duree": 32.0, "format": "1080x1920", "debut": 10.0, "fin": 42.0,
         "compte_cible": "@a", "texte": "tout", "controle_qualite": {"ok": True, "motifs": []}, "paroles_source": "paroles_verifiees",
         "paroles_a_verifier": False, "paroles_niveaux": {"elevee": 80, "moyenne": 0, "faible": 0, "incomprehensible": 0},
         "controle_paroles": {"etat": "ok", "anomalies": [], "mesures": {"accord": None}},
         "controle_export": {"ok": True, "motifs": [], "avertissements": [], "ecart_son": 0.0,
                             "paroles": {"regardes": 12, "visibles": 12, "premier_visible": True},
                             "chant": {"regardes": 14, "visibles": 14, "manquants": []},
                             "ouverture": {"visage_debut": True, "vues": 6}},
         "ouverture": {"exigee": True, "a_verifier": False, "source": "art_clip.mp4"},
         "video": {"type": "release", "tag": "clips", "nom": code + ".mp4"}}
    c.update(plus)
    return c


def orange(code="M0901", accord=0.78, **plus):
    return clip(code, **{"paroles_source": "bibliotheque", "paroles_a_verifier": True,
                         "paroles_niveaux": {"elevee": 80, "moyenne": 30, "faible": 0, "incomprehensible": 0},
                         "controle_paroles": {"etat": "ok", "anomalies": [], "mesures": {"accord": accord}}, **plus})


def niv(c, d=None, cfg=ON):
    return validation.niveau(c, d or {}, cfg, CAMP["k1"], "@a", jour="2027-01-02")


def tableau(cfg, clips, decisions):
    assets = {"clips": [c["video"]["nom"] for c in clips]}
    conn = {"@a": {"ok": True, "etat": "ok", "le": NOW.isoformat()}}
    return exploitation.tableau(cfg, clips, decisions, CAMP, {}, assets, conn, NOW)


def test_niveaux():
    assert niv(clip())["niveau"] == "vert"
    o = niv(orange())
    assert o["niveau"] == "orange" and "confiance moyenne" in o["avertissements"][0]
    assert niv(orange(accord=0.55))["niveau"] == "rouge"                      # synchronisation incertaine
    assert niv(orange(paroles_niveaux={"elevee": 80, "moyenne": 5, "faible": 2, "incomprehensible": 0}))["niveau"] == "rouge"
    assert niv(orange(paroles_source="whisper+voix_separee"))["niveau"] == "rouge"   # pas de texte de référence


def test_preuves_obligatoires():
    sans = clip()
    del sans["controle_export"]
    assert "contrôle du fichier exporté indisponible" in niv(sans)["motifs"]
    assert niv(clip(controle_qualite={}))["niveau"] == "rouge"
    peu = clip(controle_export={"ok": True, "paroles": {"regardes": 12, "visibles": 6, "premier_visible": True}})
    assert niv(peu)["niveau"] == "rouge"
    assert niv(clip(duree=52.0))["niveau"] == "rouge"
    assert niv(clip(ouverture={"exigee": True, "a_verifier": True, "motif": "artiste non confirmé"}))["niveau"] == "rouge"
    assert niv(clip(), cfg={**ON, "artistes": [{"cle": "art", "nom": "Art", "accord": False}]})["niveau"] == "rouge"
    assert validation.niveau(clip(), {}, ON, {**CAMP["k1"], "budget_restant": 0}, "@a", jour="2027-01-02")["niveau"] == "rouge"


def test_decision_manuelle_prioritaire():
    for d in ({"opposition": True}, {"statut": "rejete"}, {"statut": "bloque", "motif_blocage": "Gims visible"},
              {"verification_requise": "x"}, {"a_refaire": {"consignes": "x"}}, {"validation_personnelle": True}):
        assert niv(clip(), d)["niveau"] == "rouge", d
    clips, dec = [clip("M0900"), clip("M0902")], {"M0900": {"campagne": "k1", "statut": "rejete"},
                                                   "M0902": {"campagne": "k1", "statut": "approuve", "approuve_par": "proprietaire"}}
    avant = copy.deepcopy(dec)
    validation.passer(ON, clips, dec, CAMP, tableau(ON, clips, dec), "2027-01-02T09:00:00+00:00", {}, "2027-01-02")
    assert dec["M0900"]["statut"] == "rejete" and dec["M0902"] == avant["M0902"]       # ni réactivée, ni réécrite


def test_eteinte_rien_ne_change():
    clips, dec = [clip(), orange()], {"M0900": {"campagne": "k1"}, "M0901": {"campagne": "k1"}}
    t = tableau(CFG, clips, dec)
    assert t["videos"]["M0900"]["etat"] == "examiner" and t["videos"]["M0901"]["etat"] == "paroles"
    r = validation.passer(CFG, clips, dec, CAMP, t, "x", {}, "2027-01-02")
    assert not r["validees"] and all(d.get("statut") is None for d in dec.values())
    assert dec["M0900"]["controle_auto"]["niveau"] == "vert"                          # le niveau est noté, rien n'est validé


def test_allumee_puis_coupee():
    clips, dec = [clip(), orange(), orange("M0903", accord=0.5)], {k: {"campagne": "k1"} for k in ("M0900", "M0901", "M0903")}
    r = validation.passer(ON, clips, dec, CAMP, tableau(ON, clips, dec), "2027-01-02T09:00:00+00:00", {}, "2027-01-02")
    assert sorted(r["validees"]) == ["M0900", "M0901"] and r["interventions"][0]["code"] == "M0903"
    assert dec["M0901"]["approuve_par"] == "auto" and dec["M0901"]["paroles_ok_auto"] and dec["M0901"]["validation_auto"]["niveau"] == "orange"
    t = tableau(ON, clips, dec)
    assert {k: t["videos"][k]["etat"] for k in dec} == {"M0900": "pret", "M0901": "pret", "M0903": "paroles"}
    assert t["videos"]["M0900"]["validation"] == "auto"
    t = tableau(CFG, clips, dec)                                                      # interrupteur coupé : retour arrière immédiat
    assert {k: t["videos"][k]["etat"] for k in dec} == {"M0900": "examiner", "M0901": "paroles", "M0903": "paroles"}
    seul_vert = {**ON, "validation_auto": {"actif": True, "niveaux_publiables": ["vert"]}}
    t = tableau(seul_vert, clips, dec)
    assert t["videos"]["M0900"]["etat"] == "pret" and t["videos"]["M0901"]["etat"] == "paroles"


def test_reglages_par_compte_et_studio():
    cfg = {**CFG, "validation_auto": {"actif": True, "comptes": {"@a": {"humaine_obligatoire": True}}}}
    assert not validation.autorise(cfg, "@a", "validation", {}) and validation.autorise(cfg, "@b", "validation", {})
    assert not validation.autorise(ON, "@a", "validation", {"arret": True})
    assert not validation.autorise(ON, "@a", "publication", {"comptes": {"@a": {"publication": False}}})
    assert validation.autorise(ON, "@a", "validation", {"comptes": {"@a": {"publication": False}}})
    assert not validation.autorise(CFG, "@a", "validation", {"actif": True})          # Studio n'allume jamais à la place des réglages
    assert not validation.autorise(ON, "@a", "validation", {"actif": "oui", "validation": False})
    assert not validation.autorise(ON, "@a", "correction", {})                        # correction : coupée par défaut


def test_correction_limitee():
    cfg = {**CFG, "validation_auto": {"actif": True, "correction": True}}
    c1 = clip("M0910")
    t = {"videos": {"M0910": {"etat": "examiner", "compte": "@a", "double": True, "conflit_extraits": {"avec": "M0905", "plans": [1, 3]}}}}
    dec = {"M0910": {"campagne": "k1"}}
    r = validation.passer(cfg, [c1], dec, CAMP, t, "t1", {}, "2027-01-02")
    assert r["corrections"] == ["M0910"] and dec["M0910"]["a_refaire"]["consignes"] == "Remplacer les extraits 1, 3"
    assert dec["M0910"].get("statut") is None
    c3 = clip("M0912", corrige_de="M0911")
    lignee = [clip("M0909"), clip("M0911", corrige_de="M0909"), c3]
    assert validation.tentatives(c3, lignee) == 2
    t = {"videos": {"M0912": {"etat": "examiner", "compte": "@a", "double": True, "conflit_extraits": {"avec": "M0905", "plans": [2]}}}}
    dec = {"M0912": {"campagne": "k1"}}
    r = validation.passer(cfg, lignee, dec, CAMP, t, "t1", {}, "2027-01-02")
    assert not r["corrections"] and r["interventions"][0]["code"] == "M0912" and "a_refaire" not in dec["M0912"]


def test_une_intervention_par_passage():
    clips = [orange("M0920", accord=0.4), orange("M0921", accord=0.45), clip("M0922", duree=60.0)]
    for c in clips[:2]:
        c["paroles_cle"] = "art|t|son.mp3"
    dec = {c["id"]: {"campagne": "k1"} for c in clips}
    t = {"videos": {c["code"]: {"etat": "paroles" if c["code"] != "M0922" else "examiner", "compte": "@a"} for c in clips}}
    validation.passer(ON, clips, dec, CAMP, t, "t1", {}, "2027-01-02")
    g = validation.interventions(clips, dec)
    assert g[0]["codes"] == ["M0920", "M0921"] and g[0]["type"] == "paroles" and len(g) == 2


def test_correction_premiere_image():
    cfg = {**CFG, "validation_auto": {"actif": True, "correction": True}}
    c = clip("M0930", ouverture={"exigee": True, "a_verifier": True, "motif": "artiste non confirmé"})
    dec = {"M0930": {"campagne": "k1"}}
    r = validation.passer(cfg, [c], dec, CAMP, {"videos": {"M0930": {"etat": "examiner", "compte": "@a"}}}, "t1", {}, "2027-01-02")
    assert r["corrections"] == ["M0930"] and dec["M0930"]["a_refaire"]["consignes"] == "Changer la première image"
    dec = {"M0930": {"campagne": "k1"}}
    r = validation.passer(ON, [c], dec, CAMP, {"videos": {"M0930": {"etat": "examiner", "compte": "@a"}}}, "t1", {}, "2027-01-02")
    assert not r["corrections"] and "a_refaire" not in dec["M0930"]              # correction coupée : simple intervention


def test_reserve_choisie_dans_studio():
    choix = {"reserve": {"jours": 7, "par_jour": 3, "validees": 6, "preparation": 3}}
    assert "chef" not in validation.appliquer_reserve(copy.deepcopy(CFG), choix)["agence"]      # politique éteinte : aucun effet
    obj = validation.appliquer_reserve(copy.deepcopy(ON), choix)["agence"]["chef"]["objectifs"]
    assert obj == {"couverture_heures": 168, "disponibles": 6, "preparation": 3}
    hors = validation.appliquer_reserve(copy.deepcopy(ON), {"reserve": {"jours": 90, "validees": "6"}})
    assert hors["agence"]["chef"]["objectifs"] == {}                                        # valeurs hors bornes ignorées
    e = validation.etat(ON, "t", {"comptes": {"@a": {"publication": False}}})
    assert e["actif"] and e["comptes"]["@a"]["publication"] is False and e["general"]["publication"] is True
    assert validation.etat(CFG, "t", {})["actif"] is False


def test_relecture_defauts_corriges():
    # paroles transcrites à l'écoute seule : jamais vertes, même sans mot douteux
    assert niv(clip(paroles_source="whisper+voix_separee", controle_paroles={"etat": "ok", "anomalies": [], "mesures": {"accord": 0.97}}))["niveau"] == "rouge"
    # mesure obligatoire absente = rouge ; contrôle du chant absent = avertissement
    sans_son = clip()
    del sans_son["controle_export"]["ecart_son"]
    assert niv(sans_son)["niveau"] == "rouge"
    sans_chant = clip()
    del sans_chant["controle_export"]["chant"]
    assert niv(sans_chant)["niveau"] == "orange"
    assert niv(clip(), cfg={**ON, "son_tiktok_obligatoire": True})["niveau"] == "rouge"
    assert niv(clip(controle_paroles_v4={"x": 1}))["niveau"] == "rouge"
    # réglage abîmé = arrêté, jamais une erreur
    for abime in ({"comptes": ["@a"]}, {"comptes": {"@a": False}}, {"validation": "oui"}):
        assert not validation.autorise(ON, "@a", "validation", abime), abime
    assert validation.reglage({**CFG, "validation_auto": {"actif": True, "accord_min": 0.1}}, "@a", {})["accord_min"] == 0.5


def test_jamais_de_correction_sur_une_decision_du_proprietaire():
    cfg = {**CFG, "validation_auto": {"actif": True, "correction": True}}
    c = orange("M0940", ouverture={"exigee": True, "a_verifier": True, "motif": "artiste non confirmé"})
    dec = {"M0940": {"campagne": "k1", "statut": "approuve", "approuve_par": "proprietaire"}}
    avant = copy.deepcopy(dec)
    r = validation.passer(cfg, [c], dec, CAMP, {"videos": {"M0940": {"etat": "paroles", "compte": "@a"}}}, "t1", {}, "2027-01-02")
    assert not r["corrections"] and "a_refaire" not in dec["M0940"] and dec["M0940"]["statut"] == "approuve"
    assert {k: v for k, v in dec["M0940"].items() if k != "controle_auto"} == avant["M0940"]


def test_validation_automatique_reevaluee_et_retiree():
    clips, dec = [clip()], {"M0900": {"campagne": "k1"}}
    validation.passer(ON, clips, dec, CAMP, tableau(ON, clips, dec), "t1", {}, "2027-01-02")
    assert dec["M0900"]["approuve_par"] == "auto" and validation.refus_envoi(ON, clips[0], dec["M0900"], "@a", "publication") == []
    dec["M0900"]["prevu_le"] = "2027-01-03T14:30:00+00:00"
    assert validation.refus_envoi(CFG, clips[0], dec["M0900"], "@a", "publication")              # interrupteur coupé : pas d'envoi
    marque = {**ON, "artistes": [{"cle": "art", "nom": "Art", "accord": True, "contenu_de_marque": True}]}
    assert "retirée" in validation.refus_envoi(marque, clips[0], dec["M0900"], "@a", "publication")[0]   # fiche changée après coup
    r = validation.passer(marque, clips, dec, CAMP, {"videos": {"M0900": {"etat": "planifie", "compte": "@a"}}}, "t2", {}, "2027-01-02")
    assert r["retirees"] == ["M0900"] and "statut" not in dec["M0900"] and "prevu_le" not in dec["M0900"]
    perso = {"statut": "approuve", "approuve_par": "proprietaire", "prevu_le": "x"}
    validation.retirer(perso, ["x"], "t")
    assert perso == {"statut": "approuve", "approuve_par": "proprietaire", "prevu_le": "x"}       # jamais une décision du propriétaire
    assert validation.refus_envoi(CFG, clips[0], perso, "@a", "publication") == []


def test_ouverture_auto_jamais_confirmee():
    from musique import ouverture
    c = clip(ouverture={"source": "clip.mp4#3"}, plans=[{"debut_source": 41.0, "duree": 1.5}])
    assert ouverture.confirmees([c], {"M0900": {"statut": "approuve", "approuve_par": "auto"}}) == {}
    assert ouverture.confirmees([c], {"M0900": {"statut": "approuve", "approuve_par": "proprietaire"}}) == {"clip.mp4": [(41.0, 42.5)]}


def test_debut_avec_artiste_prouve():
    sans = clip()                                   # cas M0233 : aucune trace de l'ouverture → jamais validée seule
    del sans["ouverture"]
    assert "début avec l'artiste non prouvé sur le fichier exporté" in niv(sans)["motifs"]
    pas_vu = clip()
    pas_vu["controle_export"]["ouverture"] = {"visage_debut": False}
    assert niv(pas_vu)["niveau"] == "rouge"
    assert niv(sans, {"ouverture_ok": True})["niveau"] == "vert"      # confirmée par le propriétaire


def test_ouverture_artiste_seul_acceptee_seulement_dans_le_cas_etroit(monkeypatch):
    """01/01 : décision du propriétaire. Conditions STRICTES, toutes exigées → orange « probable » ; sinon rouge."""
    from musique import artistes_sources as src, ouvertures_validees as ov
    profils = {"art_clip.mp4": {"artistes": {"art"}, "origine": "nom"}, "art_feat.mp4": {"artistes": {"art", "autre"}, "origine": "nom"},
               "art_annote.mp4": {"artistes": {"art"}, "origine": "annotation", "passages": [{"debut": 0, "fin": 3}]}}
    monkeypatch.setattr(src, "contexte", lambda *a, **k: (set(), {}, [], {}))
    monkeypatch.setattr(src, "profil_fichier", lambda nom, *a: profils.get(nom, {"artistes": set(), "origine": "inconnu"}))
    biblio = ov.vide()
    monkeypatch.setattr(ov, "lire_biblio", lambda *a: biblio)
    MOTIF = "confirmer que c'est bien l'artiste sur la première image"
    OUI = {**CFG, "validation_auto": {"actif": True, "ouverture_artiste_seul": True}}

    def cas(export=None, **ouv):
        base = {"exigee": True, "a_verifier": True, "seul": True, "net": True, "visage": 0.4, "rang": 1, "source": "art_clip.mp4", "motif": MOTIF}
        c = clip(ouverture={**base, **ouv}, plans=[{"nom": "art_clip.mp4", "debut_source": 12.0, "duree": 1.0}])
        c["controle_export"]["ouverture"] = {"visage_debut": True, "tailles": [0.3, 0.3, 0.3, 0.3, 0.3, 0.3], "vues": 6, **(export or {})}
        return c
    n = niv(cas(), cfg=OUI)
    assert n["niveau"] == "orange" and any("ouverture PROBABLE" in a for a in n["avertissements"])
    assert n["ouverture"] == n["preuves"]["ouverture"] == "probable"                # jamais « confirmée »
    assert niv(cas(), cfg=ON)["niveau"] == "rouge"                                  # interrupteur coupé par défaut
    for refus in ({"seul": False}, {"source": "art_feat.mp4"}, {"source": "art_annote.mp4"}, {"source": "autre_clip.mp4"},
                  {"rang": 4}, {"net": False}, {"visage": 0}, {"source": ""}, {"visage": 0.19}, {"visage": "x"}, {"epuisee": True},
                  {"net": None},                                                    # fiche ancienne : netteté non prouvée
                  {"motif": "aucune image claire et inédite de l'artiste dans sa banque"}):
        r = niv(cas(**refus), cfg=OUI)
        assert r["niveau"] == "rouge" and r["ouverture"] == "a_confirmer", refus
    for export in ({"visage_debut": False}, {"tailles": [0.11, 0.4, 0.4]}, {"tailles": []}, {"tailles": None},
                   {"premiere": {"taille": 0.3, "visages": 2, "de_face": True}}):  # la PREMIÈRE image du fichier exporté
        assert niv(cas(export), cfg=OUI)["niveau"] == "rouge", export
    assert niv(cas({"premiere": {"taille": 0.3, "visages": 1, "de_face": True}}), cfg=OUI)["niveau"] == "orange"
    # fiche ancienne sans `net` : admise seulement si la première image exportée a été mesurée de face
    assert niv(cas({"premiere": {"taille": 0.3, "visages": 1, "de_face": True}}, net=None), cfg=OUI)["niveau"] == "orange"
    assert niv(cas({"premiere": {"taille": 0.3, "visages": 1, "de_face": None}}, net=None), cfg=OUI)["niveau"] == "rouge"
    assert any("fiche ancienne" in m for m in niv(cas(net=None), cfg=OUI)["motifs"])
    remplacee = cas()
    remplacee["ouverture_corrigee"] = {"depuis_plan": 3, "secondes": 0.5}           # miniature changée après les mesures
    assert niv(remplacee, cfg=OUI)["niveau"] == "rouge"
    sure = cas(a_verifier=False, motif="")
    assert niv(sure, cfg=OUI)["ouverture"] == "confirmee"
    sure["ouverture_corrigee"] = {"depuis_plan": 3, "secondes": 0.5}
    assert niv(sure, cfg=OUI)["niveau"] == "rouge" and niv(sure, {"ouverture_ok": True}, cfg=OUI)["niveau"] == "vert"
    assert niv(cas(), {"statut": "rejete"}, cfg=OUI)["niveau"] == "rouge"           # un refus du propriétaire passe avant
    assert niv(cas(), {"ouverture_ok": True}, cfg=OUI)["ouverture"] == "confirmee"
    # passage corrigé par le propriétaire dans une autre vidéo (« ce n'est pas l'artiste ») : plus jamais accepté seul
    biblio["artistes"]["art"] = {"passages": [{"source": "art_clip.mp4", "debut": 11.0, "fin": 12.5, "etat": "exclu", "code": "M0001"}]}
    assert niv(cas(), cfg=OUI)["niveau"] == "rouge"
    biblio["artistes"].clear()
    monkeypatch.setattr(ov, "lire_biblio", lambda *a: 1 / 0)                        # bibliothèque illisible = refusé
    assert niv(cas(), cfg=OUI)["niveau"] == "rouge"
    monkeypatch.setattr(ov, "lire_biblio", lambda *a: biblio)
    monkeypatch.setattr(src, "profil_fichier", lambda *a: 1 / 0)                    # lecture impossible = refusé
    assert niv(cas(), cfg=OUI)["niveau"] == "rouge"


def test_seuils_de_l_ouverture_jamais_abaisses():
    r = lambda **k: validation.reglage({"validation_auto": {"actif": True, **k}}, None, {})  # noqa: E731
    assert r()["ouverture_visage_min"] == 0.20 and r()["ouverture_visage_export_min"] == 0.12
    assert r(ouverture_visage_min=0.05, ouverture_visage_export_min=0.01)["ouverture_visage_min"] == 0.20
    assert r(ouverture_visage_export_min=0.01)["ouverture_visage_export_min"] == 0.12
    assert r(ouverture_visage_min=0.3)["ouverture_visage_min"] == 0.3               # durcir reste permis
    assert r(ouverture_visage_min="grand")["arret"] is True                         # réglage abîmé = arrêté


def test_ouverture_probable_ecrite_dans_la_decision(monkeypatch):
    from musique import artistes_sources as src, ouverture, ouvertures_validees as ov
    monkeypatch.setattr(src, "contexte", lambda *a, **k: (set(), {}, [], {}))
    monkeypatch.setattr(src, "profil_fichier", lambda nom, *a: {"artistes": {"art"}, "origine": "nom"})
    monkeypatch.setattr(ov, "lire_biblio", lambda *a: ov.vide())
    cfg = {**CFG, "validation_auto": {"actif": True, "ouverture_artiste_seul": True}}
    c = clip("M0950", ouverture={"exigee": True, "a_verifier": True, "seul": True, "net": True, "visage": 0.4, "rang": 3,
                                 "source": "art_x.mp4", "motif": "confirmer que c'est bien l'artiste sur la première image"},
             plans=[{"nom": "art_x.mp4", "debut_source": 3.0, "duree": 1.0}])
    c["controle_export"]["ouverture"] = {"visage_debut": True, "tailles": [0.3] * 6, "vues": 6}
    dec = {"M0950": {"campagne": "k1"}}
    r = validation.passer(cfg, [c], dec, CAMP, {"videos": {"M0950": {"etat": "examiner", "compte": "@a"}}}, "t1", {}, "2027-01-02")
    assert r["validees"] == ["M0950"] and dec["M0950"]["validation_auto"]["ouverture"] == "probable"
    assert dec["M0950"]["controle_auto"]["ouverture"] == "probable"
    # une ouverture seulement probable ne devient jamais un passage confirmé de la bibliothèque
    biblio = ov.vide()
    assert ov.mettre_a_jour(biblio, [c], dec, "t2") == [] and ouverture.confirmees([c], dec) == {}
    # matière épuisée : jamais de demande automatique « changer la première image » (elle redonnerait la même vidéo rouge)
    sans = clip("M0951", ouverture={"exigee": True, "a_verifier": True, "epuisee": True, "seul": False, "net": True, "visage": 0.3,
                                    "rang": 3, "source": "art_y.mp4", "motif": "plus aucune ouverture propre et inédite"})
    avec = clip("M0952", ouverture={**sans["ouverture"], "epuisee": False})
    corr = {**cfg, "validation_auto": {**cfg["validation_auto"], "correction": True}}
    dec = {k: {"campagne": "k1"} for k in ("M0951", "M0952")}
    tab = {"videos": {k: {"etat": "examiner", "compte": "@a"} for k in ("M0951", "M0952")}}
    r = validation.passer(corr, [sans, avec], dec, CAMP, tab, "t1", {}, "2027-01-02")
    assert r["corrections"] == ["M0952"] and "a_refaire" not in dec["M0951"]
    assert [i["code"] for i in r["interventions"]] == ["M0951"]


def test_texte_incruste_restant_jamais_automatique():
    """Bilan du montage : un plan garde un texte incrusté → rouge, sauf vidéo approuvée par le propriétaire lui-même."""
    reste = {"a_ecarter": [{"source": "base.mp4", "debut": 3.0, "fin": 4.5, "motif": "texte incrusté : le retirer couperait le visage"}]}
    assert niv(clip(cadrage_intelligent={"a_ecarter": []}))["niveau"] == "vert"
    assert niv(clip())["niveau"] == "vert"                                       # suivi coupé : aucun bilan, rien ne change
    n = niv(clip(cadrage_intelligent=reste))
    assert n["niveau"] == "rouge" and any("texte incrusté" in m for m in n["motifs"])
    vu = niv(clip(cadrage_intelligent=reste), {"statut": "approuve", "approuve_par": "proprietaire"})
    assert not any("texte incrusté" in m for m in vu["motifs"])
    auto = niv(clip(cadrage_intelligent=reste), {"statut": "approuve", "approuve_par": "auto"})
    assert any("texte incrusté" in m for m in auto["motifs"])


def test_son_fourni_en_ressource_reste_automatique():
    """Un son TikTok simplement FOURNI avec la campagne (ressource, sans obligation écrite dans le brief) est recommandé :
    il ne bloque pas la validation automatique. Seule une décision `son_tiktok` (ou le réglage obligatoire) la bloque."""
    camp = dict(CAMP["k1"], ressources=[{"nom": "BOUCLE TIKTOK A UTILISER", "url": "https://vm.tiktok.com/x/", "type": "tiktok"}],
                brief="Clipping libre. TIMECODE : utiliser tout le son mais prioriser le refrain")
    n = validation.niveau(clip(), {}, ON, camp, "@a", jour="2027-01-02")
    assert n["niveau"] == "vert" and not any("son TikTok" in m for m in n["motifs"])
    impose = validation.niveau(clip(), {"son_tiktok": "https://vm.tiktok.com/x/"}, ON, camp, "@a", jour="2027-01-02")
    assert any("son TikTok imposé" in m for m in impose["motifs"])


def test_tolerance_erreurs_paroles():
    """Jusqu'à 25 % (règle du propriétaire portée de 20 à 25 % le 02/01) d'erreurs sur les mots affichés : acceptable (signalé) ; au-delà, ou erreur grave : jamais automatique."""
    assert validation.DEFAUT["erreurs_paroles_max"] == 0.25
    m = validation.erreurs_paroles("un deux trois quatre cinq six sept huit neuf dix".split(), "un deux troie quatre cinq six sept huit neuf dix onze".split())
    assert (m["affiches"], m["erreurs"], m["taux"]) == (10, 1, 0.1) and m["exemples"][0] == {"affiche": "trois", "reference": "troie"}
    assert validation.erreurs_paroles([], ["a"])["taux"] is None
    assert niv(clip())["niveau"] == "vert"                                      # aucune mesure : rien ne change
    ok = niv(clip(paroles_erreurs={"taux": 0.25}))
    assert ok["niveau"] == "orange" and "toléré" in ok["avertissements"][0]
    assert niv(clip(paroles_erreurs={"taux": 0.0}))["niveau"] == "vert"
    trop = niv(clip(paroles_erreurs={"taux": 0.26}))
    assert trop["niveau"] == "rouge" and any("26 %" in x for x in trop["motifs"])
    assert niv(clip(paroles_erreurs={"taux": 0.05, "graves": ["x"]}))["niveau"] == "rouge"
    assert niv(clip(paroles_erreurs={"taux": None}))["niveau"] == "rouge"
    assert not any("erreur" in x for x in niv(clip(paroles_erreurs={"taux": 0.5}), {"paroles_ok": True})["motifs"])
    severe = dict(ON, validation_auto=dict(ON["validation_auto"], erreurs_paroles_max=0.05))
    assert niv(clip(paroles_erreurs={"taux": 0.1}), cfg=severe)["niveau"] == "rouge"
    large = dict(ON, validation_auto=dict(ON["validation_auto"], erreurs_paroles_max=0.9))
    assert validation.reglage(large, "@a")["erreurs_paroles_max"] == 0.5          # plafond : jamais plus de la moitié
