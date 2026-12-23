"""Les tâches de l'agent. Chaque tâche RÉUTILISE un module existant du programme ; un échec est noté et
réessayé plus tard (3 fois au plus) sans jamais bloquer les autres tâches.

Types : synchroniser · importer (dossier local) · ressource (lien d'une campagne 2424) · indexer (banque) ·
monter (montage via outils/produire.py) · salle (vidéo prête : la salle de projection est mise à jour à la
prochaine synchro faite par Claude — l'agent n'a pas accès aux outils de la salle).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from .base import Base

EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".wav", ".flac", ".mp3", ".m4a", ".aac", ".aiff", ".aif"}


class Contexte:
    """Ce dont les tâches ont besoin. En mode « reel », les actions sont les vraies ; les tests remplacent
    ranger / lancer_* / sauver_donnees par des faux."""

    def __init__(self, cfg: dict, base: Base):
        self.cfg, self.base = cfg, base
        self.reel = cfg.get("mode") == "reel"
        self.code = Path(cfg["depot_code"]).expanduser()
        self.donnees = Path(cfg["depot_donnees"]).expanduser()
        self.import_ = Path(cfg["dossier_import"]).expanduser()
        self.medias = self.donnees / "data" / "medias.json"   # chemin explicite (indépendant de l'ordre des imports)
        os.environ["DONNEES"] = str(self.donnees)          # avant d'importer les modules musique
        if str(self.code) not in sys.path:
            sys.path.insert(0, str(self.code))
        self.ranger = None
        self.lancer_indexation = self._indexer_cloud
        self.lancer_montage = self._monter
        self.sauver_donnees = self._sauver_donnees

    # --- vraies actions --------------------------------------------------------------------------------
    def gh(self, *args: str) -> str:
        return subprocess.run(["gh", *args], capture_output=True, text=True, check=True, timeout=600).stdout

    def git(self, depot: Path, *args: str) -> str:
        return subprocess.run(["git", "-C", str(depot), *args], capture_output=True, text=True, check=True,
                              timeout=300).stdout

    def ranger_release(self, fichier: Path, release: str, artiste: str) -> str:
        from musique import ressources
        os.environ.setdefault("GH_REPO", "humanabconsulting-bit/clipping-musique-donnees")
        return ressources.ranger_release(fichier, release, artiste)

    def _indexer_cloud(self, banque: str) -> str:
        self.gh("workflow", "run", "banque.yml", "-R", "humanabconsulting-bit/clipping-musique", "--ref", "main",
                "-f", "action=indexer", "-f", f"banque={banque}")
        return f"indexation de {banque} lancée (workflow Banque)"

    def _monter(self, p: dict) -> dict:
        cmd = [sys.executable, str(self.code / "outils" / "produire.py"), "monter", "--mode", p.get("mode", "son"),
               "--source", p["source"], "--artiste", p["artiste"], "--titre", p.get("titre", ""),
               "--duree", p.get("duree", "30-45")]
        if p.get("passage"):
            cmd += ["--passage", p["passage"]]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=7200, env=os.environ | {"DONNEES": str(self.donnees)})
        if r.returncode != 0:
            raise RuntimeError(f"montage raté ({(r.stderr or r.stdout).strip()[-200:]})")
        codes = sorted(set(re.findall(r"\bM\d{4}\b", r.stdout)))
        return {"codes": codes, "resume": r.stdout.strip().splitlines()[-8:]}

    def _sauver_donnees(self, message: str) -> None:
        d = self.donnees
        self.git(d, "add", "data/medias.json", "data/acquisitions.json")
        if subprocess.run(["git", "-C", str(d), "diff", "--cached", "--quiet"]).returncode == 0:
            return
        self.git(d, "commit", "-q", "-m", f"Agent Mac : {message}")
        try:
            self.git(d, "pull", "-q", "--rebase")
        except subprocess.CalledProcessError:
            subprocess.run(["git", "-C", str(d), "rebase", "--abort"], capture_output=True)
            raise RuntimeError("conflit avec le cloud sur le registre : réessai plus tard")
        self.git(d, "push", "-q")


def empreinte_fichier(f: Path) -> str:
    h = hashlib.sha256()
    with open(f, "rb") as x:
        for bloc in iter(lambda: x.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


# ------------------------------------------------------------------------------------------------------
def synchroniser(ctx: Contexte, p: dict) -> dict:
    """Met à jour les dépôts, puis crée les tâches : fichiers déposés dans le dossier d'import, ressources des
    campagnes (si confié au Mac). Une tâche déjà connue n'est jamais recréée (clé unique)."""
    res = {"import": 0, "ressources": 0}
    if ctx.reel:
        for d in (ctx.code, ctx.donnees):
            try:
                ctx.git(d, "pull", "-q", "--rebase")
            except subprocess.CalledProcessError as e:
                ctx.base.noter(f"synchro : {d.name} non mis à jour ({e.returncode})", "alerte")
    # dossier d'import : <dossier_import>/<artiste>/<fichier>
    if ctx.import_.exists():
        for f in sorted(ctx.import_.glob("*/*")):
            if f.is_file() and f.suffix.lower() in EXT and not f.name.startswith("."):
                cle = f"import:{empreinte_fichier(f)}"
                if ctx.base.ajouter("importer", cle, {"chemin": str(f), "artiste": f.parent.name.lower()}):
                    res["import"] += 1
    if ctx.cfg.get("recuperer_ressources"):
        from musique import medias, ressources
        camp = json.loads((ctx.donnees / "data" / "campagnes.json").read_text(encoding="utf-8"))["campagnes"]
        for e in ressources.file_attente(camp, medias.charger(ctx.medias), ressources.charger_suivi()):
            if e["action"] == "A_RECUPERER" and res["ressources"] < ctx.cfg.get("max_par_synchro", 5):
                if ctx.base.ajouter("ressource", f"ressource:{e['cle']}:{datetime.now(timezone.utc):%Y%m%d%H}", e):
                    res["ressources"] += 1
    ctx.base.ecrire_etat("derniere_synchro", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return res


def _apres_acquisition(ctx: Contexte, res: list[dict], message: str) -> dict:
    nouveaux = [x for x in res if x.get("nouveau") and x.get("fiche")]
    banques = sorted({e.split(":", 1)[1].split("/")[0] for x in nouveaux for e in x["fiche"].get("emplacements", [])})
    for b in banques:
        if b.startswith("banque-"):
            ctx.base.ajouter("indexer", f"indexer:{b}:{datetime.now(timezone.utc):%Y%m%d%H%M}", {"banque": b})
    ctx.sauver_donnees(message)
    return {"statuts": [x["statut"] for x in res],
            "fiches": [x["fiche"]["id"] for x in res if x.get("fiche")],
            "emplacements": [e for x in nouveaux for e in x["fiche"].get("emplacements", [])],
            "qualite": [_resume(x["fiche"]) for x in nouveaux]}


def _resume(fiche: dict) -> str:
    from musique import medias
    try:
        return medias._resume(fiche["qualite"])
    except Exception:  # noqa: BLE001
        return ""


def importer(ctx: Contexte, p: dict) -> dict:
    """Fichier fourni par un artiste / label et déposé dans le dossier d'import du Mac."""
    f = Path(p["chemin"])
    if not f.exists():
        raise RuntimeError("SOURCE_MANQUANTE : fichier retiré du dossier d'import")
    if not ctx.reel:
        return {"simulation": f"importerait {f.name} ({f.stat().st_size / 1e6:.1f} Mo) pour {p['artiste']}"}
    from musique import acquisition, medias
    reg = medias.charger(ctx.medias)

    def copier(_source, dossier: Path) -> list[Path]:
        cible = dossier / f.name
        shutil.copy2(f, cible)
        return [cible]

    res = acquisition.acquerir(f"import:{p['artiste']}/{f.name}", artiste=p["artiste"], titre=f.stem,
                               type_media=p.get("type", "autre"), origine="import-mac",
                               autorisation="fichier fourni par l'artiste / le label (dossier d'import)",
                               reg=reg, telecharger=copier, ranger=ctx.ranger or ctx.ranger_release)
    medias.sauver(reg, ctx.medias)
    if not any(x["statut"] in ("QUALITE_VERIFIEE", "DEJA_LA") for x in res):
        raise RuntimeError(f"{res[0]['statut']} : {res[0].get('message', '')[:150]}")
    if any(x.get("fiche", {}).get("a_deposer") for x in res):
        raise RuntimeError("ACCES_REFUSE : envoi dans les Releases raté, réessai plus tard")
    fait = ctx.import_.parent / "importes" / p["artiste"]
    fait.mkdir(parents=True, exist_ok=True)
    shutil.move(str(f), fait / f.name)                       # rangé : ne sera plus jamais réimporté
    return _apres_acquisition(ctx, res, f"import {p['artiste']}")


def ressource(ctx: Contexte, p: dict) -> dict:
    if not ctx.reel:
        return {"simulation": f"récupérerait {p['artiste']} #{p['ressource']} ({p['hote']})"}
    from musique import medias, ressources
    from . import navigateur
    reg, suivi = medias.charger(ctx.medias), ressources.charger_suivi()
    tel = navigateur.telecharger if p.get("connecteur") == "page_partage" else None
    faits = ressources.traiter([p], reg, suivi, 1, telecharger=tel, ranger=ctx.ranger or ctx.ranger_release)
    medias.sauver(reg, ctx.medias)
    ressources.sauver_suivi(suivi)
    res = faits[0]["resultats"] if faits else [{"statut": "DEJA_LA"}]
    out = _apres_acquisition(ctx, res, f"ressource {p['artiste']} #{p['ressource']}")
    if not any(s in ("QUALITE_VERIFIEE", "DEJA_LA") for s in out["statuts"]):
        statut = out["statuts"][0]
        raise RuntimeError(f"{statut} : voir data/acquisitions.json")
    return out


def indexer(ctx: Contexte, p: dict) -> dict:
    if not ctx.reel:
        return {"simulation": f"indexerait {p['banque']}"}
    return {"message": ctx.lancer_indexation(p["banque"])}


def monter(ctx: Contexte, p: dict) -> dict:
    if not ctx.reel:
        return {"simulation": f"monterait {p['source']} ({p['artiste']})"}
    out = ctx.lancer_montage(p)
    for code in out.get("codes", []):
        ctx.base.ajouter("salle", f"salle:{code}", {"code": code})
    return out


def salle(ctx: Contexte, p: dict) -> dict:
    """La salle de projection est un Artifact : seul Claude peut y écrire. La vidéo est déjà dans les Releases et
    dans data/clips.json ; elle apparaîtra dans la salle à la prochaine synchro faite par Claude."""
    return {"message": f"{p['code']} prête : à afficher dans la salle à la prochaine synchro (Claude)"}


GESTIONNAIRES = {"synchroniser": synchroniser, "importer": importer, "ressource": ressource,
                 "indexer": indexer, "monter": monter, "salle": salle}
DEFINITIFS = ("LIEN_EXPIRE", "SOURCE_MANQUANTE")


def executer(ctx: Contexte, tache: dict) -> str:
    """Exécute UNE tâche ; ne lève jamais. Retourne le nouveau statut."""
    p = json.loads(tache["params"])
    try:
        resultat = GESTIONNAIRES[tache["type"]](ctx, p)
    except Exception as e:  # noqa: BLE001 — une tâche ratée ne bloque pas les autres
        msg = re.sub(r"https?://\S+", "<lien>", f"{e}")[:300] or type(e).__name__
        statut = ctx.base.echouer(tache["id"], msg, ctx.cfg.get("essais_max", 3),
                                  definitif=msg.split(" ", 1)[0] in DEFINITIFS)
        ctx.base.noter(f"{tache['type']} #{tache['id']} : {msg}", "erreur")
        return statut
    ctx.base.finir(tache["id"], resultat)
    ctx.base.noter(f"{tache['type']} #{tache['id']} : faite")
    return "faite"
