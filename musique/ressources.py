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
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from . import acquisition, sources, medias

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
    brut = (c.get("artiste_ou_streamer") or "inconnu").lower()
    return re.sub(r"[^a-z0-9]+", "-", brut.split(" ft")[0].split(" feat")[0].split(" &")[0]).strip("-") or "inconnu"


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
                 "date_fin": c.get("date_fin") or "9999"}
            deja = medias.deja_la(reg, url=url)
            essai = suivi["liens"].get(cle, {})
            if deja:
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


def ranger_release(fichier: Path, release: str, artiste: str) -> str:
    """Envoie le fichier dans la Release privée prévue (banque-<artiste>, sons…) ; si ce dossier n'existe pas
    encore, dans « entrees » (aucun dossier n'est créé automatiquement). Retourne « release:TAG/NOM »."""
    import subprocess
    from . import deposer
    if subprocess.run(["gh", "release", "view", release], capture_output=True).returncode != 0:
        release = "entrees"
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):   # deposer() affiche les noms de fichiers : pas dans le journal public
        noms = deposer.deposer([fichier], release, artiste)
    if not noms:
        raise RuntimeError("envoi refusé")
    return f"release:{release}/{noms[0]}"


def traiter(entrees: list[dict], reg: dict, suivi: dict, maximum: int = 5, telecharger=None,
            ranger=None) -> list[dict]:
    """Mode réel : récupère au plus `maximum` ressources A_RECUPERER. Ne lève jamais."""
    faits = []
    for e in [x for x in entrees if x["action"] == "A_RECUPERER"][:maximum]:
        tel = telecharger or (_telecharger_partage if e["connecteur"] == "page_partage" else None)
        try:
            res = acquisition.acquerir(e["url"], artiste=e["artiste"], titre=e["nom"], type_media=e["type"],
                                       campagne=e["campagne"], origine=f"2424:{e['hote']}",
                                       autorisation="ressource fournie par la campagne 2424", reg=reg, telecharger=tel,
                                       ranger=ranger, apres=sources.apres(ranger))
        except Exception as ex:  # noqa: BLE001 — sécurité : une ressource ne bloque jamais les autres
            res = [{"statut": "VALIDATION_NECESSAIRE", "message": type(ex).__name__}]
        ok = any(x["statut"] in ("QUALITE_VERIFIEE", "DEJA_LA") for x in res)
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
