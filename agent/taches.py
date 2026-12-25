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
from . import suivi_montage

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
        return suivi_montage.suivre(self, p)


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
                # Sans données fraîches, la campagne ou une pause peuvent manquer.
                if depot == ctx.cfg["github_donnees"]:
                    raise RuntimeError("DONNEES_INDISPONIBLES : synchronisation reportée") from None
                ctx.base.noter("Mise à jour du code indisponible", "alerte")
    # Résoudre la campagne avant d'enregistrer un import générique sous le nom brut.
    candidats = {}
    if ctx.cfg.get("chercher_sur_mac"):
        try:
            for e in besoins_locaux(ctx):
                candidats.setdefault(Path(e["chemin"]).resolve(), []).append(e)
        except Exception as exc:
            if ctx.reel:
                raise RuntimeError("RECHERCHE_INDISPONIBLE : imports reportés") from None
            ctx.base.noter(f"recherche locale indisponible ({type(exc).__name__})", "alerte")
    if ctx.reel or ctx.cfg.get("dossiers_campagnes_en_simulation"):
        try:
            res["dossiers_campagnes"] = dossiers_campagnes(ctx)
        except (OSError, ValueError) as exc:
            ctx.base.noter(f"Dossiers de campagne non préparés ({type(exc).__name__})", "alerte")
    if ctx.import_.is_dir() and not ctx.import_.is_symlink():
        for f in sorted([*ctx.import_.glob("*/*"), *ctx.import_.glob("*/*/*")]):
            if (f.is_symlink() or f.parent.is_symlink() or not f.is_file()
                    or f.suffix.lower() not in EXT or f.name.startswith(".") or f.parent.name.startswith(".")):
                continue
            fiche_camp = lire_fiche_campagne(f.parent) if f.parent.parent != ctx.import_ else None
            if f.parent.parent != ctx.import_ and (not fiche_camp or f.parent.parent.parent != ctx.import_):
                continue                       # sous-dossier inconnu : jamais deviné
            artiste = (f.parent.parent if fiche_camp else f.parent).name.lower()
            pistes = candidats.pop(f.resolve(), [])
            if fiche_camp and not pistes:
                # dossier de campagne créé par le programme : le fichier est rattaché à SA campagne, sans question
                titres = fiche_camp.get("morceaux_manquants") or []
                pistes = [{"artiste": artiste, "titre": titres[0] if len(titres) == 1 else "",
                           "campagne_id": fiche_camp.get("id", "")}]
            if not pistes and any(
                Path(rep).expanduser().resolve() in f.resolve().parents
                for liste in ctx.cfg.get("bibliotheques_autorisees", {}).values() if isinstance(liste, list)
                for rep in liste if isinstance(rep, str) and Path(rep).expanduser().is_absolute()
            ):
                continue  # Aucun import générique après rejet dans une banque contrôlée.
            if len(pistes) > 1 or (pistes and pistes[0]["artiste"] != artiste):
                ctx.base.noter("Import ambigu : vérifier le dossier artiste et le titre", "alerte")
                continue
            try:
                sha = empreinte_fichier(f)
            except OSError:
                ctx.base.noter("Import illisible : reprise à la prochaine synchro", "alerte")
                continue
            params = {"chemin": str(f), "artiste": artiste, "sha256": sha}
            if pistes:
                params.update(campagne_id=pistes[0].get("campagne_id", ""))
                if pistes[0].get("titre"):
                    params["titre"] = pistes[0]["titre"]
            cle = ("import:" if ctx.reel else "simulation:import:") + sha
            if (ctx.base.ajouter("importer", cle, params)
                    or (ctx.reel and ctx.base.actualiser_source(cle, params, "importer"))):
                res["import"] += 1
    for fichier, pistes in candidats.items():
        if len(pistes) != 1 or res.setdefault("locaux", 0) >= ctx.cfg.get("max_par_synchro", 5):
            continue
        e = pistes[0]
        try:
            sha = empreinte_fichier(fichier)
        except OSError:
            continue
        cle = f"local:{e['artiste']}:{e['titre']}:{sha}"
        params = dict(e, sha256=sha)
        if (ctx.base.ajouter("local", cle if ctx.reel else "simulation:" + cle, params)
                or (ctx.reel and ctx.base.actualiser_source(cle, params))):
            res["locaux"] += 1
    if ctx.cfg.get("recuperer_ressources"):
        from musique import medias, ressources
        camp = json.loads((ctx.donnees / "data" / "campagnes.json").read_text(encoding="utf-8"))["campagnes"]
        for e in ressources.file_attente(camp, medias.charger(ctx.medias), ressources.charger_suivi()):
            if e["action"] == "A_RECUPERER" and res["ressources"] < ctx.cfg.get("max_par_synchro", 5):
                if ctx.base.ajouter("ressource", f"ressource:{e['cle']}:{datetime.now(timezone.utc):%Y%m%d%H}", e):
                    res["ressources"] += 1
    if ctx.reel and ctx.cfg.get("dossier_import"):
        try:
            from . import clips_2424
            clips_2424.synchroniser(ctx)
        except Exception as exc:
            ctx.base.noter(f"Bibliothèque 2424 indisponible ({type(exc).__name__})", "alerte")
    ctx.base.ecrire_etat("derniere_synchro", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return res


FICHE_CAMPAGNE = ".campagne.json"


def lire_fiche_campagne(dossier: Path) -> dict | None:
    f = dossier / FICHE_CAMPAGNE
    if f.is_symlink() or not f.is_file():
        return None
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get("id") else None


def dossiers_campagnes(ctx: Contexte) -> int:
    """Un dossier par artiste et par campagne qui attend une ressource (a-importer/<artiste>/<campagne>/), avec une
    petite fiche (.campagne.json : identifiant, morceaux manquants). Un fichier posé dedans est repris tout seul à la
    synchro suivante (30 min), rattaché à la bonne campagne. Rien n'est jamais supprimé."""
    from musique import production
    etat_f = ctx.donnees / "data" / "agence.json"
    if not etat_f.exists():
        return 0
    etat = json.loads(etat_f.read_text(encoding="utf-8"))
    camp = json.loads((ctx.donnees / "data" / "campagnes.json").read_text(encoding="utf-8"))["campagnes"]
    n = 0
    for d in etat.get("demandes_en_attente") or []:
        cid = d.get("campagne")
        cle = (d.get("dossier") or "").rstrip("/").split("/")[-2:-1]
        if not cid or cid not in camp or not cle or not re.fullmatch(r"[a-z0-9_-]+", cle[0]):
            continue
        rep = ctx.import_ / cle[0] / production.slug(camp[cid].get("titre") or cid)
        rep.mkdir(parents=True, exist_ok=True)
        fiche = {"id": cid, "titre": camp[cid].get("titre", ""), "morceaux_manquants": d.get("audio") or [],
                 "images_manquantes": d.get("images") or []}
        f = rep / FICHE_CAMPAGNE
        if lire_fiche_campagne(rep) != fiche:
            f.write_text(json.dumps(fiche, ensure_ascii=False, indent=2), encoding="utf-8")
            n += 1
    return n


def besoins_locaux(ctx: Contexte, dossiers=None) -> list[dict]:
    """Morceaux des campagnes actives dont on n'a PAS le son, mais dont un fichier existe déjà sur le Mac
    (clip ou son téléchargé avant) : on le copie (l'original ne bouge pas), le moteur en tire le son."""
    from datetime import date

    from musique import agence, medias, recuperation, strategie
    camp = json.loads((ctx.donnees / "data" / "campagnes.json").read_text(encoding="utf-8"))["campagnes"]
    cfg = json.loads((ctx.donnees / "config" / "reglages.json").read_text(encoding="utf-8"))
    artistes = {a["cle"]: a for a in cfg.get("artistes", []) if a.get("accord") is True}
    registre = medias.charger(ctx.donnees / "data" / "medias.json")
    assets = agence.releases_assets()
    sons = [n for t in ("sons", "entrees") for n in assets.get(t, [])]
    crit = agence.regl(cfg)["criteres"]
    maintenant = datetime.now(timezone.utc)
    out, vus = [], set()
    racines = recuperation.DOSSIERS_MAC if dossiers is None else dossiers
    inventaire, cache = None, {}
    from . import bibliotheques
    # Une piste écartée dans une banque contrôlée ne doit pas revenir par le scan général.
    protegees = {Path(rep).expanduser().resolve()
                 for liste in getattr(ctx, "cfg", {}).get("bibliotheques_autorisees", {}).values()
                 if isinstance(liste, list) for rep in liste
                 if isinstance(rep, str) and Path(rep).expanduser().is_absolute()
                 and Path(rep).expanduser() != Path("/")}
    for cid, c in camp.items():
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
            # Les masters importés portent une empreinte et non le titre du morceau.
            # Une fiche seule ne suffit pas si le fichier a disparu de la Release.
            if (agence.audio_campagne(registre, cid, a["cle"], m["titre"], assets.get("sons", []))
                    or agence.trouver_son(sons, a["cle"], m["titre"])
                    or (a["cle"], m["titre"]) in vus):
                continue
            vus.add((a["cle"], m["titre"]))
            single = strategie.type_campagne(c)["type"] in ("single", "featuring", "freestyle")
            pistes = bibliotheques.chercher(getattr(ctx, "cfg", {}), a["cle"], a.get("nom", a["cle"]),
                                            m["titre"], c, m, cache, single=single,
                                            base_locale=getattr(ctx, "base", None))
            if pistes:
                nb += 1
                out.append({**pistes[0], "artiste": a["cle"], "titre": m["titre"],
                            "campagne": c.get("titre", ""), "campagne_id": cid})
                continue
            if inventaire is None:
                dossier = getattr(ctx, "import_", None)
                inventaire = ([(f, True) for f, _ in recuperation.index_mac([dossier])]
                              if dossier and dossiers is None else [])
                existants = {f for f, _ in inventaire}
                inventaire.extend((f, b) for f, b in recuperation.index_mac(racines) if f not in existants)
                if protegees:
                    inventaire = [(f,b) for f,b in inventaire if not protegees.intersection(f.resolve().parents)]
            trouves = recuperation.depuis_mac(racines, a["cle"], a.get("nom", a["cle"]),
                                              m["titre"], inventaire=inventaire, cache=cache,
                                              isrc=m.get("isrc") or (c.get("isrc") if single else ""))
            bons = [x for x in trouves if not x["alertes"] and not recuperation.extrait(x["info"], None)]
            if bons:
                nb += 1
                out.append({"chemin": bons[0]["chemin"], "artiste": a["cle"], "titre": m["titre"],
                            "campagne": c.get("titre", ""), "campagne_id": cid})
    return out


def _source_locale(f, p, reg, ranger):
    """Refuse une substitution entre l'inventaire et le traitement. Reprend les dépôts incomplets."""
    from musique import medias
    if f.is_symlink() or not f.is_file():
        raise RuntimeError("SOURCE_MANQUANTE : fichier local indisponible")
    sha = empreinte_fichier(f)
    if p.get("sha256", sha) != sha:
        raise RuntimeError("SOURCE_MANQUANTE : contenu changé, nouvelle détection requise")
    fiche = medias.deja_la(reg, sha256=sha)
    if fiche and fiche.get("artiste") != p["artiste"]:
        raise RuntimeError("VALIDATION_NECESSAIRE : fichier déjà attribué à un autre artiste")
    if fiche and fiche.get("statut") == "VALIDATION_NECESSAIRE":
        raise RuntimeError("VALIDATION_NECESSAIRE : contrôle qualité en attente")
    if fiche and fiche.get("a_deposer"):
        attente = fiche["a_deposer"]
        if (fiche.get("statut") != "QUALITE_VERIFIEE" or not fiche.get("qualite", {}).get("ok")
                or attente.get("release") not in ("sons", "entrees", "banque-" + p["artiste"])):
            raise RuntimeError("VALIDATION_NECESSAIRE : dépôt non vérifié")
        nom = attente["nom"]
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", nom) or Path(nom).suffix.lower() != f.suffix.lower():
            raise RuntimeError("VALIDATION_NECESSAIRE : nom de dépôt invalide")
        with tempfile.TemporaryDirectory() as d:
            copie = Path(d) / nom
            shutil.copy2(f, copie)
            if empreinte_fichier(copie) != sha:
                raise RuntimeError("SOURCE_MANQUANTE : copie modifiée")
            emplacement = ranger(copie, attente["release"], p["artiste"])
            if not emplacement or not emplacement.startswith("release:"):
                raise RuntimeError("Envoi non confirmé")
        medias._ajouter_unique(fiche.setdefault("emplacements", []), emplacement)
        medias._ajouter_unique(fiche.setdefault("campagnes", []), p.get("campagne_id"))
        fiche.pop("a_deposer")
        return [{"statut": fiche["statut"], "fiche": fiche, "nouveau": False, "repris": True}]
    return None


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
        shutil.copy2(f, cible)
        if p.get("sha256") and empreinte_fichier(cible) != p["sha256"]:
            raise RuntimeError("SOURCE_MANQUANTE : contenu changé pendant la copie")
        return [cible]

    res = _source_locale(f, p, reg, ctx.ranger or ctx.ranger_release)
    if res is None:
        res = acquisition.acquerir(f"local:{p['artiste']}/{p.get('sha256') or empreinte_fichier(f)}",
                               campagne=p.get("campagne_id", ""), artiste=p["artiste"], titre=p["titre"],
                               type_media="audio" if f.suffix.lower() in medias.EXT_AUDIO else "clip_officiel",
                               origine="mac-local",
                               autorisation="fichier déjà présent sur le Mac du propriétaire (artiste avec accord)",
                               reg=reg, telecharger=copier, ranger=ctx.ranger or ctx.ranger_release,
                               apres=ctx.apres(ctx.ranger or ctx.ranger_release))
    medias.sauver(reg, ctx.medias)
    if not any(x["statut"] in ("QUALITE_VERIFIEE", "DEJA_LA") for x in res):
        raise RuntimeError(f"{res[0]['statut']} : {res[0].get('message', '')[:150]}")
    if any(x.get("fiche", {}).get("a_deposer") or not x.get("fiche", {}).get("emplacements") for x in res):
        raise RuntimeError("Envoi non confirmé : reprise nécessaire")
    return _apres_acquisition(ctx, res, f"fichier du Mac {p['artiste']} {p['titre']}")


def strategie_norm(t: str) -> str:
    from musique import strategie
    return strategie.norm(t)


def _apres_acquisition(ctx: Contexte, res: list[dict], message: str) -> dict:
    nouveaux = [x for x in res if (x.get("nouveau") or x.get("repris")) and x.get("fiche")]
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
        if p.get("titre"):
            slug = re.sub(r"[^a-z0-9]+", "-", strategie_norm(p["titre"])).strip("-")
            if not slug or not re.fullmatch(r"[a-z0-9_-]+", p["artiste"]):
                raise RuntimeError("Titre ou artiste invalide")
            cible = dossier / f"{p['artiste']}_{slug}{f.suffix.lower()}"
        shutil.copy2(f, cible)
        if p.get("sha256") and empreinte_fichier(cible) != p["sha256"]:
            raise RuntimeError("SOURCE_MANQUANTE : contenu changé pendant la copie")
        return [cible]

    res = _source_locale(f, p, reg, ctx.ranger or ctx.ranger_release)
    if res is None:
        res = acquisition.acquerir(f"import:{p['artiste']}/{p.get('sha256') or empreinte_fichier(f)}",
                               campagne=p.get("campagne_id", ""), artiste=p["artiste"], titre=p.get("titre") or f.stem,
                               type_media=p.get("type") or ("audio" if f.suffix.lower() in medias.EXT_AUDIO else "autre"), origine="import-mac",
                               autorisation="fichier fourni par l'artiste / le label (dossier d'import)",
                               reg=reg, telecharger=copier, ranger=ctx.ranger or ctx.ranger_release,
                               apres=ctx.apres(ctx.ranger or ctx.ranger_release))
    medias.sauver(reg, ctx.medias)
    if not any(x["statut"] in ("QUALITE_VERIFIEE", "DEJA_LA") for x in res):
        raise RuntimeError(f"{res[0]['statut']} : {res[0].get('message', '')[:150]}")
    if any(x.get("fiche", {}).get("a_deposer") or not x.get("fiche", {}).get("emplacements") for x in res):
        raise RuntimeError("ACCES_REFUSE : envoi dans les Releases raté, réessai plus tard")
    resultat = _apres_acquisition(ctx, res, f"import {p['artiste']}")
    fait = ctx.import_.parent / "importes" / p["artiste"]
    fait.mkdir(parents=True, exist_ok=True)
    destination = fait / f.name
    if destination.exists():
        destination = fait / (f.stem + "-" + empreinte_fichier(f)[:12] + f.suffix)
    if destination.exists() or (p.get("sha256") and empreinte_fichier(f) != p["sha256"]):
        raise RuntimeError("Archivage en attente : conflit de fichier")
    shutil.move(str(f), destination)                       # rangé : ne sera plus jamais réimporté
    return resultat


def ressource(ctx: Contexte, p: dict) -> dict:
    if not ctx.reel:
        return {"simulation": f"récupérerait {p['artiste']} #{p['ressource']} ({p['hote']})"}
    from musique import medias, ressources
    from . import navigateur
    reg, suivi = medias.charger(ctx.medias), ressources.charger_suivi()
    # La file SQLite peut être plus ancienne que la dernière synchronisation.
    campagnes = json.loads((ctx.donnees / "data" / "campagnes.json").read_text(encoding="utf-8"))["campagnes"]
    candidats = [e for e in ressources.file_attente(campagnes, reg, suivi)
                  if e["campagne"] == p["campagne"] and e["cle"] == p["cle"]
                  and e["artiste"] == p["artiste"] and e["type"] == p["type"]]
    if not candidats:
        return {"statuts": ["RESSOURCE_RETIREE"]}
    p = candidats[0]
    if p["action"] != "A_RECUPERER":
        return {"statuts": [p["action"]]}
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
DEFINITIFS = ("LIEN_EXPIRE", "SOURCE_MANQUANTE", "ENVOI_INCERTAIN", "MONTAGE_ECHOUE", "PASSAGE_INCOHERENT")


def executer(ctx: Contexte, tache: dict) -> str:
    """Exécute UNE tâche ; ne lève jamais. Retourne le nouveau statut."""
    p = json.loads(tache["params"])
    try:
        if tache["type"] == "monter":
            p["_tache"] = tache["id"]
        resultat = GESTIONNAIRES[tache["type"]](ctx, p)
    except suivi_montage.EnCours:
        suivi_montage.reporter(ctx.base, tache["id"])
        return "attente"
    except Exception as e:  # noqa: BLE001 — une tâche ratée ne bloque pas les autres
        msg = re.sub(r"https?://\S+", "<lien>", f"{e}")[:300] or type(e).__name__
        statut = ctx.base.echouer(tache["id"], msg, ctx.cfg.get("essais_max", 3),
                                  definitif=msg.split(" ", 1)[0] in DEFINITIFS)
        ctx.base.noter(f"{tache['type']} #{tache['id']} : {msg}", "erreur")
        return statut
    ctx.base.finir(tache["id"], resultat)
    ctx.base.noter(f"{tache['type']} #{tache['id']} : faite")
    return "faite"
