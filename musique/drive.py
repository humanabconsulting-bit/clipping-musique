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
FIN = ("TERMINEE", "IGNOREE", "ARRETER")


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


def nom_fichier(f: dict) -> str:
    """Nom sûr pour le fichier téléchargé ; un nom vide (« .mp3 » envoyé depuis le téléphone) reçoit un nom
    neutre qui garde l'extension, sinon il ne serait pas reconnu comme audio / vidéo."""
    nom = propre(f.get("name") or "")
    m = re.search(r"(\.[A-Za-z0-9]{2,5})$", nom)
    ext = m.group(1).lower() if m else ""
    if not ext or not nom[: -len(ext)].strip(" ._-"):
        return f"depot-{f['id'][:10]}{ext}"
    return nom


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
    slug = _slug   # 28/12 : pas d'import de visuels (numpy n'est pas installé dans le workflow Drive)
    s = slug(nom)
    for a in artistes:
        if s in (slug(a.get("cle", "")), slug(a.get("nom", ""))):
            return a["cle"]
    return s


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


def nouveaux(api: Drive, etat: dict) -> list[dict]:
    """Fichiers déposés pas encore importés (même identifiant + même contenu = déjà fait)."""
    vus = etat.setdefault("importes", {})
    out = []
    lieux = [("Lifestyle", None, etat["base"]["Lifestyle"])]
    lieux += [("Artistes", cle, d["id"]) for cle, d in (etat.get("artistes") or {}).items()]
    lieux += [("Football", cle, d["id"]) for cle, d in (etat.get("joueurs") or {}).items()]
    for cid, d in (etat.get("campagnes") or {}).items():
        if not d.get("archive"):
            lieux += [(s, cid, fid) for s, fid in d["sous"].items()]
    for sous, cid, fid in lieux:
        for f in api.enfants(fid):
            if f["mimeType"].startswith("application/vnd.google-apps"):
                continue
            if vus.get(f["id"]) == (f.get("md5Checksum") or f.get("size")):
                continue
            out.append({**f, "sous": sous, "campagne": cid})
    return out


def importer(api: Drive, f: dict, campagnes: dict, etat: dict, reg: dict, ranger=None, apres=None) -> str:
    """Importe UN fichier. Retourne le statut (jamais d'exception : un fichier ne bloque pas les autres)."""
    from . import acquisition
    url = f"https://drive.google.com/file/d/{f['id']}"

    def telecharger(_source, dossier):
        return [api.telecharger(f["id"], Path(dossier) / nom_fichier(f))]

    if f["sous"] == "Artistes":
        # vidéos de l'artiste (réseaux sociaux) déposées par le propriétaire → banque-<artiste>
        cle = f["campagne"]
        try:
            dest = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / nom_fichier(f)
            api.telecharger(f["id"], dest)
            if ranger:
                creer_banque(f"banque-{cle}")
                ranger(dest, f"banque-{cle}", cle)
            etat.setdefault("banques_a_indexer", [])
            if f"banque-{cle}" not in etat["banques_a_indexer"]:
                etat["banques_a_indexer"].append(f"banque-{cle}")
            statut = "ARTISTE_DEPOSE"
        except Exception as e:  # noqa: BLE001
            return f"ECHEC:{type(e).__name__}"
    elif f["sous"] == "Football":
        # 28/12 : banque Football (par joueur), indépendante du lifestyle ; le son des vidéos n'est jamais utilisé
        cle = f["campagne"]
        try:
            dest = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / nom_fichier(f)
            api.telecharger(f["id"], dest)
            if ranger:
                creer_banque("banque-football")
                ranger(dest, "banque-football", cle)
            etat.setdefault("banques_a_indexer", [])
            if "banque-football" not in etat["banques_a_indexer"]:
                etat["banques_a_indexer"].append("banque-football")
            statut = "FOOTBALL_DEPOSE"
        except Exception as e:  # noqa: BLE001
            return f"ECHEC:{type(e).__name__}"
    elif f["sous"] == "Lifestyle":
        try:
            dest = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / nom_fichier(f)
            api.telecharger(f["id"], dest)
            (ranger or (lambda *_: None))(dest, "banque-generale", "lifestyle")
            statut = "LIFESTYLE_DEPOSE"
        except Exception as e:  # noqa: BLE001
            return f"ECHEC:{type(e).__name__}"
    else:
        c = campagnes.get(f["campagne"]) or {}
        from .ressources import artiste_cle
        trk = ((lire(DATA / "agence.json", {}) or {}).get("tracklists") or {}).get(f["campagne"], {}).get("titres") or []
        titre = titre_depot(f["name"], c, trk) if f["sous"] == "Audio" else (
            strategie.titre_campagne(c)[1] or c.get("titre") or "")
        res = acquisition.acquerir(url, artiste=artiste_cle(c), titre=titre, type_media=SOUS[f["sous"]],
                                   campagne=f["campagne"], origine="drive-proprietaire",
                                   autorisation="déposé par le propriétaire dans son Google Drive", reg=reg,
                                   telecharger=telecharger, ranger=ranger, apres=apres)
        statut = res[0]["statut"] if res else "VIDE"
        if statut not in ("QUALITE_VERIFIEE", "DEJA_LA"):
            return statut       # sera retenté au prochain passage
    etat["importes"][f["id"]] = f.get("md5Checksum") or f.get("size")
    return statut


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
    api = Drive.depuis_env()
    if api is None:
        print("Dépôt Drive pas encore connecté : secret GDRIVE_SA_JSON absent")
        return 0
    from . import medias, ressources, sources
    camp = (lire(DATA / "campagnes.json", {}) or {}).get("campagnes") or {}
    evals = ((lire(DATA / "agence.json", {}) or {}).get("evaluations")) or {}
    etat = lire(ETAT, {}) or {}
    try:
        r = preparer(api, racine, camp, evals, etat)
    except Exception as e:  # noqa: BLE001
        print(f"✘ accès au dossier Drive refusé ({type(e).__name__}) : le dossier est-il partagé avec le compte de service ?")
        ecrire(ETAT, etat)
        return 1
    reg = medias.charger()
    ranger = ressources.ranger_release if a.ranger else None
    stats = {}
    for f in nouveaux(api, etat):
        s = importer(api, f, camp, etat, reg, ranger=ranger, apres=sources.apres(ranger))
        stats[s] = stats.get(s, 0) + 1
    medias.sauver(reg)
    # banques d'artistes à réindexer (lu par le workflow ; noms jamais affichés dans le journal public)
    Path("banques_a_indexer.txt").write_text("\n".join(etat.pop("banques_a_indexer", [])) + "\n")
    etat["dernier_passage"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    ecrire(ETAT, etat)
    print(f"Drive : {r['crees']} dossier(s) de campagne créé(s), {r['archives']} archivé(s) ; fichiers : "
          + (", ".join(f"{k} {v}" for k, v in sorted(stats.items())) or "aucun nouveau"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
