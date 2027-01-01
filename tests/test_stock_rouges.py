"""01/01 au soir : les vidéos rouges ne gonflent pas la réserve et ne font pas commander sans fin."""
from musique import chef
from test_chantier1 import A, B, camp, cfg, clip, passage

AUTO = {"validation_auto": {"actif": True}}
OUV = {"statut": None, "controle_auto": {"niveau": "rouge", "motifs": ["ouverture : confirmer que c'est bien l'artiste sur la première image"]}}
SYNC = {"statut": None, "controle_auto": {"niveau": "rouge", "motifs": ["synchronisation incertaine (54 % des mots au bon moment, 70 % exigés)"]}}


def monde(rouges, **stock):
    c = {**cfg(chef={"stock": stock} if stock else {}), **AUTO}
    clips = [clip(i + 1, compte, debut=40.0 * i, titre=titre) for i, (compte, titre, _) in enumerate(rouges)]
    dec = {x["id"]: dict(d) for x, (_, _, d) in zip(clips, rouges)}
    camps = {"c": camp(), "d": camp("ARTISTE - AUTRE")}
    return passage(clips, dec, camps, c=c, sons=("a_morceau.mp3", "a_autre.mp3"))[0]


def test_causes_reconnues():
    assert chef.causes(OUV["controle_auto"]["motifs"]) == ["ouverture"]
    assert chef.causes(["passage chanté sans paroles (10/14 instants)", "synchronisation incertaine (61 %)"]) == ["paroles_absentes", "synchronisation"]
    assert chef.causes(["motif jamais vu"]) == ["autre"]


def test_deux_rouges_meme_cause_suspendent_ce_morceau_sur_ce_compte_seulement():
    r = monde([(A, "Morceau", OUV), (A, "Morceau", OUV)])
    assert [(s["morceau"], s["compte"], s["cause"]) for s in r["stock"]["suspendues"]] == [("morceau", A, "ouverture")]
    assert r["stock"]["comptes"][A]["attente_humaine"] == 2
    assert r["besoins"][A]["a_produire"] > 0 and r["besoins"][B]["a_produire"] > 0       # le compte n'est pas bloqué
    assert not [j for j in r["jobs"] if j["compte"] == A and j["titre"].upper() == "MORCEAU"]
    assert [j for j in r["jobs"] if j["compte"] == A]                                     # un autre morceau prend la place
    assert [j for j in r["jobs"] if j["compte"] == B and j["titre"].upper() == "MORCEAU"]  # l'autre compte garde ce morceau
    assert any(a["type"] == "morceau_suspendu" for a in r["alertes"])


def test_une_seule_rouge_ne_suspend_rien_et_ne_compte_pas_dans_la_reserve():
    r = monde([(A, "Morceau", OUV)])
    assert r["stock"]["suspendues"] == []
    sans = monde([])
    assert r["besoins"][A]["a_produire"] == sans["besoins"][A]["a_produire"]


def test_raisons_differentes_suspendent_a_trois():
    assert monde([(A, "Morceau", OUV), (A, "Morceau", SYNC)])["stock"]["suspendues"] == []
    r = monde([(A, "Morceau", OUV), (A, "Morceau", SYNC), (A, "Morceau", {"statut": None, "controle_auto": {"niveau": "rouge", "motifs": ["nudité possible"]}})])
    assert r["stock"]["suspendues"][0]["cause"] == "plusieurs raisons"


def test_reprise_demandee_et_reprise_apres_decision():
    assert monde([(A, "Morceau", OUV), (A, "Morceau", OUV)], reprises=["a/morceau"])["stock"]["suspendues"] == []
    valide = {"statut": "approuve", "approuve_par": "proprietaire"}
    assert monde([(A, "Morceau", OUV), (A, "Morceau", valide)])["stock"]["suspendues"] == []   # une vidéo réglée = reprise


def test_plafond_du_compte():
    r = monde([(A, "Morceau", OUV), (A, "Autre", SYNC)], attente_max_par_compte=2)
    assert r["besoins"][A]["plafond_attente"] and r["besoins"][A]["a_produire"] == 0
    assert r["besoins"][B]["a_produire"] > 0 and any(a["type"] == "attente" for a in r["alertes"])


def test_pas_de_plafond_par_defaut_un_compte_ne_s_arrete_pas_pour_des_videos_en_attente():
    r = monde([(A, "Morceau", OUV)] * 2 + [(A, "Autre", SYNC)] * 12)
    assert not r["besoins"][A].get("plafond_attente") and r["besoins"][A]["a_produire"] > 0


def test_artiste_en_attente_quand_plusieurs_morceaux_echouent_pour_la_meme_raison():
    r = monde([(A, "Morceau", OUV), (A, "Morceau", OUV), (A, "Autre", OUV), (A, "Autre", OUV)])
    assert [(a["compte"], a["cause"]) for a in r["stock"]["artistes"]] == [(A, "ouverture")]
    assert not [j for j in r["jobs"] if j["compte"] == A]              # même artiste pour les deux morceaux : rien pour ce compte
    assert [j for j in r["jobs"] if j["compte"] == B]                  # l'autre compte continue
    assert any(a["type"] == "artiste_suspendu" for a in r["alertes"])
    r = monde([(A, "Morceau", OUV), (A, "Morceau", OUV), (A, "Autre", SYNC), (A, "Autre", SYNC)])
    assert r["stock"]["artistes"] == []                                 # raisons différentes : morceaux seulement
