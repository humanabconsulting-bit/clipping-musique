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
    cmd = {"mp4": video + son + ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "-f", "mp4"],
           "mov": video + ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mov"],
           "webm": video + ["-c:v", "libvpx", "-b:v", "200k", "-f", "webm"],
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


def fiche(fid, nom, mime="video/mp4", md5=None, taille=1000, sous="Lifestyle", campagne=None):
    return {"id": fid, "name": nom, "mimeType": mime, "md5Checksum": md5 or f"md5-{fid}", "size": str(taille),
            "sous": sous, "campagne": campagne}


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
    assert drive.bilan(etat, [f2], {"ERREUR:TELECHARGEMENT": 1}, T0)["etat"] == "echouee"       # tout ce qui est tenté échoue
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
    assert r[0] is False and "3 import(s) en erreur" in r[1] and "2 à traiter" in r[1]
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
