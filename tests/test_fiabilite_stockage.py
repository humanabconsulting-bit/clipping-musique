"""Fiabilité du stockage (02/01) : une seule clé par artiste, doublons reconnus entre TOUTES les Releases (référence au
lieu d'une copie), ressources de campagne à « fin confirmée + 5 jours », protection par nom même sans fichier,
14 jours comptés depuis une publication PROUVÉE, et enregistrements simultanés des deux workflows Buffer.
Rien ici ne supprime : si un test de ce fichier demande une suppression pour passer, c'est le test qui a tort."""
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from musique import acquisition, agence, bibliotheque_ressources as bibliotheque, commun, conservation, deposer, drive, medias, ressources

RACINE = Path(__file__).resolve().parent.parent
NOW = datetime(2031, 3, 10, 12, tzinfo=timezone.utc)
CFG = {"artistes": [{"cle": "nomx", "nom": "Nom-X", "accord": True}, {"cle": "autre", "nom": "Autre"}]}
QC = {"ok": True, "duree": 12.0, "genre": "video", "video": {"resolution": "1080p"}, "alertes": []}


def iso(jours=0.0):
    return (NOW - timedelta(days=jours)).isoformat()


@pytest.fixture
def donnees(tmp_path, monkeypatch):
    """Dépôt de données vide et réglages fictifs : rien n'est lu ni écrit ailleurs."""
    monkeypatch.setattr(commun, "DATA", tmp_path / "data")
    monkeypatch.setattr(commun, "reglages", lambda: CFG)
    monkeypatch.setattr(ressources, "EXISTANTS", None)
    return tmp_path


def fichier(dossier: Path, nom: str, contenu: bytes = b"contenu-a") -> Path:
    f = dossier / nom
    f.write_bytes(contenu)
    return f


# ------------------------------------------------------------------------------------------ 2. une clé par artiste
def test_une_seule_cle_par_artiste(donnees):
    for ecrit in ("nomx", "nom-x", "Nom-X", "NOM X", "Nom_X", "nomx "):
        assert commun.cle_artiste(ecrit) == "nomx", ecrit
    assert commun.cle_artiste("Invité Surprise") == "invitesurprise"        # inconnu des réglages : nom simplifié
    assert commun.cle_artiste("") == "" and commun.meme_artiste("nom-x", "Nom X") and not commun.meme_artiste("nomx", "autre")
    assert drive.cle_artiste("Nom-X", CFG["artistes"]) == "nomx"           # le dépôt Drive suit la même règle
    assert ressources.artiste_cle({"artiste_ou_streamer": "NOM X FT AUTRE"}) == "nomx"
    assert acquisition.release_cible("rushs", "nom-x") == "banque-nomx" and acquisition.release_cible("audio", "nom-x") == "sons"


def test_ecriture_normalisee_lecture_tolerante_historique_intact(donnees):
    ancienne = {"id": "MD00001", "artiste": "nom-x", "sha256": "vieux", "emplacements": [], "campagnes": ["c"]}
    reg = {"version": 1, "medias": {"MD00001": dict(ancienne)}}
    f, nouveau = medias.enregistrer(reg, fichier(donnees, "a.mp4"), artiste="Nom-X", type_media="rushs", controle=QC)
    assert nouveau and f["artiste"] == "nomx"                               # écriture : la clé des réglages
    assert reg["medias"]["MD00001"] == ancienne                             # l'historique n'est pas réécrit
    assert {m["id"] for m in medias.par_artiste(reg, "nomx")} == {"MD00001", f["id"]}      # lecture : les deux écritures
    assert medias.artiste_fiche(reg["medias"]["MD00001"]) == "nomx"


def test_le_chef_d_agence_retrouve_les_anciennes_fiches(donnees):
    fiche = {"id": "MD1", "artiste": "nom-x", "campagnes": ["c"], "type": "clip_officiel", "statut": "QUALITE_VERIFIEE",
             "qualite": {"ok": True, "video": {"resolution": "1080p"}}, "emplacements": ["release:entrees/a.mp4"]}
    assert agence.videos_campagne({"medias": {"MD1": fiche}}, "c", "nomx") == ["a.mp4"]
    assert agence.videos_campagne({"medias": {"MD1": fiche}}, "c", "autre") == []


# ------------------------------------------------------------------------------------------ 1. doublons entre Releases
def inventaire(*lieux, contenu=b"contenu-a"):
    import hashlib
    return {hashlib.sha256(contenu).hexdigest(): list(lieux)}


def test_inventaire_de_toutes_les_releases_et_choix_de_la_copie():
    inv = ressources.inventaire_releases(lambda: [{"tag": "banque-a", "nom": "a_x.mp4", "digest": "sha256:h1"},
                                                  {"tag": "entrees", "nom": "y.mp4", "digest": "sha256:h1"},
                                                  {"tag": "sons", "nom": "z.wav", "digest": None}])
    assert inv == {"h1": ["banque-a/a_x.mp4", "entrees/y.mp4"]}
    assert ressources.copie_existante("h1", "entrees", inv) == "release:entrees/y.mp4"       # la Release visée d'abord
    assert ressources.copie_existante("h1", "banque-b", inv) == "release:banque-a/a_x.mp4"
    assert ressources.copie_existante("h2", "banque-b", inv) is None and ressources.copie_existante("h1", "x", None) is None

    def panne():
        raise OSError("réseau")
    assert ressources.inventaire_releases(panne) == {}                      # illisible : envoi habituel, jamais de blocage


def test_meme_contenu_dans_une_autre_banque_reference_sans_envoi(donnees, monkeypatch):
    envois = []
    monkeypatch.setattr(deposer, "release_existe", lambda tag: True)
    monkeypatch.setattr(deposer, "deposer", lambda fs, rel, art: envois.append((fs[0].name, rel)) or [deposer.nom_propre(fs[0].name, art, rel)])
    f = fichier(donnees, "RUSH 1.mp4")
    # contrôle éteint (par défaut) : comportement d'avant, le fichier est envoyé
    assert ressources.ranger_release(f, "banque-nomx", "nomx") == "release:banque-nomx/nomx_rush-1.mp4" and len(envois) == 1
    # contrôle activé : le contenu existe déjà dans la banque d'un autre artiste → rattaché, AUCUN envoi
    ressources.activer_references(inventaire("banque-autre/autre_tiktok-1.mp4"))
    lieu = ressources.ranger_release(f, "banque-nomx", "nomx")
    assert lieu == "release:banque-autre/autre_tiktok-1.mp4" and len(envois) == 1
    assert ressources.est_reference(lieu, "banque-nomx", f, "nomx")
    assert json.loads((donnees / "data" / "banque_references.json").read_text()) == \
        {"banque-nomx": {"nomx_rush-1.mp4": "release:banque-autre/autre_tiktok-1.mp4"}}
    # un contenu nouveau est envoyé, puis reconnu par le fichier suivant du même passage
    g = fichier(donnees, "neuf.mp4", b"contenu-b")
    assert ressources.ranger_release(g, "banque-nomx", "nomx") == "release:banque-nomx/nomx_neuf.mp4" and len(envois) == 2
    assert ressources.ranger_release(fichier(donnees, "copie.mp4", b"contenu-b"), "entrees", "nomx") == "release:banque-nomx/nomx_neuf.mp4"
    assert len(envois) == 2


def test_fiche_du_registre_rattachee_a_l_emplacement_existant(donnees, monkeypatch):
    monkeypatch.setattr(deposer, "release_existe", lambda tag: True)
    monkeypatch.setattr(deposer, "deposer", lambda *a: pytest.fail("aucun envoi attendu"))
    monkeypatch.setattr(medias, "controler", lambda chemin, complet=False: dict(QC))
    ressources.activer_references(inventaire("banque-autre/autre_tiktok-1.mp4"))
    reg = {"version": 1, "medias": {}}
    r = acquisition.acquerir("https://exemple.test/x", artiste="nom-x", titre="T", type_media="rushs", campagne="c", reg=reg,
                             telecharger=lambda s, d: [fichier(Path(d), "RUSH 1.mp4")], ranger=ressources.ranger_release)
    f = r[0]["fiche"]
    assert f["emplacements"] == f["references"] == ["release:banque-autre/autre_tiktok-1.mp4"]
    assert f["artiste"] == "nomx" and f["artistes"] == ["nomx"] and "a_deposer" not in f and r[0]["statut"] == "QUALITE_VERIFIEE"


def test_depot_drive_dans_une_banque_reference(donnees, monkeypatch, tmp_path):
    monkeypatch.setattr(drive, "copie_locale", lambda api, f, dossier, sonder: fichier(Path(dossier), "video.mp4"))
    lieu = "release:banque-autre/autre_tiktok-1.mp4"
    statut, plus = drive._vers_banque(None, {}, "banque-nomx", "nomx", lambda *a: lieu, lambda tag: {}, None)
    assert statut == "DOUBLON" and plus["reference"] is True and plus["emplacement"] == lieu and plus["copie_de"] == lieu[8:]


def test_depot_manuel_separe_les_fichiers_deja_ranges(donnees):
    a, b = fichier(donnees, "Déjà Là.mp4"), fichier(donnees, "neuf.mp4", b"contenu-b")
    a_envoyer, refs = deposer.deja_ranges([a, b], "banque-nomx", "nomx", inventaire("banque-autre/autre_x.mp4"))
    assert a_envoyer == [b] and refs == {"nomx_deja-la.mp4": "release:banque-autre/autre_x.mp4"}
    assert deposer.deja_ranges([a, b], "banque-nomx", "nomx", None) == ([a, b], {})
    (donnees / "data").mkdir()
    (donnees / "data" / "medias.json").write_text(json.dumps({"medias": {"MD1": {"id": "MD1", "artiste": "nomx",
                                                  "a_deposer": {"release": "banque-nomx", "nom": "nomx_deja-la.mp4"}}}}))
    deposer.DONNEES, ancien = donnees, deposer.DONNEES
    try:
        assert deposer.noter_references(refs, "banque-nomx", "nomx") == 1
    finally:
        deposer.DONNEES = ancien
    m = json.loads((donnees / "data" / "medias.json").read_text())["medias"]["MD1"]
    assert m["emplacements"] == m["references"] == ["release:banque-autre/autre_x.mp4"] and "a_deposer" not in m


def test_le_montage_trouve_le_fichier_rattache(donnees, monkeypatch):
    from musique import banque as bq, visuels
    plan = {"duree": 20.0, "largeur": 1080, "hauteur": 1920, "tags": ["autre"], "type": "artiste", "artiste": "autre"}
    index = {"banque-autre": {"autre_tiktok-1.mp4": dict(plan)}, "banque-nomx": {}}
    refs = {"banque-nomx": {"nomx_rush-1.mp4": "release:banque-autre/autre_tiktok-1.mp4"}}
    assert bq.appliquer_references(index, "banque-nomx", refs) == 1 and bq.appliquer_references(index, "banque-nomx", refs) == 0
    e = index["banque-nomx"]["nomx_rush-1.mp4"]
    assert e["reference"] == "release:banque-autre/autre_tiktok-1.mp4" and e["artiste"] == "nomx" and e["duree"] == 20.0
    assert bq.reference("banque-nomx", "nomx_rush-1.mp4", index) == ("banque-autre", "autre_tiktok-1.mp4")
    assert bq.reference("banque-autre", "autre_tiktok-1.mp4", index) is None
    monkeypatch.setattr(bq, "lire_index", lambda: index)
    monkeypatch.setattr(bq, "DOSSIER", donnees / "banques")
    appels = []
    monkeypatch.setattr(bq.subprocess, "run", lambda cmd, **k: appels.append(cmd))
    bq.chemin_local("banque-nomx", "nomx_rush-1.mp4")                        # téléchargé là où il existe vraiment
    assert appels[0][:6] == ["gh", "release", "download", "banque-autre", "-p", "autre_tiktok-1.mp4"]
    seul = [p["nom"] for p in visuels.plans_banque("nomx", ["artiste"])]
    assert seul == ["nomx_rush-1.mp4"]                                       # montage de l'artiste seul : il a le fichier
    duo = [p["nom"] for p in visuels.plans_banque("nomx", ["artiste"], invites=["autre"])]
    assert duo == ["autre_tiktok-1.mp4"]                                     # avec l'invité : jamais deux fois le même contenu


# ------------------------------------------------------------------------------------------ 3. conservation
CAMPS = {"finie": {"statut": "TERMINEE", "date_fin": "2031-04-01", "historique": [{"vers": "TERMINEE", "le": iso(6)}]},
         "recente": {"statut": "TERMINEE", "historique": [{"vers": "TERMINEE", "le": iso(4.5)}]},
         "vive": {"statut": "REJOINTE", "date_fin": "2031-01-01"}, "pause": {"statut": "SUSPENDUE", "date_fin": "2031-01-01"},
         "perdue": {"statut": "INACCESSIBLE", "date_fin": "2031-01-01"}}


def ressource(i, camps, tag="entrees", **plus):
    return {"id": i, "artiste": "nomx", "type": "rushs", "nom_fichier": f"{i}.mov", "sha256": "h" + i, "campagnes": list(camps),
            "emplacements": [f"release:{tag}/{i}.mov"], **plus}


def monde(fiches, choix=None, clips=(), decisions=None, absents=()):
    assets = [{"tag": e.split(":")[1].split("/")[0], "nom": e.split("/")[-1], "taille": 10, "digest": "sha256:" + m["sha256"]}
              for m in fiches for e in m["emplacements"] if m["id"] not in absents]
    x = conservation.contexte(NOW, list(clips), decisions or {}, CAMPS, {}, {}, {}, {}, assets, choix)
    return {"medias": {m["id"]: m for m in fiches}}, x, assets


def proposees(fiches, **k):
    reg, x, _ = monde(fiches, **k)
    return [r["id"] for r in conservation.ressources_finies(reg, CAMPS, x)]


def test_l_ancien_delai_de_trente_jours_a_disparu():
    assert not hasattr(conservation, "JOURS_CAMPAGNE") and bibliotheque.JOURS_EPHEMERE == 5 and bibliotheque.PREAVIS_H == 24
    assert conservation.JOURS_PUBLIEE == 14
    assert "JOURS_CAMPAGNE" not in Path(conservation.__file__).read_text()


def test_ephemere_fin_confirmee_plus_cinq_jours_preavis_24h():
    assert proposees([ressource("a", ["finie"])]) == ["a"]                   # finie depuis 6 jours
    reg, x, assets = monde([ressource("a", ["finie"]), ressource("b", ["recente"])])
    r = conservation.proposer(x, assets, reg)
    assert [f["id"] for f in r["categories"]["ressource_campagne"]["fichiers"]] == ["a"] and r["simulation"] is True
    venir = r["ressources_a_venir"]["fichiers"]                              # finie depuis 4,5 jours : préavis, pas la liste
    assert [f["id"] for f in venir] == ["b"]
    fin = datetime.fromisoformat(venir[0]["expire_le"])
    assert fin == NOW + timedelta(days=0.5) and datetime.fromisoformat(venir[0]["prevenir_le"]) == fin - timedelta(hours=24)


def test_campagne_en_cours_suspendue_inaccessible_ou_inconnue_jamais_terminee():
    for camp in ("vive", "pause", "perdue", "inconnue"):
        assert proposees([ressource("a", [camp])]) == [], camp
    assert proposees([ressource("a", ["finie", "vive"])]) == []              # partagée : la DERNIÈRE campagne décide
    sans_date = dict(CAMPS, finie={"statut": "TERMINEE"})                   # terminée mais jamais constatée ni datée
    reg, x, _ = monde([ressource("a", ["finie"])])
    assert conservation.ressources_finies(reg, sans_date, x) == []


def test_permanente_reference_et_fichier_non_prouve_jamais_proposes():
    assert proposees([ressource("a", [], tag="banque-nomx")]) == []          # banque de l'artiste, hors campagne
    assert proposees([ressource("a", ["finie"])], choix={"permanents": {"a": {}}}) == []
    assert proposees([ressource("a", ["finie"])], choix={"prolongations": {"a": "2031-06-01"}}) == []
    assert proposees([ressource("a", ["finie"])], absents=("a",)) == []      # fichier introuvable : à vérifier
    ref = ressource("a", ["finie"], tag="banque-autre", references=["release:banque-autre/a.mov"])
    assert proposees([ref]) == []                                            # rattachée au fichier d'une autre banque
    reg, x, _ = monde([ref])
    assert bibliotheque.fiche(ref, bibliotheque.contexte(NOW, reg, [], {}, CAMPS, {}, [a for l in x["ou"].values() for a in l]))["etat"] == "gardee"


def test_aucune_suppression_dans_les_nouveaux_chemins():
    for module, fonctions in ((ressources, ("inventaire_releases", "copie_existante", "noter_reference", "ranger_release")),
                              (deposer, ("deja_ranges", "noter_references")), (medias, ("rattacher",)),
                              (conservation, ("ressources_finies", "proposer", "publication_effective"))):
        import inspect
        for nom in fonctions:
            source = inspect.getsource(getattr(module, nom))
            for interdit in ("unlink", "rmtree", "delete", "DELETE", "os.remove", "trash"):
                assert interdit not in source, (nom, interdit)


# ------------------------------------------------------------------------------------------ 4. protection par nom
def test_protection_par_nom_meme_sans_fichier():
    absente = {"id": "MD9", "artiste": "nomx", "type": "backstage", "nom_fichier": "PRISE_0001.MOV", "sha256": "h9",
               "campagnes": ["finie"], "emplacements": []}
    for cle in ("PRISE_0001", "prise_0001.mov", "MD9"):
        choix = {"proteges": {cle: {"note": "demande du propriétaire"}}}
        reg, x, _ = monde([absente], choix=choix)
        bx = bibliotheque.contexte(NOW, reg, [], {}, CAMPS, {}, [], choix)
        f = bibliotheque.fiche(absente, bx)
        assert f["etat"] == "a_verifier" and f["protection_manuelle"] and "protégée à la main" in f["retenue_par"], cle
        assert conservation.ressources_finies(reg, CAMPS, x) == []
    # sans protection, une fiche sans fichier n'est PAS proposée non plus (jamais « supprimable »)
    assert bibliotheque.fiche(absente, bibliotheque.contexte(NOW, {}, [], {}, CAMPS, {}, []))["etat"] == "a_verifier"
    # présente dans les Releases et protégée par son nom : retenue, même campagne finie depuis longtemps
    presente = ressource("PRISE_0002", ["finie"])
    assert proposees([presente]) == ["PRISE_0002"]
    assert proposees([presente], choix={"proteges": {"prise_0002": {}}}) == []
    assert proposees([presente], choix={"proteges": {"x": {"nom": "PRISE_0002.mov"}}}) == []


def test_nom_protege_pour_toute_liste_de_nettoyage_et_protection_orpheline():
    choix = {"proteges": {"PRISE_0001": {}}}
    assert bibliotheque.protege_nom("Dossier/prise_0001.MOV", choix) and bibliotheque.protege_nom("PRISE_0001", choix)
    assert not bibliotheque.protege_nom("PRISE_00011.MOV", choix) and not bibliotheque.protege_nom("", choix)
    bx = bibliotheque.contexte(NOW, {}, [], {}, CAMPS, {}, [], choix)
    assert bibliotheque.inventaire({"medias": {}}, bx)["protections_sans_fichier"] == ["PRISE_0001"]     # visible, à vérifier
    permanente = ressource("PRISE_0001", [], tag="banque-nomx")
    reg, x, assets = monde([permanente], choix=choix)
    inv = bibliotheque.inventaire(reg, bibliotheque.contexte(NOW, reg, [], {}, CAMPS, {}, assets, choix))
    assert inv["protections_sans_fichier"] == [] and inv["ressources"][0]["protection_manuelle"] and inv["ressources"][0]["etat"] == "gardee"


# ------------------------------------------------------------------------------------------ 7. « publie » ≠ en ligne
def test_quatorze_jours_comptes_depuis_une_publication_prouvee():
    d = {"statut": "publie", "publie_le": iso(20)}                           # envoyée à Buffer il y a 20 jours, aucun lien
    assert conservation.publication_effective(d) is None
    d.update(lien_tiktok="https://www.tiktok.com/@c/video/1", lien_verifie_le=iso(20))
    assert conservation.publication_effective(d) == iso(20)
    d["lien_verifie_le"] = iso(3)                                            # repostée à la main, lien prouvé il y a 3 jours
    assert conservation.publication_effective(d) == iso(3)
    d.update(lien_verifie_le=iso(20), publications={"@d": {"lien": "x", "publie_le": iso(2), "verifie_le": iso(2)}})
    assert conservation.publication_effective(d) == iso(2)                   # autre compte : la DERNIÈRE publication compte


def test_master_garde_si_la_preuve_a_moins_de_quatorze_jours():
    lien = "https://www.tiktok.com/@c/video/1"
    c = {"id": "i", "code": "M9001", "video": {"tag": "clips-2031-03", "nom": "m.mp4"}}
    base = {"statut": "publie", "publie_le": iso(20), "lien_tiktok": lien, "lien_verifie_le": iso(20), "lien_controle_le": iso(1)}
    a = [{"tag": "clips-2031-03", "nom": "m.mp4", "taille": 1, "digest": "h"}]
    st = {"releves": [{"lien": lien, "vues": 10, "le": iso(1)}]}

    def raisons(**plus):
        x = conservation.contexte(NOW, [c], {"i": {**base, **plus}}, {}, {}, st, {}, {}, a)
        return conservation.juger_code("M9001", x)[1]
    assert raisons() == []
    assert "publiée depuis moins de 14 jours" in raisons(lien_verifie_le=iso(5))
    assert "publiée depuis moins de 14 jours" in raisons(publications={"@d": {"publie_le": iso(1)}})
    assert "publication pas confirmée par un lien TikTok" in raisons(lien_tiktok=None)


def test_ressource_retenue_tant_que_l_envoi_buffer_n_est_pas_confirme():
    m = ressource("a", ["finie"])
    clip = {"id": "i", "code": "M9002", "plans": [{"nom": "a.mov", "depart": 0, "duree": 2}]}

    def etat(d):
        reg, x, assets = monde([m])
        return bibliotheque.fiche(m, bibliotheque.contexte(NOW, reg, [clip], {"i": d}, CAMPS, {}, assets))
    f = etat({"statut": "publie", "publie_le": iso(2), "buffer": {"b": {"post": "p", "prevu": iso(2)}}})
    assert f["etat"] == "retenue" and "publication pas encore confirmée" in f["retenue_par"][0]
    fait = {"statut": "publie", "publie_le": iso(9), "lien_tiktok": "https://www.tiktok.com/@c/video/1", "soumise_le": iso(8)}
    assert etat(fait)["etat"] == "supprimable"


# ------------------------------------------------------------------------------------------ 6. enregistrements simultanés
def etape(workflow: str, nom: str) -> str:
    etapes = yaml.safe_load((RACINE / ".github" / "workflows" / workflow).read_text())["jobs"]
    return next(e["run"] for j in etapes.values() for e in j["steps"] if e.get("name") == nom)


def git(dossier, *args):
    return subprocess.run(["git", "-C", str(dossier), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          capture_output=True, text=True, check=True).stdout


def passage(base: Path, nom: str, fichiers: dict) -> Path:
    """Un passage de workflow : sa copie du dépôt de données (dossier « donnees ») avec ses fichiers modifiés."""
    travail = base / nom
    git(base, "clone", "-q", str(base / "origine.git"), str(travail / "donnees"))
    for f, contenu in fichiers.items():
        (travail / "donnees" / "data" / f).write_text(json.dumps(contenu, indent=2) + "\n")
    return travail


def lancer(travail: Path, script: str):
    return subprocess.run(["bash", "-e", "-c", "sleep() { :; }; export -f sleep\n" + script], cwd=travail, capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(travail), "MESSAGE": "Publications programmées",
                               "GITHUB_WORKSPACE": str(RACINE)})


@pytest.fixture
def depot(tmp_path):
    git(tmp_path, "init", "-q", "--bare", "-b", "main", "origine.git")
    git(tmp_path, "clone", "-q", str(tmp_path / "origine.git"), "graine")
    (tmp_path / "graine" / "data").mkdir()
    for f, v in (("comptes_buffer.json", {"compte": {"ok": True, "le": "t0"}}), ("decisions.json", {"i": {"statut": "approuve"}})):
        (tmp_path / "graine" / "data" / f).write_text(json.dumps(v, indent=2) + "\n")
    git(tmp_path / "graine", "add", "-A")
    git(tmp_path / "graine", "commit", "-q", "-m", "départ")
    git(tmp_path / "graine", "push", "-q", "origin", "HEAD:main")
    return tmp_path


def etat_origine(depot, f):
    return json.loads(git(depot / "origine.git", "show", f"main:data/{f}"))


def test_publier_ne_perd_pas_ses_envois_si_le_controle_horaire_passe_avant(depot):
    publier = passage(depot, "publier", {"comptes_buffer.json": {"compte": {"ok": True, "le": "t-publier"}},
                                         "decisions.json": {"i": {"statut": "publie", "buffer": {"b": {"post": "p1"}}}}})
    comptes = passage(depot, "comptes", {"comptes_buffer.json": {"compte": {"ok": True, "le": "t-comptes"}}})
    assert lancer(comptes, etape("comptes-buffer.yml", "📊 Sauvegarde")).returncode == 0
    r = lancer(publier, etape("publier.yml", "📊 Sauvegarde"))
    assert r.returncode == 0, r.stderr
    assert etat_origine(depot, "decisions.json")["i"]["buffer"] == {"b": {"post": "p1"}}     # l'envoi Buffer est bien noté
    assert etat_origine(depot, "comptes_buffer.json")["compte"]["le"] == "t-comptes"


def test_le_controle_horaire_cede_sans_forcer_ni_echouer(depot):
    publier = passage(depot, "publier", {"comptes_buffer.json": {"compte": {"ok": True, "le": "t-publier"}},
                                         "decisions.json": {"i": {"statut": "publie"}}})
    comptes = passage(depot, "comptes", {"comptes_buffer.json": {"compte": {"ok": False, "le": "t-comptes"}}})
    assert lancer(publier, etape("publier.yml", "📊 Sauvegarde")).returncode == 0
    r = lancer(comptes, etape("comptes-buffer.yml", "📊 Sauvegarde"))
    assert r.returncode == 0 and "cédé" in r.stdout
    assert etat_origine(depot, "comptes_buffer.json")["compte"]["le"] == "t-publier"         # rien d'écrasé
    assert etat_origine(depot, "decisions.json")["i"]["statut"] == "publie"
    assert git(comptes / "donnees", "status", "--porcelain") == ""                            # copie propre, aucun rebase en cours


def test_conflit_sur_une_decision_reste_une_erreur_visible(depot):
    """Un VRAI conflit (décisions modifiées ailleurs) n'est jamais résolu en silence : le passage échoue comme avant."""
    publier = passage(depot, "publier", {"decisions.json": {"i": {"statut": "publie"}}})
    autre = passage(depot, "autre", {"decisions.json": {"i": {"statut": "rejete"}}})
    git(autre / "donnees", "commit", "-qam", "autre")
    git(autre / "donnees", "push", "-q")
    assert lancer(publier, etape("publier.yml", "📊 Sauvegarde")).returncode == 1
    assert etat_origine(depot, "decisions.json")["i"]["statut"] == "rejete"


def test_deux_videos_differentes_ne_se_bloquent_plus(depot):
    """02/01 : une vidéo programmée et sa voisine rattachée au même moment : les deux enregistrements sont gardés."""
    publier = passage(depot, "publier", {"decisions.json": {"i": {"statut": "publie", "buffer": {"b": {"post": "p1"}}}}})
    autre = passage(depot, "autre", {"decisions.json": {"i": {"statut": "approuve"}, "j": {"campagne": "c"}}})
    git(autre / "donnees", "commit", "-qam", "autre")
    git(autre / "donnees", "push", "-q")
    r = lancer(publier, etape("publier.yml", "📊 Sauvegarde"))
    assert r.returncode == 0, r.stderr
    assert etat_origine(depot, "decisions.json") == {"i": {"statut": "publie", "buffer": {"b": {"post": "p1"}}}, "j": {"campagne": "c"}}


def test_fusion_des_decisions_regle_exacte():
    sys.path.insert(0, str(RACINE / "outils"))
    from fusion_decisions import fusionner
    base = {"a": 1, "b": 1, "c": 1}
    assert fusionner(base, {"a": 2, "b": 1, "c": 1}, {"a": 1, "b": 3, "c": 1, "d": 4}) == ({"a": 2, "b": 3, "c": 1, "d": 4}, [])
    assert fusionner(base, {"a": 2, "b": 1, "c": 1}, {"a": 3, "b": 1, "c": 1})[1] == ["a"]
    assert fusionner(base, {"b": 1, "c": 1}, {"a": 3, "b": 1, "c": 1})[1] == ["a"]          # supprimée ici, modifiée là : conflit


def test_drive_et_chef_d_agence_gardent_leur_enregistrement(depot):
    for w in ("drive.yml", "agence.yml"):
        assert 'outils/pousser_donnees.sh"' in (RACINE / ".github" / "workflows" / w).read_text(), w
    drive_ = passage(depot, "drive", {"comptes_buffer.json": {"compte": {"ok": True, "le": "t-drive"}}, "medias.json": {"medias": {"MD1": {}}}})
    comptes = passage(depot, "comptes", {"comptes_buffer.json": {"compte": {"ok": True, "le": "t-comptes"}}})
    assert lancer(comptes, etape("comptes-buffer.yml", "📊 Sauvegarde")).returncode == 0
    r = lancer(drive_, etape("drive.yml", "📊 Sauvegarde"))
    assert r.returncode == 0, r.stderr
    assert etat_origine(depot, "medias.json") == {"medias": {"MD1": {}}} and etat_origine(depot, "comptes_buffer.json")["compte"]["le"] == "t-comptes"


def test_les_workflows_ne_suppriment_et_n_annulent_rien():
    script = (RACINE / "outils" / "pousser_donnees.sh").read_text()
    assert "--force" not in script and "push -f" not in script and " rm " not in script and "clean" not in script
    for w in ("comptes-buffer.yml", "publier.yml", "drive.yml", "agence.yml"):
        texte = (RACINE / ".github" / "workflows" / w).read_text()
        assert "--force" not in texte and "push -f" not in texte and "cancel-in-progress: true" not in texte
    assert yaml.safe_load((RACINE / ".github" / "workflows" / "publier.yml").read_text())["concurrency"] == \
        {"group": "musique-donnees", "cancel-in-progress": False}
