"""Les tâches de l'agent. Chaque tâche RÉUTILISE un module existant du programme ; un échec est noté et
réessayé plus tard (3 fois au plus) sans jamais bloquer les autres tâches.

Types : synchroniser · importer (dossier local) · ressource (lien d'une campagne 2424) · indexer (banque) ·
monter (montage via outils/produire.py) · salle (vidéo prête : la salle de projection est mise à jour à la
prochaine synchro faite par Claude — l'agent n'a pas accès aux outils de la salle).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .base import Base

# fichiers du registre que l'agent peut écrire dans le dépôt de données (rien d'autre)
FICHIERS_DONNEES = ("data/medias.json", "data/acquisitions.json", "data/commandes.json")
# Fichiers que le Mac peut CRÉER sur GitHub s'ils n'y existent pas encore (ordres du centre de contrôle).
CREABLES = ("data/commandes.json",)
ABSENT = "absent"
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
        self.cfg.setdefault("github_code", "humanabconsulting-bit/clipping-musique")
        self.cfg.setdefault("github_donnees", "humanabconsulting-bit/clipping-musique-donnees")
        self.lancer_montage = self._monter
        self.apres = lambda ranger: __import__("musique.sources", fromlist=["x"]).apres(ranger)
        self.sauver_donnees = self._sauver_donnees

    # --- vraies actions (sans git : tout passe par gh, déjà connecté sur le Mac) ----------------------
    def gh(self, *args: str, entree: str | None = None) -> str:
        return subprocess.run(["gh", *args], capture_output=True, text=True, check=True, timeout=600,
                              input=entree).stdout

    def gh_octets(self, *args: str) -> bytes:
        return subprocess.run(["gh", *args], capture_output=True, check=True, timeout=900).stdout

    def mettre_a_jour(self, dossier: Path, depot: str) -> bool:
        """Remplace le dossier par la dernière version du dépôt (archive GitHub). Les fichiers du registre
        modifiés ici et pas encore envoyés sont gardés. Retourne False si rien n'a changé.
        Refuse un dossier qui contient .git (copie de développeur : on ne l'écrase jamais)."""
        if (dossier / ".git").exists():
            raise RuntimeError(f"{dossier.name} est une copie git : mise à jour automatique refusée")
        sha = self.gh("api", f"repos/{depot}/commits/main", "--jq", ".sha").strip()
        if sha and sha == self.base.lire_etat(f"version:{depot}") and dossier.exists():
            return False
        garder = {f: (dossier / f).read_bytes() for f in FICHIERS_DONNEES if self.a_envoyer(dossier, f)}
        archive = self.gh_octets("api", f"repos/{depot}/tarball/{sha or 'main'}")
        dossier.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(dir=dossier.parent, prefix=".maj-"))
        try:
            arc = tmp / "a.tgz"
            arc.write_bytes(archive)
            with tarfile.open(arc) as t:
                t.extractall(tmp / "x", filter="data")
            neuf = next((tmp / "x").iterdir())
            for f in FICHIERS_DONNEES:                          # version de référence (ce qui est sur GitHub)
                if (neuf / f).exists():
                    self.base.ecrire_etat(f"blob:{depot}:{f}", blob_sha((neuf / f).read_bytes()))
                elif f in CREABLES and depot == self.cfg.get("github_donnees"):
                    self.base.ecrire_etat(f"blob:{depot}:{f}", ABSENT)   # pas encore sur GitHub : création permise
            for f, contenu in garder.items():
                (neuf / f).write_bytes(contenu)
            if dossier.exists():
                dossier.rename(tmp / "ancien")
            neuf.rename(dossier)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.base.ecrire_etat(f"version:{depot}", sha)
        return True

    def a_envoyer(self, dossier: Path, f: str) -> bool:
        """Vrai si le fichier a été changé ici depuis la dernière version reçue de GitHub (sans version de
        référence connue : jamais envoyé, pour ne pas écraser le cloud avec une copie ancienne)."""
        p = dossier / f
        ref = self.base.lire_etat(f"blob:{self.cfg.get('github_donnees', '')}:{f}") or (ABSENT if f in CREABLES else "")
        return bool(ref) and p.exists() and dossier == self.donnees and blob_sha(p.read_bytes()) != ref

    def _sauver_donnees(self, message: str) -> None:
        """Envoie le registre par l'API GitHub, avec la version de référence : si le cloud l'a changé
        entre-temps, GitHub refuse (rien n'est écrasé) et la tâche est réessayée après la synchro."""
        depot = self.cfg["github_donnees"]
        for f in FICHIERS_DONNEES:
            if not self.a_envoyer(self.donnees, f):
                continue
            contenu = (self.donnees / f).read_bytes()
            ref = self.base.lire_etat(f"blob:{depot}:{f}") or ABSENT   # a_envoyer : seul un CREABLE arrive sans réf.
            corps = {"message": f"Agent Mac : {message}", "content": base64.b64encode(contenu).decode(), "branch": "main"}
            if ref != ABSENT:
                corps["sha"] = ref       # sans sha : création seulement (GitHub refuse si le fichier existe déjà)
            try:
                r = self.gh("api", "-X", "PUT", f"repos/{depot}/contents/{f}", "--input", "-",
                            "--jq", ".content.sha", entree=json.dumps(corps))
            except subprocess.CalledProcessError as e:
                if re.search(r"\b(409|422)\b|does not match", (e.stderr or "") + (e.stdout or "")):
                    raise RuntimeError(f"conflit avec le cloud sur {f} : gardé ici, réessai après la synchro")
                raise RuntimeError(f"envoi de {f} raté : réessai plus tard")
            self.base.ecrire_etat(f"blob:{depot}:{f}", r.strip())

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


def blob_sha(contenu: bytes) -> str:
    """Empreinte d'un fichier telle que GitHub la calcule (sha d'un « blob » git)."""
    return hashlib.sha1(b"blob %d\0" % len(contenu) + contenu).hexdigest()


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
        for d, depot in ((ctx.code, ctx.cfg["github_code"]), (ctx.donnees, ctx.cfg["github_donnees"])):
            try:
                if ctx.mettre_a_jour(d, depot):
                    res[d.name] = "mis à jour"
            except (subprocess.CalledProcessError, OSError, tarfile.TarError, RuntimeError) as e:
                ctx.base.noter(f"synchro : {d.name} non mis à jour ({str(e)[:120] or type(e).__name__})", "alerte")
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
    if ctx.cfg.get("chercher_sur_mac"):
        try:
            for e in besoins_locaux(ctx):
                if res.setdefault("locaux", 0) < ctx.cfg.get("max_par_synchro", 5) and \
                        ctx.base.ajouter("local", f"local:{e['artiste']}:{e['titre']}:{empreinte_fichier(Path(e['chemin']))}", e):
                    res["locaux"] += 1
        except Exception as e:  # noqa: BLE001 — la recherche locale ne bloque jamais la synchro
            ctx.base.noter(f"synchro : recherche sur le Mac impossible ({type(e).__name__})", "alerte")
    ctx.base.ecrire_etat("derniere_synchro", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return res


def besoins_locaux(ctx: Contexte, dossiers=None) -> list[dict]:
    """Morceaux des campagnes actives dont on n'a PAS le son, mais dont un fichier existe déjà sur le Mac
    (clip ou son téléchargé avant) : on le copie (l'original ne bouge pas), le moteur en tire le son."""
    from datetime import date

    from musique import agence, recuperation, strategie
    camp = json.loads((ctx.donnees / "data" / "campagnes.json").read_text(encoding="utf-8"))["campagnes"]
    cfg = json.loads((ctx.donnees / "config" / "reglages.json").read_text(encoding="utf-8"))
    artistes = {a["cle"]: a for a in cfg.get("artistes", []) if a.get("accord") is True}
    assets = agence.releases_assets()
    sons = [n for t in ("sons", "entrees") for n in assets.get(t, [])]
    crit = agence.regl(cfg)["criteres"]
    maintenant = datetime.now(timezone.utc)
    out, vus = [], set()
    racines = recuperation.DOSSIERS_MAC if dossiers is None else dossiers
    inventaire, cache = None, {}
    for c in camp.values():
        if c.get("statut") in ("TERMINEE", "IGNOREE") or (c.get("date_fin") or "9")[:10] < date.today().isoformat():
            continue
        # seulement les campagnes rejointes ou qui remplissent TOUS les critères (budget ≥ 100 €, accord…)
        if agence.evaluer(c, crit, artistes, maintenant)["decision"] not in ("PRODUIRE", "PARTICIPER"):
            continue
        a = agence.trouver_artiste(c, artistes)
        if not a or strategie.type_campagne(c)["type"] in ("interview", "promo", "streamer"):
            continue                       # vidéo à monter telle quelle : pas de « son du morceau » à en tirer
        nb = 0
        for m in strategie.pistes_projet(c, a["cle"], sons, tracklist=recuperation.tracklist_deezer,
                                    resoudre=recuperation.resoudre_titre):
            if nb >= 6:
                break
            if agence.trouver_son(sons, a["cle"], m["titre"]) or (a["cle"], m["titre"]) in vus:
                continue
            vus.add((a["cle"], m["titre"]))
            if inventaire is None:
                inventaire = list(recuperation.index_mac(racines))
            trouves = recuperation.depuis_mac(racines, a["cle"], a.get("nom", a["cle"]),
                                              m["titre"], inventaire=inventaire, cache=cache)
            bons = [x for x in trouves if not x["alertes"] and not recuperation.extrait(x["info"], None)]
            if bons:
                nb += 1
                out.append({"chemin": bons[0]["chemin"], "artiste": a["cle"], "titre": m["titre"],
                            "campagne": c.get("titre", "")})
    return out


def local(ctx: Contexte, p: dict) -> dict:
    """Fichier déjà présent sur le Mac pour un morceau qui manque : copie contrôlée, son extrait, rangé."""
    f = Path(p["chemin"])
    if not f.exists():
        raise RuntimeError("SOURCE_MANQUANTE : fichier déplacé ou supprimé sur le Mac")
    nom = f"{p['artiste']}_{re.sub(r'[^a-z0-9]+', '-', strategie_norm(p['titre'])).strip('-')}{f.suffix.lower()}"
    if not ctx.reel:
        return {"simulation": f"copierait {f.name} → {nom} et en tirerait le son"}
    from musique import acquisition, medias
    reg = medias.charger(ctx.medias)

    def copier(_source, dossier: Path) -> list[Path]:
        cible = dossier / nom
        shutil.copy2(f, cible)                                 # l'original reste où il est
        return [cible]

    res = acquisition.acquerir(f"local:{p['artiste']}/{f.name}", artiste=p["artiste"], titre=p["titre"],
                               type_media="audio" if f.suffix.lower() in medias.EXT_AUDIO else "clip_officiel",
                               origine="mac-local",
                               autorisation="fichier déjà présent sur le Mac du propriétaire (artiste avec accord)",
                               reg=reg, telecharger=copier, ranger=ctx.ranger or ctx.ranger_release,
                               apres=ctx.apres(ctx.ranger or ctx.ranger_release))
    medias.sauver(reg, ctx.medias)
    if not any(x["statut"] in ("QUALITE_VERIFIEE", "DEJA_LA") for x in res):
        raise RuntimeError(f"{res[0]['statut']} : {res[0].get('message', '')[:150]}")
    return _apres_acquisition(ctx, res, f"fichier du Mac {p['artiste']} {p['titre']}")


def strategie_norm(t: str) -> str:
    from musique import strategie
    return strategie.norm(t)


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
                               reg=reg, telecharger=copier, ranger=ctx.ranger or ctx.ranger_release,
                               apres=ctx.apres(ctx.ranger or ctx.ranger_release))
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


GESTIONNAIRES = {"synchroniser": synchroniser, "importer": importer, "local": local, "ressource": ressource,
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
