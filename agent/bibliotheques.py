"""Recherche locale dans les bibliothèques d'artistes autorisées. Aucun téléchargement."""
from __future__ import annotations

import re
import hashlib
import json
import time
import subprocess
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from musique import recuperation as r


def youtube_id(url):
    try:
        u = urlsplit(url)
        if u.scheme != "https" or u.username or u.password or u.port not in (443, None):
            return ""
        host = u.hostname
    except (ValueError, TypeError):
        return ""
    if host == "youtu.be":
        ident = u.path.lstrip("/")
    elif host in {"youtube.com","www.youtube.com","m.youtube.com","music.youtube.com"}:
        if u.path == "/watch":
            valeurs = parse_qs(u.query).get("v", [])
            ident = valeurs[0] if len(valeurs) == 1 else ""
        elif u.path.startswith(("/shorts/", "/embed/", "/live/")):
            ident = u.path.split("/", 2)[2]
        else:
            return ""
    else:
        return ""
    return ident if re.fullmatch(r"[a-zA-Z0-9_-]{11}", ident) else ""


def code(valeur):
    chaine = re.sub(r"[ -]", "", str(valeur or "").upper())
    return chaine if re.fullmatch("[A-Z]{2}[A-Z0-9]{3}[0-9]{7}", chaine) else ""


def _identite(base, artiste, titre, cache):
    """Réutilise une identification positive pendant sept jours dans la base privée du Mac."""
    cle = "isrc:" + hashlib.sha256(json.dumps([artiste, titre]).encode()).hexdigest()
    if cle in cache:
        return cache[cle]
    try:
        valeur = json.loads(base.lire_etat(cle, "{}"))
        if valeur.get("expiration", 0) > time.time() and code(valeur.get("isrc")):
            cache[cle] = valeur
            return valeur
    except (ValueError, TypeError, AttributeError):
        pass
    cache[cle] = {}
    try:
        meta = r.identite_deezer(artiste, titre)
        if meta.get("trouve") and code(meta.get("isrc")):
            valeur = {"isrc": code(meta["isrc"]), "duree_s": float(meta.get("duree_s") or 0),
                      "expiration": time.time() + 7 * 86400}
            base.ecrire_etat(cle, json.dumps(valeur))
            cache[cle] = valeur
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return cache[cle]


def chercher(cfg, cle, artiste, titre, campagne, piste, cache, *, single, sonder=None, base_locale=None):
    """Les chemins par artiste sont configurés sur le Mac. Une URL seule n'est jamais un média."""
    racines = cfg.get("bibliotheques_autorisees", {}).get(cle, [])
    if not isinstance(racines, list) or not racines:
        return []
    sonder = sonder or r.sonder
    cible = r.norm(titre)
    if not cible:
        return []
    isrc = code(piste.get("isrc") or (campagne.get("isrc") if single else ""))
    duree = None
    liens = [piste.get("youtube")]
    if single:
        liens.extend(x.get("url") or x.get("lien") for x in campagne.get("ressources") or [] if isinstance(x,dict))
        liens.append(campagne.get("youtube"))
    ids = {youtube_id(x) for x in liens if isinstance(x,str)} - {""}
    artistes = {r.norm(n).replace(" ", "") for n in (artiste,cle)}
    trouves = []
    for racine in racines:
        if not isinstance(racine, str) or not racine.strip():
            continue
        base = Path(racine).expanduser()
        if not base.is_absolute() or base == Path("/") or base.is_symlink():
            continue
        k = ("inventaire",base)
        if k not in cache:
            cache[k] = list(r.index_mac([base]))
        for f, _ in cache[k]:
            if f not in cache:
                try:
                    cache[f] = sonder(f)
                except (OSError,ValueError,TypeError,subprocess.SubprocessError):
                    cache[f] = {}
            info = cache[f]
            if not info.get("lisible") or not info.get("son") or r.extrait(info,None):
                continue
            tags = info.get("tags") or {}
            morceau = r.norm(tags.get("title",""))
            auteur = r.norm(re.split(r" (?:ft[.]?|feat[.]?|&|x) ",tags.get("artist",""),flags=re.I)[0]).replace(" ","")
            present = code(tags.get("isrc") or tags.get("tsrc"))
            if auteur and auteur not in artistes:
                continue
            if (morceau and morceau != cible) or r.alertes_version(f.stem+" "+morceau,titre):
                continue
            yt = {youtube_id(tags.get(champ,"")) for champ in ("purl","comment","url")}
            yt.update(re.findall(r"\[([a-zA-Z0-9_-]{11})\]",f.stem))
            yt.discard("")
            if ids and yt and not yt.intersection(ids):
                continue
            if present and not isrc and base_locale is not None:
                meta = _identite(base_locale, artiste, titre, cache)
                isrc, duree = meta.get("isrc"), meta.get("duree_s")
                if not isrc:
                    continue
            if isrc and present and (isrc != present or r.extrait(info, duree)):
                continue
            preuve = ""
            if isrc and isrc == present:
                preuve = "ISRC"
            elif len(ids) == 1 and yt == ids:
                preuve = "ID_VIDEO"
            elif auteur and morceau == cible:
                preuve = "TAGS"
            if preuve:
                trouves.append({"chemin":str(f),"preuve":preuve,"audio":f.suffix.lower() in r.EXT_AUDIO})
    trouves.sort(key=lambda t:(not t["audio"],["ISRC","ID_VIDEO","TAGS"].index(t["preuve"]),t["chemin"]))
    if not trouves:
        return []
    premier=trouves[0]
    exaequo = {Path(t["chemin"]) for t in trouves
               if (t["preuve"], t["audio"]) == (premier["preuve"], premier["audio"])}
    if len(exaequo) > 1:
        if premier["preuve"] != "ISRC":
            return []
        empreintes = set()
        try:
            for chemin in sorted(exaequo):
                if chemin.is_symlink() or not chemin.is_file() or not chemin.stat().st_size:
                    return []
                with chemin.open("rb") as flux:
                    empreintes.add(hashlib.file_digest(flux, "sha256").digest())
                if len(empreintes) > 1:
                    return []
        except OSError:
            return []
    return [premier]
