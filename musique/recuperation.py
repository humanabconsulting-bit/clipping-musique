"""Moteur centralisé de récupération audio / vidéo (23/12).

Entrée : un lien (TikTok, YouTube, Spotify, SoundCloud, téléchargement direct, stockage partagé) OU simplement
« artiste + titre ». Sortie : la meilleure source EXPLOITABLE et AUTORISÉE, ou le blocage restant (une ligne).

Ordre (chaque méthode est un connecteur indépendant ; une méthode qui échoue n'arrête jamais les suivantes) :
  1 banque       fichiers déjà rangés dans nos Releases privées (sons, banque-<artiste>, entrees)
  2 campagne     ressources de la campagne 2424media (Drive, WeTransfer, SwissTransfer, Dropbox, Frame.io…)
  3 videos       vidéos déjà récupérées (banques, clips montés exclus) → son extrait par FFmpeg
  4 local        fichiers déjà présents sur le Mac (Téléchargements, Documents…) : clip officiel, son, émission
  5 identite     identité exacte du morceau (MusicBrainz : durée officielle, ISRC) pour contrôler les versions
  6 public       clip officiel / vidéo TikTok repérés (MÉTADONNÉES seulement : YouTube Data API, oEmbed)
  7 autorise     fichiers mis à disposition par l'ayant droit (SoundCloud « téléchargement » activé par l'artiste,
                 lien promo du label) — seulement si le lien est fourni ou trouvé dans la campagne
  8 demande      message prêt pour l'artiste / le label + le seul blocage restant

NON INTÉGRÉS (et pourquoi) — étude du 23/12 :
  - ssstik.io, loader.to et autres « convertisseurs » : ils téléchargent depuis TikTok / YouTube en dehors des
    outils officiels ; les conditions de TikTok et de YouTube l'interdisent (même avec l'accord de l'artiste, qui ne
    vaut pas accord de la plateforme), ils n'ont ni API ni conditions publiées, et ils sont protégés par des
    anti-robots qu'on ne contourne pas. → jamais automatisés.
  - Spotify : audio protégé par DRM, l'API ne donne que des métadonnées (ISRC, durée) → identification seulement.
  - Recherche de vidéos TikTok par son : pas d'API publique hors recherche universitaire → lien fourni seulement.
"""
from __future__ import annotations

import json
import re
import subprocess
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

EXT_AUDIO = {".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg", ".opus", ".aif", ".aiff"}
EXT_VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
MOTS_VERSION = {"remix": "remix", "sped up": "accélérée", "speed up": "accélérée", "speedup": "accélérée",
                "slowed": "ralentie", "nightcore": "accélérée", "instrumental": "instrumentale", "karaoke": "karaoké",
                "acapella": "a cappella", "a cappella": "a cappella", "live": "live", "8d": "8D", "reverb": "reverb",
                "cover": "reprise", "extended": "version longue", "bass boosted": "basses modifiées"}
DOSSIERS_MAC = ("~/Downloads", "~/Desktop", "~/Documents", "~/Movies", "~/Music", "~/ClippingMusique/a-importer")


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def sans_invites(titre: str) -> str:
    return norm(re.split(r"[(\[]| feat| ft\b", titre or "", flags=re.I)[0])


# ------------------------------------------------------------------------------------------ type de lien
def type_lien(url: str) -> str:
    h = (urlparse(url).netloc or "").lower()
    for nom, motifs in (("tiktok", ("tiktok.com",)), ("youtube", ("youtube.com", "youtu.be")),
                        ("spotify", ("spotify.com",)), ("soundcloud", ("soundcloud.com",)),
                        ("drive", ("drive.google.com", "docs.google.com")), ("wetransfer", ("wetransfer.com", "we.tl")),
                        ("swisstransfer", ("swisstransfer.com",)), ("dropbox", ("dropbox.com",)),
                        ("frameio", ("frame.io", "f.io")), ("instagram", ("instagram.com",))):
        if any(h == m or h.endswith("." + m) for m in motifs):
            return nom
    if re.search(r"\.(mp3|wav|m4a|flac|aac|mp4|mov|m4v|webm|zip)(\?|$)", url, re.I):
        return "direct"
    return "inconnu"


POLITIQUE = {   # ce que le moteur fait de chaque type de lien
    "drive": "recuperer", "wetransfer": "recuperer", "swisstransfer": "recuperer", "dropbox": "recuperer",
    "frameio": "recuperer", "direct": "recuperer",
    "soundcloud": "verifier_telechargement",       # seulement si l'artiste a activé « Télécharger »
    "youtube": "identifier", "tiktok": "identifier", "spotify": "identifier", "instagram": "identifier",
    "inconnu": "examiner"}


# ------------------------------------------------------------------------------------------ correspondance
def correspond(nom: str, artiste: str, titre: str) -> int:
    """Score 0–100 : le nom de fichier parle-t-il de ce morceau de cet artiste ?"""
    n = norm(nom)
    t = sans_invites(titre)
    if not t or (t not in n and t.replace(" ", "") not in n.replace(" ", "")):
        return 0
    a = norm(re.split(r" ft | feat | x | & ", artiste or "", flags=re.I)[0])
    a_colle = a.replace(" ", "")
    score = 60 + (25 if (a and (a in n or a_colle in n.replace(" ", ""))) else 0)
    if re.search(r"clip officiel|official (music )?video|clip video|audio officiel|official audio", n):
        score += 15
    return min(score, 100)


def alertes_version(nom: str, titre: str = "") -> list[str]:
    """Remix, version accélérée… repérés dans le nom, sauf s'ils font partie du titre demandé."""
    n, t = norm(nom), norm(titre)
    return sorted({v for m, v in MOTS_VERSION.items() if re.search(rf"\b{m}\b", n) and m not in t})


# ------------------------------------------------------------------------------------------ analyse fichier
def sonder(f: Path) -> dict:
    """ffprobe : durée, résolution réelle, image par seconde, son."""
    r = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_entries",
                        "format=duration,size:format_tags=artist,title,isrc,tsrc,purl,comment,url:stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,bit_rate",
                        "-of", "json", str(f)], capture_output=True, text=True, timeout=120)
    if r.returncode:
        return {"lisible": False}
    j = json.loads(r.stdout or "{}")
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in j.get("streams", []) if s.get("codec_type") == "audio"), None)
    num, _, den = (v or {}).get("r_frame_rate", "0/1").partition("/")
    return {"tags": {k.lower(): v for k, v in j.get("format", {}).get("tags", {}).items()},
            "lisible": True, "duree": float(j.get("format", {}).get("duration") or 0),
            "taille": int(j.get("format", {}).get("size") or 0),
            "largeur": (v or {}).get("width"), "hauteur": (v or {}).get("height"),
            "ips": round(float(num) / float(den or 1), 2) if v and float(den or 1) else None,
            "son": bool(a), "son_codec": (a or {}).get("codec_name"), "son_kbps": int((a or {}).get("bit_rate") or 0) // 1000}


def tags_media(f: Path) -> dict:
    """Tags du fichier (titre, artiste, ISRC), lecture seule, fichiers locaux uniquement (idée du propriétaire, 24/12)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_entries", "format_tags",
                        "-of", "json", str(f)], capture_output=True, text=True, timeout=25)
    if r.returncode:
        return {}
    t = {k.lower(): str(v) for k, v in (json.loads(r.stdout or "{}").get("format", {}).get("tags") or {}).items()}
    return {"titre": t.get("title", ""), "artiste": t.get("artist", "") or t.get("album_artist", ""),
            "isrc": t.get("isrc") or t.get("tsrc") or ""}


def par_tags(tags: dict, artiste: str, titre: str, isrc: str = "") -> tuple[int, str]:
    """(score, preuve). ISRC identique → 100 ; ISRC différent → 0 (autre enregistrement) ; sinon titre + artiste des tags."""
    code = re.sub(r"[^A-Z0-9]", "", (tags.get("isrc") or "").upper())
    if isrc and code:
        return (100, "ISRC") if code == re.sub(r"[^A-Z0-9]", "", isrc.upper()) else (0, "")
    t = sans_invites(titre).replace(" ", "")
    a = norm(re.split(r" ft | feat | x | & ", artiste or "", flags=re.I)[0]).replace(" ", "")
    if t and a and t in norm(tags.get("titre", "")).replace(" ", "") and a in norm(tags.get("artiste", "")).replace(" ", ""):
        return 80, "tags"
    return 0, ""


def vraie_hd(f: Path, info: dict) -> dict:
    """Une vidéo « 1080p » agrandie depuis 480p est floue : on mesure la netteté (énergie des contours) à la taille
    native et après un aller-retour 50 %. Une vraie HD perd beaucoup de détails à l'aller-retour ; une vidéo
    agrandie presque rien."""
    if not info.get("hauteur"):
        return {"hd": False, "raison": "pas de vidéo"}
    if min(info["largeur"], info["hauteur"]) < 1080:
        return {"hd": False, "raison": f"{info['largeur']}×{info['hauteur']}"}
    t = max(1.0, (info.get("duree") or 10) / 3)
    filtre = ("split[a][b];[b]scale=iw/2:ih/2,scale=iw*2:ih*2[c];[a][c]psnr=stats_file=-")
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t:.1f}", "-i", str(f), "-frames:v", "3",
                        "-lavfi", filtre, "-f", "null", "-"], capture_output=True, text=True, timeout=120)
    vals = [float(m) for m in re.findall(r"psnr_avg:([\d.]+|inf)", r.stdout + r.stderr) if m != "inf"]
    if not vals:
        return {"hd": True, "raison": "netteté non mesurée"}
    p = sum(vals) / len(vals)
    return {"hd": p < 42, "psnr_aller_retour": round(p, 1),
            "raison": "vraie HD" if p < 42 else "probablement agrandie (peu de détails fins)"}


def controle_son(f: Path, info: dict, duree_officielle: float | None = None) -> dict:
    """Coupures, silences, niveau, et durée comparée à la version officielle (remix / version accélérée)."""
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "info", "-i", str(f), "-vn",
                        "-af", "volumedetect,silencedetect=n=-45dB:d=1.5", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=600)
    txt = r.stderr
    mx = re.search(r"max_volume: (-?[\d.]+)", txt)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", txt)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", txt)]
    duree = info.get("duree") or 0
    coupures = [round(s, 1) for s in starts if 3 < s < duree - 5]       # silences au milieu du morceau
    res = {"ok": bool(info.get("son")) and mx is not None and float(mx.group(1)) > -35,
           "volume_max_db": float(mx.group(1)) if mx else None, "silences_au_milieu": coupures[:10],
           "silence_debut_s": round(ends[0], 1) if starts and starts[0] <= 0.5 and ends else 0.0}
    if duree_officielle:
        ecart = duree - duree_officielle
        res["ecart_duree_s"] = round(ecart, 1)
        rapport = duree / duree_officielle
        if 0.82 < rapport < 0.95:
            res["alerte"] = "plus courte de 5 à 18 % : version accélérée possible"
        elif 1.05 < rapport < 1.2:
            res["alerte"] = "plus longue de 5 à 20 % : version ralentie possible"
    if coupures:
        res["alerte_coupure"] = f"{len(coupures)} silence(s) au milieu"
    return res


def extrait(info: dict, duree_officielle: float | None) -> bool:
    """Un extrait (TikTok, teaser) ne doit jamais être présenté comme le morceau complet."""
    d = info.get("duree") or 0
    return d < 75 or bool(duree_officielle and d < duree_officielle - 20)


# ------------------------------------------------------------------------------------------ connecteurs
def depuis_banques(assets: dict, cle: str, artiste: str, titre: str) -> list[dict]:
    """assets : {release: [noms]} des Releases privées. Les montages (clips-AAAA-MM) ne servent jamais de source."""
    out = []
    for tag, noms in assets.items():
        if tag.startswith("clips-") or tag == "recuperees":
            continue
        for nom in noms:
            if not nom.lower().startswith(cle + "_") and not correspond(nom, artiste, titre):
                continue
            s = correspond(nom.split("_", 1)[-1].replace("-", " "), "", titre) or correspond(nom, artiste, titre)
            if s:
                ext = Path(nom).suffix.lower()
                out.append({"methode": "banque" if tag == "sons" else "videos", "release": tag, "nom": nom,
                            "nature": "son" if ext in EXT_AUDIO else "video", "score": s + (10 if tag == "sons" else 0)})
    return sorted(out, key=lambda x: -x["score"])


def depuis_campagne(liens: list[str]) -> list[dict]:
    out = []
    for u in liens:
        t = type_lien(u)
        out.append({"methode": "campagne", "type": t, "action": POLITIQUE[t]})
    return [x for x in out if x["action"] in ("recuperer", "verifier_telechargement")]


def index_mac(dossiers, profondeur=4):
    """Un inventaire par cycle. Ne pas suivre les liens ni descendre dans les dossiers exclus."""
    import os
    vus = set()
    for dossier in dossiers:
        racine = Path(dossier).expanduser()
        if racine.is_symlink() or not racine.is_dir():
            continue
        for parent, dirs, noms in os.walk(racine):
            base = Path(parent)
            niveau = len(base.relative_to(racine).parts) + 1
            dirs[:] = [d for d in dirs if niveau < profondeur and not d.startswith(".")
                       and d not in ("venv", "node_modules", "Library")]
            for nom in noms:
                f = base / nom
                if nom.startswith(".") or f.suffix.lower() not in EXT_AUDIO | EXT_VIDEO:
                    continue
                if f in vus or f.is_symlink() or not f.is_file() or niveau > profondeur:
                    continue
                vus.add(f)
                yield f, racine.name == "a-importer"


def depuis_mac(dossiers, cle: str, artiste: str, titre: str, sonde=sonder, profondeur: int = 4,
               isrc="", lire_tags=None, max_tags=3000, *, inventaire=None, cache=None) -> list[dict]:
    """Recherche par nom et, dans la banque d'import seulement, par tags audio."""
    out, vus = [], set()
    if cache is None:
        cache = {}
    if inventaire is None:
        inventaire = index_mac(dossiers, profondeur)
    cible = sans_invites(titre)
    if not cible:
        return []
    def principal(n):
        return norm(re.split(r" (?:ft[.]?|feat[.]?|featuring|x|&) ", n, flags=re.I)[0]).replace(" ", "")
    artistes = {principal(artiste), principal(cle)} - {""}
    attendu = re.sub("[^A-Z0-9]", "", (isrc or "").upper())
    for i, (f, banque) in enumerate(inventaire):
        score = correspond(f.stem, artiste, titre)
        supplement = {}
        if lire_tags and i < max_tags and (attendu or not score):
            try:
                supplement = lire_tags(f) or {}
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
        if not score and not banque and not supplement:
            continue
        if f not in cache:
            try:
                cache[f] = sonde(f)
            except (OSError, ValueError, TypeError, subprocess.SubprocessError):
                cache[f] = {}
        info = cache[f]
        if not info.get("lisible") or not info.get("son"):
            continue
        tags = info.get("tags") or {}
        auteur = tags.get("artist") or tags.get("album_artist") or supplement.get("artiste", "")
        morceau = tags.get("title") or supplement.get("titre", "")
        codes = {re.sub("[^A-Z0-9]", "", v.upper()) for v in
                 (tags.get("isrc"), tags.get("tsrc"), supplement.get("isrc")) if v}
        if attendu and codes and codes != {attendu}:
            continue
        exact = bool(attendu and codes == {attendu})
        if auteur and principal(auteur) not in artistes:
            continue
        if morceau and sans_invites(morceau) != cible:
            continue
        tags_ok = bool(auteur and morceau)
        if not score and not tags_ok and not exact:
            continue
        alertes = alertes_version(f"{f.stem} {morceau}", titre)
        if not tags_ok and not exact:
            nom = norm(f.stem)
            cle_ok = any(nom.startswith(a + " ") or nom.endswith(" " + a)
                         for a in artistes | {norm(artiste)} if a)
            if not cle_ok or f" {cible} " not in f" {nom} ":
                alertes.append("identité à vérifier")
        try:
            ident = (f.name, f.stat().st_size)
        except OSError:
            continue
        if (ident, bool(alertes)) in vus:
            continue
        vus.add((ident, bool(alertes)))
        hd = min(info.get("hauteur") or 0, info.get("largeur") or 0) >= 1080
        out.append({"methode": "local", "chemin": str(f),
                    "nature": "son" if f.suffix.lower() in EXT_AUDIO else "video",
                    "preuve": "ISRC" if exact else ("nom" if score else "tags"),
                    "score": (100 if tags_ok or exact else score) + (5 if hd else 0),
                    "info": info, "alertes": alertes})
    return sorted(out, key=lambda x: (bool(x["alertes"]), -x["score"], -(x["info"].get("taille") or 0)))


def identite_deezer(artiste: str, titre: str, http=None) -> dict:
    """API publique de Deezer (gratuite, sans clé) : le morceau est-il SORTI ? durée, ISRC, date, invités.
    Métadonnées seulement : l'extrait de 30 s de Deezer n'est jamais utilisé dans un montage. Ne lève jamais."""
    try:
        import requests
        http = http or requests
        principal = norm(re.split(r" (?:ft|feat|featuring|x) | & ", norm(artiste))[0])
        bons = []
        # 1) artiste + titre ; 2) recherche libre ; 3) titre seul (« Lecrime » chez nous = « Le Crime » chez Deezer : comparé sans espaces)
        for q in (f'artist:"{principal}" track:"{sans_invites(titre)}"', f"{sans_invites(titre)} {principal}",
                  sans_invites(titre)):
            r = http.get("https://api.deezer.com/search", params={"q": q}, timeout=20)
            if r.status_code != 200:
                return {"trouve": False, "raison": f"Deezer HTTP {r.status_code}"}
            bons = [t for t in r.json().get("data", [])
                    if norm(sans_invites(t.get("title", ""))).replace(" ", "") == norm(sans_invites(titre)).replace(" ", "")
                    and norm(t.get("artist", {}).get("name", "")).replace(" ", "") == principal.replace(" ", "")]
            if bons:
                break
        if not bons:
            return {"trouve": False, "raison": "morceau absent de Deezer (pas encore sorti ?)"}
        t = http.get(f"https://api.deezer.com/track/{bons[0]['id']}", timeout=20).json()
        return {"trouve": True, "sorti": True, "source": "deezer", "duree_s": float(t.get("duration") or 0) or None,
                "isrc": t.get("isrc"), "date_sortie": t.get("release_date"), "lien": t.get("link"),
                "invites": [c.get("name") for c in t.get("contributors", [])][1:]}
    except Exception as e:  # noqa: BLE001
        return {"trouve": False, "raison": type(e).__name__}


def _sans_espace(t: str) -> str:
    return norm(t).replace(" ", "")


def _sigle(t: str) -> str:
    """« Les Dents Du Bonheur (Réédition) » → « lddb » : initiales des mots hors parenthèses."""
    return "".join(w[0] for w in norm(re.sub(r"\(.*?\)|\[.*?\]", "", t)).split())


def tracklist_deezer(artistes: str, projet: str, http=None) -> list[str]:
    """Tracklist OFFICIELLE d'un projet (API publique de Deezer, gratuite, sans clé). Reconnaît le nom exact, un nom
    contenu, ou un sigle (« LDDB » = « Les Dents Du Bonheur ») ; préfère la réédition si le projet en parle.
    Lève une exception si rien n'est trouvé (strategie.morceaux continue alors sans tracklist)."""
    import requests
    http = http or requests
    principal = re.split(r" (?:ft|feat|featuring|x|et) | & ", norm(artistes))[0]
    r = http.get("https://api.deezer.com/search/album", params={"q": principal}, timeout=20)
    albums = [a for a in r.json().get("data", []) if _sans_espace(a.get("artist", {}).get("name", "")) == principal.replace(" ", "")]
    p_mots = norm(projet).split()
    reed = any(w.startswith("reed") or w in ("deluxe", "edition") for w in p_mots)
    cle = " ".join(w for w in p_mots if not (w.startswith("reed") or w in ("deluxe", "edition", "album", "projet")))

    def score(a):
        t = norm(a.get("title", ""))
        s = 3 if norm(re.sub(r"\(.*?\)", "", a["title"])).strip() == cle else 2 if cle and cle in t else \
            2 if cle.replace(" ", "") and _sigle(a["title"]).startswith(cle.replace(" ", "")) else 0
        return s + (1 if s and reed == ("reedition" in t or "deluxe" in t) else 0), a.get("nb_tracks") or 0
    albums = sorted((a for a in albums if score(a)[0] > 0), key=score, reverse=True)
    if not albums:
        raise LookupError(f"projet « {projet} » introuvable sur Deezer")
    t = http.get(f"https://api.deezer.com/album/{albums[0]['id']}/tracks", params={"limit": 100}, timeout=20).json()
    return [x["title"] for x in t.get("data", [])]


def resoudre_titre(artiste: str, titre_brief: str, http=None) -> str | None:
    """Titre du brief qui n'est pas un vrai titre (« le morceau Genezio Mous K ») → titre officiel du morceau
    (« LA CITÉ (feat. Mous-K) ») par la recherche publique de Deezer. None si rien de sûr."""
    try:
        import requests
        http = http or requests
        principal = re.split(r" (?:ft|feat|featuring|x|et) | & ", norm(artiste))[0]
        r = http.get("https://api.deezer.com/search", params={"q": titre_brief}, timeout=20)
        reste = norm(titre_brief).replace(principal, " ").split()
        candidats = [t for t in r.json().get("data", [])[:10]
                     if _sans_espace(t.get("artist", {}).get("name", "")) == principal.replace(" ", "")]
        for t in candidats:
            titre = t.get("title", "")
            if _sans_espace(titre) == _sans_espace(titre_brief):
                return titre
            if reste and all(w in norm(titre) for w in reste):      # les invités cités sont dans le titre officiel
                return titre
        # sinon : invités cités = crédits du morceau (« LA CITÉ » a Mous-K dans ses contributeurs)
        for t in candidats[:5]:
            d = http.get(f"https://api.deezer.com/track/{t['id']}", timeout=20).json()
            invites = " ".join(norm(c.get("name", "")) for c in d.get("contributors", [])[1:])
            if reste and invites and _sans_espace(" ".join(reste)) in invites.replace(" ", ""):
                return t.get("title")
    except Exception:  # noqa: BLE001
        pass
    return None


def identite(artiste: str, titre: str, http=None) -> dict:
    """MusicBrainz, puis Deezer si MusicBrainz échoue (souvent en panne ou en retard sur les sorties)."""
    mb = identite_musicbrainz(artiste, titre, http)
    if mb.get("trouve"):
        return mb
    dz = identite_deezer(artiste, titre, http)
    return dz if dz.get("trouve") else {"trouve": False, "raison": f"{mb.get('raison')} ; {dz.get('raison')}"}


def solutions(idt: dict, campagne_rejointe: bool | None) -> list[str]:
    """Pistes AUTORISÉES restantes quand aucun fichier n'a été trouvé, de la plus simple à la plus coûteuse."""
    out = []
    if campagne_rejointe is False:
        out.append("rejoindre la campagne : 2424 donne souvent le son officiel dans les ressources (accord requis)")
    if idt.get("sorti"):
        out.append(f"morceau sorti le {idt.get('date_sortie', '?')} ({idt.get('duree_s') or '?'} s, ISRC "
                   f"{idt.get('isrc') or '?'}) : le demander au label ou à l'artiste (accord déjà donné)")
        out.append("l'acheter en téléchargement (~1,29 €, iTunes / Qobuz / Amazon) : PAYANT, accord du propriétaire requis")
        out.append("vidéo TikTok OFFICIELLE de l'artiste : bouton « Enregistrer » de l'appli TikTok s'il est permis, "
                   "puis déposer le fichier dans a-importer/<artiste>")
    else:
        out.append("pas encore trouvé en streaming : attendre la sortie ou une ressource de la campagne")
    out.append("dépôt direct du fichier dans ~/ClippingMusique/a-importer/<artiste> (repris tout seul par l'agent)")
    return out


def identite_musicbrainz(artiste: str, titre: str, http=None) -> dict:
    """MusicBrainz : durée officielle et ISRC (gratuit, sans clé). Ne lève jamais."""
    try:
        import requests

        from .sources import _get
        http = http or requests
        q = f'recording:"{sans_invites(titre)}" AND artist:"{norm(re.split(" ft | feat ", artiste)[0])}"'
        r = _get(http, "https://musicbrainz.org/ws/2/recording", {"query": q, "fmt": "json", "limit": 5,
                                                                   "inc": "isrcs"}, essais=3, pause=2.0)
        if r.status_code != 200:
            return {"trouve": False, "raison": f"MusicBrainz HTTP {r.status_code}"}
        recs = [x for x in r.json().get("recordings", []) if x.get("score", 0) >= 90]
        if not recs:
            return {"trouve": False, "raison": "morceau absent de MusicBrainz"}
        x = recs[0]
        return {"trouve": True, "duree_s": round((x.get("length") or 0) / 1000, 1) or None,
                "isrc": (x.get("isrcs") or [None])[0], "mbid": x.get("id")}
    except Exception as e:  # noqa: BLE001
        return {"trouve": False, "raison": type(e).__name__}


# ------------------------------------------------------------------------------------------ moteur
def rechercher(artiste: str, titre: str, cle: str, *, liens: list[str] = (), assets: dict | None = None,
               dossiers=None, chercher_public=None, ident=None, sonde=sonder,
               campagne_rejointe: bool | None = None) -> dict:
    """Essaie toutes les méthodes dans l'ordre et rend le meilleur candidat + le journal de chaque méthode."""
    journal, candidats = [], []

    def essai(nom, fn):
        try:
            r = fn()
            journal.append({"methode": nom, "ok": True, "trouves": len(r) if isinstance(r, list) else int(bool(r))})
            return r
        except Exception as e:  # noqa: BLE001 — une méthode en échec n'arrête pas les autres
            journal.append({"methode": nom, "ok": False, "erreur": type(e).__name__})
            return [] if nom != "identite" else {}

    if assets is not None:
        candidats += essai("banques", lambda: depuis_banques(assets, cle, artiste, titre))
    candidats += essai("campagne", lambda: depuis_campagne(list(liens)))
    for u in liens:
        if POLITIQUE[type_lien(u)] == "identifier":
            journal.append({"methode": type_lien(u), "ok": True, "note": "lien gardé pour identifier le morceau "
                            "(pas de téléchargement : conditions de la plateforme)"})
    idt = essai("identite", lambda: (ident or identite)(artiste, titre))
    if dossiers:
        isrc = (idt or {}).get("isrc", "") if isinstance(idt, dict) else ""
        candidats += essai("local", lambda: depuis_mac(dossiers, cle, artiste, titre, sonde, isrc=isrc))
    publics = essai("public", lambda: (chercher_public or (lambda a, t: []))(artiste, titre))

    def rang(c):
        ordre = {"banque": 0, "campagne": 1, "videos": 2, "local": 3}
        return (ordre.get(c["methode"], 9), bool(c.get("alertes")), 0 if c.get("nature") == "son" else 1, -c.get("score", 0))
    candidats.sort(key=rang)
    meilleur = next((c for c in candidats if not c.get("alertes")), None)
    res = {"artiste": artiste, "titre": titre, "candidats": candidats, "identite": idt if isinstance(idt, dict) else {},
           "publics": publics, "journal": journal}
    if meilleur:
        res.update(statut="TROUVE", source=meilleur)
    else:
        res.update(statut="BLOQUE", blocage=(
            f"Aucun fichier exploitable pour « {titre} » ({artiste}) : il faut le son ou le clip officiel "
            "(artiste, label, ou dépôt dans « a-importer »)."
            + (f" Version suspecte écartée : {', '.join(candidats[0]['alertes'])}." if candidats else "")),
            solutions=solutions(res["identite"], campagne_rejointe))
    return res


def main(argv=None) -> int:
    """python -m musique.recuperation "<artiste>" "<titre>" --cle <cle> [--mac] [--lien URL ...]
    Lecture seule : cherche, contrôle et dit d'où viendra le fichier (rien n'est déplacé ni téléchargé)."""
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("artiste"); p.add_argument("titre"); p.add_argument("--cle", required=True)
    p.add_argument("--mac", action="store_true", help="chercher aussi dans les dossiers du Mac")
    p.add_argument("--lien", action="append", default=[])
    a = p.parse_args(argv)
    res = rechercher(a.artiste, a.titre, a.cle, liens=a.lien, dossiers=DOSSIERS_MAC if a.mac else None)
    print(res["statut"], "—", a.artiste, "—", a.titre)
    for c in res["candidats"]:
        i = c.get("info", {})
        print("  ", c["methode"], c.get("nature", ""), f"{i.get('largeur')}x{i.get('hauteur')}" if i else "",
              f"{round(i.get('duree', 0))} s" if i else "", ", ".join(c.get("alertes", [])))
    if res["identite"].get("trouve"):
        print("IDENTITÉ :", {k: v for k, v in res["identite"].items() if k != "trouve"})
    if res["statut"] == "BLOQUE":
        print("BLOCAGE :", res["blocage"])
        for x in res["solutions"]:
            print("  →", x)
    return 0 if res["statut"] == "TROUVE" else 2


if __name__ == "__main__":
    raise SystemExit(main())
