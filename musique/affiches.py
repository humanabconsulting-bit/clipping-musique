"""Affiches des vidéos pour l'application : la 1re image de l'export final, en petit (360 px de large, ~10 Ko).

Après l'export et ses contrôles, l'image est déposée dans la Release privée `affiches-AAAA-MM` sous le nom `<code>.jpg`
et la fiche de la vidéo reçoit `"affiche": {"type": "release", "tag": "affiches-AAAA-MM", "nom": "<code>.jpg"}`.
Une vidéo refaite a un nouveau code, donc une nouvelle image. Un échec d'affiche ne fait JAMAIS échouer un montage :
`pour_clip` ne lève aucune erreur, la fiche reste simplement sans affiche (le rattrapage la fera).

Rattrapage des vidéos existantes (reprend où il s'est arrêté, ne refait jamais une image déjà faite) :
  python -m musique.affiches rattraper [--minutes 8] [--maximum 0]
ou, sans nouveau workflow, le workflow « Récupérer une vidéo » avec le code `AFFICHES` (ou `AFFICHES:12` pour 12 min).
Pour lire le moins d'octets possible, l'image est d'abord extraite directement sur l'adresse distante du fichier
(les exports ont leur index au début : seuls l'en-tête et la première image sont lus) ; si cela échoue, la vidéo est
téléchargée seule, l'image extraite, puis le fichier local supprimé aussitôt.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from .commun import CLIPS, DATA, ecrire, lire

PREFIXE = "affiches-"
TAG_OK = re.compile(r"^[A-Za-z0-9.-]{1,60}$")
NOM_OK = re.compile(r"^[A-Z]{1,3}[0-9]{4,6}\.jpg$")
LARGEUR = 360


def tag_du_mois(quand: datetime | None = None) -> str:
    return PREFIXE + (quand or datetime.now(timezone.utc)).strftime("%Y-%m")


def nom(code: str) -> str:
    return f"{str(code or '').strip().upper()}.jpg"


def fiche(tag: str, fichier: str) -> dict:
    """Entrée écrite dans la fiche de la vidéo. Tag ou nom hors format : refus (jamais une fiche approximative)."""
    if not TAG_OK.match(tag or "") or not NOM_OK.match(fichier or ""):
        raise ValueError("affiche : tag ou nom de fichier hors format")
    return {"type": "release", "tag": tag, "nom": fichier}


def commande_ffmpeg(source: str, sortie: Path, entetes: str = "") -> list[str]:
    return ["ffmpeg", "-v", "error", "-y", *(["-headers", entetes] if entetes else []), "-i", str(source), "-frames:v", "1",
            "-vf", f"scale={LARGEUR}:-2", "-q:v", "5", str(sortie)]


def extraire(source: str, sortie: Path, entetes: str = "", delai: int = 60, lancer=subprocess.run) -> bool:
    """Première image de `source` (fichier ou adresse) → JPEG. Vrai si un fichier non vide a été écrit."""
    try:
        r = lancer(commande_ffmpeg(source, sortie, entetes), capture_output=True, timeout=delai)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and sortie.exists() and sortie.stat().st_size > 500


def _gh(*args, lancer=subprocess.run) -> subprocess.CompletedProcess:
    return lancer(["gh", *args], capture_output=True, text=True)


def deposer(fichier: Path, tag: str, lancer=subprocess.run) -> bool:
    """Dépose l'image dans la Release (créée au besoin). `--clobber` : jamais deux fichiers du même nom."""
    if not TAG_OK.match(tag) or not NOM_OK.match(fichier.name):
        return False
    if _gh("release", "view", tag, lancer=lancer).returncode != 0:
        if _gh("release", "create", tag, "--title", f"Affiches {tag[len(PREFIXE):]}", "--notes",
               "Premières images des vidéos, pour l'application.", lancer=lancer).returncode != 0 \
                and _gh("release", "view", tag, lancer=lancer).returncode != 0:      # créée entre-temps par un autre passage
            return False
    return _gh("release", "upload", tag, str(fichier), "--clobber", lancer=lancer).returncode == 0


def pour_clip(c: dict, chemin: str | Path, log=print, tag: str | None = None, lancer=subprocess.run) -> dict | None:
    """Après l'export final : image extraite, déposée, fiche complétée. Ne lève jamais d'erreur."""
    try:
        if not c.get("code") or not Path(chemin).exists():
            return None
        tag = tag or tag_du_mois()
        f = fiche(tag, nom(c["code"]))
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / f["nom"]
            if not extraire(str(chemin), image, lancer=lancer) or not deposer(image, tag, lancer=lancer):
                log(f"   affiche non faite pour {c['code']} (le rattrapage la refera)")
                return None
        c["affiche"] = f
        return f
    except Exception as e:  # noqa: BLE001 — une affiche ne doit jamais faire échouer un montage
        try:
            log(f"   affiche non faite ({type(e).__name__})")
        except Exception:  # noqa: BLE001
            pass
        return None


# ---------------------------------------------------------------- rattrapage
def a_faire(clips: list[dict]) -> list[dict]:
    """Vidéos qui ont (peut-être) encore leur fichier et pas encore d'affiche, les plus récentes d'abord."""
    lot = [c for c in clips if c.get("code") and not c.get("affiche") and (c.get("video") or {}).get("type") == "release"
           and (c.get("video") or {}).get("tag") and (c.get("video") or {}).get("nom")]
    return sorted(lot, key=lambda c: str(c.get("traite_le") or ""), reverse=True)


def _releases(lancer=subprocess.run) -> dict:
    """{tag: {nom du fichier: identifiant}} de toutes les Releases du dépôt de données (lecture seule)."""
    depot = os.environ.get("GH_REPO") or os.environ.get("DEPOT_DONNEES") or ""
    r = _gh("api", "--paginate", f"repos/{depot}/releases?per_page=100", "--jq",
            ".[] | {tag: .tag_name, assets: [.assets[] | {name, id}]}", lancer=lancer)
    out = {}
    if r.returncode != 0:
        return out
    for ligne in r.stdout.splitlines():
        try:
            x = json.loads(ligne)
        except ValueError:
            continue
        out[x["tag"]] = {a["name"]: a["id"] for a in x.get("assets") or []}
    return out


def adresse_distante(identifiant: int) -> str:
    """Adresse signée et temporaire du fichier (jamais affichée) : la redirection de l'API, sans la suivre."""
    depot = os.environ.get("GH_REPO") or os.environ.get("DEPOT_DONNEES") or ""
    jeton = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if not depot or not jeton:
        return ""
    try:
        import requests
        r = requests.get(f"https://api.github.com/repos/{depot}/releases/assets/{identifiant}", allow_redirects=False, timeout=30,
                         headers={"Accept": "application/octet-stream", "Authorization": f"Bearer {jeton}"})
        return r.headers.get("Location", "") if r.status_code in (301, 302, 303, 307, 308) else ""
    except Exception:  # noqa: BLE001
        return ""


def _image_d_une_video(v: dict, identifiant: int, image: Path, lancer=subprocess.run, adresse=adresse_distante) -> str:
    """"distant", "telechargee" ou "" (échec). Le fichier téléchargé est supprimé avant de rendre la main."""
    url = adresse(identifiant)
    if url and extraire(url, image, lancer=lancer):
        return "distant"
    with tempfile.TemporaryDirectory() as tmp:
        if _gh("release", "download", v["tag"], "-p", v["nom"], "-D", tmp, lancer=lancer).returncode == 0 \
                and extraire(str(Path(tmp) / v["nom"]), image, lancer=lancer):
            return "telechargee"
    return ""


def rattraper(minutes: float = 8, maximum: int = 0, log=print, lancer=subprocess.run, adresse=adresse_distante,
              horloge=time.monotonic, sauver=None) -> dict:
    """Fait les affiches manquantes pendant au plus `minutes`, puis écrit les fiches. Relancer = reprendre la suite."""
    debut = horloge()
    clips = lire(CLIPS, []) or []
    lot = a_faire(clips)
    releases = _releases(lancer) if lot else {}
    faites = {n: t for t, noms in releases.items() if t.startswith(PREFIXE) for n in noms}      # image déjà en ligne → jamais refaite
    bilan = {"a_faire": len(lot), "deja_en_ligne": 0, "distant": 0, "telechargee": 0, "sans_fichier": 0, "echecs": 0, "restent": 0}
    nouvelles = {}
    tag = tag_du_mois()
    for c in lot:
        if horloge() - debut > minutes * 60 or (maximum and len(nouvelles) >= maximum):
            break
        v, n = c["video"], nom(c["code"])
        try:
            if n in faites:
                nouvelles[c["id"]] = fiche(faites[n], n)
                bilan["deja_en_ligne"] += 1
                continue
            identifiant = (releases.get(v["tag"]) or {}).get(v["nom"])
            if identifiant is None:
                bilan["sans_fichier"] += 1            # vidéo supprimée : pas d'affiche possible, on ne la refait pas pour ça
                continue
            with tempfile.TemporaryDirectory() as tmp:
                image = Path(tmp) / n
                comment = _image_d_une_video(v, identifiant, image, lancer, adresse)
                if comment and deposer(image, tag, lancer=lancer):
                    nouvelles[c["id"]] = fiche(tag, n)
                    bilan[comment] += 1
                else:
                    bilan["echecs"] += 1
        except Exception:  # noqa: BLE001 — une vidéo en échec n'arrête pas les autres
            bilan["echecs"] += 1
    if nouvelles:
        (sauver or _ecrire_fiches)(nouvelles)
    bilan["restent"] = bilan["a_faire"] - len(nouvelles) - bilan["sans_fichier"]
    bilan["secondes"] = round(horloge() - debut)
    log("Affiches : " + ", ".join(f"{k} {v}" for k, v in bilan.items()))
    return bilan


def _ecrire_fiches(nouvelles: dict) -> None:
    """Écrit les affiches sur les fiches À JOUR (données relues juste avant, pour ne rien écraser d'un montage en cours)."""
    depot = DATA.parent
    if (depot / ".git").exists():
        subprocess.run(["git", "-C", str(depot), "pull", "-q", "--rebase"], capture_output=True)
    clips = lire(CLIPS, []) or []
    for c in clips:
        if c.get("id") in nouvelles and not c.get("affiche"):
            c["affiche"] = nouvelles[c["id"]]
    ecrire(CLIPS, clips)


def depuis_code(code: str) -> float | None:
    """« AFFICHES » ou « AFFICHES:12 » (minutes) dans le champ « code » du workflow de récupération. None = autre chose."""
    m = re.fullmatch(r"AFFICHES(?::(\d{1,2}))?", str(code or "").strip().upper())
    return None if not m else float(m.group(1) or 8)


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(description="Affiches des vidéos")
    p.add_argument("action", choices=["rattraper"])
    p.add_argument("--minutes", type=float, default=8)
    p.add_argument("--maximum", type=int, default=0)
    a = p.parse_args(argv)
    rattraper(a.minutes, a.maximum)
    return 0


if __name__ == "__main__":
    sys.exit(main())
