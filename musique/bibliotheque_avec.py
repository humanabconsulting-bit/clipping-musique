"""Version « avec » sous-titres des bibliothèques de clips : passage progressif (02/01).

Branché sur le passage planifié existant (musique/bibliotheque.passage), derrière des réglages coupés par défaut :
  comptes.bibliotheque_native.inventaire_avec    true → à chaque passage, le connecteur lit l'inventaire vidéo par
                                                 vidéo de la version « avec » (noms, légendes, images d'aperçu), au
                                                 plus `exploration_bibliotheque.analyses_par_passage` nouvelles vidéos
                                                 par onglet. AUCUNE vidéo n'est téléchargée par ce réglage.
  comptes.bibliotheque_native.telechargement_avec  true → en plus, au plus `telechargements_par_passage` vidéos « avec »
                                                 sont téléchargées UNE PAR UNE, seulement si : l'exploration est ouverte
                                                 (`exploration_bibliotheque.actif`), la campagne autorise explicitement
                                                 la publication directe, la vidéo a déjà été analysée, elle n'a jamais
                                                 été téléchargée, et le plafond d'octets de la campagne n'est pas atteint.
Absent ou autre que true = rien ne change. Jamais « Tout télécharger ». La mémoire (vues, analysées, téléchargées,
utilisées, écartées avec leur motif, doublons avec / sans) est gardée dans data/exploration_bibliotheque.json.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import bibliotheque_native as native, exploration_bibliotheque as exploration

MEMOIRE = "exploration_bibliotheque.json"


def reglage(cfg: dict | None) -> dict:
    c = (cfg or {}).get("comptes") if isinstance((cfg or {}).get("comptes"), dict) else {}
    r = c.get("bibliotheque_native") if isinstance(c.get("bibliotheque_native"), dict) else {}
    inventaire = r.get("inventaire_avec") is True
    return {"inventaire": inventaire, "telechargement": inventaire and r.get("telechargement_avec") is True}


def a_lire(campagnes: dict, etat: dict) -> list[str]:
    """Campagnes rejointes dont la bibliothèque a déjà été vue par le passage habituel (jamais une nouvelle connexion
    pour une campagne sans bibliothèque)."""
    out = []
    for cid, c in campagnes.items():
        f = (etat.get("campagnes") or {}).get(cid) or {}
        if c.get("statut") == "REJOINTE" and f.get("onglets") and not f.get("absente_le") and (c.get("budget_restant") or 0) >= 100:
            out.append(cid)
    return out


def _comparer(lus: list[dict], dossier: Path | None) -> dict[str, dict]:
    """{clé: verdict} — les aperçus « avec » et « sans » d'une même vidéo montrent-ils les mêmes images ?"""
    par: dict[str, dict] = {}
    for v in lus:
        par.setdefault(exploration.cle_video(v.get("onglet"), exploration.nom_de_base(v.get("nom"))), {})[v.get("version")] = v
    out = {}
    for k, d in par.items():
        a, s = d.get("avec"), d.get("sans")
        if not a or not s or not a.get("apercu_sha256") or not s.get("apercu_sha256"):
            out[k] = {"verdict": "non_verifie"}
        elif a["apercu_sha256"] == s["apercu_sha256"]:
            out[k] = {"verdict": "identiques", "preuve": "apercu_identique"}
        elif dossier and a.get("apercu_fichier") and s.get("apercu_fichier"):
            try:
                r = exploration.comparer_versions([dossier / a["apercu_fichier"]], [dossier / s["apercu_fichier"]])
                out[k] = {"verdict": r["verdict"], "preuve": "apercu_compare", "bandes_de_texte": r.get("bandes_de_texte")}
            except Exception:                       # image illisible : on ne conclut pas
                out[k] = {"verdict": "non_verifie"}
        else:
            out[k] = {"verdict": "non_verifie"}
    return out


def integrer(memoire: dict, cid: str, lus: list[dict], maintenant: str, dossier_apercus: Path | None = None) -> dict:
    """Range une lecture d'inventaire dans la mémoire : groupes avec / sans, doublons, comparaison des aperçus.
    Une vidéo dont l'aperçu a été lu passe « analysee » ; un doublon (même aperçu) est rattaché à la première vidéo
    et n'est jamais proposé au téléchargement."""
    groupes = exploration.regrouper(lus)
    res = exploration.memoriser(memoire, cid, groupes, maintenant)
    verdicts = _comparer(lus, dossier_apercus)
    videos = memoire["campagnes"][cid]["videos"]
    for g in groupes:
        k = g["cle"]
        if any((x or {}).get("apercu_sha256") for x in g["versions"].values()):
            exploration.marquer(memoire, cid, k, "analysee", maintenant, memes_images=verdicts.get(k, {"verdict": "non_verifie"}))
    res["analysees"] = sum(1 for v in videos.values() if v["etat"] == "analysee")
    return res


def passage(cfg: dict, campagnes: dict, data: Path, connecteur, maintenant: str, dossier: Path | None = None) -> dict:
    """Un passage « avec » pour chaque campagne à lire. `connecteur(cmd)` → objet avec returncode / stdout / stderr.
    `dossier` : où poser les vidéos téléchargées (sans lui, aucun téléchargement). Retourne un bilan par campagne."""
    import tempfile
    from .commun import ecrire, lire
    r = reglage(cfg)
    if not r["inventaire"]:
        return {}
    racine = Path(__file__).resolve().parent.parent
    outil = str(racine / "outils/2424/bibliotheque/connecteur.js")
    memoire = lire(data / MEMOIRE, {}) or {}
    etat = lire(data / "bibliotheque_2424.json", {}) or {}
    quand = datetime.fromisoformat(maintenant.replace("Z", "+00:00"))
    n = int(exploration.reglage(cfg)["analyses_par_passage"])
    bilan = {}
    for cid in a_lire(campagnes, etat):
        dernier = ((memoire.get("campagnes") or {}).get(cid) or {}).get("dernier_passage")
        if dernier and (quand - datetime.fromisoformat(str(dernier).replace("Z", "+00:00"))).total_seconds() \
                < exploration.reglage(cfg)["heures_entre_passages"] * 3600:
            bilan[cid] = {"motif": "passage trop récent"}
            continue
        with tempfile.TemporaryDirectory(prefix="apercus-") as d:
            x = connecteur(["node", outil, cid, "--inventaire-avec", str(n), "--apercus", d])
            if x.returncode != 0:
                bilan[cid] = {"erreur": "lecture de l'inventaire impossible"}
                continue
            res = json.loads(x.stdout.strip().splitlines()[-1])
            if not res.get("bibliotheque"):
                bilan[cid] = {"motif": "pas de bibliothèque"}
                continue
            b = integrer(memoire, cid, res.get("inventaire") or [], maintenant, Path(d))
        b["telechargees"] = []
        directe = native.publication_directe(campagnes[cid])
        if r["telechargement"] and dossier is not None:
            # le passage en cours compte : on ne regarde pas l'étalement une seconde fois
            plan = exploration.planifier(cfg, dict(memoire, campagnes={cid: {**memoire["campagnes"][cid], "dernier_passage": None}}),
                                         cid, quand, "publication_directe", directe)
            b["motif"] = plan.get("motif")
            for t in plan["a_telecharger"] if plan.get("version") == "avec" else []:
                v = memoire["campagnes"][cid]["videos"][t["cle"]]
                nom = (v["versions"].get("avec") or {}).get("nom") or v["nom"]
                x = connecteur(["node", outil, cid, "--telecharger-avec", f"{v['onglet']}/{nom}", "--dossier", str(dossier / cid)])
                res = json.loads(x.stdout.strip().splitlines()[-1]) if x.returncode == 0 and x.stdout.strip() else {}
                fait = res.get("telecharge_avec")
                if not fait:
                    b["erreur"] = "téléchargement refusé : arrêt pour cette campagne"
                    break                                   # premier refus : on s'arrête, sans boucle
                exploration.noter_telechargement(memoire, cid, t["cle"], "avec", int(fait["octets"]), maintenant)
                b["telechargees"].append({"cle": t["cle"], "fichier": fait.get("fichier"), "octets": fait["octets"]})
            if plan.get("version") != "avec":
                b["motif"] = (plan.get("choix_version") or {}).get("motif") or plan.get("motif")
        exploration.cloturer_passage(memoire, cid, maintenant)
        bilan[cid] = b
    ecrire(data / MEMOIRE, memoire)
    return bilan
