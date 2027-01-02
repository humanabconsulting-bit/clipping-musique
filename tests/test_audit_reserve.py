"""02/01 (audit de la réserve) : une vidéo BLOQUÉE ne couvre pas le besoin de tout son compte (`stock.bloquees_hors_besoin`).
Coupé par défaut : sans le réglage, le calcul est exactement celui d'avant. Aucun seuil de qualité n'est touché."""
from musique import chef
from test_chantier1 import A, B, camp, cfg, clip, passage

AUTO = {"validation_auto": {"actif": True}}
ROUGE = {"statut": None, "controle_auto": {"niveau": "rouge", "motifs": ["paroles transcrites à l'écoute, sans texte de référence"]}}


def monde(bloquees, autres=(), **stock):
    """`bloquees` : [(compte, titre)] vidéos en attente de la relecture des paroles (état « paroles »)."""
    c = {**cfg(chef={"stock": stock} if stock else {}), **AUTO}
    clips = [clip(i + 1, compte, debut=40.0 * i, titre=titre, paroles_a_verifier=True) for i, (compte, titre) in enumerate(bloquees)]
    clips += [clip(100 + i, compte, debut=40.0 * i, titre=titre) for i, (compte, titre) in enumerate(autres)]
    dec = {x["id"]: dict(ROUGE) for x in clips[:len(bloquees)]}
    camps = {"c": camp(), "d": camp("ARTISTE - AUTRE"), "e": camp("ARTISTE - TROISIEME")}
    r, _ = passage(clips, dec, camps, c=c, sons=("a_morceau.mp3", "a_autre.mp3", "a_troisieme.mp3"))
    return r


def test_coupe_par_defaut_rien_ne_change():
    assert chef.regles(cfg())["stock"]["bloquees_hors_besoin"] is False
    r = monde([(A, "Morceau")] * 12)
    assert r["besoins"][A]["a_relire"] == 12 and r["besoins"][A]["a_produire"] == 0      # comportement d'avant : compte arrêté
    assert "bloquees_hors_besoin" not in r["besoins"][A]


def test_allume_les_bloquees_ne_couvrent_plus_le_compte():
    vide = monde([], bloquees_hors_besoin=True)
    r = monde([(A, "Morceau")] * 12, bloquees_hors_besoin=True)
    assert r["besoins"][A]["a_relire"] == 12 and r["besoins"][A]["bloquees_hors_besoin"] == 12
    assert r["besoins"][A]["a_produire"] == vide["besoins"][A]["a_produire"] > 0        # une bloquée ≠ une vidéo disponible
    assert r["besoins"][B]["a_produire"] == vide["besoins"][B]["a_produire"]            # l'autre compte n'est pas touché


def test_allume_le_morceau_qui_echoue_reste_freine_les_autres_partent():
    r = monde([(A, "Morceau")] * 3, bloquees_hors_besoin=True)
    assert [(s["morceau"], s["compte"]) for s in r["stock"]["suspendues"]] == [("morceau", A)]
    pour_a = [j for j in r["jobs"] if j["compte"] == A]
    assert pour_a and not [j for j in pour_a if j["titre"].upper() == "MORCEAU"]        # jamais la même erreur répétée
    assert {j["titre"].upper() for j in pour_a} <= {"AUTRE", "TROISIEME"}              # d'autres morceaux / campagnes


def test_allume_tout_l_artiste_en_attente_alors_alerte_et_aucune_commande():
    r = monde([(A, "Morceau")] * 2 + [(A, "Autre")] * 2 + [(A, "Troisieme")] * 2, bloquees_hors_besoin=True)
    assert not [j for j in r["jobs"] if j["compte"] == A]                                # rien à refaire à l'identique
    assert r["besoins"][A]["a_produire"] > 0
    assert any(a["type"] == "production" and a["compte"] == A for a in r["alertes"])     # le manque est dit, pas caché


def test_allume_une_correction_deja_decidee_garde_sa_place():
    t = {"comptes": {A: {"capacite": 3, "ok": True, "pause": False}},
         "videos": {"M1": {"etat": "defectueuse", "compte": A, "correction_prevue": True}, "M2": {"etat": "paroles", "compte": A}}}
    c = cfg(chef={"stock": {"bloquees_hors_besoin": True}})
    from test_chantier1 import T
    b = chef.besoins_comptes(c, t, {"lignes": []}, {}, T)[A]
    sans = chef.besoins_comptes(c, {**t, "videos": {}}, {"lignes": []}, {}, T)[A]
    assert b["a_relire"] == 2 and b["bloquees_hors_besoin"] == 1 and b["a_produire"] == sans["a_produire"] - 1


def test_allume_les_validees_et_l_en_cours_comptent_toujours():
    r = monde([(A, "Morceau")] * 3, autres=[(A, "Autre")] * 4, bloquees_hors_besoin=True)
    vide = monde([], bloquees_hors_besoin=True)
    assert r["besoins"][A]["a_produire"] == vide["besoins"][A]["a_produire"] - 4         # les 4 validées couvrent, pas les 3 bloquées


# ---------------------------------------------------------------- suite de l'audit (4 réglages, chacun coupé par défaut)
ARRETEE = {"controle_qualite": {"ok": False, "motifs": ["ouverture à vérifier"]}}


def tourne(clips, dec=None, camps=None, **stock):
    c = {**cfg(chef={"stock": stock} if stock else {}), **AUTO}
    camps = camps or {"c": camp()}
    r, _ = passage(clips, dec or {}, camps, c=c, sons=("a_morceau.mp3", "a_autre.mp3"))
    return r


def test_les_quatre_reglages_sont_coupes_par_defaut():
    st = chef.regles(cfg())["stock"]
    assert [st[k] for k in ("controle_dans_variantes", "paroles_tous_comptes", "decision_hors_matiere", "lancements_reels")] == [False] * 4


def test_arretee_au_controle_coupe_la_meme_variante_est_redemandee():
    r = tourne([clip(1, A, **ARRETEE)])
    assert r["besoins"][A]["a_produire"] > 0
    j = next(j for j in r["jobs"] if j["compte"] == A and j["titre"].upper() == "MORCEAU")
    assert j["deja"] == 0                                    # comportement d'avant : la vidéo arrêtée n'est pas comptée


def test_arretee_au_controle_allume_compte_dans_le_numero_de_variante():
    r = tourne([clip(1, A, **ARRETEE)], controle_dans_variantes=True)
    j = next(j for j in r["jobs"] if j["compte"] == A and j["titre"].upper() == "MORCEAU")
    assert j["deja"] == 1                                    # variante suivante : plus jamais la même demande


def test_arretee_au_controle_allume_deux_echecs_mettent_le_morceau_en_attente():
    clips = [clip(1, A, **ARRETEE), clip(2, A, debut=40.0, **ARRETEE)]
    avant = tourne(clips)
    assert [j for j in avant["jobs"] if j["compte"] == A]                               # coupé : on recommande encore
    r = tourne(clips, controle_dans_variantes=True)
    assert [(s["morceau"], s["compte"], s["cause"]) for s in r["stock"]["suspendues"]] == [("morceau", A, "ouverture")]
    assert not [j for j in r["jobs"] if j["compte"] == A]
    assert [j for j in r["jobs"] if j["compte"] == B]                                    # l'autre compte n'est pas freiné


def paroles_sur_a(n=2):
    clips = [clip(i + 1, A, debut=40.0 * i, paroles_a_verifier=True) for i in range(n)]
    return clips, {x["id"]: dict(ROUGE) for x in clips}


def test_paroles_coupe_l_autre_compte_refait_le_meme_morceau():
    r = tourne(*paroles_sur_a())
    assert [j for j in r["jobs"] if j["compte"] == B and j["titre"].upper() == "MORCEAU"]
    assert not [a for a in r["alertes"] if a["type"] == "morceau_suspendu_partout"]


def test_paroles_allume_le_morceau_attend_sur_tous_les_comptes():
    camps = {"c": camp(), "d": camp("ARTISTE - AUTRE")}
    r = tourne(*paroles_sur_a(), camps=camps, paroles_tous_comptes=True)
    assert not [j for j in r["jobs"] if j["titre"].upper() == "MORCEAU"]                 # sur aucun compte
    assert {j["compte"] for j in r["jobs"] if j["titre"].upper() == "AUTRE"} == {A, B}   # les autres morceaux partent
    a = next(a for a in r["alertes"] if a["type"] == "morceau_suspendu_partout")
    assert a["morceau"] == "morceau" and A in a["texte"]


def test_paroles_allume_une_reprise_autorisee_libere_le_morceau():
    r = tourne(*paroles_sur_a(), paroles_tous_comptes=True, reprises=["a/morceau"])
    assert [j for j in r["jobs"] if j["titre"].upper() == "MORCEAU"]


def test_paroles_allume_un_defaut_d_ouverture_reste_propre_au_compte():
    clips = [clip(1, A), clip(2, A, debut=40.0)]
    dec = {x["id"]: {"statut": None, "controle_auto": {"niveau": "rouge", "motifs": ["ouverture à confirmer"]}} for x in clips}
    r = tourne(clips, dec, paroles_tous_comptes=True)
    assert [(s["morceau"], s["compte"]) for s in r["stock"]["suspendues"]] == [("morceau", A)]
    assert [j for j in r["jobs"] if j["compte"] == B and j["titre"].upper() == "MORCEAU"]


def test_plafond_de_matiere_les_bloquees_par_decision():
    p, c, r = {"secondes_artiste": 52.0}, camp(), chef.regles(cfg())          # 52 s d'images de l'artiste = 4 vidéos
    assert [chef.plafond(p, c, r, d, 0) for d in (0, 1, 4)] == [4, 3, 0]      # comme avant : 4 vidéos existantes = plus rien
    assert chef.plafond(p, c, r, 4, 0, 0) == 0
    assert chef.plafond(p, c, r, 4, 0, hors_matiere=3) == 3                   # 3 bloquées par décision ne prennent plus la matière
    assert chef.plafond(p, c, r, 4, 0, hors_matiere=9) == 4                   # jamais plus que la matière réelle
    assert chef.plafond(p, c, r, 5, 0, hors_matiere=2) == 1


def test_decision_hors_matiere_coupe_puis_allume():
    clips = [clip(i + 1, A, debut=40.0 * i, paroles_a_verifier=True) for i in range(3)]
    dec = {x["id"]: {"statut": "bloque"} for x in clips}
    vu = {}

    def espion(besoins, lot, camps, scores, stock, cfg_, perf=None, suspendues=None, secours=None, now=None, hors_matiere=None):
        vu["hors"] = dict(hors_matiere or {})
        return []
    orig = chef.repartir
    chef.repartir = espion
    try:
        tourne(clips, dec)
        assert vu["hors"] == {}                                               # coupé : rien ne change
        tourne(clips, dec, decision_hors_matiere=True)
        assert vu["hors"] == {("a", "morceau"): 3}
        tourne(clips, {x["id"]: dict(ROUGE) for x in clips}, decision_hors_matiere=True)
        assert vu["hors"] == {}                                               # bloquées par le contrôle, pas par décision : comptées
    finally:
        chef.repartir = orig


def test_lancements_coupe_l_ecran_montre_les_commandes_calculees():
    r = tourne([])
    assert chef.pour_studio(r)["lancements"] == [{k: j[k] for k in ("campagne", "titre", "compte", "nb", "note")} for j in r["jobs"]]
    assert "lancements_retires" not in chef.pour_studio(r)


def test_lancements_reels_seuls_les_montages_gardes_avec_la_raison():
    r = tourne([])
    assert len(r["jobs"]) >= 2
    gardes, n = r["jobs"][1:], len(r["alertes"])
    chef.lancements_reels(r, r["jobs"], gardes)
    vue = chef.pour_studio(r)
    assert [(x["titre"], x["compte"]) for x in vue["lancements"]] == [(j["titre"], j["compte"]) for j in gardes]
    assert [(x["titre"], x["compte"]) for x in vue["lancements_retires"]] == [(r["jobs"][0]["titre"], r["jobs"][0]["compte"])]
    assert "déjà livrée" in vue["lancements_retires"][0]["raison"]
    assert len(r["alertes"]) == n + 1 and r["alertes"][-1]["type"] == "lancement_retire"


def test_raison_du_manque_dit_la_vraie_cause():
    r = chef.regles(cfg())
    un = [{"nb": 1}]
    assert chef.raison_du_manque(A, [{"nb": r["videos_max_par_cycle"]}], r, set()) == "limite de ce passage atteinte"
    assert chef.raison_du_manque(A, un, r, {(("a", "m"), A), (("a", "n"), A), ("a", A), (("a", "m"), B)}) \
        == "2 morceau(x) en attente et 1 artiste(s) en attente sur ce compte"
    assert "plus de morceau disponible" in chef.raison_du_manque(A, un, r, {(("a", "m"), B)})


def test_alerte_production_coupe_inchangee_allume_vraie_raison():
    clips, dec = paroles_sur_a(3)
    camps = {"c": camp(), "d": camp("ARTISTE - AUTRE")}
    texte = lambda r: next(a["texte"] for a in r["alertes"] if a["type"] == "production" and a["compte"] == A)  # noqa: E731
    assert "limite de ce passage atteinte" in texte(tourne(clips, dec, camps, bloquees_hors_besoin=True))
    assert "1 morceau(x) en attente sur ce compte" in texte(tourne(clips, dec, camps, bloquees_hors_besoin=True, lancements_reels=True))
