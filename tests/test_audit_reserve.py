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
