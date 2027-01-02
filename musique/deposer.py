"""Déposer des fichiers dans un dossier (Release) du dépôt de données, sans rien faire à la main sur GitHub.

Sources acceptées :
- un lien WeTransfer (we.tl/… ou wetransfer.com/downloads/…) — le .zip est décompressé ;
- un lien Google Drive public (« Tous les utilisateurs disposant du lien ») : fichier ou dossier ;
- un lien Dropbox ;
- une page « musique » TikTok (tiktok.com/music/…) : le son est téléchargé en mp3 ;
- un lien direct vers un fichier ;
- sans lien : les fichiers poussés par Claude dans le dossier `a-deposer/<dossier>/` du dépôt de données
  (ils sont ensuite retirés de Git pour ne pas l'alourdir).
Le lien est donné à Claude dans le chat, qui l'écrit dans `a-deposer/<dossier>/lien.txt` (dépôt privé) :
il ne passe JAMAIS par un champ du workflow, car les journaux du dépôt public sont visibles par tous.

Les noms sont nettoyés (minuscules, sans accents ni espaces) et, pour `sons` / `entrees` / `banque-<artiste>`,
préfixés par la clé de l'artiste si elle manque (ex. « 1981 COLORS.mp4 » → « lafouine_1981-colors.mp4 »).

Usage : python -m musique.deposer --dossier banque-lafouine --artiste lafouine --lien "https://we.tl/t-XXXX"
"""
from __future__ import annotations

import argparse
import os
import tempfile
import re
import shutil
import subprocess
import sys
import unicodedata
import zipfile
from pathlib import Path
from urllib.parse import urlparse

import requests

from .commun import DONNEES, TRAVAIL

EXTENSIONS = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg",
              ".opus", ".aiff", ".aif",      # 01/01 : mêmes formats que medias.EXT_VIDEO / EXT_AUDIO et l'import Drive
              ".txt", ".lrc")
NAVIGATEUR = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                            "Chrome/124.0 Safari/537.36"}


def nom_propre(nom: str, artiste: str = "", dossier: str = "") -> str:
    from .native_depot import est_maitre
    if est_maitre(nom, dossier):          # fichier maître d'une vidéo (M0123_artiste_son.mp4) : nom gardé tel quel
        return nom
    p = Path(nom)
    base = unicodedata.normalize("NFKD", p.stem.lower())
    base = "".join(ch for ch in base if not unicodedata.combining(ch))
    base = re.sub(r"__+", "\0", base)                      # garde le « __ » des reacts
    base = re.sub(r"[^a-z0-9_\0]+", "-", base).strip("-_")
    base = base.replace("\0", "__")
    cle = (artiste or "").lower()
    if cle and dossier not in ("banque-reacts", "banque-generale") and not base.startswith(cle + "_"):
        base = f"{cle}_{base}"
    return f"{base or 'fichier'}{p.suffix.lower()}"


def _telecharger(url: str, dest: Path, session: requests.Session | None = None) -> Path:
    s = session or requests.Session()
    with s.get(url, stream=True, timeout=600, headers=NAVIGATEUR, allow_redirects=True) as r:
        r.raise_for_status()
        if dest.is_dir():
            cd = r.headers.get("content-disposition", "")
            m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', cd)
            nom = requests.utils.unquote(m.group(1)) if m else Path(urlparse(r.url).path).name or "fichier"
            dest = dest / nom
        with open(dest, "wb") as f:
            for bloc in r.iter_content(1 << 20):
                f.write(bloc)
    return dest


def wetransfer_ids(adresse: str, page: str = "") -> tuple[str, list[str]] | None:
    """(hôte, [transfert, (destinataire,) hachage]) d'une adresse WeTransfer finale, y compris les adresses « de marque »
    (<nom>.wetransfer.com/downloads/…) ; à défaut, la première adresse de téléchargement citée dans la page."""
    for u in [adresse] + re.findall(r'https?:(?:\\?/){2}[a-z0-9.-]*wetransfer\.com(?:\\?/)downloads(?:\\?/)[A-Za-z0-9/\\]+', page or ""):
        pu = urlparse(u.replace("\\/", "/"))
        parties = [x for x in pu.path.split("/") if x]
        if "downloads" in parties and (pu.hostname or "").endswith("wetransfer.com"):
            ids = parties[parties.index("downloads") + 1:]
            if len(ids) >= 2:
                return pu.hostname, ids[:3]
    return None


def wetransfer(url: str, dossier: Path) -> Path:
    """Lien WeTransfer → fichier téléchargé (souvent un .zip). 01/01/2027 : les liens courts mènent de plus en plus à une
    adresse de marque (<nom>.wetransfer.com) ; l'appel de téléchargement se fait alors sur CET hôte, puis sur wetransfer.com.
    Les erreurs disent ce qui s'est passé (code, hôte, redirections) sans jamais afficher le lien (journaux publics)."""
    s = requests.Session()
    s.headers.update(NAVIGATEUR)
    page = s.get(url, timeout=60, allow_redirects=True)
    finale = page.url
    trouve = wetransfer_ids(finale, page.text)
    if not trouve:
        hote = urlparse(finale).hostname or "?"
        raise RuntimeError(f"lien WeTransfer non reconnu (réponse {page.status_code}, hôte {hote.split('.')[-2] if '.' in hote else hote}, "
                           f"{len(page.history)} redirection(s))")
    hote, ids = trouve
    transfert, hachage = ids[0], ids[-1]
    corps = {"security_hash": hachage, "intent": "entire_transfer"}
    if len(ids) == 3:
        corps["recipient_id"] = ids[1]
    m = re.search(r'name="csrf-token" content="([^"]+)"', page.text)
    codes = []
    for h in dict.fromkeys([hote, "wetransfer.com"]):
        entetes = {"x-requested-with": "XMLHttpRequest", "Content-Type": "application/json", "Origin": f"https://{h}",
                   "Referer": finale}
        if m:
            entetes["x-csrf-token"] = m.group(1)
        try:
            r = s.post(f"https://{h}/api/v4/transfers/{transfert}/download", json=corps, headers=entetes, timeout=60)
        except requests.RequestException as e:
            codes.append(type(e).__name__)
            continue
        codes.append(str(r.status_code))
        try:
            lien = (r.json() if r.ok else {}).get("direct_link")
        except ValueError:
            lien = None
        if lien:
            return _telecharger(lien, dossier, s)
    if codes and all(c in ("404", "410") for c in codes):
        raise RuntimeError(f"WeTransfer : lien expiré ou supprimé ({'/'.join(codes)})")
    raise RuntimeError(f"WeTransfer a refusé le téléchargement ({'/'.join(codes)}). Le lien a peut-être expiré "
                       "(7 jours). Sinon : Google Drive en « Tous les utilisateurs disposant du lien ».")


def tiktok_son(url: str, dossier: Path) -> Path:
    """Page « musique » TikTok (tiktok.com/music/…) → fichier audio du son (lien playUrl de la page).
    yt-dlp ne sait plus lire ces pages (extracteur tiktok:sound cassé)."""
    import json as _json
    s = requests.Session()
    s.headers.update(NAVIGATEUR | {"Accept-Language": "fr-FR,fr;q=0.9"})
    page = s.get(url, timeout=60, allow_redirects=True).text
    m = re.search(r'"playUrl":"(https?:[^"]+)"', page)
    if not m:
        raise RuntimeError("son TikTok introuvable sur la page (TikTok a peut-être bloqué le serveur). "
                           "Envoie le son en fichier (mp3) à Claude.")
    lien = _json.loads(f'"{m.group(1)}"')  # décode les \u002F
    ident = re.search(r"(\d{12,})", url)
    titre = re.search(r'"title":"([^"]{1,60})"', page)
    nom = f"tiktok-son-{ident.group(1) if ident else 'inconnu'}"
    if titre:
        nom = f"{_json.loads(chr(34) + titre.group(1) + chr(34))}-{nom}"
    dest = dossier / f"{nom}.mp3"
    _telecharger(lien, dest, s)
    if dest.stat().st_size < 20_000:
        raise RuntimeError("le fichier du son TikTok est vide ou bloqué")
    return dest


def google_drive(url: str, dossier: Path) -> list[Path]:
    import gdown
    if "/folders/" in url:
        fichiers = gdown.download_folder(url=url, output=str(dossier), quiet=True, use_cookies=False) or []
        return [Path(f) for f in fichiers]
    f = gdown.download(url=url, output=str(dossier) + "/", quiet=True, fuzzy=True)
    if not f:
        raise RuntimeError("Google Drive : téléchargement impossible (le partage doit être « Tous les "
                           "utilisateurs disposant du lien »)")
    return [Path(f)]


def tiktok_video(lien: str, dossier: Path) -> list[Path]:
    """Vidéo TikTok (vm.tiktok.com/… ou tiktok.com/@…/video/…) → mp4 + fiche .txt (description, son, durée)
    pour retrouver le passage du clip et du son que le propriétaire montre en exemple.
    1) page web (données de la page) ; 2) sinon yt-dlp sur l'adresse complète."""
    import json as _json
    s = requests.Session()
    s.headers.update(NAVIGATEUR | {"Accept-Language": "fr-FR,fr;q=0.9"})
    r = s.get(lien, timeout=60, allow_redirects=True)
    complet, page = r.url.split("?")[0], r.text
    ident = re.search(r"/video/(\d+)", complet)
    ident = ident.group(1) if ident else "inconnu"
    fiche, video = {}, None
    m = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', page, re.S)
    if m:
        try:
            it = _json.loads(m.group(1))["__DEFAULT_SCOPE__"]["webapp.video-detail"]["itemInfo"]["itemStruct"]
            mu = it.get("music") or {}
            fiche = {"description": it.get("desc"), "son": mu.get("title"), "auteur du son": mu.get("authorName"),
                     "son original": mu.get("original"), "duree": (it.get("video") or {}).get("duration"),
                     "compte": (it.get("author") or {}).get("uniqueId"), "lien": complet}
            v = it.get("video") or {}
            for cle in ("downloadAddr", "playAddr"):
                if v.get(cle):
                    dest = dossier / f"tiktok-{ident}.mp4"
                    try:
                        _telecharger(v[cle], dest, s)
                        if dest.stat().st_size > 50_000:
                            video = dest
                            break
                    except Exception as e:
                        print(f"TikTok : {cle} refusé ({e})")
        except (KeyError, ValueError) as e:
            print(f"TikTok : données de page illisibles ({e})")
    if video is None:
        try:
            import yt_dlp  # noqa: F401
        except ImportError:
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U", "yt-dlp"], check=True)
        r2 = subprocess.run([sys.executable, "-m", "yt_dlp", "-q", "--no-warnings", "-f", "best[ext=mp4]/best",
                             "-o", str(dossier / f"tiktok-{ident}.%(ext)s"), complet], capture_output=True, text=True)
        trouves = list(dossier.glob(f"tiktok-{ident}.*"))
        if r2.returncode != 0 or not trouves:
            raise RuntimeError(f"TikTok : vidéo impossible à télécharger ({(r2.stderr or '').strip()[-200:]}). "
                               "Envoie la vidéo en fichier à Claude.")
        video = trouves[0]
    txt = dossier / f"tiktok-{ident}.txt"
    txt.write_text("\n".join(f"{k} : {v}" for k, v in fiche.items()) + "\n", encoding="utf-8")
    print(f"TikTok : son « {fiche.get('son', '?')} » ({fiche.get('duree', '?')} s)")
    return [video, txt]


def recuperer(lien: str, dossier: Path) -> list[Path]:
    dossier.mkdir(parents=True, exist_ok=True)
    hote = urlparse(lien).netloc.lower()
    if "tiktok.com" in hote and "/music/" in lien:
        fichiers = [tiktok_son(lien, dossier)]
    elif "tiktok.com" in hote:
        fichiers = tiktok_video(lien, dossier)
    elif "we.tl" in hote or "wetransfer" in hote:
        fichiers = [wetransfer(lien, dossier)]
    elif "drive.google" in hote or "docs.google" in hote:
        fichiers = google_drive(lien, dossier)
    elif "dropbox" in hote:
        fichiers = [_telecharger(re.sub(r"dl=0", "dl=1", lien) if "dl=" in lien else lien + ("&" if "?" in lien else "?") + "dl=1",
                                 dossier)]
    else:
        fichiers = [_telecharger(lien, dossier)]
    sortie = []
    for f in fichiers:
        if f.suffix.lower() == ".zip" or zipfile.is_zipfile(f):
            with zipfile.ZipFile(f) as z:
                for info in z.infolist():
                    nom = Path(info.filename).name
                    if info.is_dir() or nom.startswith((".", "__MACOSX")) or "__MACOSX" in info.filename:
                        continue
                    cible = dossier / nom
                    with z.open(info) as src, open(cible, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    sortie.append(cible)
            f.unlink()
        else:
            sortie.append(f)
    return sortie


def release_existe(tag: str) -> bool:
    """Par l'API REST (GraphQL, utilisé par « gh release view », est refusé dans certaines sessions)."""
    import os
    depot = os.environ.get("GH_REPO") or (subprocess.run(
        ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"], capture_output=True, text=True).stdout or "").strip()
    return subprocess.run(["gh", "api", f"repos/{depot}/releases/tags/{tag}", "--silent"], capture_output=True).returncode == 0


def fichiers_de_la_release(tag: str) -> dict:
    """{nom: taille} des fichiers d'une Release (API REST)."""
    import json as _json
    depot = os.environ.get("GH_REPO") or ""
    r = subprocess.run(["gh", "api", f"repos/{depot}/releases/tags/{tag}", "--jq", "[.assets[] | {name, size}]"],
                       capture_output=True, text=True)
    try:
        return {a["name"]: a["size"] for a in _json.loads(r.stdout or "[]")} if r.returncode == 0 else {}
    except (ValueError, KeyError, TypeError):
        return {}


def deposer(fichiers: list[Path], release: str, artiste: str) -> list[str]:
    if not release_existe(release):
        raise RuntimeError(f"le dossier « {release} » n'existe pas : lance « Installation » avec l'artiste pour le créer")
    deposes = []
    for f in fichiers:
        if f.suffix.lower() not in EXTENSIONS:
            print(f"– {f.name} : ignoré (type non pris en charge)")
            continue
        if f.stat().st_size > 1_900_000_000:
            print(f"✘ {f.name} : trop gros pour GitHub (plus de 2 Go)")
            continue
        propre = f.with_name(nom_propre(f.name, artiste, release))
        # L'analyse audio relit f après ce dépôt. Ne jamais renommer l'original
        # ni écraser un autre fichier local ayant le même nom normalisé.
        with tempfile.TemporaryDirectory(prefix="depot-") as tmp:
            envoi = f
            if propre != f:
                envoi = Path(tmp) / propre.name
                try:
                    os.link(f, envoi)
                except OSError:
                    shutil.copyfile(f, envoi)
            # un master déjà en ligne (clips-…) n'est jamais remplacé (31/12)
            remplacer = [] if release.startswith("clips-") else ["--clobber"]
            r = subprocess.run(["gh", "release", "upload", release, str(envoi), *remplacer],
                               capture_output=True, text=True)
        if r.returncode != 0:
            print(f"✘ {propre.name} : {r.stderr.strip()[-200:]}")
            continue
        deposes.append(propre.name)
        print(f"✔ {propre.name} ({f.stat().st_size / 1e6:.1f} Mo) → {release}")
    return deposes


def deja_ranges(fichiers: list[Path], release: str, artiste: str, existants: dict | None) -> tuple[list[Path], dict]:
    """Sépare les fichiers à envoyer de ceux dont le contenu existe DÉJÀ dans une de nos Releases (même SHA-256) :
    (à envoyer, {nom prévu: "release:TAG/NOM" existant}). Rien n'est envoyé ni supprimé ici."""
    from . import medias, ressources
    a_envoyer, refs = [], {}
    for f in fichiers:
        lieu = ressources.copie_existante(medias.empreinte(f), release, existants) if existants and f.suffix.lower() in EXTENSIONS else None
        if lieu:
            refs[nom_propre(f.name, artiste, release)] = lieu
        else:
            a_envoyer.append(f)
    return a_envoyer, refs


def noter_references(refs: dict, release: str, artiste: str = "") -> int:
    """Fichiers non envoyés parce qu'ils existent déjà : la fiche du registre qui les attendait est rattachée au fichier
    existant, et une banque reçoit une entrée d'index qui pointe dessus (voir ressources.noter_reference)."""
    from . import medias, ressources
    chemin = DONNEES / "data" / "medias.json"
    reg = medias.charger(chemin) if chemin.exists() else {"medias": {}}
    n = 0
    for nom, lieu in refs.items():
        if release.startswith("banque-") and lieu.removeprefix("release:").split("/", 1)[0] != release:
            ressources.noter_reference(release, nom, lieu)
        for m in reg["medias"].values():
            if (m.get("a_deposer") or {}).get("nom") == nom:
                medias.rattacher(m, lieu, artiste)
                m.pop("a_deposer")
                n += 1
    if n:
        medias.sauver(reg, chemin)
    return n


def noter_emplacements(deposes: list, dossier: str) -> int:
    """Fiches du registre des médias qui attendaient ces fichiers (`a_deposer`) : emplacement noté."""
    from . import medias
    chemin = DONNEES / "data" / "medias.json"
    if not chemin.exists():
        return 0
    reg = medias.charger(chemin)
    noms = {Path(str(x)).name for x in deposes}
    tag = dossier if release_existe(dossier) else "entrees"
    n = 0
    for m in reg["medias"].values():
        c = m.get("a_deposer")
        if c and c.get("nom") in noms:
            medias._ajouter_unique(m.setdefault("emplacements", []), f"release:{tag}/{c['nom']}")
            m.pop("a_deposer")
            n += 1
    if n:
        medias.sauver(reg, chemin)
    return n


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--dossier", required=True, help="sons | entrees | banque-generale | banque-reacts | banque-<artiste>")
    p.add_argument("--artiste", default="")
    p.add_argument("--lien", default="")
    a = p.parse_args()
    from . import suspensions
    if "ressources" in suspensions.charger(DONNEES / "data"):
        print("Récupération des ressources suspendue dans Clipping Studio : rien n'est déposé")
        return 1
    dossier = a.dossier.strip().lower()
    travail = TRAVAIL / "depot"
    if travail.exists():
        shutil.rmtree(travail)
    git = DONNEES / "a-deposer" / dossier
    # Le lien est écrit par Claude dans le dépôt PRIVÉ (a-deposer/<dossier>/lien.txt) : il n'apparaît jamais
    # dans les journaux publics des workflows (sinon n'importe qui pourrait télécharger les fichiers).
    lien = a.lien.strip()
    if not lien and (git / "lien.txt").exists():
        lien = (git / "lien.txt").read_text(encoding="utf-8").strip()
    if lien:
        print("::add-mask::" + lien)
        fichiers = recuperer(lien, travail)
    else:  # fichiers poussés par Claude dans le dépôt de données
        if not git.exists():
            print(f"Rien à déposer (ni lien, ni fichiers dans a-deposer/{dossier})")
            return 1
        travail.mkdir(parents=True)
        fichiers = []
        for f in sorted(git.iterdir()):
            if f.is_file() and f.name not in ("lien.txt", "natives.json"):
                shutil.copy2(f, travail / f.name)
                fichiers.append(travail / f.name)
    print(f"{len(fichiers)} fichier(s) récupéré(s)")
    refs = {}
    from .commun import reglages
    if (reglages().get("stockage") or {}).get("references_entre_releases") is True:     # éteint par défaut
        from . import ressources
        fichiers, refs = deja_ranges(fichiers, dossier, a.artiste.strip(), ressources.inventaire_releases())
        if refs:
            noter_references(refs, dossier, a.artiste.strip())
            print(f"{len(refs)} fichier(s) déjà présent(s) dans nos dossiers (même contenu) : rattaché(s), aucune copie envoyée")
    deposes = deposer(fichiers, dossier, a.artiste.strip())
    if deposes:
        noter_emplacements(deposes, dossier)
    # 02/01 : vidéos natives préparées (a-deposer/clips-…/natives.json) → fiche, décision et registre écrits ici
    from . import native_depot
    natives = native_depot.passage(git, travail, dossier, deposes, DONNEES / "data", presents=lambda: fichiers_de_la_release(dossier))
    for code, etat in natives.items():
        print(f"vidéo native {code} : {etat}")
    if natives and not deposes and all(x in ("écrite", "déjà enregistrée") for x in natives.values()):
        deposes = ["(déjà en ligne)"]          # second passage après un dépôt réussi : on termine proprement
    if git.exists() and deposes:
        shutil.rmtree(git)  # le workflow retire ensuite ces fichiers (et le lien) de Git
    print(f"Terminé : {len(deposes)} fichier(s) dans « {dossier} »")
    return 0 if (deposes or refs) else 1


if __name__ == "__main__":
    sys.exit(main())
