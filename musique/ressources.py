"""Ressources des campagnes 2424 → registre des médias (23/12) — SIMULATION par défaut, NON branché à la production.

Pour chaque campagne encore ouverte (statut_site « offre » ou « en_cours ») : liste ses ressources, choisit le
connecteur autorisé, vérifie les doublons (registre data/medias.json), trie par urgence (liens qui expirent
d'abord), puis — seulement avec --reel — récupère, contrôle et range au registre via musique.acquisition.

Suivi des essais : data/acquisitions.json (dépôt PRIVÉ), clé = empreinte du lien (jamais le lien en clair dans
le journal). Un lien expiré n'est plus jamais réessayé ; un autre échec est réessayé 3 fois au plus, pas plus
d'une fois toutes les 3 h. Une ressource en échec ne bloque jamais les autres.

Aucun contournement : YouTube et Instagram n'ont pas de méthode de téléchargement autorisée → SOURCE_MANQUANTE
(identifiés seulement) ; on attend un fichier fourni par la campagne, le label ou le propriétaire.

Usage :
  python -m musique.ressources                 # simulation : affiche la file d'attente, ne touche à rien
  python -m musique.ressources --reel [--max 5]  # récupère (À NE LANCER QU'APRÈS ACCORD DU PROPRIÉTAIRE)
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from . import acquisition, sources, medias, recuperation, strategie

OUVERTES = ("offre", "en_cours")
ESSAIS_MAX = 3
DELAI_ESSAI = timedelta(hours=3)

# hôte → (connecteur, urgence : 1 = expire vite, à prendre d'abord)
CONNECTEURS = [
    ("swisstransfer.com", "page_partage", 1),
    ("we.tl", "wetransfer", 1), ("wetransfer.com", "wetransfer", 1),
    ("f.io", "page_partage", 2), ("frame.io", "page_partage", 2),
    ("dropbox.com", "dropbox", 3), ("drive.google.com", "drive", 3), ("docs.google.com", "drive", 3),
    ("tiktok.com", "tiktok", 4),
    ("youtube.com", None, 9), ("youtu.be", None, 9), ("instagram.com", None, 9),
]

TYPE_PAR_NOM = [  # le nom donné par la campagne → type de média du registre
    (r"master|audio|instru|son\b", "master_audio"), (r"\bclip\b", "clip_officiel"), (r"teaser", "teaser"),
    (r"interview|itw|booska|plateau", "interview"), (r"backstage|making", "backstage"),
    (r"rush|studio|capsule", "rushs"), (r"exclu", "exclusif"), (r"boucle|tiktok", "tiktok"),
]


def donnees() -> Path:
    return Path(os.environ.get("DONNEES", "donnees"))


def empreinte_lien(url: str) -> str:
    return hashlib.sha256(medias.normaliser_url(url).encode()).hexdigest()[:16]


def connecteur(url: str) -> tuple[str | None, int]:
    hote = urlparse(url).netloc.lower()
    for fin, nom, urgence in CONNECTEURS:
        if hote == fin or hote.endswith("." + fin):
            return nom, urgence
    return ("direct", 5) if url.startswith("https://") else (None, 9)


def type_media(nom: str) -> str:
    for motif, t in TYPE_PAR_NOM:
        if re.search(motif, nom or "", re.I):
            return t
    return "autre"


def artiste_cle(c: dict) -> str:
    """Clé UNIQUE de l'artiste principal d'une campagne (celle des réglages : « NOM X FT Y » → « nomx »)."""
    from .commun import cle_artiste
    brut = (c.get("artiste_ou_streamer") or "inconnu").lower()
    return cle_artiste(brut.split(" ft")[0].split(" feat")[0].split(" &")[0]) or "inconnu"


def charger_suivi() -> dict:
    f = donnees() / "data" / "acquisitions.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"version": 1, "liens": {}}


def sauver_suivi(suivi: dict) -> None:
    f = donnees() / "data" / "acquisitions.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(suivi, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def file_attente(campagnes: dict, reg: dict, suivi: dict, maintenant: datetime | None = None) -> list[dict]:
    """Une entrée par ressource, avec l'action prévue (sans rien télécharger)."""
    maintenant = maintenant or datetime.now(timezone.utc)
    sortie = []
    for c in campagnes.values():
        if c.get("statut_site") not in OUVERTES:
            continue
        for i, r in enumerate(c.get("ressources") or []):
            url = (r.get("url") or "").strip()
            if not url:
                continue
            cle = empreinte_lien(url)
            conn, urgence = connecteur(url)
            e = {"cle": cle, "campagne": c["id"], "artiste": artiste_cle(c), "ressource": i + 1,
                 "nom": r.get("nom", ""), "url": url, "hote": urlparse(url).netloc.lower(),
                 "connecteur": conn, "urgence": urgence, "type": type_media(r.get("nom", "")),
                 "date_fin": c.get("date_fin") or "9999",
                 "titre_campagne": c.get("titre") or "",
                 "artiste_campagne": c.get("artiste_ou_streamer") or "",
                 "type_campagne": strategie.type_campagne(c)["type"]}
            deja = medias.deja_la(reg, url=url)
            essai = suivi["liens"].get(cle, {})
            if deja and not acquisition.a_reprendre(reg, url, e["artiste"], e["campagne"]):
                e["action"], e["detail"] = "DEJA_LA", deja["id"]
            elif conn is None:
                e["action"], e["detail"] = "SOURCE_MANQUANTE", "pas de méthode de téléchargement autorisée (identifié seulement)"
            elif essai.get("statut") == "LIEN_EXPIRE":
                e["action"], e["detail"] = "LIEN_EXPIRE", "déjà constaté, plus réessayé"
            elif essai.get("essais", 0) >= ESSAIS_MAX:
                e["action"], e["detail"] = "ABANDON", f"{ESSAIS_MAX} essais ratés ({essai.get('statut')}) : à voir à la main"
            elif essai.get("dernier") and maintenant - datetime.fromisoformat(essai["dernier"]) < DELAI_ESSAI:
                e["action"], e["detail"] = "ATTENTE", "réessai au prochain passage"
            else:
                e["action"], e["detail"] = "A_RECUPERER", conn
            sortie.append(e)
    # le plus urgent d'abord : lien qui expire vite, puis campagne qui finit tôt
    sortie.sort(key=lambda e: (e["action"] != "A_RECUPERER", e["urgence"], e["date_fin"], e["campagne"], e["ressource"]))
    return sortie


def _telecharger_partage(url: str, dossier: Path) -> list[Path]:
    from . import partages
    try:
        return partages.telecharger_page(url, dossier)
    except partages.PartageRefuse as e:
        raise RuntimeError(f"{e.statut} : {e}") from None


# Doublons entre TOUTES les Releases : {sha256: ["tag/nom", …]}. None = contrôle non activé (comportement d'avant).
EXISTANTS: dict | None = None
REFERENCES = "banque_references.json"     # {"banque-b": {"b_nom.mp4": "release:banque-a/a_nom.mp4"}} lu par l'index


def inventaire_releases(lister=None) -> dict:
    """Empreinte → emplacements de tous les fichiers de toutes nos Releases privées (empreintes calculées par GitHub,
    une seule lecture). En cas d'échec : inventaire vide, donc aucun rattachement (on retombe sur l'envoi habituel)."""
    if lister is None:
        from .conservation import lister_assets as lister
    try:
        assets = lister()
    except Exception:  # noqa: BLE001 — la lecture de l'inventaire ne doit jamais empêcher un import
        return {}
    out: dict = {}
    for a in assets:
        d = str(a.get("digest") or "")
        if d.startswith("sha256:"):
            out.setdefault(d[7:], []).append(f"{a['tag']}/{a['nom']}")
    return out


def activer_references(existants: dict | None) -> None:
    """Active le contrôle des doublons entre toutes les Releases pour ce passage (None = l'éteint)."""
    global EXISTANTS
    EXISTANTS = existants


def copie_existante(sha: str, release: str, existants: dict | None) -> str | None:
    """« release:TAG/NOM » d'un fichier au contenu IDENTIQUE déjà rangé (la Release visée d'abord, sinon une autre)."""
    lieux = (existants or {}).get(sha) or []
    if not lieux:
        return None
    return "release:" + next((x for x in lieux if x.split("/", 1)[0] == release), lieux[0])


def noter_reference(release: str, nom: str, lieu: str) -> None:
    """Le montage lit les banques par leur index : la banque visée reçoit une ENTRÉE qui pointe vers le fichier
    existant (aucune copie). Écrit dans le dépôt privé ; appliqué par « Banque : indexer »."""
    from .commun import DATA, ecrire, lire
    refs = lire(DATA / REFERENCES, {}) or {}
    if refs.setdefault(release, {}).get(nom) != lieu:
        refs[release][nom] = lieu
        ecrire(DATA / REFERENCES, refs)


def est_reference(lieu: str, release: str, fichier: Path, artiste: str) -> bool:
    """L'emplacement rendu par `ranger_release` est-il un fichier qui existait déjà (et non l'envoi demandé) ?"""
    from .deposer import nom_propre
    return bool(lieu) and lieu not in (f"release:{release}/{nom_propre(Path(fichier).name, artiste, release)}",
                                       f"release:entrees/{nom_propre(Path(fichier).name, artiste, 'entrees')}")


def ranger_release(fichier: Path, release: str, artiste: str) -> str:
    """Envoie le fichier dans la Release privée prévue (banque-<artiste>, sons…) ; si ce dossier n'existe pas
    encore, dans « entrees » (aucun dossier n'est créé automatiquement). Retourne « release:TAG/NOM ».
    Si le contrôle entre Releases est activé et que le MÊME contenu existe déjà quelque part, rien n'est envoyé :
    l'emplacement existant est rendu (référence)."""
    import subprocess
    from . import deposer
    from .deposer import release_existe
    sha = medias.empreinte(Path(fichier)) if EXISTANTS is not None else ""
    lieu = copie_existante(sha, release, EXISTANTS)
    if lieu:
        tag = lieu.removeprefix("release:").split("/", 1)[0]
        if tag != release and release.startswith("banque-") and release != "banque-football":
            noter_reference(release, deposer.nom_propre(Path(fichier).name, artiste, release), lieu)
        return lieu
    if not release_existe(release):
        release = "entrees"
    import contextlib
    import io
    tampon = io.StringIO()
    with contextlib.redirect_stdout(tampon):   # deposer() affiche les noms de fichiers : pas dans le journal public
        noms = deposer.deposer([fichier], release, artiste)
    if not noms:
        # 01/01 : la cause réelle (type non pris en charge, refus de GitHub…) part dans l'exception, que l'appelant
        # range dans le dépôt privé ; elle n'est jamais affichée ici.
        cause = " ".join(tampon.getvalue().split())[-200:]
        raise RuntimeError("envoi refusé" + (f" : {cause}" if cause else ""))
    if EXISTANTS is not None:                      # vu par les fichiers suivants du même passage
        EXISTANTS.setdefault(sha, []).append(f"{release}/{noms[0]}")
    return f"release:{release}/{noms[0]}"


def identificateur_audio(e: dict, lire_tags=None):
    """Associe les fichiers audio déjà reçus dans un partage autorisé à leur titre réel.
    Aucun accès à un service musical, aucune identification à partir du seul libellé MASTER AUDIO.
    Pour un projet, le chef d'agence vérifie ensuite l'appartenance à la tracklist.
    """
    if e.get("connecteur") not in {"drive", "wetransfer", "page_partage", "dropbox", "direct"}:
        return None
    typ = e.get("type_campagne")
    if typ not in ("single", "featuring", "freestyle", "album", "ep", "mixtape"):
        return None
    _, cible = strategie.titre_campagne({"titre": e.get("titre_campagne", "")})
    if not cible:
        return None
    def principal(valeur):
        return recuperation.norm(re.split(r"\s+(?:ft[.]?|feat[.]?|featuring|x|&)\s+", valeur or "", flags=re.I)[0]).replace(" ", "")
    artistes = {principal(e.get("artiste")), principal(e.get("artiste_campagne"))} - {""}
    def identifier(f, titre, nature):
        if f.suffix.lower() not in medias.EXT_AUDIO:
            return titre, nature
        try:
            tags = (lire_tags or recuperation.tags_media)(f)
        except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
            return titre, "autre"
        morceau = tags.get("titre") or ""
        auteur = principal(tags.get("artiste"))
        # Les tags contradictoires ou absents ne sont pas une preuve d'identité.
        if (not recuperation.norm(morceau) or auteur not in artistes
                or recuperation.alertes_version(f.stem + " " + morceau, cible if typ in ("single", "featuring", "freestyle") else "")):
            return titre, "autre"
        if typ in ("single", "featuring", "freestyle"):
            if recuperation.norm(morceau) != recuperation.norm(cible):
                return titre, "autre"
            morceau = cible
        return morceau, "master_audio" if nature == "master_audio" else "audio"
    return identifier


def traiter(entrees: list[dict], reg: dict, suivi: dict, maximum: int = 5, telecharger=None,
            ranger=None) -> list[dict]:
    """Mode réel : récupère au plus `maximum` ressources A_RECUPERER. Ne lève jamais."""
    faits = []
    vus = set()
    for e in entrees:
        if len(faits) >= maximum:
            break
        if e["action"] != "A_RECUPERER" or e["cle"] in vus:
            continue
        vus.add(e["cle"])
        tel = telecharger or (_telecharger_partage if e["connecteur"] == "page_partage" else None)
        try:
            res = acquisition.acquerir(e["url"], artiste=e["artiste"], titre=e["nom"], type_media=e["type"],
                                       campagne=e["campagne"], origine=f"2424:{e['hote']}",
                                       autorisation="ressource fournie par la campagne 2424", reg=reg, telecharger=tel,
                                       ranger=ranger, apres=sources.apres(ranger),
                                       identifier_fichier=identificateur_audio(e))
        except Exception as ex:  # noqa: BLE001 — sécurité : une ressource ne bloque jamais les autres
            res = [{"statut": "VALIDATION_NECESSAIRE", "message": type(ex).__name__}]
        ok = any(x["statut"] in ("QUALITE_VERIFIEE", "DEJA_LA") for x in res)
        if ok and ranger and acquisition.a_reprendre(reg, e["url"], e["artiste"], e["campagne"]):
            ok = False
            res.insert(0, {"statut": "DEPOT_INCOMPLET", "message": "transfert audio en attente"})
        essai = suivi["liens"].setdefault(e["cle"], {"essais": 0})
        essai.update(statut=res[0]["statut"] if not ok else "RECUPERE",
                     raison="" if ok else acquisition.raison_sure(res[0].get("message", "")),
                     dernier=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     campagne=e["campagne"], ressource=e["ressource"])
        if not ok:
            essai["essais"] = essai.get("essais", 0) + 1
        faits.append({**e, "resultats": res})
    return faits


def ligne(e: dict) -> str:
    """Ligne de journal sans lien ni adresse complète (l'hôte seulement)."""
    return f"{e['action']:<17} {e['artiste'][:18]:<18} #{e['ressource']:<2} {e['type']:<13} {e['hote']:<22} {e['detail']}"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m musique.ressources")
    p.add_argument("--reel", action="store_true", help="récupère vraiment (après accord du propriétaire)")
    p.add_argument("--max", type=int, default=5, help="ressources récupérées au plus par passage")
    p.add_argument("--ranger", action="store_true", help="avec --reel : envoie aussi les fichiers dans les Releases privées")
    a = p.parse_args(argv)
    camp = json.loads((donnees() / "data" / "campagnes.json").read_text(encoding="utf-8"))["campagnes"]
    reg, suivi = medias.charger(), charger_suivi()
    entrees = file_attente(camp, reg, suivi)
    compte: dict[str, int] = {}
    for e in entrees:
        compte[e["action"]] = compte.get(e["action"], 0) + 1
    print(("RÉEL" if a.reel else "SIMULATION") + f" — {len(entrees)} ressource(s) : " +
          ", ".join(f"{k} {v}" for k, v in sorted(compte.items())))
    for e in entrees:
        print(" ", ligne(e))
    if not a.reel:
        print("Simulation : rien téléchargé, rien écrit.")
        return 0
    from . import suspensions
    if "ressources" in suspensions.charger(donnees() / "data"):
        print("Récupération des ressources suspendue dans Clipping Studio : rien n'est récupéré")
        return 0
    from .commun import reglages
    if a.ranger and (reglages().get("stockage") or {}).get("references_entre_releases") is True:
        activer_references(inventaire_releases())
    for f in traiter(entrees, reg, suivi, a.max, ranger=ranger_release if a.ranger else None):
        for x in f["resultats"]:
            rangé = " · rangé" if x.get("fiche") and not x["fiche"].get("a_deposer") and x.get("nouveau") else ""
            print(f"  → {x['statut']:<22} {f['artiste'][:18]} #{f['ressource']} "
                  + (medias._resume(x["fiche"]["qualite"]) + rangé if x.get("fiche") else ""))
    medias.sauver(reg)
    sauver_suivi(suivi)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
