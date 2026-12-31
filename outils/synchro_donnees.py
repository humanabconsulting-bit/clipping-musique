"""Met à jour et enregistre le dépôt privé de données sans jamais rester bloqué par un conflit Git (31/12).

Le passage du 31/12 à 9 h 51 a sauté l'envoi 2424 : `git pull --rebase` butait sur data/journal_2424.json, modifié en même
temps par le chef d'agence. Ici, quand Git ne sait pas fusionner un fichier connu, on applique les règles déjà
utilisées par la consolidation (outils/consolider_branches.py) : union du journal, une soumission confirmée ne recule
jamais, main fait foi pour les décisions. Le réglage ON/OFF de Studio n'est jamais modifié ici.

  python3 outils/synchro_donnees.py <dossier-donnees>                            → récupère main (fusion sûre)
  python3 outils/synchro_donnees.py <dossier-donnees> -m "message" fichier…      → enregistre CES fichiers puis pousse

Ce programme n'envoie rien à 2424 et ne relance jamais un envoi : seul le push est réessayé.
Codes : 0 = à jour (et poussé, sur main ou, si main est refusé, sur la branche claude/* de la session) ; 3 = conflit inconnu, copie locale remise comme avant ; 4 = push impossible."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import consolider_branches as cb  # noqa: E402

IDENTITE = ["-c", "user.name=clipping-musique-bot", "-c", "user.email=bot@users.noreply.github.com"]


def g(dossier, *args, ok=True):
    return subprocess.run(["git", "-C", str(dossier), *IDENTITE, *args], capture_output=True, text=True, check=ok)


def fusionner(nom: str, main, local):
    """Contenu fusionné d'un fichier de données connu ; None = pas de règle (jamais deviné)."""
    rapport = {"conflits": [], "sensibles": [], "repris": []}
    if nom in cb.STUDIO_SEUL:
        return main                                     # réglage du propriétaire : toujours celui de main
    if nom.startswith(cb.DOSSIER_TENTATIVES):           # réservation d'envoi : main gardée, sauf « ANNULEE » plus ancienne
        if main and not (main.get("statut") == "ANNULEE" and str(local.get("le")) > str(main.get("le"))):
            return main
        return local
    court = nom.removeprefix("data/")
    regles = {
        "journal_2424.json": lambda: cb.journal(main, [local]),
        "assets_artifact.json": lambda: cb.union_dict(main, [local], rapport["conflits"], "assets"),
        "decisions.json": lambda: cb.decisions(main, [local], rapport),
        "campagnes.json": lambda: cb.campagnes(main, [local], rapport["conflits"]),
        "agence.json": lambda: cb.agence(main, [local]),
        "publications_2424.json": lambda: cb.publications(main, [local]),
        "bibliotheque_2424.json": lambda: cb.bibliotheque(main, [local]),
        "soumissions_2424.json": lambda: cb.soumissions(main, [local]),
        "revenus_2424.json": lambda: cb.revenus(main, [local]),
        "stats_2424.json": lambda: cb.stats(main, [local]),
        "session_2424.json": lambda: max((main, local), key=lambda x: str((x or {}).get("le"))),
    }
    return regles[court]() if court in regles else None


def integrer(dossier: Path) -> bool:
    """Intègre origin/main. False = conflit sans règle : rien n'a changé dans la copie locale."""
    g(dossier, "fetch", "-q", "origin", "main")
    for f in cb.STUDIO_SEUL:                            # réglage du propriétaire : une modification locale n'a aucun droit
        if g(dossier, "diff", "--quiet", "HEAD", "--", f, ok=False).returncode == 1:
            g(dossier, "checkout", "-q", "HEAD", "--", f)
            print(f"REGLAGE_STUDIO_REMIS {f}")
    if g(dossier, "merge-base", "--is-ancestor", "origin/main", "HEAD", ok=False).returncode == 0:
        return True
    if g(dossier, "merge", "--ff-only", "-q", "origin/main", ok=False).returncode == 0:
        return True
    base = g(dossier, "merge-base", "HEAD", "origin/main").stdout.strip()
    des_deux = set(g(dossier, "diff", "--name-only", base, "HEAD").stdout.split()) \
        & set(g(dossier, "diff", "--name-only", base, "origin/main").stdout.split())
    locaux = {f: cb.lire(dossier, "HEAD", f) for f in des_deux if f.endswith(".json")}
    g(dossier, "merge", "--no-commit", "--no-ff", "origin/main", ok=False)
    if g(dossier, "rev-parse", "-q", "--verify", "MERGE_HEAD", ok=False).returncode:
        print("FUSION_REFUSEE fichiers locaux non enregistrés")
        return False                                    # fusion refusée (fichiers locaux non enregistrés) : rien touché
    bloques = set(g(dossier, "diff", "--name-only", "--diff-filter=U").stdout.split())
    # un fichier connu modifié des deux côtés suit toujours la règle métier, même si Git l'a fusionné ligne à ligne
    for f in sorted(des_deux | bloques):
        main = cb.lire(dossier, "origin/main", f) if f.endswith(".json") else None
        res = fusionner(f, main, locaux[f]) if main is not None and locaux.get(f) is not None else None
        if res is None:
            if f in bloques:
                g(dossier, "merge", "--abort", ok=False)
                print(f"CONFLIT_SANS_REGLE {f}")
                return False
            continue
        (dossier / f).write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        g(dossier, "add", "--", f)
    g(dossier, "commit", "-q", "--no-edit", "-m", "Fusion des données (règles de consolidation)")
    print("FUSION " + " ".join(sorted(des_deux)))
    return True


def enregistrer(dossier: Path, message: str, fichiers: list[str], attente=time.sleep) -> int:
    fichiers = [f for f in fichiers if f not in cb.STUDIO_SEUL and ((dossier / f).exists())]
    if fichiers:
        g(dossier, "add", "--", *fichiers)
        if g(dossier, "diff", "--cached", "--quiet", ok=False).returncode:
            g(dossier, "commit", "-q", "-m", message)
    for essai in range(5):
        if not integrer(dossier):
            return 3
        if not g(dossier, "rev-list", "origin/main..HEAD").stdout.strip():
            return 0
        p = g(dossier, "push", "-q", "origin", "HEAD:main", ok=False)
        if p.returncode == 0:
            print("ENREGISTRE")
            return 0
        if re.search(r"403|denied|not allowed|protected|declined|not permitted", p.stderr, re.I):
            break                                       # main interdit à cette session : inutile d'insister
        if essai < 4:
            attente(2 ** (essai + 1))
    # la session planifiée n'a souvent droit qu'à sa propre branche : la consolidation la reprend dans main
    branche = g(dossier, "branch", "--show-current").stdout.strip()
    if branche.startswith("claude/"):
        for essai in range(4):
            if g(dossier, "push", "-q", "origin", f"HEAD:refs/heads/{branche}", ok=False).returncode == 0:
                print(f"ENREGISTRE_SUR_BRANCHE {branche}")
                return 0
            attente(2 ** (essai + 1))
    print("PUSH_IMPOSSIBLE")
    return 4


def main(argv=None) -> int:
    a = list(argv if argv is not None else sys.argv[1:])
    dossier = Path(a.pop(0))
    if a[:1] == ["-m"]:
        return enregistrer(dossier, a[1], a[2:])
    return 0 if integrer(dossier) else 3


if __name__ == "__main__":
    raise SystemExit(main())
