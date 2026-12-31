"""Vidéos à refaire après une correction de paroles dans Clipping Studio (28/12).

data/demandes_paroles.json : [{code, le, fait}] écrit par le Studio. Pour chaque demande, une ligne
« options du workflow musique » est préparée : MÊMES images (--refaire), même passage, même compte ; les paroles
viennent de la bibliothèque vérifiée. Le workflow « Dépôt Drive » (toutes les 30 min) lance ces montages.
Journal public : seulement le nombre de demandes."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .commun import DATA, lire, ecrire

FICHIER = DATA / "demandes_paroles.json"


def preparer(demandes: list[dict], clips: list[dict]) -> list[dict]:
    par_code = {c.get("code"): c for c in clips}
    out = []
    for d in demandes:
        if d.get("fait"):
            continue
        c = par_code.get(d.get("code"))
        if not c or not c.get("plans") or not c.get("source"):
            d.update(fait=True, resultat="impossible (montage inconnu ou sans plans)")
            continue
        opts = f"--refaire {c['code']} --debut {c['debut']} --fin {c['fin']}" + (
            f" --compte {c['compte_cible']}" if c.get("compte_cible") else "") + (" --essai" if c.get("essai") else "") + (
            " --ouverture-artiste" if d.get("ouverture") is True else "")
        out.append({"mode": c.get("mode", "son"), "source": Path(c["source"]).name, "artiste": c["artiste"],
                    "titre": c.get("titre_son", ""), "options": opts})
        d.update(fait=True, lance_le=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return out


def main() -> int:
    demandes = lire(FICHIER, []) or []
    a_lancer = preparer(demandes, lire(DATA / "clips.json", []) or [])
    Path("demandes_paroles.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in a_lancer))
    if a_lancer or any(d.get("resultat") for d in demandes):
        ecrire(FICHIER, demandes)
    print(f"Corrections de paroles : {len(a_lancer)} vidéo(s) à refaire")
    return 0


if __name__ == "__main__":
    sys.exit(main())
