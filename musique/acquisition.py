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
from .commun import cle_artiste, simplifier
from .deposer import nom_propre, recuperer as recuperer_lien

# type de ressource → Release privée où le fichier sera rangé (structure existante, rien de nouveau à créer)
RELEASE_PAR_TYPE = {"audio": "sons", "master_audio": "sons", "lifestyle": "banque-generale"}


def release_cible(type_media: str, artiste: str) -> str:
    # clé unique de l'artiste : « banque-nomx », jamais « banque-nom-x » (qui n'existe pas et renvoyait tout dans entrees)
    return RELEASE_PAR_TYPE.get(type_media, f"banque-{cle_artiste(artiste) or artiste}")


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


def a_reprendre(reg, source, artiste, campagne):
    """Dépôts audio V18 interrompus, liés à la même ressource de campagne."""
    url = medias.normaliser_url(source)
    attentes = {}
    for m in reg["medias"].values():
        cible = m.get("a_deposer")
        if (not cible or not campagne or campagne not in m.get("campagnes", [])
                or simplifier(m.get("artiste")) != simplifier(artiste) or url not in m.get("urls", [])
                or m.get("emplacements") or m.get("statut") != "QUALITE_VERIFIEE"
                or m.get("type") not in ("audio", "master_audio")):
            continue
        ext = Path(m["nom_fichier"]).suffix
        nom = nom_propre(f"source-{m['sha256']}{ext}", m.get("artiste") or artiste, "sons")   # nom promis à l'époque
        if ext.lower() in medias.EXT_AUDIO and cible == {"release": "sons", "nom": nom}:
            attentes[m["sha256"]] = m
    return attentes


def _reference(emplacement, tag, fichier, artiste) -> bool:
    from . import ressources
    return ressources.EXISTANTS is not None and ressources.est_reference(emplacement, tag, fichier, artiste)


def acquerir(source: str, *, artiste: str, titre: str = "", type_media: str = "autre", campagne: str = "",
             origine: str = "", autorisation: str = "", reg: dict | None = None,
             telecharger=None, ranger=None, apres=None, identifier_fichier=None) -> list[dict]:
    """Retourne une liste de résultats {statut, fiche?, nouveau?, message}. Ne lève jamais : un échec ne
    bloque pas les autres ressources.

    `ranger(fichier, release, artiste) -> "release:TAG/NOM"` (facultatif) envoie un fichier nouveau et vérifié
    dans une Release privée AVANT que le dossier temporaire ne soit effacé ; l'emplacement n'est inscrit au
    registre qu'une fois l'envoi réussi. Sans `ranger` (ou s'il échoue), la fiche garde `a_deposer`."""
    reg = reg if reg is not None else medias.charger()
    deja = medias.deja_la(reg, url=source)
    attentes = a_reprendre(reg, source, artiste, campagne) if deja and ranger and identifier_fichier else {}
    if deja and not attentes:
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
            if attentes:
                # Ne jamais envoyer une piste de remplacement sous l'identité de la précédente.
                fiche = attentes.pop(medias.empreinte(f), None)
                if not fiche:
                    continue
                try:
                    with tempfile.TemporaryDirectory(dir=dossier, prefix="reprise-") as tmp:
                        envoi = Path(tmp) / fiche["a_deposer"]["nom"]
                        shutil.copyfile(f, envoi)
                        emplacement = ranger(envoi, "sons", artiste)
                        if not emplacement:
                            raise ValueError("dépôt non confirmé")
                    medias._ajouter_unique(fiche.setdefault("emplacements", []), emplacement)
                    fiche.pop("a_deposer")
                    sortie.append({"statut": fiche["statut"], "fiche": fiche, "nouveau": False,
                                   "message": "dépôt repris"})
                except Exception:
                    sortie.append({"statut": "DEPOT_INCOMPLET", "message": "dépôt non confirmé"})
                if not attentes:
                    break
                continue
            # La ressource peut être un dossier d'album : son libellé n'est pas le titre de chaque fichier.
            titre_fichier, type_fichier = titre, type_media
            if identifier_fichier:
                try:
                    titre_fichier, type_fichier = identifier_fichier(f, titre, type_media)
                except (OSError, ValueError, TypeError, subprocess.SubprocessError):
                    titre_fichier, type_fichier = titre, type_media
            tag = release_cible(type_fichier, artiste)
            nom = nom_propre(f.name, artiste, tag)
            try:
                fiche, nouveau = medias.enregistrer(
                    reg, f, artiste=artiste, titre=titre_fichier, type_media=type_fichier, origine=origine, url=source,
                    campagne=campagne, autorisation=autorisation)
            except medias.MediaInvalide as e:
                sortie.append({"statut": "VALIDATION_NECESSAIRE", "message": f"{f.name} : {e}"})
                continue
            message = f"{fiche['id']} {f.name} → release {tag}/{nom} (à déposer)"
            if nouveau and fiche["statut"] == "QUALITE_VERIFIEE":
                # Deux labels peuvent livrer « master.flac » pour deux morceaux différents.
                # Le nom d'envoi contient l'empreinte complète, sans renommer le fichier original.
                alias_audio = (identifier_fichier is not None and type_fichier in ("audio", "master_audio")
                               and f.suffix.lower() in medias.EXT_AUDIO)
                if alias_audio:
                    nom = nom_propre(f"source-{fiche['sha256']}{f.suffix}", artiste, tag)
                fiche["a_deposer"] = {"release": tag, "nom": nom}
                if ranger:
                    try:
                        if alias_audio:
                            with tempfile.TemporaryDirectory(dir=dossier, prefix="nom-") as tmp:
                                envoi = Path(tmp) / nom
                                shutil.copyfile(f, envoi)
                                emplacement = ranger(envoi, tag, artiste)
                        else:
                            emplacement = ranger(f, tag, artiste)
                        if _reference(emplacement, tag, f, artiste):
                            medias.rattacher(fiche, emplacement, artiste)      # même contenu déjà rangé : aucune copie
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
