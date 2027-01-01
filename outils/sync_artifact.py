"""Synchronisation entre le dépôt de données privé et la salle de projection (Artifact de Claude).

Salle : https://claude.ai/artifact/DkaXyHfxBeniePiM27KAxT
Base de données de la page :
  clips/<id>        fiche d'une vidéo (écrite par Claude) + video_asset / affiche_asset (aperçus 720p stockés dans la page)
  decisions/<id>    décision du propriétaire (écrite par la page) : statut approuve|rejete|attente, raisons, commentaire, maj
  etat/resume       artistes, chaînes, banques, règles, créneaux déjà programmés, date de synchro

Étapes (faites par Claude) :
  1. ArtifactData list decisions   (out_dir=<D>/actuel)          → décisions prises dans la page
  2. python3 outils/sync_artifact.py rapatrier <D>               → data/decisions.json (dépôt de données)
  3. python3 outils/sync_artifact.py apercus <D>                 → aperçus 720p des vidéos pas encore dans la page
     puis Artifact publish asset:true file_paths=<D>/apercus/*   et noter les ids dans data/assets_artifact.json
     (python3 outils/sync_artifact.py assets <D> <résultat collé dans <D>/assets.txt>)
  4. python3 outils/sync_artifact.py ecritures <D>               → <D>/ecritures.json (pour ArtifactData batch, par 50)
  0. list_assets (limit 1) → usage.bytes / usage.max_bytes
     python3 outils/sync_artifact.py stockage <D> <octets> <max>  → avertit à 70 %, bloque les envois à 85 % (code 2)
Variable DONNEES : chemin du dépôt de données (défaut ../clipping-musique-donnees).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DONNEES = Path(os.environ.get("DONNEES", RACINE.parent / "clipping-musique-donnees"))
DEPOT = "humanabconsulting-bit/clipping-musique-donnees"
CHAMPS_CLIP = ("code", "artiste", "artiste_nom", "titre_son", "mode", "debut", "fin", "duree", "score", "type",
               "legende", "paroles", "paroles_source", "langue", "style_paroles", "traite_le", "fichier",
               "sources_visuels", "nudite", "nudite_doute", "paroles_confiance", "paroles_a_verifier",
               "paroles_douteux", "source_passage", "passage_doute", "passages_alternatifs")


def lire(p, d):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return d


def ecrire(p, donnees):
    Path(p).write_text(json.dumps(donnees, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def rapatrier(dossier: Path) -> None:
    """Décisions de la page → data/decisions.json (statut, raisons, commentaire)."""
    decisions = lire(DONNEES / "data/decisions.json", {})
    n = 0
    for f in sorted((dossier / "actuel" / "decisions").glob("*.json")):
        doc = lire(f, {})
        d = doc.get("data", doc)
        cid = f.stem
        actuel = decisions.setdefault(cid, {})
        if actuel.get("maj_page") == d.get("maj"):
            continue
        if actuel.get("statut") == "publie":
            continue  # déjà programmée : la page ne la change plus
        actuel.update(statut={"attente": "en_attente"}.get(d.get("statut"), d.get("statut")),
                      raison_tags=d.get("raisons", []), raison_texte=d.get("commentaire", ""), maj_page=d.get("maj"))
        if actuel.get("approuve_par") == "auto":       # décision prise dans la salle : elle remplace la validation automatique
            actuel.pop("validation_auto", None), actuel.pop("paroles_ok_auto", None)
            actuel["approuve_par"] = "proprietaire" if d.get("statut") == "approuve" else None
        n += 1
    ecrire(DONNEES / "data/decisions.json", decisions)
    print(f"{n} décision(s) reportée(s) vers le dépôt de données")


def _archivage():
    """Règles d'archivage de la salle (musique/archivage.py) : config, archivages à la main."""
    sys.path.insert(0, str(RACINE))
    from musique import archivage
    return archivage, lire(DONNEES / "config/reglages.json", {}), lire(DONNEES / "data/archives_salle.json", {})


def a_preparer(clips, assets, decisions):
    """Ne pas confondre une affiche déjà envoyée avec une vidéo visible."""
    arch, cfg, manuel = _archivage()
    vus = set()
    for c in clips:
        cid = c["id"]
        decision = decisions.get(cid) or {}
        if arch.motif(c, decision, cfg, manuel):
            continue  # archivée : plus d'aperçu envoyé dans la salle
        if cid in vus or (assets.get(cid) or {}).get("video") or c.get("remplacee_par") or c.get("ecartee"):
            continue
        if (c.get("video") or {}).get("type") != "release":
            continue
        if decision.get("opposition") or decision.get("statut") in ("approuve", "rejete", "publie", "manuel"):
            continue
        vus.add(cid)
        yield c


def apercus(dossier: Path) -> None:
    """Aperçus 720p (et affiches) des vidéos encore sur GitHub et pas encore dans la page."""
    assets = lire(DONNEES / "data/assets_artifact.json", {})
    decisions = lire(DONNEES / "data/decisions.json", {})
    sortie = dossier / "apercus"
    sortie.mkdir(parents=True, exist_ok=True)
    for c in a_preparer(lire(DONNEES / "data/clips.json", []), assets, decisions):
        v = c["video"]
        hd = dossier / "hd" / v["nom"]
        hd.parent.mkdir(parents=True, exist_ok=True)
        # API REST (marche aussi là où « gh release download » n'est pas permis)
        url = subprocess.run(["gh", "api", f"repos/{DEPOT}/releases/tags/{v['tag']}", "--jq",
                              f'.assets[] | select(.name=="{v["nom"]}") | .url'], capture_output=True, text=True).stdout.strip()
        with open(hd, "wb") as out:
            subprocess.run(["gh", "api", "-H", "Accept: application/octet-stream", url], check=True, stdout=out)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(hd), "-vf", "scale=720:1280:flags=lanczos",
                        "-c:v", "libx264", "-preset", "slow", "-crf", "24", "-maxrate", "2500k", "-bufsize", "5000k",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
                        str(sortie / f"{c['id']}.mp4")], check=True)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", "1.5", "-i", str(hd), "-frames:v", "1",
                        "-vf", "scale=360:-1", "-q:v", "4", str(sortie / f"{c['id']}.jpg")], check=True)
        print(f"aperçu prêt : {c['code']} ({c['id']})")


def noter_assets(dossier: Path, texte: Path) -> None:
    """Lit le résultat de l'envoi des aperçus (lignes « …/<id-clip>.mp4" … (id <asset>) ») → data/assets_artifact.json."""
    assets = lire(DONNEES / "data/assets_artifact.json", {})
    for ligne in texte.read_text(encoding="utf-8").splitlines():
        m = re.search(r'/([^/"]+)\.(mp4|jpg)"[^\n]*\(id ([0-9a-f]{32})\)', ligne)
        if m:
            cle = "video" if m.group(2) == "mp4" else "affiche"
            nom = m.group(1)
            if nom.endswith("_hd"):  # version HD à télécharger (≤ 14 Mo) : bouton « Télécharger (HD) »
                nom, cle = nom[:-3], "hd"
            assets.setdefault(nom, {})[cle] = m.group(3)
    ecrire(DONNEES / "data/assets_artifact.json", assets)
    print(f"{len(assets)} vidéo(s) avec aperçu dans la page")


def _banques(cfg: dict) -> list[dict]:
    index = lire(DONNEES / "data/banque.json", {})
    q = int(cfg.get("qualite_min_px", 720))
    out = []
    for nom, fichiers in sorted(index.items()):
        hd = sum(1 for f in fichiers.values() if min(f.get("largeur", 0), f.get("hauteur", 0)) >= q)
        note = "" if hd == len(fichiers) else f"{len(fichiers) - hd} vidéo(s) sous {q}p (WhatsApp ou petite qualité)"
        out.append({"nom": nom, "total": len(fichiers), "hd": hd, "note": note})
    for vide in ("banque-generale", "banque-reacts"):
        if vide not in index:
            out.append({"nom": vide, "total": 0, "hd": 0, "note": "Vide : envoie des vidéos par WeTransfer"})
    return out


REGLES = [
    {"titre": "Valider", "texte": "Une vidéo validée rejoint le planning. Elle n'est publiée que si l'artiste a donné son accord et que la chaîne TikTok est branchée."},
    {"titre": "Refuser", "texte": "Choisis les raisons et explique : Claude lit tes refus à chaque synchronisation pour corriger les prochains montages."},
    {"titre": "Paroles", "texte": "Son déjà sorti : paroles trouvées en ligne puis vérifiées contre ce qui est chanté. Sinon reconnues sur la voix séparée de la musique ; les mots douteux sont cachés."},
    {"titre": "Qualité", "texte": "Les vidéos sous 720p ne servent pas d'extraits. Envoie les fichiers d'origine par WeTransfer, pas par WhatsApp."},
    {"titre": "Style", "texte": "Un mot à la fois au milieu de l'écran, blanc et bleu turquoise, image assombrie. Pas de @ écrit sur la vidéo pour l'instant."},
    {"titre": "Ce que tu vois ici", "texte": "Des aperçus légers (720p) pour regarder vite. Les vidéos publiées sont en pleine qualité (1080×1920)."},
]


def ecritures(dossier: Path) -> None:
    cfg = lire(DONNEES / "config/reglages.json", {})
    assets = lire(DONNEES / "data/assets_artifact.json", {})
    decisions = lire(DONNEES / "data/decisions.json", {})
    docs = dossier / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    writes = []
    arch, _, manuel = _archivage()
    archivees = {}
    for c in lire(DONNEES / "data/clips.json", []):
        m = arch.motif(c, decisions.get(c["id"], {}), cfg, manuel)
        if m:   # archivée (réversible) : fiche retirée de la salle, rien n'est supprimé du dépôt de données
            archivees[c.get("code", c["id"])] = m
            writes.append({"op": "delete", "collection": "clips", "doc_id": c["id"]})
            continue
        if (c.get("video") or {}).get("type") == "supprime" and c["id"] not in assets:
            continue
        if c.get("ecartee") and c["id"] not in assets:
            continue                    # écartée par le contrôle qualité : n'entre jamais dans la salle
        if c.get("remplacee_par"):  # ancienne version : retirée de la salle
            writes.append({"op": "delete", "collection": "clips", "doc_id": c["id"]})
            continue
        d = {k: c[k] for k in CHAMPS_CLIP if k in c}
        a = assets.get(c["id"], {})
        if not a.get("video") and (c.get("video") or {}).get("type") == "release":
            continue  # L'envoi incomplet reste à reprendre, sans fiche vide.
        if a.get("video"):
            d["video_asset"] = a["video"]
        if a.get("affiche"):
            d["affiche_asset"] = a["affiche"]
        if a.get("hd"):
            d["hd_asset"] = a["hd"]
        dec = decisions.get(c["id"], {})
        if dec.get("legende"):  # légende écrite pour TikTok (prête à copier)
            d["legende_tiktok"] = dec["legende"]
        if dec.get("son_tiktok"):
            d["son_tiktok"] = dec["son_tiktok"]
        if dec.get("chaine_prevue"):          # compte TikTok prévu (planning par compte dans la salle)
            d["chaine_prevue"] = dec["chaine_prevue"]
        f = docs / f"clips__{c['id']}.json"
        ecrire(f, d)
        writes.append({"op": "set", "collection": "clips", "doc_id": c["id"], "file_path": str(f)})
    planifies = {}
    for cid, d in decisions.items():
        if d.get("prevu_le"):
            t = datetime.fromisoformat(d["prevu_le"])
            from zoneinfo import ZoneInfo
            p = t.astimezone(ZoneInfo(cfg.get("fuseau", "Europe/Paris")))
            planifies[cid] = {"jour": p.date().isoformat(), "heure": p.hour, "hm": p.strftime("%H:%M"),
                              "chaine": d.get("chaine_prevue", ""), "etat": "programme"}
        elif d.get("horaire_propose"):        # horaire proposé, pas encore programmé dans Buffer
            from zoneinfo import ZoneInfo
            p = datetime.fromisoformat(d["horaire_propose"]).astimezone(ZoneInfo(cfg.get("fuseau", "Europe/Paris")))
            planifies[cid] = {"jour": p.date().isoformat(), "heure": p.hour, "hm": p.strftime("%H:%M"),
                              "chaine": d.get("chaine_prevue", ""), "etat": "propose"}
    resume = {
        "synchro": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "artistes": [{"cle": a["cle"], "nom": a["nom"], "accord": a.get("accord") is True,
                      "accord_note": a.get("accord_note", "") if a.get("accord") is True else ""}
                     for a in cfg.get("artistes", [])],
        # comptes TikTok : « branchée » = une clé Buffer est configurée pour le compte (jamais la clé elle-même)
        "chaines": [{"nom": ch.get("nom"), "actif": bool(ch.get("actif")),
                     "buffer_id": bool(ch.get("buffer_id") or ch.get("buffer_cle")),
                     "plateforme": ch.get("plateforme", ""), "url": ch.get("url", ""), "note": ch.get("note", ""),
                     "heures": ch.get("heures") or ["15:30", "18:30", "21:00"], "par_jour": ch.get("par_jour", 3)}
                    for ch in cfg.get("chaines", [])],
        "banques": _banques(cfg),
        "planifies": planifies,
        "regles": REGLES,
    }
    f = docs / "etat__resume.json"
    ecrire(f, resume)
    writes.append({"op": "set", "collection": "etat", "doc_id": "resume", "file_path": str(f)})
    ecrire(dossier / "ecritures.json", writes)
    ecrire(dossier / "archivees.json", archivees)
    print(f"{len(archivees)} vidéo(s) archivée(s) (retirées de la salle, rien supprimé) : {dossier / 'archivees.json'}")
    print(f"{len(writes)} écriture(s) préparée(s) dans {dossier / 'ecritures.json'}")


def depuis_jsonl(dossier: Path, fichier: Path) -> None:
    """Résultat de « db_list decisions as_file » (une ligne JSON par document) → <D>/actuel/decisions/<id>.json."""
    sortie = dossier / "actuel" / "decisions"
    sortie.mkdir(parents=True, exist_ok=True)
    n = 0
    for ligne in fichier.read_text(encoding="utf-8").splitlines():
        try:
            doc = json.loads(ligne)
        except json.JSONDecodeError:
            continue
        cid = str(doc.get("id") or "")
        if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", cid) and isinstance(doc.get("data"), dict):
            ecrire(sortie / f"{cid}.json", doc["data"])
            n += 1
    print(f"{n} décision(s) lue(s) dans la salle")


def assets_json(dossier: Path, fichier: Path) -> None:
    """Résultat d'upload_asset (JSON collé dans un fichier) → data/assets_artifact.json. Le résultat ne donne pas les
    noms : chaque asset est reconnu par l'empreinte sha256 des fichiers de <D>/apercus."""
    import hashlib
    empreintes = {hashlib.sha256(f.read_bytes()).hexdigest(): f for f in (dossier / "apercus").glob("*.*")}
    lignes = []
    for a in json.loads(fichier.read_text(encoding="utf-8")).get("assets", []):
        f = empreintes.get(a.get("sha256") or a.get("source_sha256"))
        if f and re.fullmatch(r"[0-9a-f]{32}", a.get("opaque_id", "")):
            lignes.append(f'x/{f.name}" (id {a["opaque_id"]})')
    (dossier / "assets.txt").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    noter_assets(dossier, dossier / "assets.txt")


def a_ecrire(dossier: Path, version_resume: int) -> None:
    """Liste prête pour db_write_files : fiches des vidéos dont l'aperçu vient d'être envoyé (nouvelles : merge sans
    version) + etat/resume (set avec sa version actuelle). Chemins absolus."""
    codes = {f.stem for f in (dossier / "apercus").glob("*.mp4")}
    w = []
    for e in lire(dossier / "ecritures.json", []):
        if "file_path" not in e:          # suppression d'une ancienne version : faite à la main
            continue
        chemin = str(Path(e["file_path"]).resolve())
        if e["collection"] == "clips" and e["doc_id"] in codes and e["op"] == "set":
            w.append({"op": "merge", "path": f"clips/{e['doc_id']}", "file_path": chemin})
        elif e["collection"] == "etat":
            w.append({"op": "set", "path": "etat/resume", "file_path": chemin, "ifVersion": version_resume})
    print(json.dumps(w, ensure_ascii=False))


if __name__ == "__main__":
    action, dossier = sys.argv[1], Path(sys.argv[2])
    if action == "rapatrier":
        rapatrier(dossier)
    elif action == "apercus":
        apercus(dossier)
    elif action == "assets":
        noter_assets(dossier, Path(sys.argv[3]))
    elif action == "ecritures":
        ecritures(dossier)
    elif action == "depuis-jsonl":
        depuis_jsonl(dossier, Path(sys.argv[3]))
    elif action == "assets-json":
        assets_json(dossier, Path(sys.argv[3]))
    elif action == "a-ecrire":
        a_ecrire(dossier, int(sys.argv[3]))
    elif action == "stockage":
        from musique.archivage import etat_stockage
        niveau, texte = etat_stockage(int(sys.argv[3]), int(sys.argv[4]))
        print(("🔴 " if niveau == "alerte" else "🟠 " if niveau == "attention" else "") + texte)
        sys.exit(2 if niveau == "alerte" else 0)
