"""Registre des médias + contrôle qualité (Media Acquisition Engine, étape 1 — 23/12).

Chaque ressource récupérée (clip officiel, son, rushs, backstage, teaser…) a UNE fiche dans le registre
PRIVÉ `data/medias.json` : identifiant, campagne, artiste, titre, type, origine, URL source, autorisation,
date, durée, résolution, empreinte SHA-256, emplacement, statut (+ historique des statuts).

- Anti-doublons : avant tout téléchargement, `deja_la(url=…)` ; après, `enregistrer()` reconnaît le même
  fichier (même SHA-256) même venu d'une autre campagne : la fiche existante gagne la campagne, rien n'est
  dupliqué. Les fichiers originaux ne sont jamais supprimés ni modifiés.
- Contrôle qualité (ffprobe / ffmpeg, gratuits) : résolution, durée, codecs, débits, audio (présence,
  fréquence, canaux), images par seconde, intégrité (décodage complet), écart de durée audio/vidéo.
  La qualité annoncée est la résolution NATIVE du fichier : jamais de « 1080p » pour une vidéo agrandie
  par nous (on n'agrandit jamais) ; une source 720p reste marquée 720p.

Aucun réseau ici. Usage :
  python -m musique.medias controler <fichier> [--complet]
  python -m musique.medias enregistrer <fichier> --artiste genezio --titre "Oh Mama" --type clip_officiel \
         --origine wetransfer [--campagne ID] [--url …] [--autorisation …] [--emplacement release:banque-genezio/x.mp4]
  python -m musique.medias voir [--statut …]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

from .commun import DATA, cle_artiste, ecrire, lire, maintenant, simplifier

MEDIAS = DATA / "medias.json"

STATUTS = (
    "RESSOURCE_DETECTEE", "SOURCE_IDENTIFIEE", "RECUPERATION_AUTORISEE", "TELECHARGEMENT_EN_COURS",
    "FICHIER_RECUPERE", "QUALITE_VERIFIEE", "ANALYSE_TERMINEE", "PRET_POUR_MONTAGE",
    "SOURCE_MANQUANTE", "LIEN_EXPIRE", "ACCES_REFUSE", "VALIDATION_NECESSAIRE",
)
# Statuts où l'intervention du propriétaire est réellement nécessaire (seuls à notifier).
A_SIGNALER = ("SOURCE_MANQUANTE", "LIEN_EXPIRE", "ACCES_REFUSE", "VALIDATION_NECESSAIRE")

TYPES = ("clip_officiel", "audio", "master_audio", "backstage", "rushs", "teaser", "exclusif", "lifestyle",
         "tiktok", "interview", "autre", "bibliotheque_2424")

EXT_VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}
EXT_AUDIO = {".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".aiff", ".aif"}

BENINS = ("non monotonically increasing dts", "non monotonous DTS")
ECART_SYNCHRO_MAX = 0.5   # s d'écart toléré entre les durées audio et vidéo


class MediaInvalide(RuntimeError):
    pass


# ------------------------------------------------------------------------------------------ empreinte
def empreinte(chemin: Path, bloc: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        while morceau := f.read(bloc):
            h.update(morceau)
    return h.hexdigest()


def normaliser_url(url: str | None) -> str:
    """Même ressource = même URL (sans suivi utm, sans « / » final, hôte en minuscules)."""
    if not url:
        return ""
    u = url.strip()
    u = re.sub(r"[?&](utm_[a-z]+|si|fbclid|igshid)=[^&#]*", "", u)
    u = re.sub(r"^(https?://)([^/]+)", lambda m: m.group(1).lower() + m.group(2).lower(), u)
    return u.rstrip("/?&")


# ------------------------------------------------------------------------------------------ contrôle
def _nombre(x, typ=float):
    try:
        return typ(x)
    except (TypeError, ValueError):
        return None


def libelle_resolution(largeur: int | None, hauteur: int | None) -> str:
    """Résolution native par le petit côté (une vidéo verticale 1080×1920 = « 1080p »)."""
    if not largeur or not hauteur:
        return "inconnue"
    c = min(largeur, hauteur)
    for seuil, nom in ((2160, "2160p"), (1440, "1440p"), (1080, "1080p"), (720, "720p"), (480, "480p")):
        if c >= seuil:
            return nom
    return f"{c}p"


def sonder(chemin: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(chemin)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise MediaInvalide(f"illisible par ffprobe : {(r.stderr or '').strip()[-200:]}")
    return json.loads(r.stdout or "{}")


def integrite(chemin: Path, complet: bool = False) -> list[str]:
    """Décode le fichier (en entier si `complet`, sinon les 20 premières secondes) : retourne les erreurs."""
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error"]
    if not complet:
        cmd += ["-t", "20"]
    cmd += ["-i", str(chemin), "-f", "null", "-"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    # « non monotonically increasing dts » vient du muxer de test (horodatage d'une vidéo à cadence variable),
    # pas d'une image abîmée : on ne le compte pas comme une erreur (vu sur la banque le 23/12).
    lignes = [l.strip() for l in (r.stderr or "").splitlines()
              if l.strip() and not any(b in l for b in BENINS)]
    if r.returncode != 0 and not lignes:
        lignes = [f"ffmpeg a échoué (code {r.returncode})"]
    return lignes[:20]


def controler(chemin: Path, complet: bool = False, sonde: dict | None = None) -> dict:
    """Contrôle qualité d'un fichier. Ne modifie jamais le fichier. Retourne la fiche technique +
    `alertes` (liste) + `ok` (bool : utilisable)."""
    chemin = Path(chemin)
    if not chemin.exists() or chemin.stat().st_size == 0:
        raise MediaInvalide("fichier absent ou vide")
    s = sonde if sonde is not None else sonder(chemin)
    flux = s.get("streams") or []
    fmt = s.get("format") or {}
    v = next((f for f in flux if f.get("codec_type") == "video"
              and not (f.get("disposition") or {}).get("attached_pic")), None)
    a = next((f for f in flux if f.get("codec_type") == "audio"), None)
    alertes: list[str] = []
    fiche: dict = {
        "taille_octets": chemin.stat().st_size,
        "conteneur": fmt.get("format_name"),
        "duree": round(_nombre(fmt.get("duration")) or 0.0, 3) or None,
        "debit_total": _nombre(fmt.get("bit_rate"), int),
        "video": None, "audio": None,
    }
    if v:
        fps = None
        if v.get("avg_frame_rate") and "/" in v["avg_frame_rate"]:
            n, d = v["avg_frame_rate"].split("/")
            fps = round(float(n) / float(d), 3) if float(d) else None
        larg, haut = _nombre(v.get("width"), int), _nombre(v.get("height"), int)
        rot = 0
        for sd in v.get("side_data_list") or []:
            rot = _nombre(sd.get("rotation"), int) or rot
        if abs(rot) in (90, 270) and larg and haut:
            larg, haut = haut, larg
        fiche["video"] = {"codec": v.get("codec_name"), "largeur": larg, "hauteur": haut,
                          "orientation": "verticale" if (haut or 0) > (larg or 0) else "horizontale",
                          "resolution": libelle_resolution(larg, haut), "fps": fps,
                          "debit": _nombre(v.get("bit_rate"), int), "pix_fmt": v.get("pix_fmt"),
                          "duree": _nombre(v.get("duration"))}
        if fps is not None and fps < 20:
            alertes.append(f"peu d'images par seconde ({fps})")
    if a:
        fiche["audio"] = {"codec": a.get("codec_name"), "frequence": _nombre(a.get("sample_rate"), int),
                          "canaux": _nombre(a.get("channels"), int), "debit": _nombre(a.get("bit_rate"), int),
                          "duree": _nombre(a.get("duration"))}
        if (fiche["audio"]["frequence"] or 44100) < 44100:
            alertes.append(f"fréquence audio basse ({fiche['audio']['frequence']} Hz)")
    fiche["genre"] = "video" if v else ("audio" if a else "inconnu")
    if fiche["genre"] == "inconnu":
        raise MediaInvalide("ni image ni son dans le fichier")
    if v and not a:
        alertes.append("pas de piste audio")
    if v and a and fiche["video"]["duree"] and fiche["audio"]["duree"]:
        ecart = abs(fiche["video"]["duree"] - fiche["audio"]["duree"])
        fiche["ecart_audio_video"] = round(ecart, 3)
        if ecart > ECART_SYNCHRO_MAX:
            alertes.append(f"durées audio et vidéo différentes de {ecart:.2f} s (synchro à vérifier)")
    if v and min(fiche["video"]["largeur"] or 0, fiche["video"]["hauteur"] or 0) < 1080:
        alertes.append(f"sous le 1080p natif ({fiche['video']['resolution']})")
    erreurs = integrite(chemin, complet)
    fiche["integrite"] = {"complet": complet, "erreurs": erreurs}
    if erreurs:
        alertes.append(f"{len(erreurs)} erreur(s) de décodage (fichier abîmé ?)")
    fiche["alertes"] = alertes
    fiche["ok"] = not erreurs and bool(fiche["duree"])
    fiche["controle_le"] = maintenant()
    return fiche


# ------------------------------------------------------------------------------------------ registre
def charger(chemin: Path = MEDIAS) -> dict:
    r = lire(chemin, None) or {}
    r.setdefault("version", 1)
    r.setdefault("medias", {})
    return r


def sauver(reg: dict, chemin: Path = MEDIAS) -> None:
    ecrire(chemin, reg)


def nouvel_id(reg: dict) -> str:
    nums = [int(k[2:]) for k in reg["medias"] if re.fullmatch(r"MD\d+", k)]
    return f"MD{(max(nums) if nums else 0) + 1:05d}"


def deja_la(reg: dict, *, sha256: str | None = None, url: str | None = None) -> dict | None:
    """Fiche existante pour ce fichier (même empreinte) ou cette URL source. À appeler AVANT de télécharger."""
    u = normaliser_url(url)
    for m in reg["medias"].values():
        if sha256 and m.get("sha256") == sha256:
            return m
        if u and u in (m.get("urls") or []):
            return m
    return None


def changer_statut(fiche: dict, statut: str, note: str = "") -> dict:
    if statut not in STATUTS:
        raise ValueError(f"statut inconnu : {statut}")
    if fiche.get("statut") != statut:
        fiche["statut"] = statut
        fiche.setdefault("historique", []).append({"statut": statut, "le": maintenant(), **({"note": note} if note else {})})
    return fiche


def _ajouter_unique(liste: list, valeur) -> None:
    if valeur and valeur not in liste:
        liste.append(valeur)


def enregistrer(reg: dict, chemin: Path, *, artiste: str, titre: str = "", type_media: str = "autre",
                origine: str = "", url: str = "", campagne: str = "", autorisation: str = "",
                emplacement: str = "", controle: dict | None = None, complet: bool = False) -> tuple[dict, bool]:
    """Contrôle le fichier et l'inscrit au registre. Retourne (fiche, nouveau). Un fichier déjà connu
    (même SHA-256) n'est pas dupliqué : sa fiche gagne la campagne, l'URL et l'emplacement en plus."""
    if type_media not in TYPES:
        raise ValueError(f"type inconnu : {type_media} (attendu : {', '.join(TYPES)})")
    artiste = cle_artiste(artiste) or artiste          # une seule écriture par artiste (clé des réglages)
    chemin = Path(chemin)
    sha = empreinte(chemin)
    existant = deja_la(reg, sha256=sha)
    if existant:
        _ajouter_unique(existant.setdefault("campagnes", []), campagne)
        _ajouter_unique(existant.setdefault("urls", []), normaliser_url(url))
        _ajouter_unique(existant.setdefault("emplacements", []), emplacement)
        _ajouter_unique(existant.setdefault("origines", []), origine)
        existant["vu_le"] = maintenant()
        return existant, False
    qc = controle if controle is not None else controler(chemin, complet=complet)
    fiche = {
        "id": nouvel_id(reg), "artiste": artiste, "titre": titre, "type": type_media,
        "campagnes": [campagne] if campagne else [], "urls": [normaliser_url(url)] if url else [],
        "origines": [origine] if origine else [], "autorisation": autorisation or "inconnue",
        "nom_fichier": chemin.name, "sha256": sha, "emplacements": [emplacement] if emplacement else [],
        "importe_le": maintenant(), "duree": qc.get("duree"),
        "resolution": (qc.get("video") or {}).get("resolution"), "genre": qc.get("genre"), "qualite": qc,
    }
    changer_statut(fiche, "FICHIER_RECUPERE")
    if qc.get("ok"):
        changer_statut(fiche, "QUALITE_VERIFIEE", "; ".join(qc.get("alertes") or []))
    else:
        changer_statut(fiche, "VALIDATION_NECESSAIRE", "contrôle qualité : " + "; ".join(qc.get("alertes") or []))
    reg["medias"][fiche["id"]] = fiche
    return fiche, True


def artiste_fiche(fiche: dict, cfg: dict | None = None) -> str:
    """Clé de l'artiste d'une fiche, LUE de façon uniforme : les anciennes fiches écrites avec un tiret ou un espace
    (« nom-x ») et les nouvelles (« nomx ») donnent la même clé. La fiche enregistrée n'est pas modifiée."""
    return cle_artiste(fiche.get("artiste"), cfg)


def par_artiste(reg: dict, artiste: str, cfg: dict | None = None) -> list[dict]:
    """Toutes les fiches d'un artiste, quelle que soit l'écriture enregistrée."""
    cle = simplifier(cle_artiste(artiste, cfg))
    return [m for m in reg["medias"].values() if simplifier(artiste_fiche(m, cfg)) == cle]


def rattacher(fiche: dict, lieu: str, artiste: str = "") -> dict:
    """Le même contenu existe déjà dans nos Releases : la fiche pointe vers ce fichier (référence), sans seconde copie.
    `references` garde la trace (le fichier n'a pas été envoyé pour cette fiche) ; `artistes` liste ceux qui s'en servent."""
    _ajouter_unique(fiche.setdefault("emplacements", []), lieu)
    _ajouter_unique(fiche.setdefault("references", []), lieu)
    for a in (fiche.get("artiste"), artiste):
        _ajouter_unique(fiche.setdefault("artistes", []), cle_artiste(a) or a)
    return fiche


def a_signaler(reg: dict) -> list[dict]:
    return [m for m in reg["medias"].values() if m.get("statut") in A_SIGNALER]


# ------------------------------------------------------------------------------------------ ligne de commande
def _resume(qc: dict) -> str:
    v, a = qc.get("video") or {}, qc.get("audio") or {}
    morceaux = [f"{qc.get('duree')} s"]
    if v:
        morceaux.append(f"{v.get('largeur')}×{v.get('hauteur')} ({v.get('resolution')}, {v.get('codec')}, {v.get('fps')} i/s)")
    if a:
        morceaux.append(f"son {a.get('codec')} {a.get('frequence')} Hz {a.get('canaux')} canal(aux)")
    return " · ".join(morceaux) + ("" if not qc.get("alertes") else "  ⚠ " + " ; ".join(qc["alertes"]))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m musique.medias")
    s = p.add_subparsers(dest="action", required=True)
    c = s.add_parser("controler")
    c.add_argument("fichiers", nargs="+", type=Path)
    c.add_argument("--complet", action="store_true", help="décoder tout le fichier (plus long)")
    e = s.add_parser("enregistrer")
    e.add_argument("fichier", type=Path)
    for opt in ("artiste", "titre", "origine", "url", "campagne", "autorisation", "emplacement"):
        e.add_argument(f"--{opt}", default="", required=opt == "artiste")
    e.add_argument("--type", dest="type_media", default="autre", choices=TYPES)
    e.add_argument("--complet", action="store_true")
    v = s.add_parser("voir")
    v.add_argument("--statut", default="")
    a = p.parse_args(argv)

    if a.action == "controler":
        code = 0
        for f in a.fichiers:
            try:
                qc = controler(f, complet=a.complet)
                print(f"{'✔' if qc['ok'] else '✘'} {f.name} : {_resume(qc)}")
                code |= 0 if qc["ok"] else 1
            except MediaInvalide as ex:
                print(f"✘ {f.name} : {ex}")
                code = 1
        return code
    reg = charger()
    if a.action == "enregistrer":
        args = {k: getattr(a, k) for k in ("artiste", "titre", "origine", "url", "campagne", "autorisation",
                                            "emplacement", "type_media", "complet")}
        fiche, nouveau = enregistrer(reg, a.fichier, **args)
        sauver(reg)
        print(f"{'nouveau' if nouveau else 'déjà connu'} : {fiche['id']} {fiche['statut']} — {_resume(fiche['qualite'])}")
        return 0
    for m in reg["medias"].values():
        if not a.statut or m.get("statut") == a.statut:
            print(f"{m['id']} {m['statut']:<22} {m['artiste']} · {m.get('titre') or '—'} · {m['type']} · "
                  f"{m.get('resolution') or m.get('genre')} · {m.get('duree')} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
