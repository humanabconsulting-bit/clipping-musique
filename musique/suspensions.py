"""Arrêts d'urgence par composant (chantier 3, étape I). Écrits par Clipping Studio dans data/suspensions.json.

{"version": 1, "revision": 4, "composants": {"publications": {"suspendu": true, "le": "…", "motif": "…"}}}

- Jamais initialisé : rien n'est suspendu. Une fois `suspensions_initialisees: true` écrit dans config/reglages.json
  (un AUTRE fichier), un fichier absent = disparu : tout attend, comme pour un fichier ILLISIBLE. La surveillance, les
  relevés, les alertes et le rapport ne dépendent pas de ce fichier et continuent.
- Lu par GitHub comme par le réveil Cloudflare : un déclenchement de secours respecte les mêmes arrêts.
- Suspendre n'annule JAMAIS un post déjà programmé dans Buffer : Studio demande une confirmation à part.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

COMPOSANTS = ("participation", "ressources", "production", "programmation", "publications", "soumissions")
ENSEMBLE = "ensemble"
# 02/01 : interrupteurs de confort, chacun à part. Jamais compris dans « ensemble » ni dans la prudence d'un fichier perdu :
# lire le site et le Drive ne publie, ne produit et ne soumet rien. Seul un arrêt demandé explicitement les coupe.
FACULTATIFS = ("drive", "campagnes", "statistiques")


def initialise(nom: str, data: Path | None = None) -> bool:
    """Le fichier `nom` a-t-il déjà été créé ? Réglages illisibles : oui, par prudence."""
    if data is None:
        from .commun import DATA as data
    f = Path(data).parent / "config" / "reglages.json"
    if not f.exists():
        return False
    try:
        return json.loads(f.read_text(encoding="utf-8")).get(f"{nom}_initialisees", False) is not False
    except (ValueError, AttributeError, OSError):
        return True


def charger(data: Path | None = None) -> set[str]:
    """Composants suspendus en ce moment."""
    if data is None:
        from .commun import DATA as data
    f = Path(data) / "suspensions.json"
    if not f.exists():
        return set(COMPOSANTS) if initialise("suspensions", data) else set()
    try:
        c = json.loads(f.read_text(encoding="utf-8"))["composants"]
        out = {k for k, v in c.items() if v["suspendu"] is not False}
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        return set(COMPOSANTS)
    return set(COMPOSANTS) if ENSEMBLE in out else out & set(COMPOSANTS)


def facultatifs(data: Path | None = None) -> set[str]:
    """Interrupteurs de confort coupés explicitement. Fichier absent ou illisible : aucun (`charger` gère la prudence)."""
    if data is None:
        from .commun import DATA as data
    try:
        c = json.loads((Path(data) / "suspensions.json").read_text(encoding="utf-8"))["composants"]
        return {k for k in FACULTATIFS if isinstance(c.get(k), dict) and c[k].get("suspendu") is True}
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        return set()


def commandes(data: Path | None = None) -> list[dict]:
    """Les arrêts sous forme de commandes, ajoutées par agence.charger_commandes : tout le moteur les voit."""
    return [{"action": "suspendre_composant", "cible": k} for k in sorted(charger(data))]


def main(argv=None) -> int:
    """`python -m musique.suspensions production` : écrit suspendu=oui|non pour l'étape suivante du workflow."""
    noms = argv if argv is not None else sys.argv[1:]
    s = charger()
    oui = any(n in s for n in noms)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"suspendu={'oui' if oui else 'non'}\n")
    print("Suspendu dans Clipping Studio : rien n'est lancé" if oui else "Composant actif")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
