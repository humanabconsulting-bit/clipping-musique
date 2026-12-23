"""Prototype d'acquisition (Media Acquisition Engine, 23/12) — NON branché à la production.

Une ressource (lien autorisé) → vérif. anti-doublon AVANT téléchargement → récupération par le connecteur
existant (musique/deposer.py : Drive, WeTransfer, Dropbox, TikTok, lien direct, ZIP) ou depuis une Release
privée → contrôle qualité (musique/medias.py) → fiche au registre → emplacement préparé dans une Release
privée (l'envoi lui-même reste fait par deposer.deposer(), comme aujourd'hui).

Jamais de contournement : un refus (403, CAPTCHA, lien expiré…) donne un statut clair et on passe à la suite.

Usage :
  python -m musique.acquisition <lien|release:TAG/NOM> --artiste genezio --titre "Oh Mama" --type clip_officiel \
         [--campagne ID] [--origine campagne] [--autorisation "fourni par la campagne"] [--sans-enregistrer]
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import medias
from .deposer import nom_propre, recuperer as recuperer_lien

# type de ressource → Release privée où le fichier sera rangé (structure existante, rien de nouveau à créer)
RELEASE_PAR_TYPE = {"audio": "sons", "master_audio": "sons", "lifestyle": "banque-generale"}


def release_cible(type_media: str, artiste: str) -> str:
    return RELEASE_PAR_TYPE.get(type_media, f"banque-{artiste}")


def depuis_release(ref: str, dossier: Path, depot: str = "humanabconsulting-bit/clipping-musique-donnees") -> list[Path]:
    """`release:TAG/NOM` → fichier téléchargé depuis une Release privée (API REST GitHub, jeton de gh)."""
    import requests
    tag, nom = ref.split(":", 1)[1].split("/", 1)
    jeton = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True).stdout.strip()
    h = {"Authorization": f"Bearer {jeton}", "Accept": "application/vnd.github+json"}
    r = requests.get(f"https://api.github.com/repos/{depot}/releases/tags/{tag}", headers=h, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"Release {tag} introuvable ({r.status_code})")
    asset = next((x for x in r.json().get("assets", []) if x["name"] == nom), None)
    if not asset:
        raise RuntimeError(f"Release {tag} : {nom} introuvable")
    dest = dossier / nom
    with requests.get(asset["url"], headers=h | {"Accept": "application/octet-stream"}, stream=True, timeout=600) as d:
        d.raise_for_status()
        with open(dest, "wb") as f:
            for morceau in d.iter_content(1 << 20):
                f.write(morceau)
    return [dest]


def statut_erreur(message: str) -> str:
    """Classe un échec. LIEN_EXPIRE seulement quand c'est CERTAIN (il n'est plus jamais réessayé) : un refus
    « peut-être expiré » (403) reste ACCES_REFUSE, réessayé au passage suivant."""
    debut = message.split(" ", 1)[0].strip(" :")
    if debut in medias.STATUTS:
        return debut
    m = message.lower()
    if any(x in m for x in ("403", "401", "refus", "captcha", "partage doit", "proxy")):
        return "ACCES_REFUSE"
    if re.search(r"\b410\b|a expiré|has expired|lien expiré|transfer expired", m):
        return "LIEN_EXPIRE"
    if re.search(r"\b404\b|introuvable|not found", m):
        return "SOURCE_MANQUANTE"
    return "VALIDATION_NECESSAIRE"


def raison_sure(message: str) -> str:
    """Raison d'échec sans aucune adresse (pour le suivi privé)."""
    return re.sub(r"https?://\S+|host='[^']+'", "<lien>", message)[:200]


def acquerir(source: str, *, artiste: str, titre: str = "", type_media: str = "autre", campagne: str = "",
             origine: str = "", autorisation: str = "", reg: dict | None = None,
             telecharger=None, ranger=None, apres=None) -> list[dict]:
    """Retourne une liste de résultats {statut, fiche?, nouveau?, message}. Ne lève jamais : un échec ne
    bloque pas les autres ressources.

    `ranger(fichier, release, artiste) -> "release:TAG/NOM"` (facultatif) envoie un fichier nouveau et vérifié
    dans une Release privée AVANT que le dossier temporaire ne soit effacé ; l'emplacement n'est inscrit au
    registre qu'une fois l'envoi réussi. Sans `ranger` (ou s'il échoue), la fiche garde `a_deposer`."""
    reg = reg if reg is not None else medias.charger()
    deja = medias.deja_la(reg, url=source)
    if deja:
        medias._ajouter_unique(deja.setdefault("campagnes", []), campagne)
        return [{"statut": "DEJA_LA", "fiche": deja, "message": f"déjà au registre ({deja['id']}) : rien téléchargé"}]
    dossier = Path(tempfile.mkdtemp(prefix="acq-"))
    try:
        try:
            if telecharger:
                fichiers = telecharger(source, dossier)
            elif source.startswith("release:"):
                fichiers = depuis_release(source, dossier)
            else:
                fichiers = recuperer_lien(source, dossier)
        except Exception as e:  # noqa: BLE001 — on classe l'échec, on ne relance pas
            return [{"statut": statut_erreur(str(e)), "message": str(e)[:300]}]
        sortie = []
        for f in fichiers:
            if f.suffix.lower() not in medias.EXT_VIDEO | medias.EXT_AUDIO:
                continue  # fiches .txt, images… : gardées hors registre
            tag = release_cible(type_media, artiste)
            nom = nom_propre(f.name, artiste, tag)
            try:
                fiche, nouveau = medias.enregistrer(
                    reg, f, artiste=artiste, titre=titre, type_media=type_media, origine=origine, url=source,
                    campagne=campagne, autorisation=autorisation)
            except medias.MediaInvalide as e:
                sortie.append({"statut": "VALIDATION_NECESSAIRE", "message": f"{f.name} : {e}"})
                continue
            message = f"{fiche['id']} {f.name} → release {tag}/{nom} (à déposer)"
            if nouveau and fiche["statut"] == "QUALITE_VERIFIEE":
                fiche["a_deposer"] = {"release": tag, "nom": nom}
                if ranger:
                    try:
                        emplacement = ranger(f, tag, artiste)
                        medias._ajouter_unique(fiche.setdefault("emplacements", []), emplacement)
                        fiche.pop("a_deposer", None)
                        message = f"{fiche['id']} {f.name} → {emplacement}"
                    except Exception as e:  # noqa: BLE001 — la fiche garde a_deposer, on réessaiera
                        message = f"{fiche['id']} {f.name} : envoi dans les Releases raté ({type(e).__name__})"
                if apres:   # traitement automatique (son, identification, extraction) tant que le fichier est là
                    try:
                        fiche["traitement"] = apres(f, fiche, reg)
                    except Exception as e:  # noqa: BLE001 — n'empêche jamais l'acquisition
                        fiche["traitement"] = {"erreur": raison_sure(str(e))}
            sortie.append({"statut": fiche["statut"], "fiche": fiche, "nouveau": nouveau, "message": message})
        return sortie or [{"statut": "SOURCE_MANQUANTE", "message": "aucun fichier audio ou vidéo dans la source"}]
    finally:
        shutil.rmtree(dossier, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m musique.acquisition")
    p.add_argument("source")
    p.add_argument("--artiste", required=True)
    p.add_argument("--titre", default="")
    p.add_argument("--type", dest="type_media", default="autre", choices=medias.TYPES)
    for o in ("campagne", "origine", "autorisation"):
        p.add_argument(f"--{o}", default="")
    p.add_argument("--sans-enregistrer", action="store_true", help="essai : ne touche pas à data/medias.json")
    a = p.parse_args(argv)
    reg = medias.charger()
    res = acquerir(a.source, artiste=a.artiste, titre=a.titre, type_media=a.type_media, campagne=a.campagne,
                   origine=a.origine, autorisation=a.autorisation, reg=reg)
    for r in res:
        print(f"{r['statut']:<22} {r['message']}")
        if r.get("fiche"):
            print("   ", medias._resume(r["fiche"]["qualite"]))
    if not a.sans_enregistrer:
        medias.sauver(reg)
    return 0 if all(r["statut"] in ("QUALITE_VERIFIEE", "DEJA_LA") for r in res) else 1


if __name__ == "__main__":
    raise SystemExit(main())
