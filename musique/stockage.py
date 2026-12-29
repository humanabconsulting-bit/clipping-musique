"""Inventaire du stockage — LECTURE SEULE. Aucune suppression physique.

Mesure réelle via l'API GitHub (gh) : Releases + assets, artefacts Actions, taille des dépôts.
Détecte les doublons CANDIDATS (jamais « identiques » sur la seule taille : confirmation par
empreinte SHA-256 requise). Applique la politique de conservation et estime la croissance.
Les mesures Cloudflare / Google Drive / galeries Claude / Mac se branchent via `sources_externes`
quand leurs API sont accessibles ; sinon elles sont listées « non mesuré »."""
from __future__ import annotations

import json
import subprocess
from collections import defaultdict

# Politique de conservation (règle 3.3 du propriétaire)
CONSERVATION = {
    "a_examiner": "intégrale",
    "validee": "intégrale",
    "planifiee": "intégrale",
    "publiee": "protégée",          # publication TikTok ≠ sauvegarde
    "soumise": "protégée",
    "refusee": "archivage après 7 jours",
    "remplacee": "archivage après 7 jours",
    "test": "nettoyage après vérification",
    "reference": "permanente",
    "source": "permanente",
}


def taille_lisible(octets: float) -> str:
    o = float(octets or 0)
    for unite in ("o", "Ko", "Mo", "Go", "To"):
        if o < 1024 or unite == "To":
            return (f"{o:.0f} {unite}" if unite == "o" else f"{o:.1f} {unite}")
        o /= 1024


def conservation(categorie: str) -> str:
    return CONSERVATION.get(categorie, "à classer")


def doublons_candidats(assets: list[dict]) -> list[dict]:
    """Regroupe par empreinte quand elle existe ; sinon par (nom, taille) en marquant
    « à confirmer par empreinte » — jamais déclaré identique sur la seule taille."""
    par_hash, par_nt = defaultdict(list), defaultdict(list)
    for a in assets:
        h = a.get("sha256") or a.get("digest")
        (par_hash[h] if h else par_nt[(a.get("nom"), a.get("taille"))]).append(a)
    res = []
    for h, grp in par_hash.items():
        if h and len(grp) > 1:
            res.append({"empreinte": h, "n": len(grp), "certitude": "confirmé",
                        "recuperable": sum(x.get("taille", 0) for x in grp[1:]), "fichiers": grp})
    for (nom, taille), grp in par_nt.items():
        if len(grp) > 1:
            res.append({"nom": nom, "taille": taille, "n": len(grp), "certitude": "à confirmer par empreinte",
                        "recuperable": (taille or 0) * (len(grp) - 1), "fichiers": grp})
    return res


def croissance_mensuelle(clips: list[dict], taille_moyenne_mo: float = 16.0) -> dict:
    """Estime la production mensuelle à partir des dates de création des fiches."""
    dates = sorted(c.get("cree_le") or c.get("maj") or "" for c in clips if c.get("cree_le") or c.get("maj"))
    dates = [d[:10] for d in dates if d]
    if len(dates) < 2:
        return {"par_mois": None, "note": "pas assez de dates pour estimer"}
    from datetime import date
    try:
        jours = max(1, (date.fromisoformat(dates[-1]) - date.fromisoformat(dates[0])).days)
    except ValueError:
        return {"par_mois": None, "note": "dates illisibles"}
    par_jour = len(dates) / jours
    return {"videos_par_mois": round(par_jour * 30, 1),
            "octets_par_mois": round(par_jour * 30 * taille_moyenne_mo * 1e6),
            "fenetre_jours": jours}


# ------------------------------------------------------------------ mesures réelles (gh, lecture seule)
def _gh(path: str):
    r = subprocess.run(["gh", "api", "--paginate", path], capture_output=True, text=True)
    if r.returncode != 0:
        return None
    txt = r.stdout.strip()
    # --paginate concatène parfois plusieurs tableaux : on recolle
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        out = []
        for part in txt.replace("][", "]\n[").splitlines():
            try:
                out += json.loads(part)
            except json.JSONDecodeError:
                pass
        return out


def mesurer_depot(repo: str) -> dict:
    """Taille du dépôt + Releases (assets) + artefacts Actions. Lecture seule, tolérante aux accès refusés."""
    info = _gh(f"repos/{repo}")
    depot_ko = (info or {}).get("size") if isinstance(info, dict) else None
    if info is None:
        return {"repo": repo, "accessible": False, "raison": "accès refusé ou introuvable"}
    releases = _gh(f"repos/{repo}/releases") or []
    assets = []
    for rel in releases if isinstance(releases, list) else []:
        for a in rel.get("assets", []):
            assets.append({"tag": rel.get("tag_name"), "nom": a.get("name"),
                           "taille": a.get("size", 0), "digest": a.get("digest")})
    arts = _gh(f"repos/{repo}/actions/artifacts")
    arts_list = arts.get("artifacts", []) if isinstance(arts, dict) else (arts or [])
    return {
        "repo": repo, "accessible": True,
        "depot_octets": (depot_ko or 0) * 1024,
        "releases": len(releases) if isinstance(releases, list) else 0,
        "assets_n": len(assets), "assets_octets": sum(a["taille"] for a in assets),
        "artefacts_n": len(arts_list), "artefacts_octets": sum(a.get("size_in_bytes", 0) for a in arts_list),
        "doublons": doublons_candidats(assets),
        "assets": assets,
    }


def inventaire(repos: list[str], sources_externes: dict | None = None) -> dict:
    depots = [mesurer_depot(r) for r in repos]
    total = sum((d.get("depot_octets", 0) + d.get("assets_octets", 0) + d.get("artefacts_octets", 0))
                for d in depots if d.get("accessible"))
    recuperable = sum(x["recuperable"] for d in depots if d.get("accessible") for x in d.get("doublons", []))
    ext = sources_externes or {"cloudflare": "non mesuré (API non branchée)",
                               "google_drive": "non mesuré (API non branchée)",
                               "galeries_claude": "non mesuré", "mac": "non mesuré (hors ligne)"}
    return {"depots": depots, "total_octets": total, "recuperable_octets": recuperable, "externe": ext}


# ================================================================ P6 : gestion évolutive (SIMULATION)
# Aucune de ces fonctions ne supprime : elles proposent un PLAN. La suppression physique attend le bilan
# et l'accord du propriétaire. Rien de publié, soumis, référence ou source n'est jamais proposé au nettoyage.

_PUBLIE = {"publie", "programme", "programmee"}
_PROTEGE_SOUMIS = "soumise_le", "soumission_2424"


def classer(clip: dict, decision: dict, publications: dict | None = None) -> str:
    """Catégorie de conservation d'une vidéo, d'après son état réel (jamais sur la seule présence du fichier)."""
    d = decision or {}
    st = d.get("statut")
    if st in _PUBLIE or d.get("publie_le"):
        return "publiee"
    if d.get("soumise_le") or (d.get("soumission_2424") not in (None, "A_SOUMETTRE")):
        return "soumise"
    if clip.get("reference") or clip.get("protegee"):
        return "reference"
    if clip.get("remplacee_par") or d.get("a_refaire", {}).get("fait") or clip.get("refait_depuis"):
        return "remplacee"
    if clip.get("essai") or clip.get("test"):
        return "test"
    if st in ("rejete", "refuse"):
        return "refusee"
    if st in ("planifie", "programme_le"):
        return "planifiee"
    if st in ("approuve", "valide"):
        return "validee"
    return "a_examiner"


def plan_menage(clips: list[dict], decisions: dict, publications: dict | None = None,
                *, jours_archivage: int = 7) -> dict:
    """PLAN de ménage (simulation). Pour chaque vidéo : catégorie, action proposée, octets récupérables.
    Actions : garder | archiver (vers disque externe) | nettoyer_apres_verification | permanent.
    Protégées (publiee/soumise/reference/source) : jamais nettoyées. Aucune suppression ici."""
    actions = {"publiee": "garder", "soumise": "garder", "reference": "permanent", "source": "permanent",
               "a_examiner": "garder", "validee": "garder", "planifiee": "garder",
               "refusee": "archiver", "remplacee": "archiver", "test": "nettoyer_apres_verification"}
    lignes, totaux = [], defaultdict(lambda: {"n": 0, "octets": 0})
    for c in clips:
        if not isinstance(c, dict) or not c.get("code"):
            continue
        cat = classer(c, decisions.get(c.get("id"), {}), publications)
        act = actions.get(cat, "garder")
        octets = int((c.get("taille_mo") or 0) * 1e6)
        lignes.append({"code": c["code"], "categorie": cat, "action": act,
                       "conservation": CONSERVATION.get(cat, "à classer"), "octets": octets})
        totaux[act]["n"] += 1
        totaux[act]["octets"] += octets
    recuperable = totaux["archiver"]["octets"] + totaux["nettoyer_apres_verification"]["octets"]
    return {"lignes": lignes, "par_action": dict(totaux), "recuperable_octets": recuperable,
            "note": "Simulation : aucune suppression. L'archivage copie vers le disque externe AVANT tout retrait, "
                    "l'historique est conservé, et rien ne part sans vérification d'intégrité + accord."}


def registre_historique(clips: list[dict], decisions: dict | None = None) -> list[dict]:
    """Historique COMPLET et permanent de toutes les productions — conservé même quand le fichier est
    archivé ailleurs ou retiré. Ne dépend pas de la présence du média (le propriétaire veut tout garder)."""
    dec = decisions or {}
    out = []
    for c in clips:
        if not isinstance(c, dict) or not c.get("code"):
            continue
        v = c.get("video") or {}
        out.append({
            "code": c["code"], "artiste": c.get("artiste"), "son": c.get("titre_son") or c.get("titre"),
            "duree": c.get("duree"), "taille_mo": c.get("taille_mo"),
            "empreinte": c.get("sha256") or c.get("empreinte"),
            "tag": v.get("tag"), "nom": v.get("nom"),
            "statut": (dec.get(c.get("id"), {}) or {}).get("statut"),
            "cree_le": c.get("cree_le") or c.get("maj"),
            "archive": None,   # rempli quand copié sur disque externe : {"support","chemin","le","empreinte"}
        })
    return out


def integrite(manifest: list[dict], empreintes_presentes: dict) -> dict:
    """Vérifie une sauvegarde : chaque entrée du manifeste (code→empreinte) doit avoir la MÊME empreinte
    présente. Renvoie manquants / corrompus / ok. Une sauvegarde non vérifiée n'est jamais considérée fiable."""
    ok, manquants, corrompus = [], [], []
    for e in manifest:
        code, att = e.get("code"), e.get("empreinte")
        got = empreintes_presentes.get(code)
        if got is None:
            manquants.append(code)
        elif att and got != att:
            corrompus.append(code)
        else:
            ok.append(code)
    return {"ok": len(ok), "manquants": manquants, "corrompus": corrompus,
            "fiable": not manquants and not corrompus}


if __name__ == "__main__":  # python3 -m musique.stockage <repo> [<repo> ...]
    import sys
    repos = sys.argv[1:] or ["humanabconsulting-bit/clipping-musique"]
    inv = inventaire(repos)
    for d in inv["depots"]:
        if not d.get("accessible"):
            print(f"✘ {d['repo']} : {d['raison']}"); continue
        print(f"• {d['repo']} : dépôt {taille_lisible(d['depot_octets'])} | "
              f"{d['releases']} releases, {d['assets_n']} assets {taille_lisible(d['assets_octets'])} | "
              f"{d['artefacts_n']} artefacts {taille_lisible(d['artefacts_octets'])} | "
              f"doublons candidats : {len(d['doublons'])}")
    print(f"TOTAL mesuré : {taille_lisible(inv['total_octets'])} | récupérable (doublons) : "
          f"{taille_lisible(inv['recuperable_octets'])}")
