"""Essai de récupération des ressources SwissTransfer / Frame.io des campagnes 2424 (23/12, TEST).

Lit les liens dans le dépôt PRIVÉ (data/campagnes.json, variable DONNEES), essaie chacun UNE fois avec le
connecteur « page de partage », contrôle la qualité, puis jette les fichiers. N'écrit RIEN dans les données
(registre de test en mémoire) et n'affiche JAMAIS un lien, un nom de campagne ou un nom de fichier :
seulement l'hôte, le type et le résultat technique (les journaux du dépôt public sont visibles par tous).

Usage : DONNEES=../clipping-musique-donnees python outils/test_acquisition.py [--hotes swisstransfer.com,f.io]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from musique import acquisition, medias, partages  # noqa: E402


DIAG: dict = {}


def telecharger(lien: str, dossier: Path) -> list[Path]:
    DIAG.clear()
    try:
        return partages.telecharger_page(lien, dossier, diagnostic=DIAG)
    except partages.PartageRefuse as e:
        raise RuntimeError(f"{e.statut} : {e}") from None


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument("--hotes", default="swisstransfer.com,f.io,frame.io")
    args = a.parse_args()
    hotes = [h.strip() for h in args.hotes.split(",") if h.strip()]
    donnees = Path(os.environ.get("DONNEES", "donnees"))
    camp = json.loads((donnees / "data" / "campagnes.json").read_text(encoding="utf-8"))["campagnes"]
    essais = [(c, r) for c in camp.values() for r in (c.get("ressources") or [])
              if any(urlparse(r.get("url") or "").netloc.endswith(h) for h in hotes)]
    print(f"{len(essais)} ressource(s) à essayer ({', '.join(hotes)})")
    reg = {"version": 1, "medias": {}}           # registre de TEST, jamais sauvé
    bilan = {}
    for i, (c, r) in enumerate(essais, 1):
        hote = urlparse(r["url"]).netloc
        DIAG.clear()
        res = acquisition.acquerir(r["url"], artiste=(c.get("artiste_ou_streamer") or "inconnu").lower().split()[0],
                                   type_media="autre", campagne=c["id"], origine=hote, reg=reg, telecharger=telecharger)
        for x in res:
            statut = x["statut"]
            detail = medias._resume(x["fiche"]["qualite"]) if x.get("fiche") else x["message"].split(" : ", 1)[-1][:160]
            if not x.get("fiche"):   # jamais de lien ni d'adresse dans le journal public
                detail = re.sub(r"https?://\S+", "<lien>", detail.replace(r["url"], "<lien>"))
            print(f"ressource {i} · {hote} · {statut} · {detail}")
            if DIAG:   # uniquement nos propres mots-clés et des nombres, jamais le texte de la page
                print(f"   diagnostic : {json.dumps(DIAG, ensure_ascii=False)}")
            bilan[statut] = bilan.get(statut, 0) + 1
    print("BILAN :", json.dumps(bilan, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
