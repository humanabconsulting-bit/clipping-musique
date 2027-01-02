#!/usr/bin/env python3
"""Fusion de data/decisions.json vidéo par vidéo (pilote de fusion git, appelé par outils/pousser_donnees.sh).

Pourquoi (02/01) : git compare des lignes. Deux passages qui modifient deux vidéos DIFFÉRENTES mais voisines dans le
fichier se bloquaient, et le second perdait tout son enregistrement (un post déjà dans Buffer n'était plus noté).
Règle : chaque vidéo garde la version du passage qui l'a modifiée. La MÊME vidéo modifiée autrement des deux côtés
reste un conflit : code 1, rien n'est écrit, l'erreur est visible comme avant.

    fusion_decisions.py <ancêtre> <version du dépôt, réécrite> <version à rejouer>
"""
import json
import sys

ABSENT = object()


def fusionner(base: dict, a: dict, b: dict) -> tuple[dict, list[str]]:
    """(résultat, vidéos en conflit). Ordre du fichier `a` conservé, nouveautés de `b` à la fin."""
    out, conflits = {}, []
    for k in [*a, *[x for x in b if x not in a]]:
        o, x, y = (d.get(k, ABSENT) for d in (base, a, b))
        v = x if x == y or y == o else y if x == o else None
        if v is None:
            conflits.append(k)
        elif v is not ABSENT:
            out[k] = v
    return out, conflits


def main(argv: list[str]) -> int:
    try:
        docs = []
        for f in argv[:3]:
            with open(f, encoding="utf-8") as h:
                docs.append((t := h.read(), json.loads(t)))
        if len(docs) != 3 or not all(isinstance(d, dict) for _, d in docs):
            return 1
    except (OSError, ValueError):
        return 1
    res, conflits = fusionner(*[d for _, d in docs])
    if conflits:
        return 1
    with open(argv[1], "w", encoding="utf-8") as h:
        h.write(json.dumps(res, ensure_ascii=False, indent=2) + ("\n" if docs[1][0].endswith("\n") else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
