"""Présélection privée de clips fournis localement. Aucune connexion au site ou à Buffer."""
from __future__ import annotations

import hashlib
import html
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from . import centre

ETAT = "salle_clips_2424_v1"
ID = re.compile(r"[A-Za-z0-9]{12,40}")
MAX = 512 * 1024**2


def racine(cfg):
    return Path(cfg["dossier_import"]).expanduser().parent / "bibliotheque-2424"


def executer(args, dossier, entree=None, delai=60):
    return subprocess.run(args, cwd=dossier, input=entree, capture_output=True,
                          timeout=delai, check=True).stdout


def sonde(f):
    r = json.loads(executer(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
        "-format_whitelist", "mov,matroska,webm", "-show_entries",
        "format=duration:stream=codec_type,width,height,duration", "-of", "json", str(f)], f.parent))
    d = float(r["format"]["duration"])
    video = next((s for s in r["streams"] if s["codec_type"] == "video"), None)
    audio = next((s for s in r["streams"] if s["codec_type"] == "audio"), None)
    if not audio or not video or not 1 <= d <= 180:
        raise ValueError("pistes ou durée")
    w, h = video["width"], video["height"]
    if min(w, h) < 720 or w*h > 4096*2304 or abs(w/h - 9/16) > .035:
        raise ValueError("format vertical")
    if abs(float(audio.get("duration", d)) - d) > .5:
        raise ValueError("durée audio")
    return d


def ocr(f, d):
    """Sondage central. Une absence de détection ne prouve jamais l'absence de texte."""
    if not shutil.which("tesseract"):
        return "indisponible"
    try:
        for fraction in (.12, .32, .5, .68, .88):
            image = executer(["ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "file",
                "-ss", str(d*fraction), "-i", str(f), "-frames:v", "1", "-vf",
                "crop=iw:ih/2:0:ih/4,scale=720:-2,format=gray", "-f", "image2pipe", "-vcodec", "png", "-"],
                f.parent, delai=12)
            brut = executer(["tesseract", "stdin", "stdout", "--psm", "11", "tsv"], f.parent, image, 12)
            for ligne in brut.decode().splitlines()[1:]:
                cols = ligne.split("\t")
                if len(cols) == 12 and float(cols[10]) >= 65 and re.search(r"[^\W\d_]{3}", cols[11]):
                    return "texte probable"
        return "aucun texte repéré"
    except (ValueError, OSError, subprocess.SubprocessError):
        return "indisponible"


def paroles(doc, d):
    if not all(doc.get(c) is True for c in ("adaptation_autorisee", "sans_texte", "paroles_verifiees")):
        return []
    mots = doc.get("mots")
    if not isinstance(mots, list) or not 1 <= len(mots) <= 1000:
        return []
    fin = 0
    for m in mots:
        if not isinstance(m, dict) or not isinstance(m.get("mot"), str) or not re.fullmatch(
                r"[\w'’À-ÿ.,!?…-]{1,48}", m["mot"]):
            return []
        a, b = m.get("debut"), m.get("fin")
        if not all(type(t) in (float, int) and math.isfinite(t) for t in (a, b)) or not fin <= a < b <= d:
            return []
        fin = b
    return mots


def rendu(f, tmp, d, mots):
    filtre = "scale=1080:1920:flags=lanczos,setsar=1"
    if mots:
        from musique import texte
        ancien = texte.INTENSITE
        try:
            texte.INTENSITE = "calligraphie"
            texte.fichier_ass(tmp/"texte.ass", d, mots=mots, style_paroles="neon", y_paroles=960)
        finally:
            texte.INTENSITE = ancien
        (tmp/"polices").mkdir()
        shutil.copyfile(texte.FICHIER_CALLI, tmp/"polices"/"calli.ttf")
        filtre += ",eq=brightness=-0.08,ass=texte.ass:fontsdir=polices"
    else:
        filtre = "scale=720:1280,setsar=1"
    sortie = tmp/"apercu.mp4"
    executer(["ffmpeg", "-v", "error", "-xerror", "-nostdin", "-protocol_whitelist", "file",
        "-format_whitelist", "mov,matroska,webm", "-i", str(f), "-map", "0:v:0", "-map", "0:a:0",
        "-map_metadata", "-1", "-map_chapters", "-1", "-t", str(d), "-vf", filtre,
        "-c:v", "libx264", "-threads", "3", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(sortie)], tmp, delai=600)
    if abs(sonde(sortie)-d) > .5:
        raise ValueError("rendu incomplet")
    return sortie


def empreinte(f):
    h = hashlib.sha256()
    with f.open("rb") as flux:
        for bloc in iter(lambda: flux.read(1024**2), b""):
            h.update(bloc)
    return h.hexdigest()


def traiter(f, cid, cible, anciens, limite, vus):
    if not 0 < f.stat().st_size <= MAX:
        raise ValueError("taille")
    annexe = f.with_suffix(".json")
    if annexe.is_symlink() or (annexe.exists() and annexe.stat().st_size > 256000):
        raise ValueError("annexe")
    contenu = annexe.read_bytes() if annexe.exists() else b"{}"
    doc = json.loads(contenu)
    if not isinstance(doc, dict):
        raise ValueError("annexe")
    sha = empreinte(f)
    if sha in vus:
        return None, -1
    # Une installation ultérieure de l'OCR relance automatiquement les aperçus provisoires.
    signature = b"v2-ocr" if shutil.which("tesseract") else b"v2-simple"
    cle = hashlib.sha256(signature+cid.encode()+sha.encode()+contenu).hexdigest()
    dest = cible/(cle+".mp4")
    if dest.is_symlink():
        raise ValueError("sortie")
    precedent = None
    if cle in anciens and dest.is_file() and dest.stat().st_size == anciens[cle].get("octets"):
        precedent = anciens[cle]
        if (not limite or signature != b"v2-ocr" or precedent.get("ocr") != "indisponible"
                or not precedent.get("hd") or not paroles(doc, precedent["duree"] + .05)
                or precedent.get("relances_ocr", 0) >= 3):
            return precedent, 0
    if not limite:
        vus.add(sha)
        return None, 0
    with tempfile.TemporaryDirectory(dir=cible) as nom:
        tmp = Path(nom)
        copie = tmp/("source"+f.suffix.lower())
        shutil.copyfile(f, copie)
        if empreinte(copie) != sha:
            raise ValueError("copie instable")
        d = sonde(copie)
        detection = ocr(copie, d)
        # Le projet ne transforme pas une source 720p en faux master Full HD.
        dimensions = json.loads(executer(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
            "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", str(copie)], tmp))
        flux = dimensions["streams"][0]
        hd = flux["width"] >= 1080 and flux["height"] >= 1920
        mots = paroles(doc, d) if hd and detection == "aucun texte repéré" else []
        if precedent and not mots:
            # L'aperçu original reste valable. Ne pas le réencoder, ni consommer un rendu.
            return dict(precedent, ocr=detection, relances_ocr=precedent.get("relances_ocr", 0)+1), 0
        resultat = rendu(copie, tmp, d, mots)
        os.replace(resultat, dest)
    return {"hd": hd, "id": cle, "octets": dest.stat().st_size, "campagne": cid, "sha": sha, "duree": round(d, 1),
            "ocr": detection, "style": "calligraphie rose" if mots else "original à examiner"}, 1


def _plans(dossier, profondeur=2):
    """Deux niveaux facultatifs (album puis piste), sans suivre les liens."""
    try:
        enfants = sorted(dossier.iterdir())
    except OSError:
        return
    for f in enfants:
        try:
            if f.name.startswith(".") or f.is_symlink():
                continue
            if profondeur and f.is_dir():
                yield from _plans(f, profondeur - 1)
            elif (f.suffix.lower() in (".mp4", ".mov", ".m4v") and f.is_file()
                  and 0 < f.stat().st_size <= MAX):
                yield f
        except OSError:
            continue  # Un fichier déplacé pendant le scan ne bloque pas les suivants.


def candidats(rep, secours=None):
    """Seules les variantes de même chemin relatif dans les deux onglets se remplacent."""
    choix = {}
    sans, avec = rep/"Sans sous-titres", rep/"Avec sous-titres"
    for dossier in (sans, avec):
        if dossier.is_symlink() or not dossier.is_dir():
            continue
        for f in _plans(dossier):
            prioritaire = choix.setdefault(f.relative_to(dossier).as_posix().casefold(), f)
            if secours is not None and dossier == avec and sans in prioritaire.parents:
                secours.setdefault(prioritaire, f)
    return sorted([*choix.values(), *rep.iterdir()],
                  key=lambda p: (not p.with_suffix(".json").exists(),
                                 avec in p.parents, p.relative_to(rep).as_posix()))


def synchroniser(ctx):
    if not ctx.reel or ctx.base.en_pause:
        return
    rac = racine(ctx.cfg)
    if not rac.is_absolute() or rac.is_symlink() or rac.parent.is_symlink() or not rac.parent.is_dir():
        return
    camps = centre.lire(ctx.donnees, "campagnes.json", {})["campagnes"]
    pauses = centre.pauses(centre.lire(ctx.donnees, "commandes.json", {}).get("commandes", []))
    if pauses["generale"] or (centre.reglages(ctx.donnees).get("agence") or {}).get("pause") is True:
        return
    if not rac.exists() and not any(c.get("bibliotheque_proposee") is True for c in camps.values()):
        return
    rac.mkdir(exist_ok=True, mode=0o700)
    cible = rac/".apercus"
    if cible.is_symlink():
        return
    cible.mkdir(exist_ok=True, mode=0o700)
    vieux = json.loads(ctx.base.lire_etat(ETAT, "{}"))
    anciens = {x["id"]: x for x in vieux.get("clips", [])}
    # Séparer les rendus achevés de la vue visible, publiée seulement en fin de lot.
    reprise = ETAT + "_reprise"
    termines = json.loads(ctx.base.lire_etat(reprise, "{}"))
    anciens.update(termines)
    clips = []
    erreurs = attente = 0
    limite = min(max(int(ctx.cfg.get("max_par_synchro", 5)), 0), 5)
    jour = datetime.now(centre.PARIS).date().isoformat()
    for cid, c in camps.items():
        if ctx.base.en_pause:
            return
        if not ID.fullmatch(cid) or cid in pauses["campagnes"] or c.get("statut") not in (
                "REJOINTE", "CONTENUS_DISPONIBLES", "MONTAGE_EN_COURS", "EN_ATTENTE_VALIDATION",
                "APPROUVEE", "PROGRAMMEE", "PUBLIEE", "SOUMISE", "SUIVIE"):
            continue
        if c.get("statut_site") == "terminee" or (c.get("date_fin") or "")[:10] < jour:
            continue
        rep = rac/cid
        budget = c.get("budget_restant")
        if type(budget) not in (int, float) or not math.isfinite(budget) or budget < 100:
            continue
        if c.get("bibliotheque_proposee") is True and not rep.exists() and not rep.is_symlink():
            rep.mkdir(mode=0o700, exist_ok=True)
        if rep.is_symlink() or not rep.is_dir():
            continue
        # Le même fichier peut servir de référence à deux briefs distincts.
        vus = set()
        secours = {}
        for f in candidats(rep, secours):
            if ctx.base.en_pause:
                return
            if f.name.startswith(".") or f.is_symlink() or not f.is_file() or f.suffix.lower() not in (".mp4", ".mov", ".m4v"):
                continue
            try:
                try:
                    clip, cout = traiter(f, cid, cible, anciens, limite, vus)
                except (OSError, ValueError, TypeError, KeyError, OverflowError, subprocess.SubprocessError):
                    if f not in secours:
                        raise
                    erreurs += 1
                    # La variante de secours garde son propre contrôle et sa propre annexe.
                    clip, cout = traiter(secours[f], cid, cible, anciens, limite, vus)
                if cout < 0:
                    continue
                if cout and clip:
                    termines[clip["id"]] = clip
                    ctx.base.ecrire_etat(reprise, json.dumps(termines))
                limite -= cout
                if not clip:
                    attente += 1
                elif clip["sha"] not in vus:
                    clips.append(clip)
                    vus.add(clip["sha"])
            except (OSError, ValueError, TypeError, KeyError, OverflowError, subprocess.SubprocessError):
                erreurs += 1
    ctx.base.ecrire_etat(ETAT, json.dumps({"clips": clips, "attente": attente, "erreurs": erreurs}))
    if termines:
        ctx.base.ecrire_etat(reprise, "{}")


def section(base, cfg):
    doc = json.loads(base.lire_etat(ETAT, "{}"))
    if not doc or not cfg.get("dossier_import") or not racine(cfg).is_dir():
        return ""
    campagnes = centre.lire(Path(cfg["depot_donnees"]).expanduser(), "campagnes.json", {}).get("campagnes", {})
    lignes = ["<h2>Bibliothèque 2424 · projection locale</h2>",
              f"<p>{doc['attente']} en attente · {doc['erreurs']} à vérifier · aucune publication depuis cette salle</p>"]
    if not shutil.which("tesseract"):
        lignes.append("<p>OCR indisponible sur ce Mac. Seuls les aperçus sans ajout de texte sont actifs.</p>")
    from collections import Counter
    occurrences = Counter(x["sha"] for x in doc["clips"])
    for clip in doc["clips"]:
        titre = campagnes.get(clip["campagne"], {}).get("titre") or "Campagne"
        brief = campagnes.get(clip["campagne"], {}).get("brief") or ""
        consignes = [ligne.strip() for ligne in brief.splitlines() if re.search(
            r"interdit|obligatoire|toujours utiliser|audible|sans les discussions|voix des interviews", ligne, re.I)]
        qualite = "1080p ou plus" if clip.get("hd") else "source sous 1080p"
        lignes.append(f'<p><b>{html.escape(titre)}</b> · {qualite} · {clip["duree"]} s · {html.escape(clip["ocr"])} · '
                      f'<a target="_blank" rel="noopener" href="/projection/{clip["id"]}">{html.escape(clip["style"])}</a></p>')
        if occurrences[clip["sha"]] > 1:
            lignes.append("<p>Source commune à plusieurs campagnes · vérifier le brief et éviter toute double publication.</p>")
        if consignes:
            lignes.append("<ul>" + "".join("<li>"+html.escape(t[:350])+"</li>" for t in consignes[:8]) + "</ul>")
        lignes.append("<p>À contrôler avant validation · morceau, voix, brief et autorisation de réutilisation.</p>")
    return "".join(lignes)


def servir(req, base, cfg):
    """Lecture avec requêtes partielles pour Safari. Seuls les rendus indexés sont visibles."""
    port = req.server.server_port
    if (req.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}") or
            req.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none")):
        return req.send_error(403)
    cle = req.path.removeprefix("/projection/")
    rac = racine(cfg)
    f = rac/".apercus"/(cle+".mp4")
    if (not re.fullmatch("[a-f0-9]{64}", cle) or rac.is_symlink() or f.parent.is_symlink()
            or f.is_symlink() or not f.is_file() or not any(
                x["id"] == cle for x in json.loads(base.lire_etat(ETAT, "{}")).get("clips", []))):
        return req.send_error(404)
    with f.open("rb") as flux:
        taille = os.fstat(flux.fileno()).st_size
        plage = req.headers.get("Range")
        debut, fin = 0, taille-1
        if plage:
            m = re.fullmatch(r"bytes=([0-9]{1,15})-([0-9]{0,15})", plage)
            if not m:
                return req.send_error(416)
            debut, fin = int(m[1]), min(fin, int(m[2] or fin))
            if debut > fin:
                return req.send_error(416)
        req.send_response(206 if plage else 200)
        req.send_header("Content-Type", "video/mp4")
        req.send_header("Cache-Control", "private, no-store")
        req.send_header("Cross-Origin-Resource-Policy", "same-origin")
        req.send_header("Accept-Ranges", "bytes")
        if plage:
            req.send_header("Content-Range", f"bytes {debut}-{fin}/{taille}")
        req.send_header("Content-Length", str(fin-debut+1))
        req.end_headers()
        flux.seek(debut)
        try:
            while flux.tell() <= fin:
                bloc = flux.read(min(262144, fin+1-flux.tell()))
                if not bloc:
                    break
                req.wfile.write(bloc)
        except (BrokenPipeError, ConnectionResetError):
            pass
