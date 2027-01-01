"""Import Google Drive (01/01) : format réel des fichiers sans extension, doublons, erreurs permanentes jamais
retentées à l'infini, synchronisation réussie / partielle / échouée, registre privé des erreurs."""
import io
import json
import shutil
import subprocess
import contextlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from musique import drive, medias, releves

T0 = datetime(2027, 1, 1, 18, 0, tzinfo=timezone.utc)
ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg absent")


def fabriquer(chemin: Path, genre: str) -> Path:
    base = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    video = ["-f", "lavfi", "-i", "testsrc=size=720x1280:rate=30:duration=2"]
    son = ["-f", "lavfi", "-i", "sine=frequency=440:duration=2"]
    cmd = {"mp4": video + son + ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "-f", "mp4"],
           "mov": video + ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-f", "mov"],
           "webm": video + ["-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "200k", "-f", "webm"],
           "mp3": son + ["-c:a", "libmp3lame", "-f", "mp3"],
           "wav": son + ["-f", "wav"],
           "png": ["-f", "lavfi", "-i", "testsrc=size=64x64:rate=1:duration=1", "-frames:v", "1", "-f", "image2"]}[genre]
    subprocess.run(base + cmd + [str(chemin)], check=True)
    return chemin


class FauxDrive(drive.Drive):
    """Drive en mémoire : `contenus` = identifiant → fichier local servi au téléchargement."""

    def __init__(self, dossiers: dict, contenus: dict):
        self.dossiers, self.contenus, self.telecharges = dossiers, contenus, []

    def enfants(self, parent):
        return [dict(f) for f in self.dossiers.get(parent, [])]

    def telecharger(self, fid, dest):
        self.telecharges.append(fid)
        src = self.contenus[fid]
        if isinstance(src, Exception):
            raise src
        shutil.copyfile(src, dest)
        return dest


def fiche(fid, nom, mime="video/mp4", md5=None, taille=None, sous="Lifestyle", campagne=None):
    # taille absente par défaut : la copie téléchargée est désormais comparée à la taille annoncée par Drive
    return {"id": fid, "name": nom, "mimeType": mime, "md5Checksum": md5 or f"md5-{fid}",
            **({} if taille is None else {"size": str(taille)}), "sous": sous, "campagne": campagne}


def etat_vide():
    return {"base": {"Lifestyle": "L"}, "importes": {}}


# ------------------------------------------------------------------ format réel
@ffmpeg
def test_format_reel_lu_dans_le_contenu(tmp_path):
    assert drive.extension_reelle(fabriquer(tmp_path / "sans extension", "mp4"), "video/mp4") == ".mp4"
    assert drive.extension_reelle(fabriquer(tmp_path / "iphone", "mov"), "video/quicktime") == ".mov"
    assert drive.extension_reelle(fabriquer(tmp_path / "web", "webm"), "video/webm") == ".webm"
    assert drive.extension_reelle(fabriquer(tmp_path / "son", "mp3"), "") == ".mp3"
    assert drive.extension_reelle(fabriquer(tmp_path / "onde", "wav"), "application/octet-stream") == ".wav"
    # le type annoncé par Google ne suffit jamais : une image ou un texte étiquetés « vidéo » sont refusés
    assert drive.extension_reelle(fabriquer(tmp_path / "image", "png"), "video/mp4") is None
    (tmp_path / "texte").write_text("ceci n'est pas une vidéo")
    assert drive.extension_reelle(tmp_path / "texte", "video/mp4") is None


def test_nom_de_la_copie():
    f = lambda nom, mime="video/mp4": {"id": "ABCDEFGHIJKL", "name": nom, "mimeType": mime}   # noqa: E731
    assert drive.nom_fichier(f("3 bugatti qui roule doucement le soir")) == "3 bugatti qui roule doucement le soir.mp4"
    assert drive.nom_fichier(f("NIAKS RUSH")) == "NIAKS RUSH.mp4"
    assert drive.nom_fichier(f("clip v1.2", "video/quicktime")) == "clip v1.2.mov"      # « .2 » n'est pas une extension
    assert drive.nom_fichier(f("Ratata.WAV", "audio/wav")) == "Ratata.WAV"
    assert drive.nom_fichier(f("x.m4v")) == "x.m4v"                                       # même famille : inchangé
    assert drive.nom_fichier(f("faux.mp4"), ".webm") == "faux.webm"
    assert drive.nom_fichier(f(" .mp3", "audio/mpeg")) == "depot-ABCDEFGHIJ.mp3"
    assert drive.nom_fichier(f("notes.txt", "text/plain")) == "notes.txt"


@ffmpeg
def test_copie_renommee_original_intact(tmp_path):
    src = fabriquer(tmp_path / "origine", "mp4")
    avant = src.read_bytes()
    api = FauxDrive({}, {"F1": src})
    (tmp_path / "copie").mkdir()
    dest = drive.copie_locale(api, fiche("F1", "Video avec des voitures montre femme ect"), tmp_path / "copie")
    assert dest.name == "Video avec des voitures montre femme ect.mp4" and dest.read_bytes() == avant
    assert src.name == "origine" and src.read_bytes() == avant          # rien n'est renommé ni modifié côté source


@ffmpeg
def test_erreurs_classees(tmp_path):
    (tmp_path / "t").write_text("pas une vidéo")
    (tmp_path / "vide").write_bytes(b"")
    api = FauxDrive({}, {"T": tmp_path / "t", "V": tmp_path / "vide", "R": ConnectionError("coupure")})
    d = tmp_path / "c"
    d.mkdir()
    for fid, cause, kw in (("T", "FORMAT_NON_RECONNU", {}), ("V", "FICHIER_VIDE", {}), ("R", "TELECHARGEMENT", {}),
                           ("G", "TROP_GROS", {"taille": 3_000_000_000})):
        with pytest.raises(drive.ErreurImport) as e:
            drive.copie_locale(api, fiche(fid, "fichier", **kw), d)
        assert e.value.cause == cause
    assert "G" not in api.telecharges                                   # trop gros : refusé AVANT le téléchargement


# ------------------------------------------------------------------ import, doublons
@ffmpeg
def test_lifestyle_sans_extension_importe(tmp_path):
    src = fabriquer(tmp_path / "v", "mp4")
    api, etat, recus = FauxDrive({}, {"F1": src}), etat_vide(), []
    ranger = lambda f, tag, cle: recus.append((f.name, f.suffix, tag)) or f"release:{tag}/{f.name}"   # noqa: E731
    f = fiche("F1", "3 bugatti qui roule doucement le soir")
    assert drive.importer(api, f, {}, etat, {}, ranger=ranger, maintenant=T0, deja=lambda tag: {}) == "LIFESTYLE_DEPOSE"
    assert recus == [("3 bugatti qui roule doucement le soir.mp4", ".mp4", "banque-generale")]
    assert etat["importes"]["F1"] == "md5-F1" and etat["fichiers"]["F1"]["statut"] == "LIFESTYLE_DEPOSE"
    assert drive.a_tenter(f, etat, T0) == "deja" and not etat.get("erreurs")


@ffmpeg
def test_doublon_de_contenu_jamais_renvoye(tmp_path):
    src = fabriquer(tmp_path / "v", "mp4")
    sha = medias.empreinte(src)
    api, etat, recus = FauxDrive({}, {"F1": src, "F2": src}), etat_vide(), []
    ranger = lambda f, tag, cle: recus.append(f.name) or "release:x"                    # noqa: E731
    # 1) la même vidéo est déjà dans la banque (empreinte GitHub) : rien n'est renvoyé
    s = drive.importer(api, fiche("F1", "NIAKS RUSH", sous="Artistes", campagne="niaks"), {}, etat, {}, ranger=ranger,
                       maintenant=T0, deja=lambda tag: {sha: "niaks_rush.mp4"})
    assert s == "DOUBLON" and recus == [] and etat["fichiers"]["F1"]["copie_de"] == "niaks_rush.mp4"
    assert etat["importes"]["F1"] == "md5-F1"                                           # noté : plus jamais retenté
    # 2) même contenu (md5 Drive) déposé deux fois au même endroit : pas même téléchargé la seconde fois
    etat, api = etat_vide(), FauxDrive({}, {"A": src, "B": src})
    drive.importer(api, fiche("A", "a.mp4", md5="M"), {}, etat, {}, ranger=ranger, maintenant=T0, deja=lambda tag: {})
    assert drive.importer(api, fiche("B", "copie de a.mp4", md5="M"), {}, etat, {}, ranger=ranger, maintenant=T0,
                          deja=lambda tag: {}) == "DOUBLON"
    assert api.telecharges == ["A"]
    # 3) même contenu, mais dans un AUTRE dossier (banque d'un artiste) : ce n'est pas un doublon
    assert drive.doublon_drive(fiche("C", "a.mp4", md5="M", sous="Artistes", campagne="niaks"), etat) is None


@ffmpeg
def test_campagne_sans_extension_et_copie_deja_au_registre(tmp_path, monkeypatch):
    monkeypatch.setattr(drive, "DATA", tmp_path)
    src = fabriquer(tmp_path / "rush", "mp4")
    api, etat, recus = FauxDrive({}, {"F1": src, "F2": src}), etat_vide(), []
    reg = {"medias": {}, "suivant": 1}
    reg = medias.charger(tmp_path / "medias.json")
    ranger = lambda f, tag, cle: recus.append(f.name) or f"release:{tag}/{f.name}"     # noqa: E731
    camp = {"c1": {"titre": "LECRIME FT NIAKS - DAY-DATE"}}
    f1 = fiche("F1", "NIAKS RUSH", sous="Rushs", campagne="c1")
    assert drive.importer(api, f1, camp, etat, reg, ranger=ranger, maintenant=T0) == "QUALITE_VERIFIEE"
    assert len(recus) == 1 and recus[0].endswith(".mp4") and len(reg["medias"]) == 1
    # le même contenu redéposé sous un autre nom : reconnu par son empreinte, rien n'est renvoyé
    f2 = fiche("F2", "NIAKS RUSH (1)", sous="Rushs", campagne="c1")
    assert drive.importer(api, f2, camp, etat, reg, ranger=ranger, maintenant=T0) == "DOUBLON"
    assert len(recus) == 1 and len(reg["medias"]) == 1 and etat["importes"]["F2"] == "md5-F2"


def test_non_media_note_une_fois():
    api, etat = FauxDrive({}, {}), etat_vide()
    f = fiche("P", "pochette.jpg", mime="image/jpeg")
    assert drive.importer(api, f, {}, etat, {}, maintenant=T0) == "NON_MEDIA"
    assert api.telecharges == [] and drive.a_tenter(f, etat, T0) == "deja" and not etat.get("erreurs")


# ------------------------------------------------------------------ tentatives
@ffmpeg
def test_erreur_permanente_jamais_retentee(tmp_path):
    (tmp_path / "t").write_text("pas une vidéo")
    api, etat = FauxDrive({"L": [fiche("T", "mystere")]}, {"T": tmp_path / "t"}), etat_vide()
    f = fiche("T", "mystere")
    assert drive.importer(api, f, {}, etat, {}, maintenant=T0) == "ERREUR:FORMAT_NON_RECONNU"
    e = etat["erreurs"]["T"]
    assert e["permanente"] and e["tentatives"] == 1 and e["prochaine"] is None and e["nom"] == "mystere"
    assert e["premiere"] == e["derniere"] == "2027-01-01T18:00:00+00:00" and e["resolution"]
    for jours in (0, 1, 30, 365):                                       # plus AUCUN essai, quel que soit le délai
        assert drive.nouveaux(api, etat, T0 + timedelta(days=jours)) == []
    assert api.telecharges == ["T"]
    # le propriétaire remplace le fichier dans Drive (contenu différent) : on repart de zéro
    api.dossiers["L"] = [fiche("T", "mystere", md5="nouveau")]
    assert [x["id"] for x in drive.nouveaux(api, etat, T0)] == ["T"]
    assert drive.importer(api, fiche("T", "mystere", md5="nouveau"), {}, etat, {}, maintenant=T0) == "ERREUR:FORMAT_NON_RECONNU"
    assert etat["erreurs"]["T"]["tentatives"] == 1


def test_erreur_passagere_cinq_essais_espaces():
    api, etat = FauxDrive({}, {"R": ConnectionError("coupure")}), etat_vide()
    f, t = fiche("R", "video.mp4"), T0
    delais = []
    for n in range(1, drive.ESSAIS_MAX + 1):
        assert drive.a_tenter(f, etat, t) == "importer"
        assert drive.importer(api, f, {}, etat, {}, maintenant=t) == "ERREUR:TELECHARGEMENT"
        e = etat["erreurs"]["R"]
        assert e["tentatives"] == n and not e["permanente"]
        if n < drive.ESSAIS_MAX:
            suite = datetime.fromisoformat(e["prochaine"])
            delais.append((suite - t).total_seconds() / 60)
            assert drive.a_tenter(f, etat, suite - timedelta(minutes=1)) == "attente"
            t = suite
    assert delais == [30, 60, 120, 240]
    assert etat["erreurs"]["R"]["prochaine"] is None
    assert drive.a_tenter(f, etat, t + timedelta(days=90)) == "action"  # fini : attend une action, plus de boucle
    assert len(api.telecharges) == drive.ESSAIS_MAX


def test_actions_de_studio_appliquees_une_fois():
    etat = etat_vide()
    f = fiche("T", "mystere")
    drive.noter_erreur(etat, f, "FORMAT_NON_RECONNU", "x", T0)
    actions = {"actions": {"T": {"action": "reessayer", "le": "2027-01-02T10:00:00Z"}, "ZZ": {"action": "ignorer", "le": "a"}}}
    assert drive.appliquer_actions(etat, actions, T0) == 1
    assert drive.a_tenter(f, etat, T0) == "importer" and etat["erreurs"]["T"]["tentatives"] == 0
    drive.noter_erreur(etat, f, "FORMAT_NON_RECONNU", "x", T0)          # le nouvel essai échoue encore
    assert drive.appliquer_actions(etat, actions, T0) == 0              # la MÊME demande ne relance pas une 2e fois
    assert drive.a_tenter(f, etat, T0) == "action"
    assert drive.appliquer_actions(etat, {"actions": {"T": {"action": "ignorer", "le": "2027-01-03T10:00:00Z"}}}, T0) == 1
    assert drive.a_tenter(f, etat, T0) == "ignore"
    assert drive.bilan(etat, [f], {}, T0)["etat"] == "reussie"          # ignoré par le propriétaire : plus une erreur


# ------------------------------------------------------------------ bilan et surveillance
def test_bilan_reussie_partielle_echouee():
    f1, f2 = fiche("A", "a.mp4", taille=100), fiche("B", "b", taille=50)
    etat = etat_vide()
    assert drive.bilan(etat, [f1], {"LIFESTYLE_DEPOSE": 1}, T0)["etat"] == "reussie"
    assert etat["volume"]["octets"] == 100
    drive.noter_erreur(etat, f2, "FORMAT_NON_RECONNU", "", T0)
    b = drive.bilan(etat, [f1, f2], {"LIFESTYLE_DEPOSE": 1, "ERREUR:FORMAT_NON_RECONNU": 1}, T0)
    assert (b["etat"], b["erreurs"], b["action_requise"], b["importes"]) == ("partielle", 1, 1, 1)
    # au passage suivant rien n'est tenté, mais l'erreur est TOUJOURS là : ce n'est pas « réussie »
    assert drive.bilan(etat, [f1, f2], {}, T0)["etat"] == "partielle"
    # le seul fichier tenté échoue, mais le dossier a été relu : « partielle » (« échouée » = dossier illisible)
    assert drive.bilan(etat, [f1, f2], {"ERREUR:TELECHARGEMENT": 1}, T0)["etat"] == "partielle"
    assert drive.bilan(etat, [], {}, T0, lecture_ok=False, cause="lecture impossible")["etat"] == "echouee"
    assert "B" in etat["erreurs"]                                       # une lecture ratée n'efface aucune erreur
    assert drive.bilan(etat, [f1], {}, T0)["etat"] == "reussie"         # fichier retiré du Drive : erreur close
    assert "B" in etat["erreurs_closes"] and "B" not in etat["erreurs"]


def test_surveillance_ne_dit_plus_ok_avec_des_erreurs():
    debut, now = T0 - timedelta(minutes=5), T0
    ok = {"dernier_passage": T0.isoformat(), "importes": {"a": 1}, "synchro": {"etat": "reussie", "erreurs": 0, "le": T0.isoformat()}}
    part = {**ok, "synchro": {"etat": "partielle", "erreurs": 3, "action_requise": 2, "le": T0.isoformat()}}
    ko = {"dernier_passage": (T0 - timedelta(hours=9)).isoformat(), "importes": {},
          "synchro": {"etat": "echouee", "cause": "lecture du dossier impossible (HTTPError)", "le": T0.isoformat()}}
    assert releves.effet("drive", {}, {"drive": ok}, now, debut) == (True, "dossier relu")
    r = releves.effet("drive", {}, {"drive": part}, now, debut)
    # le dossier a été relu (fraîcheur) ; l'attention est portée par le service drive, plus bas
    assert r[0] is True and "3 import(s) en erreur" in r[1] and "2 à traiter" in r[1]
    assert releves.effet("drive", {}, {"drive": ko}, now, debut)[0] is False
    assert releves.service_drive(ok)["etat"] == "ok"
    assert releves.service_drive(part)["etat"] == "attention" and releves.service_drive(part)["action_requise"] == 2
    assert releves.service_drive(ko)["etat"] == "panne"
    assert releves.service_drive({"dernier_passage": T0.isoformat(), "importes": {}})["etat"] == "ok"   # ancien fichier d'état


# ------------------------------------------------------------------ passage complet
@ffmpeg
def test_passage_complet_journal_sans_nom(tmp_path, monkeypatch):
    bon, mauvais = fabriquer(tmp_path / "bon", "mp4"), tmp_path / "mauvais"
    mauvais.write_text("pas une vidéo")
    api = FauxDrive({"L": [fiche("F1", "3 bugatti qui roule doucement le soir"), fiche("F2", "SECRET-DU-PROPRIETAIRE")]},
                    {"F1": bon, "F2": mauvais})
    api.creer_dossier = lambda nom, parent: {"Lifestyle": "L"}.get(nom, "D-" + nom)
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.chdir(tmp_path)
    for mod in (drive,):
        monkeypatch.setattr(mod, "DATA", data)
    monkeypatch.setattr(drive, "ETAT", data / "drive.json")
    monkeypatch.setattr(drive, "ACTIONS", data / "drive_actions.json")
    monkeypatch.setattr(drive, "reglages", lambda: {"drive": {"actif": True, "racine": "R"}, "artistes": []})
    monkeypatch.setattr(drive.Drive, "depuis_env", classmethod(lambda cls: api))
    monkeypatch.setattr(drive, "preparer_football", lambda *a, **k: None)
    monkeypatch.setattr(drive, "empreintes_release", lambda tag: {})
    from musique import ressources, suspensions
    monkeypatch.setattr(suspensions, "charger", lambda *_: set())
    envoyes = []
    monkeypatch.setattr(ressources, "ranger_release", lambda f, tag, cle: envoyes.append(f.name) or f"release:{tag}/{f.name}")
    monkeypatch.setattr(medias, "charger", lambda *a, **k: {"medias": {}, "suivant": 1})
    monkeypatch.setattr(medias, "sauver", lambda *a, **k: None)
    sortie = io.StringIO()
    with contextlib.redirect_stdout(sortie):
        assert drive.main(["--ranger"]) == 0
    texte = sortie.getvalue()
    assert envoyes == ["3 bugatti qui roule doucement le soir.mp4"]
    assert "SYNCHRO_DRIVE partielle : 1 importé(s), 0 doublon(s), 1 en erreur (dont 1 à traiter" in texte
    assert "FORMAT_NON_RECONNU 1" in texte
    assert "bugatti" not in texte and "SECRET" not in texte             # journal public : aucun nom de fichier
    assert (tmp_path / "synchro_drive.txt").read_text().strip() == "partielle"
    etat = json.loads((data / "drive.json").read_text())
    assert etat["erreurs"]["F2"]["nom"] == "SECRET-DU-PROPRIETAIRE" and etat["synchro"]["etat"] == "partielle"
    # passage suivant : rien n'est retéléchargé, et l'erreur reste affichée
    api.telecharges.clear()
    with contextlib.redirect_stdout(io.StringIO()):
        drive.main(["--ranger"])
    assert api.telecharges == [] and (tmp_path / "synchro_drive.txt").read_text().strip() == "partielle"


# ------------------------------------------------------------------ défauts corrigés après relecture (01/01)
CAMP = {"c1": {"id": "c1", "titre": "Artiste - Morceau", "artiste_ou_streamer": "Artiste", "statut": "REJOINTE"}}


def _rangeur(suite, appels):
    def ranger(fichier, tag, art):
        appels.append(fichier.name)
        if suite and suite.pop(0) != "ok":
            raise RuntimeError("HTTP 502")
        return f"release:{tag}/{fichier.name}"
    return ranger


@ffmpeg
def test_campagne_envoi_rate_repris_pas_doublon(tmp_path, monkeypatch):
    monkeypatch.setattr(drive, "DATA", tmp_path)
    api, etat, appels = FauxDrive({}, {"F1": fabriquer(tmp_path / "rush", "mp4")}), etat_vide(), []
    reg = medias.charger(tmp_path / "medias.json")
    ranger = _rangeur(["ko", "ko", "ok"], appels)
    f = fiche("F1", "NIAKS RUSH", sous="Clips", campagne="c1")
    assert drive.importer(api, f, CAMP, etat, reg, ranger=ranger, maintenant=T0) == "ERREUR:ENVOI_REFUSE"
    (m,) = reg["medias"].values()
    assert m["emplacements"] == [] and m["a_deposer"] and "F1" not in etat["importes"]
    # 2e passage : l'envoi échoue encore → l'erreur RESTE (avant : « DOUBLON », erreur effacée, fichier jamais rangé)
    t = T0 + timedelta(hours=1)
    assert drive.a_tenter(f, etat, t) == "importer"
    assert drive.importer(api, f, CAMP, etat, reg, ranger=ranger, maintenant=t) == "ERREUR:ENVOI_REFUSE"
    assert etat["erreurs"]["F1"]["tentatives"] == 2 and etat["erreurs"]["F1"]["derniere"] == drive._iso(t)
    assert "F1" not in etat["importes"] and drive.bilan(etat, [f], {}, t)["etat"] == "partielle"
    # 3e passage : retéléchargé, rangé, emplacement inscrit, a_deposer retiré
    t += timedelta(hours=2)
    assert drive.importer(api, f, CAMP, etat, reg, ranger=ranger, maintenant=t) == "QUALITE_VERIFIEE"
    assert len(api.telecharges) == 3 and len(appels) == 3 and len(reg["medias"]) == 1
    assert m["emplacements"] == ["release:banque-artiste/NIAKS RUSH.mp4"] and "a_deposer" not in m
    assert etat["importes"]["F1"] == "md5-F1" and not etat["erreurs"] and etat["fichiers"]["F1"]["media"] == m["id"]
    # ensuite seulement, la fiche complète vaut « déjà là » : plus aucun téléchargement
    etat["importes"].pop("F1")
    assert drive.importer(api, f, CAMP, etat, reg, ranger=ranger, maintenant=t) == "DOUBLON" and len(api.telecharges) == 3


@ffmpeg
def test_campagne_reessayer_apres_qualite_refusee_garde_l_erreur(tmp_path, monkeypatch):
    monkeypatch.setattr(drive, "DATA", tmp_path)
    vrai = medias.controler
    monkeypatch.setattr(medias, "controler", lambda ch, complet=False, sonde=None: {**vrai(ch), "ok": False, "alertes": ["trop basse"]})
    api, etat = FauxDrive({}, {"F1": fabriquer(tmp_path / "clip", "mp4")}), etat_vide()
    reg = medias.charger(tmp_path / "medias.json")
    f = fiche("F1", "clip officiel", sous="Clips", campagne="c1")
    ranger = _rangeur([], [])
    assert drive.importer(api, f, CAMP, etat, reg, ranger=ranger, maintenant=T0) == "ERREUR:QUALITE_REFUSEE"
    assert drive.appliquer_actions(etat, {"actions": {"F1": {"action": "reessayer", "le": "a"}}}, T0) == 1
    assert drive.a_tenter(f, etat, T0) == "importer"
    assert drive.importer(api, f, CAMP, etat, reg, ranger=ranger, maintenant=T0) == "ERREUR:QUALITE_REFUSEE"   # avant : DOUBLON
    assert etat["erreurs"]["F1"]["permanente"] and "F1" not in etat["importes"] and len(reg["medias"]) == 1


@ffmpeg
def test_campagne_fichier_remplace_meme_identifiant_relu(tmp_path, monkeypatch):
    monkeypatch.setattr(drive, "DATA", tmp_path)
    v1, v2 = fabriquer(tmp_path / "v1", "mp4"), fabriquer(tmp_path / "v2", "mov")
    api, etat, appels = FauxDrive({}, {"F1": v1}), etat_vide(), []
    reg = medias.charger(tmp_path / "medias.json")
    ranger = _rangeur([], appels)
    assert drive.importer(api, fiche("F1", "clip", sous="Clips", campagne="c1", md5="ancien"), CAMP, etat, reg,
                          ranger=ranger, maintenant=T0) == "QUALITE_VERIFIEE"
    api.contenus["F1"] = v2                             # nouvelle version dans Drive : même identifiant, autre contenu
    f2 = fiche("F1", "clip", mime="video/quicktime", sous="Clips", campagne="c1", md5="nouveau")
    assert drive.a_tenter(f2, etat, T0) == "importer"
    assert drive.importer(api, f2, CAMP, etat, reg, ranger=ranger, maintenant=T0) == "QUALITE_VERIFIEE"      # avant : DOUBLON, rien lu
    assert api.telecharges == ["F1", "F1"] and appels == ["clip.mp4", "clip.mov"] and len(reg["medias"]) == 2
    ancien, neuf = reg["medias"].values()
    assert ancien["urls"] == [] and len(neuf["urls"]) == 1 and neuf["sha256"] == medias.empreinte(v2)
    assert etat["importes"]["F1"] == "nouveau"


@ffmpeg
def test_campagne_meme_contenu_jamais_range_n_est_pas_un_doublon(tmp_path, monkeypatch):
    monkeypatch.setattr(drive, "DATA", tmp_path)
    src = fabriquer(tmp_path / "rush", "mp4")
    api, etat, appels = FauxDrive({}, {"F1": src, "F2": src}), etat_vide(), []
    reg = medias.charger(tmp_path / "medias.json")
    ranger = _rangeur(["ko", "ok"], appels)
    assert drive.importer(api, fiche("F1", "a", sous="Rushs", campagne="c1"), CAMP, etat, reg, ranger=ranger, maintenant=T0) == "ERREUR:ENVOI_REFUSE"
    f2 = fiche("F2", "b", sous="Rushs", campagne="c1")
    assert drive.importer(api, f2, CAMP, etat, reg, ranger=ranger, maintenant=T0) == "ERREUR:ENVOI_REFUSE"   # pas « doublon » d'un fichier absent
    assert drive.importer(api, f2, CAMP, etat, reg, ranger=ranger, maintenant=T0) == "QUALITE_VERIFIEE"
    assert len(reg["medias"]) == 1 and next(iter(reg["medias"].values()))["emplacements"]


def test_formats_acceptes_par_le_stockage():
    from musique import deposer
    assert (drive.EXT_MEDIA | medias.EXT_VIDEO | medias.EXT_AUDIO) <= set(deposer.EXTENSIONS)


def test_collision_de_nom_dans_la_banque(tmp_path, monkeypatch):
    envois = []
    api = FauxDrive({}, {"F1": tmp_path / "a", "F2": tmp_path / "b", "F3": tmp_path / "c", "F4": tmp_path / "d"})
    for n in "abcd":
        (tmp_path / n).write_bytes(n.encode() * 50)
    ranger = lambda f, tag, cle: envois.append(deposer.nom_propre(f.name, cle, tag)) or f"release:{tag}/{envois[-1]}"   # noqa: E731
    from musique import deposer
    monkeypatch.setattr(drive, "creer_banque", lambda tag: None)
    sonder = lambda ch: {"format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2"}, "streams": [{"codec_type": "video", "codec_name": "h264"}]}   # noqa: E731
    etat, cache = etat_vide(), {"x": "niaks_deja.mp4"}
    for fid, nom in (("F1", "clip.mp4"), ("F2", "clip"), ("F3", "نياكس"), ("F4", "deja")):
        assert drive.importer(api, fiche(fid, nom, sous="Artistes", campagne="niaks"), {}, etat, {}, ranger=ranger,
                              maintenant=T0, deja=lambda tag: cache, sonder=sonder) == "ARTISTE_DEPOSE"
    assert envois[0] == "niaks_clip.mp4" and len(set(envois)) == 4       # avant : le 2e écrasait le 1er (--clobber)
    assert all(e.startswith("niaks_") and e.endswith(".mp4") and len(e) > len("niaks_.mp4") for e in envois)
    assert envois[1].startswith("niaks_clip-") and envois[3].startswith("niaks_deja-")


@ffmpeg
def test_video_mjpeg_reste_une_video_et_pochette_ecartee(tmp_path):
    v = tmp_path / "rush"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=2",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:v", "mjpeg", "-c:a", "pcm_s16le", "-f", "mov", str(v)], check=True)
    assert drive.extension_reelle(v, "video/quicktime") == ".mov"      # avant : « .m4a » (prise pour un son)
    img, son = fabriquer(tmp_path / "p.png", "png"), tmp_path / "son"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-i", str(img),
                    "-map", "0:a", "-map", "1:v", "-c:a", "libmp3lame", "-c:v", "mjpeg", "-disposition:v", "attached_pic",
                    "-id3v2_version", "3", "-f", "mp3", str(son)], check=True)
    assert drive.extension_reelle(son, "audio/mpeg") == ".mp3"         # la pochette intégrée n'en fait pas une vidéo


def test_copie_incomplete_ou_differente_est_passagere(tmp_path):
    import hashlib
    src = tmp_path / "s"
    src.write_bytes(b"x" * 500)
    api, d = FauxDrive({}, {"F1": src}), tmp_path / "c"
    d.mkdir()
    ok = lambda ch: {"format": {"format_name": "mp3"}, "streams": [{"codec_type": "audio", "codec_name": "mp3"}]}   # noqa: E731
    for f in (fiche("F1", "son.mp3", taille=900), fiche("F1", "son.mp3", taille=500, md5="0" * 32)):
        with pytest.raises(drive.ErreurImport) as e:
            drive.copie_locale(api, f, d, ok)
        assert e.value.cause == "TELECHARGEMENT" and "TELECHARGEMENT" in drive.PASSAGERES
    bon = fiche("F1", "son.mp3", taille=500, md5=hashlib.md5(b"x" * 500).hexdigest())
    assert drive.copie_locale(api, bon, d, ok).name == "son.mp3"


def test_bilan_campagne_archivee_et_fichier_deplace():
    etat = etat_vide()
    etat["campagnes"] = {"c1": {"archive": "2027-01-01T10:00:00+00:00"}}
    drive.noter_erreur(etat, fiche("A", "a", sous="Clips", campagne="c1"), "QUALITE_REFUSEE", "", T0)
    drive.noter_erreur(etat, fiche("B", "b"), "FORMAT_NON_RECONNU", "", T0)
    drive.bilan(etat, [], {}, T0)
    clos = etat["erreurs_closes"]
    assert clos["A"]["clos"] == "campagne archivée" and "retire_le" not in clos["A"]      # avant : « retiré », ce qui est faux
    assert clos["B"]["clos"] == "fichier retiré du Drive" and clos["B"]["retire_le"]
    # fichier déplacé (même identifiant, même contenu) : retenté au nouvel endroit, importé ou en erreur
    etat = etat_vide()
    f = fiche("F", "v.mp4")
    drive.noter_import(etat, f, "LIFESTYLE_DEPOSE", T0)
    assert drive.a_tenter(f, etat, T0) == "deja"
    ailleurs = {**f, "sous": "Artistes", "campagne": "niaks"}
    assert drive.a_tenter(ailleurs, etat, T0) == "importer"
    etat = etat_vide()
    drive.noter_erreur(etat, f, "FORMAT_NON_RECONNU", "", T0)
    assert drive.a_tenter(f, etat, T0) == "action" and drive.a_tenter(ailleurs, etat, T0) == "importer"
    assert drive.noter_erreur(etat, ailleurs, "FORMAT_NON_RECONNU", "", T0)["tentatives"] == 1
    assert drive.a_tenter({"id": "V", "md5Checksum": "m", "sous": "Lifestyle", "campagne": None}, {"importes": {"V": "m"}}, T0) == "deja"   # ancien état


def test_contrat_des_actions_de_studio():
    f, etat = fiche("T", "mystere"), etat_vide()
    drive.noter_erreur(etat, f, "FORMAT_NON_RECONNU", "x", T0)
    sans_date = {"actions": {"T": {"action": "ignorer"}}}
    assert drive.appliquer_actions(etat, sans_date, T0) == 1            # avant : jamais appliquée sans champ « le »
    assert etat["erreurs"]["T"]["ignore"] is True and drive.a_tenter(f, etat, T0) == "ignore"
    assert drive.appliquer_actions(etat, sans_date, T0) == 0            # … et une seule fois
    t = T0 + timedelta(hours=3)
    assert drive.appliquer_actions(etat, {"actions": {"T": {"action": "reessayer", "le": "b"}}}, t) == 1
    e = etat["erreurs"]["T"]
    assert "ignore" not in e and e["tentatives"] == 0 and drive.a_tenter(f, etat, t) == "importer"
    drive.noter_erreur(etat, f, "TELECHARGEMENT", "x", t)
    assert etat["erreurs"]["T"]["derniere"] == drive._iso(t) and etat["erreurs"]["T"]["premiere"] == drive._iso(T0)
    for abime in (["x"], "texte", 3, None, {"actions": ["x"]}, {"actions": {"T": "ignorer"}}):
        assert drive.appliquer_actions(etat, abime, T0) == 0            # fichier d'actions abîmé : ignoré, sans plantage


def test_nom_tres_long_borne_en_octets():
    for nom in ("😀" * 90, "نياكس " * 40, "x" * 300):
        f = {"id": "ABCDEFGHIJKL", "name": nom, "mimeType": "video/mp4"}
        assert len(drive.nom_fichier(f, ".mp4").encode()) <= 204 and drive.nom_fichier(f, ".mp4").endswith(".mp4")


def test_releve_partielle_fraiche_et_service_attention():
    debut, now = T0 - timedelta(minutes=5), T0
    part = {"dernier_passage": T0.isoformat(), "importes": {"a": 1},
            "synchro": {"etat": "partielle", "erreurs": 3, "action_requise": 3, "le": T0.isoformat()}}
    doc = {"taches": {"drive": {"derniere_reussie": "2027-01-01T09:15:00+00:00"}}}
    releves.noter(doc, "drive", cfg={}, d={"drive": part}, now=now, debut=debut, technique="success", passage="1", declencheur="schedule")
    t = doc["taches"]["drive"]
    assert t["derniere_reussie"] == now.isoformat(timespec="seconds") and "derniere_erreur" not in t     # avant : gelée à 09:15
    assert t["passages"][-1]["effet"] is True and "3 import(s) en erreur" in t["passages"][-1]["info"]
    assert doc["services"]["drive"]["etat"] == "attention" and doc["services"]["drive"]["action_requise"] == 3


def test_releve_bilan_abime_ne_perd_aucun_releve():
    debut, now = T0 - timedelta(minutes=5), T0
    for abime in ({"synchro": "abc"}, {"synchro": ["x"]}, {"synchro": {"erreurs": "trois"}},
                  {"synchro": {"etat": "partielle", "action_requise": "x"}}, ["liste"]):
        dr = {"dernier_passage": T0.isoformat(), **abime} if isinstance(abime, dict) else abime
        assert releves.service_drive(dr)["etat"] == "inconnu"
        assert releves.effet("drive", {}, {"drive": dr}, now, debut)[0] is None
        d = {"drive": dr, "agence": {"maj": T0.isoformat()}}
        s = releves.services({}, d, now)                                # avant : ValueError / AttributeError
        assert s["drive"]["etat"] == "inconnu" and len(s) > 3
        doc = releves.noter({}, "chef", cfg={}, d=d, now=now, debut=debut, technique="success", passage="1", declencheur="schedule")
        assert doc["taches"]["chef"]["passages"] and doc["services"]["drive"]["etat"] == "inconnu"
    assert releves.synchro_drive({"dernier_passage": "x", "synchro": {"etat": "partielle", "erreurs": "3"}})[0] == "partielle"


def test_releve_synchronisation_echouee_cause_et_panne_tout_de_suite():
    debut, now = T0 - timedelta(minutes=5), T0
    etat = {"importes": {}}
    drive.bilan(etat, [], {}, T0, lecture_ok=False, cause="lecture du dossier impossible (HTTPError)")
    doc = {"services": {"drive": {"etat": "ok"}, "buffer": {"etat": "ok"}}}
    releves.noter(doc, "drive", cfg={}, d={"drive": etat}, now=now, debut=debut, technique="failure", passage="1", declencheur="schedule")
    ligne = doc["taches"]["drive"]["passages"][-1]
    assert ligne["effet"] is False and "lecture du dossier impossible (HTTPError)" in ligne["info"]          # avant : info vide
    assert "HTTPError" in doc["taches"]["drive"]["derniere_erreur"]["texte"] and "derniere_reussie" not in doc["taches"]["drive"]
    assert doc["services"]["drive"]["etat"] == "panne" and doc["services"]["buffer"] == {"etat": "ok"}
    # une autre tâche en échec ne touche à rien
    doc2 = releves.noter({}, "chef", cfg={}, d={"drive": etat}, now=now, debut=debut, technique="failure", passage="1", declencheur="x")
    assert "services" not in doc2 and doc2["taches"]["chef"]["passages"][-1]["info"] == ""


# ------------------------------------------------------------------ workflow drive.yml
def _etapes():
    """Étapes du workflow, lues sans dépendance (PyYAML n'est pas dans requirements.txt)."""
    import re
    import textwrap
    texte = (Path(__file__).resolve().parents[1] / ".github/workflows/drive.yml").read_text()
    etapes = []
    for bloc in re.split(r"^      - ", texte.split("    steps:\n", 1)[1], flags=re.M)[1:]:
        e = {}
        for cle in ("name", "uses", "id", "if"):
            m = re.search(rf"^(?:        )?{cle}: (.*)$", bloc, re.M)
            if m:
                v = m.group(1).strip()
                e[cle] = v[1:-1] if v[:1] == v[-1:] == '"' else v
        m = re.search(r"^        run: \|\n((?:          .*\n|\n)+)", bloc, re.M)
        if m:
            e["run"] = textwrap.dedent(m.group(1))
        etapes.append(e)
    return etapes


def test_workflow_plantage_drive_ne_saute_pas_les_etapes_independantes():
    etapes = {(e.get("name") or e.get("uses")): e for e in _etapes()}
    independantes = [n for n in etapes if any(m in n for m in ("Buffer recontrôlé", "Paroles corrigées", "Sauvegarde",
                                                                "Indexer les banques d'artistes", "Lancer les vidéos à refaire"))]
    assert len(independantes) == 5
    for n in independantes:                         # avant : success() implicite → sautées dès que l'étape Drive plantait
        assert etapes[n]["if"] == "${{ !cancelled() && steps.ok.outputs.go == '1' }}", n
    drive_ = next(e for e in etapes.values() if e.get("id") == "drive")
    assert drive_["if"] == "steps.ok.outputs.go == '1'" and "set -o pipefail" in drive_["run"]   # l'étape Drive reste rouge


@pytest.mark.parametrize("marque, sortie, code, attendu", [
    ("reussie", "SYNCHRO_DRIVE reussie : 1 importé(s)", 0, "Synchronisation Drive réussie"),
    ("partielle", "SYNCHRO_DRIVE partielle : 0 importé(s), 0 doublon(s), 1 en erreur", 0, "::warning title=Synchronisation Drive partielle::SYNCHRO_DRIVE partielle"),
    ("echouee", "SYNCHRO_DRIVE echouee", 1, "::error title=Synchronisation Drive échouée::SYNCHRO_DRIVE echouee"),
    (None, "Dépôt Drive désactivé (drive.actif = false)", 0, "à l'arrêt"),
    (None, "Récupération des ressources suspendue dans Clipping Studio : rien n'est importé", 0, "à l'arrêt"),
    (None, "Traceback (most recent call last):", 1, "sans bilan"),
    (None, None, 1, "sans bilan"),
])
def test_workflow_bilan_vert_ou_rouge(tmp_path, marque, sortie, code, attendu):
    bloc = next(e["run"] for e in _etapes() if "Bilan" in (e.get("name") or ""))
    if marque:
        (tmp_path / "synchro_drive.txt").write_text(marque + "\n")
    if sortie is not None:
        (tmp_path / "sortie.txt").write_text(sortie + "\n")
    r = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", bloc], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == code and attendu in r.stdout, (r.returncode, r.stdout, r.stderr)
