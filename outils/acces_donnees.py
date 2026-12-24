"""Diagnostic et clonage local du dépôt privé, sans écriture distante ni secret en clair."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess

DEPOT = "humanabconsulting-bit/clipping-musique-donnees"
URL = f"https://github.com/{DEPOT}.git"
REF = "refs/heads/main"
GIT = ["git", "-c", "credential.interactive=false"]
GIT_GH = GIT + ["-c", "credential.helper=", "-c",
                "credential.https://github.com.helper=!gh auth git-credential"]


def appel(args):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("GIT_TRACE", "GH_DEBUG"))}
    env.update(GIT_TERMINAL_PROMPT="0", GH_PROMPT_DISABLED="1",
               GCM_INTERACTIVE="Never", GIT_ASKPASS="/bin/false")
    try:
        # Les messages du serveur, URLs et identifiants restent hors des journaux.
        return subprocess.run(args, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=120, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def diagnostic(run=appel):
    """Test de lecture du véritable dépôt. Ne modifie pas la configuration Git."""
    if run(GIT + ["ls-remote", "--exit-code", URL, REF]):
        return "GIT_OK", GIT
    # Une session avec gh déjà autorisé peut ne pas avoir de helper Git.
    if not run(["gh", "api", "--hostname", "github.com", "--silent",
                f"repos/{DEPOT}/git/ref/heads/main"]):
        return "ACCES_NON_VERIFIE", None
    if run(GIT_GH + ["ls-remote", "--exit-code", URL, REF]):
        return "GH_HELPER_OK", GIT_GH
    return "API_OK_GIT_ECHEC", None


def cloner(destination, commande, run=appel):
    cible = Path(destination).expanduser().absolute()
    if cible.exists() or cible.is_symlink() or not cible.parent.is_dir():
        return False
    # Aucune mise à jour destructive d'un clone existant.
    return run(commande + ["clone", "--depth", "1", "--single-branch",
                           "--branch", "main", "--", URL, str(cible)])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--clone", metavar="NOUVEAU_DOSSIER",
                   help="cloner en local si accès confirmé (aucune écriture GitHub)")
    args = p.parse_args(argv)
    os.umask(0o077)
    statut, commande = diagnostic()
    print(statut)
    if commande is None:
        return 2
    if args.clone:
        ok = cloner(args.clone, commande)
        print("CLONE_OK" if ok else "CLONE_ECHEC")
        return 0 if ok else 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
