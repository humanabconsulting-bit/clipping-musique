"""Moteur des sources (23/12) : d'où vient un clip ou un son, dans l'ordre fixé par le propriétaire, et ce qu'on
en fait une fois récupéré.

ORDRE DES SOURCES (on s'arrête à la première qui donne le fichier) :
  1. banque     : déjà dans nos banques (registre data/medias.json) → rien à télécharger ;
  2. campagne   : ressources fournies par la campagne 2424media (liens du brief) ;
  3. partage    : lien direct, Drive, WeTransfer, SwissTransfer, Frame.io, Dropbox (connecteurs existants) ;
  4. recherche  : clip OFFICIEL trouvé à partir de l'artiste et du morceau (MusicBrainz, gratuit, ouvert ;
                  lien YouTube vérifié par l'oEmbed public de YouTube : titre + chaîne) ;
  5. autorisée  : récupération du FICHIER par une voie autorisée : l'artiste / le label le partage (Drive,
                  WeTransfer…) ou le télécharge depuis son YouTube Studio. Jamais de téléchargement automatisé
                  depuis YouTube / Instagram (leurs conditions l'interdisent sans accord écrit de LA PLATEFORME,
                  même avec l'accord de l'artiste ; Loader.to : aucune API ni conditions publiées) ;
  6. manuel     : dernier recours, le propriétaire dépose le fichier dans « a-importer » sur le Mac.
Une source manquante ne bloque jamais les autres campagnes.

TRAITEMENT D'UN FICHIER RÉCUPÉRÉ (traiter, appelé par acquisition.acquerir via `apres`) :
  intégrité + résolution native (medias.controler, déjà fait) → contrôle de la piste audio → identification du
  morceau (comparaison avec le master s'il existe) → si aucun master : extraction de la piste audio du clip avec
  ffmpeg (copie sans réencodage) → inscrite au registre et rangée dans « sons ».
"""
from __future__ import annotations

import json
import re
import subprocess
import unicodedata
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from . import medias

ORDRE = ("banque", "campagne", "partage", "recherche", "autorisee", "manuel")
TYPES_SON = ("master_audio", "audio")
TYPES_CLIP = ("clip_officiel", "teaser", "exclusif", "tiktok")
# MusicBrainz demande un nom d'application + un moyen de contact : l'adresse PUBLIQUE du dépôt de code (aucune
# donnée privée). Son serveur répond souvent « 503 occupé » (testé le 23/12 depuis le Mac : 3 refus puis réponse) :
# on attend et on réessaie, sans jamais dépasser 1 requête par seconde.
AGENT_HTTP = "ClippingMusique/1.0 ( https://github.com/humanabconsulting-bit/clipping-musique )"


def _get(http, url, params, essais=6, pause=None):
    import time
    pause = pause if pause is not None else 2.0
    for i in range(essais):
        r = http.get(url, params=params, headers={"User-Agent": AGENT_HTTP, "Accept": "application/json"}, timeout=30)
        if r.status_code != 503:
            return r
        time.sleep(max(pause * (i + 1), float(getattr(r, "headers", {}).get("Retry-After", 1) or 1)))
    return r


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


# ------------------------------------------------------------------------------------------ 1. banques
def en_banque(reg: dict, artiste: str, titre: str, types: tuple[str, ...]) -> list[dict]:
    """Fiches utilisables déjà au registre pour cet artiste et ce morceau (rangées dans une Release)."""
    a, t = norm(artiste), norm(titre)
    out = []
    for m in reg.get("medias", {}).values():
        if m.get("type") not in types or m.get("statut") not in ("QUALITE_VERIFIEE", "ANALYSE_TERMINEE",
                                                                 "PRET_POUR_MONTAGE"):
            continue
        if not any(str(e).startswith("release:") for e in m.get("emplacements", [])):
            continue
        if norm(m.get("artiste", "")) != a and a not in norm(m.get("artiste", "")):
            continue
        if t and t not in norm(m.get("titre", "")) and t not in norm(m.get("nom_fichier", "")):
            continue
        out.append(m)
    return sorted(out, key=lambda m: -((m.get("qualite") or {}).get("video") or {}).get("hauteur", 0))


# ------------------------------------------------------------------------------------------ 3. partages
def dropbox_direct(url: str) -> str:
    """Lien de partage Dropbox → téléchargement direct du fichier (dl=1), comme le bouton « Télécharger »."""
    u = urlparse(url)
    if not (u.netloc == "dropbox.com" or u.netloc.endswith(".dropbox.com")):
        return url
    q = parse_qs(u.query)
    q["dl"] = ["1"]
    return urlunparse(u._replace(query=urlencode(q, doseq=True)))


# ------------------------------------------------------------------------------------------ 4. recherche
def chercher_officiel(artiste: str, titre: str, http=None, pause: float = 2.0) -> list[dict]:
    """Clips officiels connus de MusicBrainz (base ouverte et gratuite) pour artiste + titre.
    Retourne [{url, plateforme, source}] ; aucun téléchargement. `http` injectable pour les tests."""
    if http is None:
        import requests
        http = requests
    q = f'recording:"{titre}" AND artist:"{artiste}"'
    r = _get(http, "https://musicbrainz.org/ws/2/recording", {"query": q, "fmt": "json", "limit": 5}, pause=pause)
    if r.status_code == 503:
        raise RuntimeError("SERVICE_OCCUPE : MusicBrainz ne répond pas pour l'instant (réessai au prochain passage)")
    r.raise_for_status()
    urls = []
    for rec in r.json().get("recordings", [])[:5]:
        if rec.get("score", 0) < 90:
            continue
        d = _get(http, f"https://musicbrainz.org/ws/2/recording/{rec['id']}", {"inc": "url-rels", "fmt": "json"},
                 pause=pause)
        if d.status_code != 200:
            continue
        for rel in d.json().get("relations", []):
            lien = (rel.get("url") or {}).get("resource", "")
            if lien and lien not in [u["url"] for u in urls] and re.search(r"youtube|youtu\.be|vimeo|dailymotion", lien):
                urls.append({"url": lien, "plateforme": urlparse(lien).netloc, "source": "musicbrainz",
                             "relation": rel.get("type", "")})
    return urls


def chercher_youtube(artiste: str, titre: str, cle: str = "", http=None) -> list[dict]:
    """Recherche OFFICIELLE YouTube (YouTube Data API v3, gratuite : 10 000 unités/jour, une recherche = 100).
    La clé est un secret (variable YOUTUBE_API_KEY), jamais écrite dans le code ni les journaux.
    Ne garde que les vidéos publiées par la chaîne de l'artiste, un label ou VEVO. Aucun téléchargement."""
    import os

    cle = cle or os.environ.get("YOUTUBE_API_KEY", "")
    if not cle:
        raise RuntimeError("CLE_MANQUANTE : recherche YouTube indisponible sans clé gratuite (YOUTUBE_API_KEY)")
    if http is None:
        import requests
        http = requests
    r = http.get("https://www.googleapis.com/youtube/v3/search",
                 params={"part": "snippet", "type": "video", "maxResults": 5, "q": f"{artiste} {titre}",
                         "key": cle}, timeout=30)
    if r.status_code == 403:
        raise RuntimeError("ACCES_REFUSE : quota YouTube du jour épuisé ou clé refusée")
    r.raise_for_status()
    out = []
    for it in r.json().get("items", []):
        sn = it.get("snippet", {})
        info = {"titre": sn.get("title", ""), "chaine": sn.get("channelTitle", "")}
        if officiel_probable(info, artiste, titre):
            out.append({"url": f"https://www.youtube.com/watch?v={it['id']['videoId']}", "plateforme": "youtube",
                        "source": "youtube_api", "contenu": type_video(info["titre"]), **info})
    return out


def chercher(artiste: str, titre: str) -> list[dict]:
    """Recherche du clip officiel : YouTube Data API si la clé gratuite existe, sinon MusicBrainz."""
    try:
        return chercher_youtube(artiste, titre)
    except RuntimeError as e:
        if not str(e).startswith("CLE_MANQUANTE"):
            raise
    return chercher_officiel(artiste, titre)


def verifier_youtube(url: str, http=None) -> dict | None:
    """oEmbed public de YouTube : titre et chaîne d'une vidéo (lecture d'informations publiques, sans téléchargement)."""
    import requests
    http = http or requests
    r = http.get("https://www.youtube.com/oembed", params={"url": url, "format": "json"}, timeout=20,
                 headers={"User-Agent": AGENT_HTTP})
    if r.status_code != 200:
        return None
    j = r.json()
    return {"titre": j.get("title", ""), "chaine": j.get("author_name", ""), "url_chaine": j.get("author_url", "")}


def type_video(titre: str) -> str:
    """Indication issue du titre uniquement, jamais une preuve de contenu."""
    t = norm(titre)
    if re.search(r"\b(lyrics?|paroles|lyric video)\b", t):
        return "paroles"
    if re.search(r"\b(audio|visualizer|visualiser)\b", t):
        return "audio_ou_visuel"
    return "a_verifier"


def officiel_probable(info: dict, artiste: str, titre: str) -> bool:
    """Candidat à vérifier. Les labels doivent aussi citer l'artiste dans le titre."""
    ch, ti = norm(info.get("chaine", "")), norm(info.get("titre", ""))
    a = norm(re.split(r"\s+(?:ft[.]?|feat[.]?|&|x)\s+", artiste or "", flags=re.I)[0])
    t = norm(titre)
    if not a or not t or not ch or f" {t} " not in f" {ti} ":
        return False
    if re.search(r"\b(reaction|cover|remix|sped up|slowed)\b", ti) and not re.search(
            r"\b(reaction|cover|remix|sped up|slowed)\b", t):
        return False
    ident = a.replace(" ", "")
    if ch.replace(" ", "") in {ident + suffix for suffix in
                               ("", "officiel", "official", "vevo", "topic", "music", "records")}:
        return True
    label = ch.split()[-1] in {"records", "music", "vevo"}
    return label and (f" {a} " in f" {ti} " or ti.split()[0] == ident)


def demande_fichier(artiste: str, titre: str, lien_public: str = "") -> str:
    """Message prêt à envoyer à l'artiste / au label (voie autorisée n° 5). Aucun envoi automatique."""
    vu = f" (vu ici : {lien_public})" if lien_public else ""
    return (f"Bonjour, pour la campagne de clipping « {titre} », pourriez-vous nous partager le fichier ORIGINAL "
            f"du clip{vu} en MP4 1080p ou plus, et le master audio si possible (lien Drive / WeTransfer / Dropbox, "
            f"ou téléchargement depuis YouTube Studio) ? Merci ! — Clipping Musique")


def plan(reg: dict, artiste: str, titre: str, liens_campagne: list[str], *, chercher=None) -> dict:
    """Décide d'où viendra le clip, dans l'ordre fixé. Ne télécharge rien.
    Retourne {etape, action, detail} : action = utiliser | recuperer | demander | importer."""
    from . import ressources
    clips = en_banque(reg, artiste, titre, TYPES_CLIP)
    if clips:
        return {"etape": "banque", "action": "utiliser", "detail": clips[0]["id"]}
    for lien in liens_campagne:
        nom, _ = ressources.connecteur(lien)
        if nom:
            return {"etape": "campagne", "action": "recuperer", "detail": "lien de la campagne"}
    trouves = []
    try:
        trouves = (chercher or globals()["chercher"])(artiste, titre)
    except Exception as e:  # noqa: BLE001 — recherche indisponible : on passe à la voie suivante
        trouves = [{"erreur": type(e).__name__}]
    public = next((t["url"] for t in trouves if t.get("url")), "")
    return {"etape": "autorisee", "action": "demander", "detail": demande_fichier(artiste, titre, public),
            "clip_public": public}


# ------------------------------------------------------------------------------------------ traitement
def controle_audio(f: Path) -> dict:
    """Piste audio présente, assez forte, sans long silence (outils existants de montage.py)."""
    from . import montage
    info = montage.infos_video(f) if f.suffix.lower() in medias.EXT_VIDEO else {"son": True}
    if not info.get("son"):
        return {"ok": False, "probleme": "pas de piste audio"}
    vol, silence = montage.volume_max(f), montage.plus_long_silence(f)
    ok = vol > -35 and silence < 8
    return {"ok": ok, "volume_max_db": round(vol, 1), "silence_max_s": round(silence, 1),
            **({} if ok else {"probleme": f"son trop faible ou coupé ({silence:.0f} s de silence)"})}


def extraire_son(clip: Path, dossier: Path, nom: str) -> Path:
    """Piste audio du clip SANS réencodage (copie exacte) ; si le codec ne va pas dans .m4a, AAC 320 kb/s."""
    cible = dossier / f"{nom}.m4a"
    r = subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(clip), "-vn", "-map", "0:a:0",
                        "-c:a", "copy", str(cible)], capture_output=True)
    if r.returncode != 0 or not cible.exists() or cible.stat().st_size == 0:
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(clip), "-vn", "-map", "0:a:0",
                        "-c:a", "aac", "-b:a", "320k", str(cible)], check=True, capture_output=True)
    return cible


def identifier(clip: Path, master: Path) -> dict:
    """Le clip contient-il bien le morceau ? Comparaison des notes jouées (chroma), insensible au volume et à la
    compression : on cherche 20 s du milieu du clip dans le master."""
    import tempfile

    from . import passages
    with tempfile.TemporaryDirectory() as d:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                    "csv=p=0", str(clip)], capture_output=True, text=True).stdout.strip() or 0)
        extrait = Path(d) / "extrait.wav"
        debut = max(0.0, dur / 2 - 10)
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", f"{debut:.2f}", "-t", "20", "-i", str(clip),
                        "-vn", "-ac", "1", str(extrait)], check=True)
        try:
            t = passages.trouver_reference(master, extrait)
        except ImportError:   # librosa pas installé (ex. sur le Mac) : on le dit, la suite continue
            return {"identifie": None, "methode": "chroma", "raison": "outil d'analyse audio (librosa) absent"}
    return {"identifie": bool(t), **(t or {}), "methode": "chroma"}


def traiter(f: Path, fiche: dict, reg: dict, *, master=None, ranger=None, lire_master=None) -> dict:
    """Appelé pour chaque fichier NOUVEAU et vérifié. Ne lève pas (les erreurs sont notées dans le résultat).
    `master` : fiche du master audio connu ; `lire_master(fiche) -> Path` le télécharge (injectable)."""
    from . import acquisition
    res: dict = {"resolution_native": fiche.get("resolution"), "genre": fiche.get("genre")}
    res["audio"] = controle_audio(f)
    if fiche.get("type") in TYPES_SON or f.suffix.lower() in medias.EXT_AUDIO:
        res["role"] = "son"
        return res
    if not res["audio"]["ok"]:
        res["role"] = "clip sans son exploitable"
        return res
    sons = en_banque(reg, fiche["artiste"], fiche.get("titre", ""), TYPES_SON)
    master = master or next(iter(sorted(sons, key=lambda m: m.get("type") != "master_audio")), None)  # master d'abord
    if master and lire_master:
        try:
            from . import empreintes
            reference = lire_master(master)
            empreinte = empreintes.comparer(empreintes.lire(f), empreintes.lire(reference))
            try:
                diagnostic = identifier(f, reference)
            except (ImportError, OSError, ValueError, subprocess.SubprocessError) as exc:
                diagnostic = {"identifie": None, "erreur": type(exc).__name__}
            diagnostic["empreinte"] = empreinte
            avis = {"CORRESPONDANCE_PROBABLE": True, "NON_RECONNU": False}.get(empreinte["etat"])
            if avis is not None and diagnostic.get("identifie") != avis:
                diagnostic["avis_chroma"] = diagnostic.get("identifie")
                diagnostic.update(identifie=None, a_verifier=True)
            res["identification"] = diagnostic
            res["identification"]["master"] = master["id"]
        except Exception as e:  # noqa: BLE001
            res["identification"] = {"identifie": None, "erreur": type(e).__name__}
        return res
    if master:
        res["identification"] = {"identifie": None, "master": master["id"], "note": "master non téléchargé"}
        return res
    # aucun master : la piste audio du clip devient le son du morceau (le clip contient le bon morceau)
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        nom = f"{norm(fiche['artiste']).replace(' ', '-')}_{norm(fiche.get('titre') or f.stem).replace(' ', '-')}"
        son = extraire_son(f, Path(d), nom)
        fs, nouveau = medias.enregistrer(reg, son, artiste=fiche["artiste"], titre=fiche.get("titre", ""),
                                         type_media="audio", origine=f"extrait:{fiche['id']}",
                                         autorisation=fiche.get("autorisation", ""),
                                         campagne=(fiche.get("campagnes") or [""])[0])
        res["son_extrait"] = {"fiche": fs["id"], "nouveau": nouveau}
        if nouveau and ranger and fs.get("statut") == "QUALITE_VERIFIEE":
            try:
                medias._ajouter_unique(fs.setdefault("emplacements", []), ranger(son, "sons", fiche["artiste"]))
            except Exception as e:  # noqa: BLE001
                fs["a_deposer"] = {"release": "sons", "nom": son.name}
                res["son_extrait"]["envoi"] = acquisition.raison_sure(str(e))
    return res


def lire_master_release(fiche: dict) -> Path:
    """Télécharge le master depuis sa Release privée dans un dossier de travail (gardé pour la session)."""
    import tempfile

    from . import acquisition
    ref = next(e for e in fiche.get("emplacements", []) if str(e).startswith("release:"))
    return acquisition.depuis_release(ref, Path(tempfile.mkdtemp(prefix="master-")))[0]


def apres(ranger=None):
    """Fonction à passer à acquisition.acquerir(apres=…) : traitement automatique de chaque nouveau fichier."""
    return lambda f, fiche, reg: traiter(f, fiche, reg, ranger=ranger, lire_master=lire_master_release)


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(description="Moteur des sources : plan pour un artiste + un morceau")
    p.add_argument("artiste")
    p.add_argument("titre")
    p.add_argument("--chercher", action="store_true", help="interroger MusicBrainz + oEmbed YouTube")
    a = p.parse_args(argv)
    if a.chercher:
        for t in chercher_officiel(a.artiste, a.titre):
            info = verifier_youtube(t["url"]) if "youtu" in t["url"] else None
            print(json.dumps({**t, "verifie": info, "officiel": bool(info and officiel_probable(info, a.artiste, a.titre))},
                             ensure_ascii=False))
    print(json.dumps(plan(medias.charger(), a.artiste, a.titre, [], chercher=lambda *_: []), ensure_ascii=False)[:600])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
