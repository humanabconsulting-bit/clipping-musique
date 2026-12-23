"""Réglages de l'agent : ~/ClippingMusique/agent.json (sur le Mac, jamais dans le dépôt). Aucun secret ici :
GitHub passe par la connexion `gh` déjà faite sur le Mac (trousseau macOS) ; git n'est pas nécessaire."""
from __future__ import annotations

import json
import os
from pathlib import Path

DOSSIER = Path(os.environ.get("AGENT_DOSSIER", Path.home() / "ClippingMusique")).expanduser()

DEFAUT = {
    "mode": "simulation",              # simulation : rien n'est téléchargé, envoyé ni monté ; "reel" après accord
    "depot_code": str(DOSSIER / "clipping-musique"),
    "depot_donnees": str(DOSSIER / "clipping-musique-donnees"),
    "dossier_import": str(DOSSIER / "a-importer"),   # <artiste>/<fichier> : fichiers fournis par artistes / labels
    "intervalle_synchro_min": 30,      # synchronisation avec GitHub
    "pause_entre_taches_s": 5,
    "essais_max": 3,
    # Le cloud récupère déjà les ressources toutes les 3 h : le Mac ne le fait que si on le lui confie
    # (sinon les deux écriraient le registre en même temps).
    "recuperer_ressources": False,
    "max_par_synchro": 5,
    "port_interface": 8766,            # 8765 est déjà pris sur le Mac par un autre outil du propriétaire
    "github_code": "humanabconsulting-bit/clipping-musique",
    "github_donnees": "humanabconsulting-bit/clipping-musique-donnees",
}


def charger() -> dict:
    f = DOSSIER / "agent.json"
    cfg = dict(DEFAUT)
    if f.exists():
        cfg.update(json.loads(f.read_text(encoding="utf-8")))
    return cfg


def ecrire_defaut() -> Path:
    DOSSIER.mkdir(parents=True, exist_ok=True)
    f = DOSSIER / "agent.json"
    if not f.exists():
        f.write_text(json.dumps(DEFAUT, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return f
