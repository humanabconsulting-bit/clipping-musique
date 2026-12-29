"""Bibliothèque de clips 2424 → registre des médias (25/12, option B validée par le propriétaire).

Les fichiers récupérés par outils/2424/bibliotheque/connecteur.js (version SANS sous-titres) sont contrôlés,
classés, dédoublonnés (empreinte), rangés dans la Release privée « entrees » et rattachés à leur campagne :
  pret_a_publier : version « avec » sous-titres du portail (seulement inventoriée, jamais publiée telle quelle)
  a_habiller     : vidéo propre ≥ 720p avec son d'origine → base de montage avec notre identité (calligraphie)
  matiere        : son modifié (speed up / slowed) ou rendu particulier → extraits seulement
  inutilisable   : sans image, sans son, trop petite ou trop courte
La durée d'origine peut être gardée si le brief l'autorise (`duree_libre`), sinon 30–45 s comme d'habitude.
  python -m musique.bibliotheque importer <resume.json> [--ranger]
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from . import strategie
from .seuils import budget_positif
from .commun import DATA, lire

AUTORISATION = "bibliothèque officielle de la campagne 2424 (accès personnel autorisé par le propriétaire le 25/12)"


def classer(info: dict, onglet: str) -> str:
    v = info.get("video") or {}
    court = min(v.get("largeur") or 0, v.get("hauteur") or 0)
    if not info.get("video") or not info.get("audio") or court < 720 or (info.get("duree") or 0) < 3:
        return "inutilisable"
    if any(m in (onglet or "").lower() for m in ("speed", "slow", "nightcore", "remix")):
        return "matiere"
    return "a_habiller"


def sonde(f: Path) -> dict:
    from .medias import controler
    return controler(f)      # {"video": {"largeur", "hauteur"…}, "audio": {…}, "duree", "ok"…}


def importer(resume: dict, campagnes: dict, reg: dict, ranger=None, a_deposer: Path | None = None) -> dict:
    from . import acquisition
    from .ressources import artiste_cle
    cid = resume["campagne"]
    c = campagnes.get(cid) or {}
    titre = strategie.titre_campagne(c)[1] or c.get("titre") or ""
    stats = {}
    for t in resume.get("telecharges") or []:
        f = Path(t["fichier"])
        if not f.exists():
            continue
        info = sonde(f)
        classe = classer(info, t.get("onglet", ""))
        res = acquisition.acquerir(
            f"bibliotheque-2424://{cid}/{t['onglet']}/{t['nom']}", artiste=artiste_cle(c), titre=titre,
            type_media="bibliotheque_2424", campagne=cid, origine="2424:bibliotheque", autorisation=AUTORISATION,
            reg=reg, telecharger=lambda _s, d, f=f: [Path(shutil.copy(f, Path(d) / f.name))], ranger=ranger)
        for r in res:
            fiche = r.get("fiche")
            if fiche and fiche.get("a_deposer") and a_deposer is not None:
                # La session Claude ne peut pas envoyer de gros fichiers dans les Releases : on les pousse dans
                # a-deposer/<release>/ du dépôt privé ; le workflow « Déposer des fichiers » les range puis les retire.
                from .deposer import release_existe
                if not release_existe(fiche["a_deposer"]["release"]):
                    fiche["a_deposer"]["release"] = "entrees"      # aucun dossier n'est créé automatiquement
                cible = a_deposer / fiche["a_deposer"]["release"]
                cible.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, cible / fiche["a_deposer"]["nom"])
            if fiche:
                fiche.update(classe_bibliotheque=classe, onglet_bibliotheque=t.get("onglet"), sous_titres=False,
                             legende_bibliotheque=(t.get("legende") or "")[:200])
        stats[classe] = stats.get(classe, 0) + 1
        stats[res[0]["statut"] if res else "VIDE"] = stats.get(res[0]["statut"] if res else "VIDE", 0) + 1
    return stats


SEUIL = 6          # vidéos « à habiller » gardées en réserve par campagne
PAR_PASSAGE = 4    # téléchargements au plus par campagne et par passage


def a_visiter(campagnes: dict, evals: dict, reg: dict, etat: dict, maintenant: str) -> list[str]:
    """Campagnes rejointes, en production, budget confirmé positif, dont la réserve de la bibliothèque est basse.
    Une campagne sans bibliothèque n'est revérifiée qu'une fois par jour (chaque connexion est enregistrée)."""
    out = []
    for cid, c in campagnes.items():
        ev = evals.get(cid) or {}
        if c.get("statut") != "REJOINTE" or ev.get("decision") != "PRODUIRE" or ev.get("statut_production") == "EN_ATTENTE_BUDGET":
            continue
        if not budget_positif(c.get("budget_restant")) or c.get("budget_a_confirmer"):
            continue
        f = (etat.get("campagnes") or {}).get(cid) or {}
        if f.get("absente_le") and f["absente_le"][:10] == maintenant[:10]:
            continue
        stock = sum(1 for m in (reg.get("medias") or {}).values() if cid in (m.get("campagnes") or [])
                    and m.get("type") == "bibliotheque_2424" and m.get("classe_bibliotheque") == "a_habiller")
        if stock < SEUIL:
            out.append(cid)
    return out


def passage(ranger=None, connecteur=None, a_deposer: Path | None = None) -> dict:
    """Un passage complet (session Claude planifiée : accès 2424 + portail autorisés)."""
    import subprocess
    import tempfile
    from datetime import datetime, timezone
    from . import medias, transfert
    racine = Path(__file__).resolve().parent.parent
    camp = (lire(DATA / "campagnes.json", {}) or {}).get("campagnes") or {}
    evals = ((lire(DATA / "agence.json", {}) or {}).get("evaluations")) or {}
    etat = lire(DATA / "bibliotheque_2424.json", {}) or {}
    reg = medias.charger()
    maintenant = datetime.now(timezone.utc).isoformat(timespec="seconds")
    bilan = {}
    # 28/12 : des fichiers déjà téléchargés attendent encore leur rangement (musique/transfert.py) → pas de nouveau
    # téléchargement pour cette campagne ; tout reprend seul dès qu'ils sont rangés.
    attente = {}
    try:
        for x in transfert.en_attente(DATA.parent, reg):
            for c in x["fiche"].get("campagnes") or []:
                attente[c] = attente.get(c, 0) + 1
    except RuntimeError:                       # état des branches illisible : ne rien télécharger à l'aveugle
        return {"_erreur": "branches illisibles : aucun téléchargement"}
    for cid in a_visiter(camp, evals, reg, etat, maintenant):
        if attente.get(cid):
            bilan[cid] = f"{attente[cid]} fichier(s) déjà récupéré(s), rangement en attente"
            continue
        with tempfile.TemporaryDirectory(prefix="biblio-") as d:
            cmd = ["node", str(racine / "outils/2424/bibliotheque/connecteur.js"), cid, "--telecharger", str(PAR_PASSAGE), "--dossier", d]
            r = (connecteur or (lambda c: subprocess.run(c, capture_output=True, text=True, timeout=1800)))(cmd)
            if r.returncode != 0:
                bilan[cid] = "erreur : " + (r.stderr or "").strip().splitlines()[-1][:160] if r.stderr else "erreur"
                continue
            res = json.loads(r.stdout.strip().splitlines()[-1])
            etat = lire(DATA / "bibliotheque_2424.json", {}) or {}       # le connecteur vient de l'écrire
            if not res.get("bibliotheque"):
                etat.setdefault("campagnes", {}).setdefault(cid, {})["absente_le"] = maintenant
                from .commun import ecrire
                ecrire(DATA / "bibliotheque_2424.json", etat)
                bilan[cid] = "pas de bibliothèque"
                continue
            bilan[cid] = importer(res, camp, reg, ranger=ranger, a_deposer=a_deposer)
    medias.sauver(reg)
    return bilan


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("commande", choices=["importer", "passage"])
    p.add_argument("resume", nargs="?")
    p.add_argument("--ranger", action="store_true", help="envoi direct dans les Releases (GitHub Actions)")
    p.add_argument("--a-deposer", action="store_true",
                   help="session Claude : fichiers poussés dans a-deposer/ puis rangés par le workflow deposer.yml")
    a = p.parse_args(argv)
    from . import medias, ressources
    if a.commande == "passage":
        dossier = DATA.parent / "a-deposer" if a.a_deposer else None
        b = passage(ranger=ressources.ranger_release if a.ranger else None, a_deposer=dossier)
        if dossier and dossier.exists():
            for d in sorted(x for x in dossier.iterdir() if x.is_dir() and any(x.iterdir())):
                art = sorted({f.name.split("_", 1)[0] for f in d.iterdir() if "_" in f.name})
                for x in art:          # un lancement de deposer.yml par artiste
                    print(f"A_DEPOSER {d.name} {x}")
        print("Bibliothèques 2424 : " + (json.dumps({k[-6:]: v for k, v in b.items()}, ensure_ascii=False) if b else "rien à faire"))
        return 0
    resume = json.loads(Path(a.resume).read_text())
    camp = (lire(DATA / "campagnes.json", {}) or {}).get("campagnes") or {}
    reg = medias.charger()
    stats = importer(resume, camp, reg, ranger=ressources.ranger_release if a.ranger else None)
    medias.sauver(reg)
    print("Bibliothèque : " + (", ".join(f"{k} {v}" for k, v in sorted(stats.items())) or "rien de nouveau"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
