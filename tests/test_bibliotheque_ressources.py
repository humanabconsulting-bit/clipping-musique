"""Chantier 3.1 : ressources permanentes / éphémères. Le module ne supprime rien ; dans le doute il garde."""
import inspect
from datetime import datetime, timedelta, timezone

from musique import bibliotheque_ressources as b

NOW = datetime(2031, 3, 10, 12, tzinfo=timezone.utc)
FINIE = dict(titre="Finie", statut="TERMINEE", date_fin="2031-03-20",
             historique=[dict(vers="TERMINEE", le="2031-03-01T10:00:00+00:00")])
CAMPS = {"fin": FINIE, "vive": dict(titre="Vive", statut="REJOINTE", date_fin="2031-04-01"),
         "pause": dict(titre="Pause", statut="SUSPENDUE", date_fin="2031-01-01"),
         "perdue": dict(titre="Perdue", statut="INACCESSIBLE", date_fin="2031-01-01")}


def media(i, camps=("fin",), type_media="rushs", tag="entrees", **plus):
    return {**dict(id=i, artiste="a", type=type_media, nom_fichier=i + ".mov", sha256="s" + i, campagnes=list(camps),
                   emplacements=[f"release:{tag}/{i}.mov"], origines=["2424"], resolution="2160p"), **plus}


def actif(i, tag="entrees", taille=100, digest=None):
    return dict(tag=tag, nom=i + ".mov", taille=taille, digest="sha256:" + (digest or "s" + i))


def ctx(medias, clips=(), decisions=None, assets=None, choix=None, now=NOW, cfg=None, en_cours=None):
    assets = assets if assets is not None else [actif(m["id"], m["emplacements"][0].split(":")[1].split("/")[0]) for m in medias]
    return b.contexte(now, {"medias": {m["id"]: m for m in medias}}, list(clips), decisions or {}, CAMPS, cfg or {}, assets, choix, en_cours)


def etat(m, **k):
    return b.fiche(m, ctx([m], **k))


def test_aucune_suppression_possible():
    source = inspect.getsource(b)
    for interdit in ("unlink", "rmtree", "delete-asset", "release delete", "os.remove", "-X DELETE", "trash"):
        assert interdit not in source


def test_ephemere_cinq_jours_apres_la_fin_officielle_avec_preavis():
    f = etat(media("r1"))
    assert f["classe"] == "ephemere" and f["expire_le"].startswith("2031-03-06T10:00") and f["prevenir_le"].startswith("2031-03-05T10:00")
    assert f["etat"] == "supprimable" and f["retenue_par"] == []
    assert etat(media("r1"), now=datetime(2031, 3, 4, tzinfo=timezone.utc))["etat"] == "a_venir"


def test_campagne_en_cours_suspendue_ou_inaccessible_jamais_terminee():
    for camp in ("vive", "pause", "perdue", "inconnue"):
        f = etat(media("r", camps=(camp,)))
        assert f["etat"] == "retenue" and f["expire_le"] is None, camp
    # partagée entre une campagne finie et une campagne en cours : gardée
    assert etat(media("r", camps=("fin", "vive")))["etat"] == "retenue"


def test_permanente_par_choix_par_banque_ou_par_dossier_drive():
    assert etat(media("p1"), choix={"permanents": {"p1": {"artistes": ["b"]}}})["classe"] == "permanente"
    assert etat(media("p1"), choix={"permanents": {"p1": {"artistes": ["b"]}}})["artistes"] == ["a", "b"]
    assert etat(media("p2", camps=(), tag="banque-a"))["etat"] == "gardee"
    assert etat(media("p3", camps=(), origines=["drive:PERMANENT/A"]))["classe"] == "permanente"
    assert etat(media("p4", camps=(), type_media="autre"))["classe"] == "a_classer"      # pas de décision : gardée
    assert etat(media("p4", camps=(), type_media="autre"))["etat"] == "gardee"


def test_protection_prolongation_et_passages():
    assert etat(media("r"), choix={"proteges": {"r": {}}})["etat"] == "retenue"
    f = etat(media("r"), choix={"prolongations": {"r": "2031-04-01"}})
    assert f["etat"] == "a_venir" and f["expire_le"].startswith("2031-04-01")
    f = etat(media("r"), choix={"passages": {"r": [{"debut": 1, "fin": 9}]}})
    assert f["etat"] == "retenue" and "passages à conserver pas encore extraits" in f["retenue_par"]
    assert etat(media("r"), choix={"passages": {"r": [{"debut": 1, "fin": 9, "fichier": "release:passages/r_1-9.mp4"}]}})["etat"] == "supprimable"


def test_dependances_reference_programmee_validee_montage():
    plan = [dict(nom="r.mov", depart=2.0, duree=1.5, debut_source=2.0), dict(nom="R.MOV", depart=3.5, duree=1.0, debut_source=3.5)]
    clip = dict(id="i", code="M9000", plans=plan, traite_le="2031-02-01T00:00:00+00:00")
    f = etat(media("r"), clips=[clip])
    assert f["videos"] == ["M9000"] and f["passages_utilises"] == [[2.0, 4.5]] and f["derniere_utilisation"].startswith("2031-02-01")
    assert f["etat"] == "supprimable"                                                   # vidéo ni validée ni protégée
    assert etat(media("r"), clips=[clip], cfg={"references_protegees": ["M9000"]})["etat"] == "retenue"
    assert etat(media("r"), clips=[clip], decisions={"i": {"statut": "approuve"}})["etat"] == "retenue"
    prog = {"i": {"statut": "publie", "buffer": {"x": {"post": "p", "prevu": "2031-03-11T10:00:00+00:00"}}}}
    assert etat(media("r"), clips=[clip], decisions=prog)["etat"] == "retenue"
    assert etat(media("r"), clips=[clip], decisions={"i": {"a_refaire": {"consignes": "x"}}})["etat"] == "retenue"
    assert etat(media("r"), clips=[clip], decisions={"i": {"lien_tiktok": "https://x/1"}})["etat"] == "retenue"   # pas encore soumise
    assert etat(media("r"), clips=[clip], decisions={"i": {"lien_tiktok": "https://x/1", "soumise_le": "2031-03-02"}})["etat"] == "supprimable"
    assert etat(media("r"), en_cours={"k": {"campagne": "fin"}})["etat"] == "retenue"


def test_fichier_absent_ou_empreinte_differente_rien_n_est_propose():
    assert etat(media("r"), assets=[])["etat"] == "a_verifier"
    assert etat(media("r"), assets=[actif("r", digest="autre")])["etat"] == "a_verifier"


def test_inventaire_banques_doublons_et_suggestions():
    m = [media("r1"), media("r2", camps=("vive",))]
    assets = [actif("r1", taille=10), actif("r2", taille=20), actif("bq", "banque-a", 5), actif("copie", "banque-b", 5, digest="sbq")]
    x = ctx(m, assets=assets, clips=[dict(id="i", code="M1", plans=[dict(nom="r2.mov", depart=0, duree=1)])])
    r = b.inventaire({"medias": {y["id"]: y for y in m}}, x, {"banque-a": {"bq.mov": {"artiste": "a", "type": "artiste", "largeur": 1080, "hauteur": 1920}}})
    assert r["simulation"] is True and r["octets"]["supprimable"] == 10 and r["octets"]["retenue"] == 20 and r["octets"]["gardee"] == 10
    assert [d["octets"] for d in r["doublons"]] == [5]
    ids = {f["id"]: f for f in r["ressources"]}
    assert ids["banque-a/bq.mov"]["classe"] == "permanente" and ids["banque-a/bq.mov"]["resolution"] == "1080p"
    assert r["artistes"]["a"]["objectif"] == [3, 5] and [p["id"] for p in r["prochaines"]] == ["r1"]
    assert [f["id"] for f in b.suggestions(r["ressources"], "a")] == ["r2", "r1"]


def test_un_seul_artiste_malgre_les_ecritures_differentes():
    m = {**media("r"), "artiste": "nom-x"}
    f = etat(m, cfg={"artistes": [{"cle": "nomx", "nom": "Nom-X"}]})
    assert f["artistes"] == ["nomx"]
