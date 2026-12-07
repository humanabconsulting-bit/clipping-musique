"""Une seule commande pour produire une vidéo et préparer la salle de projection (moins d'allers-retours).

1) Monter :  python3 outils/produire.py monter --mode son --source lafouine_x.mp3 --artiste lafouine \\
                 --titre "Comment leur pardonner" --passage 0:28-1:10 [--visuels artiste] [--options "..."]
   → lance le workflow « Clips musique », attend la fin, récupère les nouvelles vidéos, fabrique leurs aperçus
     et affiche un résumé de 5 lignes + la liste des fichiers à envoyer dans la salle (Artifact asset:true).
2) Salle :   python3 outils/produire.py salle <DOSSIER> <fichier résultat de l'envoi> <version etat/resume>
   → note les ids des aperçus, prépare les écritures (nouvelles fiches + résumé) et affiche le JSON à passer
     tel quel à ArtifactData batch.
Le dossier de travail est affiché par l'étape 1 (scratchpad). DONNEES = dépôt de données (défaut ../clipping-musique-donnees).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DONNEES = Path(os.environ.get("DONNEES", RACINE.parent / "clipping-musique-donnees"))
CODE = "humanabconsulting-bit/clipping-musique"
sys.path.insert(0, str(RACINE / "outils"))
import sync_artifact as sync  # noqa: E402


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=True).stdout


def attendre(workflow: str, depuis: str) -> tuple[str, str]:
    """Attend la fin du dernier passage du workflow lancé après `depuis`. Retourne (id, conclusion)."""
    rid = ""
    for _ in range(240):
        runs = json.loads(gh("api", f"repos/{CODE}/actions/workflows/{workflow}/runs?per_page=3"))["workflow_runs"]
        runs = [r for r in runs if r["created_at"] >= depuis]
        if runs:
            r = runs[-1] if not rid else next((x for x in runs if str(x["id"]) == rid), runs[-1])
            rid = str(r["id"])
            if r["status"] == "completed":
                return rid, r["conclusion"] or ""
        time.sleep(20)
    return rid, "trop long"


def journal(rid: str) -> list[str]:
    with tempfile.TemporaryDirectory() as t:
        z = Path(t) / "l.zip"
        for essai in range(8):  # les journaux arrivent parfois quelques secondes après la fin
            r = subprocess.run(["gh", "api", f"repos/{CODE}/actions/runs/{rid}/logs"], capture_output=True)
            if r.returncode == 0:
                break
            time.sleep(15)
        else:
            return ["(journal indisponible)"]
        z.write_bytes(r.stdout)
        lignes = []
        with zipfile.ZipFile(z) as f:
            for n in f.namelist():
                for l in f.read(n).decode("utf-8", "ignore").splitlines():
                    m = re.search(r"\[(INFO |ALERTE|ERREUR)\] (.*)", l)
                    if m and m.group(2) not in lignes:
                        lignes.append(m.group(2))
    return lignes


def monter(a) -> None:
    debut = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    opts = a.options or ""
    if a.passage:
        d, f = a.passage.split("-")
        opts = f"--debut {d} --fin {f} {opts}".strip()
    champs = {"mode": a.mode, "source": a.source, "artiste": a.artiste, "titre": a.titre, "nb_clips": str(a.nb),
              "duree": a.duree, "texte": "paroles", "visuels": a.visuels, "options": opts}
    cmd = ["api", "-X", "POST", f"repos/{CODE}/actions/workflows/musique.yml/dispatches", "-f", "ref=main"]
    for k, v in champs.items():
        cmd += ["-f", f"inputs[{k}]={v}"]
    gh(*cmd)
    time.sleep(10)
    rid, fin = attendre("musique.yml", debut)
    suite(rid, fin, debut)


def suite(rid: str, fin: str, debut: str) -> None:
    lignes = journal(rid)
    subprocess.run(["git", "-C", str(DONNEES), "pull", "-q", "--rebase", "origin", "main"], capture_output=True)
    clips = sync.lire(DONNEES / "data/clips.json", [])
    nouveaux = [c for c in clips if c.get("traite_le", "") >= debut]
    dossier = Path(tempfile.mkdtemp(prefix="salle-", dir=os.environ.get("SCRATCH", None)))
    if nouveaux:
        sync.apercus(dossier)
    # résumé court
    utiles = [l for l in lignes if re.search(r"paroles trouv|vérification|écartées|caché|✔ prêt|✘|échec|erreur", l, re.I)]
    print(f"PASSAGE {rid} : {fin}")
    for l in utiles[:6]:
        print("  " + l[:170])
    print("NOUVELLES : " + (", ".join(c["code"] for c in nouveaux) or "aucune"))
    print(f"DOSSIER : {dossier}")
    print("A_ENVOYER : " + json.dumps(sorted(str(p) for p in (dossier / "apercus").glob("*"))))


def salle(dossier: Path, resultat: Path, version_resume: int) -> None:
    import contextlib
    with contextlib.redirect_stdout(sys.stderr):  # seul le JSON sort sur stdout
        sync.noter_assets(dossier, resultat)
        sync.ecritures(dossier)
    codes = {p.stem for p in (dossier / "apercus").glob("*.mp4")}
    w = [e for e in sync.lire(dossier / "ecritures.json", [])
         if (e["collection"] == "clips" and e["doc_id"] in codes and e["op"] == "set")
         or (e["collection"] == "etat")]
    for e in w:
        if e["collection"] == "etat":
            e["if_version"] = version_resume
    print(json.dumps(w))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="action", required=True)
    m = s.add_parser("monter")
    m.add_argument("--mode", default="son")
    m.add_argument("--source", required=True)
    m.add_argument("--artiste", required=True)
    m.add_argument("--titre", default="")
    m.add_argument("--passage", default="", help="ex. 0:28-1:10")
    m.add_argument("--visuels", default="artiste")
    m.add_argument("--duree", default="15-45")
    m.add_argument("--nb", type=int, default=1)
    m.add_argument("--options", default="")
    re_ = s.add_parser("reprendre", help="finir après un montage déjà terminé")
    re_.add_argument("run")
    re_.add_argument("depuis", help="date UTC du lancement, ex. 2026-12-07T10:00:00Z")
    sa = s.add_parser("salle")
    sa.add_argument("dossier", type=Path)
    sa.add_argument("resultat", type=Path)
    sa.add_argument("version_resume", type=int)
    a = p.parse_args()
    if a.action == "monter":
        monter(a)
    elif a.action == "reprendre":
        suite(a.run, "success", a.depuis)
    else:
        salle(a.dossier, a.resultat, a.version_resume)
