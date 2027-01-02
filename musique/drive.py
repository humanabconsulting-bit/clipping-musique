"""Dépôt surveillé dans Google Drive (25/12) : fonctionne même Mac éteint (GitHub Actions, gratuit).

Arborescence (dans le Drive du propriétaire, dossier racine `drive.racine` de config/reglages.json) :
    Clipping Musique/
      Campagnes/<Artiste>/<Nom de campagne>/{Audio, Clips, Rushs}
      Lifestyle/
      Artistes/<Artiste>/   (27/12 : vidéos TikTok / Instagram où l'on voit l'artiste → banque-<artiste>)
      Archives/
      Football/<Joueur>/    (28/12 : vidéos de football par joueur → banque-football, jamais en lifestyle)
- Les dossiers d'une campagne sont créés automatiquement dès qu'elle est rejointe / en production.
- Toutes les 30 min, chaque NOUVEAU fichier déposé (même depuis le téléphone) est téléchargé, contrôlé, rangé dans
  les Releases privées et inscrit au registre des médias, lié à sa campagne : la production reprend toute seule.
  Audio → morceau (titre reconnu dans le nom du fichier ou la tracklist), Clips → clip officiel, Rushs → rushs,
  Lifestyle → banque générale. Rien n'est supprimé du Drive.
- Campagne terminée → son dossier est DÉPLACÉ dans Archives/ (jamais effacé).
Accès : un compte de service Google (gratuit) avec qui le propriétaire partage « Clipping Musique » en Éditeur ;
sa clé JSON est le secret GitHub GDRIVE_SA_JSON. Sans ce secret : rien ne se passe (message clair, sortie 0).
Journal public : aucun nom de fichier, d'artiste ni de campagne n'est affiché (compteurs seulement).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import strategie
from .commun import DATA, lire, ecrire, reglages


def _slug(nom: str) -> str:
    import unicodedata
    n = unicodedata.normalize("NFKD", (nom or "").lower())
    return "".join(ch for ch in n if ch.isalnum())

DOSSIER = "application/vnd.google-apps.folder"
API = "https://www.googleapis.com/drive/v3"
SOUS = {"Audio": "master_audio", "Clips": "clip_officiel", "Rushs": "rushs"}
ETAT = DATA / "drive.json"
ACTIONS = DATA / "drive_actions.json"       # écrit par Clipping Studio : {"actions": {<id>: {"action": "reessayer" | "ignorer", "le": …}}}
FIN = ("TERMINEE", "IGNOREE", "ARRETER")

# 01/01 : trois vidéos déposées SANS extension dans leur nom étaient refusées en silence à chaque passage.
# Le format réel vient du type annoncé par Google (MIME) ET du contenu (ffprobe) ; l'extension est remise sur la
# COPIE temporaire seulement, jamais sur l'original du Drive.
EXT_VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}
EXT_AUDIO = {".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".aiff", ".aif"}
EXT_MEDIA = EXT_VIDEO | EXT_AUDIO
MIME_EXT = {"video/mp4": ".mp4", "video/quicktime": ".mov", "video/x-m4v": ".m4v", "video/x-matroska": ".mkv",
            "video/webm": ".webm", "video/x-msvideo": ".avi", "video/avi": ".avi",
            "audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/wave": ".wav",
            "audio/flac": ".flac", "audio/x-flac": ".flac", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/m4a": ".m4a",
            "audio/aac": ".aac", "audio/ogg": ".ogg", "audio/opus": ".opus", "audio/aiff": ".aiff", "audio/x-aiff": ".aiff"}
FAMILLES = ({".mp4", ".mov", ".m4v", ".m4a"}, {".mkv", ".webm"}, {".ogg", ".opus"}, {".aiff", ".aif"})
TAILLE_MAX = 1_900_000_000                  # limite d'un fichier de Release GitHub
ESSAIS_MAX = 5                              # erreur passagère : 5 essais espacés, puis attente d'une action
PERMANENTES = {"FORMAT_NON_RECONNU": "Le contenu n'est ni une vidéo ni un son lisible",
               "TROP_GROS": "Fichier de plus de 1,9 Go : trop gros pour le stockage du programme",
               "QUALITE_REFUSEE": "Fichier lisible mais refusé par le contrôle de qualité",
               "FICHIER_VIDE": "Fichier vide"}
PASSAGERES = {"TELECHARGEMENT": "Téléchargement depuis Google Drive interrompu",
              "ACCES_REFUSE": "Google Drive a refusé l'accès à ce fichier",
              "ENVOI_REFUSE": "Le stockage du programme a refusé le fichier",
              "OUTIL_ABSENT": "ffprobe indisponible pendant ce passage",
              "ERREUR_INTERNE": "Erreur inattendue du programme"}
RESOLUTIONS = {"FORMAT_NON_RECONNU": "Remplace le fichier dans Drive par une vidéo ou un son lisible, ou ignore-le",
               "TROP_GROS": "Dépose une version plus légère (moins de 1,9 Go), ou ignore ce fichier",
               "QUALITE_REFUSEE": "Dépose une meilleure version, ou ignore ce fichier",
               "FICHIER_VIDE": "Dépose de nouveau le fichier : l'envoi vers Drive n'était pas terminé",
               "TELECHARGEMENT": "Rien à faire : nouvel essai automatique",
               "ACCES_REFUSE": "Vérifie que le fichier est bien dans le dossier partagé avec le programme",
               "ENVOI_REFUSE": "Rien à faire : nouvel essai automatique",
               "OUTIL_ABSENT": "Rien à faire : nouvel essai automatique",
               "ERREUR_INTERNE": "À signaler : nouvel essai automatique en attendant"}


class ErreurImport(Exception):
    """Échec d'import d'UN fichier, avec sa cause réelle (gardée dans le dépôt privé, jamais affichée)."""

    def __init__(self, cause: str, detail: str = ""):
        super().__init__(cause)
        self.cause, self.detail = cause, detail


# ------------------------------------------------------------------------------------------ accès Drive
class Drive:
    """Petit client Drive v3 (compte de service). Toutes les méthodes passent par `requete` pour les tests."""

    def __init__(self, session):
        self.s = session

    @classmethod
    def depuis_env(cls) -> "Drive | None":
        brut = os.environ.get("GDRIVE_SA_JSON", "").strip()
        if not brut:
            return None
        from google.oauth2 import service_account
        from google.auth.transport.requests import AuthorizedSession
        cred = service_account.Credentials.from_service_account_info(
            json.loads(brut), scopes=["https://www.googleapis.com/auth/drive"])
        return cls(AuthorizedSession(cred))

    def enfants(self, parent: str) -> list[dict]:
        out, page = [], None
        while True:
            r = self.s.get(f"{API}/files", params={
                "q": f"'{parent}' in parents and trashed = false", "pageSize": 200, "pageToken": page,
                "fields": "nextPageToken, files(id, name, mimeType, md5Checksum, size, createdTime)",
                "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"}, timeout=60)
            r.raise_for_status()
            j = r.json()
            out += j.get("files", [])
            page = j.get("nextPageToken")
            if not page:
                return out

    def creer_dossier(self, nom: str, parent: str) -> str:
        r = self.s.post(f"{API}/files", params={"supportsAllDrives": "true", "fields": "id"},
                        json={"name": nom, "mimeType": DOSSIER, "parents": [parent]}, timeout=60)
        r.raise_for_status()
        return r.json()["id"]

    def deplacer(self, fid: str, ancien: str, nouveau: str) -> None:
        r = self.s.patch(f"{API}/files/{fid}", params={"addParents": nouveau, "removeParents": ancien,
                                                        "supportsAllDrives": "true", "fields": "id"}, timeout=60)
        r.raise_for_status()

    def telecharger(self, fid: str, dest: Path) -> Path:
        with self.s.get(f"{API}/files/{fid}", params={"alt": "media", "supportsAllDrives": "true"},
                        stream=True, timeout=600) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for bloc in r.iter_content(1 << 20):
                    f.write(bloc)
        return dest


# ------------------------------------------------------------------------------------------ logique
def propre(nom: str) -> str:
    """Nom de dossier lisible et sûr (pas de / ni de caractères de contrôle)."""
    return re.sub(r"[\x00-\x1f/\\]+", " ", nom or "").strip()[:100] or "Sans nom"


def _extension(nom: str) -> str:
    m = re.search(r"(\.[A-Za-z0-9]{2,5})$", nom or "")
    return m.group(1).lower() if m else ""


def nom_fichier(f: dict, ext_reelle: str = "") -> str:
    """Nom sûr pour la COPIE téléchargée (l'original du Drive n'est jamais renommé).
    - nom vide (« .mp3 » envoyé depuis le téléphone) → nom neutre qui garde l'extension ;
    - nom SANS extension de média (« NIAKS RUSH », « clip v1.2 ») → le nom est gardé en entier et l'extension du
      format réel (`ext_reelle`, sinon celle du type annoncé par Google) est ajoutée ;
    - extension fausse (un .mp4 qui est en réalité un .webm) → remplacée par la vraie."""
    nom = propre(f.get("name") or "") if (f.get("name") or "").strip() else ""
    ext = _extension(nom)
    reelle = (ext_reelle or "").lower() or MIME_EXT.get((f.get("mimeType") or "").lower(), "")
    if ext in EXT_MEDIA:
        base, ecrite = nom[: -len(ext)], nom[-len(ext):]
        if reelle and reelle != ext and not any(ext in fam and reelle in fam for fam in FAMILLES):
            ext = reelle
        else:
            ext = ecrite                            # même format : l'extension reste écrite comme dans Drive
    elif reelle:
        base, ext = nom, reelle
    else:
        base = nom[: -len(ext)] if ext else nom
    if not base.strip(" ._-"):
        base = f"depot-{f['id'][:10]}"
    while len(base.encode()) > 200:                 # un nom de fichier ne dépasse pas 255 octets (emoji, arabe…)
        base = base[:-1]
    return f"{base.rstrip(' .')}{ext}"


def _sonder(chemin: Path) -> dict | None:
    """Ce que ffprobe lit vraiment dans le fichier ; None = illisible. Lève OSError si ffprobe est absent."""
    import subprocess
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=format_name,duration:format_tags=major_brand:stream=codec_type,codec_name"
                        ":stream_disposition=attached_pic",
                        "-of", "json", str(chemin)], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout or "{}")
    except ValueError:
        return None


def extension_reelle(chemin: Path, mime: str = "", sonder=None) -> str | None:
    """Extension du format RÉEL du fichier, lue dans son contenu. None = ni vidéo ni son (image, texte, fichier abîmé)."""
    j = (sonder or _sonder)(chemin)
    if not isinstance(j, dict):
        return None
    fmt = set(str((j.get("format") or {}).get("format_name") or "").split(","))
    flux = [x for x in (j.get("streams") or []) if isinstance(x, dict)]
    # seule une pochette intégrée (attached_pic) est écartée : une vraie vidéo MJPEG reste une vidéo
    video = [x for x in flux if x.get("codec_type") == "video" and not (x.get("disposition") or {}).get("attached_pic")]
    audio = [x for x in flux if x.get("codec_type") == "audio"]
    if not video and not audio or fmt & {"image2", "png_pipe", "jpeg_pipe", "gif", "webp_pipe", "bmp_pipe", "tty", "lrc", "srt"}:
        return None
    mime_ext = MIME_EXT.get((mime or "").lower(), "")
    if fmt & {"mp4", "mov", "m4a", "3gp"}:
        if not video:
            return ".m4a"
        marque = str(((j.get("format") or {}).get("tags") or {}).get("major_brand") or "").strip().lower()
        return ".mov" if marque.startswith("qt") else ".mp4"
    if fmt & {"matroska", "webm"}:
        return ".webm" if mime_ext == ".webm" else ".mkv"
    if "avi" in fmt:
        return ".avi"
    if video:
        return None                      # conteneur vidéo que le montage ne sait pas lire (ts, flv, wmv…)
    for nom, ext in (("mp3", ".mp3"), ("wav", ".wav"), ("flac", ".flac"), ("aiff", ".aiff"), ("aac", ".aac")):
        if nom in fmt:
            return ext
    if "ogg" in fmt:
        return ".opus" if any(x.get("codec_name") == "opus" for x in audio) else ".ogg"
    return None


def copie_locale(api: "Drive", f: dict, dossier: Path, sonder=None) -> Path:
    """Télécharge le fichier et lui donne le nom + l'extension de son format réel. Lève ErreurImport."""
    try:
        taille = int(f.get("size") or 0)
    except (TypeError, ValueError):
        taille = 0
    if taille > TAILLE_MAX:
        raise ErreurImport("TROP_GROS", f"{taille / 1e9:.2f} Go")
    brut = Path(dossier) / nom_fichier(f)
    try:
        api.telecharger(f["id"], brut)
    except Exception as e:  # noqa: BLE001 — on classe l'échec
        code = getattr(getattr(e, "response", None), "status_code", None)
        raise ErreurImport("ACCES_REFUSE" if code in (401, 403, 404) else "TELECHARGEMENT",
                           f"{type(e).__name__}{' ' + str(code) if code else ''}") from None
    if not brut.exists() or brut.stat().st_size == 0:
        raise ErreurImport("FICHIER_VIDE", "0 octet reçu")
    # copie coupée en route sans exception : passager, jamais « format non reconnu » ni envoi d'un fichier incomplet
    if taille and brut.stat().st_size != taille:
        raise ErreurImport("TELECHARGEMENT", f"copie incomplète ({brut.stat().st_size} octets sur {taille})")
    md5 = str(f.get("md5Checksum") or "").lower()
    if re.fullmatch(r"[0-9a-f]{32}", md5) and _md5(brut) != md5:
        raise ErreurImport("TELECHARGEMENT", "copie différente de l'original (md5)")
    try:
        ext = extension_reelle(brut, f.get("mimeType") or "", sonder)
    except (OSError, subprocess_erreurs()) as e:
        raise ErreurImport("OUTIL_ABSENT", type(e).__name__) from None
    if ext is None:
        raise ErreurImport("FORMAT_NON_RECONNU", f"type annoncé par Google : {f.get('mimeType') or 'inconnu'}")
    bon = brut.with_name(nom_fichier(f, ext))
    if bon != brut:
        brut.rename(bon)
    return bon


def _md5(chemin: Path) -> str:
    import hashlib
    h = hashlib.md5()
    with open(chemin, "rb") as fh:
        for bloc in iter(lambda: fh.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def subprocess_erreurs():
    import subprocess
    return subprocess.SubprocessError


def est_media(f: dict) -> bool | None:
    """True / False quand le type annoncé par Google ou le nom suffit ; None = il faut lire le contenu."""
    mime = (f.get("mimeType") or "").lower()
    if mime.startswith(("video/", "audio/")) or _extension(propre(f.get("name") or "")) in EXT_MEDIA:
        return True
    if mime.startswith(("image/", "text/")) or mime in ("application/pdf", "application/json", "application/zip",
                                                           "application/msword", "application/rtf"):
        return False
    return None


def nom_artiste(c: dict) -> str:
    artistes, _ = strategie.titre_campagne(c)
    return propre(re.split(r"\s+(?:ft[.]?|feat[.]?|featuring|x|&)\s+", artistes or c.get("artiste_ou_streamer") or "",
                           flags=re.I)[0].title() or "Artiste")


def nom_campagne(c: dict) -> str:
    _, titre = strategie.titre_campagne(c)
    return propre(titre or c.get("titre") or c.get("id"))


def a_suivre(evals: dict, campagnes: dict) -> tuple[list[str], list[str]]:
    """(campagnes qui ont besoin d'un dossier, campagnes terminées à archiver)."""
    actives, finies = [], []
    for cid, c in campagnes.items():
        ev = evals.get(cid) or {}
        fini = c.get("statut") in FIN or ev.get("decision") == "ARRETER" or \
            (c.get("statut_site") or "") in ("terminee", "terminée", "epuisee", "épuisée", "cloturee", "clôturée")
        if fini:
            finies.append(cid)
        elif ev.get("decision") == "PRODUIRE" or c.get("statut") in ("REJOINTE", "PARTICIPATION_DEMANDEE"):
            actives.append(cid)
    return actives, finies


def _sous_dossier(api: Drive, parent: str, nom: str) -> str:
    for f in api.enfants(parent):
        if f["mimeType"] == DOSSIER and f["name"] == nom:
            return f["id"]
    return api.creer_dossier(nom, parent)


def preparer(api: Drive, racine: str, campagnes: dict, evals: dict, etat: dict,
             artistes: list[dict] | None = None) -> dict:
    """Crée la base + un dossier par campagne active ; archive les dossiers des campagnes terminées."""
    base = etat.setdefault("base", {})
    for n in ("Campagnes", "Lifestyle", "Artistes", "Archives", "Football"):
        if n not in base:
            base[n] = _sous_dossier(api, racine, n)
    preparer_artistes(api, base["Artistes"], etat, artistes)
    preparer_football(api, base["Football"], etat)
    actives, finies = a_suivre(evals, campagnes)
    dossiers = etat.setdefault("campagnes", {})
    crees = archives = 0
    for cid in actives:
        if cid in dossiers and not dossiers[cid].get("archive"):
            continue
        c = campagnes[cid]
        art = _sous_dossier(api, base["Campagnes"], nom_artiste(c))
        camp = _sous_dossier(api, art, nom_campagne(c))
        dossiers[cid] = {"id": camp, "parent": art, "sous": {s: _sous_dossier(api, camp, s) for s in SOUS},
                         "chemin": f"Clipping Musique/Campagnes/{nom_artiste(c)}/{nom_campagne(c)}"}
        crees += 1
    for cid in finies:
        d = dossiers.get(cid)
        if d and not d.get("archive"):
            api.deplacer(d["id"], d["parent"], base["Archives"])
            d["archive"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            archives += 1
    return {"crees": crees, "archives": archives}


def cle_artiste(nom: str, artistes: list[dict]) -> str:
    """Nom du dossier Drive → clé de l'artiste (« Mous-K » → mousk) ; un artiste inconnu (un invité comme Niaks)
    garde son nom simplifié (« niaks »)."""
    from .commun import cle_artiste as commune          # une seule règle pour tout le programme
    return commune(nom, {"artistes": artistes})


def preparer_artistes(api: Drive, parent: str, etat: dict, artistes: list[dict] | None = None) -> None:
    """Un dossier par artiste avec accord ; les dossiers créés à la main par le propriétaire (un invité de
    featuring, ex. « Niaks ») sont repris tels quels."""
    if artistes is None:
        artistes = reglages().get("artistes") or []
    connus = etat.setdefault("artistes", {})
    deja = {d["nom"] for d in connus.values()}
    for a in artistes:
        if a.get("accord") is True and a.get("cle") != "demo" and a.get("nom") not in deja:
            connus[a["cle"]] = {"id": _sous_dossier(api, parent, a["nom"]), "nom": a["nom"]}
    for f in api.enfants(parent):
        if f["mimeType"] == DOSSIER and f["name"] not in {d["nom"] for d in connus.values()}:
            cle = cle_artiste(f["name"], artistes)
            if cle:
                connus[cle] = {"id": f["id"], "nom": f["name"]}


def preparer_football(api: Drive, parent: str, etat: dict) -> None:
    """Un dossier par joueur ; un dossier créé à la main (ou depuis Clipping Studio) est reconnu par son nom,
    ses surnoms ou une orthographe proche (« Lamine Jamal » → yamal)."""
    from . import football
    connus = etat.setdefault("joueurs", {})
    for f in api.enfants(parent):
        if f["mimeType"] == DOSSIER and f["id"] not in {d["id"] for d in connus.values()}:
            cle = football.reconnaitre(f["name"]) or football.cle_libre(f["name"])
            connus.setdefault(cle, {"id": f["id"], "nom": f["name"]})


def titre_depot(nom_fichier: str, c: dict, tracklist: list[str]) -> str:
    """Titre du morceau d'après le nom du fichier : un titre de la tracklist cité dans le nom, sinon le titre
    de la campagne (single), sinon le nom du fichier sans extension."""
    from .recuperation import norm
    n = " " + norm(Path(nom_fichier).stem) + " "
    meilleurs = sorted((t for t in tracklist if norm(t) and f" {norm(t)} " in n), key=lambda t: -len(norm(t)))
    if meilleurs:
        return meilleurs[0]
    typ = strategie.type_campagne(c)["type"]
    _, titre = strategie.titre_campagne(c)
    if typ in ("single", "featuring", "freestyle") and titre:
        return titre
    return Path(nom_fichier).stem


def _empreinte(f: dict):
    return f.get("md5Checksum") or f.get("size")


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


def _date(x) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def lister(api: Drive, etat: dict) -> list[dict]:
    """Tous les fichiers des dossiers surveillés (Lifestyle, Artistes, Football, campagnes non archivées)."""
    out = []
    lieux = [("Lifestyle", None, etat["base"]["Lifestyle"])]
    lieux += [("Artistes", cle, d["id"]) for cle, d in (etat.get("artistes") or {}).items()]
    lieux += [("Football", cle, d["id"]) for cle, d in (etat.get("joueurs") or {}).items()]
    for cid, d in (etat.get("campagnes") or {}).items():
        if not d.get("archive"):
            lieux += [(s, cid, fid) for s, fid in d["sous"].items()]
    for sous, cid, fid in lieux:
        for f in api.enfants(fid):
            if not f["mimeType"].startswith("application/vnd.google-apps"):
                out.append({**f, "sous": sous, "campagne": cid})
    return out


def a_tenter(f: dict, etat: dict, maintenant: datetime) -> str:
    """« importer », ou la raison de ne PAS y toucher à ce passage : deja | ignore | action | attente.
    Une erreur permanente n'est plus jamais retentée tant que le fichier n'a pas changé et que le propriétaire
    n'a rien demandé ; une erreur passagère est retentée avec un délai qui double, cinq fois au plus."""
    if etat.setdefault("importes", {}).get(f["id"]) == _empreinte(f) and not _deplace(f, (etat.get("fichiers") or {}).get(f["id"])):
        return "deja"
    e = (etat.get("erreurs") or {}).get(f["id"])
    if not e or e.get("empreinte") != _empreinte(f) or _deplace(f, e):
        return "importer"                       # jamais vu, remplacé ou déplacé dans Drive : on repart de zéro
    if e.get("ignore"):
        return "ignore"
    if e.get("permanente") or int(e.get("tentatives") or 0) >= ESSAIS_MAX:
        return "action"
    t = _date(e.get("prochaine"))
    return "attente" if t and maintenant < t else "importer"


def _deplace(f: dict, note: dict | None) -> bool:
    """Le fichier (même identifiant) n'est plus dans le dossier où il a été noté : à traiter au nouvel endroit."""
    return bool(note) and "dossier" in note and (note.get("dossier"), note.get("cible")) != (f.get("sous"), f.get("campagne"))


def nouveaux(api: Drive, etat: dict, maintenant: datetime | None = None) -> list[dict]:
    """Fichiers déposés à importer à ce passage (même identifiant + même contenu = déjà fait)."""
    maintenant = maintenant or datetime.now(timezone.utc)
    return [f for f in lister(api, etat) if a_tenter(f, etat, maintenant) == "importer"]


def noter_erreur(etat: dict, f: dict, cause: str, detail: str, maintenant: datetime) -> dict:
    """Inscrit l'échec dans le registre PRIVÉ (data/drive.json) : fichier, cause réelle, dates, nombre d'essais."""
    erreurs = etat.setdefault("erreurs", {})
    e = erreurs.get(f["id"]) or {}
    if e.get("empreinte") != _empreinte(f) or _deplace(f, e):
        e = {"premiere": _iso(maintenant), "tentatives": 0}
    n = int(e.get("tentatives") or 0) + 1
    permanente = cause in PERMANENTES
    e.update({"nom": (f.get("name") or "")[:200], "dossier": f.get("sous"), "cible": f.get("campagne"),
              "mime": f.get("mimeType"), "taille": f.get("size"), "empreinte": _empreinte(f),
              "cause": cause, "libelle": PERMANENTES.get(cause) or PASSAGERES.get(cause) or cause,
              "detail": re.sub(r"https?://\S+", "<lien>", str(detail or ""))[:300], "permanente": permanente,
              "tentatives": n, "derniere": _iso(maintenant), "resolution": RESOLUTIONS.get(cause, "")})
    e.pop("ignore", None)
    if permanente or n >= ESSAIS_MAX:
        e["prochaine"] = None
    else:                                           # 30 min, 1 h, 2 h, 4 h… plafonné à 24 h
        from datetime import timedelta
        e["prochaine"] = _iso(maintenant + timedelta(minutes=min(1440, 30 * 2 ** (n - 1))))
    erreurs[f["id"]] = e
    return e


def noter_import(etat: dict, f: dict, statut: str, maintenant: datetime, **plus) -> None:
    etat.setdefault("importes", {})[f["id"]] = _empreinte(f)
    if (etat.get("erreurs") or {}).pop(f["id"], None):
        plus["apres_erreur"] = True
    etat.setdefault("fichiers", {})[f["id"]] = {"nom": (f.get("name") or "")[:200], "dossier": f.get("sous"),
                                                 "cible": f.get("campagne"), "md5": f.get("md5Checksum"),
                                                 "statut": statut, "le": _iso(maintenant), **plus}


def appliquer_actions(etat: dict, actions: dict | None, maintenant: datetime) -> int:
    """Actions de résolution choisies dans Clipping Studio (data/drive_actions.json). Chaque action n'est
    appliquée qu'une fois : « reessayer » remet le compteur à zéro, « ignorer » sort le fichier des erreurs."""
    n = 0
    faites = etat.setdefault("actions_faites", {})
    actions = actions.get("actions") if isinstance(actions, dict) else None     # fichier abîmé : ignoré, sans plantage
    for fid, a in (actions if isinstance(actions, dict) else {}).items():
        if not isinstance(a, dict) or (fid in faites and faites[fid] == a.get("le")):
            continue                                # déjà appliquée (une action sans date « le » l'est une seule fois)
        e = (etat.get("erreurs") or {}).get(fid)
        if not e:
            faites[fid] = a.get("le")
            continue
        if a.get("action") == "reessayer":
            e.update({"tentatives": 0, "permanente": False, "prochaine": None, "relance_le": _iso(maintenant)})
            e.pop("ignore", None)
        elif a.get("action") == "ignorer":
            e.update({"ignore": True, "ignore_le": _iso(maintenant)})
        else:
            continue
        faites[fid] = a.get("le")
        n += 1
    return n


def empreintes_release(tag: str) -> dict[str, str]:
    """sha256 → nom des fichiers déjà présents dans une Release privée (empreinte calculée par GitHub)."""
    import subprocess
    depot = os.environ.get("GH_REPO") or ""
    r = subprocess.run(["gh", "api", "--paginate", f"repos/{depot}/releases/tags/{tag}",
                        "--jq", ".assets[] | [.digest // \"\", .name] | @tsv"], capture_output=True, text=True)
    out = {}
    for ligne in (r.stdout or "").splitlines() if r.returncode == 0 else []:
        d, _, nom = ligne.partition("\t")
        if d.startswith("sha256:"):
            out[d[7:]] = nom
    return out


def doublon_drive(f: dict, etat: dict) -> str | None:
    """Identifiant d'un AUTRE fichier Drive, au contenu identique, déjà importé au MÊME endroit."""
    md5 = f.get("md5Checksum")
    if not md5:
        return None
    for fid, x in (etat.get("fichiers") or {}).items():
        if fid != f["id"] and x.get("md5") == md5 and x.get("dossier") == f.get("sous") and x.get("cible") == f.get("campagne") \
                and etat.get("importes", {}).get(fid) == md5:
            return fid
    return None


def _sans_collision(dest: Path, cle: str, tag: str, sha: str, connus: dict) -> Path:
    """L'envoi remplace un fichier du même nom : si ce nom est déjà pris par un AUTRE contenu (ou si le nettoyage
    du nom n'en laisse presque rien : arabe, emoji), la copie reçoit un suffixe tiré de son empreinte."""
    from .deposer import nom_propre
    nom = nom_propre(dest.name, cle, tag)
    reste = Path(nom).stem
    if cle and reste.startswith(cle.lower() + "_"):
        reste = reste[len(cle) + 1:]
    if nom in connus.values() or not reste.strip("-_") or reste == "fichier":
        dest = dest.rename(dest.with_name(f"{dest.stem}-{sha[:8]}{dest.suffix}"))
    return dest


def _vers_banque(api, f, tag, cle, ranger, deja, sonder) -> tuple[str, dict]:
    """Copie locale au bon format → contrôle des doublons (empreinte) → envoi dans la banque."""
    import tempfile
    from . import medias
    with tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP") or None, prefix="drive-") as tmp:
        dest = copie_locale(api, f, Path(tmp), sonder)
        if ranger:
            sha = medias.empreinte(dest)
            connus = deja(tag) if deja else {}
            if sha in connus:
                return "DOUBLON", {"sha256": sha, "copie_de": connus[sha]}
            dest = _sans_collision(dest, cle, tag, sha, connus)
            try:
                lieu = ranger(dest, tag, cle)
            except Exception as e:  # noqa: BLE001
                raise ErreurImport("ENVOI_REFUSE", str(e)) from None
            if str(lieu).removeprefix("release:").split("/", 1)[0] not in (tag, "entrees"):
                # même contenu déjà rangé dans une AUTRE Release : rattaché à ce fichier, rien n'a été envoyé
                return "DOUBLON", {"sha256": sha, "copie_de": str(lieu).removeprefix("release:"), "emplacement": lieu,
                                   "reference": True, "nom_copie": dest.name}
            connus[sha] = str(lieu).rsplit("/", 1)[-1]      # vu par les fichiers suivants du même passage
            return "", {"sha256": sha, "emplacement": lieu, "nom_copie": dest.name}
        return "", {"nom_copie": dest.name}


def importer(api: Drive, f: dict, campagnes: dict, etat: dict, reg: dict, ranger=None, apres=None,
             maintenant: datetime | None = None, deja=None, sonder=None) -> str:
    """Importe UN fichier. Retourne le statut (jamais d'exception : un fichier ne bloque pas les autres).
    Statuts d'échec : « ERREUR:<CAUSE> » (cause réelle gardée dans le registre privé)."""
    maintenant = maintenant or datetime.now(timezone.utc)
    try:
        return _importer(api, f, campagnes, etat, reg, ranger, apres, maintenant, deja, sonder)
    except ErreurImport as e:
        noter_erreur(etat, f, e.cause, e.detail, maintenant)
        return f"ERREUR:{e.cause}"
    except Exception as e:  # noqa: BLE001 — un fichier ne bloque jamais les autres
        noter_erreur(etat, f, "ERREUR_INTERNE", f"{type(e).__name__} : {e}", maintenant)
        return "ERREUR:ERREUR_INTERNE"


def _importer(api, f, campagnes, etat, reg, ranger, apres, maintenant, deja, sonder) -> str:
    from . import acquisition
    media = est_media(f)
    if media is False:
        noter_import(etat, f, "NON_MEDIA", maintenant)      # image, texte, PDF : noté une fois, jamais réessayé
        return "NON_MEDIA"
    autre = doublon_drive(f, etat)
    if autre:
        noter_import(etat, f, "DOUBLON", maintenant, copie_de=autre)
        return "DOUBLON"
    if f["sous"] in ("Artistes", "Football", "Lifestyle"):
        cle = f["campagne"]
        tag = {"Artistes": f"banque-{cle}", "Football": "banque-football", "Lifestyle": "banque-generale"}[f["sous"]]
        if ranger and f["sous"] != "Lifestyle":
            creer_banque(tag)
        statut, plus = _vers_banque(api, f, tag, cle or "lifestyle", ranger, deja, sonder)
        if f["sous"] != "Lifestyle" and (statut != "DOUBLON" or plus.get("reference")):
            etat.setdefault("banques_a_indexer", [])
            if tag not in etat["banques_a_indexer"]:
                etat["banques_a_indexer"].append(tag)
        statut = statut or {"Artistes": "ARTISTE_DEPOSE", "Football": "FOOTBALL_DEPOSE", "Lifestyle": "LIFESTYLE_DEPOSE"}[f["sous"]]
        noter_import(etat, f, statut, maintenant, **plus)
        return statut
    c = campagnes.get(f["campagne"]) or {}
    url = f"https://drive.google.com/file/d/{f['id']}"
    trk = ((lire(DATA / "agence.json", {}) or {}).get("tracklists") or {}).get(f["campagne"], {}).get("titres") or []
    titre = titre_depot(f["name"], c, trk) if f["sous"] == "Audio" else (
        strategie.titre_campagne(c)[1] or c.get("titre") or "")
    echec = {}
    import tempfile
    from . import medias
    with tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP") or None, prefix="drive-") as tmp:
        connue = medias.deja_la(reg, url=url)
        pret = []
        if connue and not _complete(connue, f, etat):
            # fiche déjà au registre par son adresse, mais envoi raté, contrôle refusé ou fichier remplacé dans
            # Drive : ce n'est PAS un doublon, on retélécharge et on reprend vraiment
            copie = copie_locale(api, f, Path(tmp), sonder)
            if medias.empreinte(copie) == connue.get("sha256"):
                return _reprendre(f, connue, copie, etat, ranger, maintenant)
            adresse = medias.normaliser_url(url)
            connue["urls"] = [u for u in (connue.get("urls") or []) if u != adresse]    # autre contenu : nouvelle fiche
            pret.append(copie)

        def telecharger(_source, dossier):
            if pret:                                # déjà téléchargé ci-dessus : pas de second téléchargement
                return [Path(shutil.move(str(pret.pop()), str(dossier)))]
            try:
                return [copie_locale(api, f, Path(dossier), sonder)]
            except ErreurImport as e:
                echec["e"] = e
                raise

        res = _acquerir(acquisition, url, c, titre, f, reg, telecharger, ranger, apres)
    if echec:
        raise echec["e"]
    r0 = res[0] if res else {}
    statut = r0.get("statut") or "VIDE"
    fiche = r0.get("fiche") or {}
    if statut == "DEJA_LA" or (statut == "QUALITE_VERIFIEE" and r0.get("nouveau") is False):
        if ranger and statut != "DEJA_LA" and not fiche.get("emplacements"):
            # même contenu déjà au registre, mais jamais rangé : repris au prochain essai, pas « doublon »
            raise ErreurImport("ENVOI_REFUSE", "fichier contrôlé mais pas encore rangé dans le stockage du programme")
        noter_import(etat, f, "DOUBLON", maintenant, media=fiche.get("id"))
        return "DOUBLON"
    if statut == "QUALITE_VERIFIEE":
        if ranger and fiche.get("a_deposer"):
            raise ErreurImport("ENVOI_REFUSE", "fichier contrôlé mais pas encore rangé dans le stockage du programme")
        noter_import(etat, f, statut, maintenant, media=fiche.get("id"))
        return statut
    if statut in ("VALIDATION_NECESSAIRE", "A_REMPLACER", "INCOMPLET", "CORROMPU", "BASSE_QUALITE"):
        raise ErreurImport("QUALITE_REFUSEE", acquisition.raison_sure(str(r0.get("message") or statut)))
    if statut == "ACCES_REFUSE":
        raise ErreurImport("ACCES_REFUSE", acquisition.raison_sure(str(r0.get("message") or "")))
    raise ErreurImport("ERREUR_INTERNE", f"statut inattendu {statut} : " + acquisition.raison_sure(str(r0.get("message") or "")))


def _complete(fiche: dict, f: dict, etat: dict) -> bool:
    """La fiche trouvée par l'adresse Drive du fichier est-elle un import TERMINÉ du même contenu ?"""
    e = (etat.get("erreurs") or {}).get(f["id"]) or {}
    notee = e.get("empreinte") or (etat.get("importes") or {}).get(f["id"])
    return bool(fiche.get("emplacements")) and fiche.get("statut") == "QUALITE_VERIFIEE" \
        and (notee is None or notee == _empreinte(f))


def _reprendre(f: dict, fiche: dict, copie: Path, etat: dict, ranger, maintenant: datetime) -> str:
    """Même contenu qu'au passage précédent : on termine ce qui manquait (l'envoi), sans rien inscrire en double."""
    from . import acquisition, medias
    if fiche.get("statut") != "QUALITE_VERIFIEE":       # « réessayer » sur le même fichier : toujours refusé
        raise ErreurImport("QUALITE_REFUSEE", f"même fichier, toujours {fiche.get('statut')}")
    if ranger and not fiche.get("emplacements"):
        tag = (fiche.get("a_deposer") or {}).get("release") or acquisition.release_cible(fiche.get("type"), fiche.get("artiste"))
        try:
            lieu = ranger(copie, tag, fiche.get("artiste"))
            if not lieu:
                raise ValueError("dépôt non confirmé")
        except Exception as e:  # noqa: BLE001
            raise ErreurImport("ENVOI_REFUSE", str(e)) from None
        medias._ajouter_unique(fiche.setdefault("emplacements", []), lieu)
        fiche.pop("a_deposer", None)
    medias._ajouter_unique(fiche.setdefault("campagnes", []), f.get("campagne"))
    noter_import(etat, f, "QUALITE_VERIFIEE", maintenant, media=fiche.get("id"))
    return "QUALITE_VERIFIEE"


def _acquerir(acquisition, url, c, titre, f, reg, telecharger, ranger, apres) -> list[dict]:
    from .ressources import artiste_cle
    return acquisition.acquerir(url, artiste=artiste_cle(c), titre=titre, type_media=SOUS[f["sous"]],
                               campagne=f["campagne"], origine="drive-proprietaire",
                               autorisation="déposé par le propriétaire dans son Google Drive", reg=reg,
                               telecharger=telecharger, ranger=ranger, apres=apres)


def bilan(etat: dict, fichiers: list[dict], stats: dict, maintenant: datetime, lecture_ok: bool = True,
          cause: str = "") -> dict:
    """État de la synchronisation : reussie | partielle | echouee (jamais « tout va bien » avec des imports en erreur)."""
    presents = {f["id"] for f in fichiers}
    if lecture_ok:                                  # un fichier retiré du Drive n'est plus une erreur à traiter
        for fid in [k for k in (etat.get("erreurs") or {}) if k not in presents]:
            e = etat["erreurs"].pop(fid)
            if ((etat.get("campagnes") or {}).get(e.get("cible")) or {}).get("archive"):
                motif = {"clos": "campagne archivée", "clos_le": _iso(maintenant)}   # le fichier est toujours dans Drive
            else:
                motif = {"clos": "fichier retiré du Drive", "clos_le": _iso(maintenant), "retire_le": _iso(maintenant)}
            etat.setdefault("erreurs_closes", {})[fid] = {**e, **motif}
        clos = etat.get("erreurs_closes") or {}
        for fid in sorted(clos, key=lambda k: clos[k].get("clos_le") or clos[k].get("retire_le") or "")[:-50]:
            clos.pop(fid)
    actives = [e for e in (etat.get("erreurs") or {}).values() if not e.get("ignore")]
    action = sum(1 for e in actives if e.get("permanente") or int(e.get("tentatives") or 0) >= ESSAIS_MAX)
    tentes = sum(stats.values())
    if not lecture_ok:                              # « échouée » = dossier illisible ; un fichier en échec = « partielle »
        niveau = "echouee"
    elif actives:
        niveau = "partielle"
    else:
        niveau = "reussie"
    causes = {}
    for e in actives:
        causes[e.get("cause")] = causes.get(e.get("cause"), 0) + 1
    volume = sum(int(f.get("size") or 0) for f in fichiers if str(f.get("size") or "").isdigit())
    s = {"etat": niveau, "le": _iso(maintenant), "lecture": lecture_ok, "cause": cause, "presents": len(fichiers),
         "tentes": tentes, "importes": sum(v for k, v in stats.items() if not k.startswith("ERREUR:") and k not in ("DOUBLON", "NON_MEDIA")),
         "doublons": stats.get("DOUBLON", 0), "non_medias": stats.get("NON_MEDIA", 0), "erreurs": len(actives),
         "action_requise": action, "a_reessayer": len(actives) - action,
         "ignores": sum(1 for e in (etat.get("erreurs") or {}).values() if e.get("ignore")), "causes": causes}
    etat["synchro"] = s
    if lecture_ok:
        etat["volume"] = {"octets": volume, "fichiers": len(fichiers), "le": _iso(maintenant),
                          "perimetre": "dossiers surveillés de Clipping Musique (pas tout le compte Google)"}
    return s


def creer_banque(tag: str) -> None:
    """Crée la Release privée banque-<artiste> si elle n'existe pas (artiste invité nouveau)."""
    import subprocess
    from .deposer import release_existe
    if not release_existe(tag):
        subprocess.run(["gh", "release", "create", tag, "--title", tag, "--notes",
                        "Vidéos déposées par le propriétaire (Drive)"], capture_output=True)


def chemin_depot(cid: str, sous: str = "Audio") -> str | None:
    """Chemin lisible du dossier Drive d'une campagne (pour les demandes de fichiers)."""
    d = ((lire(ETAT, {}) or {}).get("campagnes") or {}).get(cid)
    return f"{d['chemin']}/{sous}/" if d else None


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--ranger", action="store_true", help="envoie les fichiers dans les Releases privées")
    a = p.parse_args(argv)
    cfg = reglages()
    racine = (cfg.get("drive") or {}).get("racine")
    if not (cfg.get("drive") or {}).get("actif") or not racine:
        print("Dépôt Drive désactivé (drive.actif = false)")
        return 0
    from . import suspensions
    if "ressources" in suspensions.charger(DATA):
        print("Récupération des ressources suspendue dans Clipping Studio : rien n'est importé")
        return 0
    if "drive" in suspensions.facultatifs(DATA):
        print("Importation Drive suspendue dans l'application : rien n'est importé")
        return 0
    api = Drive.depuis_env()
    if api is None:
        print("Dépôt Drive pas encore connecté : secret GDRIVE_SA_JSON absent")
        return 0
    from . import medias, ressources, sources
    camp = (lire(DATA / "campagnes.json", {}) or {}).get("campagnes") or {}
    evals = ((lire(DATA / "agence.json", {}) or {}).get("evaluations")) or {}
    etat = lire(ETAT, {}) or {}
    maintenant = datetime.now(timezone.utc)
    marque = Path("synchro_drive.txt")              # lu par la dernière étape du workflow (reussie | partielle | echouee)
    try:
        r = preparer(api, racine, camp, evals, etat)
        fichiers = lister(api, etat)
    except Exception as e:  # noqa: BLE001
        print(f"✘ accès au dossier Drive refusé ({type(e).__name__}) : le dossier est-il partagé avec le compte de service ?")
        bilan(etat, [], {}, maintenant, lecture_ok=False, cause=f"lecture du dossier impossible ({type(e).__name__})")
        ecrire(ETAT, etat)
        marque.write_text("echouee\n")
        print("SYNCHRO_DRIVE echouee")
        return 0                                    # l'état est sauvegardé, puis la dernière étape fait échouer le passage
    appliquer_actions(etat, lire(ACTIONS, {}), maintenant)
    reg = medias.charger()
    ranger = ressources.ranger_release if a.ranger else None
    if a.ranger and (cfg.get("stockage") or {}).get("references_entre_releases") is True:
        ressources.activer_references(ressources.inventaire_releases())      # doublons entre TOUTES les Releases
    cache = {}

    def deja(tag):
        if tag not in cache:
            cache[tag] = empreintes_release(tag)
        return cache[tag]

    stats = {}
    for f in fichiers:
        if a_tenter(f, etat, maintenant) != "importer":
            continue
        s = importer(api, f, camp, etat, reg, ranger=ranger, apres=sources.apres(ranger), maintenant=maintenant,
                     deja=deja if a.ranger else None)
        stats[s] = stats.get(s, 0) + 1
    medias.sauver(reg)
    # banques d'artistes à réindexer (lu par le workflow ; noms jamais affichés dans le journal public)
    Path("banques_a_indexer.txt").write_text("\n".join(etat.pop("banques_a_indexer", [])) + "\n")
    etat["dernier_passage"] = _iso(maintenant)
    b = bilan(etat, fichiers, stats, maintenant)
    ecrire(ETAT, etat)
    marque.write_text(b["etat"] + "\n")
    print(f"Drive : {r['crees']} dossier(s) de campagne créé(s), {r['archives']} archivé(s) ; fichiers : "
          + (", ".join(f"{k} {v}" for k, v in sorted(stats.items())) or "aucun nouveau"))
    # journal public : compteurs et codes de cause seulement (aucun nom de fichier, d'artiste ni de campagne)
    print(f"SYNCHRO_DRIVE {b['etat']} : {b['importes']} importé(s), {b['doublons']} doublon(s), {b['erreurs']} en erreur "
          f"(dont {b['action_requise']} à traiter, {b['a_reessayer']} réessayé(s) plus tard), {b['ignores']} ignoré(s)"
          + (" ; causes : " + ", ".join(f"{k} {v}" for k, v in sorted(b["causes"].items())) if b["causes"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
