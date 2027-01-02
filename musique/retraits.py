"""Retrait IMMÉDIAT d'une vidéo programmée dans Buffer (02/01, demande du propriétaire), avec preuve.

- `python -m musique.retraits M0123 "raison"` : supprime le post, RELIT la file Buffer, et dit ce qui est vrai ;
- `python -m musique.retraits noter` : reporte ce résultat dans data/retraits_buffer.json (après mise à jour du dépôt privé) ;
- `appliquer(...)` : au passage de publication, la décision enregistrée suit le retrait prouvé.

« confirme » exige que Buffer ait été relu et que le post n'y soit plus. Un doute n'est jamais dit « retiré ».
Fichier à part : une urgence ne peut pas entrer en conflit d'écriture avec un passage de publication en cours.
"""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

from . import buffer
from .commun import CLIPS, DATA, DECISIONS, ecrire, lire, maintenant, reglages

FICHIER = "retraits_buffer.json"
SORTIS = ("sent",)


def retirer(post: str, canal: str, client=None, essais: int = 3, pause=None) -> dict:
    """{"etat": confirme | echec | deja_sortie, "essais": suppressions tentées, "motif"}. `buffer.CLE` est déjà choisie.
    Échec : "present" dit si la DERNIÈRE relecture montrait encore le post (sinon, on ne sait pas s'il a été retiré)."""
    client, motif, faits = client or buffer, "", 0
    for tour in range(essais + 1):
        if tour:
            (pause or time.sleep)(3 * tour)
        try:
            vus = {p["id"]: p for p in client.posts(client.organisation_de(canal), [canal])}
        except Exception as e:  # noqa: BLE001 — file illisible : on ne peut rien affirmer
            vus, motif = None, f"file Buffer illisible ({type(e).__name__})"
        if vus is not None:
            p = vus.get(post)
            if p and p.get("status") in SORTIS:
                return {"etat": "deja_sortie", "essais": faits, "motif": "publiée avant le retrait"}
            if not p:
                try:                          # absent de la liste : peut-être sorti et trop ancien pour y figurer
                    seul = client.post(post)
                except Exception:  # noqa: BLE001 — Buffer répond « introuvable » par une erreur
                    seul = {}
                if seul.get("status") in SORTIS:
                    return {"etat": "deja_sortie", "essais": faits, "motif": "publiée avant le retrait"}
                if not seul:
                    return {"etat": "confirme", "essais": faits, "motif": "" if faits else "déjà absente de Buffer"}
        if faits < essais:
            try:
                faits += 1
                client.supprimer(post)
                motif = motif if vus is None else ""
            except Exception as e:  # noqa: BLE001 — refus ou panne : la relecture suivante dira ce qui est vrai
                motif = str(e)[:160] or type(e).__name__
    return {"etat": "echec", "essais": faits, "motif": motif or "le post est toujours dans Buffer", "present": vus is not None}


def cibles(code: str, cfg: dict, clips: list[dict], decisions: dict, client=None) -> list[dict]:
    """Posts à retirer : ceux notés par le moteur, et ceux que Buffer montre pour ce fichier (envoi pas encore noté)."""
    client = client or buffer
    c = next((x for x in clips if x.get("code") == code), None)
    d = decisions.get((c or {}).get("id")) or {}
    chaines = {ch["buffer_id"]: ch for ch in cfg.get("chaines", []) if ch.get("buffer_id")}
    out = {i["post"]: {"post": i["post"], "canal": b, "chaine": i.get("chaine", ""), "cle": chaines.get(b, {}).get("buffer_cle", buffer.CLE)}
           for b, i in (d.get("buffer") or {}).items() if isinstance(i, dict) and i.get("post")}
    for b, ch in chaines.items():
        if not ch.get("actif") or b in {x["canal"] for x in out.values()}:
            continue
        try:
            buffer.CLE = ch.get("buffer_cle", "BUFFER_API_KEY_MUSIQUE")
            for p in client.posts(client.organisation_de(b), [b]):
                if p.get("media") == code and p.get("status") not in SORTIS:
                    out.setdefault(p["id"], {"post": p["id"], "canal": b, "chaine": ch["nom"], "cle": buffer.CLE})
        except Exception as e:  # noqa: BLE001 — un autre compte illisible n'empêche pas le retrait
            print(f"{ch['nom']} : file non lue ({type(e).__name__})")
    return list(out.values())


def urgence(code: str, raison: str = "", client=None, pause=None) -> dict:
    lots = cibles(code, reglages(), lire(CLIPS, []), lire(DECISIONS, {}), client)
    res = {"etat": "aucun_post", "le": maintenant(), "chaine": "", "essais": 0, "motif": "aucun post Buffer connu pour cette vidéo"}
    bilans = []
    for x in lots:
        buffer.CLE = x["cle"]
        bilans.append({**x, **retirer(x["post"], x["canal"], client, pause=pause)})
    if bilans:                                # plusieurs posts : le moins bon résultat est celui qu'on annonce
        b = min(bilans, key=lambda y: ("echec", "deja_sortie", "confirme").index(y["etat"]))
        res = {k: b[k] for k in ("etat", "chaine", "post", "essais", "motif")} | {
            "le": maintenant(), "retires": [y["post"] for y in bilans if y["etat"] == "confirme"]}
    return {code: dict(res, raison=raison[:120])}


def appliquer(clips: list[dict], decisions: dict, retraits: dict) -> list[str]:
    """Retraits prouvés reportés dans les décisions (avant les commandes et le planning) : jamais renvoyée ensuite."""
    faits = []
    for c in clips:
        r, d = retraits.get(c.get("code")) or {}, decisions.get(c.get("id")) or {}
        retires = set(r.get("retires") or [])
        vises = [b for b, i in (d.get("buffer") or {}).items() if isinstance(i, dict) and i.get("post") in retires]
        if not vises:
            continue
        for b in vises:
            d["buffer"].pop(b)
        if not d["buffer"]:
            for k in ("buffer", "prevu_le", "publie_le", "chaine", "son"):
                d.pop(k, None)
            if d.get("statut") != "remplace":
                d.update(statut="rejete", raison=r.get("raison") or "retirée de Buffer")
        d["maj"] = maintenant()
        faits.append(c["code"])
    return faits


def main(args: list[str]) -> int:
    tampon = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "retrait_buffer.json"
    if args[:1] == ["noter"]:
        ecrire(DATA / FICHIER, {**(lire(DATA / FICHIER, {}) or {}), **(lire(tampon, {}) or {})})
        return 0
    codes = [x.strip().upper() for x in (args[0] if args else "").split(",") if x.strip()]
    if not codes or not all(re.fullmatch(r"M\d{4,}", x) for x in codes):
        print("code attendu : M0123")
        return 2
    res = {}
    for code in codes:
        res |= urgence(code, " ".join(args[1:]))
        print(f"{code} : {res[code]['etat']} ({res[code]['essais']} essai(s))")
    ecrire(tampon, res)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
